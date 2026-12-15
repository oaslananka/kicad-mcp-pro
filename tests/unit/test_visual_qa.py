"""Unit tests for the headless schematic visual-QA engine (issue #153)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kicad_mcp.models.visual_qa import (
    COSMETIC_GRID_MM,
    cosmetic_score,
    detect_diagonal_wires,
    detect_font_size_inconsistency,
    detect_grid_misalignment,
    detect_label_collisions,
    detect_offsheet,
    detect_offsheet_boxes,
    detect_power_symbol_orientation,
    detect_sheet_density_imbalance,
    detect_symbol_overlap,
    detect_text_overlap,
    parse_junctions,
    parse_labels,
    parse_paper_extent,
    parse_placed_symbols,
    parse_symbols,
    parse_wires,
    run_cosmetic_qa,
    run_visual_qa,
)

CLEAN_SCH = """
(kicad_sch (version 20240101) (paper "A4")
  (title_block (title "Demo Board") (rev "A") (date "2026-01-01") (company "Acme"))
  (label "NET_A" (at 50 40 0))
  (label "NET_B" (at 150 100 0))
  (symbol (lib_id "Device:R") (at 100 50 0)
    (property "Reference" "R1" (at 102 49 0))
    (property "Footprint" "Resistor_SMD:R_0402_1005Metric" (at 100 50 0))
  )
)
"""

DEFECT_SCH = """
(kicad_sch (version 20240101) (paper "A4")
  (label "OVERLAP_1" (at 80 60 0))
  (label "OVERLAP_2" (at 80.3 60 0))
  (symbol (lib_id "Device:R") (at 5000 9000 0)
    (property "Reference" "R9" (at 5002 8999 0))
  )
)
"""


def test_parse_paper_extent_default_and_portrait() -> None:
    assert parse_paper_extent('(paper "A4")') == (297.0, 210.0)
    assert parse_paper_extent('(paper "A4" portrait)') == (210.0, 297.0)
    assert parse_paper_extent('(paper "User" 200 150)') == (200.0, 150.0)
    assert parse_paper_extent("(no paper here)") == (297.0, 210.0)


def test_parse_labels_and_symbols() -> None:
    labels = parse_labels(CLEAN_SCH)
    assert {label.text for label in labels} == {"NET_A", "NET_B"}
    symbols = parse_symbols(CLEAN_SCH)
    assert len(symbols) == 1
    assert symbols[0].reference == "R1"
    assert symbols[0].lib_id == "Device:R"


def test_parse_labels_finds_shaped_global_and_hierarchical_labels() -> None:
    """Real global/hierarchical labels always carry a (shape ...) token
    between the name and (at ...); before this fix the regexes required (at
    ...) immediately after the name, so every shaped label (i.e. virtually
    all of them) was silently invisible to overlap/offsheet detection."""
    sch = """
    (kicad_sch (version 20240101) (paper "A4")
      (global_label "VCC" (shape output) (at 10 10 0)
        (effects (font (size 1.524 1.524))))
      (hierarchical_label "SIG" (shape bidirectional) (at 20 20 0)
        (effects (font (size 1.524 1.524))))
    )
    """
    labels = {label.text: label for label in parse_labels(sch)}
    assert labels["VCC"].kind == "global"
    assert labels["SIG"].kind == "hierarchical"


def test_parse_labels_reads_real_justify_override() -> None:
    """Issue #373: a label's rendered box must reflect its actual (justify
    ...) token, not an assumed center, or overlap detection would be wrong
    for the directional hierarchical/global labels that carry one."""
    sch = """
    (kicad_sch (version 20240101) (paper "A4")
      (hierarchical_label "VOUT_5V" (shape output) (at 20.32 20.32 0)
        (effects (font (size 1.524 1.524)) (justify left)))
      (global_label "GND" (shape input) (at 40 40 0)
        (effects (font (size 1.524 1.524))))
    )
    """
    labels = {label.text: label for label in parse_labels(sch)}
    assert labels["VOUT_5V"].justify == frozenset({"left"})
    assert labels["GND"].justify == frozenset()

    # Left-justified text grows to the right of its anchor; a centered label
    # of the same text would straddle the anchor on both sides instead.
    left_box = labels["VOUT_5V"].box()
    assert left_box.x_min == pytest.approx(20.32)
    assert left_box.x_max > left_box.x_min


def test_parse_labels_preserves_font_size_and_invalid_zero_fallback() -> None:
    sch = """(kicad_sch
        (label "SMALL" (at 10 10 0) (effects (font (size 0.75 0.75))))
        (global_label "DEFAULT" (shape input) (at 20 20 0)
          (effects (font (size 0 0)) (justify right))))"""
    labels = {label.text: label for label in parse_labels(sch)}
    assert labels["SMALL"].font_mm == 0.75
    assert labels["DEFAULT"].font_mm == 1.27
    assert labels["DEFAULT"].justify == frozenset({"right"})


def test_parse_labels_invalid_font_token_uses_default() -> None:
    # Corrupt numeric font metadata should not prevent reading the label.
    sch = '(kicad_sch (label "BAD_FONT" (at 10 20 0) (effects (font (size 1.2.3 1.2.3)))))'
    labels = parse_labels(sch)
    assert len(labels) == 1
    assert labels[0].font_mm == 1.27


def test_detect_label_collisions_flags_overlap() -> None:
    findings = detect_label_collisions(parse_labels(DEFECT_SCH))
    assert len(findings) == 1
    assert findings[0].code == "label_overlap"


def test_detect_offsheet_flags_far_symbol() -> None:
    findings = detect_offsheet(parse_symbols(DEFECT_SCH), parse_labels(DEFECT_SCH), (297.0, 210.0))
    codes = {finding.code for finding in findings}
    assert "offsheet_symbol" in codes


def test_clean_schematic_passes() -> None:
    report = run_visual_qa(CLEAN_SCH)
    assert report["status"] == "PASS"
    assert report["symbol_count"] == 1
    assert report["label_count"] == 2


def test_defect_schematic_warns() -> None:
    report = run_visual_qa(DEFECT_SCH)
    assert report["status"] == "WARN"
    codes = {finding["code"] for finding in report["findings"]}
    assert {"label_overlap", "offsheet_symbol", "title_block_missing"} <= codes


# A schematic with a real cached lib symbol, two symbols whose bodies/text
# overlap, and a label dropped on a symbol's value — the defects a pin-anchor
# check cannot see.
OVERLAP_SCH = """
(kicad_sch (version 20240101) (paper "A4")
  (title_block (title "Overlap Board") (rev "A") (date "2026-01-01") (company "Acme"))
  (lib_symbols
    (symbol "Device:R"
      (symbol "R_0_1"
        (rectangle (start -1.016 -2.54) (end 1.016 2.54) (stroke (width 0.254)))
      )
      (symbol "R_1_1"
        (pin passive line (at 0 3.81 270) (length 1.27) (name "~") (number "1"))
        (pin passive line (at 0 -3.81 90) (length 1.27) (name "~") (number "2"))
      )
    )
  )
  (symbol (lib_id "Device:R") (at 100 100 0)
    (property "Reference" "R1" (at 102 98 0))
    (property "Value" "10k" (at 102 102 0))
  )
  (symbol (lib_id "Device:R") (at 101 100 0)
    (property "Reference" "R2" (at 103 98 0))
    (property "Value" "10k" (at 103 102 0))
  )
)
"""


def test_parse_placed_symbols_reads_body_and_visible_fields() -> None:
    placed = parse_placed_symbols(OVERLAP_SCH)
    assert {p.reference for p in placed} == {"R1", "R2"}
    r1 = next(p for p in placed if p.reference == "R1")
    # Body comes from the cached rectangle/pins, so it has real height.
    assert r1.body.height > 5.0
    # Reference + Value are visible; Footprint/Datasheet are not present here.
    assert {f.text for f in r1.fields} == {"R1", "10k"}


def test_detect_symbol_overlap_flags_touching_bodies() -> None:
    placed = parse_placed_symbols(OVERLAP_SCH)
    findings = detect_symbol_overlap(placed)
    assert any(f.code == "symbol_overlap" for f in findings)


def test_detect_text_overlap_flags_cross_symbol_text() -> None:
    placed = parse_placed_symbols(OVERLAP_SCH)
    findings = detect_text_overlap(placed, parse_labels(OVERLAP_SCH))
    assert any(f.code == "text_overlap" for f in findings)


def test_text_overlap_ignores_same_symbol_fields() -> None:
    # R1's own Reference and Value are stacked deliberately; a single symbol's
    # own fields must never be reported against each other.
    single = """
(kicad_sch (paper "A4")
  (symbol (lib_id "Device:R") (at 100 100 0)
    (property "Reference" "R1" (at 100 100 0))
    (property "Value" "10k" (at 100 100 0))
  )
)
"""
    findings = detect_text_overlap(parse_placed_symbols(single), [])
    assert findings == []


def test_hidden_and_footprint_fields_excluded_from_text() -> None:
    sch = """
(kicad_sch (paper "A4")
  (symbol (lib_id "Device:R") (at 100 100 0)
    (property "Reference" "R1" (at 102 100 0))
    (property "Footprint" "Resistor_SMD:R_0402_1005Metric" (at 100 100 0))
    (property "Datasheet" "https://example.com/very/long/datasheet/url" (at 100 100 0))
    (property "MPN" "RC0402" (at 100 100 0) (effects (font (size 1.27 1.27)) (hide yes)))
  )
)
"""
    placed = parse_placed_symbols(sch)
    assert {f.text for f in placed[0].fields} == {"R1"}


def test_detect_offsheet_boxes_uses_extent_not_anchor() -> None:
    # Anchor is on-sheet, but a long visible value pushes the extent off the
    # right edge of a narrow User sheet.
    sch = """
(kicad_sch (paper "User" 30 30)
  (symbol (lib_id "Device:R") (at 28 15 0)
    (property "Reference" "R1" (at 28 14 0))
    (property "Value" "A_VERY_LONG_VALUE_STRING_THAT_OVERFLOWS" (at 40 15 0))
  )
)
"""
    placed = parse_placed_symbols(sch)
    findings = detect_offsheet_boxes(placed, [], (30.0, 30.0))
    assert any(f.code == "offsheet_symbol" for f in findings)


def test_real_connector_function_value_crossing_its_own_pin_extent_warns() -> None:
    """A native-render obstruction must not earn a cosmetic PASS just because
    its Reference/Value text belongs to the same symbol as the pin/body area.
    This regression mirrors the independently generated ESP32 UART header.
    """
    sch = """
(kicad_sch (paper "A4")
  (title_block (title "UART Breakout") (rev "1") (date "2026-11-23") (company "Test"))
  (lib_symbols
    (symbol "Connector_Generic:Conn_01x03"
      (symbol "Conn_01x03_1_1"
        (rectangle (start -1.27 -2.54) (end 1.27 2.54))
        (pin passive line (at 3.81 0 180) (length 2.54)
          (name "~") (number "1"))
      )
    )
  )
  (symbol (lib_id "Connector_Generic:Conn_01x03") (at 100 100 0)
    (property "Reference" "J1" (at 101 99 0))
    (property "Value" "UART0 (3.3V logic)" (at 103 100.8 0))
  )
)
"""
    report = run_visual_qa(sch)
    assert report["status"] == "WARN", report
    assert any(
        f["code"] == "field_body_intrusion" and f.get("ref") == "J1" for f in report["findings"]
    ), report
    scored = run_cosmetic_qa(sch)
    assert scored["status"] == "WARN", scored
    assert scored["cosmetic_score"] < 100.0
    assert scored["penalties_by_category"]["readability"] >= 10.0


def test_intentional_inbody_or_clear_external_fields_are_not_intrusions() -> None:
    """Legible in-body IC titles and truly external fields remain valid."""
    from kicad_mcp.models.visual_qa import PlacedSymbol, detect_field_body_intrusion
    from kicad_mcp.utils.geometry import Box, TextField

    body = Box(10.0, 10.0, 50.0, 50.0)
    symbol = PlacedSymbol(
        "U1",
        "Test:WideIC",
        30.0,
        30.0,
        0.0,
        body,
        (
            TextField("In-body readable title", 30.0, 30.0, 0.0, 1.27),
            TextField("Clear external field", 70.0, 30.0, 0.0, 1.27),
        ),
    )
    assert detect_field_body_intrusion([symbol]) == []


@pytest.mark.parametrize(
    ("pin", "value", "position"),
    [
        (
            '(at 15.24 -2.54 180) (length 2.54) (name "IO19" (effects (font (size 1.27 1.27))))',
            "ESP32-WROOM-32E",
            "100 103.81",
        ),
        (
            '(at 0 -7.62 90) (length 2.54) (name "GND" (effects (font (size 1.27 1.27))))',
            "AMS1117-3.3",
            "100 103.81",
        ),
    ],
)
def test_native_inbody_pin_name_overlap_warns(pin: str, value: str, position: str) -> None:
    sch = f"""
(kicad_sch (paper "A4")
  (title_block (title "Pin text"))
  (lib_symbols
    (symbol "Test:IC"
      (symbol "IC_1_1"
        (rectangle (start -12.7 33.02) (end 12.7 -33.02))
        (pin bidirectional line {pin} (number "1"))
      )
    )
  )
  (symbol (lib_id "Test:IC") (at 100 100 0) (unit 1)
    (property "Reference" "U1" (at 100 96.19 0))
    (property "Value" "{value}" (at {position} 0))
  )
)
"""
    report = run_visual_qa(sch)
    assert report["status"] == "WARN", report
    assert any(
        f["code"] == "field_body_intrusion" and f.get("ref") == "U1" for f in report["findings"]
    ), report
    repaired = sch.replace(f"(at {position} 0)", "(at 100 60 0)")
    assert run_visual_qa(repaired)["status"] == "PASS"
    hidden = sch.replace('(symbol "Test:IC"', '(symbol "Test:IC" (pin_names (hide yes))')
    assert run_visual_qa(hidden)["status"] == "PASS"


def test_pin_name_geometry_ignores_unsupported_or_invisible_names() -> None:
    from kicad_mcp.models.visual_qa import _inside_pin_names, _placed_pin_names

    pin = '(pin passive line (at 10 0 180) (length 2) (name "SIGNAL") (number "1"))'
    assert len(_inside_pin_names(f'(symbol "IC" {pin})')) == 1
    assert len(_inside_pin_names(f'(symbol "IC" (pin_names (hide no)) {pin})')) == 1
    for options in ("(pin_names hide)", "(pin_names (offset 0))"):
        assert _inside_pin_names(f'(symbol "IC" {options} {pin})') == ()
    assert _inside_pin_names(f'(symbol "IC" (symbol "IC_2_1" {pin}))') == ()
    assert _inside_pin_names(f'(symbol "IC" (symbol "IC_1_2" {pin}))') == ()
    assert _inside_pin_names(pin.replace('"SIGNAL"', '"~"')) == ()
    assert _inside_pin_names(pin.replace('(number "1")', '(hide yes) (number "1")')) == ()
    assert _inside_pin_names(pin.replace("10 0 180", "10 0 45")) == ()
    assert _inside_pin_names(pin.replace("(length 2)", "(length 0)")) == ()
    assert (
        _inside_pin_names(
            pin.replace('(name "SIGNAL")', '(name "SIGNAL" (effects (font (size -1 -1))))')
        )
        == ()
    )
    boxes = _inside_pin_names(pin)
    assert _placed_pin_names("(mirror x)", boxes, 100, 100, 0) == ()
    assert _placed_pin_names("", boxes, 100, 100, 45) == ()
    rotated = _placed_pin_names("", boxes, 100, 100, 90)
    assert rotated[0].width == pytest.approx(boxes[0].height)
    assert rotated[0].height == pytest.approx(boxes[0].width)


def test_vertical_field_pin_overlap_uses_vertical_text_extent() -> None:
    from kicad_mcp.models.visual_qa import _field_pin_name_overlap
    from kicad_mcp.utils.geometry import Box, TextField

    names = (Box(99.4, 96.0, 100.6, 104.0),)
    vertical = TextField("VALUE", 100, 100, 90)
    assert _field_pin_name_overlap(vertical, names) > 1.0
    assert _field_pin_name_overlap(TextField("VALUE", 110, 100, 90), names) == 0.0


def test_overlap_schematic_run_warns() -> None:
    report = run_visual_qa(OVERLAP_SCH)
    assert report["status"] == "WARN"
    codes = {finding["code"] for finding in report["findings"]}
    assert {"symbol_overlap", "text_overlap"} & codes


@pytest.mark.anyio
async def test_sch_visual_qa_tool(tmp_path: Path) -> None:
    from kicad_mcp.server import create_server
    from tests.conftest import call_tool_text

    (tmp_path / "test.kicad_pro").write_text("{}", encoding="utf-8")
    (tmp_path / "test.kicad_pcb").write_text("", encoding="utf-8")
    (tmp_path / "test.kicad_sch").write_text(DEFECT_SCH, encoding="utf-8")

    server = create_server()
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(tmp_path)})
    raw = await call_tool_text(server, "sch_visual_qa", {})
    payload = json.loads(raw)
    assert payload["status"] == "WARN"
    assert payload["sheets"]
    codes = {f["code"] for sheet in payload["sheets"] for f in sheet["findings"]}
    assert "label_overlap" in codes


# ---------------------------------------------------------------------------
# Cosmetic-quality detectors (Visual Excellence Loop, Phase A)
# ---------------------------------------------------------------------------

# On-grid, orthogonal, single font, upright — a clean reference sheet.
CLEAN_COSMETIC_SCH = """
(kicad_sch (version 20240101) (paper "A4")
  (title_block (title "Clean") (rev "A") (date "2026-01-01") (company "Acme"))
  (wire (pts (xy 50.8 50.8) (xy 63.5 50.8)))
  (wire (pts (xy 63.5 50.8) (xy 63.5 63.5)))
  (junction (at 63.5 50.8))
  (label "NET_A" (at 50.8 40.64 0) (effects (font (size 1.27 1.27))))
  (symbol (lib_id "Device:R") (at 63.5 63.5 0)
    (property "Reference" "R1" (at 66.04 62.23 0) (effects (font (size 1.27 1.27))))
  )
)
"""


def test_parse_wires_and_junctions() -> None:
    wires = parse_wires(CLEAN_COSMETIC_SCH)
    assert len(wires) == 2
    junctions = parse_junctions(CLEAN_COSMETIC_SCH)
    assert junctions == [(63.5, 50.8)]


def test_detect_grid_misalignment_flags_off_grid_anchor() -> None:
    symbols = parse_placed_symbols(
        '(kicad_sch (symbol (lib_id "Device:R") (at 50.7 63.5 0)'
        ' (property "Reference" "R1" (at 50.7 63.5 0))))'
    )
    findings = detect_grid_misalignment(symbols, [], [], [], grid_mm=COSMETIC_GRID_MM)
    assert any(f.code == "grid_misalignment" for f in findings)


def test_detect_grid_misalignment_clean_when_on_grid() -> None:
    wires = parse_wires(CLEAN_COSMETIC_SCH)
    junctions = parse_junctions(CLEAN_COSMETIC_SCH)
    placed = parse_placed_symbols(CLEAN_COSMETIC_SCH)
    labels = parse_labels(CLEAN_COSMETIC_SCH)
    assert detect_grid_misalignment(placed, labels, wires, junctions) == []


def test_detect_diagonal_wires() -> None:
    diagonal = parse_wires("(kicad_sch (wire (pts (xy 10 10) (xy 20 25))))")
    assert any(f.code == "diagonal_wire" for f in detect_diagonal_wires(diagonal))
    # Orthogonal wires are clean.
    ortho = parse_wires("(kicad_sch (wire (pts (xy 10 10) (xy 20 10))))")
    assert detect_diagonal_wires(ortho) == []


def test_detect_font_size_inconsistency() -> None:
    sch = """
    (kicad_sch (version 20240101) (paper "A4")
      (label "A" (at 10 10 0) (effects (font (size 1.27 1.27))))
      (label "B" (at 20 20 0) (effects (font (size 1.27 1.27))))
      (label "C" (at 30 30 0) (effects (font (size 2.54 2.54))))
    )
    """
    labels = parse_labels(sch)
    findings = detect_font_size_inconsistency([], labels)
    assert any(f.code == "font_inconsistency" for f in findings)


def test_detect_power_symbol_sideways() -> None:
    sch = (
        '(kicad_sch (symbol (lib_id "power:GND") (at 100 100 90)'
        ' (property "Reference" "#PWR01" (at 100 100 0))))'
    )
    placed = parse_placed_symbols(sch)
    findings = detect_power_symbol_orientation(placed)
    assert any(f.code == "power_symbol_sideways" for f in findings)

    upright = parse_placed_symbols(
        '(kicad_sch (symbol (lib_id "power:GND") (at 100 100 0)'
        ' (property "Reference" "#PWR01" (at 100 100 0))))'
    )
    assert detect_power_symbol_orientation(upright) == []


def test_detect_sheet_density_imbalance() -> None:
    # Ten symbols all jammed into the top-left quadrant of an A4 sheet.
    blocks = "".join(
        f'(symbol (lib_id "Device:R") (at {10 + i} {10 + i} 0)'
        f' (property "Reference" "R{i}" (at {10 + i} {10 + i} 0)))'
        for i in range(10)
    )
    placed = parse_placed_symbols(f"(kicad_sch {blocks})")
    findings = detect_sheet_density_imbalance(placed, (297.0, 210.0))
    assert any(f.code == "sheet_density_imbalance" for f in findings)


def test_cosmetic_score_perfect_and_penalized() -> None:
    clean = run_cosmetic_qa(CLEAN_COSMETIC_SCH)
    assert clean["cosmetic_score"] == 100.0
    assert clean["worst_category"] == ""

    ugly = run_cosmetic_qa(DEFECT_SCH)
    assert ugly["cosmetic_score"] < 100.0
    assert ugly["worst_category"]
    # Score is deterministic: same input, same number.
    assert run_cosmetic_qa(DEFECT_SCH)["cosmetic_score"] == ugly["cosmetic_score"]


def test_cosmetic_score_capping_prevents_negative() -> None:
    from kicad_mcp.models.visual_qa import VisualFinding

    flood = [VisualFinding("WARN", "symbol_overlap", "x") for _ in range(100)]
    result = cosmetic_score(flood)
    assert 0.0 <= float(result["score"]) <= 100.0


@pytest.mark.anyio
async def test_sch_cosmetic_score_tool(tmp_path: Path) -> None:
    from kicad_mcp.server import create_server
    from tests.conftest import call_tool_text

    (tmp_path / "test.kicad_pro").write_text("{}", encoding="utf-8")
    (tmp_path / "test.kicad_pcb").write_text("", encoding="utf-8")
    (tmp_path / "test.kicad_sch").write_text(CLEAN_COSMETIC_SCH, encoding="utf-8")

    server = create_server()
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(tmp_path)})
    raw = await call_tool_text(server, "sch_cosmetic_score", {})
    payload = json.loads(raw)
    assert payload["cosmetic_score"] == 100.0
    assert payload["sheets"]
    assert "penalties_by_category" in payload["sheets"][0]


@pytest.mark.parametrize("kind", ["global_label", "hierarchical_label"])
@pytest.mark.parametrize(("angle", "justify"), [(90, "left"), (270, "right")])
def test_vertical_shaped_label_box_extends_away_from_anchor(kind, angle, justify) -> None:
    sch = (
        f'(kicad_sch ({kind} "BOOT" (shape bidirectional) (at 50 50 {angle}) '
        f"(effects (font (size 1.524 1.524)) (justify {justify}))))"
    )
    box = parse_labels(sch)[0].box()
    if angle == 90:
        assert box.y_max == pytest.approx(50)
        assert box.y_min < 50
    else:
        assert box.y_min == pytest.approx(50)
        assert box.y_max > 50


def test_visual_qa_reports_legacy_vertical_justification_without_rewriting() -> None:
    sch = """(kicad_sch (paper "A4")
      (global_label "EN" (shape bidirectional) (at 50 50 90)
        (effects (font (size 1.524 1.524)) (justify bottom)))
      (hierarchical_label "BOOT" (shape bidirectional) (at 100 50 270)
        (effects (font (size 1.524 1.524)) (justify top)))
      (global_label "GOOD_UP" (shape bidirectional) (at 150 50 90)
        (effects (font (size 1.524 1.524)) (justify left)))
      (hierarchical_label "GOOD_DOWN" (shape bidirectional) (at 200 50 270)
        (effects (font (size 1.524 1.524)) (justify right)))
      (label "LOCAL" (at 50 100 90)
        (effects (font (size 1.524 1.524)) (justify bottom))))"""
    for report in (run_visual_qa(sch), run_cosmetic_qa(sch)):
        findings = [f for f in report["findings"] if f["code"] == "vertical_label_justification"]
        assert {f["ref"] for f in findings} == {"EN", "BOOT"}
        assert all(f["level"] == "WARN" for f in findings)


def test_rotated_asymmetric_symbol_uses_native_body_and_field_orientation() -> None:
    sch = """
(kicad_sch (paper "A4")
  (lib_symbols (symbol "Test:Asymmetric"
    (symbol "Asymmetric_0_1" (rectangle (start 0 0) (end 5 2)))
    (symbol "Asymmetric_1_1"
      (pin passive line (at -3 0 0) (length 3) (name "~") (number "1")))))
  (symbol (lib_id "Test:Asymmetric") (at 50 50 90)
    (property "Reference" "U1" (at 55 50 0) (effects (font (size 1.27 1.27))))
    (property "Value" "LongValue" (at 55 52 90) (effects (font (size 1.27 1.27)))))
)
"""
    placed = parse_placed_symbols(sch)[0]
    assert placed.body.y_min == pytest.approx(45)
    assert placed.body.y_max == pytest.approx(53)
    assert placed.fields[0].box().height > placed.fields[0].box().width
    assert placed.fields[1].box().width > placed.fields[1].box().height


@pytest.mark.parametrize(
    ("angle", "expected"), [(0, "left"), (90, "right"), (180, "right"), (270, "left")]
)
def test_native_horizontal_field_justify_for_cardinal_rotations(angle: int, expected: str) -> None:
    # Native KiCad 10 SVG measured using SW1 at the same anchor and four symbol rotations.
    sch = f"""
(kicad_sch
  (symbol (lib_id "Test:Switch") (at 50 50 {angle})
    (property "Reference" "SW1" (at 40 50 {angle % 180})
      (effects (font (size 1.27 1.27)) (justify left)))))
"""
    field = parse_placed_symbols(sch)[0].fields[0]
    assert field.justify == frozenset({expected})
