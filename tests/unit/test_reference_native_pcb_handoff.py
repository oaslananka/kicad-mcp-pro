"""Bounded private initial handoff; no general project-copy or agent authority."""

import sys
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


@pytest.mark.parametrize("physical", [["A1", "SH", "SH", "SH", "SH"], ["A1", "SH"]])
def test_expected_graph_uses_independent_physical_pad_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, physical: list[str]
) -> None:
    xml = tmp_path / "graph.xml"
    xml.write_text(
        '<export><components><comp ref="J1"><value>USB</value>'
        "<footprint>Connector_USB:USB_C_Receptacle_GCT_USB4085</footprint></comp>"
        '</components><nets><net name="GND"><node ref="J1" pin="A1"/></net>'
        '<net name="SHIELD"><node ref="J1" pin="SH"/></net></nets></export>',
        encoding="utf-8",
    )
    fp = "Connector_USB:USB_C_Receptacle_GCT_USB4085"
    inventory = Mock(return_value={fp: physical})
    monkeypatch.setattr(handoff, "_stock_pad_numbers", inventory)
    expected = handoff._expected_physical_graph(xml)
    assert expected["footprints"] == [
        ["J1", fp, "USB", sorted([n, "GND" if n == "A1" else "SHIELD"] for n in physical)]
    ]
    inventory.assert_called_once_with((fp,))


@pytest.mark.parametrize("physical", [["A1"], ["A1", "SH", "EXTRA"], ["A1", "SH", ""]])
def test_physical_graph_refuses_incomplete_or_unmapped_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, physical: list[str]
) -> None:
    xml = tmp_path / "graph.xml"
    xml.write_text(
        '<export><components><comp ref="J1"><value>USB</value>'
        "<footprint>Connector_USB:USB_C_Receptacle_GCT_USB4085</footprint></comp>"
        '</components><nets><net name="GND"><node ref="J1" pin="A1"/></net>'
        '<net name="SHIELD"><node ref="J1" pin="SH"/></net></nets></export>',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        handoff,
        "_stock_pad_numbers",
        lambda _: {"Connector_USB:USB_C_Receptacle_GCT_USB4085": physical},
    )
    with pytest.raises(handoff.NativeWriteError, match="physical pad"):
        handoff._expected_physical_graph(xml)


@pytest.mark.parametrize(
    "identity",
    [
        "../Connector_USB:USB",
        "Connector_USB:../USB",
        "Connector_USB:USB/extra",
        "Connector_USB:USB\\extra",
        "Connector_USB:USB:extra",
        ":USB",
        "Connector_USB:",
        "Connector_USB:..",
    ],
)
def test_stock_footprint_identity_refuses_path_escape(identity: str) -> None:
    with pytest.raises(handoff.NativeWriteError, match="stock footprint identity"):
        handoff._stock_footprint_path(identity)


@pytest.mark.parametrize("mutation", ["missing", "extra", "wrong_net"])
def test_initial_handoff_rejects_wrong_physical_multiplicity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutation: str
) -> None:
    from copy import deepcopy

    board = tmp_path / "main.kicad_pcb"
    empty = {"tracks": 0, "zones": 0, "footprints": []}
    expected = {
        "tracks": 0,
        "zones": 0,
        "footprints": [["J1", "Connector_USB:USB", "USB", [["SH", "SHIELD"]] * 4]],
    }
    observed = deepcopy(expected)
    pads = observed["footprints"][0][3]
    if mutation == "missing":
        pads.pop()
    elif mutation == "extra":
        pads.append(["SH", "SHIELD"])
    else:
        pads[0] = ["SH", "GND"]
    monkeypatch.setattr(handoff.launcher, "_private_mounts", lambda: True)
    monkeypatch.setattr(handoff, "_source_snapshot", lambda _: {})
    monkeypatch.setattr(handoff, "_native_board_graph", Mock(side_effect=[empty, observed]))
    monkeypatch.setattr(handoff, "_expected_physical_graph", lambda _: expected)
    monkeypatch.setattr(handoff.subprocess, "run", Mock())
    from unittest.mock import AsyncMock

    monkeypatch.setattr(handoff, "_sync_offline", AsyncMock())
    with pytest.raises(handoff.NativeWriteError, match="native graph or source mismatch"):
        handoff.prepare_initial_board(board)


def _project(root: Path) -> Path:
    root.mkdir(mode=0o700)
    for name in ("main.kicad_sch", "child.kicad_sch", "main.kicad_pcb", "main.kicad_pro"):
        (root / name).write_text(name, encoding="utf-8")
    return root


@pytest.mark.skipif(sys.platform != "linux", reason="private native launcher is Linux-only")
def test_project_pin_is_exact_and_copy_is_independent(tmp_path: Path) -> None:
    source = _project(tmp_path / "source")
    snapshot = handoff.read_project_snapshot(source)
    assert snapshot.board_name == "main.kicad_pcb"
    assert snapshot.digest.startswith("sha256:")
    staged = tmp_path / "staged"
    staged.mkdir(mode=0o700)
    handoff.stage_pinned_project(source, staged, snapshot.digest)
    assert handoff.read_project_snapshot(staged) == snapshot
    (staged / "main.kicad_pcb").write_text("edited", encoding="utf-8")
    assert handoff.read_project_snapshot(source) == snapshot
    assert handoff.read_project_snapshot(staged).digest != snapshot.digest
    empty = tmp_path / "empty"
    empty.mkdir(mode=0o700)
    with pytest.raises(handoff.NativeWriteError, match="digest"):
        handoff.stage_pinned_project(source, empty, "sha256:" + "0" * 64)
    assert not list(empty.iterdir())


@pytest.mark.parametrize("entry", ["extra.txt", "fp-lib-table", "other.kicad_pcb", "nested"])
@pytest.mark.skipif(sys.platform != "linux", reason="private native launcher is Linux-only")
def test_project_snapshot_refuses_unreviewed_inventory(tmp_path: Path, entry: str) -> None:
    source = _project(tmp_path / "source")
    if entry == "nested":
        (source / entry).mkdir()
    else:
        (source / entry).write_text("extra", encoding="utf-8")
    with pytest.raises(handoff.NativeWriteError):
        handoff.read_project_snapshot(source)


@pytest.mark.skipif(sys.platform != "linux", reason="private native launcher is Linux-only")
def test_project_snapshot_refuses_links(tmp_path: Path) -> None:
    import os

    source = _project(tmp_path / "source")
    outside = tmp_path / "outside.kicad_sch"
    outside.write_text("outside", encoding="utf-8")
    link = source / "linked.kicad_sch"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlink unavailable")
    with pytest.raises((OSError, handoff.NativeWriteError)):
        handoff.read_project_snapshot(source)
    link.unlink()
    os.link(outside, link)
    with pytest.raises(handoff.NativeWriteError):
        handoff.read_project_snapshot(source)
    assert outside.read_text() == "outside"


@pytest.mark.skipif(sys.platform != "linux", reason="private native launcher is Linux-only")
def test_changed_staged_source_refused(tmp_path: Path) -> None:
    source = _project(tmp_path / "source")
    snapshot = handoff.read_project_snapshot(source)
    (source / snapshot.board_name).write_text("changed board", encoding="utf-8")
    handoff.verify_staged_sources(source, snapshot)
    (source / "child.kicad_sch").write_text("other.kicad_sch", encoding="utf-8")
    with pytest.raises(handoff.NativeWriteError, match="changed"):
        handoff.verify_staged_sources(source, snapshot)


@pytest.mark.skipif(sys.platform != "linux", reason="private native launcher is Linux-only")
@pytest.mark.parametrize(
    "change", ["root", "format", "wrong_root", "rules", "duplicate", "missing"]
)
def test_post_save_project_normalization_is_bounded(tmp_path: Path, change: str) -> None:
    import json

    source = _project(tmp_path / "source")
    pro = source / "main.kicad_pro"
    original = {
        "schematic": {"top_level_sheets": []},
        "board": {"rules": {"min_track_width": 0.25}},
    }
    pro.write_text(json.dumps(original), encoding="utf-8")
    snapshot = handoff.read_project_snapshot(source)
    updated = json.loads(pro.read_text())
    if change != "format":
        updated["schematic"]["top_level_sheets"] = [
            {
                "filename": "main.kicad_sch",
                "name": "main",
                "uuid": "00000000-0000-0000-0000-000000000000",
            }
        ]
    if change == "wrong_root":
        updated["schematic"]["top_level_sheets"][0]["filename"] = "child.kicad_sch"
    if change == "rules":
        updated["board"]["rules"]["min_track_width"] = 0.1
    if change == "missing":
        del updated["board"]
    content = json.dumps(updated, indent=2)
    if change == "duplicate":
        content = content.replace('"board": {', '"board": {}, "board": {')
    pro.write_text(content, encoding="utf-8")
    with pytest.raises(handoff.NativeWriteError):
        handoff.verify_staged_sources(source, snapshot)
    if change in {"root", "format"}:
        saved = handoff.verify_staged_sources(source, snapshot, allow_native_normalization=True)
        assert dict(saved.files)["main.kicad_pro"] == pro.read_bytes()
        assert saved.digest != snapshot.digest
    else:
        with pytest.raises(handoff.NativeWriteError):
            handoff.verify_staged_sources(source, snapshot, allow_native_normalization=True)


@pytest.mark.parametrize(
    ("original", "changed"),
    [
        (b"{}", b'{"schematic":{"top_level_sheets":[]}}'),
        (b'{"rule":true}', b'{"rule":1}'),
        (b'{"rule":0.250000000000000001}', b'{"rule":0.250000000000000002}'),
        (b'{"rule":NaN}', b'{"rule":NaN}'),
        (b'{"rule":1,"rule":2}', b'{"rule":2}'),
    ],
)
def test_normalization_never_hides_settings_changes(original: bytes, changed: bytes) -> None:
    assert not handoff._native_settings_match(original, changed, "main.kicad_pcb")


@pytest.mark.skipif(sys.platform != "linux", reason="private native launcher is Linux-only")
def test_pinned_root_rules_are_copied_and_immutable(tmp_path: Path) -> None:
    source = _project(tmp_path / "source")
    before = handoff.read_project_snapshot(source)
    rule = source / "main.kicad_dru"
    rule.write_text('(version 1)\n(rule "width" (constraint track_width (min 0.4mm)))\n')
    snapshot = handoff.read_project_snapshot(source)
    assert snapshot.digest != before.digest
    staged = tmp_path / "staged"
    staged.mkdir(mode=0o700)
    handoff.stage_pinned_project(source, staged, snapshot.digest)
    assert handoff.read_project_snapshot(staged) == snapshot
    assert (staged / rule.name).read_bytes() == rule.read_bytes()
    assert handoff.verify_staged_sources(staged, snapshot) == snapshot
    (staged / rule.name).write_text(rule.read_text().replace("0.4mm", "0.2mm"))
    with pytest.raises(handoff.NativeWriteError, match="changed"):
        handoff.verify_staged_sources(staged, snapshot, allow_native_normalization=True)
    (staged / rule.name).unlink()
    with pytest.raises(handoff.NativeWriteError, match="inventory"):
        handoff.verify_staged_sources(staged, snapshot)
    assert handoff.read_project_snapshot(source) == snapshot


@pytest.mark.skipif(sys.platform != "linux", reason="private native launcher is Linux-only")
def test_unrelated_rules_are_not_accepted(tmp_path: Path) -> None:
    source = _project(tmp_path / "source")
    (source / "child.kicad_dru").write_text("(version 1)")
    with pytest.raises(handoff.NativeWriteError):
        handoff.read_project_snapshot(source)
