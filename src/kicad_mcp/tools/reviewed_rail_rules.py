"""Saved-board verification and atomic publication of reviewed rail rules."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from sexpdata import loads  # type: ignore[import-untyped]

from ..config import get_config
from ..path_safety import resolve_under
from ..routing.board_constraints import ReviewedRailConstraint, RuleBatch
from ..utils.dru import SExprNode, iter_rule_nodes, parse_dru, rule_name
from ..utils.metadata_write import atomic_metadata_write, serialized_metadata_write

_MAX_BOARD_BYTES = 32 * 1024 * 1024
_MAX_RULE_BYTES = 2 * 1024 * 1024


def _read_bounded(path: Path, limit: int) -> bytes:
    if not path.is_file():
        raise ValueError("Expected a regular saved project file.")
    with path.open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Saved file exceeds supported size limit.")
    return raw


def _children(node: list[object], tags: set[str]) -> list[list[object]]:
    return [
        child for child in node[1:] if isinstance(child, list) and child and str(child[0]) in tags
    ]


def _board_net_names(board: list[object]) -> set[str]:
    """Read only actual net declarations and native copper-item net references."""
    nodes = _children(board, {"segment", "arc", "via", "zone"})
    for footprint in _children(board, {"footprint", "module"}):
        nodes.extend(_children(footprint, {"pad", "zone"}))
    references = _children(board, {"net"})
    for node in nodes:
        references.extend(_children(node, {"net", "net_name"}))
    return {
        ref[-1] for ref in references if len(ref) in (2, 3) and isinstance(ref[-1], str) and ref[-1]
    }


def _saved_board(digest: str | None = None) -> tuple[Path, str, set[str], set[str]]:
    cfg = get_config()
    if cfg.project_dir is None or cfg.pcb_file is None:
        raise ValueError("Select a project with a saved PCB first.")
    if digest is not None and not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Provide a lowercase saved PCB SHA256.")
    pcb = resolve_under(cfg.project_dir, cfg.pcb_file)
    if pcb.suffix != ".kicad_pcb":
        raise ValueError("Selected board is not a .kicad_pcb file.")
    raw = _read_bounded(pcb, _MAX_BOARD_BYTES)
    actual = hashlib.sha256(raw).hexdigest()
    if digest is not None and actual != digest:
        raise ValueError("Saved PCB SHA256 differs; inspect the selected board again.")
    try:
        board = loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ValueError("Cannot parse the selected saved PCB.") from exc
    if not isinstance(board, list) or not board or str(board[0]) != "kicad_pcb":
        raise ValueError("Invalid saved PCB root.")
    layers = {
        layer[1]
        for node in board[1:]
        if isinstance(node, list) and node and str(node[0]) == "layers"
        for layer in node[1:]
        if isinstance(layer, list)
        and len(layer) >= 3
        and isinstance(layer[1], str)
        and str(layer[2]) in {"signal", "power", "mixed", "jumper"}
    }
    return pcb, actual, _board_net_names(board), layers


def inspect_saved_board() -> dict[str, object]:
    """Report saved-board identity without writing files or querying live IPC."""
    pcb, digest, nets, layers = _saved_board()
    return {
        "filename": pcb.name,
        "sha256": digest,
        "net_names": sorted(nets),
        "copper_layers": sorted(layers),
        "scope": "saved PCB only; save live edits and inspect again before applying",
    }


def _validate_targets(
    reviewed: list[ReviewedRailConstraint], nets: set[str], layers: set[str]
) -> None:
    for rail in reviewed:
        if rail.net_name not in nets or rail.layer not in layers:
            raise ValueError(f"Net/layer not present on selected PCB: {rail.net_name} {rail.layer}")
        if any(n != rail.net_name and n.casefold() == rail.net_name.casefold() for n in nets):
            raise ValueError(f"KiCad case-insensitive net matching is ambiguous: {rail.net_name}")


def _new_rule_bodies(names: dict[str, SExprNode], rules: RuleBatch) -> list[str]:
    folded_names = {name.casefold(): name for name in names}
    additions: list[str] = []
    for name, body in rules:
        candidate, _ = parse_dru(f"(version 1)\n{body}\n")
        node = iter_rule_nodes(candidate)[0]
        if name.casefold() in folded_names and name not in names:
            raise ValueError(f"Case-insensitive rule name collision: {name}")
        if name in names:
            if names[name] != node:
                raise ValueError(f"Existing rule differs: {name}; review manually, no overwrite.")
            continue
        additions.append(body)
    return additions


def _reject_overlapping_widths(existing: list[SExprNode], rules: RuleBatch) -> None:
    requested_names = {name for name, _ in rules}
    if any(
        any(
            isinstance(child, list) and child[:2] == ["constraint", "track_width"] for child in node
        )
        for node in existing
        if rule_name(node) not in requested_names
    ):
        raise ValueError(
            "Existing track-width rules require manual overlap review before adding rules."
        )


def _append_reviewed_rules(original: str, rules: RuleBatch) -> str:
    try:
        root, version = parse_dru(original)
    except RecursionError as exc:
        raise ValueError("Custom rule nesting exceeds supported limits.") from exc
    existing = iter_rule_nodes(root)
    names = {rule_name(node): node for node in existing}
    if len({name.casefold() for name in names}) != len(existing):
        raise ValueError("Existing rules contain duplicate names; review them before generating.")
    if any(name.casefold().startswith(("pwr_", "dp_", "len_")) for name in names):
        raise ValueError("Legacy generated rules found; review them manually before generating.")
    if original.strip() not in {"", "(rules)"} and not original.lstrip().startswith("(version 1)"):
        raise ValueError("Migrate the existing rule file to native format before generating.")
    additions = _new_rule_bodies(names, rules)
    _reject_overlapping_widths(existing, rules)
    if not additions:
        return original
    content = (
        original
        if version == "1" and original.lstrip().startswith("(version 1)")
        else "(version 1)\n"
    )
    updated = content + ("" if content.endswith("\n") else "\n") + "\n".join(additions) + "\n"
    try:
        parse_dru(updated)
    except (ValueError, RecursionError) as exc:
        raise ValueError(
            "Cannot append to this native rule file; migrate legacy wrappers first."
        ) from exc
    if len(updated.encode("utf-8")) > _MAX_RULE_BYTES:
        raise ValueError("Generated rule file exceeds supported size limit.")
    return updated


@serialized_metadata_write
def write_reviewed_rail_rules(
    digest: str, reviewed: list[ReviewedRailConstraint], rules: RuleBatch
) -> tuple[Path, bool]:
    pcb, _, nets, layers = _saved_board(digest)
    _validate_targets(reviewed, nets, layers)
    cfg = get_config()
    if cfg.project_dir is None:
        raise ValueError("Project selection changed during planning.")
    target = pcb.with_suffix(".kicad_dru")
    path = resolve_under(cfg.project_dir, target)
    if path != target:
        raise ValueError("Refusing redirected custom rule file.")
    original = _read_bounded(path, _MAX_RULE_BYTES).decode("utf-8") if path.exists() else ""
    updated = _append_reviewed_rules(original, rules)
    if updated == original:
        return path, False
    if _saved_board(digest)[0] != pcb:
        raise ValueError("Selected PCB changed during rule planning.")
    current = _read_bounded(path, _MAX_RULE_BYTES).decode("utf-8") if path.exists() else ""
    if current != original:
        raise ValueError("Custom rules changed during planning; retry after review.")
    atomic_metadata_write(path, updated)
    return path, True
