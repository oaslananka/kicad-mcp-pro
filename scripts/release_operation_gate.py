"""Fail-closed owner operation decisions with a fixed GitHub API boundary.

The caller must already hold the reviewed repository-wide workflow queue.
Authorization reads metadata only. Dependency submission is a separate,
explicitly scoped operation, never a release publication operation.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import ssl
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    OpenerDirector,
    ProxyHandler,
    Request,
    build_opener,
)

_REPO = "oaslananka/kicad-mcp-pro"
_REPOS = {_REPO, "oaslananka-ops/kicad-mcp-pro"}
_MAIN = "refs/heads/main"
_SHA = re.compile(r"[0-9a-f]{40}")
_MAX_RESPONSE = 4 * 1024 * 1024
_MAX_SNAPSHOT = 8 * 1024 * 1024
_GET_PATH = re.compile(
    r"/repos/(?:oaslananka|oaslananka-ops)/kicad-mcp-pro/"
    r"(?:git/ref/heads/main|compare/[0-9a-f]{40}\.\.\.[0-9a-f]{40}|"
    r"commits/[0-9a-f]{40}/pulls\?per_page=100)"
)


class GateDeniedError(ValueError):
    """A fixed diagnostic safe to display without API response data."""


class ReadAPI(Protocol):
    def get(self, path: str) -> object: ...


class DependencyAPI(ReadAPI, Protocol):
    def submit_snapshot(self, snapshot: bytes) -> object: ...


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: object, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> None:
        return None


def _https_opener() -> OpenerDirector:
    # No ambient proxy or redirect can forward the App credential elsewhere.
    context = ssl.create_default_context()
    context.verify_mode = ssl.CERT_REQUIRED
    context.check_hostname = True
    return build_opener(ProxyHandler({}), HTTPSHandler(context=context), _NoRedirect())


class GitHubAPI:
    """Fixed-host HTTPS, no shell, no redirect and no implicit write retry."""

    def __init__(self, token: str) -> None:
        if not token or any(c.isspace() for c in token):
            raise GateDeniedError("missing or invalid GitHub credential")
        self._token = token

    def _request(self, method: str, path: str, body: bytes | None = None) -> object:
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "User-Agent": "kicad-mcp-release-operation-gate",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = Request(
            "https://api.github.com" + path, data=body, headers=headers, method=method
        )
        try:
            with _https_opener().open(request, timeout=15) as response:
                if not 200 <= response.status < 300:
                    raise GateDeniedError(f"GitHub operation returned HTTP {response.status}")
                raw = response.read(_MAX_RESPONSE + 1)
        except HTTPError as exc:
            exc.close()
            raise GateDeniedError(f"GitHub operation returned HTTP {exc.code}") from exc
        except (HTTPException, URLError) as exc:
            raise GateDeniedError("GitHub API transport failed") from exc
        if len(raw) > _MAX_RESPONSE:
            raise GateDeniedError("GitHub API response exceeds size limit")
        return json.loads(raw)

    def get(self, path: str) -> object:
        if not _GET_PATH.fullmatch(path):
            raise GateDeniedError("unreviewed release metadata endpoint")
        return self._request("GET", path)

    def submit_snapshot(self, snapshot: bytes) -> object:
        if not snapshot or len(snapshot) > _MAX_SNAPSHOT:
            raise GateDeniedError("invalid dependency snapshot size")
        return self._request("POST", f"/repos/{_REPO}/dependency-graph/snapshots", snapshot)


@dataclass(frozen=True)
class Context:
    operation: str
    repo: str
    event: str
    source_ref: str
    source_sha: str
    workflow_sha: str
    workflow_ref: str
    actor: str
    triggering_actor: str


@dataclass(frozen=True)
class Decision:
    approved: bool
    source: str = ""


def _validate_context(context: Context) -> None:
    callers = {
        ("publish", "push"): "ci.yml",
        ("publish", "workflow_dispatch"): "publish-release.yml",
        ("prepare", "schedule"): "release-please.yml",
        ("prepare", "workflow_dispatch"): "release-please.yml",
        ("dependencies", "push"): "uv-dependency-submission.yml",
        ("dependencies", "workflow_dispatch"): "uv-dependency-submission.yml",
    }
    caller = callers.get((context.operation, context.event))
    if (
        context.repo not in _REPOS
        or (context.operation == "dependencies" and context.repo != _REPO)
        or caller is None
        or context.source_ref != _MAIN
        or not _SHA.fullmatch(context.source_sha)
        or context.workflow_sha != context.source_sha
        or context.workflow_ref != f"{context.repo}/.github/workflows/{caller}@{_MAIN}"
    ):
        raise GateDeniedError("unapproved release operation context")


def _current_main(api: ReadAPI, repo: str) -> str:
    result = api.get(f"/repos/{repo}/git/ref/heads/main")
    obj = result.get("object") if isinstance(result, dict) else None
    sha = obj.get("sha") if isinstance(obj, dict) else None
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise GateDeniedError("invalid current main identity")
    return sha


def _exact_pr_ref(value: object, ref: str, repo: str) -> bool:
    if not isinstance(value, dict) or value.get("ref") != ref:
        return False
    source = value.get("repo")
    return isinstance(source, dict) and source.get("full_name") == repo


def _reviewed_merge(record: object, context: Context) -> bool:
    return (
        isinstance(record, dict)
        and record.get("state") == "closed"
        and isinstance(record.get("merged_at"), str)
        and bool(record["merged_at"])
        and record.get("merge_commit_sha") == context.source_sha
        and _exact_pr_ref(record.get("head"), "release-please--branches--main", context.repo)
        and _exact_pr_ref(record.get("base"), "main", context.repo)
    )


def _publication_decision(
    context: Context, api: ReadAPI, wait: Callable[[float], None]
) -> Decision:
    if context.event == "workflow_dispatch":
        if context.actor != "oaslananka" or context.triggering_actor != "oaslananka":
            raise GateDeniedError("manual release recovery requires the repository owner")
        return Decision(True)
    path = f"/repos/{context.repo}/commits/{context.source_sha}/pulls?per_page=100"
    for attempt in range(3):
        try:
            records = api.get(path)
        except (OSError, ValueError):
            records = None
        if isinstance(records, list):
            return Decision(sum(_reviewed_merge(record, context) for record in records) == 1)
        if attempt < 2:
            wait(2)
    raise GateDeniedError("cannot verify reviewed release provenance; publication denied")


def authorize(
    context: Context, api: ReadAPI, *, wait: Callable[[float], None] = time.sleep
) -> Decision:
    """Separate publication and maintenance decisions; no write API required."""
    _validate_context(context)
    if context.operation == "publish":
        decision = _publication_decision(context, api, wait)
        if decision.approved and _current_main(api, context.repo) != context.source_sha:
            raise GateDeniedError("release publication source is stale; run again from main")
        return decision
    current = _current_main(api, context.repo)
    if current != context.source_sha:
        if context.operation != "dependencies":
            raise GateDeniedError("release preparation source is stale; run again from main")
        comparison = api.get(f"/repos/{context.repo}/compare/{context.source_sha}...{current}")
        if not isinstance(comparison, dict) or comparison.get("status") != "ahead":
            raise GateDeniedError("current main is not a verified forward revision")
    return Decision(True, current if context.operation == "dependencies" else "")


def _validate_snapshot(snapshot: bytes, sha: str, run_id: str) -> None:
    if not snapshot or len(snapshot) > _MAX_SNAPSHOT:
        raise GateDeniedError("invalid dependency snapshot size")
    data = json.loads(snapshot)
    if not isinstance(data, dict):
        raise GateDeniedError("invalid dependency snapshot")
    job, detector, manifests = data.get("job"), data.get("detector"), data.get("manifests")
    locked = manifests.get("uv.lock") if isinstance(manifests, dict) else None
    resolved = locked.get("resolved") if isinstance(locked, dict) else None
    if (
        type(data.get("version")) is not int
        or data["version"] != 0
        or data.get("sha") != sha
        or data.get("ref") != _MAIN
        or job != {"id": run_id, "correlator": "main:uv-lock-dependency-submission"}
        or not isinstance(detector, dict)
        or detector.get("name") != "kicad-mcp-pro-uv-lock"
        or not isinstance(resolved, dict)
        or not resolved
    ):
        raise GateDeniedError("dependency snapshot identity mismatch")


def submit_dependencies(
    api: DependencyAPI, *, repo: str, sha: str, run_id: str, snapshot: bytes
) -> int:
    """One exact current-main submission; no blind retry after an unknown outcome."""
    if (
        repo != _REPO
        or not _SHA.fullmatch(sha)
        or not re.fullmatch(r"[1-9]\d*", run_id, flags=re.ASCII)
    ):
        raise GateDeniedError("unapproved dependency submission context")
    _validate_snapshot(snapshot, sha, run_id)
    if _current_main(api, repo) != sha:
        raise GateDeniedError(
            "dependency snapshot became stale; no submission; run again from main"
        )
    receipt = api.submit_snapshot(snapshot)
    identifier = receipt.get("id") if isinstance(receipt, dict) else None
    if (
        not isinstance(receipt, dict)
        or receipt.get("result") != "SUCCESS"
        or type(identifier) is not int
        or identifier <= 0
    ):
        raise GateDeniedError("GitHub did not confirm dependency snapshot success")
    return identifier


def _context(operation: str, env: Mapping[str, str]) -> Context:
    requested = env["OPERATION"]
    if requested != operation and not (operation == "publish" and requested == ""):
        raise GateDeniedError("release operation input mismatch")
    return Context(
        operation,
        env["REPOSITORY_NAME"],
        env["EVENT_NAME"],
        env["SOURCE_REF"],
        env["SOURCE_SHA"],
        env["WORKFLOW_SHA"],
        env["WORKFLOW_REF"],
        env.get("ACTOR", ""),
        env.get("TRIGGERING_ACTOR", ""),
    )


def _authorize_cli(operation: str) -> int:
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write("approved=false\n")
        output.flush()
        decision = authorize(_context(operation, os.environ), GitHubAPI(os.environ["GH_TOKEN"]))
        if decision.approved:
            if decision.source:
                output.write(f"source={decision.source}\n")
            output.write("approved=true\n")
    return 0


def _submit_cli() -> int:
    snapshot = Path(os.environ["RUNNER_TEMP"]) / "uv-dependency-snapshot.json"
    if snapshot.is_symlink() or not snapshot.is_file():
        raise GateDeniedError("missing regular dependency snapshot")
    with snapshot.open("rb") as stream:
        data = stream.read(_MAX_SNAPSHOT + 1)
    identifier = submit_dependencies(
        GitHubAPI(os.environ["GH_TOKEN"]),
        repo=os.environ["REPOSITORY_NAME"],
        sha=os.environ["SNAPSHOT_SHA"],
        run_id=os.environ["GITHUB_RUN_ID"],
        snapshot=data,
    )
    print(f"Dependency snapshot accepted: {identifier}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "operation", choices=("publish", "prepare", "dependencies", "submit-dependencies")
    )
    args = parser.parse_args(argv)
    try:
        return (
            _submit_cli()
            if args.operation == "submit-dependencies"
            else _authorize_cli(args.operation)
        )
    except GateDeniedError as exc:
        print(f"Release operation denied: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, RecursionError):
        # Never print credentials, untrusted API response bodies or snapshot data.
        print(
            "Release operation denied; check trusted main source and operation context.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
