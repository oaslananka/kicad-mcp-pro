"""Fail closed when a draft-first release cutover is only partially wired.

This validates *necessary* workflow boundaries, not runtime publication readiness.
The existing published-first release flow remains permitted until the complete
draft-first migration passes the protected workflow policy.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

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


def _events(workflow: Path) -> dict[str, Any]:
    # PyYAML's YAML 1.1 resolver parses GitHub's 'on' key as boolean True.
    loader = _UniqueMappingLoader(workflow.read_text(encoding="utf-8"))
    try:
        document = loader.get_single_data()
    finally:
        loader.dispose()
    if isinstance(document, dict) and True in document and "on" in document:
        raise ValueError("duplicate GitHub workflow on event mapping")
    events = document.get(True, document.get("on")) if isinstance(document, dict) else None
    if not isinstance(events, dict):
        raise ValueError(f"{workflow.name}: missing workflow event mapping")
    return events


def _owner_concurrency_errors(root: Path) -> list[str]:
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
    return _owner_release_please_errors(jobs) + _owner_callee_errors(jobs)


def _job_dependencies(job: dict[str, Any]) -> set[str]:
    """Reject malformed GitHub job needs without coercing YAML values."""
    needs = job.get("needs")
    if isinstance(needs, str):
        return {needs}
    if isinstance(needs, list) and all(isinstance(item, str) for item in needs):
        return set(needs)
    return set()


def _authorized_reusable_call(job: dict[str, Any]) -> bool:
    """Require both the owner's approval and draft creation before publishing."""
    condition = job.get("if")
    approved = "needs.authorize.outputs.approved == 'true'"
    return (
        {"authorize", "publish"} <= _job_dependencies(job)
        and isinstance(condition, str)
        and condition.strip() in (approved, "$" + "{{ " + approved + " }}")
    )


def _owner_callee_errors(jobs: object) -> list[str]:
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
        if len(matches) != 1:
            errors.append(
                f"publish-release.yml: owner must call {ref} exactly once during draft cutover"
            )
        elif not _authorized_reusable_call(matches[0]):
            errors.append(
                f"publish-release.yml: owner must gate {ref} on "
                "needs.authorize.outputs.approved == 'true'"
            )
    return errors


def _release_please_steps(jobs: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Find draft creator Actions; refuse invalid job and step definitions."""
    locations: list[tuple[str, dict[str, Any]]] = []
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            raise ValueError("invalid owner job definition")
        steps = job.get("steps", [])
        if not isinstance(steps, list):
            raise ValueError("owner job steps must be a list")
        for step in steps:
            if not isinstance(step, dict):
                raise ValueError("invalid owner step")
            action = step.get("uses")
            if (
                isinstance(action, str)
                and action.split("@", 1)[0] == "googleapis/release-please-action"
            ):
                locations.append((job_name, step))
    return locations


def _owner_release_please_errors(jobs: object) -> list[str]:
    """Require one approved draft-creating owner step, never a skipped Release."""
    if not isinstance(jobs, dict):
        return ["publish-release.yml: owner jobs must be a mapping"]
    try:
        locations = _release_please_steps(jobs)
    except ValueError as exc:
        return [f"publish-release.yml: {exc}"]
    if len(locations) != 1 or locations[0][0] != "publish":
        return [
            "publish-release.yml: owner must create draft Releases with exactly "
            "one Release Please step in the gated publish job"
        ]
    publish = jobs.get("publish")
    if not isinstance(publish, dict):
        return ["publish-release.yml: missing gated release-creating job"]
    approval = "needs.authorize.outputs.approved == 'true'"
    if "authorize" not in _job_dependencies(publish) or publish.get("if") not in (
        approval,
        "$" + "{{ " + approval + " }}",
    ):
        return ["publish-release.yml: Release Please draft creator must await owner authorize"]
    options = locations[0][1].get("with")
    if not isinstance(options, dict) or options.get("skip-github-release") is not False:
        return [
            "publish-release.yml: draft-first Release Please must create draft "
            "Releases (skip-github-release: false)"
        ]
    return []


def _publisher_trigger_errors(root: Path) -> list[str]:
    """Require one explicit draft owner instead of automatic publisher events."""
    errors: list[str] = []
    # In draft-first mode a callee must not have its own manual publish entry
    # point. The trusted owner workflow owns manual recovery and serialization.
    allowed_events = {"workflow_call", "pull_request"}
    for filename in _PUBLISHERS:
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


def _strict_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Reject ambiguous Release Please keys instead of using last-key-wins."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate Release Please JSON key: {key}")
        result[key] = value
    return result


def _release_mode_errors(config: dict[str, Any]) -> list[str]:
    """Never interpret coercible booleans as a safe published/draft mode."""
    packages = config.get("packages")
    if not isinstance(packages, dict) or not packages:
        return ["release-please-config.json: packages must be a non-empty object"]
    choices = ("draft", "force-tag-creation", "skip-github-release")
    errors = []
    for label, settings in (("root", config), *packages.items()):
        if not isinstance(settings, dict):
            errors.append(f"release-please-config.json: invalid package settings: {label}")
            continue
        for name in choices:
            if name in settings and type(settings[name]) is not bool:
                errors.append(f"release-please-config.json: {label} {name} must be a boolean")
    return errors


def validate_cutover(root: Path, policy: dict[str, Any] | None = None) -> list[str]:
    """Reject a partial draft-first switch without changing release state."""
    try:
        config = json.loads(
            (root / "release-please-config.json").read_text(encoding="utf-8"),
            object_pairs_hook=_strict_json_object,
        )
    except (OSError, ValueError) as exc:
        return [f"release-please-config.json: cannot read draft cutover configuration: {exc}"]
    if not isinstance(config, dict):
        return ["release-please-config.json: root must be an object"]
    if mode_errors := _release_mode_errors(config):
        return mode_errors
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
    if all(draft is not True for draft, _ in modes):
        return []

    errors: list[str] = []
    if any(draft is not True or force is not True for draft, force in modes):
        errors.append(
            "draft cutover requires draft=true and force-tag-creation=true "
            "for every release-producing package, with no mixed-mode releases"
        )

    if any(
        settings.get("skip-github-release", config.get("skip-github-release")) is True
        for settings in config["packages"].values()
    ):
        errors.append(
            "draft cutover requires creating every package draft "
            "(skip-github-release must be false)"
        )

    errors.extend(_owner_concurrency_errors(root))
    errors.extend(_publisher_trigger_errors(root))
    errors.extend(_legacy_mutation_errors(root, policy))

    return errors
