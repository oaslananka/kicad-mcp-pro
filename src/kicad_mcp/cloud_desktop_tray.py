"""The KiCad MCP Pro desktop app: a tray icon over the Cloud Connector.

``python -m kicad_mcp.cloud_desktop_tray`` runs it. The installer also uses
``--self-check``, ``--quit`` and ``--cleanup``.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import os
import subprocess  # nosec B404  # this interpreter, fixed arguments, shell=False
import sys
import threading
import time
import webbrowser
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kicad_mcp.cloud_origin import KICAD_CLOUD_ORIGIN

if TYPE_CHECKING:
    from kicad_mcp.cloud_write_snapshots import Snapshot

_TITLE = "KiCad MCP Pro"
_DEVICES_PAGE = f"{KICAD_CLOUD_ORIGIN}/devices"
_QUIT_EVENT = "Local\\KiCadMcpProDesktopQuitV1"
_STATUS = {
    "starting": "Starting…",
    "pairing": "Approve this computer in your browser",
    "waiting_for_project": "Online: add a project on the Devices page",
    "connecting": "Connecting…",
    "online": "Online: project connected",
    "offline": "Offline: retrying",
    "paused": "Paused: apps cannot reach this computer",
    "needs_attention": "Needs attention: check the Devices page",
    "already_running": "Another KiCad Connector is already running",
}
_ICON_COLOR = {
    "online": "running",
    "waiting_for_project": "running",
    "paused": "stopped",
    "needs_attention": "error",
    "already_running": "error",
}
_RETRYABLE = ("needs_attention", "already_running")


@dataclass(frozen=True)
class MenuEntry:
    """One tray menu line; ``action`` is None for the status line."""

    label: str
    action: str | None = None
    checked: bool | None = None


def menu_model(status: str, *, code: str | None, editing: bool = True) -> list[MenuEntry]:
    """Return the menu for a Connector status."""
    line = _STATUS.get(status, _STATUS["starting"])
    if status == "pairing" and code:
        line = f"{line} (code {code})"
    if status == "paused":
        toggle = "Resume"
    elif status in _RETRYABLE:
        toggle = "Retry"
    else:
        toggle = "Pause"
    return [
        MenuEntry(line),
        MenuEntry("Projects and devices…", "open"),
        MenuEntry(toggle, "toggle"),
        MenuEntry("Allow editing", "editing", checked=editing),
        MenuEntry("Undo last edit…", "undo"),
        MenuEntry("Quit", "quit"),
    ]


def undo_question(entry: Snapshot) -> str:
    """Describe what restoring this backup changes, without internal files."""
    lines = [
        f"{name} (will be deleted)" if name in entry.removed else name
        for name in entry.changed
        if not name.startswith(".kicad-mcp/")
    ]
    listing = "\n".join(lines[:12]) or "Internal files only"
    return (
        f"Undo the edit made by {entry.tool_name} in {entry.project_dir}?\n\n{listing}\n\n"
        "Close KiCad first, so it does not overwrite the restored files."
    )


def _state_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "KiCadMCPPro" / "desktop"


def _redirect_output() -> None:
    """A windowed Python has no console; keep this run's messages in one file."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    folder = _state_dir()
    folder.mkdir(parents=True, exist_ok=True)
    stream = (folder / "app.log").open("w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream


def _kernel32() -> Any:  # noqa: ANN401 - ctypes library
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.OpenEventW.restype = wintypes.HANDLE
    kernel.SetEvent.argtypes = [wintypes.HANDLE]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    return kernel


def _message(text: str, *, question: bool = False) -> bool:
    """Show a system message box; for a question, return True on Yes."""
    import ctypes

    # MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2, else MB_ICONINFORMATION; then topmost.
    flags = (0x4 | 0x20 | 0x100 if question else 0x40) | 0x40000
    user32 = ctypes.WinDLL("user32.dll")  # type: ignore[attr-defined,unused-ignore]
    return int(user32.MessageBoxW(None, text, _TITLE, flags)) == 6


def _undo_last_edit() -> None:
    from kicad_mcp import cloud_write_snapshots as snapshots

    root = snapshots.default_snapshot_root()
    entry = next((item for item in snapshots.list_snapshots(root) if item.complete), None)
    if entry is None:
        _message("There is nothing to undo.")
        return
    if not _message(undo_question(entry), question=True):
        return
    try:
        try:
            snapshots.restore_snapshot(root, entry.snapshot_id)
        except snapshots.SnapshotConflictError:
            if not _message(
                "These files changed again after the edit. Overwrite them with the backup?",
                question=True,
            ):
                return
            snapshots.restore_snapshot(root, entry.snapshot_id, force=True)
    except (OSError, snapshots.SnapshotError) as exc:
        _message(str(exc))
        return
    _message("Restored.")


class _Tray:
    """Connect pystray's thread with the controller's event loop."""

    def __init__(self) -> None:
        self.status = "starting"
        self.code: str | None = None
        self.icon: Any = None
        self.app: Any = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.stopping = False

    def show_code(self, code: str) -> None:
        self.code = code
        self._refresh()
        self._notify(f"Approve this computer in your browser. The code must be {code}.")

    def status_changed(self, status: str) -> None:
        self.status = status
        self._refresh()
        if status in ("waiting_for_project", "needs_attention", "already_running"):
            self._notify(_STATUS[status])

    def _refresh(self) -> None:
        from kicad_mcp.tray import _create_icon

        if self.icon is not None:
            self.icon.icon = _create_icon(_ICON_COLOR.get(self.status, "starting"))
            self.icon.update_menu()

    def _notify(self, text: str) -> None:
        if self.icon is not None and self.icon.HAS_NOTIFICATION:
            self.icon.notify(text, _TITLE)

    def _menu(self) -> list[MenuEntry]:
        from kicad_mcp.cloud_desktop import editing_allowed

        return menu_model(self.status, code=self.code, editing=editing_allowed(_state_dir()))

    def _post(self, name: str) -> None:
        if self.loop is not None and self.app is not None:
            self.loop.call_soon_threadsafe(getattr(self.app, name))

    def act(self, action: str) -> None:
        if action == "open":
            webbrowser.open(_DEVICES_PAGE, new=2)
        elif action == "toggle":
            self._post("resume" if self.status in ("paused", *_RETRYABLE) else "pause")
        elif action == "editing":
            self._post("toggle_editing")
            if self.loop is not None:  # while paused no status change redraws the check mark
                self.loop.call_soon_threadsafe(self._refresh)
        elif action == "undo":
            _undo_last_edit()
        elif action == "quit":
            self.quit()

    def quit(self) -> None:
        self.stopping = True
        self._post("quit")

    def serve(self) -> None:
        """Run the controller in its own thread until quit."""
        from kicad_mcp.cloud_desktop import DesktopConnector, editing_allowed
        from kicad_mcp.cloud_desktop_windows import WindowsPorts
        from kicad_mcp.cloud_windows_single_instance import (
            CloudConnectorAlreadyRunningError,
            owner_connector_instance,
        )

        async def main() -> None:
            self.loop = asyncio.get_running_loop()
            self.app = DesktopConnector(
                WindowsPorts(self.show_code, lambda: editing_allowed(_state_dir())),
                _state_dir(),
                on_status=self.status_changed,
            )
            if not self.stopping:
                await self.app.serve()

        try:
            while not self.stopping:
                try:
                    with owner_connector_instance():
                        asyncio.run(main())
                except CloudConnectorAlreadyRunningError:
                    # A terminal Connector holds this login's one session.
                    self.status_changed("already_running")
                    time.sleep(10)
        finally:
            if self.icon is not None:
                self.icon.stop()

    def menu(self) -> Any:  # noqa: ANN401 - untyped pystray
        import pystray  # type: ignore[import-not-found, import-untyped, unused-ignore]

        def entry(index: int) -> Any:  # noqa: ANN401
            model = self._menu()[index]
            action = model.action
            return pystray.MenuItem(
                lambda _item: self._menu()[index].label,
                (lambda: self.act(action)) if action else None,
                checked=None
                if model.checked is None
                else (lambda _item: bool(self._menu()[index].checked)),
                enabled=action is not None,
                default=action == "open",
            )

        return pystray.Menu(*(entry(i) for i in range(len(menu_model("starting", code=None)))))


def _run_app() -> int:
    import pystray  # type: ignore[import-not-found, import-untyped, unused-ignore]

    from kicad_mcp.tray import _create_icon

    if sys.platform != "win32":  # main() already refuses; this narrows the platform for mypy
        return 2
    kernel = _kernel32()
    event = kernel.CreateEventW(None, False, False, _QUIT_EVENT)
    if not event:
        return 1
    import ctypes

    if ctypes.get_last_error() == 183:  # already open: show the person its page
        webbrowser.open(_DEVICES_PAGE, new=2)
        return 0

    tray = _Tray()
    tray.icon = pystray.Icon("kicad-mcp-pro", _create_icon("starting"), _TITLE, menu=tray.menu())

    def wait_for_quit() -> None:
        kernel.WaitForSingleObject(event, 0xFFFFFFFF)
        tray.quit()

    def start(icon: Any) -> None:  # noqa: ANN401 - untyped pystray
        icon.visible = True
        threading.Thread(target=wait_for_quit, daemon=True).start()
        tray.serve()

    tray.icon.run(setup=start)
    return 0


def _quit_running_app(timeout: float = 30.0) -> bool:
    """Ask a running app to disconnect and wait until its session is gone."""
    from kicad_mcp.cloud_windows_single_instance import (
        CloudConnectorAlreadyRunningError,
        owner_connector_instance,
    )

    kernel = _kernel32()
    event = kernel.OpenEventW(0x0002, False, _QUIT_EVENT)  # EVENT_MODIFY_STATE
    if not event:
        return True
    kernel.SetEvent(event)
    kernel.CloseHandle(event)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with owner_connector_instance():
                return True
        except CloudConnectorAlreadyRunningError:
            time.sleep(0.5)
    return False


def _cleanup() -> int:
    from kicad_mcp.cloud_desktop_windows import _paired_record_ids, forget_this_computer
    from kicad_mcp.cloud_local_registry import default_registry_root
    from kicad_mcp.cloud_windows_single_instance import owner_connector_instance

    try:
        if not _quit_running_app():
            return 1
        with owner_connector_instance():
            was_paired = bool(_paired_record_ids())
            forget_this_computer(backup_dir=default_registry_root() / "pairing-backups")
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Cleanup failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    if was_paired:
        # Only the signed-in person can remove the Cloud entry.
        webbrowser.open(_DEVICES_PAGE, new=2)
    return 0


def _self_check() -> int:
    """Prove the installed files can start the app and its worker processes."""
    import pystray  # type: ignore[import-not-found, import-untyped, unused-ignore]  # noqa: F401

    from kicad_mcp import cloud_desktop_windows  # noqa: F401
    from kicad_mcp.tray import _create_icon

    _create_icon("starting")
    # The worker processes use pywin32; its DLLs must load here.
    importlib.import_module("win32api")
    importlib.import_module("win32job")
    # Packages installed elsewhere on this computer must not replace the app's own.
    prefix = Path(sys.prefix).resolve()
    outside = [entry for entry in sys.path if not Path(entry).resolve().is_relative_to(prefix)]
    if outside:
        print("failed: the app loads Python packages from outside its own folder")
        return 1
    # The command is this interpreter and literal arguments; nothing comes from input.
    # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit  # noqa: E501
    result = subprocess.run(  # noqa: S603  # nosec B603
        [sys.executable, "-P", "-m", "kicad_mcp.server", "cloud", "--help"],
        capture_output=True,
        timeout=120,
        check=False,
    )
    print("ok" if result.returncode == 0 else "failed")
    return result.returncode


def main(argv: Sequence[str] | None = None) -> int:
    """Run the app or one installer task."""
    parser = argparse.ArgumentParser(prog="kicad-mcp-desktop")
    task = parser.add_mutually_exclusive_group()
    task.add_argument("--self-check", action="store_true")
    task.add_argument("--quit", action="store_true")
    task.add_argument("--cleanup", action="store_true")
    options = parser.parse_args(argv)
    if os.name != "nt":
        print("The desktop app runs on Windows.", file=sys.stderr)
        return 2
    _redirect_output()
    if options.self_check:
        return _self_check()
    if options.quit:
        return 0 if _quit_running_app() else 1
    if options.cleanup:
        return _cleanup()
    return _run_app()


if __name__ == "__main__":
    raise SystemExit(main())
