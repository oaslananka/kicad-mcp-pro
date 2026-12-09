"""Experimental initial handoff inside the disposable private native launcher.

Only a fully assigned, fully mapped simple pad graph is accepted. No project
copy, caller-selected CLI, live-editor reload or benchmark approval is provided.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess  # nosec B404
from pathlib import Path
from typing import Any

from defusedxml import ElementTree
from mcp.types import CallToolResult

from scripts import qualify_reference_native_gui as launcher
from scripts.reference_native_pcb_write import NativeWriteError

_PROJECT = Path("/work/project")
_NATIVE_READER = """
import json, pcbnew, sys
board = pcbnew.LoadBoard(sys.argv[1])
print(json.dumps({
    "tracks": len(list(board.GetTracks())),
    "zones": board.GetAreaCount(),
    "footprints": sorted([
        [fp.GetReference(), fp.GetFPID().GetUniStringLibId(), fp.GetValue(),
         sorted([[p.GetNumber(), p.GetNetname()] for p in fp.Pads()])]
        for fp in board.GetFootprints()
    ])
}))
"""


def _native_board_graph(board: Path) -> dict[str, Any]:
    result = subprocess.run(  # nosec B603
        ["/usr/bin/python3", "-I", "-c", _NATIVE_READER, str(board)],
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )
    value = json.loads(result.stdout.strip().splitlines()[-1])
    if not isinstance(value, dict) or set(value) != {"tracks", "zones", "footprints"}:
        raise NativeWriteError("native readback unavailable")
    return value


def _expected_graph(xml: Path) -> dict[str, Any]:
    """Read the independently exported XML, rejecting ambiguous or incomplete graphs."""
    document = ElementTree.parse(xml, forbid_dtd=True)
    components: dict[str, tuple[str, str]] = {}
    pads: dict[str, dict[str, str]] = {}
    for component in document.findall("./components/comp"):
        reference = component.get("ref")
        footprint = component.findtext("footprint")
        value = component.findtext("value")
        if not reference or reference in components or not footprint or not value:
            raise NativeWriteError("initial handoff requires unique assigned footprints")
        components[reference] = (footprint, value)
        pads[reference] = {}
    if not components:
        raise NativeWriteError("initial handoff requires schematic components")
    for net in document.findall("./nets/net"):
        name = net.get("name")
        if not name:
            raise NativeWriteError("initial handoff requires named nets")
        for node in net.findall("node"):
            reference, pin = node.get("ref"), node.get("pin")
            if reference not in pads or not pin or pin in pads[reference]:
                raise NativeWriteError("ambiguous or missing native pin membership")
            pads[reference][pin] = name
    if any(not pins for pins in pads.values()):
        raise NativeWriteError("initial handoff requires mapped component pads")
    return {
        "tracks": 0,
        "zones": 0,
        "footprints": [
            [ref, *components[ref], sorted([pin, net] for pin, net in pads[ref].items())]
            for ref in sorted(components)
        ],
    }


def _source_snapshot(board: Path) -> dict[Path, str]:
    project = board.with_suffix(".kicad_pro")
    schematic = board.with_suffix(".kicad_sch")
    if (
        board.parent != _PROJECT
        or board.suffix != ".kicad_pcb"
        or _PROJECT.resolve(strict=True) != _PROJECT
        or any(
            path.is_symlink() or not path.is_file() or path.resolve(strict=True) != path
            for path in (board, project, schematic)
        )
    ):
        raise NativeWriteError("private project identity mismatch")
    paths = list(_PROJECT.rglob("*"))
    if any(path.is_symlink() for path in paths):
        raise NativeWriteError("private source must not contain symlinks")
    sources = sorted(path for path in paths if path.suffix == ".kicad_sch")
    from kicad_mcp.project.native_hierarchy import inspect_sheet_instances

    inspect_sheet_instances(
        _PROJECT, schematic.name, tuple(path.relative_to(_PROJECT).as_posix() for path in sources)
    )
    return {path: launcher._digest(path) for path in (*sources, project)}


async def _sync_offline(board: Path) -> None:
    from kicad_mcp.config import get_config, reset_config
    from kicad_mcp.connection import reset_connection
    from kicad_mcp.evals.reference_ipc_guard import guard_offline_reference_ipc
    from kicad_mcp.evals.reference_ops_server import build_reference_ops_server

    # This process is owned by the disposable launcher. No live IPC can be reached.
    os.environ.update(
        {
            "KICAD_MCP_PROFILE": "pcb_layout",
            "KICAD_MCP_OPERATING_MODE": "write",
            "KICAD_MCP_TRANSPORT": "stdio",
            "KICAD_MCP_PROJECT_DIR": str(board.parent),
            "KICAD_MCP_PROJECT_FILE": str(board.with_suffix(".kicad_pro")),
            "KICAD_MCP_PCB_FILE": str(board),
            "KICAD_MCP_SCH_FILE": str(board.with_suffix(".kicad_sch")),
            "KICAD_MCP_WORKSPACE_ROOT": str(board.parent),
            "KICAD_MCP_KICAD_CLI": "/usr/bin/kicad-cli",
            "KICAD_MCP_TELEMETRY_ENABLED": "false",
            "KICAD_MCP_IPC_CONNECTION_TIMEOUT": "1",
        }
    )
    with guard_offline_reference_ipc():
        reset_config()
        reset_connection()
        try:
            cfg = get_config()
            if cfg.pcb_file != board or cfg.sch_file != board.with_suffix(".kicad_sch"):
                raise NativeWriteError("private offline configuration mismatch")
            server = build_reference_ops_server(phase_name="pcb")
            result = await server.call_tool(
                "pcb_sync_from_schematic",
                {"auto_place": False, "allow_open_board": False, "force": False},
            )
            if not isinstance(result, CallToolResult) or result.is_error is not False:
                raise NativeWriteError("initial schematic transfer refused")
        finally:
            reset_connection()


def prepare_initial_board(board: Path) -> dict[str, Any]:
    """Sync an empty private board and independently verify it before opening GUI."""
    if not launcher._private_mounts():
        raise NativeWriteError("private offline mount boundary invalid")
    sources = _source_snapshot(board)
    if _native_board_graph(board) != {"tracks": 0, "zones": 0, "footprints": []}:
        raise NativeWriteError("initial handoff requires empty board")
    xml = Path("/work/runtime/initial-handoff.xml")
    if xml.exists() or xml.is_symlink():
        raise NativeWriteError("initial handoff evidence already exists")
    subprocess.run(  # nosec B603
        [
            "/usr/bin/kicad-cli",
            "sch",
            "export",
            "netlist",
            "--format",
            "kicadxml",
            "--output",
            str(xml),
            str(board.with_suffix(".kicad_sch")),
        ],
        capture_output=True,
        timeout=30,
        check=True,
    )
    expected = _expected_graph(xml)
    asyncio.run(_sync_offline(board))
    observed = _native_board_graph(board)
    if observed != expected or _source_snapshot(board) != sources:
        raise NativeWriteError("initial handoff native graph or source mismatch")
    return observed
