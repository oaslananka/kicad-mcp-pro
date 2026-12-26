"""The desktop app's window: what this computer shares, and the switches for it.

The page is one local file without links or remote content. It can only ask for the
current view and name one of the listed actions.
"""

from __future__ import annotations

import base64
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from kicad_mcp.cloud_write_snapshots import Snapshot

_HERE = Path(__file__).parent
_SIZE = (420, 680)
_DARK, _LIGHT = "#101315", "#f6f7f7"  # --bg of window.html, shown until the page is drawn
ACTIONS = frozenset(
    {"open", "computers", "approval", "connect", "pause", "leave", "editing", "undo", "quit"}
)

_PAUSE = ("Pause", "pause")
# status: tone, title, detail, main button, second button
_VIEWS: dict[str, tuple[str, str, str, tuple[str, str] | None, tuple[str, str] | None]] = {
    "starting": ("busy", "Starting…", "", None, None),
    "connecting": ("busy", "Connecting…", "", None, _PAUSE),
    "pairing": (
        "busy",
        "Approve this computer",
        "Your browser asks for your OK. Connect only if it shows this code:",
        None,
        ("Open the page again", "approval"),
    ),
    "waiting_for_project": (
        "on",
        "Connected",
        "Next, add the KiCad project you want to use in your AI apps.",
        ("Add project", "open"),
        _PAUSE,
    ),
    "online": (
        "on",
        "Connected",
        "Your AI apps can use the projects you shared with them.",
        None,
        _PAUSE,
    ),
    "offline": (
        "busy",
        "No connection",
        "Cloud cannot be reached. The app keeps trying.",
        ("Try now", "connect"),
        _PAUSE,
    ),
    "paused": (
        "off",
        "Paused",
        "AI apps cannot reach this computer.",
        ("Connect", "connect"),
        None,
    ),
    "not_approved": (
        "bad",
        "Not connected yet",
        "The request was refused or it expired. Try again to get a new code.",
        ("Try again", "connect"),
        None,
    ),
    "removed": (
        "bad",
        "This computer was disconnected",
        "It was removed in Cloud. Your KiCad files are unchanged. "
        "Connect it again to add projects.",
        ("Connect again", "connect"),
        ("Open Cloud", "computers"),
    ),
    "folder_missing": (
        "bad",
        "A project folder was not found",
        "It was moved, renamed or is on a drive that is not connected. "
        "Put it back and try again, or go on without this project.",
        ("Try again", "connect"),
        ("Go on without it", "leave"),
    ),
    "needs_attention": (
        "bad",
        "Cloud refused the connection",
        "Check this computer in Cloud, then try again.",
        ("Try again", "connect"),
        ("Open Cloud", "computers"),
    ),
    "already_running": (
        "bad",
        "Already running in a terminal",
        "Another KiCad Connector is open on this computer. Close it, then try again.",
        ("Try again", "connect"),
        None,
    ),
}


def _button(choice: tuple[str, str] | None) -> dict[str, str] | None:
    return None if choice is None else {"label": choice[0], "action": choice[1]}


def _ago(seconds: float) -> str:
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        count = int(seconds // size)
        if count:
            return f"{count} {unit}{'' if count == 1 else 's'} ago"
    return "just now"


def edit_line(entry: Snapshot | None, now: datetime) -> str:
    """Say which project was edited and when, or nothing without a backup to restore."""
    if entry is None:
        return ""
    return f"{entry.project_dir.name}, {_ago(now.timestamp() - entry.created_unix_ms / 1000)}"


def window_view(
    status: str,
    *,
    code: str | None = None,
    editing: bool = True,
    projects: list[Path] | None = None,
    edit: str = "",
) -> dict[str, object]:
    """Return everything the page shows for a Connector status."""
    tone, title, detail, primary, secondary = _VIEWS.get(status, _VIEWS["starting"])
    if status == "pairing" and not code:
        detail, secondary = "Preparing the page in your browser.", None
    return {
        "tone": tone,
        "title": title,
        "detail": detail,
        "code": code if status == "pairing" and code else "",
        "primary": _button(primary),
        "secondary": _button(secondary),
        "editing": editing,
        "projects": [{"name": file.stem, "folder": str(file.parent)} for file in projects or []],
        "edit": edit,
    }


def _page() -> str:
    icon = base64.b64encode((_HERE / "tray_assets" / "icon_64.png").read_bytes()).decode("ascii")
    page = (_HERE / "desktop_assets" / "window.html").read_text(encoding="utf-8")
    return page.replace("{{ICON}}", f"data:image/png;base64,{icon}")


def _dark_theme() -> bool:
    """Whether Windows shows apps dark."""
    try:
        import winreg

        key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as theme:  # type: ignore[attr-defined,unused-ignore]
            return int(winreg.QueryValueEx(theme, "AppsUseLightTheme")[0]) == 0  # type: ignore[attr-defined,unused-ignore]
    except (ImportError, OSError):
        return False


def _darken_title_bar(window: Any) -> None:  # noqa: ANN401 - untyped library
    """Match the title bar to the dark page; older Windows versions ignore this."""
    import ctypes

    on = ctypes.c_int(1)
    ctypes.WinDLL("dwmapi.dll").DwmSetWindowAttribute(  # type: ignore[attr-defined,unused-ignore]
        ctypes.c_void_p(window.native.Handle.ToInt64()), 20, ctypes.byref(on), 4
    )


def _load_webview() -> Any:  # noqa: ANN401 - untyped library
    """Return pywebview when Windows can draw the page, else None."""
    try:
        import webview  # type: ignore[import-not-found, import-untyped, unused-ignore]
        from webview.platforms import (  # type: ignore[import-not-found, import-untyped, unused-ignore]
            winforms,
        )
    except Exception:  # noqa: BLE001 - .NET reports a missing part in its own exception types
        return None
    # Without the WebView2 runtime it would fall back to Internet Explorer.
    return webview if winforms.renderer == "edgechromium" else None


class PageApi:
    """The two calls the page can make."""

    def __init__(self, view: Callable[[], dict[str, object]], act: Callable[[str], None]) -> None:
        """Keep the callbacks private: pywebview exposes public names to the page."""
        self._view = view
        self._act = act

    def state(self) -> dict[str, object]:
        """Return the current view."""
        return self._view()

    def act(self, action: object) -> None:
        """Run one listed action."""
        if isinstance(action, str) and action in ACTIONS:
            self._act(action)


class DesktopWindow:
    """Open the window on request; closing it leaves the app running.

    ``run`` belongs to the main thread, the other methods to any thread.
    """

    def __init__(
        self,
        view: Callable[[], dict[str, object]],
        act: Callable[[str], None],
        *,
        fallback: Callable[[], None],
        on_closed: Callable[[], None],
    ) -> None:
        """``fallback`` runs instead of the window when Windows cannot draw it."""
        self._api = PageApi(view, act)
        self._fallback = fallback
        self._on_closed = on_closed
        self._wake = threading.Event()
        self._stop = False
        self._window: Any = None

    def show(self) -> None:
        """Open the window, or bring the open one to the front."""
        window = self._window
        if window is None:
            self._wake.set()
        else:
            window.restore()
            window.show()

    def stop(self) -> None:
        """Close the window and end ``run``."""
        self._stop = True
        self._wake.set()
        window = self._window
        if window is not None:
            window.destroy()

    def run(self) -> None:
        """Wait for requests until ``stop``; Windows needs its windows on this thread."""
        while True:
            self._wake.wait()
            self._wake.clear()
            if self._stop:
                return
            self._open()

    def _open(self) -> None:
        webview = _load_webview()
        if webview is None:
            self._fallback()
            return
        dark = _dark_theme()
        window = webview.create_window(
            "KiCad MCP Pro",
            html=_page(),
            js_api=self._api,
            width=_SIZE[0],
            height=_SIZE[1],
            min_size=(360, 480),
            background_color=_DARK if dark else _LIGHT,
        )
        if dark:
            window.events.before_show += lambda: _darken_title_bar(window)
        self._window = window
        try:
            webview.start(gui="edgechromium", icon=str(_HERE / "tray_assets" / "app.ico"))
        finally:
            self._window = None
        if not self._stop:
            self._on_closed()


class Recent[T]:
    """Read something slow at most once in ``seconds``."""

    def __init__(self, read: Callable[[], T], seconds: float) -> None:
        """Nothing is read before the first call."""
        self._read = read
        self._seconds = seconds
        self._value: T | None = None
        self._until = 0.0

    def __call__(self) -> T:
        """Return the last value, read again when it is too old."""
        now = time.monotonic()
        if self._value is None or now >= self._until:
            self._value = self._read()
            self._until = now + self._seconds
        return self._value

    def forget(self) -> None:
        """Read again next time."""
        self._until = 0.0


def now() -> datetime:
    """Return the current time."""
    return datetime.now(UTC)
