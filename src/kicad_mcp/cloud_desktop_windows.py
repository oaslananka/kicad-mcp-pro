"""Windows side of the desktop app: the Connector ports and uninstall cleanup."""

from __future__ import annotations

import asyncio
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, cast

import click

from kicad_mcp.cloud_origin import KICAD_CLOUD_ORIGIN as DEFAULT_CLOUD_ORIGIN
from kicad_mcp.cloud_windows_connector import run_connector, selected_project
from kicad_mcp.cloud_windows_credentials import delete_credential
from kicad_mcp.cloud_windows_device_bootstrap import (
    forget_saved_pairing,
    owner_recovery_pending,
    remember_existing_project_device,
    resume_owner_recovery,
    run_device_only,
    selected_device,
)
from kicad_mcp.cloud_windows_initial_enrollment import ensure_device
from kicad_mcp.cloud_windows_task_scheduler import stop_and_remove_owner_task

if TYPE_CHECKING:
    from kicad_mcp.cloud_windows_enrollment import (
        WindowsEnrolledDevice,
        WindowsRegisteredProject,
    )

_STUCK_TASK = "The background Connector could not be stopped. Nothing was changed."


def _stop_background_task() -> bool:
    return stop_and_remove_owner_task()


def _resume_recovery() -> None:
    if owner_recovery_pending():
        resume_owner_recovery(DEFAULT_CLOUD_ORIGIN, stop_and_remove_owner_task)


def _prepare_edit_storage() -> None:
    from kicad_mcp.cloud_user_cli import _prepare_edit_replay_storage

    try:
        _prepare_edit_replay_storage()
    except click.ClickException as exc:
        raise ValueError(exc.message) from exc


def _prepare_project_session(project: WindowsRegisteredProject) -> None:
    """Run the same ownership checks as the terminal Connector."""
    from kicad_mcp.cloud_user_cli import _prepare_remote_connector

    _resume_recovery()
    remember_existing_project_device(project, allow_repair_migration=True)
    try:
        _prepare_remote_connector(project, interactive=True)
    except click.ClickException as exc:
        raise ValueError(exc.message) from exc


class WindowsPorts:
    """The real Connector, as the controller drives it."""

    def __init__(
        self,
        show_code: Callable[[str], None],
        editing_allowed: Callable[[], bool] = lambda: True,
    ) -> None:
        """``show_code`` displays the pairing code the browser page must match."""
        self._show_code = show_code
        self._editing_allowed = editing_allowed

    def saved_device(self) -> object | None:
        """Return the paired device, if this computer has one."""
        return selected_device()

    def saved_project(self) -> object | None:
        """Return the selected project, if there is one."""
        return selected_project()

    def pair(self) -> None:
        """Pair this computer; the person approves in their signed-in browser."""
        from kicad_mcp.cloud_user_cli import _resolve_device_alias

        def approve(page: str, challenge: str, code: str) -> None:
            self._show_code(code)
            # The link carries the one-time challenge; it is never logged.
            webbrowser.open(f"{page}#challenge={challenge}&code={code}", new=2)

        ensure_device(DEFAULT_CLOUD_ORIGIN, _resolve_device_alias(None), approve)

    async def run_device(
        self, device: object, stop: asyncio.Event, status: Callable[[str], None]
    ) -> None:
        """Stay online until a project is chosen in the web panel."""
        _resume_recovery()
        paired = cast("WindowsEnrolledDevice", device)
        await run_device_only(paired, status_callback=status, drain=stop)

    async def run_project(
        self, project: object, stop: asyncio.Event, status: Callable[[str], None]
    ) -> None:
        """Serve the selected project; editing needs the official Cloud and the person's OK."""
        chosen = cast("WindowsRegisteredProject", project)
        _prepare_project_session(chosen)
        editing = chosen.origin == DEFAULT_CLOUD_ORIGIN and self._editing_allowed()
        if editing:
            _prepare_edit_storage()
        await run_connector(stop=stop, status_callback=status, allow_native_write=editing)


def _paired_record_ids() -> set[str]:
    saved = (selected_device(), selected_project())
    return {entry.record_id for entry in saved if entry is not None}


def forget_this_computer(*, backup_dir: Path) -> None:
    """Remove the pairing and this device's private key; projects and backups stay."""
    records = _paired_record_ids()
    if not _stop_background_task():
        raise OSError(_STUCK_TASK)
    forget_saved_pairing(backup_dir=backup_dir, confirm=lambda: True)
    for record in sorted(records):
        delete_credential(record, "key")
        delete_credential(record, "binding")
