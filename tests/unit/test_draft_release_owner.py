"""Offline adversarial tests for read-only #1179 owner-run preflight."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from scripts.check_draft_release_owner import verify_owner

REPO = "oaslananka/kicad-mcp-pro"
TAG = "mcp-server-v4.4.0"
SOURCE = "a" * 40
HEAD = SOURCE
RUN = 98765
RELEASE = 42


class FakeOwnerClient:
    def __init__(self) -> None:
        self.run_data: dict[str, Any] = {
            "id": RUN,
            "url": f"https://api.github.com/repos/{REPO}/actions/runs/{RUN}",
            "repository": {"full_name": REPO, "id": 1255527274},
            "head_repository": {"full_name": REPO, "id": 1255527274},
            "path": ".github/workflows/publish-release-draft.yml",
            "event": "workflow_dispatch",
            "actor": {"login": "oaslananka", "id": 285490571},
            "triggering_actor": {"login": "oaslananka", "id": 285490571},
            "head_branch": "main",
            "head_sha": HEAD,
            "run_attempt": 2,
            "status": "in_progress",
            "conclusion": None,
        }
        self.release_data: dict[str, Any] = {
            "id": RELEASE,
            "url": f"https://api.github.com/repos/{REPO}/releases/{RELEASE}",
            "tag_name": TAG,
            "draft": True,
            "published_at": None,
            "assets": [],
        }
        self.ruleset = {
            "id": 24511858,
            "name": "release-tags",
            "source_type": "Repository",
            "source": REPO,
            "target": "tag",
            "enforcement": "active",
            "bypass_actors": [],
            "conditions": {
                "ref_name": {
                    "include": [
                        "refs/tags/mcp-server-v*",
                        "refs/tags/mcp-npm-v*",
                        "refs/tags/protocol-schemas-v*",
                        "refs/tags/kicad-mcp-gui-v*",
                    ],
                    "exclude": [],
                }
            },
            "rules": [{"type": "deletion"}, {"type": "update"}],
        }
        self.tag_sha = SOURCE
        self.calls: list[str] = []

    def workflow_run(self, repo: str, run_id: int) -> dict[str, Any]:
        self.calls.append("run")
        assert repo == REPO
        assert run_id == RUN
        return copy.deepcopy(self.run_data)

    def release(self, repo: str, release_id: int) -> dict[str, Any]:
        self.calls.append("release")
        assert repo == REPO
        assert release_id == RELEASE
        return copy.deepcopy(self.release_data)

    def tag_ruleset(self, repo: str) -> dict[str, Any]:
        assert repo == REPO
        return copy.deepcopy(self.ruleset)

    def tag_commit(self, repo: str, tag: str) -> str:
        self.calls.append("tag")
        assert repo == REPO
        assert tag == TAG
        return self.tag_sha


def _args() -> dict[str, Any]:
    return {
        "repo": REPO,
        "release_id": RELEASE,
        "tag": TAG,
        "source_commit": SOURCE,
        "owner_run_id": RUN,
        "owner_run_attempt": 2,
        "owner_head_sha": HEAD,
    }


def test_valid_read_only_owner_preflight() -> None:
    client = FakeOwnerClient()
    result = verify_owner(client, **_args())
    assert result["identityVerified"] is True
    assert result["tagProtectionVerified"] is True
    assert result["releaseId"] == RELEASE
    assert result["ownerRunAttempt"] == 2
    assert result["exclusiveWriterVerified"] is False
    assert result["publicationAuthorized"] is False
    assert client.calls == ["run", "release", "tag"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", 100),
        ("id", True),
        ("url", "https://api.github.com/repos/foreign/repo/actions/runs/98765"),
        ("repository", {"full_name": "other/repo"}),
        ("repository", None),
        ("head_repository", {"full_name": "other/repo"}),
        ("head_repository", None),
        ("path", ".github/workflows/untrusted.yml"),
        ("event", "pull_request_target"),
        ("event", "push"),
        ("head_branch", "feature"),
        ("head_sha", "b" * 40),
        ("run_attempt", 1),
        ("run_attempt", True),
        ("status", "completed"),
        ("status", "queued"),
        ("conclusion", "success"),
    ],
)
def test_invalid_owner_run_fails_before_release_access(field: str, value: object) -> None:
    client = FakeOwnerClient()
    client.run_data[field] = value
    args = _args()
    with pytest.raises(ValueError, match="workflow run"):
        verify_owner(client, **args)
    assert client.calls == ["run"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", 43),
        ("id", True),
        ("url", "https://api.github.com/repos/other/repo/releases/42"),
        ("tag_name", "other-v1"),
        ("draft", False),
        ("published_at", "2026-10-24T00:00:00Z"),
    ],
)
def test_invalid_release_identity_fails_closed(field: str, value: object) -> None:
    client = FakeOwnerClient()
    client.release_data[field] = value
    args = _args()
    with pytest.raises(ValueError, match="release|Release"):
        verify_owner(client, **args)


def test_unrelated_main_workflow_cannot_adopt_other_draft() -> None:
    client = FakeOwnerClient()
    args = {**_args(), "owner_head_sha": "b" * 40}
    with pytest.raises(ValueError, match="owner main commit"):
        verify_owner(client, **args)
    assert client.calls == []


def test_tag_changed_fails_closed() -> None:
    client = FakeOwnerClient()
    client.tag_sha = "b" * 40
    args = _args()
    with pytest.raises(ValueError, match="tag"):
        verify_owner(client, **args)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("repo", "invalid"),
        ("release_id", -1),
        ("release_id", True),
        ("tag", "bad/tag"),
        ("source_commit", "1"),
        ("owner_run_id", 0),
        ("owner_run_id", True),
        ("owner_run_attempt", 0),
        ("owner_run_attempt", True),
        ("owner_head_sha", "short"),
    ],
)
def test_invalid_cli_identity_never_queries_api(field: str, value: object) -> None:
    client = FakeOwnerClient()
    args = _args()
    args[field] = value
    with pytest.raises(ValueError):
        verify_owner(client, **args)
    assert not client.calls


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("actor", {"login": "untrusted-contributor"}),
        ("triggering_actor", {"login": "untrusted-contributor"}),
        ("actor", None),
        ("triggering_actor", None),
        ("actor", {"login": "oaslananka[bot]"}),
        ("triggering_actor", {"login": "another-owner"}),
    ],
)
def test_owner_dispatch_does_not_accept_untrusted_actor(field: str, value: object) -> None:
    client = FakeOwnerClient()
    client.run_data[field] = value
    args = _args()
    with pytest.raises(ValueError, match="workflow run"):
        verify_owner(client, **args)
    assert client.calls == ["run"]


def test_unrecognized_repository_has_no_default_owner_authorization() -> None:
    client = FakeOwnerClient()
    other = "other-owner/kicad-mcp-pro"
    client.run_data["repository"]["full_name"] = other
    client.run_data["head_repository"]["full_name"] = other
    client.run_data["url"] = f"https://api.github.com/repos/{other}/actions/runs/{RUN}"
    args = {**_args(), "repo": other}
    with pytest.raises(ValueError, match="trusted owner"):
        verify_owner(client, **args)
    assert client.calls == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", 1),
        ("source", "foreign/repo"),
        ("target", "branch"),
        ("enforcement", "evaluate"),
        ("bypass_actors", [{"actor_id": 1}]),
        ("bypass_actors", None),
        ("conditions", {"ref_name": {"include": ["refs/tags/other-v*"], "exclude": []}}),
        (
            "conditions",
            {
                "ref_name": {
                    "include": ["refs/tags/mcp-server-v*"],
                    "exclude": ["refs/tags/mcp-server-v4.4.0"],
                }
            },
        ),
        ("rules", [{"type": "deletion"}]),
    ],
)
def test_unprotected_release_tag_is_rejected(field: str, value: object) -> None:
    client = FakeOwnerClient()
    client.ruleset[field] = value
    args = _args()
    with pytest.raises(ValueError, match="tag protection"):
        verify_owner(client, **args)


def test_missing_bypass_visibility_is_not_empty_bypass() -> None:
    client = FakeOwnerClient()
    del client.ruleset["bypass_actors"]
    args = _args()
    with pytest.raises(ValueError, match="tag protection"):
        verify_owner(client, **args)


@pytest.mark.parametrize("field", ["actor", "triggering_actor"])
def test_owner_login_cannot_substitute_for_numeric_identity(field: str) -> None:
    client = FakeOwnerClient()
    client.run_data[field]["id"] = 1
    args = _args()
    with pytest.raises(ValueError, match="workflow run"):
        verify_owner(client, **args)


def test_unsupported_release_tag_is_rejected() -> None:
    client = FakeOwnerClient()
    args = {**_args(), "tag": "unprotected-v4.4.0"}
    with pytest.raises(ValueError, match="tag"):
        verify_owner(client, **args)


@pytest.mark.parametrize("field", ["repository", "head_repository", "actor", "triggering_actor"])
def test_numeric_identity_rejects_non_integer(field: str) -> None:
    client = FakeOwnerClient()
    client.run_data[field]["id"] = float(client.run_data[field]["id"])
    args = _args()
    with pytest.raises(ValueError, match="workflow run"):
        verify_owner(client, **args)


@pytest.mark.parametrize("field", ["repository", "head_repository"])
def test_repository_name_cannot_substitute_for_numeric_identity(field: str) -> None:
    client = FakeOwnerClient()
    client.run_data[field]["id"] = 1
    args = _args()
    with pytest.raises(ValueError, match="workflow run"):
        verify_owner(client, **args)
