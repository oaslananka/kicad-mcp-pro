#!/usr/bin/env python3
"""Bounded external stdio schematic session; never starts a model or scores a run."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from mcp.server.context import CallNext, HandlerResult, ServerRequestContext

from kicad_mcp.evals.reference_agent_runner import ReferenceAgentWorkspace
from kicad_mcp.evals.reference_ops_trace import ReferenceOpsTrace, ReviewedOpsTraceMiddleware
from scripts import qualify_reference_native_gui as native
from scripts.check_reference_board_attempt_readiness import (
    BOARD_IDS,
    _kicad_10_cli_available,
    _reviewed_inputs,
    _safe_scratch_path,
    _scratch_capacity_available,
)

_RECEIPT = "schematic-transport-receipt.json"
_RESERVATION = "schematic-codex-reservation.json"
_SESSION_ENV = "KICAD_REFERENCE_SCHEMATIC_SESSION"
_PROJECT = Path("/work/project")
_TIMEOUT = 1200
_RUN_TREE = "/repo/.dev-tools"


def validate_attempt_id(value: str) -> None:
    if not re.fullmatch(r"attempt-\d{3}", value) or value == "attempt-000":
        raise ValueError("invalid reviewed attempt identity")


def transport_command(
    root: Path, runtime: Path, scratch: Path, temp_root: Path, attempt_id: str
) -> list[str]:
    validate_attempt_id(attempt_id)
    command = native.sandbox_command(root, runtime, scratch, temp_root)
    # Hide the host's ignored run tree from the source mount. The only active
    # session is separately mounted at /work. The diagnostic has no run tree.
    if (root / ".dev-tools").is_dir():
        command[command.index("--clearenv") : command.index("--clearenv")] = [
            "--tmpfs",
            _RUN_TREE,
            "--remount-ro",
            _RUN_TREE,
        ]
    return command[:-3] + [
        "--setenv",
        _SESSION_ENV,
        attempt_id,
        "/repo/.venv/bin/python",
        "-m",
        "scripts.serve_reference_schematic",
    ]


def _write_new_json(path: Path, value: dict[str, object]) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(value, handle, sort_keys=True)
        handle.write("\n")


def reserve_transport(scratch: Path, attempt_id: str) -> None:
    validate_attempt_id(attempt_id)
    _write_new_json(
        scratch / _RECEIPT,
        {"attempt_id": attempt_id, "state": "transport_started", "counts_as_task_success": False},
    )


def _check_runtime(root: Path, revision: str) -> Path:
    runtime = Path(sys.base_prefix).resolve(strict=True)
    if (
        sys.platform != "linux"
        or not re.fullmatch(r"[0-9a-f]{40}", revision)
        or Path(sys.executable).absolute() != root / ".venv/bin/python"
        or (root / ".venv").is_symlink()
        or (root / ".dev-tools").is_symlink()
        or root.is_relative_to(runtime)
        or runtime.parent != Path.home() / ".local/share/uv/python"
        or not re.fullmatch(r"cpython-3\.\d+\.\d+-linux-[a-z0-9_]+-gnu", runtime.name)
        or not native._source_clean(root, revision)
    ):
        raise ValueError("reviewed source or runtime mismatch")
    if (
        not Path("/usr/bin/bwrap").is_file()
        or not Path("/usr/bin/kicad-cli").is_file()
        or not _scratch_capacity_available(root)
        or not _kicad_10_cli_available()
    ):
        raise ValueError("native runtime or capacity unavailable")
    return runtime


def _prepare_private_dirs(scratch: Path) -> None:
    for name in ("home", "config", "runtime", "docs", "project"):
        (scratch / name).mkdir(mode=0o700)


def _reservation(workspace: ReferenceAgentWorkspace, revision: str) -> dict[str, object]:
    hashes, blockers = _reviewed_inputs(workspace.board_id, workspace.prompt_path.parent)
    if blockers:
        raise ValueError("reviewed inputs unavailable")
    return {
        "schema_version": "reference-codex-reservation.v1",
        "board_id": workspace.board_id,
        "attempt_id": workspace.attempt_id,
        "source_revision": revision,
        "reviewed_input_sha256": hashes,
        "counts_as_task_success": False,
    }


def prepare_reserved_attempt(workspace: ReferenceAgentWorkspace, revision: str) -> None:
    if (
        not _safe_scratch_path(workspace.checkout_dir, workspace)
        or workspace.agent_log_path.parent.exists()
    ):
        raise ValueError("unsafe or already published attempt")
    record = _reservation(workspace, revision)
    workspace.scratch_dir.parent.mkdir(parents=True, exist_ok=True)
    workspace.scratch_dir.mkdir(mode=0o700, exist_ok=False)
    _write_new_json(workspace.scratch_dir / _RESERVATION, record)


def _validate_reservation(workspace: ReferenceAgentWorkspace, revision: str) -> None:
    if sys.platform != "linux":
        raise ValueError("reviewed schematic reservation requires Linux")
    scratch = workspace.scratch_dir
    if (
        not _safe_scratch_path(workspace.checkout_dir, workspace)
        or workspace.agent_log_path.parent.exists()
        or not scratch.is_dir()
        or scratch.stat().st_uid != os.getuid()
        or scratch.stat().st_mode & 0o077
    ):
        raise ValueError("private reserved attempt required")
    marker = scratch / _RESERVATION
    if (
        marker.is_symlink()
        or not marker.is_file()
        or marker.stat().st_uid != os.getuid()
        or marker.stat().st_mode & 0o077
        or marker.stat().st_size > 8192
        or set(scratch.iterdir()) != {marker}
    ):
        raise ValueError("unused exact reservation required")
    if json.loads(marker.read_text(encoding="utf-8")) != _reservation(workspace, revision):
        raise ValueError("reservation identity mismatch")


class SerialTraceMiddleware(ReviewedOpsTraceMiddleware):
    """Keep mutations and paired native evidence sequential per session."""

    def __init__(self, trace: ReferenceOpsTrace) -> None:
        super().__init__(trace)
        self._call_lock = asyncio.Lock()

    async def __call__(
        self, context: ServerRequestContext[Any, Any], call_next: CallNext
    ) -> HandlerResult:
        if context.method != "tools/call":
            return await call_next(context)
        async with self._call_lock:
            return await super().__call__(context, call_next)


def serve_child(attempt_id: str) -> None:
    validate_attempt_id(attempt_id)
    if not native._private_mounts():
        raise ValueError("private namespace required")
    from kicad_mcp.config import get_config, reset_config
    from kicad_mcp.evals.reference_ops_server import (
        _guard_reference_runtime_ipc,
        build_reference_ops_server,
    )
    from kicad_mcp.server import _ensure_thread_aware_stdout

    hidden_tree = Path(_RUN_TREE)
    if hidden_tree.exists() and (
        any(hidden_tree.iterdir()) or not os.statvfs(hidden_tree).f_flag & os.ST_RDONLY
    ):
        raise ValueError("other reference runs must not be mounted")
    if _PROJECT.is_symlink() or not _PROJECT.is_dir() or any(_PROJECT.iterdir()):
        raise ValueError("clean private project required")
    with _guard_reference_runtime_ipc("schematic"):
        with contextlib.redirect_stdout(sys.stderr):
            os.environ.update(
                {
                    "KICAD_MCP_PROFILE": "schematic_authoring",
                    "KICAD_MCP_OPERATING_MODE": "write",
                    "KICAD_MCP_TRANSPORT": "stdio",
                    "KICAD_MCP_PROJECT_DIR": str(_PROJECT),
                    "KICAD_MCP_WORKSPACE_ROOT": str(_PROJECT),
                    "KICAD_MCP_KICAD_CLI": "/usr/bin/kicad-cli",
                }
            )
            reset_config()
            if get_config().workspace != _PROJECT:
                raise ValueError("private workspace mismatch")
            server = build_reference_ops_server(phase_name="schematic")
            trace = ReferenceOpsTrace(path=Path("/work/ops-mcp-trace.jsonl"), attempt_id=attempt_id)
            server.middleware.append(SerialTraceMiddleware(trace))
        try:
            _ensure_thread_aware_stdout()
            server.run(transport="stdio")
        finally:
            trace.close()


def _run_transport(root: Path, runtime: Path, scratch: Path, attempt_id: str, revision: str) -> int:
    reserve_transport(scratch, attempt_id)
    _prepare_private_dirs(scratch)
    result = native.subprocess.run(  # nosec B603  # nosemgrep
        transport_command(root, runtime, scratch, native._system_temp_root(), attempt_id),
        cwd=scratch,
        env={"PATH": native._SYSTEM_PATH, "LANG": native._SYSTEM_LANG},
        timeout=_TIMEOUT,
        check=False,
    )
    if not native._source_clean(root, revision):
        raise ValueError("reviewed source changed")
    return result.returncode


def main() -> int:
    if os.environ.get(_SESSION_ENV):
        serve_child(os.environ[_SESSION_ENV])
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-source-revision", required=True)
    parser.add_argument("--board-id", choices=BOARD_IDS, required=True)
    parser.add_argument("--attempt-number", type=int, choices=range(1, 1000), required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument(
        "--prepare",
        action="store_true",
        help="Explicitly reserve a new private attempt; no provider call",
    )
    action.add_argument(
        "--serve", action="store_true", help="Serve one unused private reservation over stdio"
    )
    action.add_argument(
        "--diagnostic",
        action="store_true",
        help="Disposable non-attempt session; artifacts discarded",
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        runtime = _check_runtime(root, args.approved_source_revision)
        workspace = ReferenceAgentWorkspace.for_reviewed_attempt(
            checkout_dir=root, board_id=args.board_id, attempt_number=args.attempt_number
        )
        if args.prepare:
            prepare_reserved_attempt(workspace, args.approved_source_revision)
            print(
                json.dumps(
                    {
                        "status": "reserved_not_executed",
                        "attempt_id": workspace.attempt_id,
                        "counts_as_task_success": False,
                    }
                )
            )
            return 0
        if args.diagnostic:
            with native.tempfile.TemporaryDirectory(
                prefix="kicad-reference-schematic-", dir=native._system_temp_root()
            ) as folder:
                return _run_transport(
                    root, runtime, Path(folder), workspace.attempt_id, args.approved_source_revision
                )
        _validate_reservation(workspace, args.approved_source_revision)
        return _run_transport(
            root,
            runtime,
            workspace.scratch_dir,
            workspace.attempt_id,
            args.approved_source_revision,
        )
    except (OSError, ValueError, native.subprocess.SubprocessError):
        print("reviewed schematic session blocked; no automatic retry", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
