"""Bounded, generic MCP execution on the owner's existing signed Connector.

No Cloud caller can pick filesystem paths, operating profiles, arbitrary
subprocess commands, or bypass native owner write consent. The current local
MCP server remains the single source of real tool behavior.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mcp.client.session import ClientSession

from kicad_mcp import capabilities
from kicad_mcp.cloud_generic_mcp_bridge import (
    LONG_READ_MCP_TOOLS,
    GenericMcpResultTooLargeError,
    GenericProjectMcpBridge,
    arguments_are_safe,
    native_group_reconciled_result,
    native_group_recovery_result,
    refusal_result,
    remote_tool_mode,
)
from kicad_mcp.cloud_generic_mcp_proof import verify_generic_mcp_write_ticket
from kicad_mcp.cloud_outbound_handshake import HandshakeReceipt
from kicad_mcp.cloud_pcb_group_recovery import PcbGroupRecoveryError, PcbGroupRecoveryFence
from kicad_mcp.cloud_pcb_instance import NativePcbInstance, probe_native_pcb_instance
from kicad_mcp.cloud_readonly_boundary import OperatorProject, VerifiedLocalBinding
from kicad_mcp.operating_modes import OperatingMode
from kicad_mcp.project.stdio_worker import project_stdio_worker

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", re.I)
_NAME = re.compile(r"[a-z][a-z0-9_]{0,127}", re.ASCII)
_DENIED = "mcp_bridge_request_denied"
_PAGE_SIZE = 8
_MAX_RESULT_BYTES = 60_000
_MCP_RESULT_KIND = "connector.mcp_result"
# The Cloud overall request deadline is 75s. Leave room for worker shutdown,
# signed WebSocket delivery and ACK even when a cold local read stalls.
_READ_ONLY_MCP_CALL_BUDGET_SECONDS = 65.0
# PCB Editor diagnostics must remain usable while GUI IPC is starting or stalled.
# Keep this separate from the longer, full-fidelity DRC/ERC read budget.
_IPC_READINESS_BUDGET_SECONDS = 20.0
_BUDGETED_READ_TOOLS = LONG_READ_MCP_TOOLS | {"kicad_get_server_info"}


class GenericMcpTransportError(ValueError):
    """Invalid, unauthenticated, stale or unauthorized generic Cloud MCP."""


class _BoardNotOpenError(GenericMcpTransportError):
    """The PCB Editor does not show the owner's board, so nothing was dispatched."""


# These tools rewrite the saved board file. They refuse by themselves while any
# board is open or locked, so they must not also require an open board.
_BOARD_FILE_WRITERS = frozenset(
    {
        "pcb_sync_from_schematic",
        "pcb_add_copper_file",
        "pcb_add_fiducial_marks",
        "pcb_add_mounting_holes",
        "pcb_align_footprints",
        "pcb_auto_place_by_schematic",
        "pcb_group_by_function",
        "pcb_place_decoupling_caps",
        "pcb_place_footprints_file",
        "pcb_set_board_outline_file",
        "pcb_set_stackup",
    }
)


# These never change the board: they calculate, check the saved file, or leave a
# report, an export, a rule file or a note beside it. They need edit access but
# no open board.
_NO_OPEN_BOARD_NEEDED = frozenset(
    {
        "pcb_add_test_point",
        "pcb_auto_place_force_directed",
        "pcb_bga_fanout",
        "pcb_critique_placement",
        "pcb_export_3d_pdf",
        "pcb_export_stats",
        "pcb_quality_gate",
        "pcb_route_corner_style_gate",
        "pcb_score_placement",
        "pcb_set_design_rules",
        "pcb_stackup_consistency_gate",
    }
)


def _edits_live_board(name: str) -> bool:
    """Whether a write changes whatever board the PCB Editor shows."""
    if name in _NO_OPEN_BOARD_NEEDED:
        return False
    record = capabilities.get(name)
    return name.startswith("pcb_") or (
        record is not None and record.runtime is capabilities.RuntimeRequirement.KICAD_IPC
    )


def _response_size(response: dict[str, object]) -> int:
    return len(json.dumps(response, ensure_ascii=False).encode("utf8"))


def _matching_structured_reply(result: dict[str, object]) -> dict[str, object] | None:
    """Return verified duplicate structured data, never guess at text contents."""
    structured = result.get("structuredContent")
    contents = result.get("content")
    if not isinstance(structured, dict) or not isinstance(contents, list) or len(contents) != 1:
        return None
    text_item = contents[0]
    if (
        not isinstance(text_item, dict)
        or set(text_item) != {"type", "text"}
        or text_item.get("type") != "text"
        or not isinstance(text_item.get("text"), str)
    ):
        return None
    try:
        return structured if json.loads(text_item["text"]) == structured else None
    except (TypeError, ValueError):
        return None


def _deduplicate_mcp_text(
    response: dict[str, object], result: dict[str, object]
) -> dict[str, object] | None:
    """Replace only redundant JSON text; keep the original structured result intact."""
    structured = _matching_structured_reply(result)
    if structured is None:
        return None
    summary = structured.get("summary")
    fallback = (
        summary
        if isinstance(summary, str) and 0 < len(summary) <= 2048
        else "Full findings are available in structuredContent."
    )
    readable = structured.get("text")
    displays = (readable, fallback) if isinstance(readable, str) and readable else (fallback,)
    for display in displays:
        candidate = {
            **response,
            "result": {**result, "content": [{"type": "text", "text": display}]},
        }
        if _response_size(candidate) <= _MAX_RESULT_BYTES:
            return candidate
    return None


def _fit_cloud_mcp_response(
    response: dict[str, object], *, write_approved: bool = False
) -> dict[str, object]:
    """Fit duplicate MCP text/structured renders inside the existing signed frame cap.

    The local MCP response can contain the same full DRC findings twice, as
    JSON text and structured data. Only a proven duplicate may be shortened.
    """
    if _response_size(response) <= _MAX_RESULT_BYTES:
        return response
    result = response.get("result")
    if response.get("method") != "call" or not isinstance(result, dict):
        raise GenericMcpTransportError("mcp_bridge_result_too_large")
    without_pictures = _replace_pictures(result)
    if without_pictures is not None:
        result = without_pictures
        response = {**response, "result": result}
        if _response_size(response) <= _MAX_RESULT_BYTES:
            return response
    reduced = _deduplicate_mcp_text(response, result)
    if reduced is not None:
        return reduced
    # An explicit, bounded failure keeps the session usable and exposes no
    # unique private data.
    return {**response, "result": _too_large_result(write_approved=write_approved)}


def _replace_pictures(result: dict[str, object]) -> dict[str, object] | None:
    """Swap the pictures in an answer for a note; None when it holds none."""
    contents = result.get("content")
    if not isinstance(contents, list):
        return None
    kept = [
        item for item in contents if not (isinstance(item, dict) and item.get("type") == "image")
    ]
    if len(kept) == len(contents):
        return None
    note = {
        "type": "text",
        "text": "The picture is too large to send. It is saved on the user's computer.",
    }
    return {**result, "content": [*kept, note]}


def _too_large_result(*, write_approved: bool) -> dict[str, object]:
    if write_approved:
        # The edit may well have worked: never imply that repeating it is safe.
        failure = refusal_result(
            "result_too_large",
            "mcp_bridge_result_too_large: The tool ran, but its answer is too large to "
            "send. Do not run it again. Read the project to see what changed.",
        )
        structured = failure["structuredContent"]
        if isinstance(structured, dict):
            structured.update({"outcomeUnknown": True, "retrySafe": False})
        return failure
    return {
        "content": [
            {
                "type": "text",
                "text": (
                    "mcp_bridge_result_too_large: The local tool produced more data "
                    "than this bounded Cloud connection can return. "
                    "Use a narrower read-only report or inspect the local result."
                ),
            }
        ],
        "isError": True,
        "resultType": "complete",
    }


def _call_reply(
    frame: dict[str, Any], project: OperatorProject, result: dict[str, object]
) -> dict[str, object]:
    return {
        "kind": _MCP_RESULT_KIND,
        "version": 1,
        "requestId": frame["requestId"],
        "projectId": project.project_id,
        "method": "call",
        "ok": True,
        "result": result,
    }


def _board_not_open_reply(frame: dict[str, Any], project: OperatorProject) -> dict[str, object]:
    """A closed board is an answer for the agent, not a lost device session."""
    return _call_reply(
        frame,
        project,
        refusal_result(
            "board_not_open",
            "No edit was made. This tool works on the board that is open in KiCad. "
            "Open this project's board in the KiCad PCB Editor with the KiCad API "
            "enabled, then try again.",
        ),
    )


def _unsafe_arguments_reply(frame: dict[str, Any], project: OperatorProject) -> dict[str, object]:
    """A refused value is an answer for the agent; no worker was started."""
    return _call_reply(
        frame,
        project,
        refusal_result(
            "argument_not_allowed",
            "Nothing ran. One of the values is not allowed over Cloud: a full file path, "
            "a path that leaves the project, or a value that is too long. Use names "
            "inside the project instead.",
        ),
    )


def _read_timeout_reply(frame: dict[str, Any], project: OperatorProject) -> dict[str, object]:
    """A signed, bounded tool failure: a slow read is not a lost device pairing."""
    return {
        "kind": _MCP_RESULT_KIND,
        "version": 1,
        "requestId": frame["requestId"],
        "projectId": project.project_id,
        "method": "call",
        "ok": True,
        "result": {
            "isError": True,
            "content": [
                {
                    "type": "text",
                    "text": (
                        "Local KiCad diagnostic timed out before its full result was available. "
                        "This does not establish that the device needs to re-pair. "
                        "Check that the selected project and local KiCad CLI are responsive, "
                        "then retry this read-only check."
                    ),
                }
            ],
            "structuredContent": {
                "success": False,
                "reason": "local_mcp_read_timeout",
            },
        },
    }


def _validated_owner_stem(value: object) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 180
        or value in {".", ".."}
        or value.endswith(".")
        or any(char in value for char in ("/", "\\", ":", "\x00"))
    ):
        raise GenericMcpTransportError(_DENIED)
    return value


def _owner_file(root: Path, stem: str, suffix: str, resolved: Path) -> Path | None:
    """Return the project's own file; siblings are never selected.

    Sub-sheets and KiCad autosaves may sit beside a schematic or board, but a
    second project file makes the folder ambiguous.
    """
    files = list(root.glob("*" + suffix))
    if not files:
        return None
    selected = root / (stem + suffix)
    if (
        selected not in files
        or (suffix == _PROJECT_SUFFIX and len(files) != 1)
        or any(path.is_symlink() for path in files)
    ):
        raise GenericMcpTransportError(_DENIED)
    if selected.resolve(strict=True).parent != resolved:
        raise GenericMcpTransportError(_DENIED)
    return selected


_PROJECT_SUFFIX = ".kicad_pro"


def _owner_project_files(project: OperatorProject) -> dict[str, str]:
    """Pin the exactly selected local KiCad project, never Cloud-provided paths."""
    if not isinstance(project, OperatorProject):
        raise GenericMcpTransportError(_DENIED)
    root = project.directory
    stem = _validated_owner_stem(project.filename_stem)
    if not isinstance(root, Path) or not root.is_absolute():
        raise GenericMcpTransportError(_DENIED)
    try:
        resolved = root.resolve(strict=True)
        if not root.is_dir() or root.is_symlink():
            raise GenericMcpTransportError(_DENIED)
        if _owner_file(root, stem, _PROJECT_SUFFIX, resolved) is None:
            raise GenericMcpTransportError(_DENIED)
        selected = {"project_dir": str(resolved)}
        for suffix, field in ((".kicad_pcb", "pcb_file"), (".kicad_sch", "sch_file")):
            chosen = _owner_file(root, stem, suffix, resolved)
            if chosen is not None:
                selected[field] = chosen.name
        if len(selected) == 1:
            raise GenericMcpTransportError(_DENIED)
        return selected
    except (OSError, TypeError, ValueError) as exc:
        raise GenericMcpTransportError(_DENIED) from exc


def _require_owner_live_pcb(project: OperatorProject) -> None:
    """Re-use the canonical native KiCad GUI-to-owner-project identity guard.

    A locally activated project directory does not imply that the separately
    running PCB Editor is displaying that same board. For mutating pcb_* tools,
    refuse if native IPC is unavailable or is bound to another board.
    """
    try:
        from kicad_mcp.cloud_write_native_ipc import _require_approved_live_board
        from kicad_mcp.connection import get_board

        _require_approved_live_board(get_board(), project)
    except Exception as exc:
        raise _BoardNotOpenError(_DENIED) from exc


_BASE_FIELDS = frozenset({"kind", "version", "requestId", "projectId", "method"})
_CATALOG_FIELDS = _BASE_FIELDS | {"offset"}
_CALL_FIELDS = _BASE_FIELDS | {"toolName", "argumentsJson"}


def _validate_mcp_frame(frame: dict[str, Any]) -> None:
    if (
        not isinstance(frame, dict)
        or frame.get("kind") != "connector.mcp_request"
        or type(frame.get("version")) is not int
        or frame.get("version") != 1
        or not isinstance(frame.get("requestId"), str)
        or _UUID.fullmatch(frame["requestId"]) is None
        or not isinstance(frame.get("projectId"), str)
        or _UUID.fullmatch(frame["projectId"]) is None
    ):
        raise GenericMcpTransportError(_DENIED)
    if frame.get("method") == "catalog":
        _validate_catalog_frame(frame)
    elif frame.get("method") == "call":
        _validate_call_frame(frame)
    else:
        raise GenericMcpTransportError(_DENIED)


def _validate_catalog_frame(frame: dict[str, Any]) -> None:
    tool = frame.get("toolName")
    if (
        set(frame) not in (_CATALOG_FIELDS, _CATALOG_FIELDS | {"toolName"})
        or type(frame.get("offset")) is not int
        or not 0 <= frame["offset"] <= 512
        or ("toolName" in frame and (not isinstance(tool, str) or _NAME.fullmatch(tool) is None))
    ):
        raise GenericMcpTransportError(_DENIED)


def _validate_call_frame(frame: dict[str, Any]) -> None:
    tool = frame.get("toolName")
    args = frame.get("argumentsJson")
    if (
        set(frame) not in (_CALL_FIELDS, _CALL_FIELDS | {"proof"})
        or not isinstance(tool, str)
        or _NAME.fullmatch(tool) is None
        or not isinstance(args, str)
        or len(args.encode("utf8")) > 32_768
    ):
        raise GenericMcpTransportError(_DENIED)


@dataclass(frozen=True, slots=True)
class _ApprovedCall:
    name: str
    arguments: Any
    write_approved: bool
    deadline: int | None


class GenericProjectMcpService:
    def __init__(
        self,
        *,
        receipt: HandshakeReceipt,
        local_project: Callable[[str], OperatorProject | None],
        current_authorization: Callable[[], bool],
        allow_native_write: bool = False,
        consume_once: Callable[[str, str], bool] | None = None,
        recovery_fence: PcbGroupRecoveryFence | None = None,
    ) -> None:
        if (
            not isinstance(receipt, HandshakeReceipt)
            or not callable(local_project)
            or not callable(current_authorization)
            or type(allow_native_write) is not bool
            or (allow_native_write and not callable(consume_once))
        ):
            raise GenericMcpTransportError(_DENIED)
        self.receipt = receipt
        self.local_project = local_project
        self.authorized = current_authorization
        self.allow_write = allow_native_write
        self.consume_once = consume_once
        self.recovery_fence = recovery_fence

    def _current_project(self, project_id: str) -> OperatorProject:
        if self.authorized() is not True:
            raise GenericMcpTransportError(_DENIED)
        project = self.local_project(project_id)
        if not isinstance(project, OperatorProject) or project.device_id != self.receipt.device_id:
            raise GenericMcpTransportError(_DENIED)
        return project

    def _same_project(self, project: OperatorProject) -> bool:
        try:
            return self._current_project(project.project_id) == project
        except (OSError, ValueError, TypeError):
            return False

    def _verify_write(
        self, frame: dict[str, Any], project: OperatorProject, binding: VerifiedLocalBinding
    ) -> int:
        proof = frame.get("proof")
        if not isinstance(proof, dict):
            raise GenericMcpTransportError(_DENIED)
        consumer = self.consume_once
        if consumer is None:
            raise GenericMcpTransportError(_DENIED)
        proof_bytes = json.dumps(proof, separators=(",", ":"), ensure_ascii=False).encode("utf8")
        details = verify_generic_mcp_write_ticket(
            proof_bytes,
            arguments_json=frame["argumentsJson"],
            verified=binding,
            operator_project=project,
            now_unix_ms=time.time_ns() // 1_000_000,
            consume_once=consumer,
        )
        if details["requestId"] != frame["requestId"] or details["toolName"] != frame["toolName"]:
            raise GenericMcpTransportError(_DENIED)
        deadline = details["deadlineUnixMs"]
        if type(deadline) is not int:
            raise GenericMcpTransportError(_DENIED)
        return deadline

    def _prepare_call(
        self, frame: dict[str, Any], project: OperatorProject, binding: VerifiedLocalBinding
    ) -> _ApprovedCall:
        name = frame["toolName"]
        required = remote_tool_mode(name)
        if required not in (OperatingMode.READONLY, OperatingMode.WRITE):
            raise GenericMcpTransportError(_DENIED)
        if required == OperatingMode.WRITE and not self.allow_write:
            raise GenericMcpTransportError(_DENIED)
        deadline = None
        if required == OperatingMode.WRITE:
            deadline = self._verify_write(frame, project, binding)
        elif "proof" in frame:
            raise GenericMcpTransportError(_DENIED)
        try:
            arguments = json.loads(frame["argumentsJson"])
        except (ValueError, TypeError) as exc:
            raise GenericMcpTransportError(_DENIED) from exc
        return _ApprovedCall(
            name=name,
            arguments=arguments,
            write_approved=required == OperatingMode.WRITE,
            deadline=deadline,
        )

    @staticmethod
    async def _activate_owner_worker(worker: ClientSession, selection: dict[str, str]) -> None:
        activated = await worker.call_tool("kicad_set_project", arguments=selection)
        if getattr(activated, "isError", False) is True:
            raise GenericMcpTransportError("mcp_owner_project_activation_failed")
        if any(
            getattr(item, "type", None) == "text"
            and str(getattr(item, "text", "")).startswith(
                ("E_PROJECT_", "Project directory does not exist")
            )
            for item in getattr(activated, "content", [])
        ):
            raise GenericMcpTransportError("mcp_owner_project_activation_failed")

    @staticmethod
    async def _verify_owner_worker(
        worker: ClientSession, project: OperatorProject, selection: dict[str, str]
    ) -> None:
        """Attest the fresh native worker's exact startup configuration without resetting IPC."""
        result = await worker.call_tool("kicad_get_project_info", arguments={})
        if result.is_error:
            raise GenericMcpTransportError("mcp_owner_project_activation_failed")
        root = Path(selection["project_dir"])
        expected = {
            "Project directory": str(root),
            "Project file": str(root / (project.filename_stem + _PROJECT_SUFFIX)),
            "PCB file": str(root / selection["pcb_file"]),
            "Schematic file": str(root / selection["sch_file"])
            if "sch_file" in selection
            else "(not set)",
            "Output directory": str(root / "output"),
        }
        lines = [
            line
            for item in result.content
            if item.type == "text"
            for line in item.text.splitlines()
        ]
        for label, value in expected.items():
            prefix = f"- {label}: "
            if [line[len(prefix) :] for line in lines if line.startswith(prefix)] != [value]:
                raise GenericMcpTransportError("mcp_owner_project_activation_failed")
        if _owner_project_files(project) != selection:
            raise GenericMcpTransportError("mcp_owner_project_activation_failed")

    async def _worker_result(
        self,
        frame: dict[str, Any],
        project: OperatorProject,
        bridge: GenericProjectMcpBridge,
        call: _ApprovedCall | None,
        native_instance: NativePcbInstance | None = None,
    ) -> dict[str, object]:
        selection = _owner_project_files(project)
        mode = "write" if self.allow_write else "readonly"
        options: dict[str, Any] = {
            "profile": "expert",
            "operating_mode": mode,
            # Read access must not leave report files in the owner's project.
            "keep_project_untouched": call is None or not call.write_approved,
        }
        if native_instance is not None:
            options["native_instance"] = native_instance
            options["owner_project_file"] = Path(selection["project_dir"]) / (
                project.filename_stem + _PROJECT_SUFFIX
            )
        async with project_stdio_worker(project.directory, **options) as worker:
            if not self._same_project(project):
                raise GenericMcpTransportError(_DENIED)
            if native_instance is None:
                await self._activate_owner_worker(worker, selection)
            else:
                await self._verify_owner_worker(worker, project, selection)
            if not self._same_project(project):
                raise GenericMcpTransportError(_DENIED)
            if frame["method"] == "catalog":
                catalog = await bridge.list_tools(
                    worker, project_id=project.project_id, session_id=self.receipt.session_id
                )
                lookup = frame.get("toolName")
                if isinstance(lookup, str):
                    catalog = [item for item in catalog if item["name"] == lookup]
                offset = frame["offset"]
                tools = catalog[offset : offset + _PAGE_SIZE]
                next_offset = offset + len(tools)
                return {
                    "kind": _MCP_RESULT_KIND,
                    "version": 1,
                    "requestId": frame["requestId"],
                    "projectId": project.project_id,
                    "method": "catalog",
                    "ok": True,
                    "tools": tools,
                    "nextOffset": next_offset if next_offset < len(catalog) else None,
                }
            if call is None:
                raise GenericMcpTransportError(_DENIED)
            try:
                result = await bridge.call_tool(
                    worker,
                    project_id=project.project_id,
                    session_id=self.receipt.session_id,
                    name=call.name,
                    arguments=call.arguments,
                    write_approved=call.write_approved,
                    not_after_unix_ms=call.deadline,
                )
            except GenericMcpResultTooLargeError:
                result = _too_large_result(write_approved=call.write_approved)
            return _call_reply(frame, project, result)

    async def _bounded_worker_result(
        self,
        frame: dict[str, Any],
        project: OperatorProject,
        bridge: GenericProjectMcpBridge,
        call: _ApprovedCall | None,
        native_instance: NativePcbInstance | None = None,
    ) -> dict[str, object]:
        if call is None or call.write_approved or call.name not in _BUDGETED_READ_TOOLS:
            return await self._worker_result(frame, project, bridge, call, native_instance)
        budget = (
            _IPC_READINESS_BUDGET_SECONDS
            if call.name == "kicad_get_server_info"
            else _READ_ONLY_MCP_CALL_BUDGET_SECONDS
        )
        try:
            async with asyncio.timeout(budget):
                return await self._worker_result(frame, project, bridge, call, native_instance)
        except TimeoutError:
            return _read_timeout_reply(frame, project)

    def _checked_native_fingerprint(self, project: OperatorProject) -> tuple[str, str]:
        if not self._same_project(project):
            raise GenericMcpTransportError(_DENIED)
        instance = probe_native_pcb_instance(project)
        if not self._same_project(project):
            raise GenericMcpTransportError(_DENIED)
        return instance.fingerprint

    def _recovery_reply(
        self, frame: dict[str, Any], project: OperatorProject, call: _ApprovedCall | None
    ) -> dict[str, object] | None:
        fence = self.recovery_fence
        if call is None or fence is None:
            return None
        if call.name != "pcb_get_live_edit_state" and not call.write_approved:
            return None
        try:
            pending = fence.pending(project)
        except PcbGroupRecoveryError:
            pending = True
        if not pending:
            return None
        reconciled = False
        if call.name == "pcb_get_live_edit_state" and call.arguments == {}:
            reconciled = fence.reconcile_restarted_editor(
                project, lambda: self._checked_native_fingerprint(project)
            )
        if not self._same_project(project):
            raise GenericMcpTransportError(_DENIED)
        return {
            "kind": _MCP_RESULT_KIND,
            "version": 1,
            "requestId": frame["requestId"],
            "projectId": project.project_id,
            "method": "call",
            "ok": True,
            "result": (
                native_group_reconciled_result()
                if reconciled
                else native_group_recovery_result(pending=True)
            ),
        }

    def _native_instance_for_call(
        self, project: OperatorProject, call: _ApprovedCall | None
    ) -> NativePcbInstance | None:
        if call is None or not call.write_approved or not _edits_live_board(call.name):
            return None
        if call.name == "pcb_apply_edit_group":
            if self.recovery_fence is None:
                raise GenericMcpTransportError(_DENIED)
            return probe_native_pcb_instance(project)
        if call.name in _BOARD_FILE_WRITERS and not call.arguments.get("allow_open_board"):
            return None
        _require_owner_live_pcb(project)
        # The worker never inherits ambient IPC credentials; bind it to the
        # instance that was just verified against the owner project.
        try:
            return probe_native_pcb_instance(project)
        except Exception as exc:
            raise _BoardNotOpenError(_DENIED) from exc

    async def dispatch(self, frame: dict[str, Any]) -> dict[str, object]:
        _validate_mcp_frame(frame)
        try:
            project = self._current_project(frame["projectId"])
            now = time.time_ns() // 1_000_000
            binding = VerifiedLocalBinding(
                device_id=self.receipt.device_id,
                project_id=project.project_id,
                session_id=self.receipt.session_id,
                operations=frozenset({"mcp_bridge"}),
                session_expires_unix_ms=now + 300_000,
            )
            call = (
                self._prepare_call(frame, project, binding) if frame["method"] == "call" else None
            )
            if (
                call is not None
                and self._same_project(project)
                and not arguments_are_safe(call.name, call.arguments)
            ):
                return _unsafe_arguments_reply(frame, project)
            recovery = self._recovery_reply(frame, project, call)
            if recovery is not None:
                return recovery
            try:
                native_instance = self._native_instance_for_call(project, call)
            except _BoardNotOpenError:
                if not self._same_project(project):
                    raise
                return _board_not_open_reply(frame, project)
            bridge = GenericProjectMcpBridge(
                verified=binding,
                operator_project=project,
                current_authorization=lambda: self._same_project(project),
                allow_native_write=self.allow_write,
                profile="expert",
                recovery_fence=self.recovery_fence,
                native_instance=native_instance,
            )
            response = await self._bounded_worker_result(
                frame, project, bridge, call, native_instance
            )
            if not self._same_project(project):
                raise GenericMcpTransportError(_DENIED)
            response = _fit_cloud_mcp_response(
                response, write_approved=bool(call and call.write_approved)
            )
            if _response_size(response) > _MAX_RESULT_BYTES:
                raise GenericMcpTransportError("mcp_bridge_result_too_large")
            return response
        except GenericMcpTransportError:
            raise
        except Exception as exc:
            raise GenericMcpTransportError(_DENIED) from exc
