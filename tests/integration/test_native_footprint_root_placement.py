"""Compare file-backed footprint placement with actual KiCad position export."""

from __future__ import annotations

import csv
import shutil
from pathlib import Path

import pytest

from kicad_mcp.tools.board_file import _parse_board_footprint_blocks
from kicad_mcp.tools.design_intent_state import ProjectDesignIntent
from kicad_mcp.tools.validation import _PlacementEvaluator
from tests.integration.test_kicad_cli_smoke import _run_kicad_cli


def _board(layout: str) -> str:
    prefix = '(footprint "Test:R1" (layer "F.Cu")'
    placement = "(at 30 20 90)"
    reference = '(property "Reference" "R1" (at 0 0) (layer "F.SilkS"))'
    value = '(property "Value" "test" (at 0 1) (layer "F.Fab"))'
    if layout == "compact":
        body = " ".join((prefix, placement, reference, value))
    elif layout == "delayed":
        body = "\n".join((prefix, reference, value, "\n" * 15, placement))
    elif layout == "nested_first":
        reference = '(property "Reference" "R1"\n (at 0 0)\n (layer "F.SilkS"))'
        body = "\n".join((prefix, reference, placement, value))
    elif layout == "multiline_at":
        body = "\n".join((prefix, "(at\n 30\n 20\n 90\n)", reference, value))
    else:
        body = "\n".join((prefix, placement, reference, value))
    return (
        '(kicad_pcb (version 20250216) (generator "pytest") '
        "(gr_rect (start 0 0) (end 80 60) (stroke (width 0.05) (type solid)) "
        '(fill no) (layer "Edge.Cuts"))'
        + body
        + "(fp_rect (start -1 -1) (end 1 1) (stroke (width 0.05) (type solid)) "
        '(fill no) (layer "F.CrtYd")) '
        '(pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "F.Cu" "F.Mask" "F.Paste"))))'
    )


@pytest.mark.slow
@pytest.mark.parametrize("layout", ["normal", "compact", "delayed", "nested_first", "multiline_at"])
def test_native_footprint_root_position_is_format_independent(tmp_path: Path, layout: str) -> None:
    cli = shutil.which("kicad-cli")
    if cli is None:
        pytest.skip("Native KiCad CLI required")
    executable = Path(cli)
    version = _run_kicad_cli(executable, "version")
    assert version.returncode == 0, version.stderr
    if not version.stdout.strip().startswith("10."):
        pytest.skip("Native acceptance uses KiCad 10")
    board = tmp_path / "placement.kicad_pcb"
    board.write_text(_board(layout), encoding="utf-8")
    before = board.read_bytes()
    report = board.with_suffix(".csv")
    result = _run_kicad_cli(
        executable,
        "pcb",
        "export",
        "pos",
        "--format",
        "csv",
        "--units",
        "mm",
        "--side",
        "both",
        "--output",
        str(report),
        str(board),
    )
    assert result.returncode == 0, result.stderr
    with report.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 1 and rows[0]["Ref"] == "R1"
    row = rows[0]
    native = (float(row["PosX"]), -float(row["PosY"]), float(row["Rot"]))
    assert native == (30.0, 20.0, 90.0)
    entries = _parse_board_footprint_blocks(before.decode())
    entry = entries["R1"]
    assert (entry["x_mm"], entry["y_mm"], entry["rotation"]) == native
    assert entry["courtyard_bounds_mm"] == (29.0, 19.0, 31.0, 21.0)
    assert (
        not _PlacementEvaluator(before.decode(), entries, ProjectDesignIntent())
        .evaluate()
        .hard_failures
    )
    assert board.read_bytes() == before
