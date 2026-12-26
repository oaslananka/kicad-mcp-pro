from __future__ import annotations

from pathlib import Path

import pytest

from kicad_mcp.server import build_server
from tests.conftest import call_tool_text

_BOARD = """(kicad_pcb
\t(version 20260206)
\t(generator "pcbnew")
\t(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
\t(gr_rect (start 100 50) (end 130 70) (stroke (width 0.05) (type default)) (layer "Edge.Cuts"))
%s
)
"""


def _part(reference: str, x_mm: float, y_mm: float, extra: str = "") -> str:
    return f"""\t(footprint "Resistor_SMD:R_0805_2012Metric"
\t\t(layer "F.Cu")
\t\t(at {x_mm} {y_mm})
\t\t{extra}
\t\t(property "Reference" "{reference}" (at 0 -1.65 0) (layer "F.SilkS"))
\t\t(property "Value" "330" (at 0 1.65 0) (layer "F.Fab"))
\t\t(fp_rect (start -1.68 -0.95) (end 1.68 0.95) (layer "F.CrtYd"))
\t\t(pad "1" smd rect (at -0.9125 0) (size 1.025 1.4) (layers "F.Cu") (net "VIN"))
\t\t(pad "2" smd rect (at 0.9125 0) (size 1.025 1.4) (layers "F.Cu") (net "LED_A"))
\t)"""


@pytest.fixture
def board(sample_project: Path, mock_kicad: object, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr("kicad_mcp.tools.pcb._board_is_open", lambda: False)
    path = sample_project / "demo.kicad_pcb"
    path.write_text(
        _BOARD % "\n".join([_part("R1", 150, 60), _part("R2", 160, 60)]), encoding="utf-8"
    )
    return path


async def _place(placements: list[dict[str, object]]) -> str:
    return await call_tool_text(
        build_server("pcb"), "pcb_place_footprints_file", {"placements": placements}
    )


@pytest.mark.anyio
async def test_places_parts_exactly_and_reports_pad_positions(board: Path) -> None:
    result = await _place(
        [
            {"reference": "R1", "x_mm": 110, "y_mm": 60, "rotation_deg": 90},
            {"reference": "R2", "x_mm": 120, "y_mm": 60},
        ]
    )
    text = board.read_text(encoding="utf-8")

    assert "(at 110.0000 60.0000 90)" in text
    assert "(at 120.0000 60.0000 0)" in text
    assert "Placed 2 footprint(s)" in result
    # Rotating by 90 degrees turns pad 1 from left to below the part centre.
    assert "R1.1 [VIN] (110.0000, 60.9125)" in result
    assert "R2.2 [LED_A] (120.9125, 60.0000)" in result
    assert "Placement problems: none" in result


@pytest.mark.anyio
async def test_reports_overlap_and_parts_outside_the_board(board: Path) -> None:
    result = await _place([{"reference": "R1", "x_mm": 159, "y_mm": 60}])

    assert "Overlap refs: R1/R2" in result
    assert "Outside-board refs: R1, R2" in result


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("placements", "message"),
    [
        (
            [{"reference": "R1", "x_mm": 1, "y_mm": 1}, {"reference": "R9", "x_mm": 1, "y_mm": 1}],
            "R9",
        ),
        (
            [{"reference": "R1", "x_mm": 1, "y_mm": 1}, {"reference": "R1", "x_mm": 2, "y_mm": 2}],
            "R1",
        ),
    ],
)
async def test_unknown_or_repeated_reference_changes_nothing(
    board: Path, placements: list[dict[str, object]], message: str
) -> None:
    before = board.read_bytes()

    result = await _place(placements)

    assert message in result
    assert "No changes were made" in result
    assert board.read_bytes() == before


@pytest.mark.anyio
async def test_locked_part_is_left_alone(board: Path) -> None:
    board.write_text(_BOARD % _part("R1", 150, 60, "(locked yes)"), encoding="utf-8")
    before = board.read_bytes()

    result = await _place([{"reference": "R1", "x_mm": 110, "y_mm": 60}])

    assert "locked" in result
    assert board.read_bytes() == before
