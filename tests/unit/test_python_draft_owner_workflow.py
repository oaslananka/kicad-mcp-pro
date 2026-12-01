"""Production-shaped owner transport has no independent release write route."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_draft_owner_is_manual_and_shares_existing_serialization() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/publish-release-draft.yml").read_text())
    legacy = yaml.safe_load((ROOT / ".github/workflows/publish-release.yml").read_text())
    assert set(workflow[True]) == {"workflow_dispatch"}
    assert workflow["concurrency"] == legacy["concurrency"]
    assert workflow["permissions"] == {"contents": "read"}
    jobs = workflow["jobs"]
    assert set(jobs) == {"manifest", "dispatch", "request", "receipt"}
    assert jobs["dispatch"]["needs"] == "manifest"
    assert jobs["request"]["needs"] == ["manifest", "dispatch"]
    assert jobs["receipt"]["needs"] == ["manifest", "dispatch", "request"]
    for name, job in jobs.items():
        assert job["permissions"]["contents"] == "read"
        assert "environment" not in job
        assert not any("create-github-app-token" in str(step) for step in job["steps"])
        assert ("actions" in job["permissions"] and job["permissions"]["actions"] == "write") == (
            name == "dispatch"
        )
        assert (job["permissions"].get("id-token") == "write") == (name in ("manifest", "request"))
    assert "github.actor_id == '285490571'" in jobs["manifest"]["if"]
    assert "github.triggering_actor == 'oaslananka'" in jobs["manifest"]["if"]
    dispatch = jobs["dispatch"]["steps"][-1]["run"]
    assert dispatch.count("-X POST") == 1
    assert "workflow_run_id" in dispatch
    assert "2026-03-10" in dispatch
    assert "publish-python.yml/dispatches" in dispatch
    assert "scripts.run_python_draft_owner" in dispatch
    assert "scripts.run_python_draft_owner" in jobs["receipt"]["steps"][-1]["run"]
    assert "gh release" not in str(workflow)
    assert "pypa/gh-action-pypi-publish" not in str(workflow)


def test_runtime_requires_exact_new_manual_owner_identity(monkeypatch) -> None:
    import pytest

    from scripts import run_python_draft_owner as owner

    env = {
        "GITHUB_REPOSITORY": "oaslananka/kicad-mcp-pro",
        "GITHUB_SHA": "a" * 40,
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_WORKFLOW_REF": (
            "oaslananka/kicad-mcp-pro/.github/workflows/publish-release-draft.yml@refs/heads/main"
        ),
        "GITHUB_WORKFLOW_SHA": "a" * 40,
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_RUN_ID": "11",
        "SERVER_TAG": "mcp-server-v4.26.1",
        "RELEASE_ID": "22",
        "PRODUCER_RUN_ID": "33",
        "PRODUCER_ATTEMPT": "1",
        "PRODUCER_ARTIFACT_ID": "44",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    identity = owner._runtime_identity()
    assert identity.owner_run_id == 11 and identity.producer_artifact_id == 44
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    with pytest.raises(ValueError, match="runtime identity"):
        owner._runtime_identity()
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setenv(
        "GITHUB_WORKFLOW_REF", env["GITHUB_WORKFLOW_REF"].replace("-draft.yml", ".yml")
    )
    with pytest.raises(ValueError, match="runtime identity"):
        owner._runtime_identity()


def test_owner_cli_current_cutover_denial(tmp_path, monkeypatch, capsys) -> None:
    import sys

    from scripts import run_python_draft_owner as owner

    directory = tmp_path / "owner"
    monkeypatch.setattr(sys, "argv", ["owner", "manifest", "--directory", str(directory)])
    assert owner.main() == 1
    assert "draft-first" in capsys.readouterr().err
    assert not directory.exists()


def test_owner_cli_emits_only_phase_result(tmp_path, monkeypatch, capsys) -> None:
    import json
    import sys

    from scripts import run_python_draft_owner as owner

    directory = tmp_path / "owner"
    monkeypatch.setattr(sys, "argv", ["owner", "manifest", "--directory", str(directory)])

    def phase(operation: str, root: Path) -> dict:
        assert operation == "manifest" and root == directory
        return {"manifestSha256": "a" * 64, "publicationAuthorized": False}

    monkeypatch.setattr(owner, "run_phase", phase)
    assert owner.main() == 0
    assert json.loads(capsys.readouterr().out) == {
        "manifestSha256": "a" * 64,
        "publicationAuthorized": False,
    }
