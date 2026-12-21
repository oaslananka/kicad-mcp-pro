"""Transactional schematic plan/preview/apply/verify/rollback tools (issue #155).

Provides a plan-based transaction model over schematic edits so an agent can:

1. ``sch_plan_from_spec``  — turn a subcircuit spec into a stored, content-addressed plan;
2. ``sch_preview_plan``    — see the object changes a plan would make, without writing;
3. ``sch_apply_plan``      — checkpoint the schematic, then apply the plan's net labels;
4. ``sch_verify_plan``     — verify the applied changes (connectivity) and report ERC status;
5. ``sch_rollback_plan``   — restore the schematic from the checkpoint.

Mutations go through the project's atomic, validating ``transactional_write`` and are
guarded by a file checkpoint, so a failed or unwanted apply is always recoverable.
Net labels are applied directly (no library dependency); symbol placement is recorded
in the plan/preview and is expected to reuse ``sch_add_symbol`` as a follow-up.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer as FastMCP

from ..config import get_config
from ..discovery import find_kicad_version
from ..export.output_safety import (
    project_state_dir,
    require_safe_export_file,
    write_export_text,
)
from ..models import sch_transaction as txn
from ..path_safety import resolve_under
from .metadata import headless_compatible


def _plans_dir() -> Path:
    cfg = get_config()
    if cfg.project_dir is None:
        raise ValueError("No active project is configured. Call kicad_set_project() first.")
    return project_state_dir(cfg.project_dir, ".kicad-mcp", "plans")


def _plan_path(plan_id: str) -> Path:
    if not re.fullmatch(r"plan_[0-9a-f]{12}", plan_id):
        raise ValueError("Invalid schematic plan ID.")
    return require_safe_export_file(
        resolve_under(_plans_dir(), f"{plan_id}.json", allow_absolute=False)
    )


def _load_stored(plan_id: str) -> txn.StoredPlan | None:
    path = _plan_path(plan_id)
    if not path.exists():
        return None
    stored = txn.StoredPlan.from_dict(json.loads(path.read_text(encoding="utf-8")))
    if stored.plan.plan_id != plan_id:
        raise ValueError("Stored schematic plan ID does not match its filename.")
    return stored


def _save_stored(stored: txn.StoredPlan) -> None:
    write_export_text(
        _plan_path(stored.plan.plan_id),
        json.dumps(stored.as_dict(), indent=2, ensure_ascii=False),
    )


def _active_schematic() -> Path:
    from .schematic import project_schematic_files

    files = project_schematic_files()
    cfg = get_config()
    if cfg.project_file is not None:
        stem = cfg.project_file.stem
        for candidate in files:
            if candidate.stem == stem:
                return candidate
    return files[0]


def _label_identity(name: str, x: float, y: float) -> tuple[str, float, float]:
    """Normalize one label instance to the same coordinate precision as connectivity groups."""
    return (name, round(float(x), 4), round(float(y), 4))


@headless_compatible
def sch_plan_from_spec(spec_json: str) -> str:
    """Create a stored schematic change plan from a JSON spec (no write).

    The spec describes a small subcircuit as ``components`` (reference + lib_id,
    optional value/footprint) and ``labels`` (text + x/y) plus optional ``nets``
    and ``title``. Returns the content-addressed ``plan_id`` to use with the
    preview/apply/verify/rollback tools.
    """
    try:
        spec = json.loads(spec_json)
    except json.JSONDecodeError as exc:
        return json.dumps({"error": f"spec_json is not valid JSON: {exc}"})
    try:
        plan = txn.plan_from_spec(spec)
    except txn.PlanValidationError as exc:
        return json.dumps({"error": str(exc)})
    stored = txn.StoredPlan(plan=plan)
    _save_stored(stored)
    return json.dumps(
        {
            "plan_id": plan.plan_id,
            "title": plan.title,
            "status": stored.status,
            "change_count": len(txn.plan_changes(plan)),
        },
        indent=2,
    )


@headless_compatible
def sch_preview_plan(plan_id: str) -> str:
    """Return the object changes a plan would make, without writing anything."""
    stored = _load_stored(plan_id)
    if stored is None:
        return json.dumps({"error": f"No plan found with id '{plan_id}'."})
    return json.dumps(
        {
            "plan_id": plan_id,
            "status": stored.status,
            "changes": txn.plan_changes(stored.plan),
        },
        indent=2,
    )


@headless_compatible
def sch_apply_plan(plan_id: str) -> str:
    """Checkpoint the schematic, then apply the plan's net labels.

    Copies every schematic file into a per-plan checkpoint before mutating, so
    ``sch_rollback_plan`` can fully restore the prior state. The label insertion
    runs through the project's atomic, validating writer.
    """
    from .schematic import project_schematic_files, transactional_write

    stored = _load_stored(plan_id)
    if stored is None:
        return json.dumps({"error": f"No plan found with id '{plan_id}'."})
    if stored.status == "applied":
        return json.dumps(
            {"plan_id": plan_id, "status": "applied", "note": "Plan was already applied."}
        )

    checkpoint_dir = resolve_under(_plans_dir(), f"{plan_id}/checkpoint", allow_absolute=False)
    cfg = get_config()
    if cfg.project_dir is None:
        raise ValueError("No active project is configured.")
    root = cfg.project_dir.resolve()
    backed_up: list[str] = []
    for sch_file in project_schematic_files():
        relative = sch_file.resolve().relative_to(root).as_posix()
        source = cfg.resolve_within_project(relative, allow_absolute=False)
        destination = resolve_under(checkpoint_dir, relative, allow_absolute=False)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        backed_up.append(relative)

    active = _active_schematic()
    labels = stored.plan.labels

    def _mutator(text: str) -> str:
        return txn.insert_labels(text, labels)

    if labels:
        transactional_write(_mutator, active)

    applied = txn.StoredPlan(
        plan=stored.plan,
        status="applied",
        checkpoint_dir=str(checkpoint_dir),
        applied_files=tuple(backed_up),
    )
    _save_stored(applied)
    return json.dumps(
        {
            "plan_id": plan_id,
            "status": "applied",
            "labels_added": len(labels),
            "checkpoint": str(checkpoint_dir),
            "note": (
                "Net labels applied; symbol placement (if any) is recorded in the "
                "plan and should be applied with sch_add_symbol."
            ),
        },
        indent=2,
    )


def _find_unconnected_labels(
    labels: tuple[txn.PlannedLabel, ...],
    missing_label_identities: set[tuple[str, float, float]],
    groups: list[dict[str, Any]],
) -> list[str]:
    """Find plan labels that are missing or not properly connected in schematic groups."""
    unconnected: list[str] = []
    for label in labels:
        label_identity = _label_identity(label.text, label.x, label.y)
        if label_identity in missing_label_identities:
            continue
        planned_point = label_identity[1:]
        matching_groups = [
            group
            for group in groups
            if label.text in group.get("names", [])
            and planned_point
            in {
                (round(float(point[0]), 4), round(float(point[1]), 4))
                for point in group.get("points", [])
            }
        ]
        if not matching_groups or all(
            not group.get("pins") and len(group.get("points", [])) == 1 for group in matching_groups
        ):
            unconnected.append(label.text)
    return unconnected


@headless_compatible
def sch_verify_plan(plan_id: str) -> str:
    """Verify an applied plan against the schematic; report ERC availability.

    Verification fails closed when planned labels or components are absent,
    planned labels are unattached, or connectivity analysis cannot complete.
    Full ERC is declared explicitly as available or unavailable rather than
    silently skipped — run ``run_erc()`` for the full electrical gate.
    """
    stored = _load_stored(plan_id)
    if stored is None:
        return json.dumps({"error": f"No plan found with id '{plan_id}'."})
    if stored.status != "applied":
        return json.dumps(
            {"plan_id": plan_id, "status": stored.status, "note": "Plan is not applied yet."}
        )

    from .schematic import build_connectivity_groups, parse_schematic_file

    active = _active_schematic()
    parsed = parse_schematic_file(active)
    placed_label_identities = {
        _label_identity(
            str(label.get("name", "")),
            float(label.get("x", 0.0)),
            float(label.get("y", 0.0)),
        )
        for label in parsed.get("labels", [])
    }
    missing_label_identities = {
        _label_identity(label.text, label.x, label.y)
        for label in stored.plan.labels
        if _label_identity(label.text, label.x, label.y) not in placed_label_identities
    }
    missing_labels = [
        label.text
        for label in stored.plan.labels
        if _label_identity(label.text, label.x, label.y) in missing_label_identities
    ]
    placed_references = {str(symbol.get("reference", "")) for symbol in parsed.get("symbols", [])}
    missing_components = [
        component.reference
        for component in stored.plan.components
        if component.reference not in placed_references
    ]

    unconnected_labels: list[str] = []
    connectivity_error: str | None = None
    if stored.plan.labels:
        try:
            groups = build_connectivity_groups(active)
        except (OSError, RuntimeError, ValueError) as exc:
            connectivity_error = str(exc)
        else:
            unconnected_labels = _find_unconnected_labels(
                stored.plan.labels, missing_label_identities, groups
            )

    connectivity = (
        "pass"
        if not missing_labels
        and not missing_components
        and not unconnected_labels
        and connectivity_error is None
        else "fail"
    )

    configured_cli = get_config().kicad_cli
    erc_available = (
        configured_cli.is_file() or shutil.which(str(configured_cli)) is not None
    ) and find_kicad_version(configured_cli) is not None
    erc_status = "available" if erc_available else "unavailable"
    erc_note = (
        "Run run_erc() for the full electrical rules check."
        if erc_available
        else "Configured kicad-cli is unavailable; check KICAD_MCP_KICAD_CLI."
    )

    return json.dumps(
        {
            "plan_id": plan_id,
            "connectivity": connectivity,
            "missing_labels": missing_labels,
            "missing_components": missing_components,
            "unconnected_labels": unconnected_labels,
            "connectivity_error": connectivity_error,
            "erc": erc_status,
            "erc_note": erc_note,
        },
        indent=2,
    )


@headless_compatible
def sch_rollback_plan(plan_id: str) -> str:
    """Restore the schematic from a plan's checkpoint, undoing the apply."""
    stored = _load_stored(plan_id)
    if stored is None:
        return json.dumps({"error": f"No plan found with id '{plan_id}'."})
    if stored.status != "applied" or not stored.checkpoint_dir:
        return json.dumps(
            {"plan_id": plan_id, "status": stored.status, "note": "Nothing to roll back."}
        )

    from .schematic import project_schematic_files

    checkpoint_dir = resolve_under(_plans_dir(), f"{plan_id}/checkpoint", allow_absolute=False)
    cfg = get_config()
    if cfg.project_dir is None:
        return json.dumps({"error": "No active project is configured."})
    root = cfg.project_dir.resolve()
    current = {path.resolve().relative_to(root).as_posix() for path in project_schematic_files()}
    if set(stored.applied_files) != current or len(stored.applied_files) != len(current):
        raise ValueError("Checkpoint does not match the current schematic hierarchy.")
    copies: list[tuple[Path, Path]] = []
    for name in stored.applied_files:
        source = resolve_under(checkpoint_dir, name, allow_absolute=False)
        destination = cfg.resolve_within_project(name, allow_absolute=False)
        if not source.is_file() or not destination.is_file():
            raise ValueError("Schematic checkpoint is incomplete.")
        copies.append((source, destination))
    for source, destination in copies:
        shutil.copy2(source, destination)
    restored = list(stored.applied_files)

    rolled_back = txn.StoredPlan(
        plan=stored.plan,
        status="rolled_back",
        checkpoint_dir=stored.checkpoint_dir,
        applied_files=stored.applied_files,
    )
    _save_stored(rolled_back)
    return json.dumps(
        {"plan_id": plan_id, "status": "rolled_back", "restored_files": restored}, indent=2
    )


def register(mcp: FastMCP) -> None:
    """Register transactional schematic plan tools."""
    mcp.tool()(sch_plan_from_spec)
    mcp.tool()(sch_preview_plan)
    mcp.tool()(sch_apply_plan)
    mcp.tool()(sch_verify_plan)
    mcp.tool()(sch_rollback_plan)
