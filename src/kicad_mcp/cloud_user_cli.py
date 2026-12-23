"""Human-first Cloud setup shortcuts on top of existing signed device enrollment.

Account sign-in takes place in the user's normal browser; there is deliberately
no fabricated CLI bearer token or automatic project grant.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import uuid
import webbrowser
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from functools import partial, wraps
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from kicad_mcp.cloud_owner_cli import register_owner_commands
from kicad_mcp.cloud_windows_enrollment import WindowsRegisteredProject
from kicad_mcp.cloud_windows_single_instance import (
    CloudConnectorAlreadyRunningError,
    CloudConnectorLockUnavailableError,
    owner_connector_instance,
)

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

DEFAULT_CLOUD_ORIGIN = "https://kicad-mcp-pro.oaslananka.dev"
_DEFAULT_DEVICE_ALIAS = "My computer"
_KICAD_PRO = "*.kicad_pro"
_KICAD_SCH = "*.kicad_sch"
_KICAD_PCB = "*.kicad_pcb"
_NO_PROJECT_FOLDER_SELECTED = "No project folder selected. Setup was not changed."
_FOLDER_PICKER_UNAVAILABLE = "Folder picker unavailable; use --project-dir /path/to/project."
_MACOS_FOLDER_APPLESCRIPT = (
    'POSIX path of (choose folder with prompt "Choose your local KiCad project folder")'
)
_LOCAL_CONNECTOR_READY_STATE = "Configured (not connected)"
cloud_app = typer.Typer(
    help="Connect your computer to KiCad MCP Pro Cloud; keep this terminal open."
)


_CLOUD_MANAGED_EDIT: ContextVar[bool] = ContextVar("cloud_managed_edit", default=False)


@cloud_app.callback(invoke_without_command=True)
def cloud_entry(
    ctx: typer.Context,
    managed_edit: Annotated[
        bool,
        typer.Option(
            "--managed-edit",
            help="Owner-started official Cloud session; project Edit grants control signed edits.",
        ),
    ] = False,
) -> None:
    """Start the foreground Cloud Connector without another command."""
    if ctx.invoked_subcommand is not None:
        if managed_edit:
            raise typer.BadParameter(
                "Managed editing applies only to the foreground Cloud session."
            )
        return
    if managed_edit and (not _is_windows() or not _owner_terminal()):
        raise typer.BadParameter(
            "Cloud-managed editing requires an interactive Windows owner terminal."
        )
    if not _is_windows():
        if not _owner_terminal():
            raise typer.BadParameter("Cloud foreground requires an interactive owner terminal.")
        connect(
            alias=_DEFAULT_DEVICE_ALIAS,
            cloud_origin=DEFAULT_CLOUD_ORIGIN,
            new_device=False,
            enable_native_write=False,
            project_dir=None,
            no_browser=False,
        )
        return
    token = _CLOUD_MANAGED_EDIT.set(managed_edit)
    try:
        if managed_edit:
            typer.echo(
                "Cloud manages editing: only apps with your project Edit grant and signed "
                "write permission can edit. Stop this Connector to end the session."
            )
        try:
            _run_windows_cloud_session()
        except typer.Exit as exc:
            if exc.exit_code != 3 or not _owner_terminal() or not _offer_device_recovery():
                raise
            # A single owner-approved replacement, never a re-pairing loop.
            _run_windows_cloud_session()
    finally:
        _CLOUD_MANAGED_EDIT.reset(token)


@cloud_app.command("_update-control", hidden=True)
def _update_control(
    action: str,
    generation: str = "",
    slot: str = "",
) -> None:
    """Installer-only local handoff; no cloud or project authority."""
    if _is_windows():
        from kicad_mcp.cloud_windows_update_control import (
            probe as windows_probe,
        )
        from kicad_mcp.cloud_windows_update_control import (
            request as windows_request,
        )

        lease = windows_probe() if action == "probe" and not generation and not slot else None
        accepted = action == "request" and windows_request(generation, slot)
    else:
        from kicad_mcp.cloud_local_registry import default_registry_root
        from kicad_mcp.cloud_posix_update_control import probe, request

        root = default_registry_root()
        lease = probe(root) if action == "probe" and not generation and not slot else None
        accepted = action == "request" and request(root, generation, slot)
    if lease is not None:
        typer.echo(" ".join(lease))
        return
    if accepted:
        return
    raise typer.Exit(1)


def _recover_windows_device() -> bool:
    """Inspect and recover only the selected device under the owner mutex."""
    from kicad_mcp import cloud_windows_device_bootstrap as bootstrap
    from kicad_mcp.cloud_device_inventory_status import inspect_inventory
    from kicad_mcp.cloud_windows_connector import selected_project
    from kicad_mcp.cloud_windows_task_scheduler import stop_and_remove_owner_task

    device = bootstrap.selected_device()
    project = selected_project()
    if device is None or device.origin != DEFAULT_CLOUD_ORIGIN:
        return False
    if project is not None and (
        project.record_id != device.record_id
        or project.device_id != device.device_id
        or project.owner_sub != device.owner_sub
        or project.origin != device.origin
        or project.fingerprint != device.fingerprint
    ):
        raise ValueError("Selected project belongs to a different device.")
    state = inspect_inventory(
        device.origin,
        device.owner_sub,
        device.device_id,
        project.project_id if project is not None else None,
        bootstrap.verified_device_key(device),
    )
    if state == "project_missing" and project is not None:
        bootstrap.detach_missing_project(device, project, stop_and_remove_owner_task)
        typer.echo("Cloud project was removed. Keeping this device and its remaining projects.")
        return True
    if state not in {"unverified", "device_revoked"}:
        typer.echo(
            "Cloud did not confirm that this device needs replacement. "
            "Existing pairing kept. Check Cloud Devices and retry the same setup.",
            err=True,
        )
        return False
    typer.echo(
        "Opening browser to verify device replacement. Cloud will preserve a valid existing device."
    )
    bootstrap.repair_device_only(
        origin=device.origin,
        alias=_resolve_device_alias(None),
        approval=lambda page, challenge, code: _perform_approval(page, challenge, code, False),
        stop_previous=stop_and_remove_owner_task,
    )
    typer.echo("Device paired. No projects added; choose Add Project after Online appears.")
    return True


def _offer_device_recovery() -> bool:
    """Diagnose first; only a missing/unverified or revoked identity needs approval."""
    from kicad_mcp.cloud_windows_enrollment import WindowsRecoveryDeniedError

    try:
        return _call_with_owner_connector(_recover_windows_device)
    except WindowsRecoveryDeniedError as exc:
        typer.echo(str(exc), err=True)
        return False
    except (OSError, ValueError, RuntimeError) as exc:
        raise typer.BadParameter(
            "Device pairing could not be restored safely. Check Cloud Devices and retry setup."
        ) from exc


def _run_windows_cloud_session() -> None:
    from kicad_mcp.cloud_windows_connector import selected_project
    from kicad_mcp.cloud_windows_device_bootstrap import (
        owner_recovery_pending,
        resume_owner_recovery,
    )
    from kicad_mcp.cloud_windows_task_scheduler import stop_and_remove_owner_task

    if _owner_terminal():
        try:
            resumed = owner_recovery_pending() and _call_with_owner_connector(
                resume_owner_recovery, DEFAULT_CLOUD_ORIGIN, stop_and_remove_owner_task
            )
        except (OSError, ValueError, RuntimeError) as exc:
            raise typer.BadParameter(
                "Saved device recovery could not be resumed. Retry the same setup; "
                "existing local project files were kept."
            ) from exc
        if resumed:
            typer.echo("Device recovery resumed. Use Add Project after Online appears.")

    if selected_project() is None and not _connect_unbound_windows_device(
        DEFAULT_CLOUD_ORIGIN, _DEFAULT_DEVICE_ALIAS
    ):
        return
    existing = selected_project()
    if existing is None:
        raise typer.BadParameter("The selected Cloud project is not available.")
    from kicad_mcp.cloud_windows_device_bootstrap import remember_existing_project_device
    from kicad_mcp.cloud_windows_enrollment import WindowsRegisteredProject

    if isinstance(existing, WindowsRegisteredProject):
        remember_existing_project_device(existing, allow_repair_migration=_owner_terminal())
    _connect_windows_foreground(
        DEFAULT_CLOUD_ORIGIN,
        _DEFAULT_DEVICE_ALIAS,
        project_dir=None,
        no_browser=False,
        new_device=False,
        allow_native_write=False,
    )


async def _windows_update_session(origin: str, run: Callable[..., Awaitable[None]]) -> bool:
    """Return true only when the installer requested a graceful exit."""
    from kicad_mcp.cloud_windows_update_control import watch

    if (
        not os.environ.get("KICAD_CLOUD_UPDATE_GENERATION")
        or not _owner_terminal()
        or _BACKGROUND_CONNECTOR_HANDOFF.get() is not None
    ):
        await run()
        return False
    with owner_connector_instance(reuse_if_held=True):
        async with watch(origin) as drain:
            if drain is None:
                await run()
                return False
            if not drain.is_set():
                await run(drain=drain)
            return drain.is_set()


def _connect_unbound_windows_device(origin: str, alias: str) -> bool:
    """Browser-pair only the first time, then serve owner-initiated Add Project."""
    from kicad_mcp.cloud_windows_connector import CloudOwnerReapprovalRequiredError
    from kicad_mcp.cloud_windows_device_bootstrap import (
        remember_device,
        run_device_only,
        selected_device,
    )
    from kicad_mcp.cloud_windows_enrollment import (
        WindowsEnrollmentError,
        enroll_windows_device,
    )

    if not _owner_terminal():
        raise typer.BadParameter("Start the Cloud Connector in an interactive owner terminal.")
    enrolled = selected_device()
    if enrolled is not None and enrolled.origin != origin:
        raise typer.BadParameter("A Cloud identity for a different origin is already saved.")
    try:
        if origin == DEFAULT_CLOUD_ORIGIN:
            from kicad_mcp.cloud_windows_initial_enrollment import ensure_device

            if enrolled is None:
                typer.echo("Preparing one-time Cloud device approval...")
            else:
                typer.echo("Reusing the same approved Cloud device.")
            enrolled = _call_with_owner_connector(
                ensure_device,
                origin,
                _resolve_device_alias(alias),
                lambda page, challenge, code: _perform_approval(page, challenge, code, False),
            )
        elif enrolled is None:
            enrolled = _call_with_owner_connector(
                enroll_windows_device,
                origin=origin,
                alias=_resolve_device_alias(alias),
                owner_approval=lambda page, challenge, code: _perform_approval(
                    page, challenge, code, False
                ),
            )
            _call_with_owner_connector(remember_device, enrolled)
        else:
            typer.echo("Reusing the same approved Cloud device.")
    except WindowsEnrollmentError as exc:
        raise typer.BadParameter(str(exc)) from exc

    typer.echo(
        "Connecting device without a project. "
        "Use Add Project in Cloud Devices after Online appears."
    )
    typer.echo("Keep this terminal open for live connection and tool activity logs.")
    try:
        drained = asyncio.run(
            _windows_update_session(
                origin,
                partial(
                    run_device_only,
                    enrolled,
                    status_callback=lambda value: _display_cloud_status(value, origin),
                ),
            )
        )
        if drained:
            return False
    except CloudOwnerReapprovalRequiredError:
        typer.echo(
            "Cloud denied this device session (policy 1008). "
            f"Check {origin}/devices. The setup command can restore a missing device. "
            "No projects or saved credentials were changed.",
            err=True,
        )
        raise typer.Exit(3) from None
    except KeyboardInterrupt:
        typer.echo("Disconnected. Your approved device identity remains saved.")
        return False
    return True


# Only a previously verified owner-enabled read-only task may be restored.
_BACKGROUND_CONNECTOR_HANDOFF: ContextVar[WindowsRegisteredProject | None] = ContextVar(
    "cloud_background_connector_handoff", default=None
)


def _verified_origin(value: str) -> str:
    from kicad_mcp.cloud_pair import CloudPairingError, _origin

    try:
        return _origin(value)[2]
    except CloudPairingError as exc:
        raise typer.BadParameter("Cloud origin must be an HTTPS site origin.") from exc


def _owner_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _is_windows() -> bool:
    """Explicit routing seam; Windows enrollment is not a POSIX filesystem flow."""
    return os.name == "nt"


def _is_macos() -> bool:
    return sys.platform == "darwin"


def _local_pairing_storage_supported() -> bool:
    """Fail early until a complete native owner-private enrollment is available."""
    # Windows vault inspection primitives are not an enrollment/connector
    # implementation. Never create a Cloud challenge using POSIX-only keys.
    if os.name == "nt":
        return False
    return (
        os.name == "posix"
        and callable(getattr(os, "getuid", None))
        and isinstance(getattr(os, "O_NOFOLLOW", None), int)
        and isinstance(getattr(os, "O_DIRECTORY", None), int)
        and os.open in os.supports_dir_fd
    )


def _require_local_pairing_storage() -> None:
    if not _local_pairing_storage_supported():
        if os.name == "nt":
            typer.echo("No device or project was registered.", err=True)
            typer.echo("Windows Cloud pairing is not yet supported. Local MCP works.", err=True)
            raise typer.BadParameter("owner-private key storage is unavailable on Windows.")
        raise typer.BadParameter(
            "Cloud device pairing is not available on this operating system yet: "
            "owner-private key storage requires supported native filesystem protection. "
            "No device or project was registered. Local KiCad and the local AI tools "
            "work without a Cloud account."
        )


def _has_kicad_project_files(folder: Path) -> bool:
    """Avoid onboarding an arbitrary terminal working directory as a KiCad project."""
    patterns = (_KICAD_PRO, _KICAD_SCH, _KICAD_PCB, "*/" + _KICAD_PRO)
    return folder.is_dir() and any(
        path.is_file() for pattern in patterns for path in folder.glob(pattern)
    )


def _discover_kicad_project(folder: Path) -> tuple[Path, str]:
    from kicad_mcp.cloud_local_registry import _STEM

    if not folder.exists() or not folder.is_dir():
        raise typer.BadParameter(f"Project path is not a directory: {folder}")
    resolved = folder.resolve()
    pros = sorted(resolved.glob(_KICAD_PRO))
    if pros:
        return resolved, pros[0].stem
    schs = sorted(resolved.glob(_KICAD_SCH))
    if schs:
        return resolved, schs[0].stem
    pcbs = sorted(resolved.glob(_KICAD_PCB))
    if pcbs:
        return resolved, pcbs[0].stem
    sub_pros = sorted(resolved.glob("*/" + _KICAD_PRO))
    if sub_pros:
        return sub_pros[0].parent.resolve(), sub_pros[0].stem
    stem = resolved.name
    sanitized = re.sub(r"[^A-Za-z0-9_.-]", "_", stem).strip("._-")
    if sanitized and _STEM.fullmatch(sanitized[:80]):
        return resolved, sanitized[:80]
    return resolved, "project"


def _browse_windows_project_folder() -> Path:
    """Open Windows' native folder chooser in-process, without shell execution."""
    import ctypes
    from ctypes import wintypes

    class BrowseInfo(ctypes.Structure):
        _fields_ = [
            ("hwndOwner", wintypes.HWND),
            ("pidlRoot", ctypes.c_void_p),
            ("pszDisplayName", wintypes.LPWSTR),
            ("lpszTitle", wintypes.LPCWSTR),
            ("ulFlags", wintypes.UINT),
            ("lpfn", ctypes.c_void_p),
            ("lParam", wintypes.LPARAM),
            ("iImage", ctypes.c_int),
        ]

    try:
        # Load only trusted Windows system DLLs, never PATH/env-supplied commands.
        # WinDLL is intentionally absent from ctypes stubs on Linux/macOS.
        # Resolve it only inside this Windows-only function.
        load_system_dll = getattr(ctypes, "WinDLL", None)
        if load_system_dll is None:
            raise OSError("Windows system DLL loader unavailable")
        shell = load_system_dll("shell32.dll", winmode=0x800)
        ole = load_system_dll("ole32.dll", winmode=0x800)
        ole.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        ole.CoInitializeEx.restype = ctypes.c_long
        ole.CoUninitialize.argtypes = []
        shell.SHBrowseForFolderW.argtypes = [ctypes.POINTER(BrowseInfo)]
        shell.SHBrowseForFolderW.restype = ctypes.c_void_p
        shell.SHGetPathFromIDListEx.argtypes = [
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        shell.SHGetPathFromIDListEx.restype = wintypes.BOOL
        ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        result = ole.CoInitializeEx(None, 2)  # STA required for new-style shell dialogs.
        if result not in (0, 1):
            raise OSError("Cannot initialize the native folder picker")
        try:
            display = ctypes.create_unicode_buffer(260)
            selection = BrowseInfo()
            # A headless HTTP server cannot own another app's foreground HWND;
            # passing Chrome's window causes Windows to silently dismiss Browse.
            selection.hwndOwner = None
            selection.pszDisplayName = ctypes.cast(display, wintypes.LPWSTR)
            selection.lpszTitle = "Choose your local KiCad project folder"
            selection.ulFlags = 0x1 | 0x40 | 0x10  # Filesystem, new UI, editable tree.
            pidl = shell.SHBrowseForFolderW(ctypes.byref(selection))
            if not pidl:
                raise typer.BadParameter(_NO_PROJECT_FOLDER_SELECTED)
            try:
                path = ctypes.create_unicode_buffer(32768)
                if not shell.SHGetPathFromIDListEx(pidl, path, len(path), 0):
                    raise ValueError("No filesystem folder was selected")
                return Path(path.value)
            finally:
                ole.CoTaskMemFree(pidl)
        finally:
            ole.CoUninitialize()
    except (AttributeError, OSError, ValueError) as exc:
        raise typer.BadParameter("Windows folder picker unavailable. Try again.") from exc


def _browse_macos_project_folder() -> Path:
    """Use macOS's built-in folder dialog from a real owner terminal only."""
    if not _owner_terminal():
        raise typer.BadParameter("macOS folder selection requires an interactive owner terminal.")
    try:
        selected = subprocess.run(
            [
                "/usr/bin/osascript",
                "-e",
                _MACOS_FOLDER_APPLESCRIPT,
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise typer.BadParameter(_FOLDER_PICKER_UNAVAILABLE) from exc
    if selected.returncode != 0:
        if "(-128)" in selected.stderr:
            raise typer.BadParameter(_NO_PROJECT_FOLDER_SELECTED)
        raise typer.BadParameter(_FOLDER_PICKER_UNAVAILABLE)
    # Only trim the osascript line ending. Spaces are valid folder-name bytes.
    name = selected.stdout.rstrip("\r\n")
    if (
        not name.startswith("/")
        or len(name) > 4096
        or any(ord(character) < 32 for character in name)
    ):
        raise typer.BadParameter(_FOLDER_PICKER_UNAVAILABLE)
    return Path(name)


def _browse_local_project_folder() -> Path:
    """Open a native *local* directory picker. Never send the path to Cloud."""
    if sys.platform == "win32":
        return _browse_windows_project_folder()
    if sys.platform == "darwin":
        return _browse_macos_project_folder()
    zenity = shutil.which("zenity") if sys.platform.startswith("linux") else None
    if zenity:
        try:
            selected = subprocess.run(
                [
                    zenity,
                    "--file-selection",
                    "--directory",
                    "--title=Choose your local KiCad project folder",
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise typer.BadParameter(_FOLDER_PICKER_UNAVAILABLE) from exc
        if selected.returncode != 0 or not selected.stdout.strip():
            raise typer.BadParameter(_NO_PROJECT_FOLDER_SELECTED)
        return Path(selected.stdout.strip())
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as exc:
        raise typer.BadParameter(
            "No graphical folder picker available; use --project-dir /path/to/project."
        ) from exc
    try:
        dialog = tk.Tk()
        dialog.withdraw()
        try:
            selection = filedialog.askdirectory(
                parent=dialog,
                title="Choose your local KiCad project folder",
                mustexist=True,
            )
        finally:
            dialog.destroy()
    except (tk.TclError, RuntimeError, OSError) as exc:
        raise typer.BadParameter(
            "No graphical folder picker available; use --project-dir /path/to/project."
        ) from exc
    if not selection:
        raise typer.BadParameter(_NO_PROJECT_FOLDER_SELECTED)
    return Path(selection)


def _select_setup_project_directory(browse: bool, project_dir: Path | None) -> Path:
    """Select an actual local KiCad project before any network or registry writes."""
    if browse:
        selected = _browse_local_project_folder()
    elif project_dir is not None:
        selected = project_dir
    else:
        current = Path.cwd()
        if _has_kicad_project_files(current):
            selected = current
        elif _owner_terminal():
            selected = _browse_local_project_folder()
        else:
            raise typer.BadParameter(
                "No KiCad project found in the current directory. "
                "Choose a local project in the desktop UI, or supply a project directory. "
                "No Cloud registration was started."
            )
    if not _has_kicad_project_files(selected):
        raise typer.BadParameter(
            "No KiCad project found in the selected directory. "
            "Choose a folder containing a .kicad_pro, .kicad_sch or .kicad_pcb file. "
            "No device or project registration was started."
        )
    return selected


def _write_project_record(root: Path, record: dict[str, str]) -> None:
    projects_dir = root / "projects"
    archive_dir = root / "archived-project-registrations"

    projects_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    archive_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(projects_dir, 0o700)
    os.chmod(archive_dir, 0o700)

    for existing in projects_dir.iterdir():
        if existing.is_file() and existing.suffix == ".json":
            target_arc = archive_dir / existing.name
            if target_arc.exists():
                target_arc = archive_dir / f"{existing.stem}.{uuid.uuid4().hex[:8]}.json"
            existing.rename(target_arc)

    project_id = record["projectId"]
    temp_name = f".{project_id}.{uuid.uuid4().hex}.tmp"
    temp_path = projects_dir / temp_name
    final_path = projects_dir / f"{project_id}.json"

    payload = json.dumps(record, separators=(",", ":"), sort_keys=True).encode("utf-8")
    fd = os.open(
        temp_path,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    with os.fdopen(fd, "wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp_path, final_path)


def _select_remote_project(
    origin: str,
    browse: bool,
    project_dir: Path | None,
    no_browser: bool,
    alias: str | None = None,
) -> WindowsRegisteredProject | None:
    """Reuse the owner-selected project or run first-time browser pairing."""
    from kicad_mcp.cloud_windows_connector import selected_project
    from kicad_mcp.cloud_windows_local_selection import inspect_owner_selected_project
    from kicad_mcp.cloud_windows_user_cli import setup_windows

    existing = selected_project()
    if existing is None:
        # A single command handles the first browser-approved pairing and folder selection.
        choose_folder = browse or (
            project_dir is None
            and not any(
                p.is_file()
                for suffix in (_KICAD_PRO, _KICAD_SCH, _KICAD_PCB)
                for p in Path.cwd().glob(suffix)
            )
        )
        setup_windows(
            origin=origin,
            alias=_resolve_device_alias(alias),
            project_dir=project_dir,
            browse=choose_folder,
            new_device=False,
            approval=lambda page, challenge, code: _perform_approval(
                page, challenge, code, no_browser
            ),
            picker=_browse_local_project_folder,
            owner_terminal=_owner_terminal,
            start_background=False,
        )
        existing = selected_project()
        if existing is None:
            typer.echo("Pairing cancelled; no Connector was started.")
            return None
    elif browse or project_dir is not None:
        chosen = _select_setup_project_directory(browse, project_dir)
        selected = inspect_owner_selected_project(existing)
        if chosen.resolve() != selected.directory.resolve():
            raise typer.BadParameter(
                "This device is already paired with a different project. No project was replaced."
            )
    return existing


def _verify_remote_foreground_options(
    browse: bool,
    project_dir: Path | None,
    repair_device: bool,
    allow_native_drc: bool,
    allow_native_write: bool = False,
) -> bool:
    """Allow headless resume only of an already approved, locally enabled device.

    A noninteractive process cannot pair/repair a device, choose another folder,
    opt in to native KiCad operations, enable a disabled Connector or take over
    an existing owner-owned scheduled task. Browser consent remains mandatory
    for first-time registration. Return whether an owner terminal is present.
    """
    if not _is_windows():
        raise typer.BadParameter(
            "Foreground remote is currently supported on Windows. Local MCP remains available."
        )
    if browse and project_dir is not None:
        raise typer.BadParameter("Use --browse or --project-dir, not both.")
    if _owner_terminal():
        return True
    if browse or project_dir is not None or repair_device or allow_native_drc or allow_native_write:
        raise typer.BadParameter(
            "Device pairing, repair, folder changes and native KiCad operations require "
            "an interactive owner terminal."
        )

    from kicad_mcp.cloud_windows_connector import local_state, selected_project
    from kicad_mcp.cloud_windows_task_scheduler import scheduler_state

    try:
        if (
            selected_project() is None
            or local_state() != _LOCAL_CONNECTOR_READY_STATE
            or scheduler_state() != "Configured (task unverified)"
        ):
            raise typer.BadParameter(
                "A paired and locally enabled device without a running owner task is "
                "required. First pair interactively, or use cloud reconnect."
            )
    except (OSError, ValueError, RuntimeError) as exc:
        if isinstance(exc, typer.BadParameter):
            raise
        raise typer.BadParameter(
            "A paired and locally enabled device is required for headless resume."
        ) from exc
    return False


def _prepare_remote_connector(existing: WindowsRegisteredProject, interactive: bool) -> None:
    """Preserve owner task authority and local opt-in before a signed session."""
    from kicad_mcp.cloud_windows_connector import activate, local_state
    from kicad_mcp.cloud_windows_task_scheduler import (
        scheduler_state,
        stop_and_remove_owner_task,
    )

    # Remember only a task that was already created and verified by its owner.
    # Temporary foreground editing does not grant unattended write authority.
    restore_background = interactive and scheduler_state() == "Scheduled (connection unverified)"
    # Interactive owners may remove their own verified scheduled task.
    # A headless previously-paired session cannot alter tasks or activation.
    if interactive:
        if not stop_and_remove_owner_task():
            raise typer.BadParameter(
                "Could not stop the existing Connector task safely. "
                "Registration and permissions were preserved."
            )
        if restore_background:
            _BACKGROUND_CONNECTOR_HANDOFF.set(existing)
    elif scheduler_state() != "Configured (task unverified)":
        raise typer.BadParameter(
            "A scheduled Connector already exists; use cloud reconnect interactively."
        )
    state = local_state()
    if state == "Off" and interactive:
        activate(existing, owner_confirm=lambda _project: True)
    elif state != _LOCAL_CONNECTOR_READY_STATE:
        raise typer.BadParameter("Local Connector registration requires repair.")


def _cloud_console_glyph(text: str, ascii_fallback: str) -> str:
    """Preserve terminal decoration without crashing on Windows legacy code pages."""
    encoding = getattr(sys.stdout, "encoding", None)
    if not encoding:
        return ascii_fallback
    try:
        text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return ascii_fallback
    return text


def _display_cloud_status(value: str, origin: str) -> None:
    """Show sanitized Cloud activity without logging tool arguments or private paths."""
    from datetime import datetime

    # Only short, locally produced status messages are styled. Never
    # print MCP argument contents, access keys, paths or file contents.
    stamp = datetime.now().astimezone().strftime("%H:%M:%S")
    if value in ("Connected", "Cloud acknowledged this device's signed session"):
        category, icon, color = "ONLINE", "*", typer.colors.GREEN
        detail = "Cloud acknowledged this device's signed session"
    elif value.startswith("Tool call "):
        category, icon, color = "TOOL", "*", typer.colors.CYAN
        detail = value
        if value.endswith("failed"):
            color = typer.colors.RED
    elif "folder" in value.lower() or "dialog" in value.lower():
        category, icon, color = "FOLDER", "*", typer.colors.MAGENTA
        detail = value
    elif "reconnect" in value.lower() or "disconnected" in value.lower():
        category, icon, color = "NETWORK", "*", typer.colors.YELLOW
        detail = value
    else:
        category, icon, color = "CONNECT", "*", typer.colors.BLUE
        detail = value
    typer.echo(f"  {stamp}  ", nl=False)
    typer.secho(f"{_cloud_console_glyph(icon, '*')} {category:<8}", fg=color, bold=True, nl=False)
    typer.echo("  " + detail)
    if category == "ONLINE":
        typer.echo(f"             Manage projects: {origin}/devices")


def _owner_native_write_enabled(
    existing: WindowsRegisteredProject, *, interactive: bool, requested: bool
) -> bool:
    """Reuse only an exact paired owner's saved choice in an interactive session."""
    if (
        not interactive
        or requested
        or not (hasattr(existing, "record_id") and hasattr(existing, "project_id"))
    ):
        return requested

    from kicad_mcp.cloud_windows_write_preference import owner_native_write_remembered

    try:
        return owner_native_write_remembered(existing.record_id, existing.project_id)
    except Exception:
        raise typer.BadParameter(
            "Saved local editing permission could not be verified. "
            "No native write session was started."
        ) from None


def _trusted_owner_write_issuer(
    existing: WindowsRegisteredProject, *, enabled: bool, remember: bool
) -> Ed25519PublicKey | None:
    """Verify local trust and replay protection before saving any owner preference."""
    if not enabled:
        return None

    from kicad_mcp.cloud_windows_write_issuer import load_pinned_windows_write_issuer_key
    from kicad_mcp.cloud_windows_write_marker import (
        prepare_owner_windows_write_marker_directory,
    )
    from kicad_mcp.cloud_write_contract import LocalWriteDeniedError

    try:
        issuer = load_pinned_windows_write_issuer_key(existing.record_id)
    except LocalWriteDeniedError:
        raise typer.BadParameter(
            "Native edits require an owner-pinned Cloud write issuer. "
            "First run cloud trust-write-issuer with a verified public key."
        ) from None

    try:
        prepare_owner_windows_write_marker_directory()
    except LocalWriteDeniedError:
        raise typer.BadParameter(
            "Protected replay storage is unavailable. No native edits were enabled."
        ) from None

    if remember:
        from kicad_mcp.cloud_windows_write_preference import remember_owner_native_write

        try:
            remember_owner_native_write(existing.record_id, existing.project_id)
        except Exception:
            raise typer.BadParameter(
                "Could not save the owner-only local editing preference. "
                "No native write session was started."
            ) from None
    return issuer


def _restore_previously_enabled_background_connector(
    project: WindowsRegisteredProject | None,
) -> None:
    """Restore the same owner's read-only task only after a foreground handoff."""
    if project is None:
        return
    from kicad_mcp.cloud_windows_connector import local_state, selected_project
    from kicad_mcp.cloud_windows_task_scheduler import enable_windows_connector

    try:
        if local_state() == _LOCAL_CONNECTOR_READY_STATE and selected_project() == project:
            enable_windows_connector(project, owner_confirm=lambda _project: True)
            typer.echo(
                "Previous read-only background Connector restored "
                "(Cloud connection not yet verified)."
            )
        else:
            typer.echo(
                "Previous background Connector was not restored because "
                "the local project or connection setting changed.",
                err=True,
            )
    except (OSError, ValueError, RuntimeError):
        typer.echo(
            "The previous read-only background Connector could not be restored. "
            "Run cloud status, then cloud reconnect from the owner terminal.",
            err=True,
        )
        raise typer.Exit(code=4) from None


def _call_with_owner_connector[**Args, Result](
    fn: Callable[Args, Result], *args: Args.args, **kwargs: Args.kwargs
) -> Result:
    """Protect Cloud changes with the device owner's exclusive process mutex."""
    try:
        with owner_connector_instance():
            return fn(*args, **kwargs)
    except (CloudConnectorAlreadyRunningError, CloudConnectorLockUnavailableError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from None


def _show_remote_session_banner(
    origin: str,
    project_name: str,
    *,
    enable_write: bool,
    remember_native_write: bool,
    allow_native_drc: bool,
) -> None:
    """Describe actual session mode without asserting unverified Cloud access."""
    typer.secho("\n  KiCad MCP Pro  /  Cloud Connector", fg=typer.colors.MAGENTA, bold=True)
    typer.echo(f"  Device project  {project_name}")
    typer.echo(f"  Cloud           {origin}")
    if _BACKGROUND_CONNECTOR_HANDOFF.get() is not None:
        typer.echo(
            "  Ctrl+C closes this foreground session; the previous read-only "
            "background Connector resumes."
        )
    else:
        typer.echo("  Keep this terminal open; press Ctrl+C to disconnect.")
    typer.echo("  Add Project opens Windows Explorer on this computer.")
    typer.secho("  " + _cloud_console_glyph("\u2500" * 48, "-" * 48), fg=typer.colors.BRIGHT_BLACK)
    if enable_write:
        typer.echo(
            "Signed native PCB editing requested for this foreground session"
            + (
                " (remembered for this paired project)."
                if remember_native_write
                else " (owner-approved local preference)."
            )
            + " Not active until the signed Connector connects. "
            + "Cloud still requires separate client and project edit permission."
        )
    if allow_native_drc:
        typer.echo(
            "Read-only native DRC allowed for this foreground session only. "
            "Cloud still requires a separate project diagnostic grant. "
            "The original KiCad files remain untouched."
        )


def _single_owner_cloud_remote[**Args, Result](
    fn: Callable[Args, Result],
) -> Callable[Args, Result]:
    """Secure owner changes and restore any previously approved background task."""

    @wraps(fn)
    def guarded(*args: Args.args, **kwargs: Args.kwargs) -> Result:
        token = _BACKGROUND_CONNECTOR_HANDOFF.set(None)
        try:
            return _call_with_owner_connector(fn, *args, **kwargs)
        finally:
            # Restore only after the foreground owner mutex is released.
            try:
                _restore_previously_enabled_background_connector(
                    _BACKGROUND_CONNECTOR_HANDOFF.get()
                )
            finally:
                _BACKGROUND_CONNECTOR_HANDOFF.reset(token)

    return guarded


def _repair_remote_device(origin: str, alias: str | None, no_browser: bool) -> None:
    from kicad_mcp.cloud_windows_device_bootstrap import repair_device_only
    from kicad_mcp.cloud_windows_task_scheduler import stop_and_remove_owner_task

    try:
        repair_device_only(
            origin=origin,
            alias=_resolve_device_alias(alias),
            approval=lambda page, challenge, code: _perform_approval(
                page, challenge, code, no_browser
            ),
            stop_previous=stop_and_remove_owner_task,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        raise typer.BadParameter(
            "Device repair could not be completed safely. Review Cloud Devices before retrying."
        ) from exc
    typer.echo(
        "Device paired. No project was added. Start cloud again, then use Add Project in Devices."
    )


def _trust_managed_edit(existing: WindowsRegisteredProject, origin: str, interactive: bool) -> None:
    if not interactive or origin != DEFAULT_CLOUD_ORIGIN:
        raise typer.BadParameter(
            "Cloud-managed editing requires the official Cloud and owner terminal."
        )
    from kicad_mcp.cloud_windows_write_issuer import trust_bundled_owner_cloud_issuer
    from kicad_mcp.cloud_write_contract import LocalWriteDeniedError

    try:
        trust_bundled_owner_cloud_issuer(existing.record_id, origin=origin)
    except LocalWriteDeniedError:
        raise typer.BadParameter(
            "Cloud editing cannot start: the official issuer identity could not be verified. "
            "Existing trust was not replaced. Retry setup after the issue is resolved."
        ) from None


def _run_remote_connector(
    origin: str, enable_write: bool, trusted_issuer: Ed25519PublicKey | None, allow_native_drc: bool
) -> None:
    from kicad_mcp.cloud_windows_connector import CloudOwnerReapprovalRequiredError, run_connector

    def show_status(value: str) -> None:
        _display_cloud_status(value, origin)

    import asyncio

    try:
        if enable_write:
            run = partial(
                run_connector,
                stop=asyncio.Event(),
                status_callback=show_status,
                allow_native_write=True,
                issuer_key=trusted_issuer,
                allow_native_drc=allow_native_drc,
            )
        elif allow_native_drc:
            run = partial(
                run_connector,
                stop=asyncio.Event(),
                status_callback=show_status,
                allow_native_drc=True,
            )
        else:
            run = partial(run_connector, stop=asyncio.Event(), status_callback=show_status)
        asyncio.run(_windows_update_session(origin, run))
    except CloudOwnerReapprovalRequiredError:
        raise typer.Exit(code=3) from None
    except KeyboardInterrupt:
        if _BACKGROUND_CONNECTOR_HANDOFF.get() is not None:
            typer.echo("\nForeground session closed; restoring previous read-only Connector.")
        else:
            typer.echo("\nDisconnected. Pairing stays saved; run cloud connect to return.")


@cloud_app.command("remote")
@_single_owner_cloud_remote
def remote(
    browse: Annotated[bool, typer.Option("--browse", help="Choose a local KiCad project.")] = False,
    project_dir: Annotated[
        Path | None, typer.Option("--project-dir", "-p", help="Local KiCad project directory.")
    ] = None,
    cloud_origin: Annotated[
        str, typer.Option("--cloud-origin", help="Trusted HTTPS Cloud origin.")
    ] = DEFAULT_CLOUD_ORIGIN,
    no_browser: Annotated[
        bool,
        typer.Option("--no-browser", help="Print the pairing URL instead of opening a browser."),
    ] = False,
    allow_native_drc: Annotated[
        bool,
        typer.Option(
            "--allow-native-drc",
            help="Opt in to read-only native DRC counts for this foreground session only.",
        ),
    ] = False,
    allow_native_write: Annotated[
        bool,
        typer.Option(
            "--enable-native-write",
            help=(
                "Owner opt-in to signed PCB edits in this foreground session only. "
                "Requires a trusted issuer plus separate Cloud OAuth/project grants."
            ),
        ),
    ] = False,
    remember_native_write: Annotated[
        bool,
        typer.Option(
            "--remember-native-write",
            help=(
                "Remember this paired project's local editing opt-in for future "
                "interactive foreground sessions. Revoke with cloud forget-native-write."
            ),
        ),
    ] = False,
    repair_device: Annotated[
        bool,
        typer.Option(
            "--repair-device",
            help=(
                "Browser-approve a replacement only for a missing or revoked "
                "Cloud device; preserve old keys and project files."
            ),
        ),
    ] = False,
    alias: Annotated[
        str | None,
        typer.Option("--alias", help="Display name for a new computer pairing."),
    ] = None,
) -> None:
    """Pair once; keep a verified foreground Cloud connection open."""
    interactive = _verify_remote_foreground_options(
        browse,
        project_dir,
        repair_device,
        allow_native_drc,
        allow_native_write or remember_native_write,
    )
    origin = _verified_origin(cloud_origin)
    from kicad_mcp.cloud_windows_local_selection import inspect_owner_selected_project

    if repair_device:
        if (
            browse
            or project_dir is not None
            or allow_native_drc
            or allow_native_write
            or remember_native_write
        ):
            raise typer.BadParameter(
                "Device repair cannot be combined with project or native edit options."
            )
        _repair_remote_device(origin, alias, no_browser)
        return
    existing = _select_remote_project(origin, browse, project_dir, no_browser, alias=alias)
    if existing is None:
        return
    if existing.origin != origin:
        raise typer.BadParameter("This device is paired with a different Cloud site.")

    managed_edit = _CLOUD_MANAGED_EDIT.get()
    if managed_edit:
        _trust_managed_edit(existing, origin, interactive)

    enable_write = _owner_native_write_enabled(
        existing,
        interactive=interactive,
        requested=managed_edit or allow_native_write or remember_native_write,
    )
    trusted_issuer = _trusted_owner_write_issuer(
        existing, enabled=enable_write, remember=remember_native_write
    )

    _prepare_remote_connector(existing, interactive)
    selected = inspect_owner_selected_project(existing)
    _show_remote_session_banner(
        origin,
        selected.filename_stem,
        enable_write=enable_write,
        remember_native_write=remember_native_write,
        allow_native_drc=allow_native_drc,
    )

    _run_remote_connector(origin, enable_write, trusted_issuer, allow_native_drc)


@cloud_app.command("undo")
def undo_remote_edit(
    snapshot_id: Annotated[
        str | None, typer.Argument(help="Snapshot to restore; the latest edit when omitted.")
    ] = None,
    show: Annotated[bool, typer.Option("--list", help="List the edits that can be undone.")] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Restore even if files changed again afterwards.")
    ] = False,
) -> None:
    """Undo a remote edit by restoring the backup taken before it."""
    if not _owner_terminal():
        raise typer.BadParameter("Undo requires an interactive owner terminal.")
    from datetime import datetime

    from kicad_mcp import cloud_write_snapshots as snapshots

    root = snapshots.default_snapshot_root()
    entries = snapshots.list_snapshots(root)
    if show:
        if not entries:
            typer.echo("There is nothing to undo.")
        for entry in entries:
            when = datetime.fromtimestamp(entry.created_unix_ms / 1000).strftime("%Y-%m-%d %H:%M")
            state = "" if entry.complete else "  (interrupted)"
            typer.echo(f"{entry.snapshot_id}  {when}  {entry.tool_name}{state}")
            typer.echo(f"    {entry.project_dir}: {', '.join(entry.changed) or 'no changes yet'}")
        return
    if snapshot_id is None:
        chosen = next((entry for entry in entries if entry.complete), None)
        if chosen is None:
            typer.echo("There is nothing to undo. Use --list to see interrupted edits.")
            raise typer.Exit(1)
    else:
        chosen = next((entry for entry in entries if entry.snapshot_id == snapshot_id), None)
        if chosen is None:
            typer.echo("No snapshot has that id. Use --list to see them.")
            raise typer.Exit(1)
    typer.echo(f"Edit by {chosen.tool_name} in {chosen.project_dir}")
    for name in chosen.changed:
        typer.echo(f"  {name}")
    typer.echo("Close KiCad first, so it does not overwrite the restored files.")
    typer.confirm("Restore these files?", abort=True)
    try:
        restored = snapshots.restore_snapshot(root, chosen.snapshot_id, force=force)
    except snapshots.SnapshotConflictError as exc:
        typer.echo("These files changed again after the edit:")
        for name in exc.files:
            typer.echo(f"  {name}")
        typer.echo("Nothing was restored. Add --force to overwrite them with the backup.")
        raise typer.Exit(1) from None
    except snapshots.SnapshotError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1) from None
    typer.echo(f"Restored {len(restored)} file(s).")


@cloud_app.command("forget-native-write")
def forget_native_write() -> None:
    """Revoke this user's remembered native-write choice for the paired project."""
    if not _is_windows() or not _owner_terminal():
        raise typer.BadParameter(
            "Only the interactive Windows device owner can change local editing preferences."
        )
    from kicad_mcp.cloud_windows_connector import selected_project
    from kicad_mcp.cloud_windows_write_preference import forget_owner_native_write
    from kicad_mcp.cloud_write_contract import LocalWriteDeniedError

    existing = selected_project()
    if existing is None:
        raise typer.BadParameter("No locally paired computer and project were found.")
    try:
        forget_owner_native_write(existing.record_id, existing.project_id)
    except LocalWriteDeniedError:
        raise typer.BadParameter(
            "Saved editing preference could not be verified. No permission was changed."
        ) from None
    typer.echo(
        "Saved native editing is off for the next Connector session. "
        "Stop any currently running editing Connector to end its current write access."
    )


@cloud_app.command()
def login(
    cloud_origin: str = typer.Option(
        DEFAULT_CLOUD_ORIGIN, "--cloud-origin", help="Trusted HTTPS Cloud origin."
    ),
    no_browser: bool = typer.Option(
        False, "--no-browser", help="Display the login URL without launching a browser."
    ),
    web_only: bool = typer.Option(
        False, "--web-only", help="Sign in without connecting CLI management."
    ),
) -> None:
    """Sign in once in the browser and enable Cloud management in this CLI."""
    origin = _verified_origin(cloud_origin)
    if not web_only:
        from kicad_mcp.cloud_owner_management import CloudManagementError, authorize

        try:
            authorize(origin, no_browser=no_browser)
        except CloudManagementError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from exc
        typer.echo("To connect a KiCad device, run: kicad-mcp-pro cloud setup")
        return
    url = origin + "/sign-in"
    typer.echo(f"Cloud sign-in: {url}")
    if not no_browser:
        try:
            opened = webbrowser.open(url, new=2, autoraise=True)
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            typer.echo("Open the link above in your preferred browser.")
    typer.echo("Sign in or create your Cloud account with an available provider.")
    typer.echo("Browser login does not grant device or project access.")
    typer.echo("To pair this computer, run: kicad-mcp-pro cloud setup (or cloud connect)")


def _connect_windows_foreground(
    origin: str,
    alias: str,
    project_dir: Path | None,
    no_browser: bool,
    new_device: bool,
    allow_native_write: bool = False,
) -> None:
    """Pair only when requested, then use one visible owner-controlled session."""
    if new_device and allow_native_write:
        raise typer.BadParameter(
            "Pair a new computer with read-only access first; "
            "native edits require a separate opt-in."
        )
    if new_device:
        from kicad_mcp.cloud_windows_user_cli import setup_windows

        # A new owner-approved identity must remain a foreground process,
        # never silently create another Task Scheduler background service.
        setup_windows(
            origin=origin,
            alias=_resolve_device_alias(alias),
            project_dir=project_dir,
            browse=project_dir is None,
            new_device=True,
            approval=lambda page, challenge, code: _perform_approval(
                page, challenge, code, no_browser
            ),
            picker=_browse_local_project_folder,
            owner_terminal=_owner_terminal,
            start_background=False,
        )
    remote(
        browse=False,
        project_dir=project_dir,
        cloud_origin=origin,
        no_browser=no_browser,
        allow_native_drc=False,
        allow_native_write=allow_native_write,
        repair_device=False,
        alias=None if alias == _DEFAULT_DEVICE_ALIAS else alias,
    )


def _validate_posix_connect_options(enable_native_write: bool, project_dir: Path | None) -> None:
    """Reject unsupported options before inspecting or changing local registration."""
    if enable_native_write:
        raise typer.BadParameter("Native Cloud editing is currently supported only on Windows.")
    if project_dir is not None:
        raise typer.BadParameter("Use cloud setup --project-dir to register a local KiCad project.")


def _recover_registered_posix_device(
    root: Path,
    origin: str,
    alias: str,
    approval: Callable[[str, str, str], None],
    existing: dict[str, str],
) -> bool:
    from kicad_mcp.cloud_posix_device_bootstrap import recover_missing_project

    if recover_missing_project(root, existing):
        typer.echo("Cloud project removed. Keeping this device and its remaining projects.")
        return True
    from kicad_mcp.cloud_posix_replacement import recover_device

    if recover_device(root, origin, alias, approval):
        typer.echo("Device restored. Use Add Project after Online appears.")
        return True
    typer.echo(
        "Cloud did not confirm a replacement is needed. Existing registration kept.",
        err=True,
    )
    return False


def _connect_registered_posix_device(
    root: Path,
    origin: str,
    new_device: bool,
    alias: str,
    approval: Callable[[str, str, str], None],
) -> bool:
    """Reuse a registered device, never silently replace its signing identity."""
    from kicad_mcp.cloud_registered_pilot import _single_registered_identity

    try:
        existing = _single_registered_identity(root)
    except (OSError, ValueError) as exc:
        raise typer.BadParameter("Existing Cloud registration needs local repair.") from exc
    if existing["cloudOrigin"] != origin:
        raise typer.BadParameter("A different Cloud origin is already registered.")
    if new_device:
        typer.echo(
            "Starting a distinct browser-approved device pairing. "
            "Existing registration and keys will be preserved."
        )
        return False
    if _owner_terminal():
        try:
            _run_posix_foreground(existing)
        except typer.Exit as exc:
            if exc.exit_code != 3:
                raise
            if _recover_registered_posix_device(root, origin, alias, approval, existing):
                return False
            raise
        return True
    typer.echo("A private local registration exists for this Cloud origin.")
    typer.echo("Cloud enrollment has NOT been verified for this registration.")
    typer.echo(f"Check your enrolled devices at {origin}/devices.")
    typer.echo(
        "If the device is missing, run cloud connect --new-device "
        "from an interactive owner terminal."
    )
    typer.echo("The existing local registration and keys were not changed.")
    return True


def _resume_posix_replacement(
    root: Path, origin: str, device_alias: str, approval: Callable[[str, str, str], None]
) -> None:
    from kicad_mcp.cloud_posix_replacement import recover_device

    try:
        if recover_device(root, origin, device_alias, approval):
            typer.echo("Device recovery resumed. Use Add Project after Online appears.")
    except (OSError, ValueError, RuntimeError) as exc:
        raise typer.BadParameter(
            "Saved device recovery could not be resumed. Existing files kept."
        ) from exc


def _connect_posix_device_only(
    root: Path, origin: str, device_alias: str, approval: Callable[[str, str, str], None]
) -> None:
    from kicad_mcp.cloud_posix_device_bootstrap import connect_device_only
    from kicad_mcp.cloud_posix_initial_enrollment import JOURNAL
    from kicad_mcp.cloud_posix_recovery import inspect_unbound_device

    # Pending enrollment can legitimately contain a key without an owner binding.
    # The locked bootstrap validates the journal and exact key before any request.
    if not os.path.lexists(root / JOURNAL):
        try:
            inspect_unbound_device(root, origin)
        except (OSError, ValueError) as exc:
            raise typer.BadParameter(
                "Existing device keys require registration repair. Run cloud status."
            ) from exc

    try:
        record = connect_device_only(
            root,
            origin,
            device_alias,
            approval,
            lambda value: _display_cloud_status(value, origin),
        )
    except (OSError, ValueError, RuntimeError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    if record is not None:
        _run_posix_foreground(record)


def _pair_explicit_device(origin: str, alias: str, no_browser: bool) -> None:
    from kicad_mcp.cloud_pair import main as pair

    pairing_args = ["--cloud-origin", origin, "--alias", alias, "--begin-pairing"]
    if no_browser:
        pairing_args.append("--no-browser")
    result = pair(pairing_args)
    if result:
        raise typer.Exit(result)
    typer.echo("Device pairing completed; the new device remains disabled by default.")
    typer.echo(
        "In Cloud Devices, explicitly enable the device and create a read-only project. "
        "The owner-private local project registry must also reference that new "
        "device, project and signing key before enabling the Connector."
    )
    typer.echo("Pairing alone does not enable the persistent Connector or project access.")


@cloud_app.command()
def connect(
    alias: str = typer.Option(
        _DEFAULT_DEVICE_ALIAS, "--alias", help="Display name for this new device."
    ),
    cloud_origin: str = typer.Option(
        DEFAULT_CLOUD_ORIGIN, "--cloud-origin", help="Trusted HTTPS Cloud origin."
    ),
    new_device: bool = typer.Option(
        False,
        "--new-device",
        help="Pair a distinct new device after browser approval, preserving existing local keys.",
    ),
    enable_native_write: bool = typer.Option(
        False,
        "--enable-native-write",
        help="Use owner-pinned issuer for signed native edits in this terminal only.",
    ),
    project_dir: Annotated[
        Path | None,
        typer.Option("--project-dir", "-p", help="Select a local KiCad project on Windows."),
    ] = None,
    no_browser: Annotated[
        bool,
        typer.Option(
            "--no-browser", help="Print Cloud owner pairing URL without opening a browser."
        ),
    ] = False,
) -> None:
    """Connect a registered device in a visible terminal or pair a new device."""
    if not alias or len(alias) > 80 or any(ord(char) < 32 for char in alias):
        raise typer.BadParameter("Device name must be 1 to 80 printable characters.")
    origin = _verified_origin(cloud_origin)
    if _is_windows():
        _connect_windows_foreground(
            origin, alias, project_dir, no_browser, new_device, enable_native_write
        )
        return
    _validate_posix_connect_options(enable_native_write, project_dir)
    _require_local_pairing_storage()
    from kicad_mcp.cloud_local_registry import default_registry_root

    root = default_registry_root()
    from kicad_mcp.cloud_posix_replacement import pending_replacement

    device_alias = _resolve_device_alias(None if alias == _DEFAULT_DEVICE_ALIAS else alias)

    def approval(page: str, challenge: str, code: str) -> None:
        _perform_approval(page, challenge, code, no_browser)

    if not new_device and _owner_terminal() and pending_replacement(root):
        _resume_posix_replacement(root, origin, device_alias, approval)
    folder = root / "projects"
    try:
        has_registration = folder.exists() and any(folder.iterdir())
    except OSError as exc:
        raise typer.BadParameter("Unable to inspect existing Cloud registration.") from exc
    if has_registration:
        if _connect_registered_posix_device(root, origin, new_device, device_alias, approval):
            return
        has_registration = folder.exists() and any(folder.iterdir())

    if not has_registration and not new_device and _owner_terminal():
        _connect_posix_device_only(root, origin, device_alias, approval)
        return

    _pair_explicit_device(origin, alias, no_browser)


@cloud_app.command("trust-write-issuer")
def trust_write_issuer(
    public_key_file: Annotated[
        Path,
        typer.Option(
            "--public-key-file",
            help="Owner-obtained, independently verified Ed25519 issuer PUBLIC key PEM file.",
        ),
    ],
    sha256: Annotated[
        str,
        typer.Option(
            "--sha256",
            help="Independently verified SHA-256 fingerprint of Ed25519 SPKI (64 hex chars).",
        ),
    ],
    cloud_origin: Annotated[
        str, typer.Option("--cloud-origin", help="Trusted HTTPS Cloud origin.")
    ] = DEFAULT_CLOUD_ORIGIN,
) -> None:
    """Trust an owner-approved write issuer; never enable a project grant by itself."""
    if not _is_windows() or not _owner_terminal():
        raise typer.BadParameter(
            "Write issuer trust requires an interactive Windows owner terminal."
        )
    from kicad_mcp.cloud_windows_connector import selected_project
    from kicad_mcp.cloud_windows_write_issuer import trust_owner_windows_write_issuer
    from kicad_mcp.cloud_windows_write_marker import prepare_owner_windows_write_marker_directory
    from kicad_mcp.cloud_write_contract import LocalWriteDeniedError

    existing = selected_project()
    if existing is None or existing.origin != _verified_origin(cloud_origin):
        raise typer.BadParameter("First pair this computer with the trusted Cloud site.")
    try:
        if public_key_file.is_symlink() or not public_key_file.is_file():
            raise OSError("issuer file is not an ordinary file")
        if not 80 <= public_key_file.stat().st_size <= 512:
            raise OSError("issuer file size is invalid")
        pem = public_key_file.read_bytes()
        prepare_owner_windows_write_marker_directory()
        trust_owner_windows_write_issuer(existing.record_id, pem, expected_spki_sha256=sha256)
    except (OSError, LocalWriteDeniedError):
        raise typer.BadParameter(
            "Issuer public key or independently verified fingerprint is invalid, "
            "or a different issuer is already trusted. Nothing was enabled."
        ) from None
    typer.echo(
        "Issuer public key pinned to this Windows owner identity. "
        "To opt in locally, run cloud connect --enable-native-write. "
        "Cloud also requires explicit OAuth and per-project edit permission."
    )


def _resolve_device_alias(alias: str | None) -> str:
    if not alias:
        try:
            host = socket.gethostname() or ""
        except OSError:
            host = ""
        clean_host = re.sub(r"[^A-Za-z0-9 ._-]", "", host).strip(" ._-")
        candidate = f"{clean_host} KiCad"[:64] if clean_host else _DEFAULT_DEVICE_ALIAS
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}", candidate):
            return _DEFAULT_DEVICE_ALIAS
        return candidate
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}", alias):
        raise typer.BadParameter("Device alias must be 1 to 64 alphanumeric characters.")
    return alias


def _require_empty_posix_key_registry(root: Path) -> None:
    """Never silently enroll a duplicate when an earlier pairing left keys."""
    try:
        keys = root / "keys"
        if keys.is_symlink() or (keys.exists() and any(keys.iterdir())):
            raise typer.BadParameter(
                "Existing device keys require registration repair. "
                "Run cloud setup in your owner terminal."
            )
    except OSError as exc:
        raise typer.BadParameter(
            "Unable to inspect existing device keys. Run cloud status."
        ) from exc


def _recover_posix_setup(
    root: Path, origin: str, directory: Path, stem: str
) -> dict[str, str] | None:
    from kicad_mcp.cloud_posix_recovery import recover_unbound_project

    def confirm(binding: dict[str, str]) -> bool:
        typer.echo(f"Existing device: {binding['deviceId']} ({origin})")
        typer.echo(f"Local project: {directory} ({stem})")
        typer.echo(
            "Registering this project can reactivate the device and managed read access in Cloud."
        )
        typer.echo("No new device key will be created; Cloud client grants remain separate.")
        return typer.confirm("Restore this project using the existing device?", default=False)

    try:
        return recover_unbound_project(root, origin, directory, stem, confirm)
    except (OSError, ValueError, RuntimeError) as exc:
        raise typer.BadParameter(
            "Existing device keys could not be recovered. Check Cloud Devices and cloud status; "
            "local keys were not replaced."
        ) from exc


def _run_posix_foreground(record: dict[str, str]) -> None:
    from kicad_mcp.cloud_managed_connector import run_foreground

    if record["cloudOrigin"] == DEFAULT_CLOUD_ORIGIN:
        typer.echo("Starting Cloud Connector; keep this terminal open.")
        typer.echo("Cloud project Edit grants control signed editing in supported sessions.")
    else:
        typer.echo("Starting read-only Cloud Connector; keep this terminal open.")
    typer.echo("Press Ctrl+C to disconnect. Cloud owner grants still apply.")
    result = run_foreground(record)
    if result:
        raise typer.Exit(result)


def _explicit_setup_selection(
    browse: bool, project_dir: Path | None, selected: tuple[Path, str]
) -> tuple[Path, str] | None:
    """A user-chosen folder must match its existing Cloud project registration."""
    if browse or project_dir is not None or not _has_kicad_project_files(Path.cwd()):
        return selected
    return None


def _try_reconnect_existing(root: Path, origin: str, selected: tuple[Path, str] | None) -> bool:
    """Resume old registration, but honor an explicitly selected project."""
    projects_dir = root / "projects"
    try:
        has_registration = any(projects_dir.iterdir())
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise typer.BadParameter(
            "Unable to inspect existing Cloud registration. Run cloud status."
        ) from exc
    if not has_registration:
        return False

    from kicad_mcp.cloud_registered_pilot import _single_registered_identity

    try:
        existing = _single_registered_identity(root)
    except Exception as exc:
        raise typer.BadParameter(
            "Existing Cloud registration needs local repair. Run cloud status."
        ) from exc
    if existing["cloudOrigin"] != origin:
        raise typer.BadParameter(
            "A different Cloud origin is already registered. Run cloud status."
        )
    if selected is not None:
        directory, stem = selected
        if existing.get("directory") != str(directory) or existing.get("filenameStem") != stem:
            raise typer.BadParameter(
                "You selected a different local project from the existing Cloud registration. "
                "No changes made. Run cloud status to review the registered project; "
                "switching projects requires a separate owner-approved action."
            )
    key_file = root / "keys" / f"{existing['keySlot']}.pem"
    if not key_file.is_file():
        raise typer.BadParameter(
            "Existing Cloud registration is missing its signing key. Run cloud status."
        )

    typer.echo("Found valid existing Cloud device and project registration:")
    typer.echo(f"  Device ID:  {existing['deviceId']}")
    typer.echo(f"  Project ID: {existing['projectId']}")
    typer.echo(f"  Directory:  {existing['directory']} ({existing['filenameStem']})")

    if _owner_terminal():
        _run_posix_foreground(existing)
        return True

    from kicad_mcp.cloud_managed_connector import _status

    try:
        current_status = _status()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        current_status = "Unavailable"
    if current_status == "Off":
        typer.echo("Starting Cloud Connector...")
        current_status = _start_connector()
    typer.echo(f"Connector Status: {current_status}")
    typer.echo(f"Cloud web panel:  {origin}/devices")
    if current_status not in ("Connected", "Connecting"):
        typer.echo(
            "Existing registration preserved; Connector needs attention. "
            "Run cloud status before retrying cloud reconnect on a supported platform.",
            err=True,
        )
        raise typer.Exit(1)
    return True


def _perform_approval(page: str, challenge: str, code: str, no_browser: bool) -> None:
    review_url = f"{page}#challenge={challenge}&code={code}"
    typer.echo("\n" + "=" * 60)
    typer.echo("KiCad MCP Pro Cloud - Device Authorization")
    typer.echo(f"Pairing verification code: {code}")
    typer.echo("=" * 60)
    if not no_browser:
        opened = False
        try:
            opened = webbrowser.open(review_url, new=2, autoraise=True)
        except (OSError, webbrowser.Error):
            opened = False
        if opened:
            typer.echo("Browser opened for approval. Please confirm the pairing code matches.")
        else:
            typer.echo(f"Open this approval link in your signed-in browser:\n  {review_url}")
    else:
        typer.echo(f"Open this approval link in your signed-in browser:\n  {review_url}")
    typer.echo("Waiting for approval in browser...")


def _start_connector() -> str:
    try:
        from kicad_mcp.cloud_managed_connector import _enable, _status

        _enable()
        for _ in range(5):
            time.sleep(1)
            connector_state = _status()
            if connector_state in ("Connected", "Connecting"):
                return connector_state
        return _status()
    except Exception as exc:
        # An enabled marker is not an executable Connector. Never tell users
        # that Cloud access is ready when the service failed to start.
        typer.echo(f"Cloud Connector could not start: {type(exc).__name__}.", err=True)
        typer.echo(
            "Device registration was not rolled back; check cloud status "
            "before retrying cloud enable.",
            err=True,
        )
        return "Unavailable"


def _enroll_new_posix_project(
    root: Path,
    origin: str,
    device_alias: str,
    target_dir: Path,
    stem: str,
    no_browser: bool,
    new_device: bool,
) -> dict[str, str]:
    from kicad_mcp.cloud_managed_connector import (
        ConnectorAlreadyRunningError,
        _connector_session_lock,
    )

    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        with _connector_session_lock(root):
            if not new_device:
                _require_empty_posix_key_registry(root)
                projects = root / "projects"
                if projects.is_symlink() or (projects.exists() and any(projects.iterdir())):
                    raise typer.BadParameter("Registration changed. Retry cloud setup.")
            return _enroll_posix_project_locked(
                root, origin, device_alias, target_dir, stem, no_browser
            )
    except ConnectorAlreadyRunningError as exc:
        raise typer.BadParameter(str(exc)) from exc
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(
            "Unable to safely register the local project. Run cloud status."
        ) from exc


def _enroll_posix_project_locked(
    root: Path,
    origin: str,
    device_alias: str,
    target_dir: Path,
    stem: str,
    no_browser: bool,
) -> dict[str, str]:
    keys_dir = root / "keys"
    keys_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(keys_dir, 0o700)

    slot = str(uuid.uuid4())
    keyfile = keys_dir / f"{slot}.pem"

    from kicad_mcp.cloud_pair import CloudPairingError, enroll, register_device_project
    from kicad_mcp.cloud_pair_keys import _read_owner_binding

    try:
        device_id, fingerprint = enroll(
            origin,
            device_alias,
            keyfile,
            lambda page, chal, code: _perform_approval(page, chal, code, no_browser),
        )
    except CloudPairingError as exc:
        raise typer.BadParameter("Device pairing failed or was denied.") from exc

    bound = _read_owner_binding(keyfile)
    owner_sub = bound.get("ownerSub")
    if not owner_sub:
        raise typer.BadParameter("Owner identity missing from device binding.")

    typer.echo(f"\nDevice paired: {device_id} (Fingerprint: {fingerprint[:16]}...)")
    typer.echo(f"Registering KiCad project {stem} on Cloud...")

    try:
        project_res = register_device_project(origin, keyfile, alias=stem)
    except CloudPairingError as exc:
        raise typer.BadParameter("Project registration failed on Cloud.") from exc

    project_id = str(project_res["projectId"])
    typer.echo(f"Project registered on Cloud: {project_id}")

    new_record = {
        "ownerSub": owner_sub,
        "cloudOrigin": origin,
        "deviceId": device_id,
        "projectId": project_id,
        "keySlot": slot,
        "directory": str(target_dir),
        "filenameStem": stem,
    }
    _write_project_record(root, new_record)
    return new_record


def _resume_unbound_posix_device(root: Path, origin: str, directory: Path, stem: str) -> bool:
    """Recover only from the owner terminal; caller otherwise stays default-off."""
    if not _owner_terminal():
        return False
    recovered = _recover_posix_setup(root, origin, directory, stem)
    if recovered is None:
        return False
    _run_posix_foreground(recovered)
    return True


@cloud_app.command()
def setup(
    project_dir: Annotated[
        Path | None,
        typer.Option(
            "--project-dir",
            "-p",
            help="KiCad project directory; otherwise use current project or choose a folder.",
        ),
    ] = None,
    browse: Annotated[
        bool,
        typer.Option(
            "--browse",
            help="Choose a local KiCad project folder using a native desktop dialog.",
        ),
    ] = False,
    alias: Annotated[
        str | None,
        typer.Option(
            "--alias",
            help="Display name for this device in Cloud (defaults to hostname or 'My computer').",
        ),
    ] = None,
    cloud_origin: Annotated[
        str,
        typer.Option(
            "--cloud-origin",
            help="Trusted HTTPS Cloud origin.",
        ),
    ] = DEFAULT_CLOUD_ORIGIN,
    no_browser: Annotated[
        bool,
        typer.Option(
            "--no-browser",
            help="Display pairing URL without launching a browser.",
        ),
    ] = False,
    new_device: Annotated[
        bool,
        typer.Option(
            "--new-device",
            help="Pair a distinct new device even if a valid local pairing exists.",
        ),
    ] = False,
) -> None:
    """Pair a device, register a project, and start the local Connector."""
    origin = _verified_origin(cloud_origin)
    if browse and project_dir is not None:
        raise typer.BadParameter("Choose either --browse or --project-dir, not both.")
    device_alias = _resolve_device_alias(alias)
    if _is_windows():
        from kicad_mcp.cloud_windows_user_cli import setup_windows

        setup_windows(
            origin=origin,
            alias=device_alias,
            project_dir=project_dir,
            browse=browse,
            new_device=new_device,
            approval=lambda page, challenge, code: _perform_approval(
                page, challenge, code, no_browser
            ),
            picker=_browse_local_project_folder,
            owner_terminal=_owner_terminal,
        )
        return
    _require_local_pairing_storage()
    if _is_macos() and not _owner_terminal():
        typer.echo("No device or project was registered.", err=True)
        raise typer.BadParameter("macOS Cloud setup requires an interactive owner terminal.")
    selected = _select_setup_project_directory(browse, project_dir)
    target_dir, stem = _discover_kicad_project(selected)

    from kicad_mcp.cloud_local_registry import default_registry_root

    root = default_registry_root()

    if not new_device:
        chosen_project = _explicit_setup_selection(browse, project_dir, (target_dir, stem))
        if _try_reconnect_existing(root, origin, chosen_project):
            return
        if _resume_unbound_posix_device(root, origin, target_dir, stem):
            return
        _require_empty_posix_key_registry(root)

    new_record = _enroll_new_posix_project(
        root, origin, device_alias, target_dir, stem, no_browser, new_device
    )
    device_id, project_id = new_record["deviceId"], new_record["projectId"]
    if _owner_terminal():
        typer.echo(f"Device and project registered. Review access at {origin}/devices.")
        _run_posix_foreground(new_record)
        return
    connector_state = _start_connector()

    typer.echo("\n" + "=" * 60)
    typer.echo(
        "KiCad MCP Pro Cloud Setup Complete!"
        if connector_state in ("Connected", "Connecting")
        else "KiCad MCP Pro Cloud device registered; Connector needs attention"
    )
    typer.echo("=" * 60)
    typer.echo(f"Cloud Origin:    {origin}")
    typer.echo(f"Device:          {device_alias} ({device_id}) [Review access in Cloud]")
    typer.echo(f"Project:         {stem} ({project_id})")
    typer.echo(f"Local Directory: {target_dir}")
    typer.echo(f"Connector:       {connector_state}")
    typer.echo(f"Web Dashboard:   {origin}/devices")
    typer.echo("AI Client Access: Requires separate Cloud owner approval")
    typer.echo("=" * 60 + "\n")
    if connector_state not in ("Connected", "Connecting"):
        raise typer.Exit(1)


@cloud_app.command("register-project")
def register_project(
    owner_sub: str = typer.Option(
        ..., "--owner-sub", help="Account ID from signed-in Cloud Devices."
    ),
    device_id: str = typer.Option(
        ..., "--device-id", help="Device ID from signed-in Cloud Devices."
    ),
    project_id: str = typer.Option(
        ..., "--project-id", help="Project ID from signed-in Cloud Devices."
    ),
) -> None:
    """Explicitly associate a paired Cloud project with your existing local folder."""
    if not _owner_terminal():
        raise typer.BadParameter("Run this from your own interactive terminal.")
    from kicad_mcp.cloud_pair_keys import LocalApprovalDeniedError
    from kicad_mcp.cloud_registration_handoff import (
        activate_handoff,
        default_registry_root,
        prepare_handoff,
    )

    try:
        plan = prepare_handoff(
            default_registry_root(),
            owner_sub=owner_sub,
            device_id=device_id,
            project_id=project_id,
        )
    except (OSError, ValueError) as exc:
        raise typer.BadParameter("Local project binding could not be verified.") from exc
    old = plan.old()
    typer.echo("The existing local project folder will be reused:")
    typer.echo(f"  {old['directory']} ({old['filenameStem']})")
    typer.echo("The prior device registration will be archived privately, not deleted.")
    typer.echo("The Cloud device, project and client access switches remain separate.")
    if not typer.confirm("Link this local project to the newly approved device?", default=False):
        typer.echo("No changes made.")
        raise typer.Exit(1)
    try:
        activate_handoff(plan)
    except (OSError, LocalApprovalDeniedError) as exc:
        raise typer.BadParameter(
            "Local registration update failed; inspect private registry."
        ) from exc
    typer.echo("Local project registration updated. Connector remains Off.")
    typer.echo("Check cloud status, then use cloud enable only when ready.")


@cloud_app.command()
def projects(
    cloud: bool = typer.Option(
        False, "--cloud", help="List projects from Cloud, not the local Connector."
    ),
    cloud_origin: str = typer.Option(DEFAULT_CLOUD_ORIGIN, "--cloud-origin"),
    json_output: bool = typer.Option(False, "--json", help="Machine-readable Cloud response."),
) -> None:
    """List local projects, or use --cloud for your Cloud account's projects."""
    if cloud:
        from kicad_mcp.cloud_owner_cli import show_cloud_projects

        show_cloud_projects(cloud_origin, json_output=json_output)
        return
    if _is_windows():
        from kicad_mcp.cloud_windows_user_cli import show_status

        show_status()
        return
    from kicad_mcp.cloud_local_registry import default_registry_root
    from kicad_mcp.cloud_registered_pilot import _single_registered_identity

    root = default_registry_root()
    projects_dir = root / "projects"
    if not projects_dir.exists() or not any(projects_dir.iterdir()):
        typer.echo("No local KiCad projects currently registered.")
        typer.echo("To connect a project, run: kicad-mcp-pro cloud setup")
        return

    try:
        current = _single_registered_identity(root)
        typer.echo("Active Registered Project:")
        typer.echo(f"  Project Name: {current.get('filenameStem')}")
        typer.echo(f"  Project ID:   {current.get('projectId')}")
        typer.echo(f"  Directory:    {current.get('directory')}")
        typer.echo(f"  Device ID:    {current.get('deviceId')}")
        typer.echo(f"  Cloud Origin: {current.get('cloudOrigin')}")
    except Exception as exc:
        typer.echo(f"Active registration error: {exc}")

    archive_dir = root / "archived-project-registrations"
    if archive_dir.exists():
        archived_files = sorted(f for f in archive_dir.iterdir() if f.suffix == ".json")
        if archived_files:
            typer.echo(f"\nArchived Projects ({len(archived_files)}):")
            for arc in archived_files:
                try:
                    data = json.loads(arc.read_text(encoding="utf-8"))
                    stem = data.get("filenameStem")
                    pid = data.get("projectId")
                    directory = data.get("directory")
                    typer.echo(f"  - {stem} ({pid}) -> {directory}")
                except Exception as arc_err:
                    _ = arc_err
                    typer.echo(f"  - {arc.name}")


@cloud_app.command()
def status() -> None:
    """Show local Connector and Cloud registration status."""
    if _is_windows():
        from kicad_mcp.cloud_windows_user_cli import show_status

        show_status()
        return
    from kicad_mcp.cloud_local_registry import default_registry_root
    from kicad_mcp.cloud_managed_connector import main as connector
    from kicad_mcp.cloud_registered_pilot import _single_registered_identity

    result = connector(["status"])
    if result:
        raise typer.Exit(result)

    root = default_registry_root()
    try:
        reg = _single_registered_identity(root)
        typer.echo(f"Cloud Origin:    {reg.get('cloudOrigin')}")
        typer.echo(f"Device ID:       {reg.get('deviceId')}")
        typer.echo(f"Project ID:      {reg.get('projectId')}")
        typer.echo(f"Local Directory: {reg.get('directory')} ({reg.get('filenameStem')})")
    except Exception as exc:
        _ = exc

    from kicad_mcp.services.client_config import get_owned_client_configs

    owned = get_owned_client_configs(root)
    if owned:
        typer.echo(f"Configured Clients: {', '.join(sorted(owned.keys()))}")
    else:
        typer.echo("Configured Clients: None (run 'kicad-mcp-pro init' to configure)")


@cloud_app.command()
def enable() -> None:
    """Explicitly enable the Connector for one already-registered local project."""
    if _is_windows():
        from kicad_mcp.cloud_windows_user_cli import enable_existing

        enable_existing(owner_terminal=_owner_terminal)
        return
    from kicad_mcp.cloud_managed_connector import main as connector

    result = connector(["enable"])
    if result:
        raise typer.Exit(result)


@cloud_app.command()
def disable() -> None:
    """Disable local Connector authority and stop its user service."""
    if _is_windows():
        from kicad_mcp.cloud_windows_user_cli import disable_local

        disable_local()
        return
    from kicad_mcp.cloud_managed_connector import main as connector

    result = connector(["disable"])
    if result:
        raise typer.Exit(result)


@cloud_app.command()
def disconnect() -> None:
    """Disable local Connector authority and stop its user service."""
    if _is_windows():
        from kicad_mcp.cloud_windows_user_cli import disable_local

        disable_local()
        return
    from kicad_mcp.cloud_managed_connector import main as connector

    result = connector(["disable"])
    if result:
        raise typer.Exit(result)


@cloud_app.command()
def reconnect() -> None:
    """Explicitly enable the Connector for one already-registered local project."""
    if _is_windows():
        from kicad_mcp.cloud_windows_user_cli import enable_existing

        enable_existing(owner_terminal=_owner_terminal)
        return
    from kicad_mcp.cloud_managed_connector import main as connector

    result = connector(["enable"])
    if result:
        raise typer.Exit(result)


@cloud_app.command("run", hidden=True)
def run() -> None:
    """Run the Cloud Connector in the foreground."""
    if _is_windows():
        from kicad_mcp.cloud_windows_connector import main as windows_connector

        result = windows_connector(["run"])
        if result:
            raise typer.Exit(result)
        return
    from kicad_mcp.cloud_managed_connector import main as connector

    result = connector(["run"])
    if result:
        raise typer.Exit(result)


# Cloud management commands reuse one browser-approved owner token.
register_owner_commands(cloud_app, DEFAULT_CLOUD_ORIGIN)
