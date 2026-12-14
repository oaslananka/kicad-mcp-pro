"""Read-only, intentionally partial inspection of nominal circular PTH lands.

Nominal land geometry accounts for known round-drill offsets, but not plating, mask, copper weight,
or the manufacturer's finished hole registration. This module never approves fab.
"""

from __future__ import annotations

import math
import re

from sexpdata import loads  # type: ignore[import-untyped]

from ..utils.sexpr import iter_root_children
from .board_file import _iter_blocks, _require_board_document

_PAD_HEADER = re.compile(r'^\(pad\s+(?:"([^"\\]*)"|(\S+))\s+thru_hole\s+(\w+)')
_REF = re.compile(r'\(property\s+"Reference"\s+"([^"\\]+)"')
_SIZE = re.compile(r"\(size\s+([\d.]+)\s+([\d.]+)\)")
_DRILL = re.compile(
    r"\(drill\s+([\d.]+)"
    r"(?:\s+\(offset\s+(-?[\d.]+)\s+(-?[\d.]+)\))?\s*\)"
)


def _layer_entry(row: object) -> tuple[int, str, str]:
    if not isinstance(row, list) or len(row) not in (3, 4):
        raise ValueError("Invalid saved PCB layer entry.")
    index, name, kind = row[:3]
    if not isinstance(index, int) or isinstance(index, bool) or index < 0:
        raise ValueError("Invalid saved PCB layer index.")
    if not isinstance(name, str) or not name:
        raise ValueError("Invalid saved PCB layer name.")
    layer_type = str(kind)
    if layer_type not in {"signal", "power", "mixed", "jumper", "user"}:
        raise ValueError("Invalid saved PCB layer type.")
    if len(row) == 4 and not isinstance(row[3], str):
        raise ValueError("Invalid saved PCB layer alias.")
    if name.endswith(".Cu") != (layer_type != "user"):
        raise ValueError("Inconsistent saved PCB copper layer type.")
    return index, name, layer_type


def saved_copper_layer_count(board_text: str) -> int:
    """Count canonical copper layers from one validated root layer table only."""
    _require_board_document(board_text)
    tables = [block for kind, block in iter_root_children(board_text) if kind == "layers"]
    if len(tables) != 1:
        raise ValueError("Expected one saved PCB layer table.")
    try:
        table = loads(tables[0])
    except Exception as exc:
        raise ValueError("Invalid saved PCB layer table.") from exc
    if not isinstance(table, list) or not table or str(table[0]) != "layers":
        raise ValueError("Invalid saved PCB layer table.")
    rows = [_layer_entry(row) for row in table[1:]]
    if len({index for index, _, _ in rows}) != len(rows) or len(
        {name for _, name, _ in rows}
    ) != len(rows):
        raise ValueError("Ambiguous saved PCB layer table.")
    copper = {name for _, name, kind in rows if kind != "user"}
    count = len(copper)
    expected = {"F.Cu", "B.Cu", *(f"In{i}.Cu" for i in range(1, count - 1))}
    if not 2 <= count <= 32 or copper != expected:
        raise ValueError("Unsupported saved PCB copper layer table.")
    return count


def _nominal_circular_ring_mm(pad: str, shape: str) -> float | None:
    """Bound the narrowest nominal copper ring for a known round drill."""
    if shape != "circle":
        return None
    size = _SIZE.search(pad)
    drill = _DRILL.search(pad)
    if size is None or drill is None:
        return None
    x, y, hole = float(size.group(1)), float(size.group(2)), float(drill.group(1))
    offset_x = float(drill.group(2) or 0)
    offset_y = float(drill.group(3) or 0)
    if not all(math.isfinite(value) for value in (x, y, hole, offset_x, offset_y)):
        return None
    if min(x, y, hole) <= 0 or not math.isclose(x, y, abs_tol=1e-7):
        return None
    return (min(x, y) - hole) / 2 - math.hypot(offset_x, offset_y)


def _formatted_nominal_ring_comparison(ring: float, minimum_mm: float) -> str:
    # Keep ordinary reports concise but never print an apparent "0.180 < 0.180"
    # near a strict manufacturing threshold.
    precision = 7 if f"{ring:.3f}" == f"{minimum_mm:.3f}" else 3
    return f"{ring:.{precision}f} mm < {minimum_mm:.{precision}f} mm"


def _inspect_footprint_round_pth(
    footprint: str, reference: str, minimum_mm: float
) -> tuple[int, int, list[str]]:
    """Return measured/unmeasured count and nominal violations for one part."""
    inspected = unmeasured = 0
    failures: list[str] = []
    for pad in _iter_blocks(footprint, "pad"):
        match = _PAD_HEADER.match(pad)
        if match is None:
            continue
        number, shape = match.group(1) or match.group(2), match.group(3)
        ring = _nominal_circular_ring_mm(pad, shape)
        if ring is None:
            unmeasured += 1
            continue
        inspected += 1
        if ring < minimum_mm - 1e-7:
            failures.append(
                f"{reference} pad {number}: nominal ring "
                f"{_formatted_nominal_ring_comparison(ring, minimum_mm)} "
                "2-layer/1-oz minimum"
            )
    return inspected, unmeasured, failures


def audit_pth_annular_ring_lines(board_text: str, minimum_mm: float) -> list[str]:
    """Report definite nominal sub-threshold round lands, never claim PASS.

    Other PTH pad/drill shapes, custom primitives and slots count as unmeasured
    and retain the mandatory written-CAM acceptance gate.
    """
    if not math.isfinite(minimum_mm) or minimum_mm <= 0:
        raise ValueError("PTH annular minimum must be finite and positive.")
    inspected, unmeasured = 0, 0
    below: list[str] = []
    below_by_reference: dict[str, int] = {}
    for footprint in _iter_blocks(board_text, "footprint"):
        reference = _REF.search(footprint)
        ref = reference.group(1) if reference else "unknown-reference"
        measured, unknown, footprint_failures = _inspect_footprint_round_pth(
            footprint, ref, minimum_mm
        )
        inspected += measured
        unmeasured += unknown
        below.extend(footprint_failures)
        if footprint_failures:
            below_by_reference[ref] = below_by_reference.get(ref, 0) + len(footprint_failures)
    lines = [f"- FAIL: JLCPCB nominal circular PTH {item}." for item in below[:20]]
    if len(below) > 20:
        lines.append(f"- FAIL: {len(below) - 20} more below-minimum nominal circular PTH pads.")
    if below_by_reference:
        count_summary = ", ".join(
            f"{ref}: {count}" for ref, count in sorted(below_by_reference.items())
        )
        lines.append(f"- WARN: Below-minimum nominal PTH counts by footprint: {count_summary}.")
    lines.append(
        f"- WARN: Partial source-board PTH preflight: {inspected} circular pads measured, "
        f"{unmeasured} unmeasured PTH shapes/plated slots; {len(below)} below the "
        f"published 2-layer/1-oz nominal threshold. No physical drill-registration, "
        f"copper-weight, soldermask or plating acceptance; written CAM signoff required."
    )
    return lines
