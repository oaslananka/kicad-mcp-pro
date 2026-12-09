"""Experimental bounded stdio transport for the disposable native PCB fixture.

This is not an approved benchmark host. It does not open caller projects,
reserve attempts, invoke providers or expose the full PCB execution surface.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import signal
import subprocess  # nosec B404
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import FrameType
from typing import Any

from mcp.server.context import CallNext, HandlerResult, ServerMiddleware, ServerRequestContext
from mcp.types import CallToolResult, TextContent

from scripts import qualify_reference_native_gui as launcher
from scripts.check_reference_live_gui_readiness import probe_live_gui
from scripts.reference_native_pcb_write import NativeWriteError, _require_private_editor

_BOARD = Path("/work/project/fixture.kicad_pcb")
# Only the native read, transaction and simple geometry tools are exposed.
# Project switching and file-based schematic transfer require separate review.
_NATIVE_TOOLS = frozenset(
    {
        "kicad_get_project_info",
        "pcb_get_board_summary",
        "pcb_get_footprints",
        "pcb_get_nets",
        "pcb_get_tracks",
        "pcb_get_vias",
        "pcb_begin_commit",
        "pcb_add_track",
        "pcb_add_via",
        "pcb_push_commit",
        "pcb_drop_commit",
        "pcb_save",
        "pcb_revert",
    }
)
_SESSION_TIMEOUT = 120


def _denied(message: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=message)], isError=True)


class PrivatePcbDispatch(ServerMiddleware[Any]):
    """Serialize tool calls and invalidate the session on uncertain identity or execution."""

    def __init__(self, *, verify: Callable[[], None]) -> None:
        self._verify = verify
        self._lock = asyncio.Lock()
        self._invalid = False

    async def __call__(
        self, context: ServerRequestContext[Any, Any], call_next: CallNext
    ) -> HandlerResult:
        if context.method != "tools/call":
            return await call_next(context)
        name = (context.params or {}).get("name")
        if not isinstance(name, str) or name not in _NATIVE_TOOLS:
            return _denied("Tool is outside the experimental native PCB surface")
        async with self._lock:
            if self._invalid:
                return _denied("Native PCB session invalidated; no further calls permitted")
            try:
                self._verify()
            except Exception:  # noqa: BLE001 - fail closed without private diagnostics
                self._invalid = True
                return _denied("Native PCB identity not verified; session invalidated")
            try:
                result = await call_next(context)
            except BaseException:
                self._invalid = True
                raise
            try:
                self._verify()
            except Exception:  # noqa: BLE001 - never report success after identity loss
                self._invalid = True
                return _denied("Native PCB mutation outcome uncertain; session invalidated")
            return result


def _session_exit_status(guard: PrivatePcbDispatch, state: Callable[[], object]) -> int:
    """A clean EOF is not success if the session or transaction is uncertain."""
    if guard._invalid:
        return 2
    try:
        guard._verify()
        return 0 if state() == "idle" else 2
    except Exception:  # noqa: BLE001 - fail closed without private diagnostics
        return 2


class SessionTerminated(BaseException):
    """Unwind the owned sandbox and temporary directory on SIGTERM."""


@contextlib.contextmanager
def _termination_guard() -> Iterator[None]:
    def terminate(_signum: int, _frame: FrameType | None) -> None:
        # A repeated signal must not interrupt the cleanup already in progress.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise SessionTerminated

    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


def _socket_identity(endpoint: Path) -> tuple[int, int]:
    info = endpoint.lstat()
    return info.st_dev, info.st_ino


def _verify_socket(
    endpoint: Path, editor_pid: int, identity: tuple[int, int], *, board: Path = _BOARD
) -> None:
    if _socket_identity(endpoint) != identity:
        raise NativeWriteError("private socket identity changed")
    _require_private_editor(endpoint, editor_pid, board)
    if _socket_identity(endpoint) != identity:
        raise NativeWriteError("private socket identity changed")


def _verify_session(
    endpoint: Path, editor_pid: int, identity: tuple[int, int], *, board: Path = _BOARD
) -> None:
    from kicad_mcp.config import get_config

    if not launcher._private_mounts(require_empty_socket=False):
        raise NativeWriteError("private mount boundary invalid")
    if board.is_symlink() or board.resolve(strict=True) != board or board.parent != _BOARD.parent:
        raise NativeWriteError("private board path changed")
    cfg = get_config()
    if (
        cfg.project_root != board.parent
        or cfg.workspace != board.parent
        or cfg.pcb_file != board
        or cfg.project_file != board.with_suffix(".kicad_pro")
        or str(cfg.kicad_socket_path) != f"ipc://{endpoint}"
        or os.environ.get("KICAD_API_SOCKET") != f"ipc://{endpoint}"
    ):
        raise NativeWriteError("private PCB configuration changed")
    _verify_socket(endpoint, editor_pid, identity, board=board)
    from kicad_mcp.pcb.live_edit_runtime import get_live_edit_service

    if get_live_edit_service().status_payload()["recovery_required"] is True:
        raise NativeWriteError("native transaction recovery required")


def _serve(endpoint: Path, editor_pid: int, *, board: Path = _BOARD) -> int:
    from kicad_mcp.config import reset_config
    from kicad_mcp.connection import reset_connection
    from kicad_mcp.evals.reference_ops_server import build_reference_ops_server
    from kicad_mcp.pcb.live_edit_runtime import get_live_edit_service
    from kicad_mcp.server import _ensure_thread_aware_stdout

    if not launcher._private_mounts(require_empty_socket=False):
        raise NativeWriteError("private mount boundary invalid")
    uri = f"ipc://{endpoint}"
    with contextlib.redirect_stdout(sys.stderr):
        os.environ.update(
            {
                "KICAD_API_SOCKET": uri,
                "KICAD_MCP_KICAD_SOCKET_PATH": uri,
                "KICAD_MCP_PROFILE": "pcb_layout",
                "KICAD_MCP_OPERATING_MODE": "write",
                "KICAD_MCP_TRANSPORT": "stdio",
                "KICAD_MCP_PROJECT_DIR": str(board.parent),
                "KICAD_MCP_PROJECT_FILE": str(board.with_suffix(".kicad_pro")),
                "KICAD_MCP_PCB_FILE": str(board),
                "KICAD_MCP_WORKSPACE_ROOT": str(board.parent),
                "KICAD_MCP_KICAD_CLI": "/usr/bin/kicad-cli",
                "KICAD_MCP_IPC_CONNECTION_TIMEOUT": "2",
                "KICAD_MCP_TELEMETRY_ENABLED": "false",
            }
        )
        reset_config()
        reset_connection()
        identity = _socket_identity(endpoint)
        _verify_session(endpoint, editor_pid, identity, board=board)
        server = build_reference_ops_server(phase_name="pcb")
        if server.execution_tool_names is None or not _NATIVE_TOOLS <= server.execution_tool_names:
            raise NativeWriteError("native tool boundary unavailable")
        server.allowed_tool_names = set(_NATIVE_TOOLS)
        server.execution_tool_names = set(_NATIVE_TOOLS)
        guard = PrivatePcbDispatch(
            verify=lambda: _verify_session(endpoint, editor_pid, identity, board=board)
        )
        server.middleware.append(guard)
    _ensure_thread_aware_stdout()
    server.run(transport="stdio")
    with contextlib.redirect_stdout(sys.stderr):
        return _session_exit_status(
            guard, lambda: get_live_edit_service().status_payload()["state"]
        )


def _child() -> int:
    if not launcher._private_mounts():
        return 2
    endpoint = launcher._system_temp_root() / "kicad/api.sock"
    with launcher._private_editor(_BOARD) as editor:
        for _ in range(10):
            if editor.poll() is not None:
                return 2
            result = probe_live_gui(ipc_socket=f"ipc://{endpoint}", expected_board_name=_BOARD.name)
            if result["gui_ready"] is True:
                return _serve(endpoint, editor.pid)
            time.sleep(1)
        return 2


def serve_fixture(root: Path, revision: str) -> int:
    try:
        root, runtime, fixture = launcher._reviewed_inputs(root, revision)
    except launcher.NativePreflightError:
        return 2
    original = launcher._digest(fixture)
    temp_root = launcher._system_temp_root()
    with tempfile.TemporaryDirectory(prefix="kicad-reference-stdio-", dir=temp_root) as folder:
        scratch = Path(folder)
        launcher._prepare(root, scratch)
        command = launcher.sandbox_command(root, runtime, scratch, temp_root)
        # Same reviewed mount policy, but stdout/stdin belong to the MCP wire.
        command[-1] = "scripts.reference_native_pcb_transport"
        result = subprocess.run(  # nosec B603
            command,
            cwd=scratch,
            env={"PATH": launcher._SYSTEM_PATH, "LANG": launcher._SYSTEM_LANG},
            timeout=_SESSION_TIMEOUT,
            check=False,
        )
        if launcher._digest(fixture) != original or not launcher._source_clean(root, revision):
            return 2
        return result.returncode


def main() -> int:
    try:
        if os.environ.get("KICAD_REFERENCE_NATIVE_CHILD") == "1":
            return _child()
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--approved-source-revision", required=True)
        args = parser.parse_args()
        with _termination_guard():
            return serve_fixture(Path(__file__).resolve().parents[1], args.approved_source_revision)
    except SessionTerminated:
        print("Experimental native PCB transport terminated", file=sys.stderr)
        return 2
    except (OSError, ValueError, subprocess.SubprocessError):
        print("Experimental native PCB transport blocked", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
