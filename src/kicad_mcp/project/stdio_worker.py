"""Project-scoped MCP subprocesses for trusted local callers.

Each subprocess has its own KiCad configuration, IPC connection and tool
registry. Cloud IDs must be resolved to locally approved paths *before* using
this module. It does not expose a network endpoint or authorize remote calls.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import CallToolResult

from kicad_mcp.cloud_pcb_instance import NativePcbInstance

# Never inherit a dashboard/Cloud remote transport into a local worker.
_WORKER_SETTINGS = {
    "KICAD_MCP_TRANSPORT": "stdio",
    "KICAD_MCP_PROFILE": "review",
    "KICAD_MCP_OPERATING_MODE": "readonly",
    "KICAD_MCP_ENABLE_EXPERIMENTAL_TOOLS": "false",
    # KiCad may show a board of a project this caller has no access to.
    "KICAD_MCP_PROJECT_BOARD_ONLY": "true",
}

# A project folder is not a capability to talk to a running KiCad editor. These
# SDK/MCP aliases are only ever (re)added from a freshly verified native instance.
_IPC_CREDENTIAL_KEYS = (
    "KICAD_API_SOCKET",
    "KICAD_API_TOKEN",
    "KICAD_MCP_KICAD_SOCKET_PATH",
    "KICAD_MCP_KICAD_TOKEN",
)


def _bind_owner_files(env: dict[str, str], resolved: Path, owner_project_file: Path) -> None:
    """Bind only the exact locally selected project and its matching siblings."""
    project_file = owner_project_file.resolve(strict=True)
    if (
        owner_project_file.is_symlink()
        or not project_file.is_file()
        or project_file.parent != resolved
        or project_file.suffix != ".kicad_pro"
    ):
        raise ValueError("Pinned owner project must be inside the selected folder.")
    env["KICAD_MCP_PROJECT_FILE"] = str(project_file)
    for suffix, field in ((".kicad_pcb", "PCB_FILE"), (".kicad_sch", "SCH_FILE")):
        candidate = project_file.with_suffix(suffix)
        env.pop("KICAD_MCP_" + field, None)
        if candidate.is_file():
            if candidate.is_symlink() or candidate.resolve().parent != resolved:
                raise ValueError("Pinned owner file escapes selected folder.")
            env["KICAD_MCP_" + field] = str(candidate)
    env["KICAD_MCP_OUTPUT_DIR"] = str(resolved / "output")


def project_worker_parameters(
    project_directory: Path,
    *,
    profile: str = "review",
    operating_mode: str = "readonly",
    native_instance: NativePcbInstance | None = None,
    owner_project_file: Path | None = None,
    read_output_dir: Path | None = None,
) -> StdioServerParameters:
    """Construct argv-based stdio for an owner-selected project and MCP profile.

    The original safe review/readonly defaults remain unchanged. A broader
    profile/mode is available ONLY to explicitly authorized caller code; user
    or Cloud-supplied tool arguments never select these process settings.
    """
    if profile not in {"default", "review", "build", "expert"} or operating_mode not in {
        "readonly",
        "write",
    }:
        raise ValueError("Project worker profile or mode not permitted.")
    if not isinstance(project_directory, Path) or not project_directory.is_absolute():
        raise ValueError("Project worker requires a local absolute project directory.")
    resolved = project_directory.resolve(strict=True)
    if not resolved.is_dir():
        raise ValueError("Project worker requires an existing project directory.")
    env = os.environ.copy()
    env.update(_WORKER_SETTINGS)
    for key in _IPC_CREDENTIAL_KEYS:
        env.pop(key, None)
    env["KICAD_MCP_PROFILE"] = profile
    env["KICAD_MCP_OPERATING_MODE"] = operating_mode
    # Empty values for Path settings are interpreted as "." by Pydantic;
    # never create a repo-wide file watcher just to disable project switching.
    env.pop("KICAD_MCP_STUDIO_WATCH_DIR", None)
    env.pop("KICAD_MCP_READ_OUTPUT_DIR", None)
    if read_output_dir is not None:
        env["KICAD_MCP_READ_OUTPUT_DIR"] = str(read_output_dir.resolve(strict=True))
    env["KICAD_MCP_PROJECT_DIR"] = str(resolved)
    if owner_project_file is not None:
        if native_instance is None or operating_mode != "write":
            raise ValueError("Pinned owner files require a native write worker.")
        _bind_owner_files(env, resolved, owner_project_file)
    if native_instance is not None:
        if operating_mode != "write":
            raise ValueError("Native instance binding requires a write worker.")
        # Both SDK and MCP aliases must agree. No raw identity is returned to
        # Cloud or placed in argv. A restarted editor refuses the old token.
        env["KICAD_MCP_KICAD_TOKEN"] = env["KICAD_API_TOKEN"] = native_instance.token
        env["KICAD_MCP_KICAD_SOCKET_PATH"] = env["KICAD_API_SOCKET"] = native_instance.endpoint
    return StdioServerParameters(
        command=sys.executable,
        # -P: never import a kicad_mcp/ planted in the inherited project cwd.
        args=["-P", "-m", "kicad_mcp.server", "--transport", "stdio"],
        env=env,
    )


@asynccontextmanager
async def project_stdio_worker(
    project_directory: Path,
    *,
    timeout_seconds: float = 40,
    profile: str = "review",
    operating_mode: str = "readonly",
    native_instance: NativePcbInstance | None = None,
    owner_project_file: Path | None = None,
    keep_project_untouched: bool = False,
) -> AsyncIterator[ClientSession]:
    """Launch and close a project-specific MCP process without global switching.

    With ``keep_project_untouched`` the reports KiCad needs for a check go to a
    private folder that is removed with the process, not into the project.
    """
    private_output = (
        TemporaryDirectory(prefix="kicad-mcp-read-", ignore_cleanup_errors=True)
        if keep_project_untouched
        else nullcontext()
    )
    with private_output as folder:
        params = project_worker_parameters(
            project_directory,
            profile=profile,
            operating_mode=operating_mode,
            native_instance=native_instance,
            owner_project_file=owner_project_file,
            read_output_dir=Path(folder) if folder else None,
        )
        async with _worker_session(params, timeout_seconds) as session:
            yield session


@asynccontextmanager
async def _worker_session(
    params: StdioServerParameters, timeout_seconds: float
) -> AsyncIterator[ClientSession]:
    async with (
        stdio_client(params) as streams,
        ClientSession(*streams) as session,
    ):
        # Timeout applies to initialization, not the engineering session.
        async with asyncio.timeout(timeout_seconds):
            await session.initialize()
        yield session


class ProjectWorkerDeniedError(ValueError):
    """A project or tool is not authorized for this local worker."""


# Explicitly approved local inspection tools; general remote MCP tool
# forwarding requires a separate, verified operation-level contract.
_PROJECT_NOT_AUTHORIZED = "project not authorized"

_SCOPED_INSPECTION_TOOLS = frozenset(
    {
        "kicad_get_version",
        "kicad_get_project_info",
        "kicad_get_server_info",
        "pcb_get_board_summary",
        "sch_get_population_status",
    }
)


class ProjectInspectionSession:
    """A single local project subprocess, with authorization rechecked per call."""

    def __init__(
        self,
        session: ClientSession,
        project_id: str,
        current_authorization: Callable[[str], bool],
        timeout_seconds: float = 12,
    ) -> None:
        if not isinstance(timeout_seconds, (int, float)) or not 0 < timeout_seconds <= 30:
            raise ValueError("Invalid project inspection timeout")
        self._timeout_seconds = timeout_seconds
        self._session = session
        self._project_id = project_id
        self._authorized = current_authorization

    def _check_grant(self) -> None:
        try:
            accepted = self._authorized(self._project_id)
        except Exception as exc:
            raise ProjectWorkerDeniedError(_PROJECT_NOT_AUTHORIZED) from exc
        if accepted is not True:
            raise ProjectWorkerDeniedError(_PROJECT_NOT_AUTHORIZED)

    async def inspect(self, name: str) -> CallToolResult:
        """Execute only an explicit read-only project inspection operation."""
        if name not in _SCOPED_INSPECTION_TOOLS:
            raise ProjectWorkerDeniedError("tool not authorized")
        self._check_grant()
        async with asyncio.timeout(self._timeout_seconds):
            response = await self._session.call_tool(name, arguments={})
        self._check_grant()
        return response


class LocalProjectWorkerRouter:
    """Map already locally approved opaque project IDs to independent processes.

    No Cloud-provided filesystem path is used here. The upstream connector
    must authenticate the client and provide current_authorization from its
    independently trusted grant/session state.
    """

    def __init__(
        self,
        approved_projects: Mapping[str, Path],
        *,
        current_authorization: Callable[[str], bool],
    ) -> None:
        if not callable(current_authorization):
            raise ValueError("Current project authorization is required.")
        # Fail at setup time, not halfway through the first tool call.
        self._projects: dict[str, Path] = {}
        for project_id, directory in approved_projects.items():
            project_worker_parameters(directory)
            self._projects[project_id] = directory.resolve(strict=True)
        self._authorized = current_authorization

    @asynccontextmanager
    async def connect(self, project_id: str) -> AsyncIterator[ProjectInspectionSession]:
        """Connect to a fresh project-local stdio engine, never a shared singleton."""
        if not isinstance(project_id, str):
            raise ProjectWorkerDeniedError(_PROJECT_NOT_AUTHORIZED)
        directory = self._projects.get(project_id)
        if directory is None:
            raise ProjectWorkerDeniedError(_PROJECT_NOT_AUTHORIZED)
        try:
            granted = self._authorized(project_id)
        except Exception as exc:
            raise ProjectWorkerDeniedError(_PROJECT_NOT_AUTHORIZED) from exc
        if granted is not True:
            raise ProjectWorkerDeniedError(_PROJECT_NOT_AUTHORIZED)
        # The bounded review profile does not expose schematic population
        # inspection. The local process is read-only; this wrapper still
        # authorizes only _SCOPED_INSPECTION_TOOLS, never arbitrary tool names.
        async with project_stdio_worker(directory, profile="expert") as session:
            worker = ProjectInspectionSession(session, project_id, self._authorized)
            worker._check_grant()
            yield worker
