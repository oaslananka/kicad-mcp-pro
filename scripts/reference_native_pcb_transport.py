"""Experimental bounded stdio transport for the disposable native PCB fixture.

This is not an approved benchmark host. It accepts only disposable fixtures,
never mounts the input project, reserves attempts, invokes providers or exposes
the full PCB execution surface.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import shutil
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

from kicad_mcp.evals.reference_agent_runner import ReferenceAgentPhase
from kicad_mcp.evals.reference_corpus import ReferenceAgentLogEvent
from kicad_mcp.evals.reference_ops_trace import ReferenceOpsTrace, ReviewedOpsTraceMiddleware
from kicad_mcp.evals.reference_ops_trace_validation import _verify_events
from kicad_mcp.export.output_safety import require_safe_export_file
from scripts import qualify_reference_native_gui as launcher
from scripts.check_reference_live_gui_readiness import probe_live_gui
from scripts.reference_native_pcb_handoff import (
    PinnedProject,
    prepare_initial_board,
    read_project_snapshot,
    stage_pinned_project,
    verify_staged_sources,
)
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
        "pcb_set_board_outline",
        "pcb_move_component",
        "pcb_place_component",
        "pcb_add_tracks_bulk",
        "pcb_add_track",
        "pcb_add_via",
        "pcb_push_commit",
        "pcb_drop_commit",
        "pcb_save",
        "pcb_revert",
    }
)
_SESSION_TIMEOUT = 120
_TRACE_ID = "native-fixture-prototype"
_TRACE_NAME = "ops-mcp-trace.jsonl"
_HANDOFF_NAME = "initial-handoff.xml"
_READ_TOOLS = frozenset(
    {
        "kicad_get_project_info",
        "pcb_get_board_summary",
        "pcb_get_footprints",
        "pcb_get_nets",
        "pcb_get_tracks",
        "pcb_get_vias",
    }
)


def _denied(message: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=message)], isError=True)


class PrivatePcbDispatch(ServerMiddleware[Any]):
    """Serialize tool calls and invalidate the session on uncertain identity or execution."""

    def __init__(
        self, *, verify: Callable[[], None], trace: ServerMiddleware[Any] | None = None
    ) -> None:
        self._verify = verify
        self._trace = trace
        self._lock = asyncio.Lock()
        self._invalid = False
        self._trace_failed = False

    async def __call__(
        self, context: ServerRequestContext[Any, Any], call_next: CallNext
    ) -> HandlerResult:
        if context.method != "tools/call":
            return await call_next(context)
        name = (context.params or {}).get("name")
        if not isinstance(name, str) or name not in _NATIVE_TOOLS:
            return _denied("Tool is outside the experimental native PCB surface")
        async with self._lock:

            async def invoke(checked: ServerRequestContext[Any, Any]) -> HandlerResult:
                return await self._dispatch(checked, call_next)

            try:
                if self._trace is not None and not self._trace_failed:
                    return await self._trace(context, invoke)
                return await invoke(context)
            except BaseException:
                # A trace failure after mutation must also invalidate the session.
                self._invalid = True
                self._trace_failed = True
                raise

    async def _dispatch(
        self, context: ServerRequestContext[Any, Any], call_next: CallNext
    ) -> HandlerResult:
        if self._invalid:
            return _denied("Native PCB session invalidated; no further calls permitted")
        try:
            self._verify()
        except Exception:  # noqa: BLE001 - fail closed without private diagnostics
            self._invalid = True
            return _denied("Native PCB identity not verified; session invalidated")
        result = await call_next(context)
        try:
            self._verify()
        except Exception:  # noqa: BLE001 - never report success after identity loss
            self._invalid = True
            return _denied("Native PCB mutation outcome uncertain; session invalidated")
        return result


def _verify_saved_trace(content: bytes) -> tuple[int, int]:
    """Reuse paired-event verification, additionally requiring explicit saved state."""
    if len(content) > 8 * 1024 * 1024 or not content.endswith(b"\n"):
        raise ValueError("invalid experimental trace size or termination")
    calls, failures = _verify_events(
        content, attempt_id=_TRACE_ID, phase=ReferenceAgentPhase.for_name("pcb")
    )
    saved = False
    clean = False
    for line in content.splitlines():
        event = ReferenceAgentLogEvent.model_validate_json(line)
        if event.name not in _NATIVE_TOOLS:
            raise ValueError("unexpected experimental tool")
        if event.event_type == "tool_call" and event.name not in _READ_TOOLS:
            clean = False
        if (event.event_type, event.status) != ("tool_result", "completed"):
            continue
        if event.name == "pcb_save":
            saved = clean = True
        elif event.name == "pcb_revert":
            clean = saved
    if not saved or not clean:
        raise ValueError("retained evidence requires explicit save and no later unsaved mutation")
    return calls, failures


def _retain_project(
    output: Path, scratch: Path, project: PinnedProject, saved_project: PinnedProject, digest: str
) -> dict[str, Any]:
    """Retain the verified project files and independent initial handoff evidence."""
    retained = output / "project"
    for name, data in saved_project.files:
        if name == project.board_name:
            continue
        target = retained / name
        with target.open("xb") as stream:
            target.chmod(0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    retained_snapshot = read_project_snapshot(retained)
    if dict(retained_snapshot.manifest)[project.board_name] != digest:
        raise ValueError("retained project board mismatch")
    if retained_snapshot != saved_project:
        raise ValueError("retained project snapshot mismatch")
    xml = require_safe_export_file(scratch / f"runtime/{_HANDOFF_NAME}")
    with (output / _HANDOFF_NAME).open("xb") as stream:
        (output / _HANDOFF_NAME).chmod(0o600)
        stream.write(xml.read_bytes())
        stream.flush()
        os.fsync(stream.fileno())
    return {
        "saved_board_only": False,
        "saved_board_relative_path": (Path("project") / project.board_name).as_posix(),
        "input_project_digest": project.digest,
        "input_project_files": dict(project.manifest),
        "retained_project_digest": retained_snapshot.digest,
        "retained_project_files": dict(retained_snapshot.manifest),
        "initial_handoff_sha256": launcher._digest(output / _HANDOFF_NAME),
    }


def _retain_saved_evidence(
    scratch: Path,
    temp_root: Path,
    revision: str,
    input_digest: str,
    *,
    project: PinnedProject | None = None,
) -> Path:
    """Publish only a saved disk snapshot in a new owner-private directory."""
    board = scratch / "project" / (project.board_name if project else _BOARD.name)
    saved_project = (
        verify_staged_sources(board.parent, project, allow_native_normalization=True)
        if project is not None
        else None
    )
    trace = scratch / "runtime" / _TRACE_NAME
    proof = scratch / "runtime/saved-board-proof.json"
    for path in (board, trace, proof):
        if path.parent.resolve(strict=True) != path.parent:
            raise ValueError("redirected experimental evidence directory")
        require_safe_export_file(path)
    content = trace.read_bytes()
    calls, failures = _verify_saved_trace(content)
    digest = launcher._digest(board)
    if json.loads(proof.read_text(encoding="utf-8")) != {"saved_board_sha256": digest}:
        raise ValueError("native readback digest mismatch")
    output = Path(tempfile.mkdtemp(prefix="kicad-reference-evidence-", dir=temp_root))
    try:
        saved = output / "saved-board.kicad_pcb"
        if project is not None:
            (output / "project").mkdir(mode=0o700)
            saved = output / "project" / project.board_name
        for source, target in ((board, saved), (trace, output / _TRACE_NAME)):
            with target.open("xb") as stream:
                target.chmod(0o600)
                stream.write(source.read_bytes())
                stream.flush()
                os.fsync(stream.fileno())
        if launcher._digest(saved) != digest:
            raise ValueError("retained board digest mismatch")
        if (output / _TRACE_NAME).read_bytes() != content:
            raise ValueError("retained trace changed")
        manifest: dict[str, Any] = {
            "schema_version": "native-pcb-fixture-evidence.v1",
            "source_revision": revision,
            "input_board_sha256": input_digest,
            "saved_board_sha256": digest,
            "trace_sha256": launcher._digest(output / _TRACE_NAME),
            "tool_calls": calls,
            "failed_calls": failures,
            "saved_board_only": True,
            "approved_for_editing": False,
            "attempt_reserved": False,
            "executes_agent": False,
            "counts_as_task_success": False,
        }
        if project is not None and saved_project is not None:
            manifest.update(_retain_project(output, scratch, project, saved_project, digest))
        with (output / "manifest.json").open("x", encoding="utf-8") as stream:
            (output / "manifest.json").chmod(0o600)
            json.dump(manifest, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        return output
    except BaseException:
        shutil.rmtree(output)
        raise


def _session_exit_status(guard: PrivatePcbDispatch, state: Callable[[], object]) -> int:
    """A clean EOF is not success if the session or transaction is uncertain."""
    if guard._invalid:
        return 2
    try:
        guard._verify()
        return 0 if state() == "idle" else 2
    except Exception:  # noqa: BLE001 - fail closed without private diagnostics
        return 2


@contextlib.contextmanager
def _termination_guard() -> Iterator[None]:
    def terminate(_signum: int, _frame: FrameType | None) -> None:
        # A repeated signal must not interrupt the cleanup already in progress.
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise KeyboardInterrupt("native fixture session terminated")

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


def _serve(
    endpoint: Path, editor_pid: int, *, board: Path = _BOARD, retain_evidence: bool = False
) -> int:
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
        trace = (
            ReferenceOpsTrace(path=Path("/work/runtime") / _TRACE_NAME, attempt_id=_TRACE_ID)
            if retain_evidence
            else None
        )
        guard = PrivatePcbDispatch(
            verify=lambda: _verify_session(endpoint, editor_pid, identity, board=board),
            trace=ReviewedOpsTraceMiddleware(trace) if trace is not None else None,
        )
        server.middleware.append(guard)
    try:
        _ensure_thread_aware_stdout()
        server.run(transport="stdio")
        with contextlib.redirect_stdout(sys.stderr):
            status = _session_exit_status(
                guard, lambda: get_live_edit_service().status_payload()["state"]
            )
            if status == 0 and retain_evidence:
                from scripts.reference_native_pcb_handoff import _native_board_graph

                before = launcher._digest(board)
                _native_board_graph(board)
                if launcher._digest(board) != before:
                    return 2
                with Path("/work/runtime/saved-board-proof.json").open(
                    "x", encoding="utf-8"
                ) as proof:
                    json.dump({"saved_board_sha256": before}, proof)
            return status
    finally:
        if trace is not None:
            trace.close()


def _child() -> int:
    if not launcher._private_mounts():
        return 2
    board = _BOARD
    pin = os.environ.get("KICAD_REFERENCE_INITIAL_PROJECT_DIGEST")
    project = None
    if pin is not None:
        with contextlib.redirect_stdout(sys.stderr):
            project = read_project_snapshot(_BOARD.parent)
            if project.digest != pin:
                return 2
            board = _BOARD.parent / project.board_name
            prepare_initial_board(board)
            verify_staged_sources(board.parent, project)
    endpoint = launcher._system_temp_root() / "kicad/api.sock"
    with launcher._private_editor(board) as editor:
        for _ in range(10):
            if editor.poll() is not None:
                return 2
            result = probe_live_gui(ipc_socket=f"ipc://{endpoint}", expected_board_name=board.name)
            if result["gui_ready"] is True:
                status = _serve(
                    endpoint,
                    editor.pid,
                    board=board,
                    retain_evidence=os.environ.get("KICAD_REFERENCE_RETAIN_EVIDENCE") == "1",
                )
                if status == 0 and project is not None:
                    verify_staged_sources(board.parent, project, allow_native_normalization=True)
                return status
            time.sleep(1)
        return 2


def _stdio_sandbox_command(
    root: Path,
    runtime: Path,
    scratch: Path,
    temp_root: Path,
    *,
    retain_evidence: bool,
    project: PinnedProject | None,
) -> list[str]:
    command = launcher.sandbox_command(root, runtime, scratch, temp_root)
    # Same reviewed mount policy, but stdout/stdin belong to the MCP wire.
    command[-1] = "scripts.reference_native_pcb_transport"
    if retain_evidence:
        command[-3:-3] = ["--setenv", "KICAD_REFERENCE_RETAIN_EVIDENCE", "1"]
    if project is not None:
        command[-3:-3] = ["--setenv", "KICAD_REFERENCE_INITIAL_PROJECT_DIGEST", project.digest]
    return command


def _valid_fixture_input(
    project_dir: Path | None, project_digest: str | None, temp_root: Path, retain_evidence: bool
) -> bool:
    if project_dir is None:
        return project_digest is None
    return (
        project_digest is not None
        and retain_evidence
        and project_dir.parent == temp_root
        and project_dir.resolve(strict=True) == project_dir
    )


def serve_fixture(
    root: Path,
    revision: str,
    *,
    retain_evidence: bool = False,
    project_dir: Path | None = None,
    project_digest: str | None = None,
) -> int:
    try:
        root, runtime, fixture = launcher._reviewed_inputs(root, revision)
    except launcher.NativePreflightError:
        return 2
    original = launcher._digest(fixture)
    temp_root = launcher._system_temp_root()
    if not _valid_fixture_input(project_dir, project_digest, temp_root, retain_evidence):
        return 2
    with tempfile.TemporaryDirectory(prefix="kicad-reference-stdio-", dir=temp_root) as folder:
        scratch = Path(folder)
        launcher._prepare(root, scratch, prepare_fixture=project_dir is None)
        project = None
        if project_dir is not None and project_digest is not None:
            project = stage_pinned_project(project_dir, scratch / "project", project_digest)
        command = _stdio_sandbox_command(
            root, runtime, scratch, temp_root, retain_evidence=retain_evidence, project=project
        )
        result = launcher.run_sandbox_process(command, scratch, timeout=_SESSION_TIMEOUT)
        if launcher._digest(fixture) != original or not launcher._source_clean(root, revision):
            return 2
        if (
            project is not None
            and project_dir is not None
            and read_project_snapshot(project_dir) != project
        ):
            return 2
        if result.returncode == 0 and retain_evidence:
            input_digest = dict(project.manifest)[project.board_name] if project else original
            output = _retain_saved_evidence(
                scratch, temp_root, revision, input_digest, project=project
            )
            print(f"Experimental saved evidence: {output}", file=sys.stderr)
        return result.returncode


def main() -> int:
    try:
        if os.environ.get("KICAD_REFERENCE_NATIVE_CHILD") == "1":
            return _child()
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--approved-source-revision", required=True)
        parser.add_argument("--retain-evidence", action="store_true")
        parser.add_argument("--fixture-project-dir", type=Path)
        parser.add_argument("--approved-project-digest")
        args = parser.parse_args()
        with _termination_guard():
            return serve_fixture(
                Path(__file__).resolve().parents[1],
                args.approved_source_revision,
                retain_evidence=args.retain_evidence,
                project_dir=args.fixture_project_dir,
                project_digest=args.approved_project_digest,
            )
    except KeyboardInterrupt:
        print("Experimental native PCB transport terminated", file=sys.stderr)
        return 2
    except NativeWriteError as exc:
        print(f"Experimental native PCB transport blocked: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, subprocess.SubprocessError):
        print("Experimental native PCB transport blocked", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
