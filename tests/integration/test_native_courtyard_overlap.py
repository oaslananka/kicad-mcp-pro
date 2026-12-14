"""Native DRC comparison for concave courtyard placement findings (#2071)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from kicad_mcp.tools.board_file import _parse_board_footprint_blocks
from kicad_mcp.tools.design_intent_state import ProjectDesignIntent
from kicad_mcp.tools.validation import _PlacementEvaluator
from tests.integration.test_kicad_cli_smoke import _run_kicad_cli

_POINTS = [(-9, -9), (9, -9), (9, -5), (3, -5), (3, 5), (-3, 5), (-3, -5), (-9, -5)]
_STROKE = '(stroke (width 0.05) (type solid)) (layer "F.CrtYd")'


def _contour(primitive: str) -> str:
    if primitive == "poly":
        points = " ".join(f"(xy {x} {y})" for x, y in _POINTS)
        return f"(fp_poly (pts {points}) {_STROKE} (fill no))"
    return " ".join(
        f"(fp_line (start {x} {y}) (end {a} {b}) {_STROKE})"
        for (x, y), (a, b) in zip(_POINTS, _POINTS[1:] + _POINTS[:1], strict=True)
    )


def _footprint(ref: str, x: int, y: int, rotation: int, geometry: str) -> str:
    return f'''(footprint "Test:{ref}"
    (layer "F.Cu")
    (at {x} {y} {rotation})
    (property "Reference" "{ref}" (at 0 0) (layer "F.SilkS"))
    (property "Value" "{ref}" (at 0 1) (layer "F.Fab"))
    {geometry}
    (pad "1" smd rect (at 0 0) (size 0.5 0.5) (layers "F.Cu" "F.Mask" "F.Paste")))'''


def _board(primitive: str, rotation: int, x: int, y: int) -> str:
    return (
        '(kicad_pcb (version 20250216) (generator "pytest") '
        "(gr_rect (start 0 0) (end 80 60) (stroke (width 0.05) (type solid)) "
        '(fill no) (layer "Edge.Cuts"))'
        + _footprint("U1", 30, 20, rotation, _contour(primitive))
        + _footprint("R1", x, y, 0, f"(fp_rect (start -1 -1) (end 1 1) {_STROKE} (fill no))")
        + ")\n"
    )


@pytest.mark.slow
@pytest.mark.parametrize("primitive", ["line", "poly"])
@pytest.mark.parametrize(
    ("rotation", "x", "y", "overlap"),
    [(0, 22, 23, False), (0, 22, 13, True), (90, 33, 28, False), (90, 23, 28, True)],
)
def test_native_courtyard_notch_and_overlap(
    tmp_path: Path, primitive: str, rotation: int, x: int, y: int, overlap: bool
) -> None:
    cli = shutil.which("kicad-cli")
    if cli is None:
        pytest.skip("Native KiCad CLI required")
    version = _run_kicad_cli(Path(cli), "version")
    assert version.returncode == 0, version.stderr
    if not version.stdout.strip().startswith("10."):
        pytest.skip("Native acceptance uses KiCad 10")
    board = tmp_path / "courtyard.kicad_pcb"
    board.write_text(_board(primitive, rotation, x, y), encoding="utf-8")
    before = board.read_bytes()
    report = board.with_suffix(".json")
    result = _run_kicad_cli(
        Path(cli), "pcb", "drc", "--format", "json", "--severity-all", "-o", str(report), str(board)
    )
    assert result.returncode == 0, result.stderr
    violations = json.loads(report.read_text(encoding="utf-8"))["violations"]
    native_overlap = any(item["type"] == "courtyards_overlap" for item in violations)
    assert native_overlap is overlap, violations
    content = before.decode()
    analysis = _PlacementEvaluator(
        content, _parse_board_footprint_blocks(content), ProjectDesignIntent()
    ).evaluate()
    assert ("Overlap refs: R1/U1" in analysis.hard_failures) is overlap, analysis.hard_failures
    assert board.read_bytes() == before
