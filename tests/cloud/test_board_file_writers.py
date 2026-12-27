"""Remote edits of a board file refuse while that board is open in KiCad."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp.cloud_generic_mcp_transport import _BOARD_FILE_WRITERS
from kicad_mcp.config import reset_config
from kicad_mcp.server import build_server

BOARD = '(kicad_pcb (version 20260206) (generator "pcbnew") (net 0 ""))\n'
ARGUMENTS: dict[str, dict[str, object]] = {
    "pcb_sync_from_schematic": {},
    "pcb_add_copper_file": {
        "tracks": [{"x1_mm": 1, "y1_mm": 1, "x2_mm": 2, "y2_mm": 1, "net_name": ""}]
    },
    "pcb_add_fiducial_marks": {},
    "pcb_add_mounting_holes": {},
    "pcb_align_footprints": {"refs": ["R1", "R2"]},
    "pcb_auto_place_by_schematic": {},
    "pcb_group_by_function": {"groups": {"power": ["R1"]}},
    "pcb_place_decoupling_caps": {"ic_ref": "U1", "cap_refs": ["C1"]},
    "pcb_place_footprints_file": {"placements": [{"reference": "R1", "x_mm": 1, "y_mm": 1}]},
    "pcb_set_board_outline_file": {"width_mm": 20, "height_mm": 20},
    "pcb_set_stackup": {"layers": [{"name": "F_Cu", "type": "signal", "thickness_mm": 0.035}]},
}


def test_every_board_file_writer_is_covered() -> None:
    assert set(ARGUMENTS) == _BOARD_FILE_WRITERS


@pytest.mark.anyio
@pytest.mark.parametrize("evidence", ["editor", "lock file"])
async def test_no_board_file_writer_touches_an_open_board(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, evidence: str
) -> None:
    for suffix, content in ((".kicad_pro", "{}"), (".kicad_pcb", BOARD), (".kicad_sch", "")):
        (tmp_path / f"main{suffix}").write_text(content, encoding="utf-8")
    monkeypatch.setenv("KICAD_MCP_PROJECT_DIR", str(tmp_path))
    monkeypatch.setenv("KICAD_MCP_PROJECT_FILE", str(tmp_path / "main.kicad_pro"))
    monkeypatch.setenv("KICAD_MCP_PCB_FILE", str(tmp_path / "main.kicad_pcb"))
    monkeypatch.setenv("KICAD_MCP_PROFILE", "expert")
    monkeypatch.setenv("KICAD_MCP_OPERATING_MODE", "write")
    monkeypatch.setenv("KICAD_MCP_PROJECT_BOARD_ONLY", "true")
    reset_config()
    if evidence == "editor":
        board = SimpleNamespace(
            name="main.kicad_pcb", get_project=lambda: SimpleNamespace(path=str(tmp_path))
        )
        monkeypatch.setattr("kicad_mcp.tools.pcb.get_board", lambda: board)
    else:
        (tmp_path / "~main.kicad_pcb.lck").write_text("", encoding="utf-8")
    server = build_server("expert")
    for name, arguments in ARGUMENTS.items():
        result = await server.call_tool(name, arguments)
        # The sync checks the schematic first, and its own tests cover its guard.
        if name != "pcb_sync_from_schematic":
            assert "Refusing file-based" in str(result), (name, str(result)[:300])
        assert (tmp_path / "main.kicad_pcb").read_text(encoding="utf-8") == BOARD, name
