"""Experimental bounded stdio transport for the disposable native PCB fixture.

This is not an approved benchmark host. It accepts only disposable fixtures,
never mounts the input project, reserves attempts, invokes providers or exposes
the full PCB execution surface.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import os
import shutil
import signal
import stat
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
from pydantic import ValidationError

from kicad_mcp.evals.reference_agent_runner import ReferenceAgentPhase
from kicad_mcp.evals.reference_corpus import ReferenceAgentLogEvent
from kicad_mcp.evals.reference_ops_trace import ReferenceOpsTrace, ReviewedOpsTraceMiddleware
from kicad_mcp.evals.reference_ops_trace_validation import _verify_events
from kicad_mcp.export.output_safety import require_safe_export_file
from scripts import qualify_reference_native_gui as launcher
from scripts.check_reference_live_gui_readiness import probe_live_gui
from scripts.reference_native_pcb_handoff import (
    _DRU_SUFFIX,
    _PRO_SUFFIX,
    PinnedProject,
    _read_project_file,
    _unique_json_object,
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
        "pcb_add_copper_zone",
        "pcb_refill_zones",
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
_DRC_TOOL = "run_drc"
_DRC_NAME = "drc_report.json"
_MANIFEST_NAME = "manifest.json"
_REDIRECTED_VALIDATION = "redirected validation directory"
_MAX_DRC_BYTES = 16 * 1024 * 1024
_READ_TOOLS = frozenset(
    {
        "kicad_get_project_info",
        "pcb_get_board_summary",
        "pcb_get_footprints",
        "pcb_get_nets",
        "pcb_get_tracks",
        "pcb_get_vias",
        _DRC_TOOL,
    }
)


def _denied(message: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=message)], isError=True)


def _completed_tool_result(result: HandlerResult) -> CallToolResult | None:
    """Normalize the SDK's typed or serialized complete, non-error tool response."""
    if isinstance(result, dict):
        if result.get("isError") is not False:
            return None
        try:
            result = CallToolResult.model_validate(result)
        except ValidationError:
            return None
    if (
        not isinstance(result, CallToolResult)
        or result.is_error
        or result.result_type != "complete"
    ):
        return None
    return result


def _check_snapshot_rules(snapshot: PinnedProject, temp_root: Path) -> bool:
    """Prove native custom rule loading on a disposable copy, never on the live board."""
    from kicad_mcp.pcb.route_drc_preflight import (
        RoutePreflightError,
        _validate_native_custom_rule_loading,
    )

    files = dict(snapshot.files)
    rule_name = Path(snapshot.board_name).with_suffix(_DRU_SUFFIX).name
    if rule_name not in files:
        return True
    if temp_root.resolve(strict=True) != temp_root:
        raise NativeWriteError("redirected rule probe directory")
    with tempfile.TemporaryDirectory(prefix="rule-probe-", dir=temp_root) as folder:
        root = Path(folder)
        board = root / snapshot.board_name
        for name in (snapshot.board_name, board.with_suffix(_PRO_SUFFIX).name, rule_name):
            with (root / name).open("xb") as stream:
                stream.write(files[name])
        try:
            _validate_native_custom_rule_loading(
                Path("/usr/bin/kicad-cli"), board, root / rule_name
            )
        except RoutePreflightError:
            # A trackless board cannot prove the width sentinel either. Refuse
            # rather than reporting a DRC verdict with unverified custom rules.
            return False
    return True


class SavedDrcValidation:
    """Conservative saved-state authorization; never validate pending live edits."""

    def __init__(
        self,
        *,
        capture: Callable[[], str],
        state: Callable[[], object],
        report: Path,
        rule_check: Callable[[], bool] | None = None,
    ) -> None:
        self.capture = capture
        self.state = state
        self.report = report
        self.rule_check = rule_check
        self.saved: str | None = None
        self.clean = False
        self.proof: dict[str, str] | None = None

    def begin(self, name: str) -> None:
        if name not in _READ_TOOLS:
            self.clean = False
            self.proof = None

    def finish(self, name: str, result: HandlerResult) -> None:
        if name not in {"pcb_save", "pcb_revert"}:
            return
        if _completed_tool_result(result) is None or self.state() != "idle":
            return
        if name == "pcb_save":
            self.saved = self.capture()
            self.clean = True
        elif name == "pcb_revert" and self.saved is not None:
            self.clean = self.capture() == self.saved

    def ready(self) -> bool:
        return (
            self.clean
            and self.saved is not None
            and self.state() == "idle"
            and self.capture() == self.saved
        )

    def prepare_drc(self) -> CallToolResult | None:
        self.proof = None
        if not self.ready():
            return _denied("Save or revert to the verified saved board before DRC")
        if self.report.parent.resolve(strict=True) != self.report.parent:
            raise NativeWriteError(_REDIRECTED_VALIDATION)
        require_safe_export_file(self.report)
        self.report.unlink(missing_ok=True)
        if self.rule_check is not None and not self.rule_check():
            return _denied("Native custom rule loading could not be verified")
        if not self.ready():
            raise NativeWriteError("saved project changed during rule verification")
        return None

    def finish_drc(self, result: HandlerResult) -> CallToolResult:
        self.proof = None
        if not self.ready():
            raise NativeWriteError("saved project changed during DRC")
        result = _completed_tool_result(result)
        if result is None:
            return _denied("Saved PCB validation unavailable")
        payload = result.structured_content
        if not isinstance(payload, dict):
            return _denied("Saved PCB validation report unavailable")
        metadata = payload.get("metadata")
        evidence = payload.get("evidence")
        if (
            not isinstance(metadata, dict)
            or metadata.get("available") is not True
            or metadata.get("report_status") not in {"clean", "findings"}
            or metadata.get("report_path") != str(self.report)
            or not isinstance(evidence, list)
            or len(evidence) != 1
            or not isinstance(evidence[0], dict)
            or evidence[0].get("report_path") != str(self.report)
        ):
            return _denied("Saved PCB validation report unavailable or incomplete")
        if self.report.parent.resolve(strict=True) != self.report.parent:
            raise NativeWriteError(_REDIRECTED_VALIDATION)
        require_safe_export_file(self.report)
        if not self.report.is_file() or self.report.stat().st_size > _MAX_DRC_BYTES:
            return _denied("Saved PCB validation report unavailable or oversized")
        raw = self.report.read_bytes()
        if len(raw) > _MAX_DRC_BYTES or json.loads(raw) != evidence[0].get("violations"):
            return _denied("Saved PCB validation report mismatch")
        if self.saved is None:
            raise NativeWriteError("saved project identity unavailable")
        self.proof = {
            "project_digest": self.saved,
            "report_sha256": hashlib.sha256(raw).hexdigest(),
        }
        return result.model_copy(update={"meta": {**(result.meta or {}), "saved_drc": self.proof}})


class PrivatePcbDispatch(ServerMiddleware[Any]):
    """Serialize tool calls and invalidate the session on uncertain identity or execution."""

    def __init__(
        self,
        *,
        verify: Callable[[], None],
        trace: ServerMiddleware[Any] | None = None,
        validation: SavedDrcValidation | None = None,
    ) -> None:
        self._verify = verify
        self._trace = trace
        self._validation = validation
        self._lock = asyncio.Lock()
        self._invalid = False
        self._trace_failed = False

    async def __call__(
        self, context: ServerRequestContext[Any, Any], call_next: CallNext
    ) -> HandlerResult:
        if context.method != "tools/call":
            return await call_next(context)
        name = (context.params or {}).get("name")
        if not isinstance(name, str) or (
            name not in _NATIVE_TOOLS and not (name == _DRC_TOOL and self._validation is not None)
        ):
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
        name = (context.params or {}).get("name")
        validation = self._validation
        if validation is not None:
            if name == _DRC_TOOL:
                denied = validation.prepare_drc()
                if denied is not None:
                    return denied
            elif isinstance(name, str):
                validation.begin(name)
        result = await call_next(context)
        try:
            self._verify()
        except Exception:  # noqa: BLE001 - never report success after identity loss
            self._invalid = True
            return _denied("Native PCB mutation outcome uncertain; session invalidated")
        if validation is not None and isinstance(name, str):
            if name == _DRC_TOOL:
                return validation.finish_drc(result)
            validation.finish(name, result)
        return result


def _completed_saved_state(
    name: str, saved: bool, clean: bool, fresh_drc: bool
) -> tuple[bool, bool, bool]:
    if name == _DRC_TOOL:
        if not (saved and clean):
            raise ValueError("DRC completed without verified save")
        return saved, clean, True
    if name == "pcb_save":
        return True, True, fresh_drc
    if name == "pcb_revert":
        return saved, saved, fresh_drc
    return saved, clean, fresh_drc


def _iter_saved_events(content: bytes, allowed: frozenset[str]) -> Iterator[ReferenceAgentLogEvent]:
    for line in content.splitlines():
        event = ReferenceAgentLogEvent.model_validate_json(line)
        if event.name not in allowed:
            raise ValueError("unexpected experimental tool")
        yield event


def _verify_final_saved_state(
    events: Iterator[ReferenceAgentLogEvent], retained_drc: bool
) -> tuple[tuple[str, str], ...]:
    saved = clean = fresh_drc = False
    observed: list[tuple[str, str]] = []
    for event in events:
        if event.event_type == "tool_call":
            clean = clean and event.name in _READ_TOOLS
            fresh_drc = fresh_drc and event.name in _READ_TOOLS and event.name != _DRC_TOOL
        elif event.event_type == "tool_result":
            observed.append((event.name, event.status))
            if event.status == "completed":
                saved, clean, fresh_drc = _completed_saved_state(
                    event.name, saved, clean, fresh_drc
                )
    if not saved or not clean:
        raise ValueError("retained evidence requires explicit save and no later unsaved mutation")
    if fresh_drc != retained_drc:
        raise ValueError("DRC proof does not match final trace state")
    return tuple(observed)


def _verify_saved_trace(
    content: bytes,
    *,
    allow_drc: bool = False,
    retained_drc: bool = False,
    expected_results: tuple[tuple[str, str], ...] | None = None,
) -> tuple[int, int]:
    """Reuse paired-event verification, additionally requiring explicit saved state."""
    if len(content) > 8 * 1024 * 1024 or not content.endswith(b"\n"):
        raise ValueError("invalid experimental trace size or termination")
    calls, failures = _verify_events(
        content, attempt_id=_TRACE_ID, phase=ReferenceAgentPhase.for_name("pcb")
    )
    allowed = _NATIVE_TOOLS | {_DRC_TOOL} if allow_drc else _NATIVE_TOOLS
    observed = _verify_final_saved_state(_iter_saved_events(content, allowed), retained_drc)
    if expected_results is not None and observed != expected_results:
        raise ValueError("trace does not match fixed exchange")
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


def _retain_drc(
    output: Path, scratch: Path, saved_project: PinnedProject | None, drc: object
) -> None:
    if (
        saved_project is None
        or not isinstance(drc, dict)
        or set(drc) != {"project_digest", "report_sha256"}
        or drc["project_digest"] != saved_project.digest
    ):
        raise ValueError("DRC proof does not match retained project")
    report = scratch / "project/validation" / _DRC_NAME
    if report.parent.resolve(strict=True) != report.parent:
        raise ValueError(_REDIRECTED_VALIDATION)
    require_safe_export_file(report)
    if not report.is_file() or report.stat().st_size > _MAX_DRC_BYTES:
        raise ValueError("invalid retained DRC report")
    data = report.read_bytes()
    if len(data) > _MAX_DRC_BYTES or hashlib.sha256(data).hexdigest() != drc["report_sha256"]:
        raise ValueError("retained DRC report digest mismatch")
    with (output / _DRC_NAME).open("xb") as stream:
        (output / _DRC_NAME).chmod(0o600)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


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
    digest = launcher._digest(board)
    native_proof = json.loads(proof.read_text(encoding="utf-8"))
    if not isinstance(native_proof, dict) or native_proof.get("saved_board_sha256") != digest:
        raise ValueError("native readback digest mismatch")
    calls, failures = _verify_saved_trace(
        content, allow_drc=project is not None, retained_drc="saved_drc" in native_proof
    )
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
        if "saved_drc" in native_proof:
            drc = native_proof["saved_drc"]
            _retain_drc(output, scratch, saved_project, drc)
            manifest["saved_drc"] = drc
        with (output / _MANIFEST_NAME).open("x", encoding="utf-8") as stream:
            (output / _MANIFEST_NAME).chmod(0o600)
            json.dump(manifest, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        return output
    except BaseException:
        shutil.rmtree(output)
        raise


def _session_root_identity(root: Path, temp_root: Path, *, empty: bool) -> tuple[int, int]:
    """Require a fresh owner-private session directory outside the native mount."""
    if (
        root.parent != temp_root
        or not root.name.startswith("kicad-reference-session-")
        or root.resolve(strict=True) != root
    ):
        raise ValueError("invalid session evidence root")
    info = root.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o700
        or (empty and any(root.iterdir()))
    ):
        raise ValueError("session evidence root must be private and fresh")
    return info.st_dev, info.st_ino


def _checked_retained_file(fd: int, name: str, limit: int, digest: object) -> bytes:
    data = _read_project_file(fd, name, limit)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("retained evidence digest mismatch")
    return data


def _verify_retained_trace(
    fd: int,
    manifest: dict[str, Any],
    retained_drc: bool,
    expected_results: tuple[tuple[str, str], ...] | None,
) -> None:
    content = _checked_retained_file(fd, _TRACE_NAME, 8 * 1024 * 1024, manifest.get("trace_sha256"))
    counts = _verify_saved_trace(
        content, allow_drc=True, retained_drc=retained_drc, expected_results=expected_results
    )
    if counts != (manifest.get("tool_calls"), manifest.get("failed_calls")):
        raise ValueError("retained trace counts mismatch")


def _read_retained_evidence(
    output: Path,
    expected_drc: dict[str, str] | None,
    expected_results: tuple[tuple[str, str], ...] | None = None,
) -> dict[str, Any]:
    if output.resolve(strict=True) != output:
        raise ValueError("redirected evidence package")
    fd = os.open(output, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("non-private evidence package")
        names = {_MANIFEST_NAME, "project", _HANDOFF_NAME, _TRACE_NAME}
        if expected_drc is not None:
            names.add(_DRC_NAME)
        if set(os.listdir(fd)) != names:
            raise ValueError("unexpected evidence inventory")
        manifest = json.loads(
            _read_project_file(fd, _MANIFEST_NAME, 128 * 1024),
            object_pairs_hook=_unique_json_object,
        )
        if not isinstance(manifest, dict):
            raise ValueError("invalid evidence manifest")
        _verify_retained_trace(fd, manifest, expected_drc is not None, expected_results)
        _checked_retained_file(
            fd, _HANDOFF_NAME, 16 * 1024 * 1024, manifest.get("initial_handoff_sha256")
        )
        if expected_drc is not None:
            report = _read_project_file(fd, _DRC_NAME, _MAX_DRC_BYTES)
            if hashlib.sha256(report).hexdigest() != expected_drc.get("report_sha256"):
                raise ValueError("retained DRC digest mismatch")
        if set(os.listdir(fd)) != names:
            raise ValueError("evidence inventory changed")
        return manifest
    finally:
        os.close(fd)


def verify_session_evidence(
    root: Path,
    temp_root: Path,
    identity: tuple[int, int],
    revision: str,
    source: PinnedProject,
    expected_drc: dict[str, str] | None,
    *,
    expected_results: tuple[tuple[str, str], ...] | None = None,
) -> Path:
    """Verify a session-local package only after the controller accepted shutdown.

    No model or task success is inferred. The caller must provide the original
    root identity and the actual last DRC proof (or None when no proof exists).
    """
    if _session_root_identity(root, temp_root, empty=False) != identity:
        raise ValueError("session evidence root replaced")
    entries = list(root.iterdir())
    if len(entries) != 1 or not entries[0].name.startswith("kicad-reference-evidence-"):
        raise ValueError("session requires exactly one evidence package")
    output = entries[0]
    manifest = _read_retained_evidence(output, expected_drc, expected_results)
    saved = read_project_snapshot(output / "project")
    if verify_staged_sources(output / "project", source, allow_native_normalization=True) != saved:
        raise ValueError("retained project changed")
    expected = {
        "schema_version": "native-pcb-fixture-evidence.v1",
        "source_revision": revision,
        "input_board_sha256": dict(source.manifest)[source.board_name],
        "input_project_digest": source.digest,
        "input_project_files": dict(source.manifest),
        "saved_board_sha256": dict(saved.manifest)[source.board_name],
        "saved_board_relative_path": (Path("project") / saved.board_name).as_posix(),
        "retained_project_digest": saved.digest,
        "retained_project_files": dict(saved.manifest),
    }
    if any(manifest.get(key) != value for key, value in expected.items()):
        raise ValueError("session evidence identity mismatch")
    if any(
        manifest.get(key) is not False
        for key in (
            "saved_board_only",
            "approved_for_editing",
            "attempt_reserved",
            "executes_agent",
            "counts_as_task_success",
        )
    ):
        raise ValueError("unexpected evidence authority")
    if expected_drc is None:
        if "saved_drc" in manifest:
            raise ValueError("unexpected saved DRC proof")
    elif (
        manifest.get("saved_drc") != expected_drc
        or expected_drc.get("project_digest") != saved.digest
    ):
        raise ValueError("session DRC proof mismatch")
    if (
        _session_root_identity(root, temp_root, empty=False) != identity
        or list(root.iterdir()) != entries
    ):
        raise ValueError("session evidence changed")
    return output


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
        or cfg.project_file != board.with_suffix(_PRO_SUFFIX)
        or str(cfg.kicad_socket_path) != f"ipc://{endpoint}"
        or os.environ.get("KICAD_API_SOCKET") != f"ipc://{endpoint}"
    ):
        raise NativeWriteError("private PCB configuration changed")
    _verify_socket(endpoint, editor_pid, identity, board=board)
    from kicad_mcp.pcb.live_edit_runtime import get_live_edit_service

    if get_live_edit_service().status_payload()["recovery_required"] is True:
        raise NativeWriteError("native transaction recovery required")


def _write_saved_board_proof(board: Path, validation: SavedDrcValidation | None) -> int:
    from scripts.reference_native_pcb_handoff import _native_board_graph

    before = launcher._digest(board)
    _native_board_graph(board)
    if launcher._digest(board) != before:
        return 2
    with Path("/work/runtime/saved-board-proof.json").open("x", encoding="utf-8") as proof:
        payload: dict[str, object] = {"saved_board_sha256": before}
        if validation is not None and validation.proof is not None:
            if not validation.ready():
                return 2
            payload["saved_drc"] = validation.proof
        json.dump(payload, proof)
    return 0


def _serve(
    endpoint: Path,
    editor_pid: int,
    *,
    board: Path = _BOARD,
    retain_evidence: bool = False,
    project: PinnedProject | None = None,
) -> int:
    from kicad_mcp.config import get_config, reset_config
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
                "KICAD_MCP_PROJECT_FILE": str(board.with_suffix(_PRO_SUFFIX)),
                "KICAD_MCP_PCB_FILE": str(board),
                "KICAD_MCP_WORKSPACE_ROOT": str(board.parent),
                "KICAD_MCP_KICAD_CLI": "/usr/bin/kicad-cli",
                "KICAD_MCP_IPC_CONNECTION_TIMEOUT": "2",
                "KICAD_MCP_TELEMETRY_ENABLED": "false",
            }
        )
        validation = None
        allowed = _NATIVE_TOOLS
        if project is not None and retain_evidence:
            report_dir = board.parent / "validation"
            report_dir.mkdir(mode=0o700)
            os.environ["KICAD_MCP_OUTPUT_DIR"] = str(report_dir)
            os.environ["KICAD_MCP_SCH_FILE"] = str(board.with_suffix(".kicad_sch"))

            def capture_project() -> PinnedProject:
                return verify_staged_sources(board.parent, project, allow_native_normalization=True)

            validation = SavedDrcValidation(
                capture=lambda: capture_project().digest,
                rule_check=lambda: _check_snapshot_rules(capture_project(), Path("/work/runtime")),
                state=lambda: get_live_edit_service().status_payload()["state"],
                report=report_dir / _DRC_NAME,
            )
            allowed = allowed | {_DRC_TOOL}

        reset_config()
        reset_connection()
        identity = _socket_identity(endpoint)
        _verify_session(endpoint, editor_pid, identity, board=board)
        server = build_reference_ops_server(phase_name="pcb")
        if server.execution_tool_names is None or not allowed.issubset(server.execution_tool_names):
            raise NativeWriteError("native tool boundary unavailable")
        server.allowed_tool_names = set(allowed)
        server.execution_tool_names = set(allowed)
        trace = (
            ReferenceOpsTrace(path=Path("/work/runtime") / _TRACE_NAME, attempt_id=_TRACE_ID)
            if retain_evidence
            else None
        )

        def verify() -> None:
            _verify_session(endpoint, editor_pid, identity, board=board)
            if validation is not None and (
                get_config().output_dir != validation.report.parent
                or get_config().sch_file != board.with_suffix(".kicad_sch")
            ):
                raise NativeWriteError("private validation configuration changed")

        guard = PrivatePcbDispatch(
            verify=verify,
            trace=ReviewedOpsTraceMiddleware(trace) if trace is not None else None,
            validation=validation,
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
                return _write_saved_board_proof(board, validation)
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
                    project=project,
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


def _publish_fixture_evidence(
    scratch: Path,
    temp_root: Path,
    revision: str,
    original: str,
    project: PinnedProject | None,
    evidence_root: Path | None,
    evidence_identity: tuple[int, int] | None,
) -> int:
    if evidence_root is not None and (
        _session_root_identity(evidence_root, temp_root, empty=True) != evidence_identity
    ):
        return 2
    input_digest = dict(project.manifest)[project.board_name] if project else original
    output = _retain_saved_evidence(
        scratch, evidence_root or temp_root, revision, input_digest, project=project
    )
    print(f"Experimental saved evidence: {output}", file=sys.stderr)
    return 0


def serve_fixture(
    root: Path,
    revision: str,
    *,
    retain_evidence: bool = False,
    project_dir: Path | None = None,
    project_digest: str | None = None,
    evidence_root: Path | None = None,
) -> int:
    try:
        root, runtime, fixture = launcher._reviewed_inputs(root, revision)
    except launcher.NativePreflightError:
        return 2
    original = launcher._digest(fixture)
    temp_root = launcher._system_temp_root()
    if not _valid_fixture_input(project_dir, project_digest, temp_root, retain_evidence):
        return 2
    evidence_identity = None
    if evidence_root is not None:
        if project_dir is None or evidence_root == project_dir:
            return 2
        evidence_identity = _session_root_identity(evidence_root, temp_root, empty=True)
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
            return _publish_fixture_evidence(
                scratch, temp_root, revision, original, project, evidence_root, evidence_identity
            )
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
        parser.add_argument("--session-evidence-root", type=Path)
        args = parser.parse_args()
        with _termination_guard():
            return serve_fixture(
                Path(__file__).resolve().parents[1],
                args.approved_source_revision,
                retain_evidence=args.retain_evidence,
                project_dir=args.fixture_project_dir,
                project_digest=args.approved_project_digest,
                evidence_root=args.session_evidence_root,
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
