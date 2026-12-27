"""Project-bound adapter to the EXISTING local MCP registry, not duplicated tools.

Only authenticated signed Connector sessions may construct this adapter.
Transport authorization and signed write-proof verification are separate.
"""

from __future__ import annotations

import contextlib
import json
import re
import time
from collections.abc import Callable
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import cast

from mcp.client.session import ClientSession
from pydantic import TypeAdapter, ValidationError

from kicad_mcp.cloud_pcb_group_recovery import PcbGroupRecoveryError, PcbGroupRecoveryFence
from kicad_mcp.cloud_pcb_instance import NativePcbInstance
from kicad_mcp.cloud_readonly_boundary import OperatorProject, VerifiedLocalBinding
from kicad_mcp.cloud_result_paths import hide_local_paths
from kicad_mcp.cloud_write_snapshots import (
    SnapshotError,
    begin_snapshot,
    default_snapshot_root,
    finish_snapshot,
)
from kicad_mcp.operating_modes import OperatingMode, tool_required_mode
from kicad_mcp.tools.router import tools_for_profile

_MAX_TOOL_NAME = 128
_MAX_ARGUMENT_BYTES = 32_768
_MAX_RESULT_BYTES = 524_288
_DENIED = "local_mcp_operation_not_authorized"
# The MCP SDK's default local read timeout is shorter than real KiCad DRC/ ERC,
# and the project checks run several of them. Cloud lists the same tools.
# Keep this below the Cloud's 75-second overall deadline, including startup.
LONG_READ_MCP_TOOLS = frozenset(
    {
        "run_drc",
        "run_erc",
        "validate_design",
        "project_quality_gate",
        "project_get_next_action",
        "get_courtyard_violations",
        "get_unconnected_nets",
        "sch_check_power_flags",
    }
)
_LONG_READ_MCP_TIMEOUT_SECONDS = 70.0
_PROJECT_SWITCH_NAMES = frozenset(
    {
        "kicad_set_project",
        "kicad_create_new_project",
        "kicad_init",
        "project_set_project",
        "project_open",
    }
)
# These tools need process affinity which the signed generic worker does not
# provide across frames. The canonical one-call edit group preserves native
# begin/stage/push/drop within one worker and one signed invocation.
_PROCESS_AFFINITY_TOOLS = frozenset({"pcb_begin_commit", "pcb_push_commit", "pcb_drop_commit"})
_UNSAFE_NAME_PARTS = ("manufactur", "mfg_", "jobset_", "signoff", "release_gate")
# A remote edit must only change files the backup covers. Extraction writes any
# file name and the 3D model tools rewrite the shared footprint libraries, so
# they stay local; the others may run, but not with a chosen destination.
_UNBACKED_WRITERS = frozenset(
    {
        "project_extract_embedded_file",
        "lib_set_3d_model_path",
        "lib_bulk_assign_3d_models",
        "lib_remove_3d_model",
    }
)
# These look at or change folders other than the project the owner selected.
_OUTSIDE_PROJECT = frozenset({"vcs_init_git", "kicad_scan_directory", "kicad_list_recent_projects"})
# Checked for reads too: a file name chosen remotely could replace another file.
_DESTINATION_ARGUMENTS = ("output_path", "output_file", "output_name")
# The local server treats these as reads because no design file changes. They
# leave a file in the project, so a remote caller needs permission to edit.
_LEAVES_PROJECT_FILE_PREFIXES = ("export_", "pcb_export_", "variant_export_")
_LEAVES_PROJECT_FILE = frozenset({"pcb_add_test_point"})


# A runaway or hostile caller must not rewrite a project faster than its owner
# can notice. Per project and for the whole process, so reconnecting keeps it.
MAX_WRITES_PER_MINUTE = 60
_WRITE_TIMES: dict[str, list[int]] = {}


def _admit_write(project: str, now_unix_ms: int) -> bool:
    # A time in the future means the clock was set back; it no longer counts.
    recent = [t for t in _WRITE_TIMES.get(project, []) if 0 <= now_unix_ms - t < 60_000]
    admitted = len(recent) < MAX_WRITES_PER_MINUTE
    if admitted:
        recent.append(now_unix_ms)
    _WRITE_TIMES[project] = recent
    return admitted


class _BackupFailedError(Exception):
    """The write was not started because no backup could be taken."""


_PAGED_REPORTS = frozenset({"run_drc", "run_erc"})
_REPORT_PAGE_SIZE = 20


def refusal_result(reason: str, message: str, **details: str) -> dict[str, object]:
    """Tell the agent why nothing was edited, without dropping the session."""
    return {
        "isError": True,
        "content": [{"type": "text", "text": message}],
        "structuredContent": {"success": False, "reason": reason, **details},
    }


def remote_tool_mode(name: str) -> OperatingMode:
    """The mode a remote caller needs: never less than the local server asks for."""
    required = tool_required_mode(name)
    if required == OperatingMode.READONLY and (
        name in _LEAVES_PROJECT_FILE or name.startswith(_LEAVES_PROJECT_FILE_PREFIXES)
    ):
        return OperatingMode.WRITE
    return required


def is_generic_cloud_tool_safe(name: str) -> bool:
    """No cross-project switching, human manufacturing or experimental commands."""
    return (
        isinstance(name, str)
        and name not in _UNBACKED_WRITERS
        and name not in _OUTSIDE_PROJECT
        and name not in _PROJECT_SWITCH_NAMES
        and name not in _PROCESS_AFFINITY_TOOLS
        and not any(part in name for part in _UNSAFE_NAME_PARTS)
        and not name.startswith(("vcs_restore_", "project_import_", "pcb_import_"))
    )


# An absolute path written inside text: after a space, quote or bracket, a home
# folder (also "~user/"), a drive, or at least two segments from a root.
# "VCC / GND", "Rev /A" and KiCad's "~{CS}" overbar do not match.
_EMBEDDED_PATH = re.compile(
    r"""(?:^|[\s"'=(,;<>])(?:~[\w.-]*/|[A-Za-z]:/|/{1,2}[^/\s"']+/[^/\s"'])"""
)
# A later line that KiCad could copy into a netlist and ngspice would run.
_SIMULATOR_COMMAND = re.compile(r"(?i)[\r\n]\s*(?:[*$#;]#|\.control|\.endc)")
# Tools whose text reaches a schematic or symbol, and from there a netlist.
_NETLIST_TOOL_PREFIXES = ("sch_", "sim_", "lib_", "variant_")


def _safe_string_argument(value: str) -> bool:
    if len(value) > 16_384 or "\x00" in value:
        return False
    value = value.strip()
    if value.lower().startswith(("file:", "smb:", "ssh:", "ftp:")):
        return False
    path = value.replace("\\", "/")
    # Never allow device/UNC roots, Windows drive paths or path traversal.
    if re.search(r"(?i)(?:^|\s)[a-z]:", path) or path.startswith(("//", "/")):
        return False
    # Only a leading "~" is expanded to a home folder, whatever the user name
    # looks like; "~{CS}" is KiCad's overbar.
    if path.startswith("~") and not path.startswith("~{") and "/" in path:
        return False
    if _EMBEDDED_PATH.search(path):
        return False
    return ".." not in PurePosixPath(path).parts and ".." not in PureWindowsPath(value).parts


# Only reviewed arguments whose implementation performs a net lookup/filter,
# never a filesystem operation, may carry absolute-looking KiCad net names.
_HIERARCHICAL_NET_ARGUMENTS = {
    "pcb_get_tracks": "filter_net",
    "pcb_add_track": "net_name",
    "pcb_add_track_segment": "net_name",
    "pcb_add_via": "net_name",
    "pcb_add_copper_zone": "net_name",
}
# The same review for a net inside a list of items: tool, list and net argument.
_HIERARCHICAL_NET_ITEMS = {
    ("pcb_add_tracks_bulk", "tracks"): "net",
    ("pcb_add_copper_file", "tracks"): "net_name",
    ("pcb_add_copper_file", "vias"): "net_name",
}


def _safe_hierarchical_net(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) <= 16_384
        and value.startswith("/")
        and value == value.strip()
        and ":" not in value
        and "\\" not in value
        and not any(ord(char) < 32 or ord(char) == 127 for char in value)
        and all(part not in {"", ".", ".."} for part in value[1:].split("/"))
    )


def _safe_net_items(tool_name: str, key: str, value: object) -> bool:
    """Accept hierarchical nets only at their exact reviewed place in each item."""
    net = _HIERARCHICAL_NET_ITEMS.get((tool_name, key))
    if net is None or not isinstance(value, list):
        return False
    for item in cast(list[object], value):
        if not isinstance(item, dict):
            return False
        fields = cast(dict[object, object], item)
        if _safe_hierarchical_net(fields.get(net)):
            fields = {name: field for name, field in fields.items() if name != net}
        if not _safe_arguments(fields, depth=2, tool_name=tool_name):
            return False
    return True


def _safe_edit_group_arguments(value: dict[object, object]) -> bool:
    """Allow only the canonical typed group envelope and its reviewed net lookups."""
    if not set(value).issubset({"operations", "disposition"}):
        return False
    operations = value.get("operations")
    if not isinstance(operations, list) or not 1 <= len(cast(list[object], operations)) <= 16:
        return False
    if value.get("disposition", "commit") not in ("commit", "drop"):
        return False
    for operation in cast(list[object], operations):
        if not isinstance(operation, dict):
            return False
        name = cast(dict[object, object], operation).get("tool_name")
        if not isinstance(name, str) or name not in {
            "pcb_move_footprint",
            "pcb_add_track",
            "pcb_add_via",
            "pcb_delete_items",
        }:
            return False
        if not _safe_arguments(cast(dict[object, object], operation), tool_name=name):
            return False
    return True


def _safe_arguments(value: object, *, depth: int = 0, tool_name: str = "") -> bool:
    """Fail closed on remote paths and unbounded recursion."""
    if depth > 12:
        return False
    if (
        isinstance(value, str)
        and tool_name.startswith(_NETLIST_TOOL_PREFIXES)
        and _SIMULATOR_COMMAND.search(value)
    ):
        return False
    if depth == 0 and tool_name == "pcb_apply_edit_group":
        return isinstance(value, dict) and _safe_edit_group_arguments(
            cast(dict[object, object], value)
        )
    if isinstance(value, dict):
        return all(
            isinstance(key, str)
            and (
                _safe_arguments(item, depth=depth + 1, tool_name=tool_name)
                or (
                    depth == 0
                    and key == _HIERARCHICAL_NET_ARGUMENTS.get(tool_name)
                    and _safe_hierarchical_net(item)
                )
                or (depth == 0 and _safe_net_items(tool_name, key, item))
            )
            for key, item in value.items()
        )
    if isinstance(value, list):
        return all(_safe_arguments(item, depth=depth + 1, tool_name=tool_name) for item in value)
    if isinstance(value, str):
        return _safe_string_argument(value)
    return True


def _redact_private_paths(value: object, project_dir: str, home: str, depth: int = 0) -> object:
    """Do not disclose the Windows account path or local project root to Cloud."""
    if depth > 16:
        raise GenericMcpDeniedError(_DENIED)
    if isinstance(value, list):
        return [_redact_private_paths(v, project_dir, home, depth + 1) for v in value]
    if isinstance(value, dict):
        return {
            str(k): _redact_private_paths(v, project_dir, home, depth + 1) for k, v in value.items()
        }
    if isinstance(value, str):
        return hide_local_paths(value, project_dir, home)
    return value


def _compact_redundant_json_before_redaction(data: dict[str, object]) -> dict[str, object]:
    """Avoid interpreting escaped JSON formatting as local Windows paths.

    Some MCP servers duplicate structured findings in a serialized text item.
    Compare their unmodified values *before* path redaction, then preserve the
    whole structured result and replace only proven-identical redundant text.
    """
    if len(json.dumps(data, ensure_ascii=False).encode("utf8")) <= 60_000:
        return data
    structured = data.get("structuredContent")
    items = data.get("content")
    if not isinstance(structured, dict) or not isinstance(items, list) or len(items) != 1:
        return data
    item = items[0]
    if (
        not isinstance(item, dict)
        or set(item) != {"type", "text"}
        or item.get("type") != "text"
        or not isinstance(item.get("text"), str)
    ):
        return data
    try:
        if json.loads(item["text"]) != structured:
            return data
    except (TypeError, ValueError):
        return data
    human = structured.get("text")
    if not isinstance(human, str) or not human:
        human = structured.get("summary")
    if not isinstance(human, str) or not human:
        human = "Full findings are available in structuredContent."
    return {**data, "content": [{"type": "text", "text": human}]}


def native_group_recovery_result(*, pending: bool) -> dict[str, object]:
    """Report durable recovery, not a new worker's misleading idle state."""
    reason = (
        "native_edit_group_recovery_required" if pending else "project_write_busy_or_unavailable"
    )
    guidance = (
        "A previous native edit group's outcome was not verified. Review your PCB in KiCad; "
        "save or discard your changes using KiCad, then close and reopen this PCB Editor. "
        "Check live edit state before planning a new write."
        if pending
        else (
            "A local write is busy or its safety state cannot be checked. "
            "No new edit was dispatched."
        )
    )
    return {
        "isError": True,
        "content": [{"type": "text", "text": guidance}],
        "structuredContent": {
            "success": False,
            "reason": reason,
            "recovery_required": pending,
            "retrySafe": False,
            "state": "recovery_required" if pending else "unknown",
        },
    }


def native_group_reconciled_result() -> dict[str, object]:
    """New editor proved; previous edit outcome is still unknown."""
    return {
        "isError": False,
        "content": [
            {
                "type": "text",
                "text": (
                    "The selected PCB is open in a new KiCad instance. "
                    "Editing is available again. The earlier outcome remains unknown; "
                    "inspect the current board and plan a fresh edit instead of retrying."
                ),
            }
        ],
        "structuredContent": {
            "success": True,
            "state": "idle",
            "recovery_required": False,
            "reason": "native_editor_reopened",
            "previous_outcome": "unknown",
            "retrySafe": False,
        },
    }


def _validated_group_count(arguments: dict[str, object]) -> int:
    # Validate the same typed operation union that the worker uses before
    # recording an in-flight mutation. Ordinary input mistakes must not
    # leave a recovery marker.
    from kicad_mcp.tools.pcb_edit_group import EditOperations

    try:
        return len(TypeAdapter(EditOperations).validate_python(arguments["operations"]))
    except (KeyError, ValidationError) as exc:
        raise GenericMcpDeniedError("invalid_native_edit_group") from exc


def _verified_group_terminal(result: dict[str, object], *, count: int, disposition: object) -> bool:
    data = result.get("structuredContent")
    if result.get("isError") is True or not isinstance(data, dict):
        return False
    value = cast(dict[str, object], data)
    if value.get("recovery_required") is not False or value.get("saved_to_disk") is not False:
        return False
    outcome, reason, mutations = (
        value.get("outcome"),
        value.get("reason"),
        value.get("mutation_count"),
    )
    if type(mutations) is not int or not 0 <= mutations <= count:
        return False
    if value.get("success") is True:
        expected = "committed" if disposition == "commit" else "dropped"
        return outcome == expected and reason == "verified" and mutations == count
    if value.get("success") is not False:
        return False
    if outcome == "not_started":
        return mutations == 0 and reason in (
            "native_transaction_unavailable",
            "selected_board_required",
        )
    return outcome in ("dropped", "aborted") and reason == "edit_group_rolled_back"


class GenericMcpDeniedError(ValueError):
    """An operation is not in the owner-approved, project-scoped MCP surface."""


class GenericMcpResultTooLargeError(GenericMcpDeniedError):
    """The tool finished, but its answer does not fit the Cloud connection."""


def arguments_are_safe(name: str, arguments: object) -> bool:
    """Whether the bridge would pass these arguments on to the local tool."""
    try:
        _require_safe_arguments(arguments, tool_name=name)  # type: ignore[arg-type]
    except GenericMcpDeniedError:
        return False
    return True


def _require_safe_arguments(arguments: dict[str, object], *, tool_name: str) -> None:
    if not isinstance(arguments, dict) or not _safe_arguments(arguments, tool_name=tool_name):
        raise GenericMcpDeniedError(_DENIED)
    try:
        encoded = json.dumps(arguments, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise GenericMcpDeniedError(_DENIED) from exc
    if len(encoded.encode("utf8")) > _MAX_ARGUMENT_BYTES:
        raise GenericMcpDeniedError(_DENIED)


def _bounded_report_page(name: str, arguments: dict[str, object]) -> dict[str, object]:
    """Ask for one bounded page of a check report.

    Every remote call runs in a new process that knows no earlier report token,
    and a complete report can exceed the remote result limit.
    """
    if name not in _PAGED_REPORTS:
        return arguments
    page = {key: value for key, value in arguments.items() if key != "report_token"}
    if page.get("detail_limit") is None:
        page["detail_limit"] = _REPORT_PAGE_SIZE
    return page


async def _call_read(
    session: ClientSession, name: str, arguments: dict[str, object]
) -> dict[str, object]:
    if name in LONG_READ_MCP_TOOLS:
        result = await session.call_tool(
            name, arguments=arguments, read_timeout_seconds=_LONG_READ_MCP_TIMEOUT_SECONDS
        )
    else:
        result = await session.call_tool(name, arguments=arguments)
    return result.model_dump(mode="json", by_alias=True, exclude_none=True)


class GenericProjectMcpBridge:
    """Delegate to locally installed, project-scoped MCP without copying methods.

    This class is a local execution seam, NOT a public transport. A caller
    verifies Cloud OAuth, owner grants, authenticated device/session and (for
    mutations) a fresh signed single-use authorization before passing
    write_approved=True.
    """

    def __init__(
        self,
        *,
        verified: VerifiedLocalBinding,
        operator_project: OperatorProject,
        current_authorization: Callable[[], bool],
        allow_native_write: bool = False,
        now_ms: Callable[[], int] | None = None,
        profile: str = "expert",
        recovery_fence: PcbGroupRecoveryFence | None = None,
        native_instance: NativePcbInstance | None = None,
        snapshot_root: Path | None = None,
    ) -> None:
        if (
            verified.device_id != operator_project.device_id
            or verified.project_id != operator_project.project_id
            or verified.operations != frozenset({"mcp_bridge"})
            or not callable(current_authorization)
            or type(allow_native_write) is not bool
            or profile not in {"expert", "review", "build", "default"}
        ):
            raise GenericMcpDeniedError(_DENIED)
        self._verified = verified
        self._project = operator_project
        self._authorized = current_authorization
        self._now = now_ms if now_ms is not None else lambda: time.time_ns() // 1_000_000
        self._write = allow_native_write
        self._recovery_fence = recovery_fence
        self._native_instance = native_instance
        self._snapshot_root = snapshot_root or default_snapshot_root()
        self.profile = profile
        self._registered = frozenset(tools_for_profile(profile))

    def assert_current(self, project_id: str, session_id: str) -> None:
        try:
            if (
                project_id != self._verified.project_id
                or session_id != self._verified.session_id
                or type(self._now()) is not int
                or not 0 < self._now() < self._verified.session_expires_unix_ms
                or self._authorized() is not True
            ):
                raise GenericMcpDeniedError(_DENIED)
        except Exception as exc:
            raise GenericMcpDeniedError(_DENIED) from exc

    def _access_mode(self, name: str) -> str:
        if (
            not isinstance(name, str)
            or len(name) > _MAX_TOOL_NAME
            or (name == "pcb_apply_edit_group" and self._recovery_fence is None)
            or name not in self._registered
            or not is_generic_cloud_tool_safe(name)
        ):
            raise GenericMcpDeniedError(_DENIED)
        required = remote_tool_mode(name)
        if required == OperatingMode.READONLY:
            return "readonly"
        if required == OperatingMode.WRITE:
            return "write"
        # HUMAN_ONLY, manufacturing, experimental and unknown modes are
        # deliberately not transferable through general Cloud authority.
        raise GenericMcpDeniedError(_DENIED)

    async def list_tools(
        self, session: ClientSession, *, project_id: str, session_id: str
    ) -> list[dict[str, object]]:
        self.assert_current(project_id, session_id)
        result = await session.list_tools()
        tools: list[dict[str, object]] = []
        for tool in result.tools:
            try:
                mode = self._access_mode(tool.name)
            except GenericMcpDeniedError:
                continue
            if mode == "write" and not self._write:
                continue
            item: dict[str, object] = {
                "name": tool.name,
                "description": (tool.description or "")[:2048],
                "inputSchema": tool.input_schema,
                "accessMode": mode,
            }
            if len(json.dumps(item, ensure_ascii=False, default=str).encode("utf-8")) <= 32_768:
                tools.append(item)
        self.assert_current(project_id, session_id)
        return tools

    def _assert_write_deadline(self, mode: str, not_after_unix_ms: int | None) -> None:
        """Recheck the single-use write deadline without changing read policy."""
        if mode == "write" and (
            type(not_after_unix_ms) is not int or self._now() >= not_after_unix_ms
        ):
            raise GenericMcpDeniedError("signed_mcp_write_deadline_expired")

    def _back_up(self, name: str) -> str:
        """No backup, no write."""
        try:
            return begin_snapshot(
                self._snapshot_root,
                project_dir=self._project.directory,
                tool_name=name,
                now_unix_ms=self._now(),
            )
        except SnapshotError as exc:
            raise _BackupFailedError(str(exc)) from exc
        except OSError as exc:
            raise _BackupFailedError("The project could not be backed up.") from exc

    def _close_backup(self, snapshot_id: str, *, keep_unchanged: bool = False) -> None:
        # The write already happened or failed; an unfinished record stays restorable.
        with contextlib.suppress(SnapshotError, OSError):
            finish_snapshot(self._snapshot_root, snapshot_id, keep_unchanged=keep_unchanged)

    async def _call_backed_up(
        self,
        session: ClientSession,
        *,
        name: str,
        arguments: dict[str, object],
        snapshot_id: str,
    ) -> dict[str, object]:
        succeeded = False
        try:
            result = await session.call_tool(name, arguments=arguments)
            data = result.model_dump(mode="json", by_alias=True, exclude_none=True)
            succeeded = True
            return data
        finally:
            self._close_backup(snapshot_id, keep_unchanged=not succeeded)

    async def _invoke_write(
        self,
        session: ClientSession,
        *,
        name: str,
        arguments: dict[str, object],
        project_id: str,
        session_id: str,
        deadline: int | None,
    ) -> dict[str, object]:
        fence = self._recovery_fence
        if fence is not None:
            return await self._invoke_fenced_write(
                fence,
                session,
                name=name,
                arguments=arguments,
                project_id=project_id,
                session_id=session_id,
                deadline=deadline,
            )
        snapshot_id = self._back_up(name)
        try:
            self.assert_current(project_id, session_id)
            self._assert_write_deadline("write", deadline)
        except GenericMcpDeniedError:
            self._close_backup(snapshot_id)  # nothing dispatched
            raise
        return await self._call_backed_up(
            session, name=name, arguments=arguments, snapshot_id=snapshot_id
        )

    async def _invoke_fenced_write(
        self,
        fence: PcbGroupRecoveryFence,
        session: ClientSession,
        *,
        name: str,
        arguments: dict[str, object],
        project_id: str,
        session_id: str,
        deadline: int | None,
    ) -> dict[str, object]:
        group = name == "pcb_apply_edit_group"
        count = _validated_group_count(arguments) if group else 0
        try:
            with fence.hold(self._project) as held:
                self.assert_current(project_id, session_id)
                self._assert_write_deadline("write", deadline)
                if group and self._native_instance is None:
                    raise GenericMcpDeniedError("native_instance_binding_required")
                snapshot_id = self._back_up(name)
                started = False
                try:
                    if group and self._native_instance is not None:
                        held.start_group(self._native_instance.fingerprint)
                        started = True
                    # The backup and marker come before native dispatch; a late
                    # proof may not be revived by the time they took.
                    self.assert_current(project_id, session_id)
                    self._assert_write_deadline("write", deadline)
                except (GenericMcpDeniedError, PcbGroupRecoveryError):
                    self._close_backup(snapshot_id)  # no native call dispatched
                    if started:
                        held.finish_verified_group()
                    raise
                data = await self._call_backed_up(
                    session, name=name, arguments=arguments, snapshot_id=snapshot_id
                )
                if group:
                    if _verified_group_terminal(
                        data, count=count, disposition=arguments.get("disposition", "commit")
                    ):
                        held.finish_verified_group()
                    else:
                        return native_group_recovery_result(pending=True)
                return data
        except PcbGroupRecoveryError:
            try:
                return native_group_recovery_result(pending=fence.pending(self._project))
            except PcbGroupRecoveryError:
                return native_group_recovery_result(pending=True)

    async def call_tool(
        self,
        session: ClientSession,
        *,
        project_id: str,
        session_id: str,
        name: str,
        arguments: dict[str, object],
        write_approved: bool,
        not_after_unix_ms: int | None = None,
    ) -> dict[str, object]:
        self.assert_current(project_id, session_id)
        mode = self._access_mode(name)
        if mode == "write" and (not self._write or write_approved is not True):
            raise GenericMcpDeniedError(_DENIED)
        _require_safe_arguments(arguments, tool_name=name)
        # Tool is retrieved from *this local worker's* registered surface, not
        # from untrusted metadata sent by Cloud.
        catalog = await self.list_tools(session, project_id=project_id, session_id=session_id)
        if not any(item["name"] == name for item in catalog):
            raise GenericMcpDeniedError(_DENIED)
        self.assert_current(project_id, session_id)
        self._assert_write_deadline(mode, not_after_unix_ms)
        if any(arguments.get(key) for key in _DESTINATION_ARGUMENTS):
            raw_data = refusal_result(
                "destination_not_allowed",
                "No edit was made. A remote edit cannot choose the destination file; "
                "leave the output name empty.",
            )
        elif mode == "write" and not _admit_write(str(self._project.directory), self._now()):
            raw_data = refusal_result(
                "too_many_changes",
                "No edit was made. Too many changes in one minute; wait a minute and try again.",
            )
        elif mode == "write":
            try:
                raw_data = await self._invoke_write(
                    session,
                    name=name,
                    arguments=arguments,
                    project_id=project_id,
                    session_id=session_id,
                    deadline=not_after_unix_ms,
                )
            except _BackupFailedError as exc:
                raw_data = refusal_result(
                    "backup_failed", f"No edit was made. {exc}", backupError=str(exc)
                )
        else:
            raw_data = await _call_read(session, name, _bounded_report_page(name, arguments))
        self.assert_current(project_id, session_id)
        raw_data = _compact_redundant_json_before_redaction(raw_data)
        data = _redact_private_paths(raw_data, str(self._project.directory), str(Path.home()))
        if not isinstance(data, dict):
            raise GenericMcpDeniedError(_DENIED)
        if (
            len(json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf8"))
            > _MAX_RESULT_BYTES
        ):
            raise GenericMcpResultTooLargeError("local_mcp_result_too_large")
        return data
