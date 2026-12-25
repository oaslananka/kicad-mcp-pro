"""The desktop app's menu, undo wording, uninstall cleanup and Windows ports.

Nothing here reads or writes the real Windows credential vault.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp import cloud_desktop_tray as tray
from kicad_mcp import cloud_desktop_windows as windows


@pytest.mark.parametrize(
    ("status", "toggle"),
    [("online", "Pause"), ("offline", "Pause"), ("paused", "Resume"), ("needs_attention", "Retry")],
)
def test_the_menu_offers_the_one_action_that_fits(status: str, toggle: str) -> None:
    items = tray.menu_model(status, code=None)
    actions = {item.action: item.label for item in items if item.action}
    assert actions["toggle"] == toggle
    assert set(actions) == {"open", "toggle", "undo", "quit"}
    assert items[0].action is None
    assert items[0].label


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

    await windows.WindowsPorts(lambda _code: None).run_project(
        SimpleNamespace(origin=origin), asyncio.Event(), lambda _message: None
    )

    assert seen["allow_native_write"] is editing
