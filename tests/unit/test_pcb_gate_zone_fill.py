"""Zone-fill verification for the PCB gate (read-only, BLOCKED when unverifiable)."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import pytest

from kicad_mcp.tools import export_support, validation
from kicad_mcp.validation.zone_fill import (
    _canonical_outline,
    drc_outcome_changes,
    fill_geometry_changes,
    scan_zone_fill,
)

FILLED_ZONE = """
	(zone
		(net 1)
		(net_name "GND")
		(layers "F&B.Cu")
		(uuid "11111111-1111-1111-1111-111111111111")
		(fill yes (thermal_gap 0.5) (thermal_bridge_width 0.5))
		(polygon (pts (xy 0 0) (xy 10 0) (xy 10 10)))
		(filled_polygon (layer "F.Cu") (pts (xy 1 1) (xy 9 1) (xy 9 9)))
		(filled_polygon (layer "B.Cu") (pts (xy 1 1) (xy 9 1) (xy 9 9)))
	)"""

UNFILLED_ZONE = """
	(zone
		(net 2)
		(net_name "+3V3")
		(layer "F.Cu")
		(uuid "22222222-2222-2222-2222-222222222222")
		(fill yes (thermal_gap 0.5) (thermal_bridge_width 0.5))
		(polygon (pts (xy 0 0) (xy 10 0) (xy 10 10)))
	)"""

KEEPOUT_ZONE = """
	(zone
		(net 0)
		(net_name "")
		(layer "F.Cu")
		(uuid "33333333-3333-3333-3333-333333333333")
		(keepout (tracks not_allowed) (vias not_allowed) (pads allowed))
		(fill (thermal_gap 0.5))
		(polygon (pts (xy 0 0) (xy 10 0) (xy 10 10)))
	)"""

SILK_ZONE = """
	(zone
		(net 0)
		(net_name "")
		(layer "F.SilkS")
		(uuid "44444444-4444-4444-4444-444444444444")
		(polygon (pts (xy 0 0) (xy 10 0) (xy 10 10)))
	)"""

PAD_WITH_ZONE_CONNECT = """
	(footprint "R"
		(pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (zone_connect 2))
		(property "Value" "(zone fake)")
	)"""


def _board(*parts: str) -> str:
    return "(kicad_pcb\n\t(version 20260206)\n" + "\n".join(parts) + "\n)\n"


def test_scan_reports_nothing_for_a_board_without_zones() -> None:
    scan = scan_zone_fill(_board())

    assert 0 == scan.copper_zones
    assert [] == scan.unfilled


def test_scan_accepts_a_filled_zone() -> None:
    scan = scan_zone_fill(_board(FILLED_ZONE))

    assert 1 == scan.copper_zones
    assert [] == scan.unfilled


def test_scan_flags_a_copper_zone_without_filled_polygons() -> None:
    scan = scan_zone_fill(_board(FILLED_ZONE, UNFILLED_ZONE))

    assert 2 == scan.copper_zones
    assert 1 == len(scan.unfilled)
    assert "+3V3" in scan.unfilled[0]
    assert "F.Cu" in scan.unfilled[0]


PARTLY_FILLED_ZONE = """
	(zone
		(net 1)
		(net_name "GND")
		(layers "F.Cu" "B.Cu")
		(uuid "55555555-5555-5555-5555-555555555555")
		(fill yes (thermal_gap 0.5) (thermal_bridge_width 0.5))
		(polygon (pts (xy 0 0) (xy 10 0) (xy 10 10)))
		(filled_polygon (layer "F.Cu") (pts (xy 1 1) (xy 9 1) (xy 9 9)))
	)"""


def test_scan_flags_a_multi_layer_zone_filled_on_only_one_of_its_layers() -> None:
    scan = scan_zone_fill(_board(PARTLY_FILLED_ZONE))

    assert 1 == scan.copper_zones
    assert 1 == len(scan.unfilled)
    assert "B.Cu" in scan.unfilled[0]
    assert "no stored fill on B.Cu" in scan.unfilled[0]


def test_scan_flags_the_f_and_b_shorthand_filled_on_only_one_layer() -> None:
    shorthand = PARTLY_FILLED_ZONE.replace('(layers "F.Cu" "B.Cu")', '(layers "F&B.Cu")')

    scan = scan_zone_fill(_board(shorthand))

    assert 1 == len(scan.unfilled)
    assert "no stored fill on B.Cu" in scan.unfilled[0]
    assert "F.Cu" not in scan.unfilled[0].split("no stored fill on")[1]


def test_scan_flags_a_shorthand_zone_with_no_fill_on_either_layer() -> None:
    bare = FILLED_ZONE.replace("filled_polygon", "other_thing")

    scan = scan_zone_fill(_board(bare))

    assert 1 == len(scan.unfilled)
    assert "no stored fill on F.Cu, B.Cu" in scan.unfilled[0]


def test_scan_accepts_a_multi_layer_zone_filled_on_every_layer() -> None:
    both = PARTLY_FILLED_ZONE.replace(
        "\n\t)", '\n\t\t(filled_polygon (layer "B.Cu") (pts (xy 1 1) (xy 9 1) (xy 9 9)))\n\t)'
    )

    assert [] == scan_zone_fill(_board(both)).unfilled


def test_scan_only_requires_fill_on_the_copper_layers_of_a_mixed_layer_zone() -> None:
    mixed = PARTLY_FILLED_ZONE.replace('(layers "F.Cu" "B.Cu")', '(layers "F.Cu" "F.Mask")')

    assert [] == scan_zone_fill(_board(mixed)).unfilled


def test_scan_ignores_rule_areas_and_non_copper_zones_and_zone_connect() -> None:
    scan = scan_zone_fill(_board(KEEPOUT_ZONE, SILK_ZONE, PAD_WITH_ZONE_CONNECT))

    assert 0 == scan.copper_zones
    assert [] == scan.unfilled


def test_scan_reads_the_net_from_the_quoted_net_token_of_newer_boards() -> None:
    newer = UNFILLED_ZONE.replace("(net 2)", "").replace('(net_name "+3V3")', '(net "+3V3")')

    scan = scan_zone_fill(_board(newer))

    assert "+3V3" in scan.unfilled[0]


def test_scan_reports_a_zone_whose_fill_is_disabled() -> None:
    disabled = UNFILLED_ZONE.replace("(fill yes (thermal_gap 0.5) (thermal_bridge_width 0.5))", "")

    scan = scan_zone_fill(_board(disabled))

    assert 1 == len(scan.unfilled)


def test_fill_geometry_changes_skips_non_copper_keepout_and_zoneless_outlines() -> None:
    zone_without_polygon = """
	(zone
		(net 3)
		(layer "F.Cu")
		(filled_polygon (layer "F.Cu") (pts (xy 1 1) (xy 9 1) (xy 9 9)))
	)"""
    board = _board(FILLED_ZONE, KEEPOUT_ZONE, SILK_ZONE, zone_without_polygon)

    assert [] == fill_geometry_changes(board, board)


def test_drc_outcome_changes_is_empty_for_identical_reports() -> None:
    report = {
        "violations": [{"type": "clearance", "items": [{"description": "Track [GND]"}]}],
        "unconnected_items": [{"type": "unconnected_items", "items": [{"description": "Pad [A]"}]}],
    }

    assert [] == drc_outcome_changes(report, json.loads(json.dumps(report)))


def test_drc_outcome_changes_describes_what_a_refill_changes() -> None:
    stored = {
        "violations": [],
        "unconnected_items": [
            {"type": "unconnected_items", "items": [{"description": "Pad 1 [GND] of C1"}]},
            {"type": "unconnected_items", "items": [{"description": "Pad 2 [VCC] of C2"}]},
        ],
    }
    refilled = {
        "violations": [{"type": "isolated_copper", "items": [{"description": "Zone [GND]"}]}],
        "unconnected_items": [
            {"type": "unconnected_items", "items": [{"description": "Pad 2 [VCC] of C2"}]},
        ],
    }

    changes = drc_outcome_changes(stored, refilled)

    assert any("unconnected_items 2 -> 1" in change for change in changes)
    assert any("violations 0 -> 1" in change for change in changes)


# ---- gate integration -----------------------------------------------------------------


def _clean_report() -> dict[str, object]:
    return {"violations": [], "unconnected_items": [], "items_not_passing_courtyard": []}


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    board_text: str | None,
    *,
    report: dict[str, object] | None = None,
    probe: object = None,
) -> list[str]:
    """Patch the gate's inputs; return a list that records refill-probe calls."""
    calls: list[str] = []
    board = tmp_path / "demo.kicad_pcb"
    if board_text is not None:
        board.write_text(board_text, encoding="utf-8")
    drc = report if report is not None else _clean_report()
    monkeypatch.setattr(validation, "_get_pcb_file", lambda: board)
    monkeypatch.setattr(validation, "_run_drc_report", lambda name: (Path(name), drc, None))

    def fake_probe(path: Path) -> tuple[dict[str, object] | None, str | None, str | None]:
        calls.append(path.name)
        if probe is None:
            # A refill that reproduces both the DRC result and the stored fill.
            return json.loads(json.dumps(drc)), board_text, None
        return probe  # type: ignore[return-value]

    monkeypatch.setattr(validation, "_refill_probe_report", fake_probe)
    return calls


def test_gate_passes_without_zones_and_never_runs_the_refill_probe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = _wire(monkeypatch, tmp_path, _board())

    outcome = validation._evaluate_pcb_gate()

    assert "PASS" == outcome.status
    assert [] == calls


def test_gate_passes_when_a_fresh_refill_agrees_with_the_stored_fill(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = _wire(monkeypatch, tmp_path, _board(FILLED_ZONE))

    outcome = validation._evaluate_pcb_gate()

    assert "PASS" == outcome.status
    assert ["demo.kicad_pcb"] == calls
    assert any("Zone fill: 1 copper zone(s) filled and current" in d for d in outcome.details)


def test_gate_is_blocked_when_a_copper_zone_is_not_filled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = _wire(monkeypatch, tmp_path, _board(FILLED_ZONE, UNFILLED_ZONE))

    outcome = validation._evaluate_pcb_gate()

    assert "BLOCKED" == outcome.status
    assert [] == calls
    assert any(d.startswith("BLOCKED: ") and "+3V3" in d for d in outcome.details)
    assert any("pcb_refill_zones" in d for d in outcome.details)


def test_gate_is_blocked_when_the_stored_fill_is_stale(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stale = _clean_report()
    stale["unconnected_items"] = [
        {"type": "unconnected_items", "items": [{"description": "Pad 1 [GND] of C1"}]}
    ]
    _wire(
        monkeypatch,
        tmp_path,
        _board(FILLED_ZONE),
        report=stale,
        probe=(_clean_report(), _board(FILLED_ZONE), None),
    )

    outcome = validation._evaluate_pcb_gate()

    assert "BLOCKED" == outcome.status
    assert any("stale" in d and "unconnected_items 1 -> 0" in d for d in outcome.details)
    # The connectivity findings from the stored fill stay visible next to the block.
    assert any(d.startswith("FAIL: net GND") for d in outcome.details)


def test_gate_is_blocked_when_the_refill_probe_cannot_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _wire(monkeypatch, tmp_path, _board(FILLED_ZONE), probe=(None, None, "timed out"))

    outcome = validation._evaluate_pcb_gate()

    assert "BLOCKED" == outcome.status
    assert any("could not be verified" in d and "timed out" in d for d in outcome.details)


def test_gate_is_blocked_when_the_board_file_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _wire(monkeypatch, tmp_path, None)

    outcome = validation._evaluate_pcb_gate()

    assert "BLOCKED" == outcome.status
    assert any("zone fill" in d.lower() for d in outcome.details)


def test_gate_is_blocked_when_no_pcb_file_is_configured(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _wire(monkeypatch, tmp_path, _board())

    def missing() -> Path:
        raise ValueError("No PCB file is configured.")

    monkeypatch.setattr(validation, "_get_pcb_file", missing)

    assert "BLOCKED" == validation._evaluate_pcb_gate().status


def test_gate_keeps_fail_semantics_for_real_violations_on_a_filled_board(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    report = _clean_report()
    report["violations"] = [{"type": "clearance", "severity": "error", "description": "x"}]
    _wire(monkeypatch, tmp_path, _board(FILLED_ZONE), report=report)

    assert "FAIL" == validation._evaluate_pcb_gate().status


# ---- the refill probe itself ----------------------------------------------------------


def test_refill_probe_saves_the_refilled_copy_and_never_touches_the_board(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    board = tmp_path / "demo.kicad_pcb"
    board.write_text(_board(FILLED_ZONE), encoding="utf-8")
    (tmp_path / "demo.kicad_pro").write_text("{}", encoding="utf-8")
    (tmp_path / "fp-lib-table").write_text("(fp_lib_table)", encoding="utf-8")
    before = board.read_bytes()
    seen: list[list[str]] = []

    def fake_cli(variants: list[list[str]]) -> tuple[int, str, str]:
        (args,) = variants
        seen.append(args)
        out = Path(args[args.index("--output") + 1])
        copy = Path(args[-1])
        assert copy != board
        assert before == copy.read_bytes()
        assert (copy.parent / "demo.kicad_pro").is_file()
        assert (copy.parent / "fp-lib-table").is_file()
        out.write_text(json.dumps(_clean_report()), encoding="utf-8")
        copy.write_text(_board(FILLED_ZONE) + "; saved by kicad-cli", encoding="utf-8")
        return 0, "", ""

    monkeypatch.setattr(validation, "_run_cli_variants", fake_cli)

    report, refilled_text, error = validation._refill_probe_report(board)

    assert error is None
    assert _clean_report() == report
    assert refilled_text is not None
    assert refilled_text.endswith("; saved by kicad-cli")
    (args,) = seen
    assert "--refill-zones" in args
    assert "--save-board" in args
    assert before == board.read_bytes()
    assert not Path(args[-1]).parent.exists()


@pytest.mark.parametrize(
    ("result", "needle"),
    [((1, "", "boom"), "boom"), ((0, "", ""), "report")],
)
def test_refill_probe_reports_cli_failures(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, result: tuple[int, str, str], needle: str
) -> None:
    board = tmp_path / "demo.kicad_pcb"
    board.write_text(_board(FILLED_ZONE), encoding="utf-8")
    monkeypatch.setattr(validation, "_run_cli_variants", lambda _variants: result)

    report, refilled_text, error = validation._refill_probe_report(board)

    assert report is None
    assert refilled_text is None
    assert error is not None
    assert needle in error


def test_refill_probe_reports_a_missing_cli(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    board = tmp_path / "demo.kicad_pcb"
    board.write_text(_board(FILLED_ZONE), encoding="utf-8")

    def no_cli(_variants: list[list[str]]) -> tuple[int, str, str]:
        raise FileNotFoundError("kicad-cli is not available")

    monkeypatch.setattr(validation, "_run_cli_variants", no_cli)

    report, refilled_text, error = validation._refill_probe_report(board)

    assert report is None
    assert refilled_text is None
    assert error is not None
    assert "not available" in error


def test_gate_lists_blockers_before_the_per_net_lines(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    report = _clean_report()
    report["unconnected_items"] = [
        {"type": "unconnected_items", "items": [{"description": f"Pad 1 [N{i}] of R{i}"}]}
        for i in range(30)
    ]
    _wire(monkeypatch, tmp_path, _board(FILLED_ZONE, UNFILLED_ZONE), report=report)

    outcome = validation._evaluate_pcb_gate()

    # Downstream renderers keep only the first few detail lines.
    assert any(d.startswith("BLOCKED: ") for d in outcome.details[:6])


def test_gate_is_blocked_when_different_fills_give_identical_drc_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    refilled_board = _board(FILLED_ZONE.replace("(xy 9 9)", "(xy 8 8)"))
    _wire(
        monkeypatch,
        tmp_path,
        _board(FILLED_ZONE),
        probe=(_clean_report(), refilled_board, None),
    )

    outcome = validation._evaluate_pcb_gate()

    assert "BLOCKED" == outcome.status
    assert any("stale" in d and "fill geometry" in d for d in outcome.details)
    assert not any("filled and current" in d for d in outcome.details)


def test_gate_is_blocked_when_the_refilled_copy_was_not_saved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _wire(monkeypatch, tmp_path, _board(FILLED_ZONE), probe=(_clean_report(), None, None))

    outcome = validation._evaluate_pcb_gate()

    assert "BLOCKED" == outcome.status
    assert any("could not be verified as current" in d for d in outcome.details)


def test_gate_accepts_the_same_fill_written_in_another_vertex_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    reordered = FILLED_ZONE.replace(
        "(pts (xy 1 1) (xy 9 1) (xy 9 9))",
        "(pts\n\t\t\t(xy 9.000000 9)\n\t\t\t(xy 1 1) (xy 9 1.0))",
    )
    _wire(
        monkeypatch,
        tmp_path,
        _board(FILLED_ZONE),
        probe=(_clean_report(), _board(reordered), None),
    )

    assert "PASS" == validation._evaluate_pcb_gate().status


def test_fill_geometry_changes_pinpoints_the_zone_and_layer() -> None:
    moved = FILLED_ZONE.replace(
        '(filled_polygon (layer "B.Cu") (pts (xy 1 1) (xy 9 1) (xy 9 9)))',
        '(filled_polygon (layer "B.Cu") (pts (xy 1 1) (xy 9 1) (xy 9 8)))',
    )

    changes = fill_geometry_changes(_board(FILLED_ZONE), _board(moved))

    assert 1 == len(changes)
    assert "11111111-1111-1111-1111-111111111111" in changes[0]
    assert "B.Cu" in changes[0]
    assert [] == fill_geometry_changes(_board(FILLED_ZONE), _board(FILLED_ZONE))


def _tree_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _write_local_library_project(project: Path) -> Path:
    project.mkdir(parents=True, exist_ok=True)
    board = project / "demo.kicad_pcb"
    board.write_text(_board(FILLED_ZONE), encoding="utf-8")
    (project / "demo.kicad_pro").write_text("{}", encoding="utf-8")
    pretty = project / "footprints.pretty"
    pretty.mkdir()
    (pretty / "part.kicad_mod").write_text('(footprint "part")', encoding="utf-8")
    (project / "fp-lib-table").write_text(
        "(fp_lib_table (version 7)\n"
        '  (lib (name "local")(type "KiCad")'
        ' (uri "${KIPRJMOD}/footprints.pretty")(options "")(descr ""))\n'
        ")\n",
        encoding="utf-8",
    )
    (project / "sym-lib-table").write_text(
        "(sym_lib_table (version 7)\n"
        '  (lib (name "local")(type "KiCad")'
        ' (uri "${KIPRJMOD}/symbols/local.kicad_sym")(options "")(descr ""))\n'
        ")\n",
        encoding="utf-8",
    )
    return board


def _fake_probe_cli(captured: dict[str, str]) -> object:
    def fake_cli(variants: list[list[str]]) -> tuple[int, str, str]:
        (args,) = variants
        work = Path(args[-1]).parent
        for name in ("fp-lib-table", "sym-lib-table"):
            table = work / name
            if table.is_file():
                captured[name] = table.read_text(encoding="utf-8")
        Path(args[args.index("--output") + 1]).write_text(
            json.dumps(_clean_report()), encoding="utf-8"
        )
        Path(args[-1]).write_text(_board(FILLED_ZONE), encoding="utf-8")
        return 0, "", ""

    return fake_cli


def test_refill_probe_resolves_project_library_tables_in_scratch_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    project = tmp_path / "project"
    board = _write_local_library_project(project)
    before = _tree_hashes(project)
    captured: dict[str, str] = {}
    monkeypatch.setattr(validation, "_run_cli_variants", _fake_probe_cli(captured))

    report, refilled_text, error = validation._refill_probe_report(board)

    expected = project.resolve().as_posix()
    assert error is None
    assert _clean_report() == report
    assert refilled_text is not None
    assert f'(uri "{expected}/footprints.pretty")' in captured["fp-lib-table"]
    assert f'(uri "{expected}/symbols/local.kicad_sym")' in captured["sym-lib-table"]
    assert "${KIPRJMOD}" not in captured["fp-lib-table"]
    assert "${KIPRJMOD}" not in captured["sym-lib-table"]
    assert captured["fp-lib-table"].startswith("(fp_lib_table")
    assert captured["sym-lib-table"].startswith("(sym_lib_table")
    assert before == _tree_hashes(project)


def test_refill_probe_resolves_library_tables_for_a_project_path_with_spaces(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    project = tmp_path / "a project folder with spaces"
    board = _write_local_library_project(project)
    before = _tree_hashes(project)
    captured: dict[str, str] = {}
    monkeypatch.setattr(validation, "_run_cli_variants", _fake_probe_cli(captured))

    report, refilled_text, error = validation._refill_probe_report(board)

    expected = project.resolve().as_posix()
    assert error is None
    assert report is not None
    assert refilled_text is not None
    assert f'(uri "{expected}/footprints.pretty")' in captured["fp-lib-table"]
    assert "${KIPRJMOD}" not in captured["fp-lib-table"]
    assert before == _tree_hashes(project)


def test_refill_probe_reports_a_library_table_that_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    board = tmp_path / "demo.kicad_pcb"
    board.write_text(_board(FILLED_ZONE), encoding="utf-8")
    (tmp_path / "fp-lib-table").write_bytes(b"\xff\xfe")
    calls: list[list[list[str]]] = []
    monkeypatch.setattr(
        validation,
        "_run_cli_variants",
        lambda variants: calls.append(variants) or (0, "", ""),
    )

    report, refilled_text, error = validation._refill_probe_report(board)

    assert report is None
    assert refilled_text is None
    assert error is not None
    assert "fp-lib-table" in error
    assert [] == calls


def test_refill_probe_reports_a_library_table_that_cannot_be_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    board = _write_local_library_project(tmp_path / "project")
    calls: list[list[list[str]]] = []

    def fail_write(_destination: Path, _text: str, *, encoding: str = "utf-8") -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(validation, "write_export_text", fail_write)
    monkeypatch.setattr(
        validation,
        "_run_cli_variants",
        lambda variants: calls.append(variants) or (0, "", ""),
    )

    report, refilled_text, error = validation._refill_probe_report(board)

    assert report is None
    assert refilled_text is None
    assert error is not None
    assert "could not write the scratch copy of fp-lib-table" in error
    assert [] == calls


def _without_zone_uuid(block: str, uuid: str) -> str:
    marker = f'\t\t(uuid "{uuid}")\n'
    assert marker in block
    return block.replace(marker, "")


def test_fill_geometry_changes_accepts_a_new_zone_uuid_with_the_same_fill() -> None:
    renamed = FILLED_ZONE.replace(
        "11111111-1111-1111-1111-111111111111",
        "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
    )

    assert [] == fill_geometry_changes(_board(FILLED_ZONE), _board(renamed))


def test_fill_geometry_changes_accepts_a_new_uuid_when_outline_is_rotated() -> None:
    rotated = FILLED_ZONE.replace(
        "11111111-1111-1111-1111-111111111111",
        "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
    ).replace(
        "(polygon (pts (xy 0 0) (xy 10 0) (xy 10 10)))",
        "(polygon (pts (xy 10 0) (xy 10 10) (xy 0 0)))",
    )

    assert [] == fill_geometry_changes(_board(FILLED_ZONE), _board(rotated))


def test_fill_geometry_changes_accepts_missing_uuid_when_outline_is_rotated() -> None:
    no_uuid = _without_zone_uuid(FILLED_ZONE, "11111111-1111-1111-1111-111111111111")
    rotated = no_uuid.replace(
        "(polygon (pts (xy 0 0) (xy 10 0) (xy 10 10)))",
        "(polygon (pts (xy 10 0) (xy 10 10) (xy 0 0)))",
    )

    assert [] == fill_geometry_changes(_board(no_uuid), _board(rotated))


def test_fill_geometry_changes_pairs_a_shorthand_zone_with_its_expanded_layers() -> None:
    no_uuid = _without_zone_uuid(FILLED_ZONE, "11111111-1111-1111-1111-111111111111")
    expanded = no_uuid.replace('(layers "F&B.Cu")', '(layers "F.Cu" "B.Cu")')

    assert [] == fill_geometry_changes(_board(no_uuid), _board(expanded))


def test_fill_geometry_changes_still_finds_a_changed_fill_when_layer_notations_differ() -> None:
    no_uuid = _without_zone_uuid(FILLED_ZONE, "11111111-1111-1111-1111-111111111111")
    expanded = no_uuid.replace('(layers "F&B.Cu")', '(layers "F.Cu" "B.Cu")')
    changed = expanded.replace("(xy 9 9)", "(xy 8 8)")

    changes = fill_geometry_changes(_board(no_uuid), _board(changed))

    assert changes
    assert any("B.Cu" in change and "after refill" in change for change in changes)


def test_fill_geometry_changes_reports_a_different_fill_under_a_new_zone_uuid() -> None:
    renamed = FILLED_ZONE.replace(
        "11111111-1111-1111-1111-111111111111",
        "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
    ).replace("(xy 9 9)", "(xy 8 8)")

    changes = fill_geometry_changes(_board(FILLED_ZONE), _board(renamed))

    assert changes
    assert any("B.Cu" in change for change in changes)


def test_fill_geometry_changes_accepts_missing_uuids_on_equal_zones_with_same_fill() -> None:
    no_uuid = _without_zone_uuid(FILLED_ZONE, "11111111-1111-1111-1111-111111111111")
    board = _board(no_uuid, no_uuid)

    assert [] == fill_geometry_changes(board, board)


def test_fill_geometry_changes_reports_a_changed_fill_when_uuids_are_missing() -> None:
    no_uuid = _without_zone_uuid(FILLED_ZONE, "11111111-1111-1111-1111-111111111111")
    moved = no_uuid.replace("(xy 9 9)", "(xy 8 8)")

    changes = fill_geometry_changes(_board(no_uuid), _board(moved))

    assert changes
    assert any("B.Cu" in change for change in changes)


def test_fill_geometry_changes_blocks_ambiguous_zones_whose_fills_differ() -> None:
    no_uuid = _without_zone_uuid(FILLED_ZONE, "11111111-1111-1111-1111-111111111111")
    moved = no_uuid.replace("(xy 9 9)", "(xy 8 8)")

    changes = fill_geometry_changes(_board(no_uuid, no_uuid), _board(no_uuid, moved))

    assert changes
    assert any(
        "could not be matched" in change and "must be refilled" in change for change in changes
    )


def test_fill_geometry_changes_reports_zones_that_exist_on_one_side_only() -> None:
    extra = FILLED_ZONE.replace(
        "11111111-1111-1111-1111-111111111111",
        "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    ).replace('(net_name "GND")', '(net_name "+3V3")')

    changes = fill_geometry_changes(_board(FILLED_ZONE), _board(FILLED_ZONE, extra))

    assert changes
    assert any("only in the refilled board" in change for change in changes)


def test_fill_geometry_changes_reports_zones_that_exist_only_in_the_stored_board() -> None:
    extra = FILLED_ZONE.replace(
        "11111111-1111-1111-1111-111111111111",
        "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
    ).replace('(net_name "GND")', '(net_name "+3V3")')

    changes = fill_geometry_changes(_board(FILLED_ZONE, extra), _board(FILLED_ZONE))

    assert changes
    assert any("only in the stored board" in change for change in changes)


def test_fill_geometry_changes_reports_a_different_fill_under_the_same_zone_uuid() -> None:
    moved = FILLED_ZONE.replace("(xy 9 9)", "(xy 8 8)")

    changes = fill_geometry_changes(_board(FILLED_ZONE), _board(moved))

    assert changes
    assert any("11111111-1111-1111-1111-111111111111" in change for change in changes)
    assert any("B.Cu" in change for change in changes)


def test_canonical_outline_reduces_closed_short_and_repeated_minimum_outlines() -> None:
    assert () == _canonical_outline(())
    assert ((0, 0),) == _canonical_outline(((0, 0), (0, 0)))
    closed = ((0, 0), (2, 0), (0, 2), (0, 0))
    assert _canonical_outline(closed) == _canonical_outline(closed[:-1])
    repeated = ((0, 0),) * 17 + ((1, 1),)
    assert tuple(sorted(repeated)) == _canonical_outline(repeated)
    assert _canonical_outline(repeated) == _canonical_outline(repeated[::-1])


def test_canonical_outline_compares_fifty_thousand_points_quickly() -> None:
    points = tuple((index, (index * 7919) % 50000) for index in range(50000))
    rotated = points[12345:] + points[:12345]
    reversed_outline = points[::-1]
    started = time.monotonic()

    identity = _canonical_outline(points)

    assert identity == _canonical_outline(rotated)
    assert identity == _canonical_outline(reversed_outline)
    assert time.monotonic() - started < 2.0


def test_refill_probe_matches_project_drc_with_a_local_footprint_library(
    tmp_path: Path,
) -> None:
    from kicad_mcp.config import get_config

    cli = get_config().kicad_cli
    if not cli.is_file():
        pytest.skip("kicad-cli is not available")
    project = tmp_path / "local library project"
    pretty = project / "footprints.pretty"
    pretty.mkdir(parents=True)
    (pretty / "part.kicad_mod").write_text(
        '(footprint "part"\n'
        "  (version 20240108)\n"
        '  (generator "test")\n'
        '  (layer "F.Cu")\n'
        "  (attr smd)\n"
        '  (property "Reference" "REF**" (at 0 -1 0) (layer "F.SilkS"))\n'
        '  (property "Value" "part" (at 0 1 0) (layer "F.Fab"))\n'
        '  (pad "1" smd rect (at -1 0) (size 1 1) (layers "F.Cu"))\n'
        '  (pad "2" smd rect (at 1 0) (size 1 1) (layers "F.Cu"))\n'
        ")\n",
        encoding="utf-8",
    )
    (project / "fp-lib-table").write_text(
        "(fp_lib_table\n"
        "  (version 7)\n"
        '  (lib (name "local")(type "KiCad")'
        ' (uri "${KIPRJMOD}/footprints.pretty")(options "")(descr ""))\n'
        ")\n",
        encoding="utf-8",
    )
    board = project / "demo.kicad_pcb"
    board.write_text(
        "(kicad_pcb\n"
        "  (version 20260206)\n"
        '  (generator "test")\n'
        "  (general (thickness 1.6))\n"
        '  (paper "A4")\n'
        "  (layers\n"
        '    (0 "F.Cu" signal)\n'
        '    (31 "B.Cu" signal)\n'
        '    (44 "Edge.Cuts" user)\n'
        "  )\n"
        "  (setup (pad_to_mask_clearance 0))\n"
        '  (net 0 "")\n'
        '  (net 1 "GND")\n'
        '  (footprint "local:part"\n'
        '    (layer "F.Cu")\n'
        "    (at 100 100)\n"
        '    (property "Reference" "J1" (at 0 -1 0) (layer "F.SilkS"))\n'
        '    (property "Value" "part" (at 0 1 0) (layer "F.Fab"))\n'
        "    (attr smd)\n"
        '    (pad "1" smd rect (at -1 0) (size 1 1) (layers "F.Cu"))\n'
        '    (pad "2" smd rect (at 1 0) (size 1 1) (layers "F.Cu") (net 1 "GND"))\n'
        "  )\n"
        ")\n",
        encoding="utf-8",
    )
    (project / "demo.kicad_pro").write_text(
        '{"board": {"design_settings": {"defaults": {}, "diff_pair_dimensions": [], '
        '"drc_exclusions": [], "rules": {}}}, '
        '"meta": {"filename": "demo.kicad_pro", "version": 1}, '
        '"net_settings": {"classes": [], "meta": {"version": 3}, "nets": []}}\n',
        encoding="utf-8",
    )
    direct_output = tmp_path / "direct.json"
    returncode, _stdout, stderr = export_support._run_cli(
        "pcb",
        "drc",
        "--output",
        str(direct_output),
        "--format",
        "json",
        "--severity-all",
        "--refill-zones",
        str(board),
        timeout=60,
    )
    assert 0 == returncode, stderr
    direct = json.loads(direct_output.read_text(encoding="utf-8"))
    before = _tree_hashes(project)

    probe, refilled_text, error = validation._refill_probe_report(board)

    assert error is None
    assert probe is not None
    assert refilled_text is not None
    assert before == _tree_hashes(project)

    def violation_types(report: dict[str, object]) -> list[str]:
        violations = report.get("violations")
        if not isinstance(violations, list):
            return []
        return sorted(
            str(entry.get("type"))
            for entry in violations
            if isinstance(entry, dict) and entry.get("type") is not None
        )

    assert violation_types(direct) == violation_types(probe)
    assert "lib_footprint_issues" not in violation_types(probe)


def test_refill_probe_leaves_the_original_board_and_project_files_byte_identical(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    board = tmp_path / "demo.kicad_pcb"
    project = tmp_path / "demo.kicad_pro"
    board.write_text(_board(FILLED_ZONE), encoding="utf-8")
    project.write_text("{}", encoding="utf-8")
    before = (board.read_bytes(), project.read_bytes())

    def fake_cli(variants: list[list[str]]) -> tuple[int, str, str]:
        (args,) = variants
        copy = Path(args[-1])
        # kicad-cli rewrites its input: here, the scratch copy and its project file.
        copy.write_text(_board(), encoding="utf-8")
        (copy.parent / "demo.kicad_pro").write_text('{"changed": 1}', encoding="utf-8")
        Path(args[args.index("--output") + 1]).write_text(
            json.dumps(_clean_report()), encoding="utf-8"
        )
        return 0, "", ""

    monkeypatch.setattr(validation, "_run_cli_variants", fake_cli)

    validation._refill_probe_report(board)

    assert (board.read_bytes(), project.read_bytes()) == before


@pytest.mark.parametrize("kind", ["shorting_items", "clearance", "lib_footprint_mismatch"])
def test_current_fill_drc_findings_recommend_inspection_not_refill(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, kind: str
) -> None:
    drc = _clean_report()
    drc["violations"] = [
        {"type": kind, "severity": "warning" if kind == "lib_footprint_mismatch" else "error"}
    ]
    _wire(monkeypatch, tmp_path, _board(FILLED_ZONE), report=drc)
    result = validation._gate_report(validation._evaluate_pcb_gate())
    assert result.verdict == "FAIL"
    assert "run_drc" in result.next_action
    assert all(f.suggested_fix and f.suggested_fix.tool == "run_drc" for f in result.findings)


def test_verified_missing_fill_recommends_refill(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _wire(monkeypatch, tmp_path, _board(UNFILLED_ZONE))
    result = validation._gate_report(validation._evaluate_pcb_gate())
    assert "pcb_refill_zones" in result.next_action


def test_incomplete_report_cannot_be_clean_or_recommend_refill(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    drc = _clean_report()
    drc["list_complete"] = False
    _wire(monkeypatch, tmp_path, _board(), report=drc)
    outcome = validation._evaluate_pcb_gate()
    assert outcome.status == "BLOCKED"
    assert any("incomplete" in detail.lower() for detail in outcome.details)
    assert "run_drc" in validation._gate_report(outcome).next_action


def test_mixed_missing_fill_and_short_prioritizes_read_only_drc(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    drc = _clean_report()
    drc["violations"] = [{"type": "shorting_items", "severity": "error"}]
    _wire(monkeypatch, tmp_path, _board(UNFILLED_ZONE), report=drc)
    outcome = validation._evaluate_pcb_gate()
    result = validation._gate_report(outcome)
    assert outcome.status == "BLOCKED"
    assert "run_drc" in result.next_action
    assert "pcb_refill_zones" not in result.text


def test_incomplete_refill_report_is_not_stale_fill_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    incomplete = _clean_report()
    incomplete["list_complete"] = False
    board = _board(FILLED_ZONE)
    _wire(monkeypatch, tmp_path, board, probe=(incomplete, board, None))
    result = validation._gate_report(validation._evaluate_pcb_gate())
    assert result.metadata["status"] == "BLOCKED"
    assert "incomplete" in result.text.lower()
    assert "stale" not in result.text.lower()
    assert "run_drc" in result.next_action


@pytest.mark.parametrize(
    ("kind", "count", "expected"),
    [
        ("clearance", 498, "FAIL"),
        ("clearance", 499, "BLOCKED"),
        ("shorting_items", 198, "FAIL"),
        ("shorting_items", 199, "BLOCKED"),
    ],
)
def test_known_kicad_report_limits_are_not_complete_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, kind: str, count: int, expected: str
) -> None:
    drc = _clean_report()
    drc["kicad_version"] = "10.0.8"
    drc["violations"] = [{"type": kind, "severity": "error"}] * count
    _wire(monkeypatch, tmp_path, _board(), report=drc)
    outcome = validation._evaluate_pcb_gate()
    assert outcome.status == expected
    assert any("reporting limit" in detail for detail in outcome.details) == (expected == "BLOCKED")


def test_excluded_rows_at_known_cap_do_not_prove_clean_board(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    drc = _clean_report()
    drc["kicad_version"] = "10.0.7"
    drc["violations"] = [{"type": "clearance", "excluded": True}] * 499
    _wire(monkeypatch, tmp_path, _board(), report=drc)
    assert validation._evaluate_pcb_gate().status == "BLOCKED"


def test_unconnected_list_at_known_cap_blocks_even_without_entry_type(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    drc = _clean_report()
    drc["kicad_version"] = "10.0.8"
    drc["unconnected_items"] = [{}] * 499
    _wire(monkeypatch, tmp_path, _board(), report=drc)
    outcome = validation._evaluate_pcb_gate()
    assert outcome.status == "BLOCKED"
    assert any(
        "unconnected_items" in detail and "reporting limit" in detail for detail in outcome.details
    )
