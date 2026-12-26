"""The desktop app's window: what it shows, what its page may ask for, and its lifetime."""

from __future__ import annotations

import re
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp import cloud_desktop_tray as tray
from kicad_mcp import cloud_desktop_window as window

PAGE = Path(window.__file__).parent / "desktop_assets" / "window.html"


def test_every_status_has_a_view_and_a_menu_line() -> None:
    assert set(window._VIEWS) == set(tray._STATUS)
    for status in window._VIEWS:
        view = window.window_view(status, code="4821")
        assert view["title"]
        buttons = [view["primary"], view["secondary"]]
        assert all(button["action"] in window.ACTIONS for button in buttons if button)  # type: ignore[index]
        assert (view["code"] == "4821") is (status == "pairing")
    for status in tray._REFUSED:
        assert window.window_view(status)["primary"], "a refusal always offers a way on"


def test_pairing_waits_for_its_code() -> None:
    view = window.window_view("pairing")
    assert (view["code"], view["secondary"]) == ("", None)


def test_the_last_edit_names_the_project_and_its_age() -> None:
    now = datetime(2026, 12, 26, 12, tzinfo=UTC)

    def line(seconds: int) -> str:
        made = int((now.timestamp() - seconds) * 1000)
        entry = SimpleNamespace(project_dir=Path("C:/boards/amp"), created_unix_ms=made)
        return window.edit_line(entry, now)  # type: ignore[arg-type]

    assert window.edit_line(None, now) == ""
    assert [line(age) for age in (5, 60, 7200, 90000)] == [
        "amp, just now",
        "amp, 1 minute ago",
        "amp, 2 hours ago",
        "amp, 1 day ago",
    ]


def test_the_page_is_local_and_names_only_listed_actions() -> None:
    page = PAGE.read_text(encoding="utf-8")
    assert set(re.findall(r'data-action="([a-z]+)"', page)) <= window.ACTIONS
    assert not re.search(r"https?://|<a |<form|innerHTML|fetch\(", page)
    assert "data:image/png;base64," in window._page()


def test_the_page_can_only_read_the_view_and_name_an_action() -> None:
    done: list[str] = []
    api = window.PageApi(lambda: {"title": "Connected"}, done.append)
    assert [name for name in dir(api) if not name.startswith("_")] == ["act", "state"]
    assert api.state() == {"title": "Connected"}
    for action in ("pause", "delete-everything", None, ["quit"]):
        api.act(action)
    assert done == ["pause"]


class FakeWebview:
    """pywebview's window loop, without a screen."""

    def __init__(self) -> None:
        self.created: list[dict[str, object]] = []
        self.calls: list[str] = []
        self.opened = threading.Event()
        self.closed = threading.Event()

    def create_window(self, _title: str, **options: object) -> SimpleNamespace:
        self.created.append(options)
        return SimpleNamespace(
            restore=lambda: self.calls.append("restore"),
            show=lambda: self.calls.append("show"),
            destroy=self.closed.set,
            events=SimpleNamespace(before_show=[]),
        )

    def start(self, **options: object) -> None:
        assert options["gui"] == "edgechromium"
        assert Path(str(options["icon"])).is_file()
        self.opened.set()
        assert self.closed.wait(5)
        self.closed.clear()


def _run(view: window.DesktopWindow) -> threading.Thread:
    thread = threading.Thread(target=view.run)
    thread.start()
    return thread


def _window(on_closed: Callable[[], None], fallback: Callable[[], None]) -> window.DesktopWindow:
    return window.DesktopWindow(dict, lambda _action: None, fallback=fallback, on_closed=on_closed)


def test_the_window_opens_again_after_it_was_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeWebview()
    closed = threading.Event()
    monkeypatch.setattr(window, "_load_webview", lambda: fake)
    monkeypatch.setattr(window, "_dark_theme", lambda: False)
    view = _window(closed.set, lambda: pytest.fail("no fallback needed"))
    thread = _run(view)
    for _ in range(2):
        view.show()
        assert fake.opened.wait(5)
        fake.opened.clear()
        view.show()  # already open: only brought to the front
        fake.closed.set()
        assert closed.wait(5)
        closed.clear()
    assert fake.calls == ["restore", "show"] * 2

    view.show()
    assert fake.opened.wait(5)
    view.stop()
    thread.join(5)
    assert not thread.is_alive()
    assert not closed.is_set(), "quitting is not reported as closing"
    assert len(fake.created) == 3


def test_without_webview2_the_browser_opens_instead(monkeypatch: pytest.MonkeyPatch) -> None:
    opened = threading.Event()
    monkeypatch.setattr(window, "_load_webview", lambda: None)
    view = _window(lambda: None, opened.set)
    thread = _run(view)
    view.show()
    assert opened.wait(5)
    view.stop()
    thread.join(5)
    assert not thread.is_alive()


@pytest.mark.parametrize(("renderer", "usable"), [("edgechromium", True), ("mshtml", False)])
def test_internet_explorer_is_never_used(
    monkeypatch: pytest.MonkeyPatch, renderer: str, usable: bool
) -> None:
    library = SimpleNamespace()
    platforms = SimpleNamespace(winforms=SimpleNamespace(renderer=renderer))
    monkeypatch.setitem(sys.modules, "webview", library)
    monkeypatch.setitem(sys.modules, "webview.platforms", platforms)
    assert (window._load_webview() is library) is usable


def test_a_missing_window_library_is_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "webview", None)
    assert window._load_webview() is None


def test_slow_values_are_kept_for_a_while() -> None:
    reads: list[int] = []

    def read() -> int:
        reads.append(1)
        return len(reads)

    value = window.Recent(read, 60)
    assert [value(), value()] == [1, 1]
    value.forget()
    assert value() == 2
