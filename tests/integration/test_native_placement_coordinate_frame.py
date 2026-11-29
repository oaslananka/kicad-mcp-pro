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
