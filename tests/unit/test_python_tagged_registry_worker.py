"""The tagged registry worker preserves the PyPI trusted publisher identity."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
FIELDS = {
    "tag",
    "source_commit",
    "release_id",
    "owner_run_id",
    "owner_attempt",
    "producer_run_id",
    "producer_attempt",
    "producer_artifact_id",
    "manifest_sha256",
}


def test_tagged_worker_has_isolated_registry_only_route() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/publish-python.yml").read_text())
    inputs = workflow[True]["workflow_dispatch"]["inputs"]
    assert set(inputs) == FIELDS
    assert all(
        value["type"] == "string" and value["required"] is False and value["default"] == ""
        for value in inputs.values()
    )
    jobs = workflow["jobs"]
    for name in ("build", "publish-testpypi"):
        assert all(f"inputs.{field} == ''" in jobs[name]["if"] for field in FIELDS)
    verify = jobs["verify-tagged-request"]
    publish = jobs["publish-tagged-pypi"]
    for condition in (
        "github.repository == 'oaslananka/kicad-mcp-pro'",
        "github.event_name == 'workflow_dispatch'",
        "github.actor_id == '41898282'",
        "github.run_attempt == '1'",
        "github.ref == format('refs/tags/{0}', inputs.tag)",
        "github.sha == inputs.source_commit",
        "github.workflow_sha == github.sha",
    ):
        assert condition in verify["if"]
    assert verify["permissions"] == {"contents": "read", "actions": "read", "attestations": "read"}
    assert "environment" not in verify
    assert publish["needs"] == "verify-tagged-request"
    assert publish["if"] == "needs.verify-tagged-request.outputs.approved == 'true'"
    assert publish["environment"]["name"] == "pypi"
    assert publish["permissions"]["contents"] == "read"
    assert publish["permissions"]["id-token"] == "write"
    assert "scripts.prepare_python_tagged_worker" in str(verify["steps"])
    steps = publish["steps"]
    prepare = next(i for i, s in enumerate(steps) if s.get("id") == "prepare-worker")
    upload = next(
        i
        for i, s in enumerate(steps)
        if s.get("uses", "").startswith("pypa/gh-action-pypi-publish@")
    )
    receipt = next(
        i
        for i, s in enumerate(steps)
        if "scripts.check_python_registry_receipt" in s.get("run", "")
    )
    attest = next(i for i, s in enumerate(steps) if s.get("uses", "").startswith("actions/attest@"))
    store = next(
        i for i, s in enumerate(steps) if s.get("uses", "").startswith("actions/upload-artifact@")
    )
    assert prepare < upload < receipt < attest < store
    assert (
        steps[upload]["if"]
        == "steps.prepare-worker.outputs.count == '1' || steps.prepare-worker.outputs.count == '2'"
    )
    assert steps[upload]["with"] == {"packages-dir": "worker-private/pending", "attestations": True}
    assert (
        steps[attest]["with"]["subject-path"]
        == "worker-private/python-worker-registry-receipt.json"
    )
    assert (
        steps[store]["with"]["name"]
        == "$"
        + "{{ format('python-worker-receipt-{0}-{1}', github.run_attempt, inputs.owner_run_id) }}"
    )
    assert "attach_published_release_assets" not in str(publish)
    assert "gh release" not in str(publish)


def test_worker_cli_denies_current_policy(tmp_path, monkeypatch, capsys) -> None:
    import sys

    from scripts import prepare_python_tagged_worker as tagged

    output = tmp_path / "worker-private"
    monkeypatch.setattr(sys, "argv", ["worker", "verify", "--directory", str(output)])
    assert tagged.main() == 1
    assert "draft-first" in capsys.readouterr().err
    assert not output.exists()


def test_worker_cli_reports_only_verified_result(tmp_path, monkeypatch, capsys) -> None:
    import json
    import sys

    from scripts import prepare_python_tagged_worker as tagged

    output = tmp_path / "worker-private"
    monkeypatch.setattr(sys, "argv", ["worker", "verify", "--directory", str(output)])

    def verify(operation: str, directory: Path) -> dict:
        assert operation == "verify"
        assert directory == output
        return {"approved": True, "publicationAuthorized": False}

    monkeypatch.setattr(tagged, "prepare", verify)
    assert tagged.main() == 0
    assert json.loads(capsys.readouterr().out) == {"approved": True, "publicationAuthorized": False}


def test_worker_pending_count_and_unknown_operation_fail_closed(tmp_path) -> None:
    import pytest

    from scripts import prepare_python_tagged_worker as tagged

    pending = tmp_path / "pending"
    pending.mkdir()
    with pytest.raises(ValueError, match="count mismatch"):
        tagged._checked_pending(pending, [], 1)
    with pytest.raises(ValueError, match="invalid registry upload plan"):
        tagged._checked_pending(pending, [], 3)
    with pytest.raises(ValueError, match="unsupported worker operation"):
        tagged.prepare("unknown", pending)
