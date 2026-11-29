"""Opt-in native placement coordinate frame and footprint-lock acceptance."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from kicad_mcp.config import get_config, reset_config
from kicad_mcp.connection import reset_connection
from kicad_mcp.pcb.live_edit_runtime import reset_live_edit_service
from kicad_mcp.tools import pcb, validation
from tests.gui.test_native_ipc_discovery_recovery import (
    FIXTURE,
    _configure_private_project,
    _installed_bin_dir,
)
from tests.integration.test_native_mounting_hole_keepout import _append_objects, _drc_types
from tests.integration.test_routing_native_drc_preflight import _run_native_python

OPT_IN = "KICAD_NATIVE_WINDOWS_PLACEMENT_BIN"
pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        sys.platform != "win32" or not os.environ.get(OPT_IN),
        reason=f"Set {OPT_IN} to an installed KiCad 10.0 bin directory on Windows",
    ),
]

_NATIVE_PREPARE = """
import pcbnew
import sys

board = pcbnew.LoadBoard(sys.argv[1])
for footprint in board.GetFootprints():
    if footprint.GetReference() == "R1":
        footprint.SetLocked(sys.argv[2] == "locked")
assert pcbnew.SaveBoard(sys.argv[1], board)
"""


def _assert_native_drc_parity(board: Path, report: Path) -> None:
    assert _drc_types(board, report) == []
    data = json.loads(report.read_text(encoding="utf-8"))
    assert len(data["unconnected_items"]) == 1


def _write_placement_rules(rules: Path, rule_mode: str) -> bytes | None:
    if rule_mode == "none":
        return None
    if rule_mode == "malformed":
        text = '(version 1)\n(rule "invalid" (constraint unknown_constraint (min 1mm)))\n'
    else:
        clearance = 10 if rule_mode == "violating" else 1
        text = (
            '(version 1)\n(rule "Native placement courtyard" '
            f"(constraint courtyard_clearance (min {clearance}mm)) (severity error))\n"
        )
    data = text.encode("utf-8")
    rules.write_bytes(data)
    return data


def _assert_accepted_placement(board: Path, before: str, locked: bool, message: str) -> None:
    original = pcb._parse_board_footprint_blocks(before)
    assert "completed" in message, message
    after = board.read_text(encoding="utf-8")
    assert after != before
    entries = pcb._parse_board_footprint_blocks(after)
    assert {r: e["pad_nets"] for r, e in entries.items()} == {
        r: e["pad_nets"] for r, e in original.items()
    }
    r1 = (entries["R1"]["x_mm"], entries["R1"]["y_mm"])
    r2 = (entries["R2"]["x_mm"], entries["R2"]["y_mm"])
    if locked:
        assert r1 == (70, 50)
        assert entries["R1"]["block"] == original["R1"]["block"]
        assert r2 != (90, 60)
    else:
        assert r1 == (77, 54)
        assert r2 == (83, 56)
    final = validation._placement_analysis_from_content(after)
    assert final is not None
    assert final.score == 100
    assert not final.hard_failures
    _assert_native_drc_parity(board, board.with_name("after.json"))


@pytest.mark.parametrize(
    ("locked", "rule_mode"),
    [(False, "none"), (True, "none"), (False, "safe"), (False, "violating"), (False, "malformed")],
)
def test_native_translated_board_placement_preserves_drc(
    monkeypatch: pytest.MonkeyPatch, locked: bool, rule_mode: str
) -> None:
    bin_dir = _installed_bin_dir(os.environ[OPT_IN])
    root = bin_dir.parent / "share/kicad/footprints"
    stock = root / "Resistor_SMD.pretty/R_0603_1608Metric.kicad_mod"
    source_bytes = FIXTURE.read_bytes()
    stock_bytes = stock.read_bytes()
    with TemporaryDirectory(prefix="kicad-placement-") as scratch, monkeypatch.context() as mp:
        board, env, _ = _configure_private_project(Path(scratch), bin_dir, mp)
        try:
            for key in ("KICAD10_TEMPLATE_DIR", "KICAD10_SYMBOL_DIR", "KICAD10_FOOTPRINT_DIR"):
                mp.setenv(key, env[key])
            get_config().footprint_library_dir = root
            get_config().pcb_file = board
            baseline = (
                board.read_text(encoding="utf-8")
                .replace("(version 20240101)", "(version 20250316)")
                .replace("(start 0 0) (end 100 60)", "(start 60 40) (end 100 70)")
            )
            blocks = [
                pcb._render_board_footprint_block(
                    "Resistor_SMD:R_0603_1608Metric",
                    reference=ref,
                    value="10k",
                    x_mm=x,
                    y_mm=y,
                    rotation=0,
                    pad_nets={"1": "SIGNAL"},
                )
                for ref, x, y in (("R1", 70, 50), ("R2", 90, 60))
            ]
            _append_objects(board, baseline, *blocks)
            _run_native_python(
                bin_dir / "python.exe",
                _NATIVE_PREPARE,
                board,
                Path("locked" if locked else "unlocked"),
                env=env,
            )
            before_bytes = board.read_bytes()
            before = board.read_text(encoding="utf-8")
            original = pcb._parse_board_footprint_blocks(before)
            assert set(original) == {"R1", "R2"}
            assert all(e["pad_nets"].get("1") == "SIGNAL" for e in original.values())
            initial = validation._placement_analysis_from_content(before)
            assert initial is not None
            assert initial.score == 100
            assert not initial.hard_failures

            rules = board.with_suffix(".kicad_dru")
            rule_bytes = _write_placement_rules(rules, rule_mode)
            _assert_native_drc_parity(board, board.with_name("before.json"))
            message = pcb._auto_place_force_directed_board_file()
            if rule_bytes is not None:
                assert rules.read_bytes() == rule_bytes
            else:
                assert not rules.exists()
            if rule_mode in ("violating", "malformed"):
                assert "rejected" in message, message
                expected = "courtyards_overlap" if rule_mode == "violating" else "rule loading"
                assert expected in message, message
                assert board.read_bytes() == before_bytes
            else:
                _assert_accepted_placement(board, before, locked, message)
        finally:
            reset_config()
            reset_connection()
            reset_live_edit_service()
    assert FIXTURE.read_bytes() == source_bytes
    assert stock.read_bytes() == stock_bytes


def test_native_dense_placement_rejects_new_silkscreen_edge_findings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = _installed_bin_dir(os.environ[OPT_IN])
    root = bin_dir.parent / "share/kicad/footprints"
    stock = root / "Resistor_SMD.pretty/R_0603_1608Metric.kicad_mod"
    source_bytes = FIXTURE.read_bytes()
    stock_bytes = stock.read_bytes()
    with (
        TemporaryDirectory(prefix="kicad-placement-dense-") as scratch,
        monkeypatch.context() as mp,
    ):
        board, env, _ = _configure_private_project(Path(scratch), bin_dir, mp)
        try:
            for key in ("KICAD10_TEMPLATE_DIR", "KICAD10_SYMBOL_DIR", "KICAD10_FOOTPRINT_DIR"):
                mp.setenv(key, env[key])
            get_config().footprint_library_dir = root
            get_config().pcb_file = board
            baseline = (
                board.read_text(encoding="utf-8")
                .replace("(version 20240101)", "(version 20250316)")
                .replace("(start 0 0) (end 100 60)", "(start 60 40) (end 92 100)")
            )
            blocks = [
                pcb._render_board_footprint_block(
                    "Resistor_SMD:R_0603_1608Metric",
                    reference=f"R{index + 1}",
                    value="10k",
                    x_mm=63 + (index % 6) * 5,
                    y_mm=45 + (index // 6) * 10,
                    rotation=0,
                    pad_nets={"1": f"ROW{index // 6 + 1}"},
                )
                for index in range(36)
            ]
            _append_objects(board, baseline, *blocks)
            _run_native_python(
                bin_dir / "python.exe", _NATIVE_PREPARE, board, Path("locked"), env=env
            )
            before = board.read_bytes()
            report = board.with_name("before.json")
            assert _drc_types(board, report) == []
            assert len(json.loads(report.read_text(encoding="utf-8"))["unconnected_items"]) == 30
            initial = validation._placement_analysis_from_content(before.decode("utf-8"))
            assert initial is not None
            assert initial.score == 95
            assert not initial.hard_failures

            message = pcb._auto_place_force_directed_board_file()

            assert "rejected" in message, message
            assert "silk_edge_clearance" in message
            assert board.read_bytes() == before
        finally:
            reset_config()
            reset_connection()
            reset_live_edit_service()
    assert FIXTURE.read_bytes() == source_bytes
    assert stock.read_bytes() == stock_bytes


def _mixed_footprint_specs() -> list[tuple[str, str, str, float, float, dict[str, str]]]:
    # Synthetic partial nets: this is a physical search fixture, not a circuit design.
    specs = [
        (
            "U1",
            "RF_Module:ESP32-WROOM-32E",
            "ESP32-WROOM-32E",
            76,
            55,
            {"1": "GND", "2": "3V3", "34": "UART_RX", "35": "UART_TX", "39": "GND"},
        ),
        (
            "J1",
            "Connector_USB:USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal",
            "USB-C",
            76,
            95,
            {
                "A1": "GND",
                "B1": "GND",
                "A12": "GND",
                "B12": "GND",
                "A4": "VBUS",
                "B4": "VBUS",
                "A9": "VBUS",
                "B9": "VBUS",
                "A6": "USB_D_P",
                "B6": "USB_D_P",
                "A7": "USB_D_N",
                "B7": "USB_D_N",
                "A5": "CC1",
                "B5": "CC2",
                "SH": "GND",
            },
        ),
        (
            "U2",
            "Package_DFN_QFN:QFN-28-1EP_5x5mm_P0.5mm_EP3.35x3.35mm",
            "CP2102N-like",
            76,
            83,
            {
                "1": "GND",
                "2": "USB_D_P",
                "3": "USB_D_N",
                "4": "3V3",
                "5": "UART_RX",
                "6": "UART_TX",
                "29": "GND",
            },
        ),
        (
            "U3",
            "Package_TO_SOT_SMD:SOT-23-5",
            "LDO-like",
            85,
            75,
            {"1": "VBUS", "2": "GND", "5": "3V3"},
        ),
    ]
    positions = [(x, y) for y in (51, 54, 57, 60, 63, 66, 69) for x in (63, 89)]
    positions += [
        (x, y)
        for y in (72, 77, 82, 87, 92, 97)
        for x in (63, 69, 75, 81, 89)
        if not (70 <= x <= 82 and 79 <= y <= 87)
        and not (81 <= x <= 89 and 72 <= y <= 77)
        and not (69 <= x <= 81 and y >= 92)
    ]
    positions += [(66, 87), (86, 87)]
    signals = ("UART_RX", "UART_TX", "USB_D_P", "USB_D_N", "CC1", "CC2")
    for index, (x, y) in enumerate(positions):
        if index < 12:
            specs.append(
                (
                    f"C{index + 1}",
                    "Capacitor_SMD:C_0603_1608Metric",
                    "100n",
                    x,
                    y,
                    {"1": "3V3" if index < 8 else "VBUS", "2": "GND"},
                )
            )
        else:
            specs.append(
                (
                    f"R{index - 11}",
                    "Resistor_SMD:R_0603_1608Metric",
                    "10k",
                    x,
                    y,
                    {"1": signals[index % 6], "2": "GND"},
                )
            )
    return specs


@pytest.mark.parametrize(
    "rule_mode",
    ["none", "legalization", "batch", "decoupling", "outside", "overlap", "short-overlap"],
)
def test_native_mixed_board_selects_nonregressing_placement(
    monkeypatch: pytest.MonkeyPatch,
    rule_mode: str,
) -> None:
    from types import SimpleNamespace

    from kicad_mcp.tools import design_intent_state
    from kicad_mcp.validation.drc_report import newly_reported_drc_violations

    bin_dir = _installed_bin_dir(os.environ[OPT_IN])
    lib = bin_dir.parent / "share/kicad/footprints"
    specs = _mixed_footprint_specs()
    sources = {FIXTURE}
    for _, footprint, *_ in specs:
        group, name = footprint.split(":")
        sources.add(lib / f"{group}.pretty" / f"{name}.kicad_mod")
    original_bytes = {source: source.read_bytes() for source in sources}
    with (
        TemporaryDirectory(prefix="kicad-placement-mixed-") as scratch,
        monkeypatch.context() as mp,
    ):
        board, env, _ = _configure_private_project(Path(scratch), bin_dir, mp)
        try:
            for key in ("KICAD10_TEMPLATE_DIR", "KICAD10_SYMBOL_DIR", "KICAD10_FOOTPRINT_DIR"):
                mp.setenv(key, env[key])
            get_config().footprint_library_dir = lib
            get_config().pcb_file = board
            baseline = (
                board.read_text(encoding="utf-8")
                .replace("(version 20240101)", "(version 20250316)")
                .replace("(start 0 0) (end 100 60)", "(start 60 40) (end 92 100)")
            )
            blocks = [
                pcb._render_board_footprint_block(
                    fp, reference=ref, value=value, x_mm=x, y_mm=y, rotation=0, pad_nets=nets
                )
                for ref, fp, value, x, y, nets in specs
            ]
            _append_objects(board, baseline, *blocks)
            _run_native_python(
                bin_dir / "python.exe",
                """import pcbnew, sys
board = pcbnew.LoadBoard(sys.argv[1])
for footprint in board.GetFootprints():
    if footprint.GetReference() in ("U1", "J1"):
        footprint.SetLocked(True)
assert pcbnew.SaveBoard(sys.argv[1], board)
""",
                board,
                env=env,
            )
            displaced = {"outside": (95, 92), "overlap": (79, 83), "short-overlap": (76, 83)}
            if rule_mode in displaced:
                # A previously feasible board now has one invalid movable part.
                x, y = displaced[rule_mode]
                original_content = board.read_text(encoding="utf-8")
                r16 = pcb._parse_board_footprint_blocks(original_content)["R16"]
                moved = pcb._replace_root_at(r16["block"], x_mm=x, y_mm=y, rotation=0)
                board.write_bytes(
                    pcb._replace_board_blocks(original_content, {"R16": moved}, []).encode("utf-8")
                )
            before = board.read_text(encoding="utf-8")
            original = pcb._parse_board_footprint_blocks(before)
            assert len(original) == 36
            if rule_mode == "decoupling":
                # Synthetic placement constraints, not a validated connector drawing
                # or an electrical decoupling recommendation.
                intent = design_intent_state.ProjectDesignIntent.model_validate(
                    {
                        "connector_refs": ["J1"],
                        "decoupling_pairs": [
                            {"ic_ref": "U1", "cap_refs": ["C1"], "max_distance_mm": 3.0}
                        ],
                        "mechanical": {
                            "connector_placement": [
                                {"ref": "J1", "edge": "bottom", "margin_mm": 5}
                            ],
                            "connector_mating": [
                                {
                                    "ref": "J1",
                                    "footprint_id": original["J1"]["name"],
                                    "edge": "bottom",
                                    "datum_x_mm": 0,
                                    "datum_y_mm": 5,
                                    "normal_local": "bottom",
                                    "max_datum_error_mm": 0.1,
                                }
                            ],
                        },
                        "rf_keepout_regions": [
                            {
                                "name": "fixture antenna strip",
                                "x_mm": 76,
                                "y_mm": 41,
                                "w_mm": 32,
                                "h_mm": 2,
                            }
                        ],
                    }
                )
                mp.setattr(
                    design_intent_state,
                    "resolve_design_intent",
                    lambda: SimpleNamespace(resolved=intent),
                )
            initial = validation._placement_analysis_from_content(before)
            assert initial is not None
            expected_initial_score = {
                "outside": 75,
                "overlap": 75,
                "short-overlap": 75,
                "decoupling": 90,
            }.get(rule_mode, 95)
            assert initial.score == expected_initial_score
            expected_hard = {
                "outside": ["Outside-board refs: R16"],
                "overlap": ["Overlap refs: R16/U2"],
                "short-overlap": ["Overlap refs: R16/U2"],
            }.get(rule_mode, [])
            assert initial.hard_failures == expected_hard
            rules = board.with_suffix(".kicad_dru")
            custom_rule = (
                b'(version 1)\n(rule "R16 connector clearance" '
                b"(condition \"(A.Reference == 'R16' && B.Reference == 'J1') || "
                b"(A.Reference == 'J1' && B.Reference == 'R16')\") "
                b"(constraint courtyard_clearance (min 4mm)) (severity error))\n"
            )
            geometry_rule = (
                b'(version 1)\n(rule "C1 U2 clearance" '
                b"(condition \"(A.Reference == 'C1' && B.Reference == 'U2') || "
                b"(A.Reference == 'U2' && B.Reference == 'C1')\") "
                b"(constraint courtyard_clearance (min 7mm)) (severity error))\n"
            )
            if rule_mode in ("legalization", "batch"):
                if rule_mode == "batch":
                    geometry_rule += custom_rule.split(b"\n", 1)[1]
                rules.write_bytes(geometry_rule)
            before_report = board.with_name("before.json")
            types = sorted(_drc_types(board, before_report))
            if rule_mode in ("overlap", "short-overlap"):
                assert "courtyards_overlap" in types
                expected_findings = 28 if rule_mode == "overlap" else 25
                assert len(types) == expected_findings
            else:
                assert types == ["drill_out_of_range"] * 12 + ["hole_clearance"] * 4
            before_bytes = board.read_bytes()
            message = pcb._auto_place_force_directed_board_file()
            if rule_mode == "short-overlap":
                assert "additional unconnected items" in message
                assert '"GND": 41 -> 42 (+1)' in message
                assert "Inspect these nets" in message
                assert "Review only: rejected placement" in message
                moves = json.loads(message.split("Proposed moves (JSON):\n", 1)[1])
                assert len(moves) == 29
                assert next(move for move in moves if move["ref"] == "R16") == {
                    "ref": "R16",
                    "from_mm": [76.0, 83.0],
                    "to_mm": [70.0, 81.0],
                }
                assert not {move["ref"] for move in moves} & {"U1", "J1"}
                assert board.read_bytes() == before_bytes
                assert all(source.read_bytes() == data for source, data in original_bytes.items())
                return
            assert "completed" in message, message
            assert ("courtyard-guided placement accepted" in message) is (
                rule_mode in ("none", "outside", "overlap")
            ), message
            after = board.read_text(encoding="utf-8")
            actual = pcb._parse_board_footprint_blocks(after)
            assert set(actual) == set(original)
            assert {ref: e["pad_nets"] for ref, e in actual.items()} == {
                ref: e["pad_nets"] for ref, e in original.items()
            }
            changed = [ref for ref in original if actual[ref]["block"] != original[ref]["block"]]
            if rule_mode == "none":
                assert len(changed) == 32
                assert (actual["C1"]["x_mm"], actual["C1"]["y_mm"]) == (80, 73)
                assert (actual["R16"]["x_mm"], actual["R16"]["y_mm"]) == (87, 79)
                assert "121.0000" in message
            elif rule_mode == "overlap":
                assert len(changed) == 30
                position = (actual["R16"]["x_mm"], actual["R16"]["y_mm"])
                assert position == (70, 72)
                assert "19.0000" in message
            elif rule_mode == "outside":
                assert len(changed) == 29
                position = (actual["R16"]["x_mm"], actual["R16"]["y_mm"])
                assert position == (87, 87)
                assert "134.0000" in message
            else:
                assert changed == ["R16"]
                assert (actual["R16"]["x_mm"], actual["R16"]["y_mm"]) == (
                    88 if rule_mode == "batch" else 83,
                    92,
                )
                assert ("first move" in message) is (rule_mode == "batch")
                if rule_mode == "decoupling":
                    assert not rules.exists()
                    assert "30.0000" in message
                else:
                    assert rules.read_bytes() == geometry_rule
            assert all(actual[r]["block"] == original[r]["block"] for r in ("U1", "J1"))
            assert all(actual[r]["rotation"] == original[r]["rotation"] for r in original)
            final = validation._placement_analysis_from_content(after)
            assert final is not None
            assert final.score >= initial.score
            if rule_mode in ("outside", "overlap"):
                assert final.score == 95
            assert not final.hard_failures
            if rule_mode == "decoupling":
                assert (
                    final.checked_connectors
                    == final.checked_decoupling_pairs
                    == final.checked_keepouts
                    == 1
                )
                key = ("U1", ("C1",), 3.0)
                assert initial.decoupling_pad_distances[key] == pytest.approx(5.02500995)
                assert final.decoupling_pad_distances[key] == pytest.approx(5.02500995)
            after_report = board.with_name("after.json")
            _drc_types(board, after_report)
            previous = json.loads(before_report.read_text(encoding="utf-8"))
            current = json.loads(after_report.read_text(encoding="utf-8"))
            assert newly_reported_drc_violations(previous, current) == []
            assert len(previous["unconnected_items"]) == len(current["unconnected_items"]) == 84
            assert previous["ignored_checks"] == current["ignored_checks"]
        finally:
            reset_config()
            reset_connection()
            reset_live_edit_service()
    assert all(source.read_bytes() == data for source, data in original_bytes.items())
