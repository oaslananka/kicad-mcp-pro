"""The owner can undo a remote edit from their own terminal."""

from __future__ import annotations

from pathlib import Path

import pytest
from click import unstyle
from typer.testing import CliRunner

from kicad_mcp.cloud_write_snapshots import (
    begin_snapshot,
    default_snapshot_root,
    finish_snapshot,
    list_snapshots,
)
from kicad_mcp.server import app


@pytest.fixture
def edited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    monkeypatch.setattr(
        "kicad_mcp.cloud_write_snapshots.default_registry_root", lambda: tmp_path / "state"
    )
    monkeypatch.setattr("kicad_mcp.cloud_user_cli._owner_terminal", lambda: True)
    project = tmp_path / "project"
    project.mkdir()
    target = project / "board.kicad_sch"

    def write(text, now):
        sid = begin_snapshot(
            default_snapshot_root(),
            project_dir=project,
            tool_name="sch_add_symbol",
            now_unix_ms=now,
        )
        target.write_text(text, encoding="utf8")
        finish_snapshot(default_snapshot_root(), sid)
        return sid

    target.write_text("v1", encoding="utf8")
    return target, write


def _run(*args: str, confirm: str = "y\n"):
    result = CliRunner().invoke(app, ["cloud", "undo", *args], input=confirm)
    return result, unstyle(result.output)


def test_undo_restores_latest_and_asks_to_close_kicad(edited) -> None:
    target, write = edited
    write("v2", 1)
    write("v3", 2)
    result, output = _run()
    assert result.exit_code == 0, output
    assert target.read_text(encoding="utf8") == "v2"
    assert "board.kicad_sch" in output
    assert "Close KiCad" in output


def test_undo_declined_changes_nothing(edited) -> None:
    target, write = edited
    write("v2", 1)
    result, _ = _run(confirm="n\n")
    assert result.exit_code != 0
    assert target.read_text(encoding="utf8") == "v2"
    assert len(list_snapshots(default_snapshot_root())) == 1


def test_undo_refuses_noninteractive(edited, monkeypatch) -> None:
    target, write = edited
    write("v2", 1)
    monkeypatch.setattr("kicad_mcp.cloud_user_cli._owner_terminal", lambda: False)
    result, _ = _run()
    assert result.exit_code != 0
    assert target.read_text(encoding="utf8") == "v2"


def test_undo_conflict_names_files_and_force(edited) -> None:
    target, write = edited
    write("v2", 1)
    target.write_text("manual change", encoding="utf8")
    result, output = _run()
    assert result.exit_code != 0
    assert "board.kicad_sch" in output
    assert "--force" in output
    assert target.read_text(encoding="utf8") == "manual change"
    result, output = _run("--force")
    assert result.exit_code == 0, output
    assert target.read_text(encoding="utf8") == "v1"


def test_undo_list_shows_id_tool_and_project(edited) -> None:
    target, write = edited
    sid = write("v2", 1)
    result, output = _run("--list")
    assert result.exit_code == 0, output
    assert sid in output
    assert "sch_add_symbol" in output
    assert target.parent.name in output
    assert target.read_text(encoding="utf8") == "v2"


def test_undo_with_nothing_to_undo_says_so(edited) -> None:
    result, output = _run()
    assert result.exit_code == 1
    assert "nothing to undo" in output.lower()


def test_undo_an_unknown_id_is_refused(edited) -> None:
    _, write = edited
    write("v2", 1)
    result, output = _run("0" * 32)
    assert result.exit_code != 0
    assert "No snapshot" in output


def test_undo_says_which_files_it_will_delete(edited) -> None:
    target, write = edited
    sid = begin_snapshot(
        default_snapshot_root(), project_dir=target.parent, tool_name="x", now_unix_ms=1
    )
    (target.parent / "mine.kicad_sch").write_text("new", encoding="utf8")
    result, output = _run(sid, "--force", confirm="n\n")
    assert result.exit_code != 0
    assert "mine.kicad_sch  (will be deleted)" in output
    assert (target.parent / "mine.kicad_sch").exists()
