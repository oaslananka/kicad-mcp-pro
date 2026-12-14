"""Saved nominal routing evidence never substitutes for full DFM."""

from __future__ import annotations

import pytest

from kicad_mcp.tools.dfm import _saved_routing_preflight_lines

_RULES = {"min_trace_width_mm": 0.127, "min_drill_mm": 0.3}


def _lines(body: str) -> list[str]:
    return _saved_routing_preflight_lines(f"(kicad_pcb (version 20250216) {body})", _RULES)


def test_supported_root_segments_arcs_and_through_vias() -> None:
    lines = _lines(
        '(segment (width 0.2) (layer "F.Cu"))'
        '(arc (width 0.10) (layer "In1.Cu"))'
        '(via (drill 0.2) (layers "F.Cu" "B.Cu"))'
        '(via (drill 0.3) (layers "F.Cu" "B.Cu"))'
    )
    assert "- FAIL: Saved PCB nominal trace width 0.1 mm < 0.127 mm profile minimum." in lines
    assert "- FAIL: Saved PCB nominal through-via drill 0.2 mm < 0.3 mm profile minimum." in lines
    assert "2 traces measured, 0 unmeasured; 2 through-vias measured" in lines[-1]


@pytest.mark.parametrize(
    "body",
    [
        '(segment (width 0.127) (layer "F.Cu")) (via (drill 0.3) (layers "F.Cu" "B.Cu"))',
        '(property "Note" "(segment (width 0.01))") (footprint "T" (segment (width 0.01)))',
        '(segment (width 0.01) (width 0.2) (layer "F.Cu"))',
        '(segment (width 0) (layer "F.Cu")) (segment (width -1) (layer "F.Cu"))',
        '(segment (width 0.01) (layer "F.SilkS"))',
        '(segment (width 0.01) (layer "In1٢.Cu"))',
        '(segment (width 0.01) (layer "F.Cu") (layer "B.Cu"))',
        '(via micro (drill 0.1) (layers "F.Cu" "In1.Cu"))',
        '(via blind (drill 0.1) (layers "F.Cu" "B.Cu"))',
        '(via (drill 0.1) (drill 0.3) (layers "F.Cu" "B.Cu"))',
        '(via (drill 0.1) (layers "F.Cu" "In1.Cu"))',
        '(via (drill nan) (layers "F.Cu" "B.Cu"))',
        "",
    ],
)
def test_no_false_pass_or_false_failure_for_compliant_or_unknown_fields(body: str) -> None:
    lines = _lines(body)
    assert len(lines) == 1
    assert lines[0].startswith("- WARN: Partial saved routing preflight")


def test_unsupported_geometry_cannot_hide_known_failure() -> None:
    lines = _lines(
        '(segment (width 0.1) (layer "F.Cu"))'
        '(segment (width bad) (layer "B.Cu"))'
        '(via micro (drill 0.1) (layers "F.Cu" "In1.Cu"))'
    )
    assert lines[0].startswith("- FAIL: Saved PCB nominal trace width")
    assert "1 traces measured, 1 unmeasured; 0 through-vias measured, 1 unmeasured" in lines[-1]


def test_non_board_rejected() -> None:
    with pytest.raises(ValueError, match="not a KiCad PCB"):
        _saved_routing_preflight_lines("(kicad_sch (version 20250216))", _RULES)
