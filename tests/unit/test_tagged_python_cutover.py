"""A reviewed tagged worker is not an unrestricted autonomous publisher."""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

import pytest
import yaml

from scripts.check_release_draft_cutover import validate_cutover
from tests.unit.test_release_draft_cutover import (
    _PUBLISHERS,
    _draft,
    _fixture,
    _ready_owner,
    _safe_release_please_owner,
)

ROOT = Path(__file__).resolve().parents[2]
OWNER = "publish-release-draft.yml"
WORKER = "publish-python.yml"


def _candidate(tmp_path: Path) -> Path:
    root = _fixture(tmp_path)
    for name in (OWNER, WORKER):
        shutil.copy2(ROOT / ".github/workflows" / name, root / ".github/workflows" / name)
    return root


def _workflow(root: Path, name: str) -> dict:
    return yaml.safe_load((root / ".github/workflows" / name).read_text())


def _write(root: Path, name: str, data: dict) -> None:
    # Preserve the GitHub event key rather than dumping YAML 1.1 boolean True.
    doc = copy.deepcopy(data)
    doc["on"] = doc.pop(True)
    (root / ".github/workflows" / name).write_text(yaml.safe_dump(doc, sort_keys=False))


def _future(root: Path) -> None:
    _draft(root)
    _ready_owner(root)
    old = _safe_release_please_owner(root)
    with old.open("a") as stream:
        for index, name in enumerate(_PUBLISHERS[1:]):
            stream.write(
                f"  reviewed-family-{index}:\n"
                "    needs: authorize\n"
                "    if: needs.authorize.outputs.approved == 'true'\n"
                f"    uses: ./.github/workflows/{name}\n"
            )
            (root / ".github/workflows" / name).write_text("on:\n  workflow_call:\n")
    (root / ".github/actions-policy.json").write_text(json.dumps({"release_asset_mutations": []}))
    worker = _workflow(root, WORKER)
    worker[True].pop("release")
    for name in ("build", "publish-pypi", "publish-testpypi"):
        worker["jobs"].pop(name)
    for value in worker[True]["workflow_dispatch"]["inputs"].values():
        value["required"] = True
        value.pop("default")
    _write(root, WORKER, worker)


def test_reviewed_tagged_candidate_passes_published_first_validation(tmp_path: Path) -> None:
    assert validate_cutover(_candidate(tmp_path)) == []


def test_future_tagged_only_worker_replaces_reusable_python_call(tmp_path: Path) -> None:
    root = _candidate(tmp_path)
    _future(root)
    assert validate_cutover(root) == []


@pytest.mark.parametrize(
    "drift",
    [
        "owner-or",
        "owner-queue",
        "owner-extra-job",
        "owner-scope",
        "owner-dispatch-twice",
        "owner-receipt-always",
        "worker-or",
        "worker-scope",
        "worker-always",
        "worker-no-preflight",
        "worker-upload-all",
        "worker-early-env",
        "worker-unbound-checkout",
        "worker-extra-step",
        "worker-extra-event",
    ],
)
def test_candidate_drift_rejected_even_before_cutover(tmp_path: Path, drift: str) -> None:
    root = _candidate(tmp_path)
    owner = _workflow(root, OWNER)
    worker = _workflow(root, WORKER)
    jobs = owner["jobs"]
    verify = worker["jobs"]["verify-tagged-request"]
    publish = worker["jobs"]["publish-tagged-pypi"]
    if drift == "owner-or":
        jobs["manifest"]["if"] += " || true"
    elif drift == "owner-queue":
        owner["concurrency"]["group"] = "unrelated"
    elif drift == "owner-extra-job":
        jobs["another"] = copy.deepcopy(jobs["dispatch"])
    elif drift == "owner-scope":
        jobs["manifest"]["permissions"]["actions"] = "write"
    elif drift == "owner-dispatch-twice":
        jobs["dispatch"]["steps"][-1]["run"] += "\ngh api -X POST another"
    elif drift == "owner-receipt-always":
        jobs["receipt"]["if"] = "always()"
    elif drift == "worker-or":
        verify["if"] += " || true"
    elif drift == "worker-scope":
        publish["permissions"]["contents"] = "write"
    elif drift == "worker-always":
        publish["if"] = "always()"
    elif drift == "worker-no-preflight":
        publish.pop("needs")
    elif drift == "worker-upload-all":
        publish["steps"][3]["with"]["packages-dir"] = "worker-private/dist"
    elif drift == "worker-early-env":
        verify["environment"] = "pypi"
    elif drift == "worker-unbound-checkout":
        verify["steps"][0]["with"]["ref"] = "main"
    elif drift == "worker-extra-step":
        publish["steps"].append({"run": "echo unreviewed"})
    else:
        worker[True]["push"] = {}
    _write(root, OWNER, owner)
    _write(root, WORKER, worker)
    assert any("tagged Python" in error for error in validate_cutover(root))


def test_draft_mode_rejects_legacy_python_jobs_and_events(tmp_path: Path) -> None:
    root = _candidate(tmp_path)
    _future(root)
    shutil.copy2(ROOT / ".github/workflows" / WORKER, root / ".github/workflows" / WORKER)
    assert any("tagged Python" in error for error in validate_cutover(root))


def test_draft_mode_rejects_second_python_callee(tmp_path: Path) -> None:
    root = _candidate(tmp_path)
    _future(root)
    with (root / ".github/workflows/publish-release.yml").open("a") as stream:
        stream.write(
            "  second-python:\n"
            "    needs: authorize\n"
            "    if: needs.authorize.outputs.approved == 'true'\n"
            "    uses: ./.github/workflows/publish-python.yml\n"
        )
    assert any("tagged Python" in error for error in validate_cutover(root))


@pytest.mark.parametrize(
    "filename,job,index",
    [
        (OWNER, "manifest", 2),
        (OWNER, "dispatch", 2),
        (OWNER, "request", 2),
        (OWNER, "receipt", 2),
        (WORKER, "verify-tagged-request", 2),
        (WORKER, "publish-tagged-pypi", 2),
        (WORKER, "publish-tagged-pypi", 4),
    ],
)
def test_exact_shell_entrypoints_reject_ignored_failure(
    tmp_path: Path, filename, job, index
) -> None:
    root = _candidate(tmp_path)
    doc = _workflow(root, filename)
    step = doc["jobs"][job]["steps"][index]
    step["run"] = step["run"].replace("set -euo pipefail", "set +e", 1)
    _write(root, filename, doc)
    assert any("tagged Python" in error for error in validate_cutover(root))


@pytest.mark.parametrize("missing", [OWNER, WORKER])
def test_partial_candidate_removal_never_falls_back_to_legacy(tmp_path: Path, missing: str) -> None:
    root = _candidate(tmp_path)
    (root / ".github/workflows" / missing).unlink()
    assert any("tagged Python" in error for error in validate_cutover(root))


def test_immutable_action_updates_are_not_second_pins(tmp_path: Path) -> None:
    root = _candidate(tmp_path)
    worker = _workflow(root, WORKER)
    step = worker["jobs"]["verify-tagged-request"]["steps"][0]
    step["uses"] = "actions/checkout@" + "a" * 40
    _write(root, WORKER, worker)
    assert validate_cutover(root) == []
    step["uses"] = "actions/checkout@main"
    _write(root, WORKER, worker)
    assert any("tagged Python" in error for error in validate_cutover(root))


@pytest.mark.parametrize(("job", "timeout"), [("receipt", 30), ("receipt", 120), ("manifest", 60)])
def test_owner_wait_budget_must_match_reviewed_job_timeout(tmp_path, job, timeout) -> None:
    root = _candidate(tmp_path)
    owner = _workflow(root, OWNER)
    owner["jobs"][job]["timeout-minutes"] = timeout
    _write(root, OWNER, owner)
    assert any("tagged Python" in error for error in validate_cutover(root))


@pytest.mark.parametrize("expression", [None, "literal-value", "${{ secrets.OTHER }}"])
def test_runtime_credential_binding_rejects_unreviewed_expression(expression: str | None) -> None:
    from scripts.check_tagged_python_cutover import require_runtime_environment

    with pytest.raises(ValueError, match="environment"):
        require_runtime_environment({"GH_TOKEN": expression}, {})


@pytest.mark.parametrize("environment", [None, {}, {"UNREVIEWED": "1"}])
def test_runtime_credential_binding_rejects_missing_environment(environment: object) -> None:
    from scripts.check_tagged_python_cutover import require_runtime_environment

    with pytest.raises(ValueError, match="environment"):
        require_runtime_environment(environment, {})


def test_runtime_credential_binding_cannot_be_overridden_by_extra_environment() -> None:
    from scripts.check_tagged_python_cutover import require_runtime_environment

    runtime_expression = "${{ github.token }}"
    binding = {"GH_TOKEN": runtime_expression}
    require_runtime_environment(binding, {})
    with pytest.raises(ValueError, match="environment"):
        require_runtime_environment(binding, binding)
    with pytest.raises(ValueError, match="environment"):
        require_runtime_environment({**binding, "UNREVIEWED": "1"}, {})
    assert list(binding) == ["GH_TOKEN"]
