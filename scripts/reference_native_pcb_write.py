"""Fixed, non-scored native write proof inside the disposable GUI launcher."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import socket
import struct

# Fixed native reader, no shell.
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kipy.board import Board


class NativeWriteError(ValueError):
    """A disposable native write prerequisite or readback failed."""


_TRACK = [10_000_000, 10_000_000, 20_000_000, 10_000_000, 250_000, "F.Cu"]
_WRITE_TOOLS = frozenset({"pcb_add_track", "pcb_save"})


def require_peer_identity(
    peer: tuple[int, int, int], *, expected_pid: int, expected_uid: int
) -> None:
    if peer[:2] != (expected_pid, expected_uid):
        raise NativeWriteError("native IPC peer mismatch")


def require_board_identity(board: Board, expected: Path) -> None:
    if board.name != expected.name or Path(board.get_project().path) != expected.parent:
        raise NativeWriteError("native board identity mismatch")


def saved_track_matches(tracks: object) -> bool:
    return tracks == [_TRACK]


def _require_private_editor(endpoint: Path, editor_pid: int, expected: Path) -> None:
    # This helper is only called inside the verified private mount/network namespace.
    if not endpoint.is_socket() or endpoint.is_symlink():
        raise NativeWriteError("private native socket missing")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(2)
        client.connect(str(endpoint))
        peer = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    require_peer_identity(peer, expected_pid=editor_pid, expected_uid=os.getuid())
    from kipy import KiCad

    board = KiCad(socket_path=f"ipc://{endpoint}", timeout_ms=2000).get_board()
    require_board_identity(board, expected)


async def _write_fixed_track(endpoint: Path, editor_pid: int, board: Path) -> None:
    from kicad_mcp.config import get_config, reset_config
    from kicad_mcp.connection import reset_connection
    from kicad_mcp.evals.reference_ops_server import build_reference_ops_server

    _require_private_editor(endpoint, editor_pid, board)
    # The launcher owns this short-lived child; no caller-chosen project, command,
    # socket, tool or arguments are accepted. Reset both cached connection and config.
    os.environ.update(
        {
            "KICAD_MCP_PROFILE": "pcb_layout",
            "KICAD_MCP_OPERATING_MODE": "write",
            "KICAD_MCP_TRANSPORT": "stdio",
            "KICAD_MCP_PROJECT_DIR": str(board.parent),
            "KICAD_MCP_PROJECT_FILE": str(board.with_suffix(".kicad_pro")),
            "KICAD_MCP_PCB_FILE": str(board),
            "KICAD_MCP_WORKSPACE_ROOT": str(board.parent),
            "KICAD_MCP_KICAD_SOCKET_PATH": f"ipc://{endpoint}",
            "KICAD_MCP_KICAD_CLI": "/usr/bin/kicad-cli",
            "KICAD_MCP_IPC_CONNECTION_TIMEOUT": "2",
        }
    )
    reset_config()
    reset_connection()
    cfg = get_config()
    if (
        cfg.pcb_file != board
        or cfg.workspace != board.parent
        or str(cfg.kicad_socket_path) != f"ipc://{endpoint}"
    ):
        raise NativeWriteError("private write configuration mismatch")
    server = build_reference_ops_server(phase_name="pcb")
    if not _WRITE_TOOLS <= server.execution_tool_names:
        raise NativeWriteError("reviewed write tools unavailable")
    server.allowed_tool_names = set(_WRITE_TOOLS)
    server.execution_tool_names = set(_WRITE_TOOLS)
    for name, arguments in (
        (
            "pcb_add_track",
            {
                "x1_mm": 10.0,
                "y1_mm": 10.0,
                "x2_mm": 20.0,
                "y2_mm": 10.0,
                "width_mm": 0.25,
                "layer": "F_Cu",
            },
        ),
        ("pcb_save", {}),
    ):
        _require_private_editor(endpoint, editor_pid, board)
        result = await server.call_tool(name, arguments)
        if result.is_error is not False:
            raise NativeWriteError("fixed reviewed write failed")
    _require_private_editor(endpoint, editor_pid, board)


def verify_write(endpoint: Path, editor_pid: int, board: Path) -> str:
    """Perform only a fixed test track/save, then independently load the saved PCB."""
    from scripts.qualify_reference_native_gui import _private_mounts, _system_temp_root

    if (
        not _private_mounts(require_empty_socket=False)
        or endpoint != _system_temp_root() / "kicad/api.sock"
        or board != Path("/work/project/fixture.kicad_pcb")
        or editor_pid <= 1
    ):
        raise NativeWriteError("private write boundary invalid")
    # Native tool logs must not corrupt the launcher's machine-readable stdout.
    with contextlib.redirect_stdout(sys.stderr):
        asyncio.run(_write_fixed_track(endpoint, editor_pid, board))
    reader = subprocess.run(  # nosec B603
        [
            "/usr/bin/python3",
            "-I",
            "-c",
            "import pcbnew,sys,json; b=pcbnew.LoadBoard(sys.argv[1]); "
            "print(json.dumps([[int(t.GetStart().x),int(t.GetStart().y),int(t.GetEnd().x),"
            "int(t.GetEnd().y),int(t.GetWidth()),b.GetLayerName(t.GetLayer())] "
            "for t in b.GetTracks()]))",
            str(board),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    if not saved_track_matches(json.loads(reader.stdout.strip().splitlines()[-1])):
        raise NativeWriteError("independent native saved track mismatch")
    return hashlib.sha256(board.read_bytes()).hexdigest()
