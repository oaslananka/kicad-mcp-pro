"""Fail closed when a draft-first release cutover is only partially wired.

This validates *necessary* workflow boundaries, not runtime publication readiness.
The existing published-first release flow remains permitted until the complete
draft-first migration passes the protected workflow policy.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

if TYPE_CHECKING or __package__:
    from scripts.check_tagged_python_cutover import (
        OWNER,
        WORKER,
        WORKER_JOBS,
        validate_tagged_python,
    )
else:  # Direct script invocation.
    from check_tagged_python_cutover import OWNER, WORKER, WORKER_JOBS, validate_tagged_python

_GITHUB_DIR = ".github"

# These jobs currently publish via release:published or tag push. In draft-first
# mode they must become owner-invoked reusable workflows, not autonomous writers.
_PUBLISHERS = (
    "publish-python.yml",
    "publish-npm.yml",
    "publish-mcpb.yml",
    "publish-protocol-schemas.yml",
    "publish-kicad-pcm.yml",
    "publish-mcp-container.yml",
    "publish-mcp-registry.yml",
)


class _UniqueMappingLoader(yaml.SafeLoader):
    """Preserve safe YAML construction while rejecting duplicate mappings."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        self.flatten_mapping(node)
        keys: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in keys:
                raise ValueError(f"duplicate YAML mapping key: {key!r}")
            keys.add(key)
        return super().construct_mapping(node, deep=deep)


def _load_workflow(workflow: Path) -> dict[Any, Any]:
    # PyYAML's YAML 1.1 resolver parses GitHub's 'on' key as boolean True.
    loader = _UniqueMappingLoader(workflow.read_text(encoding="utf-8"))
    try:
        document = loader.get_single_data()
    finally:
        loader.dispose()
    if isinstance(document, dict) and True in document and "on" in document:
        raise ValueError("duplicate GitHub workflow on event mapping")
    if not isinstance(document, dict):
        raise ValueError(f"{workflow.name}: missing workflow mapping")
    return document


def _events(workflow: Path) -> dict[str, Any]:
    document = _load_workflow(workflow)
    events = document.get(True, document.get("on"))
    if not isinstance(events, dict):
        raise ValueError(f"{workflow.name}: missing workflow event mapping")
    return events


def _owner_concurrency_errors(root: Path, *, tagged_python: bool = False) -> list[str]:
    """Require one non-cancelling owner queue across release attempts.

    This validates configuration, not ownership of a live Actions lock.
    """
    path = root / _GITHUB_DIR / "workflows" / "publish-release.yml"
    try:
        loader = _UniqueMappingLoader(path.read_text(encoding="utf-8"))
        try:
            document = loader.get_single_data()
        finally:
            loader.dispose()
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return [f"publish-release.yml: owner concurrency cannot be verified: {exc}"]
    if not isinstance(document, dict):
        return ["publish-release.yml: owner concurrency requires a workflow mapping"]

    concurrency = document.get("concurrency")
    required_group = "publish-release-${{ github.repository }}"
    if (
        not isinstance(concurrency, dict)
        or concurrency.get("group") != required_group
        or concurrency.get("cancel-in-progress") is not False
        or concurrency.get("queue") != "max"
    ):
        return [
            "publish-release.yml: owner concurrency requires a repository-wide "
            "stable publish-release group, cancel-in-progress=false and queue=max"
        ]
    jobs = document.get("jobs")
    return _owner_release_please_errors(jobs) + _owner_callee_errors(
        jobs, tagged_python=tagged_python
    )


def _requires_owner_approval(job: dict[str, Any]) -> bool:
    """Require the owner's positive gate before executing a child publisher."""
    needs = job.get("needs")
    if isinstance(needs, str):
        dependencies = {needs}
    elif isinstance(needs, list) and all(isinstance(item, str) for item in needs):
        dependencies = set(needs)
    else:
        return False
    condition = job.get("if")
    approved = "needs.authorize.outputs.approved == 'true'"
    return (
        "authorize" in dependencies
        and isinstance(condition, str)
        and condition.strip() in (approved, "${{ " + approved + " }}")
    )


def _owner_callee_errors(jobs: object, *, tagged_python: bool = False) -> list[str]:
    """Require each reviewed family call to depend on owner approval.

    This is a necessary offline cutover gate, not a runtime lock or proof
    that a privileged publication actually completed.
    """
    if not isinstance(jobs, dict):
        return ["publish-release.yml: owner must call all draft family workflows"]
    calls: dict[str, list[dict[str, Any]]] = {}
    for job in jobs.values():
        if isinstance(job, dict) and isinstance(job.get("uses"), str):
            calls.setdefault(job["uses"], []).append(job)
    errors: list[str] = []
    for publisher in _PUBLISHERS:
        ref = f"./.github/workflows/{publisher}"
        matches = calls.get(ref, [])
        if tagged_python and publisher == WORKER:
            if matches:
                errors.append(
                    "publish-release.yml: tagged Python must not also be a reusable callee"
                )
            continue
        if len(matches) != 1:
            errors.append(
                f"publish-release.yml: owner must call {ref} exactly once during draft cutover"
            )
        elif not _requires_owner_approval(matches[0]):
            errors.append(
                f"publish-release.yml: owner must gate {ref} on "
                "needs.authorize.outputs.approved == 'true'"
            )
    return errors


def _release_please_step_error(step: object) -> str | None:
    if not isinstance(step, dict):
        return "publish-release.yml: invalid owner step"
    action = step.get("uses")
    if not isinstance(action, str) or action.split("@", 1)[0] != "googleapis/release-please-action":
        return None
    options = step.get("with")
    setting = options.get("skip-github-release") if isinstance(options, dict) else None
    if setting is True or setting == "true":
        return None
    return (
        "publish-release.yml: draft-first Release Please must disable "
        "early publish with skip-github-release=true"
    )


def _owner_release_please_errors(jobs: object) -> list[str]:
    """Reject early publication; tag creation needs separate owner acceptance."""
    if not isinstance(jobs, dict):
        return ["publish-release.yml: owner jobs must be a mapping"]
    errors: list[str] = []
    for job in jobs.values():
        if not isinstance(job, dict):
            return ["publish-release.yml: invalid owner job definition"]
        steps = job.get("steps", [])
        if not isinstance(steps, list):
            return ["publish-release.yml: owner job steps must be a list"]
        for step in steps:
            if error := _release_please_step_error(step):
                errors.append(error)
    return errors


def _publisher_trigger_errors(root: Path, *, tagged_python: bool = False) -> list[str]:
    """Require one explicit draft owner instead of automatic publisher events."""
    errors: list[str] = []
    # In draft-first mode a callee must not have its own manual publish entry
    # point. The trusted owner workflow owns manual recovery and serialization.
    allowed_events = {"workflow_call", "pull_request"}
    for filename in _PUBLISHERS:
        if tagged_python and filename == WORKER:
            continue  # The exact tagged route is checked separately.
        path = root / _GITHUB_DIR / "workflows" / filename
        try:
            events = _events(path)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            errors.append(f"{filename}: {exc}")
            continue
        if "workflow_call" not in events:
            errors.append(f"{filename}: draft-first publishers require workflow_call")
        for event in sorted(set(events) - allowed_events):
            errors.append(f"{filename}: remove autonomous {event} trigger before draft cutover")
    return errors


def _contents_write_possible(permissions: object) -> bool:
    """Unknown permission declarations cannot establish read-only contents."""
    if permissions is None or permissions == "read-all":
        return False
    if not isinstance(permissions, dict):
        return True
    return permissions.get("contents") not in (None, "read", "none")


def _maintenance_gate_valid(jobs: dict[str, Any], operation: str) -> bool:
    gate = jobs.get(f"authorize-{operation}")
    outputs = {"approved": "${{ steps.gate.outputs.approved }}"}
    if operation == "dependencies":
        outputs["source"] = "${{ steps.gate.outputs.source }}"
    return (
        isinstance(gate, dict)
        and gate.get("if") == f"inputs.operation == '{operation}'"
        and gate.get("permissions") == {"contents": "read"}
        and gate.get("outputs") == outputs
    )


def _prepare_app_scope(
    name: object, job: dict[str, Any], *, gate_valid: bool
) -> dict[str, str] | None:
    """Only the two reviewed direct preparation jobs may use this distinct gate."""
    if not gate_valid or "uses" in job:
        return None
    approval = "needs.authorize-prepare.outputs.approved == 'true'"
    if name == "release" and job.get("needs") == "authorize-prepare" and job.get("if") == approval:
        return {"permission-contents": "write", "permission-pull-requests": "write"}
    if (
        name == "sync"
        and job.get("needs") == ["authorize-prepare", "release", "generate"]
        and job.get("if") == approval + " && needs.generate.outputs.changed == 'true'"
    ):
        return {"permission-contents": "write", "permission-pull-requests": "read"}
    return None


def _app_token_error(
    step: object, *, authorized_owner: bool, maintenance_scope: dict[str, str] | None
) -> str | None:
    if not isinstance(step, dict):
        return "invalid step"
    action = step.get("uses")
    if (
        not isinstance(action, str)
        or action.split("@", 1)[0].lower() != "actions/create-github-app-token"
    ):
        return None
    options = step.get("with")
    if not isinstance(options, dict) or options.get("permission-contents") not in (
        "read",
        "write",
    ):
        return "App token must request an explicit contents scope"
    permissions = {
        key: access
        for key, access in options.items()
        if isinstance(key, str) and key.startswith("permission-")
    }
    if any(access not in ("read", "write") for access in permissions.values()):
        return "App token permission must be literal read or write"
    if maintenance_scope is not None:
        if permissions != maintenance_scope or "owner" in options or "repositories" in options:
            return "maintenance App token must use the exact reviewed repository scopes"
        return None
    if not authorized_owner and any(access == "write" for access in permissions.values()):
        return "App write token must be minted by an authorized owner job"
    return None


def _writer_job_errors(
    workflow: Path,
    job_name: object,
    job: object,
    *,
    owner: bool,
    prepare_gate: bool,
    dependency_gate: bool,
) -> list[str]:
    context = f"{workflow.name}: exclusive writer: {job_name}"
    if not isinstance(job, dict):
        return [f"{context}: invalid job"]
    reserved_maintenance = owner and job_name in ("release", "sync", "submit-dependencies")
    authorized_owner = (
        owner and not reserved_maintenance and "uses" not in job and _requires_owner_approval(job)
    )
    maintenance_scope = _prepare_app_scope(job_name, job, gate_valid=owner and prepare_gate)
    if (
        owner
        and dependency_gate
        and job_name == "submit-dependencies"
        and "uses" not in job
        and job.get("needs") == "authorize-dependencies"
        and job.get("if") == "needs.authorize-dependencies.outputs.approved == 'true'"
    ):
        maintenance_scope = {"permission-contents": "write"}

    errors: list[str] = []
    if _contents_write_possible(job.get("permissions")) and not authorized_owner:
        errors.append(f"{context}: contents write requires a positively gated owner job")
    if job.get("secrets") == "inherit":
        errors.append(f"{context}: replace inherited secrets with explicit reviewed inputs")
    steps = job.get("steps", [])
    if not isinstance(steps, list):
        return errors + [f"{context}: invalid steps"]
    for step in steps:
        if problem := _app_token_error(
            step, authorized_owner=authorized_owner, maintenance_scope=maintenance_scope
        ):
            errors.append(f"{context}: {problem}")
    return errors


def _exclusive_writer_errors(root: Path) -> list[str]:
    """Check necessary workflow credential boundaries, not a live writer lock.

    Review of arbitrary scripts, explicit secret bindings, installation scopes
    and live owner serialization remains mandatory. Never infer publication
    authorization from this static inventory.
    """
    return [
        error
        for path in sorted((root / _GITHUB_DIR / "workflows").glob("*.y*ml"))
        for error in _workflow_writer_errors(path)
    ]


def _workflow_writer_errors(path: Path) -> list[str]:
    try:
        loader = _UniqueMappingLoader(path.read_text(encoding="utf-8"))
        try:
            workflow = loader.get_single_data()
        finally:
            loader.dispose()
    except (OSError, ValueError, yaml.YAMLError):
        return [f"{path.name}: exclusive writer: invalid workflow"]
    if not isinstance(workflow, dict):
        return [f"{path.name}: exclusive writer: invalid workflow mapping"]
    errors: list[str] = []
    if _contents_write_possible(workflow.get("permissions")):
        errors.append(f"{path.name}: exclusive writer: workflow-wide contents write")
    jobs = workflow.get("jobs", {})
    if not isinstance(jobs, dict):
        return errors + [f"{path.name}: exclusive writer: invalid jobs"]
    owner = path.name == "publish-release.yml"
    if owner and not isinstance(jobs.get("authorize"), dict):
        errors.append(f"{path.name}: exclusive writer: missing authorize job")
    prepare_gate = owner and _maintenance_gate_valid(jobs, "prepare")
    dependency_gate = owner and _maintenance_gate_valid(jobs, "dependencies")
    for name, job in jobs.items():
        errors.extend(
            _writer_job_errors(
                path,
                name,
                job,
                owner=owner,
                prepare_gate=prepare_gate,
                dependency_gate=dependency_gate,
            )
        )
    return errors


def _legacy_mutation_errors(root: Path, policy: dict[str, Any] | None) -> list[str]:
    """Use the same effective release mutation allowlist as the policy validator."""
    if policy is None:
        try:
            policy = json.loads(
                (root / _GITHUB_DIR / "actions-policy.json").read_text(encoding="utf-8")
            )
        except (OSError, ValueError) as exc:
            return [f"draft cutover cannot read release mutation policy: {exc}"]
    if not isinstance(policy, dict):
        return ["draft cutover: release mutation policy must be an object"]
    mutations = policy.get("release_asset_mutations", [])
    if not isinstance(mutations, list):
        return ["draft cutover: release_asset_mutations must be a list"]
    if mutations:
        return ["draft cutover requires retiring all legacy published-release mutation allowances"]
    return []


def _tagged_python_boundary(root: Path, *, draft: bool) -> tuple[bool, list[str]]:
    workflows = root / _GITHUB_DIR / "workflows"
    owner_path = workflows / OWNER
    worker_path = workflows / WORKER
    # Absence of both routes is the historical reusable-only model. A partial
    # deletion of the new route must not silently fall back to that model.
    try:
        worker = _load_workflow(worker_path) if worker_path.exists() else {}
    except (OSError, ValueError, yaml.YAMLError) as exc:
        if owner_path.exists():
            return True, [f"{WORKER}: tagged Python: {exc}"]
        return False, []
    jobs = worker.get("jobs")
    present = owner_path.exists() or (isinstance(jobs, dict) and bool(WORKER_JOBS & jobs.keys()))
    if not present:
        return False, []
    try:
        owner = _load_workflow(owner_path)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return True, [f"{OWNER}: tagged Python: {exc}"]
    return True, validate_tagged_python(owner, worker, draft=draft)


def validate_cutover(root: Path, policy: dict[str, Any] | None = None) -> list[str]:
    """Reject a partial draft-first switch without changing release state."""
    try:
        config = json.loads((root / "release-please-config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"release-please-config.json: cannot read draft cutover configuration: {exc}"]
    if not isinstance(config, dict) or not isinstance(config.get("packages"), dict):
        return ["release-please-config.json: packages must be an object"]
    packages = [
        (path, settings)
        for path, settings in config["packages"].items()
        if isinstance(settings, dict)
        and settings.get("skip-github-release", config.get("skip-github-release")) is not True
    ]
    if not packages:
        return ["release-please-config.json: no release-producing packages"]

    modes = [
        (
            settings.get("draft", config.get("draft", False)),
            settings.get("force-tag-creation", config.get("force-tag-creation", False)),
        )
        for _, settings in packages
    ]
    # No change in behavior for the current published-first, tagged Release path.
    draft_enabled = any(draft is True for draft, _ in modes)
    tagged_python, errors = _tagged_python_boundary(root, draft=draft_enabled)
    if not draft_enabled:
        return errors

    if any(draft is not True or force is not True for draft, force in modes):
        errors.append(
            "draft cutover requires draft=true and force-tag-creation=true "
            "for every release-producing package, with no mixed-mode releases"
        )

    errors.extend(_owner_concurrency_errors(root, tagged_python=tagged_python))
    errors.extend(_publisher_trigger_errors(root, tagged_python=tagged_python))
    errors.extend(_legacy_mutation_errors(root, policy))
    errors.extend(_exclusive_writer_errors(root))

    return errors


def require_draft_first(root: Path) -> None:
    """Positive static prerequisite for future owner uploads, not a runtime lock."""
    try:
        config = json.loads((root / "release-please-config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("draft-first configuration cannot be verified") from exc
    packages = config.get("packages") if isinstance(config, dict) else None
    if (
        not isinstance(packages, dict)
        or not packages
        or not all(isinstance(settings, dict) for settings in packages.values())
    ):
        raise ValueError("draft-first package configuration is invalid")
    active = [
        settings
        for settings in packages.values()
        if settings.get("skip-github-release", config.get("skip-github-release")) is not True
    ]
    if not active or any(
        settings.get("draft", config.get("draft")) is not True
        or settings.get("force-tag-creation", config.get("force-tag-creation")) is not True
        for settings in active
    ):
        raise ValueError("draft-first publication is not explicitly enabled for all families")
    problems = validate_cutover(root)
    if problems:
        raise ValueError("draft-first cutover incomplete: " + "; ".join(problems))
