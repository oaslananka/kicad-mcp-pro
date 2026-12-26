"""Regression: a value changed in the schematic must reach the footprint on the board.

pcb_sync_from_schematic compared footprint names, pad nets and DNP, never the
value, so after an edit the schematic said 22k, the board still said 10k and the
sync reported nothing to do.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from kicad_mcp.server import build_server
from tests.conftest import call_tool_text
from tests.integration.test_pcb_sync_pad_nets import _board_with_two_resistors, _footprint

VALUE = '(property "Value" "{}"'


@pytest.mark.anyio
async def test_sync_carries_a_changed_value_and_touches_nothing_else(
    sample_project: Path, mock_kicad: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = build_server("full")
    board = await _board_with_two_resistors(server, sample_project, monkeypatch)
    before = board.read_text(encoding="utf-8")
    assert VALUE.format("10k") in _footprint(before, "R1")

    edited = await call_tool_text(
        server, "sch_update_properties", {"reference": "R1", "field": "Value", "value": "22k"}
    )
    assert "pcb_sync_from_schematic" in edited, edited

    report = await call_tool_text(server, "pcb_sync_from_schematic", {})
    assert "Values updated on existing footprints: 1" in report, report
    assert "- R1: 10k -> 22k" in report
    after = board.read_text(encoding="utf-8")
    assert _footprint(after, "R2") == _footprint(before, "R2")
    assert _footprint(after, "R1") == _footprint(before, "R1").replace(
        VALUE.format("10k"), VALUE.format("22k")
    )

    again = await call_tool_text(server, "pcb_sync_from_schematic", {})
    assert "already contains" in again, again
    assert board.read_text(encoding="utf-8") == after


@pytest.mark.anyio
async def test_other_fields_do_not_ask_for_a_board_sync(
    sample_project: Path, mock_kicad: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = build_server("full")
    await _board_with_two_resistors(server, sample_project, monkeypatch)
    edited = await call_tool_text(
        server, "sch_update_properties", {"reference": "R1", "field": "MPN", "value": "RC0805"}
    )
    assert "pcb_sync_from_schematic" not in edited, edited
