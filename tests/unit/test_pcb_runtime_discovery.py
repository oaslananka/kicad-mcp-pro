# pyright: reportPrivateUsage=false
"""PCB writers that only touch project files must stay usable without a KiCad editor."""

from __future__ import annotations

from mcp.types import Tool

from kicad_mcp.capabilities import AccessTier, RuntimeRequirement
from kicad_mcp.capabilities import get as get_capability
from kicad_mcp.server import _filter_ipc_runtime_tools, build_server
from kicad_mcp.tools.metadata import get_tool_metadata
from kicad_mcp.tools.router import TOOL_CATEGORIES


class _NoEditorState:
    reachable = False
    live_pcb_read = False
    live_pcb_write = False
    live_schematic_read = False
    live_schematic_write = False
    operations: dict[str, object] = {}

    def tool_available(self, _tool_name: str) -> bool:
        return False


def _pcb_writers() -> list[str]:
    build_server("full")
    names = TOOL_CATEGORIES["pcb_write"]["tools"]
    writers = []
    for name in names:
        record = get_capability(name)
        if record is not None and record.tier is not AccessTier.READ:
            writers.append(name)
    return writers


def test_runtime_requirement_matches_the_headless_declaration_of_each_pcb_writer() -> None:
    mismatched = []
    for name in _pcb_writers():
        metadata = get_tool_metadata(name)
        declared_headless = bool(metadata and metadata.headless_compatible)
        record = get_capability(name)
        assert record is not None
        needs_ipc = record.runtime is RuntimeRequirement.KICAD_IPC
        if declared_headless == needs_ipc:
            mismatched.append((name, declared_headless, record.runtime.value))

    assert mismatched == []


def test_file_backed_pcb_writers_remain_visible_without_an_editor() -> None:
    build_server("full")
    headless = [
        "pcb_add_mounting_holes",
        "pcb_add_fiducial_marks",
        "pcb_align_footprints",
        "pcb_block_place",
        "pcb_set_stackup",
        "pcb_sync_from_schematic",
        "pcb_auto_place_by_schematic",
        "pcb_group_by_function",
        "pcb_place_decoupling_caps",
    ]
    live_only = ["pcb_add_track", "pcb_move_footprint", "pcb_add_zone", "pcb_save"]
    tools = [Tool(name=name, inputSchema={}) for name in headless + live_only]

    visible = {
        tool.name
        for tool in _filter_ipc_runtime_tools(
            tools,
            _NoEditorState(),  # type: ignore[arg-type]
        )
    }

    assert visible == set(headless)
