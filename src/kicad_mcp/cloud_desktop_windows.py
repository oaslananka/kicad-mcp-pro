"""Windows side of the desktop app: the Connector ports and uninstall cleanup."""

from __future__ import annotations

import asyncio
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, cast

import click

from kicad_mcp.cloud_device_inventory_status import inspect_inventory
from kicad_mcp.cloud_origin import KICAD_CLOUD_ORIGIN as DEFAULT_CLOUD_ORIGIN
from kicad_mcp.cloud_windows_connector import run_connector, selected_project
from kicad_mcp.cloud_windows_credentials import delete_credential
from kicad_mcp.cloud_windows_device_bootstrap import (
    detach_missing_project,
    forget_saved_pairing,
    owner_recovery_pending,
    project_without_folder,
    release_project_without_folder,
    remember_existing_project_device,
    repair_device_only,
    resume_owner_recovery,
    run_device_only,
    selected_device,
    verified_device_key,
)
from kicad_mcp.cloud_windows_initial_enrollment import ensure_device
from kicad_mcp.cloud_windows_local_selection import inspect_owner_selected_project
from kicad_mcp.cloud_windows_scoped_projects import existing_targets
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
        show_code: Callable[[str, str], None],
        editing_allowed: Callable[[], bool] = lambda: True,
    ) -> None:
        """``show_code`` displays the pairing code and can open its approval page again."""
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

        ensure_device(DEFAULT_CLOUD_ORIGIN, _resolve_device_alias(None), self._approve)

    def _approve(self, page: str, challenge: str, code: str) -> None:
        # The link carries the one-time challenge; it is never logged.
        link = f"{page}#challenge={challenge}&code={code}"
        self._show_code(code, link)
        webbrowser.open(link, new=2)

    def diagnose(self) -> str:
        """Ask Cloud why this computer was refused; drop a project that was removed there."""
        if project_without_folder() is not None:
            return "folder_missing"
        device = selected_device()
        project = selected_project()
        if device is None and project is None:
            return "not_approved"
        if device is None or device.origin != DEFAULT_CLOUD_ORIGIN:
            return "needs_attention"
        state = inspect_inventory(
            device.origin,
            device.owner_sub,
            device.device_id,
            None if project is None else project.project_id,
            verified_device_key(device),
        )
        if state == "project_missing" and project is not None:
            detach_missing_project(device, project, _stop_background_task)
            return "recovered"
        if state in ("device_revoked", "unverified"):
            return "removed"
        return "offline" if state == "unavailable" else "needs_attention"

    def pair_again(self) -> None:
        """Replace the pairing that was removed in Cloud, for the same account only."""
        from kicad_mcp.cloud_user_cli import _resolve_device_alias

        repair_device_only(
            origin=DEFAULT_CLOUD_ORIGIN,
            alias=_resolve_device_alias(None),
            approval=self._approve,
            stop_previous=_stop_background_task,
        )

    def leave_project(self) -> None:
        """Stop using the project whose folder is gone."""
        release_project_without_folder(_stop_background_task)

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


def local_projects() -> list[Path]:
    """Return the KiCad project files that were added from this computer."""
    files: set[Path] = set()
    try:
        project = selected_project()
        if project is not None:
            selected = inspect_owner_selected_project(project)
            files.add(selected.directory / f"{selected.filename_stem}.kicad_pro")
        device = selected_device()
        if device is not None:
            files.update(
                target.directory / f"{target.filename_stem}.kicad_pro"
                for target in existing_targets(device)
            )
    except (OSError, ValueError):  # the status already says what is wrong
        pass
    return sorted(files, key=lambda file: (file.stem.lower(), str(file)))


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
