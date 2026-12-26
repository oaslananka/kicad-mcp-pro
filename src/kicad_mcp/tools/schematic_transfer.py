"""Shared schematic-to-PCB transfer helpers."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, cast

from ..config import get_config
from ..errors import UnsafePathError
from ..export.output_safety import (
    publish_staged_export,
    require_safe_export_file,
    staged_export_file,
)
from ..ir.circuit_ir import IRCircuit
from ..ir.native_netlist import parse_native_netlist
from ..path_safety import resolve_under
from ..project.native_hierarchy import inspect_sheet_instances
from ..utils.sexpr import _extract_block, iter_root_children
from . import export_support
from .board_file import STRING_PATTERN
from .schematic import (
    SchematicFileRevision,
    _extract_lib_symbol_power_flags,
    _parse_symbol_block,
    parse_schematic_file,
)

subprocess = export_support.subprocess


def _collect_net_nodes(block: str, net_map: dict[tuple[str, str], str]) -> None:
    name_match = re.search(rf"\(name\s+{STRING_PATTERN}\)", block)
    if name_match is not None:
        net_name = name_match.group(1)
        for node in re.finditer(
            rf"\(node\s+\(ref\s+{STRING_PATTERN}\)\s+\(pin\s+{STRING_PATTERN}\)",
            block,
        ):
            net_map[(node.group(1), node.group(2))] = net_name


def _parse_netlist_text(content: str) -> dict[tuple[str, str], str]:
    net_map: dict[tuple[str, str], str] = {}
    cursor = 0
    while cursor < len(content):
        if content[cursor : cursor + 4] == "(net" and (
            cursor + 4 == len(content) or content[cursor + 4].isspace()
        ):
            block, length = _extract_block(content, cursor)
            if block:
                _collect_net_nodes(block, net_map)
                cursor += length
                continue
        cursor += 1
    return net_map


def _export_schematic_net_map(
    run_cli_variants: Callable[[list[list[str]]], tuple[int, str, str]] | None = None,
) -> tuple[dict[tuple[str, str], str], str]:
    cfg = get_config()
    if cfg.sch_file is None or not cfg.sch_file.exists():
        return {}, "No schematic file is configured, so pad net names were skipped."
    if not cfg.kicad_cli.exists():
        return {}, "kicad-cli is unavailable, so pad net names were skipped."

    out_file = cfg.ensure_output_dir() / "pcb_sync.net"
    run = run_cli_variants or export_support._run_cli_variants
    try:
        with staged_export_file(out_file) as staged:
            variants = [
                ["sch", "export", "netlist", "--output", str(staged), str(cfg.sch_file)],
                ["sch", "export", "netlist", "--input", str(cfg.sch_file), "--output", str(staged)],
            ]
            code, _stdout, stderr = run(variants)
            require_safe_export_file(staged)
            if code == 0 and staged.is_file():
                content = staged.read_text(encoding="utf-8", errors="ignore")
                net_map = _parse_netlist_text(content)
                publish_staged_export(staged, out_file)
                return net_map, ""
    except UnsafePathError:
        raise
    except (OSError, ValueError) as exc:
        return {}, f"Netlist export failed: {exc}"
    last_stderr = stderr.strip() or "unknown error"
    return {}, f"Netlist export failed, so pad net names were skipped: {last_stderr}"


def _collect_schematic_components() -> tuple[list[dict[str, Any]], list[str]]:
    cfg = get_config()
    if cfg.sch_file is None or not cfg.sch_file.exists():
        raise ValueError(
            "No schematic file is configured. Call kicad_set_project() or set KICAD_MCP_SCH_FILE."
        )

    data = parse_schematic_file(cfg.sch_file)
    grouped: dict[str, dict[str, Any]] = {}
    issues: list[str] = []
    for symbol in data["symbols"]:
        reference = str(symbol["reference"])
        component = grouped.setdefault(
            reference,
            {
                "reference": reference,
                "value": str(symbol["value"]),
                "footprints": set(),
                "positions": [],
                "rotations": [],
            },
        )
        footprint = str(symbol["footprint"]).strip()
        if footprint:
            component["footprints"].add(footprint)
        component["positions"].append((float(symbol["x"]), float(symbol["y"])))
        component["rotations"].append(int(symbol["rotation"]))

    components: list[dict[str, Any]] = []
    for reference, component in grouped.items():
        footprints = cast(set[str], component["footprints"])
        if len(footprints) > 1:
            footprint_list = ", ".join(sorted(footprints))
            issues.append(f"{reference} has conflicting footprint assignments: {footprint_list}")
            continue
        positions = cast(list[tuple[float, float]], component["positions"])
        rotations = cast(list[int], component["rotations"])
        components.append(
            {
                "reference": reference,
                "value": str(component["value"]),
                "footprint": next(iter(footprints), ""),
                "x": sum(position[0] for position in positions) / len(positions),
                "y": sum(position[1] for position in positions) / len(positions),
                "rotation": rotations[0] if rotations else 0,
            }
        )
    return components, issues


_SCHEMATIC_SUFFIX = ".kicad_sch"
_MAX_ERC_SHEETS = 128
_MAX_ERC_SHEET_BYTES = 64 * 1024 * 1024


def _erc_child_filenames(content: bytes) -> list[str]:
    """Read actual root sheet nodes, not sheet-like strings inside notes."""
    from ..utils.sexpr import _extract_block, _unescape_sexpr_string, iter_root_child_spans

    source = content.decode("utf-8").lstrip()
    root_block, _ = _extract_block(source, 0)
    if not source.startswith("(kicad_sch") or root_block != source.rstrip():
        raise ValueError("Invalid saved schematic document.")
    names: list[str] = []
    for tag, begin, end in iter_root_child_spans(root_block):
        if tag != "sheet":
            continue
        sheet = root_block[begin:end]
        filenames = [
            _unescape_sexpr_string(match.group(1))
            for key, start, finish in iter_root_child_spans(sheet)
            if key == "property"
            and (
                match := re.match(
                    r'\(property\s+"Sheetfile"\s+"((?:\\.|[^"\\])*)"', sheet[start:finish]
                )
            )
        ]
        if len(filenames) != 1 or not filenames[0]:
            raise ValueError("Missing or ambiguous linked sheet filename.")
        names.append(filenames[0])
    return names


def _capture_bounded_erc_revision(path: Path, remaining: int) -> SchematicFileRevision:
    if not path.is_file() or path.suffix.casefold() != _SCHEMATIC_SUFFIX:
        raise ValueError("Linked schematic sheet is missing or invalid.")
    if path.stat().st_size > remaining:
        raise ValueError("Schematic hierarchy exceeds the evidence size limit.")
    revision = SchematicFileRevision.capture(path)
    if len(revision.content) > remaining:
        raise ValueError("Schematic hierarchy exceeds the evidence size limit.")
    return revision


def _capture_erc_sheet_revisions(
    top_file: Path, additional_files: Sequence[Path] = (), *, project_root: Path | None = None
) -> list[SchematicFileRevision]:
    """Capture linked saved sheets, not a globally atomic filesystem snapshot."""

    root = (project_root or top_file.parent).resolve()
    pending = [*additional_files, top_file]
    revisions: dict[Path, SchematicFileRevision] = {}
    total = 0
    while pending:
        path = pending.pop()
        resolved = resolve_under(root, path)
        if resolved != Path(os.path.abspath(path)):
            raise ValueError("Redirected schematic sheet path requires review.")
        if resolved in revisions:
            continue
        if len(revisions) >= _MAX_ERC_SHEETS:
            raise ValueError("Schematic hierarchy exceeds the evidence sheet limit.")
        revision = _capture_bounded_erc_revision(resolved, _MAX_ERC_SHEET_BYTES - total)
        total += len(revision.content)
        revisions[resolved] = revision
        for filename in _erc_child_filenames(revision.content):
            pending.append(resolved.parent / filename)
    return list(revisions.values())


def _verify_erc_sheet_revisions(revisions: list[SchematicFileRevision]) -> None:
    for revision in revisions:
        if revision.path.resolve(strict=True) != revision.path:
            raise ValueError("Redirected schematic sheet path requires review.")
        revision.verify_unchanged()


def _legacy_sync_placeholders(content: str) -> bool:
    version_match = re.search(r"\(kicad_sch\s+\(version\s+(\d+)\)", content)
    return version_match is not None and int(version_match.group(1)) < 20250318


@dataclass(frozen=True)
class _HierarchySyncEvidence:
    components: list[dict[str, Any]]
    nets: dict[tuple[str, str], str]
    revisions: list[SchematicFileRevision]


def _sync_dnp_flag(block: str) -> bool:
    """Read only the saved symbol's default population flag, not quoted fields or overrides."""
    flags = [child for tag, child in iter_root_children(block) if tag == "dnp"]
    if not flags:
        return False
    if len(flags) != 1:
        raise ValueError("Ambiguous native schematic DNP flags.")
    match = re.fullmatch(r"\(dnp\s+(yes|no)\s*\)", flags[0])
    if match is None:
        raise ValueError("Invalid native schematic DNP flag.")
    return match.group(1) == "yes"


def _native_sync_placed_symbols(
    revisions: list[SchematicFileRevision],
) -> dict[str, dict[str, Any]]:
    """Index saved symbol metadata by exact placed UUID, never by display reference."""
    placed: dict[str, dict[str, Any]] = {}
    for revision in revisions:
        content = revision.content.decode("utf-8")
        legacy = _legacy_sync_placeholders(content)
        power_flags = _extract_lib_symbol_power_flags(content)
        for tag, block in iter_root_children(content):
            if tag != "symbol":
                continue
            fields = dict(iter_root_children(block))
            stamp = re.fullmatch(r'\(uuid\s+"?([0-9a-f-]+)"?\s*\)', fields.get("uuid", ""))
            symbol = _parse_symbol_block(block)
            if stamp is None or symbol is None or stamp.group(1) in placed:
                raise ValueError("Missing or ambiguous placed symbol identity for PCB sync.")
            symbol["properties"] = {
                key: "" if legacy and value == "~" else value
                for key, value in symbol["properties"].items()
            }
            symbol["dnp"] = _sync_dnp_flag(block)
            symbol["on_board"] = (
                re.fullmatch(r"\(on_board\s+no\s*\)", fields.get("on_board", "")) is None
            )
            # Native power symbols are not physical PCB components. KiCad also keeps
            # every symbol whose reference starts with "#" out of netlist and board.
            lib_id = str(symbol["lib_id"])
            symbol["is_power"] = str(symbol["reference"]).startswith("#") or power_flags.get(
                lib_id, lib_id.startswith("power:")
            )
            placed[stamp.group(1)] = symbol
    return placed


def _native_sync_component(
    reference: str,
    value: str,
    footprint: str,
    symbols: list[dict[str, Any]],
) -> dict[str, Any] | None:
    # Native KiCad supplies the annotated reference, full footprint and value.
    # Saved placed symbols supply geometry and custom fields, not identity.
    if not all(symbol["on_board"] for symbol in symbols):
        if any(symbol["on_board"] for symbol in symbols):
            raise ValueError(f"Conflicting on-board flags for {reference}.")
        return None
    assignments = {str(symbol["footprint"]) for symbol in symbols if symbol["footprint"]}
    if assignments != {footprint} or not footprint:
        raise ValueError(f"Missing or conflicting footprint assignment for {reference}.")
    dnp_states = {symbol["dnp"] for symbol in symbols}
    if len(dnp_states) != 1:
        raise ValueError(f"Conflicting DNP flags for {reference}.")
    properties: dict[str, str] = {}
    for symbol in symbols:
        for name, field_value in symbol["properties"].items():
            properties.setdefault(name, field_value)
    return {
        "reference": reference,
        "value": value,
        "footprint": footprint,
        "properties": properties,
        "dnp": next(iter(dnp_states)),
        "x": sum(float(symbol["x"]) for symbol in symbols) / len(symbols),
        "y": sum(float(symbol["y"]) for symbol in symbols) / len(symbols),
        "rotation": int(symbols[0]["rotation"]),
    }


def _require_native_sync_coverage(
    circuit: IRCircuit,
    placed: dict[str, dict[str, Any]],
    stamps: dict[str, frozenset[str]],
) -> None:
    """A valid native XML document can still omit an entire physical instance."""
    expected = {
        (sheet_path, stamp)
        for sheet_path, sheet_stamps in stamps.items()
        for stamp in sheet_stamps
        if placed[stamp]["on_board"] and not placed[stamp]["is_power"]
    }
    exported = {
        (instance.sheet_path, stamp)
        for instance in circuit.native_instances.values()
        for stamp in instance.symbol_uuids
    }
    missing = expected - exported
    if missing:
        raise ValueError(
            f"Native hierarchy export missing {len(missing)} on-board symbol instance(s)."
        )


def _native_sync_components(
    circuit: IRCircuit,
    revisions: list[SchematicFileRevision],
    stamps: dict[str, frozenset[str]],
) -> list[dict[str, Any]]:
    placed = _native_sync_placed_symbols(revisions)
    _require_native_sync_coverage(circuit, placed, stamps)
    components: list[dict[str, Any]] = []
    for reference, part in circuit.components.items():
        instance = circuit.native_instances[reference]
        try:
            symbols = sorted(
                (placed[stamp] for stamp in instance.symbol_uuids),
                key=lambda symbol: int(symbol["unit"]),
            )
        except KeyError as exc:
            raise ValueError(f"Native placed symbol metadata missing for {reference}.") from exc
        component = _native_sync_component(reference, part.value, part.footprint, symbols)
        if component is not None:
            component["native_instance"] = instance
            components.append(component)
    return components


def _hierarchy_sync_evidence(
    revisions: list[SchematicFileRevision] | None = None,
) -> _HierarchySyncEvidence | None:
    """Require source-bound native instances for linked sheets; keep flat sync unchanged."""
    cfg = get_config()
    active = cfg.sch_file
    if active is None:
        return None
    root = cfg.project_file.with_suffix(".kicad_sch") if cfg.project_file else active
    if root.is_file() and root.resolve() != active.resolve():
        raise ValueError("Select the top-level schematic before PCB sync.")
    if revisions is None:
        revisions = _capture_erc_sheet_revisions(active)
    root_revision = next(revision for revision in revisions if revision.path == active.resolve())
    if not any(
        tag == "sheet" for tag, _ in iter_root_children(root_revision.content.decode("utf-8"))
    ):
        return None
    # Validate every reachable UUID path, including repeated physical files.
    names = tuple(
        revision.path.relative_to(active.parent.resolve()).as_posix() for revision in revisions
    )
    root_uuid, sheets, stamps = inspect_sheet_instances(active.parent.resolve(), active.name, names)
    _verify_erc_sheet_revisions(revisions)
    with TemporaryDirectory(prefix="kicad-sync-netlist-") as directory:
        output = Path(directory) / "native.xml"
        code, _, _ = export_support._run_cli(
            "sch",
            "export",
            "netlist",
            "--format",
            "kicadxml",
            "--output",
            str(output),
            str(active),
            timeout=60,
        )
        if code != 0 or output.is_symlink() or not output.is_file():
            raise ValueError("Native hierarchy netlist export failed.")
        with output.open("rb") as stream:
            circuit = parse_native_netlist(
                stream.read(32 * 1024 * 1024 + 1),
                root_uuid=root_uuid,
                root_name=active.name,
                expected_sheets=sheets,
                expected_stamps=stamps,
            )
    components = _native_sync_components(circuit, revisions, stamps)
    refs = {str(component["reference"]) for component in components}
    nets = {
        endpoint: net.name
        for net in circuit.nets.values()
        for endpoint in net.connections
        if endpoint[0] in refs
    }
    _verify_erc_sheet_revisions(revisions)
    return _HierarchySyncEvidence(components, nets, revisions)
