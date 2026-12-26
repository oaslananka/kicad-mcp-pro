"""The KiCad MCP Pro desktop app: a tray icon and a small window over the Cloud Connector.

``python -m kicad_mcp.cloud_desktop_tray`` runs it. The installer also uses
``--self-check``, ``--quit`` and ``--cleanup``; ``--background`` starts without the window.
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

from kicad_mcp.cloud_desktop_window import DesktopWindow, Recent, edit_line, now, window_view
from kicad_mcp.cloud_origin import KICAD_CLOUD_ORIGIN

if TYPE_CHECKING:
    from kicad_mcp.cloud_write_snapshots import Snapshot

_TITLE = "KiCad MCP Pro"
_PROJECTS_PAGE = f"{KICAD_CLOUD_ORIGIN}/projects"
_COMPUTERS_PAGE = f"{KICAD_CLOUD_ORIGIN}/devices"
_QUIT_EVENT = "Local\\KiCadMcpProDesktopQuitV1"
_SHOW_EVENT = "Local\\KiCadMcpProDesktopShowV1"
_APP_ID = "oaslananka.KiCadMcpPro"  # also in installer.iss
_STATUS = {
    "starting": "Starting…",
    "pairing": "Approve this computer in your browser",
    "waiting_for_project": "Online: add a project in Cloud",
    "connecting": "Connecting…",
    "online": "Online: project connected",
    "offline": "Offline: retrying",
    "paused": "Paused: apps cannot reach this computer",
    "not_approved": "Not connected yet",
    "removed": "Disconnected in Cloud: connect again",
    "folder_missing": "A project folder was not found",
    "needs_attention": "Needs attention: check this computer in Cloud",
    "already_running": "Another KiCad Connector is already running",
}
_ICON_COLOR = {
    "online": "running",
    "waiting_for_project": "running",
    "paused": "stopped",
}
# Window and menu choices that the controller carries out.
_CONTROLLER = {"connect": "resume", "pause": "pause", "leave": "leave_project"}
_REFUSED = ("not_approved", "removed", "folder_missing", "needs_attention", "already_running")
_ICON_COLOR.update(dict.fromkeys(_REFUSED, "error"))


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
    if status in ("paused", "removed"):
        toggle = MenuEntry("Connect", "connect")
    elif status in _REFUSED:
        toggle = MenuEntry("Try again", "connect")
    else:
        toggle = MenuEntry("Pause", "pause")
    return [
        MenuEntry(line),
        MenuEntry("Open KiCad MCP Pro", "window"),
        MenuEntry("Open Cloud", "open"),
        toggle,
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


def _local_projects() -> list[Path]:
    from kicad_mcp.cloud_desktop_windows import local_projects

    return local_projects()


def _last_edit() -> tuple[Snapshot | None]:
    from kicad_mcp import cloud_write_snapshots as snapshots

    saved = snapshots.list_snapshots(snapshots.default_snapshot_root())
    return (next((item for item in saved if item.complete), None),)


def _undo_last_edit() -> None:
    from kicad_mcp import cloud_write_snapshots as snapshots

    root = snapshots.default_snapshot_root()
    entry = _last_edit()[0]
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
        self.approval_page: str | None = None  # memory only: it carries the one-time challenge
        self.icon: Any = None
        self.app: Any = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.stopping = False
        self.window = DesktopWindow(
            self.view, self.act, fallback=self._open_projects, on_closed=self._window_closed
        )
        self._projects = Recent(_local_projects, 5)
        self._last_edit = Recent(_last_edit, 15)

    def view(self) -> dict[str, object]:
        """Return what the window shows now."""
        from kicad_mcp.cloud_desktop import editing_allowed

        return window_view(
            self.status,
            code=self.code,
            editing=editing_allowed(_state_dir()),
            projects=self._projects(),
            edit=edit_line(self._last_edit()[0], now()),
        )

    def _open_projects(self) -> None:
        webbrowser.open(_PROJECTS_PAGE, new=2)

    def _window_closed(self) -> None:
        """Say once where the app went."""
        told = _state_dir() / "window-closed"
        if not told.exists():
            told.parent.mkdir(parents=True, exist_ok=True)
            told.touch()
            self._notify("KiCad MCP Pro keeps running here. Click the icon to open it again.")

    def show_code(self, code: str, page: str) -> None:
        self.code = code
        self.approval_page = page
        self._refresh()
        self._notify(f"Approve this computer in your browser. The code must be {code}.")

    def status_changed(self, status: str) -> None:
        self.status = status
        if status != "pairing":
            self.code = self.approval_page = None
        self._refresh()
        if status in ("waiting_for_project", *_REFUSED):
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
        if action == "window":
            self.window.show()
        elif action == "open":
            self._open_projects()
        elif action == "computers":
            webbrowser.open(_COMPUTERS_PAGE, new=2)
        elif action == "approval":
            if self.approval_page is not None:
                webbrowser.open(self.approval_page, new=2)
        elif action in _CONTROLLER:
            self._post(_CONTROLLER[action])
        elif action == "editing":
            self._post("toggle_editing")
            if self.loop is not None:  # while paused no status change redraws the check mark
                self.loop.call_soon_threadsafe(self._refresh)
        elif action == "undo":
            _undo_last_edit()
            self._last_edit.forget()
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
            self.window.stop()
            if self.icon is not None:
                self.icon.stop()

    def menu(self) -> Any:  # noqa: ANN401 - untyped pystray
        import pystray  # type: ignore[import-not-found, import-untyped, unused-ignore]

        def entry(index: int) -> Any:  # noqa: ANN401
            model = self._menu()[index]
            action = model.action
            return pystray.MenuItem(
                lambda _item: self._menu()[index].label,
                # The label can change after the menu was built, and its action with it.
                (lambda: self.act(self._menu()[index].action or "")) if action else None,
                checked=None
                if model.checked is None
                else (lambda _item: bool(self._menu()[index].checked)),
                enabled=action is not None,
                default=action == "window",
            )

        return pystray.Menu(*(entry(i) for i in range(len(menu_model("starting", code=None)))))


def _run_app(*, show_window: bool = True) -> int:
    import pystray  # type: ignore[import-not-found, import-untyped, unused-ignore]

    from kicad_mcp.tray import _create_icon

    if sys.platform != "win32":  # main() already refuses; this narrows the platform for mypy
        return 2
    kernel = _kernel32()
    import ctypes

    show = kernel.CreateEventW(None, False, False, _SHOW_EVENT)
    event = kernel.CreateEventW(None, False, False, _QUIT_EVENT)
    already_open = ctypes.get_last_error() == 183
    if not event or not show:
        return 1
    if already_open:
        if show_window:
            _let_other_app_take_focus()
            kernel.SetEvent(show)
        return 0
    _name_taskbar_group()

    tray = _Tray()
    tray.icon = pystray.Icon("kicad-mcp-pro", _create_icon("starting"), _TITLE, menu=tray.menu())

    def wait_for_quit() -> None:
        kernel.WaitForSingleObject(event, 0xFFFFFFFF)
        tray.quit()

    def wait_for_show() -> None:
        while kernel.WaitForSingleObject(show, 0xFFFFFFFF) == 0 and not tray.stopping:
            tray.window.show()

    def start(icon: Any) -> None:  # noqa: ANN401 - untyped pystray
        icon.visible = True
        for wait in (wait_for_quit, wait_for_show):
            threading.Thread(target=wait, daemon=True).start()
        tray.serve()

    # The window needs the main thread; the icon has its own.
    icon_thread = threading.Thread(target=lambda: tray.icon.run(setup=start))
    icon_thread.start()
    if show_window:
        tray.window.show()
    tray.window.run()
    icon_thread.join()
    return 0


def _let_other_app_take_focus() -> None:
    """The running app may come to the front because the person started it again."""
    import ctypes

    ctypes.WinDLL("user32.dll").AllowSetForegroundWindow(-1)  # type: ignore[attr-defined,unused-ignore]


def _name_taskbar_group() -> None:
    """Show this app's own name and icon in the taskbar, not those of Python."""
    import ctypes

    shell = ctypes.WinDLL("shell32.dll")  # type: ignore[attr-defined,unused-ignore]
    shell.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(_APP_ID))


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
        webbrowser.open(_COMPUTERS_PAGE, new=2)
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
    # The window's .NET parts. Loaded after the path check: they add the .NET folder of Windows.
    importlib.import_module("webview")
    importlib.import_module("clr")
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
    task.add_argument("--background", action="store_true")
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
    return _run_app(show_window=not options.background)


if __name__ == "__main__":
    raise SystemExit(main())
