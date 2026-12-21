# pyright: reportPrivateUsage=false
"""File-backed track/via tool: registration contract, service behavior, mode exposure."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from mcp.server.mcpserver import MCPServer as FastMCP
from pydantic import ValidationError

from kicad_mcp.capabilities import RuntimeRequirement
from kicad_mcp.capabilities import get as get_capability_record
from kicad_mcp.errors import KiCadMcpError
from kicad_mcp.operating_modes import OperatingMode, is_tool_allowed_in_mode
from kicad_mcp.pcb.copper_file_service import PcbCopperFileService
from kicad_mcp.pcb.offline_copper import COPPER_WRITE_VERSIONS, TrackSpec, ViaSpec
from kicad_mcp.tools.metadata import get_tool_metadata
from kicad_mcp.tools.pcb_copper_file import (
    FileTrack,
    FileVia,
    PcbCopperFileDependencies,
    register,
)
from kicad_mcp.tools.router import TOOL_CATEGORIES

TOOL = "pcb_add_copper_file"
VERSION = next(iter(COPPER_WRITE_VERSIONS))
BOARD = (
    f'(kicad_pcb\n\t(version {VERSION})\n\t(generator "pcbnew")\n'
    '\t(layers (0 "F.Cu" signal) (2 "B.Cu" signal))\n'
    '\t(footprint "R" (layer "F.Cu") (pad "1" smd rect (at 0 0) (size 1 1) (net "GND")))\n)\n'
)
TRACK = TrackSpec(start=(0.0, 0.0), end=(5.0, 0.0), net="GND")


class FakeService:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def add_copper(self, *args: object) -> str:
        self.calls.append(args)
        return "done"


def _tool() -> tuple[object, FakeService]:
    server = FastMCP("copper-file-test")
    service = FakeService()
    register(server, PcbCopperFileDependencies(service=service))
    tools = {tool.name: tool for tool in server._tool_manager.list_tools()}
    assert set(tools) == {TOOL}
    return tools[TOOL], service


def test_registration_schema_metadata_and_forwarding() -> None:
    tool, service = _tool()
    params = tool.parameters  # type: ignore[attr-defined]
    assert set(params["properties"]) == {"tracks", "vias", "allow_open_board"}
    assert not params.get("required")
    assert params["properties"]["allow_open_board"]["default"] is False
    result = tool.fn(  # type: ignore[attr-defined]
        tracks=[FileTrack(x1_mm=0, y1_mm=1, x2_mm=2, y2_mm=3, layer="B_Cu", net_name="GND")],
        vias=[FileVia(x_mm=2, y_mm=3, drill_mm=0.3)],
    )
    assert result == "done"
    [(tracks, vias, allow)] = service.calls
    assert tracks == [TrackSpec(start=(0, 1), end=(2, 3), layer="B_Cu", width_mm=0.25, net="GND")]
    assert vias == [ViaSpec(at=(2, 3), diameter_mm=0.8, drill_mm=0.3, net="")]
    assert allow is False
    metadata = get_tool_metadata(TOOL)
    assert metadata is not None and metadata.headless_compatible
    assert not metadata.requires_kicad_running


def test_adapter_models_reject_unknown_fields_and_empty_call_forwards_empty_lists() -> None:
    with pytest.raises(ValidationError):
        FileTrack.model_validate({"x1_mm": 0, "y1_mm": 0, "x2_mm": 1, "y2_mm": 0, "bogus": 1})
    with pytest.raises(ValidationError):
        FileVia.model_validate({"x_mm": 0, "y_mm": 0, "bogus": 1})
    tool, service = _tool()
    tool.fn()  # type: ignore[attr-defined]
    assert service.calls == [([], [], False)]


def _service(
    tmp_path: Path, *, open_board: bool = False, board: Path | None = None
) -> tuple[PcbCopperFileService, list[bool]]:
    finalized: list[bool] = []

    def run_cli(*args: str) -> tuple[int, str, str]:
        if args[:2] == ("pcb", "drc"):
            out = Path(args[args.index("--output") + 1])
            out.write_text(json.dumps({"violations": []}), encoding="utf-8")
        return 0, "", ""

    def guard(operation: str, allow: bool) -> str | None:
        if open_board and not allow:
            return f"Refusing file-based {operation} while a board is open in KiCad."
        return None

    def finalize(allow: bool) -> str:
        finalized.append(allow)
        return "reload-note"

    service = PcbCopperFileService(
        board_file=lambda: board,
        allowed_root=lambda: tmp_path,
        run_cli=run_cli,
        guard=guard,
        finalize=finalize,
    )
    return service, finalized


def test_service_writes_and_reports_evidence(tmp_path: Path) -> None:
    board = tmp_path / "b.kicad_pcb"
    board.write_text(BOARD, encoding="utf-8")
    service, finalized = _service(tmp_path, board=board)
    message = service.add_copper([TRACK], [ViaSpec(at=(5.0, 0.0), net="GND")], False)
    assert "1 track(s) and 1 via(s)" in message and "kicad-cli" in message
    assert "no violations" in message and "reload-note" in message and finalized == [False]
    saved = board.read_text(encoding="utf-8")
    assert "(segment" in saved and "(via" in saved


def test_service_reports_drc_findings_without_gating_on_them(tmp_path: Path) -> None:
    board = tmp_path / "b.kicad_pcb"
    board.write_text(BOARD, encoding="utf-8")

    def noisy(*args: str) -> tuple[int, str, str]:
        if args[:2] == ("pcb", "drc"):
            report = Path(args[args.index("--output") + 1])
            violations = [{"type": "clearance"}] * 3 + [{"type": "shorting_items"}]
            report.write_text(json.dumps({"violations": violations}), encoding="utf-8")
        return 0, "", ""

    service = PcbCopperFileService(
        board_file=lambda: board,
        allowed_root=lambda: tmp_path,
        run_cli=noisy,
        guard=lambda operation, allow: None,
        finalize=lambda allow: "reload-note",
    )
    message = service.add_copper([TRACK], [], False)
    assert "4 violation(s)" in message and "clearance x3" in message
    assert "does not gate on DRC" in message
    assert "(segment" in board.read_text(encoding="utf-8")


def test_service_reports_a_repeat_as_no_change(tmp_path: Path) -> None:
    board = tmp_path / "b.kicad_pcb"
    board.write_text(BOARD, encoding="utf-8")
    service, finalized = _service(tmp_path, board=board)
    service.add_copper([TRACK], [], False)
    again = service.add_copper([TRACK], [], False)
    assert again.startswith("No change") and "already on the board" in again
    assert finalized == [False]  # a no-op never asks KiCad to reload


def test_service_notes_items_that_were_already_present(tmp_path: Path) -> None:
    board = tmp_path / "b.kicad_pcb"
    board.write_text(BOARD, encoding="utf-8")
    service, _ = _service(tmp_path, board=board)
    service.add_copper([TRACK], [], False)
    message = service.add_copper([TRACK], [ViaSpec(at=(5.0, 0.0), net="GND")], False)
    assert "1 via(s) added (1 already present)" in message


def test_service_refuses_when_board_is_open_unless_allowed(tmp_path: Path) -> None:
    board = tmp_path / "b.kicad_pcb"
    board.write_text(BOARD, encoding="utf-8")
    service, _ = _service(tmp_path, open_board=True, board=board)
    with pytest.raises(KiCadMcpError, match="open in KiCad"):
        service.add_copper([TRACK], [], False)
    assert "(segment" not in board.read_text(encoding="utf-8")
    service.add_copper([TRACK], [], True)
    assert "(segment" in board.read_text(encoding="utf-8")


def test_service_needs_a_configured_board(tmp_path: Path) -> None:
    service, _ = _service(tmp_path, board=None)
    with pytest.raises(KiCadMcpError, match="No PCB file"):
        service.add_copper([TRACK], [], False)


def test_tool_is_registered_write_mode_only_and_needs_no_live_kicad() -> None:
    assert TOOL in TOOL_CATEGORIES["pcb_write"]["tools"]
    assert is_tool_allowed_in_mode(TOOL, OperatingMode.WRITE)
    assert not is_tool_allowed_in_mode(TOOL, OperatingMode.READONLY)
    record = get_capability_record(TOOL)
    assert record is not None
    assert record.runtime is RuntimeRequirement.NONE
