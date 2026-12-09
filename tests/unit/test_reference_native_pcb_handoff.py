"""Bounded private initial handoff; no general project-copy or agent authority."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import reference_native_pcb_handoff as handoff


def test_handoff_outside_private_mounts_is_refused(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(handoff.launcher, "_private_mounts", lambda: False)
    native = Mock()
    monkeypatch.setattr(handoff, "_native_board_graph", native)
    with pytest.raises(handoff.NativeWriteError, match="private"):
        handoff.prepare_initial_board(tmp_path / "main.kicad_pcb")
    native.assert_not_called()


def test_unassigned_component_is_not_a_transferable_graph(tmp_path: Path) -> None:
    xml = tmp_path / "graph.xml"
    xml.write_text(
        '<export><components><comp ref="R1"><value>10k</value></comp></components>'
        '<nets><net name="A"><node ref="R1" pin="1"/></net></nets></export>',
        encoding="utf-8",
    )
    with pytest.raises(handoff.NativeWriteError, match="footprint"):
        handoff._expected_graph(xml)


def test_duplicate_pin_membership_is_refused(tmp_path: Path) -> None:
    xml = tmp_path / "graph.xml"
    xml.write_text(
        '<export><components><comp ref="R1"><value>10k</value>'
        "<footprint>Resistor_SMD:R_0805_2012Metric</footprint></comp></components>"
        '<nets><net name="A"><node ref="R1" pin="1"/></net>'
        '<net name="B"><node ref="R1" pin="1"/></net></nets></export>',
        encoding="utf-8",
    )
    with pytest.raises(handoff.NativeWriteError, match="pin"):
        handoff._expected_graph(xml)
