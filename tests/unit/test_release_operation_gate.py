"""Exact owner authorization with an injected API; never execute shell or network."""

from __future__ import annotations

import json
import secrets
from dataclasses import replace

import pytest

from scripts import release_operation_gate as gate

REPO = "oaslananka/kicad-mcp-pro"
SHA = "a" * 40
NEXT = "b" * 40


class API:
    def __init__(self, *responses: object) -> None:
        self.responses = iter(responses)
        self.calls: list[tuple[str, str]] = []

    def get(self, path: str) -> object:
        self.calls.append(("GET", path))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response

    def submit_snapshot(self, snapshot: bytes) -> object:
        self.calls.append(("POST", "dependency-graph/snapshots"))
        return next(self.responses)


def context(operation: str = "publish", event: str = "push") -> gate.Context:
    caller = {
        "publish": "publish-release.yml" if event == "workflow_dispatch" else "ci.yml",
        "prepare": "release-please.yml",
        "dependencies": "uv-dependency-submission.yml",
    }[operation]
    return gate.Context(
        operation,
        REPO,
        event,
        "refs/heads/main",
        SHA,
        SHA,
        f"{REPO}/.github/workflows/{caller}@refs/heads/main",
        "oaslananka",
        "oaslananka",
    )


def merged(branch: str = "release-please--branches--main") -> dict:
    return {
        "state": "closed",
        "merged_at": "2026-11-30T12:00:00Z",
        "merge_commit_sha": SHA,
        "head": {"ref": branch, "repo": {"full_name": REPO}},
        "base": {"ref": "main", "repo": {"full_name": REPO}},
    }


@pytest.mark.parametrize(
    "records,expected",
    [([merged()], True), ([], False), ([merged("feature")], False), ([merged(), merged()], False)],
)
def test_publish_requires_unique_reviewed_release_merge(records, expected) -> None:
    assert (
        gate.authorize(
            context(), API(records, {"object": {"sha": SHA}}), wait=lambda _: None
        ).approved
        is expected
    )


@pytest.mark.parametrize("first", [ValueError("bad JSON"), OSError("network"), {}])
def test_read_retry_never_authorizes_unverified_response(first) -> None:
    api = API(first, [])
    assert not gate.authorize(context(), api, wait=lambda _: None).approved
    assert len(api.calls) == 2


def test_exhausted_read_retries_fail_closed() -> None:
    api = API({}, {}, {})
    with pytest.raises(ValueError, match="publication denied"):
        gate.authorize(context(), api, wait=lambda _: None)
    assert len(api.calls) == 3


@pytest.mark.parametrize(
    "actor,rerun,allowed",
    [
        ("oaslananka", "oaslananka", True),
        ("other", "oaslananka", False),
        ("oaslananka", "other", False),
        ("oaslananka[bot]", "oaslananka", False),
        ("", "oaslananka", False),
    ],
)
def test_manual_recovery_requires_both_owner_actors(actor, rerun, allowed) -> None:
    api = API({"object": {"sha": SHA}})
    ctx = replace(context(event="workflow_dispatch"), actor=actor, triggering_actor=rerun)
    if allowed:
        assert gate.authorize(ctx, api).approved
    else:
        with pytest.raises(ValueError):
            gate.authorize(ctx, api)
    assert len(api.calls) == int(allowed)


@pytest.mark.parametrize("event", ["push", "workflow_dispatch"])
@pytest.mark.parametrize(
    "response", [{"object": {"sha": NEXT}}, {"object": {"sha": ""}}, OSError("network")]
)
def test_publication_rejects_stale_or_unverified_main(event, response) -> None:
    api = API(*(([merged()], response) if event == "push" else (response,)))
    with pytest.raises((ValueError, OSError)):
        gate.authorize(context(event=event), api, wait=lambda _: None)
    assert api.calls[-1] == ("GET", f"/repos/{REPO}/git/ref/heads/main")


@pytest.mark.parametrize(
    "operation,event",
    [
        ("prepare", "schedule"),
        ("prepare", "workflow_dispatch"),
        ("dependencies", "push"),
        ("dependencies", "workflow_dispatch"),
    ],
)
def test_exact_maintenance_context(operation, event) -> None:
    assert gate.authorize(context(operation, event), API({"object": {"sha": SHA}})).approved


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_ref", "refs/heads/feature"),
        ("workflow_sha", NEXT),
        ("workflow_ref", REPO + "/.github/workflows/ci.yml@refs/heads/main"),
        ("event", "pull_request"),
        ("repo", "other/kicad-mcp-pro"),
    ],
)
def test_wrong_context_denied_before_api(field, value) -> None:
    api = API()
    with pytest.raises(ValueError):
        gate.authorize(replace(context("prepare", "schedule"), **{field: value}), api)
    assert not api.calls


@pytest.mark.parametrize("relation", ["ahead", "behind", "diverged", "identical"])
def test_dependency_forward_only(relation) -> None:
    api = API({"object": {"sha": NEXT}}, {"status": relation})
    if relation == "ahead":
        assert gate.authorize(context("dependencies"), api).source == NEXT
    else:
        with pytest.raises(ValueError):
            gate.authorize(context("dependencies"), api)


def test_prepare_cannot_rebase_stale_request() -> None:
    with pytest.raises(ValueError):
        gate.authorize(context("prepare", "schedule"), API({"object": {"sha": NEXT}}))


@pytest.mark.parametrize(
    "head,receipt,expected_posts,success",
    [
        (SHA, {"id": 123, "result": "SUCCESS"}, 1, True),
        (SHA, {"id": 123, "result": "FAILURE"}, 1, False),
        (SHA, {"result": "SUCCESS"}, 1, False),
        (NEXT, {"id": 123, "result": "SUCCESS"}, 0, False),
    ],
)
def test_snapshot_final_boundary(head, receipt, expected_posts, success) -> None:
    snapshot = json.dumps(
        {
            "version": 0,
            "sha": SHA,
            "ref": "refs/heads/main",
            "job": {"id": "123", "correlator": "main:uv-lock-dependency-submission"},
            "detector": {"name": "kicad-mcp-pro-uv-lock"},
            "manifests": {"uv.lock": {"resolved": {"example": {}}}},
        }
    ).encode()
    api = API({"object": {"sha": head}}, receipt)
    if success:
        assert (
            gate.submit_dependencies(api, repo=REPO, sha=SHA, run_id="123", snapshot=snapshot)
            == 123
        )
    else:
        with pytest.raises(ValueError):
            gate.submit_dependencies(api, repo=REPO, sha=SHA, run_id="123", snapshot=snapshot)
    assert sum(method == "POST" for method, _ in api.calls) == expected_posts


class FakeHTTP:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.body = body
        self.closed = False
        self.calls: list[tuple] = []

    def open(self, request, *, timeout: int) -> FakeHTTP:
        assert timeout == 15
        self.calls.append(
            (
                request.get_method(),
                request.full_url,
                {"headers": dict(request.header_items()), "body": request.data},
            )
        )
        return self

    def __enter__(self) -> FakeHTTP:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def read(self, limit: int) -> bytes:
        assert limit == gate._MAX_RESPONSE + 1
        return self.body[:limit]

    def close(self) -> None:
        self.closed = True


def fake_connection(monkeypatch: pytest.MonkeyPatch, response: FakeHTTP) -> None:
    monkeypatch.setattr(gate, "_https_opener", lambda: response)


@pytest.mark.parametrize(
    "path", ["https://other.test/", "/repos/other/repo/releases", "/repos/" + REPO + "/releases"]
)
def test_unapproved_endpoint_never_connects(monkeypatch: pytest.MonkeyPatch, path: str) -> None:
    fake_connection(monkeypatch, FakeHTTP(200, b"{}"))
    with pytest.raises(ValueError, match="unreviewed"):
        gate.GitHubAPI("fixture").get(path)


def test_exact_https_get_and_post(monkeypatch: pytest.MonkeyPatch) -> None:
    response = FakeHTTP(200, b'{"id":123,"result":"SUCCESS"}')
    fake_connection(monkeypatch, response)
    client = gate.GitHubAPI("fixture")
    path = f"/repos/{REPO}/git/ref/heads/main"
    assert client.get(path)["id"] == 123
    assert client.submit_snapshot(b"{}")["result"] == "SUCCESS"
    assert response.calls[0][:2] == ("GET", "https://api.github.com" + path)
    assert response.calls[0][2]["headers"]["Authorization"] == "Bearer fixture"
    assert response.calls[1][:2] == (
        "POST",
        f"https://api.github.com/repos/{REPO}/dependency-graph/snapshots",
    )
    assert response.calls[1][2]["body"] == b"{}"
    assert response.closed


@pytest.mark.parametrize(
    "status,body",
    [(302, b"{}"), (403, b"{}"), (200, b"broken JSON"), (200, b"x" * (4 * 1024 * 1024 + 1))],
)
def test_failed_http_submission_is_not_retried(
    monkeypatch: pytest.MonkeyPatch, status: int, body: bytes
) -> None:
    response = FakeHTTP(status, body)
    fake_connection(monkeypatch, response)
    with pytest.raises(ValueError):
        gate.GitHubAPI("fixture").submit_snapshot(b"{}")
    assert response.closed
    assert len(response.calls) == 1


@pytest.mark.parametrize("value", ["", "with space", "with\nnewline"])
def test_bad_token_denied(value: str) -> None:
    with pytest.raises(ValueError, match="credential"):
        gate.GitHubAPI(value)


def test_cli_fail_closed_output(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    output = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("OPERATION", "prepare")
    assert gate.main(["publish"]) == 1
    assert output.read_text() == "approved=false\n"


@pytest.mark.parametrize(
    "selected,operation",
    [("publish", "publish"), ("", "publish"), ("dependencies", "dependencies")],
)
def test_cli_binds_operation_and_writes_verified_outputs(
    tmp_path, monkeypatch: pytest.MonkeyPatch, selected: str, operation: str
) -> None:
    ctx = context(operation, "workflow_dispatch" if operation == "publish" else "push")
    output = tmp_path / "out"
    for key, value in {
        "GITHUB_OUTPUT": str(output),
        "OPERATION": selected,
        "REPOSITORY_NAME": ctx.repo,
        "EVENT_NAME": ctx.event,
        "SOURCE_REF": ctx.source_ref,
        "SOURCE_SHA": ctx.source_sha,
        "WORKFLOW_SHA": ctx.workflow_sha,
        "WORKFLOW_REF": ctx.workflow_ref,
        "ACTOR": ctx.actor,
        "TRIGGERING_ACTOR": ctx.triggering_actor,
        "GH_TOKEN": secrets.token_hex(16),
    }.items():
        monkeypatch.setenv(key, value)
    api = API({"object": {"sha": SHA}})
    monkeypatch.setattr(gate, "GitHubAPI", lambda _: api)
    assert gate.main([operation]) == 0
    expected = "approved=false\n"
    if operation == "dependencies":
        expected += f"source={SHA}\n"
    assert output.read_text() == expected + "approved=true\n"


def test_snapshot_payload_must_match_exact_identity_before_api() -> None:
    api = API()
    with pytest.raises(ValueError, match="identity mismatch"):
        gate.submit_dependencies(api, repo=REPO, sha=SHA, run_id="123", snapshot=b"{}")
    assert api.calls == []


def test_dependency_gate_never_allows_secondary_repository() -> None:
    ctx = context("dependencies")
    repo = "oaslananka-ops/kicad-mcp-pro"
    api = API()
    with pytest.raises(ValueError):
        gate.authorize(
            replace(ctx, repo=repo, workflow_ref=ctx.workflow_ref.replace(REPO, repo)), api
        )
    assert api.calls == []


def test_transport_exception_closes_connection_without_retry(monkeypatch) -> None:
    from http.client import HTTPException

    class Broken(FakeHTTP):
        def read(self, limit: int) -> bytes:
            raise HTTPException("fixture")

    response = Broken(200, b"")
    fake_connection(monkeypatch, response)
    with pytest.raises(ValueError, match="transport failed"):
        gate.GitHubAPI("fixture").submit_snapshot(b"{}")
    assert response.closed
    assert len(response.calls) == 1


@pytest.mark.parametrize("snapshot", [b"", b"[]"])
def test_invalid_snapshot_rejected_without_api(snapshot: bytes) -> None:
    api = API()
    with pytest.raises(ValueError):
        gate.submit_dependencies(api, repo=REPO, sha=SHA, run_id="123", snapshot=snapshot)
    assert not api.calls


def test_missing_main_identity_and_invalid_submission_context() -> None:
    with pytest.raises(ValueError, match="main identity"):
        gate.authorize(context("dependencies"), API({"object": {"sha": ""}}))
    with pytest.raises(ValueError, match="submission context"):
        gate.submit_dependencies(API(), repo=REPO, sha=SHA, run_id="", snapshot=b"{}")
    with pytest.raises(ValueError, match="snapshot size"):
        gate.GitHubAPI("fixture").submit_snapshot(b"")


def test_submit_cli_uses_real_generator_snapshot(tmp_path, monkeypatch, capsys) -> None:
    from scripts.submit_uv_dependency_snapshot import build_snapshot

    snapshot = build_snapshot(
        sha=SHA, ref="refs/heads/main", job_id="123", scanned="2026-12-01T00:00:00Z"
    )
    path = tmp_path / "uv-dependency-snapshot.json"
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    assert gate.main(["submit-dependencies"]) == 1
    path.write_text(json.dumps(snapshot), encoding="utf-8")
    for key, value in {
        "REPOSITORY_NAME": REPO,
        "SNAPSHOT_SHA": SHA,
        "GITHUB_RUN_ID": "123",
        "GH_TOKEN": secrets.token_hex(16),
    }.items():
        monkeypatch.setenv(key, value)
    api = API({"object": {"sha": SHA}}, {"id": 42, "result": "SUCCESS"})
    monkeypatch.setattr(gate, "GitHubAPI", lambda _: api)
    assert gate.main(["submit-dependencies"]) == 0
    assert "Dependency snapshot accepted: 42" in capsys.readouterr().out
    assert len(api.calls) == 2
    path.write_text("not JSON", encoding="utf-8")
    assert gate.main(["submit-dependencies"]) == 1
    assert len(api.calls) == 2


def test_real_opener_rejects_redirect_and_ambient_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    from urllib.request import HTTPSHandler, Request

    monkeypatch.setenv("HTTPS_PROXY", "http://unapproved.invalid:8080")
    opener = gate._https_opener()
    tls = next(handler for handler in opener.handlers if isinstance(handler, HTTPSHandler))
    assert tls._context.check_hostname
    assert tls._context.verify_mode == gate.ssl.CERT_REQUIRED
    assert not any(getattr(handler, "proxies", {}) for handler in opener.handlers)
    redirect = next(handler for handler in opener.handlers if isinstance(handler, gate._NoRedirect))
    request = Request("https://api.github.com", headers={"Authorization": "Bearer fixture"})
    assert (
        redirect.redirect_request(request, None, 302, "Found", {}, "https://other.invalid") is None
    )


def test_http_error_response_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    from urllib.error import HTTPError

    class Rejected(FakeHTTP):
        def open(self, request, *, timeout: int) -> FakeHTTP:
            raise HTTPError(request.full_url, 403, "fixture", {}, body)

    body = io.BytesIO(b"response must not be logged")
    fake_connection(monkeypatch, Rejected(403, b""))
    with pytest.raises(ValueError, match="HTTP 403"):
        gate.GitHubAPI("fixture").submit_snapshot(b"{}")
    assert body.closed
