"""Dependency snapshots retain their own trusted maintenance route."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
REPO = "oaslananka/kicad-mcp-pro"
SHA = "a" * 40
NEW_SHA = "b" * 40


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def test_dependency_submission_uses_read_only_caller_and_separate_owner_gate() -> None:
    caller = _workflow("uv-dependency-submission.yml")
    events = caller[True]
    assert set(events) == {"push", "workflow_dispatch"}
    assert events["push"]["branches"] == ["main"]
    assert {"uv.lock", "pyproject.toml", "scripts/submit_uv_dependency_snapshot.py"} <= set(
        events["push"]["paths"]
    )
    job = caller["jobs"]["submit-uv-lock"]
    assert job["uses"] == "./.github/workflows/publish-release.yml"
    assert job["with"] == {"operation": "dependencies"}
    assert job["permissions"] == {"contents": "read", "pull-requests": "read"}
    owner = _workflow("publish-release.yml")
    gate = owner["jobs"]["authorize-dependencies"]
    submit = owner["jobs"]["submit-dependencies"]
    assert gate["if"] == "inputs.operation == 'dependencies'"
    assert submit["needs"] == "authorize-dependencies"
    assert submit["if"] == "needs.authorize-dependencies.outputs.approved == 'true'"
    assert submit["permissions"] == {"contents": "read"}
    token = next(step for step in submit["steps"] if step.get("id") == "dependency-app-token")
    assert {
        key: value for key, value in token["with"].items() if key.startswith("permission-")
    } == {"permission-contents": "write"}
    assert submit["steps"][0]["with"]["ref"] == "${{ needs.authorize-dependencies.outputs.source }}"
    assert submit["steps"][0]["with"]["persist-credentials"] is False
    assert "github.token" not in str(submit["steps"][-1]["env"])


@pytest.mark.parametrize(
    ("repo", "caller", "event", "head", "relation", "expected"),
    [
        (REPO, "uv-dependency-submission.yml", "push", SHA, "identical", True),
        (REPO, "uv-dependency-submission.yml", "workflow_dispatch", SHA, "identical", True),
        (REPO, "uv-dependency-submission.yml", "push", NEW_SHA, "ahead", True),
        (REPO, "uv-dependency-submission.yml", "push", NEW_SHA, "diverged", False),
        (REPO, "uv-dependency-submission.yml", "push", NEW_SHA, "behind", False),
        (REPO, "uv-dependency-submission.yml", "push", "", "ahead", False),
        (REPO, "release-please.yml", "workflow_dispatch", SHA, "identical", False),
        (REPO, "uv-dependency-submission.yml", "pull_request", SHA, "identical", False),
        (
            "oaslananka-ops/kicad-mcp-pro",
            "uv-dependency-submission.yml",
            "push",
            SHA,
            "identical",
            False,
        ),
    ],
)
def test_dependency_gate_selects_only_current_forward_main_source(
    tmp_path: Path, repo: str, caller: str, event: str, head: str, relation: str, expected: bool
) -> None:
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("Bash unavailable")
    gh = tmp_path / "gh"
    gh.write_text(
        '#!/bin/sh\ncase "$2" in\n'
        '  */git/ref/heads/main) printf "%s\\n" "$MOCK_HEAD";;\n'
        '  */compare/*) printf "%s\\n" "$MOCK_RELATION";;\n'
        "  *) exit 1;;\nesac\n",
        encoding="utf-8",
    )
    gh.chmod(0o755)
    output = tmp_path / "output"
    gate = _workflow("publish-release.yml")["jobs"]["authorize-dependencies"]["steps"][0]["run"]
    result = subprocess.run(
        [bash, "-e", "-o", "pipefail", "-c", gate],
        env={
            **os.environ,
            "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
            "GITHUB_OUTPUT": str(output),
            "REPOSITORY_NAME": repo,
            "EVENT_NAME": event,
            "WORKFLOW_REF": f"{repo}/.github/workflows/{caller}@refs/heads/main",
            "WORKFLOW_SHA": SHA,
            "SOURCE_SHA": SHA,
            "SOURCE_REF": "refs/heads/main",
            "OPERATION": "dependencies",
            "MOCK_HEAD": head,
            "MOCK_RELATION": relation,
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert (result.returncode == 0) is expected
    assert ("approved=true" in output.read_text()) is expected
    if expected:
        assert f"source={head}" in output.read_text()


@pytest.mark.parametrize(
    ("head", "response", "expected_posts", "success"),
    [
        (SHA, '{"id":123,"result":"SUCCESS"}', 1, True),
        (SHA, '{"id":123,"result":"FAILURE"}', 1, False),
        (SHA, '{"result":"SUCCESS"}', 1, False),
        (NEW_SHA, '{"id":123,"result":"SUCCESS"}', 0, False),
    ],
)
def test_dependency_submit_rechecks_head_and_requires_success_receipt(
    tmp_path: Path, head: str, response: str, expected_posts: int, success: bool
) -> None:
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("Bash unavailable")
    gh = tmp_path / "gh"
    gh.write_text(
        '#!/bin/sh\ncase "$2" in\n'
        '  */git/ref/heads/main) printf "%s\\n" "$MOCK_HEAD";;\n'
        '  --method) echo post >> "$MOCK_POSTS"; printf "%s\\n" "$MOCK_RESPONSE";;\n'
        "  *) exit 1;;\nesac\n",
        encoding="utf-8",
    )
    gh.chmod(0o755)
    posts = tmp_path / "posts"
    submit = _workflow("publish-release.yml")["jobs"]["submit-dependencies"]["steps"][-1]["run"]
    result = subprocess.run(
        [bash, "-e", "-o", "pipefail", "-c", submit],
        env={
            **os.environ,
            "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
            "REPOSITORY_NAME": REPO,
            "SNAPSHOT_SHA": SHA,
            "RUNNER_TEMP": str(tmp_path),
            "MOCK_HEAD": head,
            "MOCK_RESPONSE": response,
            "MOCK_POSTS": str(posts),
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert (result.returncode == 0) is success
    assert (len(posts.read_text().splitlines()) if posts.exists() else 0) == expected_posts
