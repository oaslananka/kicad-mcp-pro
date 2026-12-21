# pyright: reportPrivateUsage=false
"""File-backed outline tool: registration contract, service behavior, mode and profile exposure."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from mcp.server.mcpserver import MCPServer as FastMCP

from kicad_mcp.capabilities import RuntimeRequirement
from kicad_mcp.capabilities import get as get_capability_record
from kicad_mcp.errors import KiCadMcpError
from kicad_mcp.operating_modes import OperatingMode, is_tool_allowed_in_mode
from kicad_mcp.pcb.offline_outline import OUTLINE_WRITE_VERSIONS
from kicad_mcp.pcb.outline_file_service import PcbOutlineFileService
from kicad_mcp.tools.metadata import get_tool_metadata
from kicad_mcp.tools.pcb_outline_file import PcbOutlineFileDependencies, register
from kicad_mcp.tools.router import TOOL_CATEGORIES

TOOL = "pcb_set_board_outline_file"
VERSION = next(iter(OUTLINE_WRITE_VERSIONS))
BOARD = f'(kicad_pcb\n\t(version {VERSION})\n\t(generator "pcbnew")\n)\n'


class FakeService:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def set_outline(self, *args: object) -> str:
        self.calls.append(args)
        return "done"


def _tool() -> tuple[object, FakeService]:
    server = FastMCP("outline-file-test")
    service = FakeService()
    register(server, PcbOutlineFileDependencies(service=service))
    tools = {tool.name: tool for tool in server._tool_manager.list_tools()}
    assert set(tools) == {TOOL}
    return tools[TOOL], service


def test_registration_schema_metadata_and_forwarding() -> None:
    tool, service = _tool()
    params = tool.parameters  # type: ignore[attr-defined]
    assert params["required"] == ["width_mm", "height_mm"]
    assert set(params["properties"]) == {
        "width_mm",
        "height_mm",
        "x_mm",
        "y_mm",
        "corner_radius_mm",
        "replace",
        "allow_open_board",
    }
    assert params["properties"]["replace"]["default"] is False
    assert params["properties"]["allow_open_board"]["default"] is False
    assert tool.fn(50, 30) == "done"  # type: ignore[attr-defined]
    assert service.calls == [(100.0, 50.0, 50.0, 30.0, 0.0, False, False)]
    metadata = get_tool_metadata(TOOL)
    assert metadata is not None and metadata.headless_compatible
    assert not metadata.requires_kicad_running


def _service(tmp_path: Path, *, open_board: bool = False, board: Path | None = None):
    finalized: list[bool] = []

    def run_cli(*args: str) -> tuple[int, str, str]:
        out = Path(args[args.index("--output") + 1])
        out.write_text(json.dumps({"violations": []}), encoding="utf-8")
        return 0, "", ""

    def guard(operation: str, allow: bool) -> str | None:
        if open_board and not allow:
            return f"Refusing file-based {operation} while a board is open in KiCad."
        return None

    service = PcbOutlineFileService(
        board_file=lambda: board,
        allowed_root=lambda: tmp_path,
        run_cli=run_cli,
        guard=guard,
        finalize=lambda allow: finalized.append(allow) or "reload-note",
    )
    return service, finalized


def test_service_writes_and_reports_evidence(tmp_path: Path) -> None:
    board = tmp_path / "b.kicad_pcb"
    board.write_text(BOARD, encoding="utf-8")
    service, finalized = _service(tmp_path, board=board)
    message = service.set_outline(100.0, 50.0, 50.0, 30.0, 0.0, False, False)
    assert "50" in message and "30" in message and "kicad-cli" in message
    assert "reload-note" in message and finalized == [False]
    assert "gr_rect" in board.read_text(encoding="utf-8")


def test_service_refuses_when_board_is_open_unless_allowed(tmp_path: Path) -> None:
    board = tmp_path / "b.kicad_pcb"
    board.write_text(BOARD, encoding="utf-8")
    service, _ = _service(tmp_path, open_board=True, board=board)
    with pytest.raises(KiCadMcpError, match="open in KiCad"):
        service.set_outline(100.0, 50.0, 50.0, 30.0, 0.0, False, False)
    assert "gr_rect" not in board.read_text(encoding="utf-8")
    service.set_outline(100.0, 50.0, 50.0, 30.0, 0.0, False, True)
    assert "gr_rect" in board.read_text(encoding="utf-8")


def test_service_needs_a_configured_board(tmp_path: Path) -> None:
    service, _ = _service(tmp_path, board=None)
    with pytest.raises(KiCadMcpError, match="No PCB file"):
        service.set_outline(100.0, 50.0, 50.0, 30.0, 0.0, False, False)


def test_tool_is_registered_write_mode_only_and_needs_no_live_kicad() -> None:
    assert TOOL in TOOL_CATEGORIES["pcb_write"]["tools"]
    assert is_tool_allowed_in_mode(TOOL, OperatingMode.WRITE)
    assert not is_tool_allowed_in_mode(TOOL, OperatingMode.READONLY)
    record = get_capability_record(TOOL)
    assert record is not None
    assert record.runtime is RuntimeRequirement.NONE
