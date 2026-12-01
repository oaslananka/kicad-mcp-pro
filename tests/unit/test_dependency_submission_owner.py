"""Dependency snapshots retain their own trusted maintenance route."""

from __future__ import annotations

from pathlib import Path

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
    assert job["permissions"] == {
        "contents": "read",
        "pull-requests": "read",
        "actions": "read",
        "attestations": "read",
    }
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


def test_dependency_gate_and_submission_run_exact_reviewed_code() -> None:
    jobs = _workflow("publish-release.yml")["jobs"]
    checkout, gate = jobs["authorize-dependencies"]["steps"]
    assert checkout["with"] == {"ref": "$" + "{{ github.sha }}", "persist-credentials": False}
    assert gate["run"] == "python3 -I scripts/release_operation_gate.py dependencies"
    steps = jobs["submit-dependencies"]["steps"]
    assert steps[-3]["with"] == {
        "ref": "$" + "{{ github.sha }}",
        "path": ".release-tools",
        "sparse-checkout": "scripts",
        "persist-credentials": False,
    }
    assert steps[-2]["id"] == "dependency-app-token"
    assert steps[-1]["run"] == (
        "python3 -I .release-tools/scripts/release_operation_gate.py submit-dependencies"
    )
