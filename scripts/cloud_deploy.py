"""Read-only exact-main deployment eligibility for host-local Cloud rollout."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

REPOSITORY = "oaslananka/kicad-mcp-pro"
SHA = re.compile(r"[0-9a-f]{40}\Z", re.ASCII)
MAX_BODY = 262144

JsonGetter = Callable[..., dict[str, Any]]


class DeployError(RuntimeError):
    """Error messages never contain response bodies or credentials."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        request: object,
        file: object,
        code: int,
        message: str,
        headers: dict[str, str],
        newurl: str,
    ) -> None:
        return None


def origin(raw: str) -> str:
    parsed = urllib.parse.urlsplit(raw)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
        or not raw.endswith(parsed.netloc)
    ):
        raise DeployError("INVALID_HTTPS_ORIGIN")
    return raw.rstrip("/")


def client_request(
    url: str, *, token: str = "", method: str = "GET", payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    headers = {"Accept": "application/json", "User-Agent": "kicad-cloud-deploy/1"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if payload is not None:
        headers["Content-Type"] = "application/json"
    body = (
        json.dumps(payload, separators=(",", ":")).encode("utf-8") if payload is not None else None
    )
    request = urllib.request.Request(url, data=body, headers=headers, method=method)  # noqa: S310 -- HTTPS-only upstreams with no redirects
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(request, timeout=15) as response:  # noqa: S310 -- HTTPS-only API and redirects explicitly disabled
            result = response.read(MAX_BODY + 1)
    except urllib.error.HTTPError as exc:
        raise DeployError("REMOTE_HTTP_" + str(exc.code)) from None
    except (urllib.error.URLError, TimeoutError):
        raise DeployError("REMOTE_UNAVAILABLE") from None
    if len(result) > MAX_BODY:
        raise DeployError("REMOTE_BODY_TOO_LARGE")
    try:
        parsed = json.loads(result)
        if not isinstance(parsed, dict):
            raise DeployError("REMOTE_JSON_INVALID")
        return parsed
    except ValueError:
        raise DeployError("REMOTE_JSON_INVALID") from None


def _workflow_push_runs(
    api_base: str,
    workflow: str,
    github_authorization: str,
    get: JsonGetter,
) -> list[dict[str, Any]]:
    url = (
        api_base
        + "/actions/workflows/"
        + workflow
        + "/runs?"
        + urllib.parse.urlencode({"branch": "main", "event": "push", "per_page": 10})
    )
    runs = get(url, token=github_authorization).get("workflow_runs")
    if not isinstance(runs, list):
        raise DeployError("CI_RUNS_RESPONSE_INVALID")
    return [
        run
        for run in runs
        if isinstance(run, dict)
        and run.get("head_branch") == "main"
        and run.get("event") == "push"
        and isinstance(run.get("head_sha"), str)
        and SHA.fullmatch(run["head_sha"])
    ]


def _successful_run(run: dict[str, Any]) -> bool:
    return run.get("status") == "completed" and run.get("conclusion") == "success"


def require_successful_ci(sha: str, gh_token: str, get: JsonGetter = client_request) -> None:
    if not SHA.fullmatch(sha):
        raise DeployError("CI_IDENTITY_MISSING")
    base = "https://api.github.com/repos/" + REPOSITORY
    branch = get(base + "/branches/main", token=gh_token)
    if branch.get("commit", {}).get("sha") != sha:
        raise DeployError("MAIN_SHA_CHANGED")

    if not any(
        _successful_run(r) and r["head_sha"] == sha
        for r in _workflow_push_runs(base, "ci.yml", gh_token, get)
    ):
        raise DeployError("MAIN_CI_NOT_SUCCESSFUL")

    # Cloud CI has a path filter and deliberately does NOT run for commits
    # outside apps/cloud. Do not burn CI minutes or block unrelated main SHAs.
    cloud_runs = _workflow_push_runs(base, "cloud-ci.yml", gh_token, get)
    if any(_successful_run(r) and r["head_sha"] == sha for r in cloud_runs):
        return
    previous = next((r for r in cloud_runs if _successful_run(r)), None)
    if previous is None:
        raise DeployError("CLOUD_CI_BASELINE_ABSENT")
    comparison = get(base + "/compare/" + previous["head_sha"] + "..." + sha, token=gh_token)
    if comparison.get("status") not in ("ahead", "identical"):
        raise DeployError("CLOUD_CI_BASELINE_NOT_ANCESTOR")
    files = comparison.get("files")
    # GitHub compare may truncate changed files at 300; fail closed.
    if not isinstance(files, list) or len(files) >= 300:
        raise DeployError("CLOUD_COMPARE_INCOMPLETE")
    cloud_paths = (
        "apps/cloud/",
        ".github/workflows/cloud-ci.yml",
        "scripts/install-cloud.sh",
        "tests/shell/cloud-posix-installer.test.sh",
        "scripts/cloud_deploy.py",
    )
    if any(
        isinstance(f, dict)
        and (
            f.get("filename", "").startswith(cloud_paths[0]) or f.get("filename") in cloud_paths[1:]
        )
        for f in files
    ):
        raise DeployError("CLOUD_CI_NOT_SUCCESSFUL_FOR_CHANGED_CODE")
    # No Cloud files changed since the last passing Cloud CI. The exact-main
    # standard CI run was already verified above.


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--verify-only", action="store_true", required=True)
    args = parser.parse_args()
    try:
        require_successful_ci(args.sha, os.environ.get("GH_TOKEN", ""))
        print("Exact-main CI and Cloud CI gates confirmed; no deploy requested")
        return 0
    except DeployError as exc:
        print("::error::" + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
