"""Regression: IPC UpdateItems must not silently lose table/reference-point edits.

KiCad 10.0.8 / kicad-python 0.9.0 can return UpdateItems results for PCB
tables and reference points while silently keeping the original values.
The MCP must refuse these updates with a clear error (issue 2013).
"""

from __future__ import annotations

import pytest

from kicad_mcp.pcb.footprint_transform import reject_silent_loss_update_items


class Table:
    """Minimal stand-in whose type name matches kipy.board_types.Table."""


class ReferencePoint:
    """Minimal stand-in whose type name matches kipy.board_types.ReferencePoint."""


class FootprintInstance:
    """A normal board item type that UpdateItems can mutate."""


def test_rejects_table_update_items() -> None:
    with pytest.raises(RuntimeError, match=r"Native UpdateItems refused for Table"):
        reject_silent_loss_update_items([Table()])


def test_rejects_reference_point_update_items() -> None:
    with pytest.raises(RuntimeError, match=r"Native UpdateItems refused for ReferencePoint"):
        reject_silent_loss_update_items([ReferencePoint()])


def test_rejects_when_silent_loss_item_is_among_others() -> None:
    with pytest.raises(RuntimeError, match=r"silently lose this update"):
        reject_silent_loss_update_items([FootprintInstance(), Table()])


def test_allows_non_silent_loss_items() -> None:
    reject_silent_loss_update_items([FootprintInstance(), object()])


def test_allows_empty_update_items() -> None:
    reject_silent_loss_update_items([])
