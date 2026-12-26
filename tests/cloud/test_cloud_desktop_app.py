"""The desktop app's menu, undo wording, uninstall cleanup and Windows ports.

Nothing here reads or writes the real Windows credential vault.
"""

from __future__ import annotations

import asyncio
import ctypes
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import click
import pytest

from kicad_mcp import cloud_desktop_tray as tray
from kicad_mcp import cloud_desktop_windows as windows
from kicad_mcp import cloud_user_cli as user_cli
from kicad_mcp import cloud_windows_single_instance as single_instance
from kicad_mcp import cloud_write_snapshots as snapshots
from kicad_mcp import tray as kicad_tray
from kicad_mcp.cloud_windows_single_instance import CloudConnectorAlreadyRunningError


@pytest.mark.parametrize(
    ("status", "toggle"),
    [
        ("online", "Pause"),
        ("offline", "Pause"),
        ("paused", "Connect"),
        ("removed", "Connect"),
        ("folder_missing", "Try again"),
        ("needs_attention", "Try again"),
    ],
)
def test_the_menu_offers_the_one_action_that_fits(status: str, toggle: str) -> None:
    items = tray.menu_model(status, code=None)
    actions = {item.action: item.label for item in items if item.action}
    action = "pause" if toggle == "Pause" else "connect"
    assert actions[action] == toggle
    assert set(actions) == {"window", "open", action, "editing", "undo", "quit"}
    assert items[0].action is None
    assert items[0].label


def test_the_menu_shows_whether_apps_may_edit() -> None:
    for editing in (True, False):
        entry = next(
            item
            for item in tray.menu_model("online", code=None, editing=editing)
            if item.action == "editing"
        )
        assert entry.label == "Allow editing"
        assert entry.checked is editing


def test_the_pairing_code_is_visible_while_pairing() -> None:
    assert "4821" in tray.menu_model("pairing", code="4821")[0].label


def test_undo_question_hides_internal_files() -> None:
    entry = SimpleNamespace(
        tool_name="sch_modify_property",
        project_dir="C:/boards/amp",
        changed=["amp.kicad_sch", ".kicad-mcp/visual-diff/1.png"],
        removed=[],
    )
    question = tray.undo_question(entry)
    assert "amp.kicad_sch" in question
    assert ".kicad-mcp" not in question
    assert "Close KiCad" in question


def test_cleanup_removes_the_device_key_and_keeps_projects(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[object] = []
    record = "0" * 32
    project_file = tmp_path / "amp.kicad_pro"
    project_file.write_text("{}", encoding="utf-8")

    def forget(*, backup_dir: Path, confirm: object) -> list[str]:
        events.append("forget")
        return ["selected device"]

    monkeypatch.setattr(windows, "_paired_record_ids", lambda: {record})
    monkeypatch.setattr(windows, "_stop_background_task", lambda: events.append("task") or True)
    monkeypatch.setattr(windows, "forget_saved_pairing", forget)
    monkeypatch.setattr(
        windows, "delete_credential", lambda slot, part: events.append((slot, part)) or True
    )

    windows.forget_this_computer(backup_dir=tmp_path / "backups")

    assert events == ["task", "forget", (record, "key"), (record, "binding")]
    assert project_file.exists()


def test_cleanup_changes_nothing_when_the_background_task_will_not_stop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[str] = []
    monkeypatch.setattr(windows, "_paired_record_ids", lambda: {"0" * 32})
    monkeypatch.setattr(windows, "_stop_background_task", lambda: False)
    monkeypatch.setattr(windows, "forget_saved_pairing", lambda **_: events.append("forget"))
    monkeypatch.setattr(windows, "delete_credential", lambda *_: events.append("delete"))

    with pytest.raises(OSError):
        windows.forget_this_computer(backup_dir=tmp_path)
    assert events == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("origin", "editing"),
    [(windows.DEFAULT_CLOUD_ORIGIN, True), ("https://other.example", False)],
)
async def test_editing_is_on_only_for_the_official_cloud(
    monkeypatch: pytest.MonkeyPatch, origin: str, editing: bool
) -> None:
    seen: dict[str, object] = {}

    async def run_connector(**options: object) -> None:
        seen.update(options)

    monkeypatch.setattr(windows, "_prepare_project_session", lambda project: None)
    monkeypatch.setattr(windows, "_prepare_edit_storage", lambda: None)
    monkeypatch.setattr(windows, "run_connector", run_connector)

    await windows.WindowsPorts(lambda _code, _page: None).run_project(
        SimpleNamespace(origin=origin), asyncio.Event(), lambda _message: None
    )

    assert seen["allow_native_write"] is editing


@pytest.mark.anyio
async def test_a_person_can_turn_editing_off(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    async def run_connector(**options: object) -> None:
        seen.update(options)

    def prepare_edit_storage() -> None:
        raise AssertionError("read-only must not need backup storage")

    monkeypatch.setattr(windows, "_prepare_project_session", lambda project: None)
    monkeypatch.setattr(windows, "_prepare_edit_storage", prepare_edit_storage)
    monkeypatch.setattr(windows, "run_connector", run_connector)

    await windows.WindowsPorts(lambda _code, _page: None, lambda: False).run_project(
        SimpleNamespace(origin=windows.DEFAULT_CLOUD_ORIGIN),
        asyncio.Event(),
        lambda _message: None,
    )

    assert seen["allow_native_write"] is False


class FakeIcon:
    """The parts of a pystray icon the app uses."""

    HAS_NOTIFICATION = True

    def __init__(self, *args: object, **kwargs: object) -> None:
        self.notes: list[str] = []
        self.icon: object = None
        self.visible = False
        self.stopped = False
        self.menu_updates = 0

    def notify(self, text: str, title: str) -> None:
        self.notes.append(text)

    def update_menu(self) -> None:
        self.menu_updates += 1

    def stop(self) -> None:
        self.stopped = True

    def run(self, setup: Callable[[FakeIcon], None]) -> None:
        setup(self)


class FakeKernel:
    """kernel32 event calls, without Windows."""

    def __init__(self, handle: int = 7) -> None:
        self.handle = handle
        self.signalled = False

    def CreateEventW(self, *_: object) -> int:  # noqa: N802 - Windows name
        return self.handle

    def OpenEventW(self, *_: object) -> int:  # noqa: N802
        return self.handle

    def SetEvent(self, _event: int) -> None:  # noqa: N802
        self.signalled = True

    def CloseHandle(self, _event: int) -> None:  # noqa: N802
        return None

    def WaitForSingleObject(self, *_: object) -> int:  # noqa: N802
        return 0


@pytest.fixture
def desktop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    """Keep every system effect of the app inside the test."""
    seen = SimpleNamespace(pages=[], messages=[], answers=[], state=tmp_path)

    def message(text: str, *, question: bool = False) -> bool:
        seen.messages.append(text)
        return seen.answers.pop(0) if question else False

    def menu_item(label: object, action: object, **options: object) -> SimpleNamespace:
        return SimpleNamespace(label=label, action=action, **options)

    pystray = SimpleNamespace(Icon=FakeIcon, MenuItem=menu_item, Menu=lambda *items: items)
    monkeypatch.setitem(sys.modules, "pystray", pystray)
    monkeypatch.setattr(kicad_tray, "_create_icon", lambda color: color)
    monkeypatch.setattr(tray, "_message", message)
    monkeypatch.setattr(tray.webbrowser, "open", lambda url, new=0: seen.pages.append(url))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return seen


@contextmanager
def _free_session(**_: object) -> Iterator[None]:
    yield


@contextmanager
def _busy_session(**_: object) -> Iterator[None]:
    raise CloudConnectorAlreadyRunningError("busy")
    yield


def _edit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make one backed-up remote edit and point the app at its backups."""
    project = tmp_path / "amp"
    project.mkdir()
    sheet = project / "amp.kicad_sch"
    sheet.write_text("10K", encoding="utf-8")
    root = tmp_path / "snapshots"
    entry = snapshots.begin_snapshot(
        root, project_dir=project, tool_name="sch_modify_property", now_unix_ms=1
    )
    sheet.write_text("12K", encoding="utf-8")
    snapshots.finish_snapshot(root, entry)
    monkeypatch.setattr(snapshots, "default_snapshot_root", lambda: root)
    return sheet


@pytest.mark.parametrize(("answers", "left"), [([True], "10K"), ([False], "12K")])
def test_undo_restores_the_file_only_after_a_yes(
    desktop: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    answers: list[bool],
    left: str,
) -> None:
    sheet = _edit(tmp_path, monkeypatch)
    desktop.answers.extend(answers)

    tray._undo_last_edit()

    assert sheet.read_text(encoding="utf-8") == left


@pytest.mark.parametrize(("overwrite", "left"), [(True, "10K"), (False, "15K")])
def test_undo_asks_again_before_overwriting_a_newer_change(
    desktop: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    overwrite: bool,
    left: str,
) -> None:
    sheet = _edit(tmp_path, monkeypatch)
    sheet.write_text("15K", encoding="utf-8")
    desktop.answers.extend([True, overwrite])

    tray._undo_last_edit()

    assert sheet.read_text(encoding="utf-8") == left


def test_undo_says_so_when_there_is_nothing_or_it_fails(
    desktop: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(snapshots, "default_snapshot_root", lambda: tmp_path / "none")
    tray._undo_last_edit()
    assert "nothing to undo" in desktop.messages[-1]

    _edit(tmp_path, monkeypatch)

    def locked(*_: object, **__: object) -> None:
        raise OSError("the file is open in another program")

    monkeypatch.setattr(snapshots, "restore_snapshot", locked)
    desktop.answers.append(True)
    tray._undo_last_edit()
    assert "another program" in desktop.messages[-1]


def test_the_menu_and_icon_follow_the_status(
    desktop: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = tray._Tray()
    app.icon = FakeIcon()
    status, window, cloud, toggle, editing, *_ = app.menu()
    assert editing.checked(None) is True
    assert toggle.checked is None

    app.show_code("4821", "https://cloud.example/devices#code=4821")
    app.status_changed("pairing")
    assert "4821" in status.label(None)
    assert "4821" in app.icon.notes[0]
    assert status.enabled is False and window.default is True
    app.act("approval")
    assert desktop.pages.pop() == "https://cloud.example/devices#code=4821"
    assert app.view()["code"] == "4821"

    app.status_changed("needs_attention")
    assert toggle.label(None) == "Try again"
    app.act("approval")
    assert (app.code, desktop.pages) == (None, []), "a used approval page is forgotten"
    assert app.icon.icon == "error"
    assert "Needs attention" in app.icon.notes[-1]
    cloud.action()
    app.act("computers")
    assert desktop.pages == [tray._PROJECTS_PAGE, tray._COMPUTERS_PAGE]


def test_menu_actions_reach_the_connector(
    desktop: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    app = tray._Tray()
    app.loop = SimpleNamespace(call_soon_threadsafe=lambda run: run())  # type: ignore[assignment]
    app.app = SimpleNamespace(
        pause=lambda: calls.append("pause"),
        resume=lambda: calls.append("resume"),
        quit=lambda: calls.append("quit"),
        toggle_editing=lambda: calls.append("editing"),
        leave_project=lambda: calls.append("leave"),
    )
    app.icon = FakeIcon()
    monkeypatch.setattr(tray, "_undo_last_edit", lambda: calls.append("undo"))

    app.window = SimpleNamespace(show=lambda: calls.append("window"))  # type: ignore[assignment]
    app.status = "online"
    toggle = app.menu()[3]
    toggle.action()
    app.status = "paused"
    toggle.action()  # the open menu follows the status
    app.act("leave")
    app.act("window")
    app.act("editing")
    assert app.icon.menu_updates == 1
    app.act("undo")
    app.act("quit")

    assert calls == ["pause", "resume", "leave", "window", "editing", "undo", "quit"]
    assert app.stopping


def test_the_app_serves_the_connector_until_quit(
    desktop: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = tray._Tray()
    app.icon = FakeIcon()
    seen: list[str] = []

    class Ports:
        def __init__(self, show_code: object, editing_allowed: Callable[[], bool]) -> None:
            assert editing_allowed()

        def saved_device(self) -> object:
            return "device"

        def saved_project(self) -> object:
            return "project"

        async def run_project(
            self, project: object, stop: asyncio.Event, status: Callable[[str], None]
        ) -> None:
            status("Connected")
            seen.append(app.status)
            app.quit()
            await stop.wait()

    monkeypatch.setattr(windows, "WindowsPorts", Ports)
    monkeypatch.setattr(single_instance, "owner_connector_instance", _free_session)

    app.serve()

    assert seen == ["online"]
    assert app.icon.stopped


def test_the_app_waits_while_a_terminal_connector_runs(
    desktop: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = tray._Tray()
    app.icon = FakeIcon()
    monkeypatch.setattr(single_instance, "owner_connector_instance", _busy_session)
    monkeypatch.setattr(tray.time, "sleep", lambda _seconds: app.quit())

    app.serve()

    assert app.status == "already_running"
    assert app.icon.stopped


@pytest.mark.skipif(sys.platform != "win32", reason="Windows event and error codes")
@pytest.mark.parametrize(
    ("handle", "last_error", "background", "result", "served", "shown"),
    [
        (0, 0, False, 1, 0, False),
        (7, 183, False, 0, 0, True),
        (7, 183, True, 0, 0, False),
        (7, 0, False, 0, 1, True),
        (7, 0, True, 0, 1, False),
    ],
)
def test_only_one_app_runs_per_sign_in(
    desktop: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    handle: int,
    last_error: int,
    background: bool,
    result: int,
    served: int,
    shown: bool,
) -> None:
    kernel = FakeKernel(handle)
    runs: list[str] = []

    class Window:
        def __init__(self, *_: object, **__: object) -> None:
            self.done = threading.Event()

        def show(self) -> None:
            runs.append("window")

        def stop(self) -> None:
            self.done.set()

        def run(self) -> None:
            assert threading.current_thread() is threading.main_thread()
            assert self.done.wait(5)

    def serve(app: tray._Tray) -> None:
        runs.append("served")
        app.window.stop()

    monkeypatch.setattr(tray, "_kernel32", lambda: kernel)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: last_error, raising=False)
    monkeypatch.setattr(tray, "_name_taskbar_group", lambda: None)
    monkeypatch.setattr(tray, "_let_other_app_take_focus", lambda: runs.append("focus"))
    monkeypatch.setattr(tray, "DesktopWindow", Window)
    monkeypatch.setattr(tray._Tray, "serve", serve)

    assert tray._run_app(show_window=not background) == result
    assert runs.count("served") == served
    assert ("window" in runs or kernel.signalled) is shown
    assert desktop.pages == []


def test_a_closed_window_says_once_where_the_app_is(desktop: SimpleNamespace) -> None:
    app = tray._Tray()
    app.icon = FakeIcon()
    app._window_closed()
    app._window_closed()
    assert len(app.icon.notes) == 1
    app._open_projects()
    assert desktop.pages == [tray._PROJECTS_PAGE]


def test_the_window_lists_projects_and_the_last_edit(
    desktop: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _edit(tmp_path, monkeypatch)
    board = tmp_path / "amp" / "amp.kicad_pro"
    monkeypatch.setattr(windows, "local_projects", lambda: [board])
    app = tray._Tray()
    app.status = "online"
    view = app.view()
    assert view["projects"] == [{"name": "amp", "folder": str(board.parent)}]
    assert str(view["edit"]).startswith("amp, ")
    assert view["editing"] is True


def test_taskbar_and_focus_calls_reach_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    class Library:
        def __init__(self, name: str) -> None:
            self.AllowSetForegroundWindow = calls.append
            self.SetCurrentProcessExplicitAppUserModelID = lambda text: calls.append(text.value)

    monkeypatch.setattr(ctypes, "WinDLL", Library, raising=False)
    tray._let_other_app_take_focus()
    tray._name_taskbar_group()
    assert calls == [-1, tray._APP_ID]
    script = Path(__file__).parents[2] / "packaging" / "windows" / "installer.iss"
    assert f'AppUserModelID: "{tray._APP_ID}"' in script.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("handle", "session", "stopped"),
    [(0, _busy_session, True), (7, _free_session, True), (7, _busy_session, False)],
)
def test_quitting_waits_for_the_running_session_to_end(
    monkeypatch: pytest.MonkeyPatch, handle: int, session: object, stopped: bool
) -> None:
    kernel = FakeKernel(handle)
    monkeypatch.setattr(tray, "_kernel32", lambda: kernel)
    monkeypatch.setattr(single_instance, "owner_connector_instance", session)
    monkeypatch.setattr(tray.time, "sleep", lambda _seconds: None)

    assert tray._quit_running_app(timeout=0.05) is stopped
    assert kernel.signalled is bool(handle)


@pytest.mark.parametrize(
    ("quit_ok", "records", "error", "result", "pages"),
    [
        (True, {"0" * 32}, None, 0, 1),
        (True, set(), None, 0, 0),
        (False, set(), None, 1, 0),
        (True, set(), OSError("stuck"), 1, 0),
    ],
)
def test_uninstall_cleanup_reports_what_happened(
    desktop: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    quit_ok: bool,
    records: set[str],
    error: Exception | None,
    result: int,
    pages: int,
) -> None:
    def forget(*, backup_dir: Path) -> None:
        if error:
            raise error

    monkeypatch.setattr(tray, "_quit_running_app", lambda: quit_ok)
    monkeypatch.setattr(single_instance, "owner_connector_instance", _free_session)
    monkeypatch.setattr(windows, "_paired_record_ids", lambda: records)
    monkeypatch.setattr(windows, "forget_this_computer", forget)

    assert tray._cleanup() == result
    assert len(desktop.pages) == pages


@pytest.mark.parametrize(
    ("foreign", "returncode", "result"), [(False, 0, 0), (False, 3, 3), (True, 0, 1)]
)
def test_self_check_needs_its_own_packages_and_a_working_worker(
    desktop: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    foreign: bool,
    returncode: int,
    result: int,
) -> None:
    for name in ("webview", "clr", "win32api"):
        monkeypatch.setitem(sys.modules, name, SimpleNamespace())
    monkeypatch.setitem(sys.modules, "win32job", SimpleNamespace())
    inside = str(Path(sys.prefix) / "Lib")
    path = [inside, str(desktop.state)] if foreign else [inside]
    monkeypatch.setattr(tray, "sys", SimpleNamespace(prefix=sys.prefix, path=path, executable="py"))
    monkeypatch.setattr(
        tray.subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=returncode)
    )

    assert tray._self_check() == result


@pytest.mark.parametrize(
    ("argv", "name", "result"),
    [
        (["--self-check"], "nt", 10),
        (["--quit"], "nt", 0),
        (["--cleanup"], "nt", 12),
        ([], "nt", 13),
        (["--background"], "nt", 14),
        ([], "posix", 2),
    ],
)
def test_each_installer_task_runs_on_windows_only(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], name: str, result: int
) -> None:
    monkeypatch.setattr(tray, "os", SimpleNamespace(name=name))
    monkeypatch.setattr(tray, "_redirect_output", lambda: None)
    monkeypatch.setattr(tray, "_self_check", lambda: 10)
    monkeypatch.setattr(tray, "_quit_running_app", lambda: True)
    monkeypatch.setattr(tray, "_cleanup", lambda: 12)
    monkeypatch.setattr(tray, "_run_app", lambda *, show_window: 13 if show_window else 14)

    assert tray.main(argv) == result


def test_output_goes_to_a_log_file_without_a_console(
    desktop: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    console = SimpleNamespace(stdout=None, stderr=None)
    monkeypatch.setattr(tray, "sys", console)

    tray._redirect_output()
    console.stdout.write("started")
    console.stdout.close()

    log = desktop.state / "KiCadMCPPro" / "desktop" / "app.log"
    assert log.read_text(encoding="utf-8") == "started"
    assert console.stderr is console.stdout


def test_messages_and_events_use_the_system_libraries(monkeypatch: pytest.MonkeyPatch) -> None:
    flags: list[int] = []

    class Library:
        def __init__(self, name: str, **_: object) -> None:
            self.MessageBoxW = lambda _window, _text, _title, value: flags.append(value) or 6
            for call in (
                "CreateEventW",
                "OpenEventW",
                "SetEvent",
                "WaitForSingleObject",
                "CloseHandle",
            ):
                setattr(self, call, SimpleNamespace())

    monkeypatch.setattr(ctypes, "WinDLL", Library, raising=False)

    assert tray._message("Undo?", question=True) is True
    assert flags[0] & 0x4, "a question offers Yes and No"
    assert flags[0] & 0x100, "No is the default button"
    assert tray._kernel32().CreateEventW.argtypes


def test_pairing_shows_the_code_and_opens_the_approval_page(
    desktop: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    codes: list[tuple[str, str]] = []

    def ensure(origin: str, alias: str, approve: Callable[[str, str, str], None]) -> None:
        approve(f"{origin}/devices", "challenge-value", "4821")

    monkeypatch.setattr(windows, "ensure_device", ensure)
    monkeypatch.setattr(user_cli, "_resolve_device_alias", lambda _name: "bench")

    windows.WindowsPorts(lambda code, page: codes.append((code, page))).pair()

    assert desktop.pages[0].endswith("#challenge=challenge-value&code=4821")
    assert codes == [("4821", desktop.pages[0])]


def test_the_saved_pairing_is_read_through_the_connector(monkeypatch: pytest.MonkeyPatch) -> None:
    device = SimpleNamespace(record_id="a" * 32)
    monkeypatch.setattr(windows, "selected_device", lambda: device)
    monkeypatch.setattr(windows, "selected_project", lambda: None)
    ports = windows.WindowsPorts(lambda _code, _page: None)

    assert ports.saved_device() is device
    assert ports.saved_project() is None
    assert windows._paired_record_ids() == {"a" * 32}
    monkeypatch.setattr(windows, "stop_and_remove_owner_task", lambda: True)
    assert windows._stop_background_task() is True


@pytest.mark.anyio
async def test_a_device_without_a_project_stays_online(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    async def run_device_only(device: object, **options: object) -> None:
        calls.append(device)

    monkeypatch.setattr(windows, "owner_recovery_pending", lambda: True)
    monkeypatch.setattr(windows, "resume_owner_recovery", lambda origin, stop: calls.append(origin))
    monkeypatch.setattr(windows, "run_device_only", run_device_only)

    await windows.WindowsPorts(lambda _code, _page: None).run_device(
        "device", asyncio.Event(), lambda _message: None
    )

    assert calls == [windows.DEFAULT_CLOUD_ORIGIN, "device"]


@pytest.mark.parametrize("refusal", [None, click.ClickException("Ask the owner to approve.")])
def test_a_project_passes_the_terminal_ownership_checks(
    monkeypatch: pytest.MonkeyPatch, refusal: click.ClickException | None
) -> None:
    calls: list[str] = []

    def prepare(project: object, *, interactive: bool) -> None:
        calls.append("prepare")
        if refusal:
            raise refusal

    monkeypatch.setattr(windows, "owner_recovery_pending", lambda: False)
    monkeypatch.setattr(
        windows, "remember_existing_project_device", lambda *_, **__: calls.append("remember")
    )
    monkeypatch.setattr(user_cli, "_prepare_remote_connector", prepare)

    if refusal:
        with pytest.raises(ValueError, match="approve"):
            windows._prepare_project_session(SimpleNamespace())  # type: ignore[arg-type]
    else:
        windows._prepare_project_session(SimpleNamespace())  # type: ignore[arg-type]
    assert calls == ["remember", "prepare"]


def test_an_unusable_backup_store_stops_editing(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse() -> None:
        raise click.ClickException("The backup folder is not private.")

    monkeypatch.setattr(user_cli, "_prepare_edit_replay_storage", refuse)

    with pytest.raises(ValueError, match="not private"):
        windows._prepare_edit_storage()


def _identity(**changes: object) -> SimpleNamespace:
    values = {
        "record_id": "a" * 32,
        "origin": windows.DEFAULT_CLOUD_ORIGIN,
        "owner_sub": "owner",
        "device_id": "device",
        "project_id": "project",
    }
    return SimpleNamespace(**{**values, **changes})


@pytest.mark.parametrize(
    ("cloud", "finding", "detached"),
    [
        ("project_missing", "recovered", True),
        ("device_revoked", "removed", False),
        ("unverified", "removed", False),
        ("unavailable", "offline", False),
        ("device_disabled", "needs_attention", False),
        ("active", "needs_attention", False),
    ],
)
def test_a_refusal_is_explained_by_cloud(
    monkeypatch: pytest.MonkeyPatch, cloud: str, finding: str, detached: bool
) -> None:
    calls: list[object] = []
    monkeypatch.setattr(windows, "project_without_folder", lambda: None)
    monkeypatch.setattr(windows, "selected_device", _identity)
    monkeypatch.setattr(windows, "selected_project", _identity)
    monkeypatch.setattr(windows, "verified_device_key", lambda _device: "key")
    monkeypatch.setattr(
        windows, "inspect_inventory", lambda *asked: calls.append(asked[3]) or cloud
    )
    monkeypatch.setattr(windows, "detach_missing_project", lambda *_: calls.append("detached"))

    assert windows.WindowsPorts(lambda _code, _page: None).diagnose() == finding
    assert calls == ["project", "detached"] if detached else calls == ["project"]


def test_local_reasons_are_found_without_asking_cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    def ask(*_: object) -> str:
        raise AssertionError("Cloud cannot answer this")

    monkeypatch.setattr(windows, "inspect_inventory", ask)
    ports = windows.WindowsPorts(lambda _code, _page: None)
    monkeypatch.setattr(windows, "project_without_folder", _identity)
    assert ports.diagnose() == "folder_missing"
    monkeypatch.setattr(windows, "project_without_folder", lambda: None)
    monkeypatch.setattr(windows, "selected_project", lambda: None)
    monkeypatch.setattr(windows, "selected_device", lambda: None)
    assert ports.diagnose() == "not_approved"
    monkeypatch.setattr(windows, "selected_device", lambda: _identity(origin="https://x.example"))
    assert ports.diagnose() == "needs_attention"


def test_pairing_again_replaces_only_this_account(
    desktop: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}
    monkeypatch.setattr(windows, "repair_device_only", lambda **options: seen.update(options))
    monkeypatch.setattr(user_cli, "_resolve_device_alias", lambda _name: "bench")
    released: list[object] = []
    monkeypatch.setattr(windows, "release_project_without_folder", released.append)

    ports = windows.WindowsPorts(lambda _code, _page: None)
    ports.pair_again()
    ports.leave_project()

    assert (seen["origin"], seen["alias"]) == (windows.DEFAULT_CLOUD_ORIGIN, "bench")
    assert seen["stop_previous"] is windows._stop_background_task
    assert released == [windows._stop_background_task]


def test_local_projects_come_from_the_saved_selection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def folder(name: str) -> SimpleNamespace:
        return SimpleNamespace(directory=tmp_path / name, filename_stem=name)

    monkeypatch.setattr(windows, "selected_project", _identity)
    monkeypatch.setattr(windows, "selected_device", _identity)
    monkeypatch.setattr(windows, "inspect_owner_selected_project", lambda _project: folder("b"))
    monkeypatch.setattr(windows, "existing_targets", lambda _device: [folder("b"), folder("A")])
    assert [file.name for file in windows.local_projects()] == ["A.kicad_pro", "b.kicad_pro"]

    def denied() -> object:
        raise ValueError("denied")

    monkeypatch.setattr(windows, "selected_project", denied)
    assert windows.local_projects() == []
