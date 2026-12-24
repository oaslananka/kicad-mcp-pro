"""Pre-write project snapshots that let the owner undo a remote edit."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from kicad_mcp.cloud_write_snapshots import (
    MAX_SNAPSHOTS,
    SnapshotConflictError,
    SnapshotError,
    begin_snapshot,
    finish_snapshot,
    list_snapshots,
    restore_snapshot,
)


def _project(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "board.kicad_sch").write_text("v1", encoding="utf8")
    return project, tmp_path / "snapshots"


def _write(root, project, text, now):
    sid = begin_snapshot(root, project_dir=project, tool_name="sch_add_symbol", now_unix_ms=now)
    (project / "board.kicad_sch").write_text(text, encoding="utf8")
    finish_snapshot(root, sid)
    return sid


def test_restore_returns_previous_content_and_removes_created_files(tmp_path) -> None:
    project, root = _project(tmp_path)
    sid = begin_snapshot(root, project_dir=project, tool_name="sch_create_sheet", now_unix_ms=1)
    (project / "board.kicad_sch").write_text("v2", encoding="utf8")
    (project / "sub.kicad_sch").write_text("new", encoding="utf8")
    finish_snapshot(root, sid)
    assert sorted(restore_snapshot(root, sid)) == ["board.kicad_sch", "sub.kicad_sch"]
    assert (project / "board.kicad_sch").read_text(encoding="utf8") == "v1"
    assert not (project / "sub.kicad_sch").exists()


def test_restore_brings_back_a_deleted_file_and_its_folder(tmp_path) -> None:
    project, root = _project(tmp_path)
    nested = project / "lib.pretty"
    nested.mkdir()
    (nested / "part.kicad_mod").write_bytes(b"footprint")
    sid = begin_snapshot(root, project_dir=project, tool_name="x", now_unix_ms=1)
    (nested / "part.kicad_mod").unlink()
    nested.rmdir()
    finish_snapshot(root, sid)
    assert restore_snapshot(root, sid) == ["lib.pretty/part.kicad_mod"]
    assert (nested / "part.kicad_mod").read_bytes() == b"footprint"


def test_older_snapshot_needs_force_after_a_later_change(tmp_path) -> None:
    project, root = _project(tmp_path)
    first = _write(root, project, "v2", 1)
    _write(root, project, "v3", 2)
    with pytest.raises(SnapshotConflictError) as error:
        restore_snapshot(root, first)
    assert error.value.files == ("board.kicad_sch",)
    assert (project / "board.kicad_sch").read_text(encoding="utf8") == "v3"
    assert restore_snapshot(root, first, force=True) == ["board.kicad_sch"]
    assert (project / "board.kicad_sch").read_text(encoding="utf8") == "v1"


def test_restored_snapshot_is_consumed_so_undo_steps_back_again(tmp_path) -> None:
    project, root = _project(tmp_path)
    first = _write(root, project, "v2", 1)
    second = _write(root, project, "v3", 2)
    assert [item.snapshot_id for item in list_snapshots(root)] == [second, first]
    restore_snapshot(root, second)
    assert [item.snapshot_id for item in list_snapshots(root)] == [first]
    restore_snapshot(root, first)
    assert (project / "board.kicad_sch").read_text(encoding="utf8") == "v1"


def test_interrupted_write_stays_restorable_only_with_force(tmp_path) -> None:
    project, root = _project(tmp_path)
    sid = begin_snapshot(root, project_dir=project, tool_name="x", now_unix_ms=1)
    (project / "board.kicad_sch").write_text("half", encoding="utf8")
    (entry,) = list_snapshots(root)
    assert entry.complete is False
    assert entry.changed == ("board.kicad_sch",)
    with pytest.raises(SnapshotConflictError):
        restore_snapshot(root, sid)
    restore_snapshot(root, sid, force=True)
    assert (project / "board.kicad_sch").read_text(encoding="utf8") == "v1"


def test_root_inside_project_is_refused(tmp_path) -> None:
    project, _ = _project(tmp_path)
    with pytest.raises(SnapshotError):
        begin_snapshot(project / ".state", project_dir=project, tool_name="x", now_unix_ms=1)
    assert not (project / ".state").exists()


def test_unchanged_write_leaves_no_snapshot(tmp_path) -> None:
    project, root = _project(tmp_path)
    finish_snapshot(root, begin_snapshot(root, project_dir=project, tool_name="x", now_unix_ms=1))
    assert list_snapshots(root) == []


def test_backups_git_and_unrelated_files_are_not_tracked(tmp_path) -> None:
    project, root = _project(tmp_path)
    for folder in (".git", "board-backups"):
        (project / folder).mkdir()
    sid = begin_snapshot(root, project_dir=project, tool_name="x", now_unix_ms=1)
    (project / ".git" / "a.kicad_sch").write_text("x", encoding="utf8")
    (project / "board-backups" / "b.kicad_sch").write_text("x", encoding="utf8")
    (project / "notes.txt").write_text("x", encoding="utf8")
    finish_snapshot(root, sid)
    assert list_snapshots(root) == []


def test_oversized_project_refuses_the_snapshot(tmp_path, monkeypatch) -> None:
    project, root = _project(tmp_path)
    monkeypatch.setattr("kicad_mcp.cloud_write_snapshots.MAX_SNAPSHOT_BYTES", 1)
    with pytest.raises(SnapshotError):
        begin_snapshot(root, project_dir=project, tool_name="x", now_unix_ms=1)
    assert list_snapshots(root) == []


def test_only_the_newest_snapshots_are_kept(tmp_path, monkeypatch) -> None:
    project, root = _project(tmp_path)
    monkeypatch.setattr("kicad_mcp.cloud_write_snapshots.MAX_SNAPSHOTS", 2)
    ids = [_write(root, project, f"v{n}", n) for n in (2, 3, 4, 5)]
    # The two newest, plus the first of the day.
    assert [item.snapshot_id for item in list_snapshots(root)] == [ids[3], ids[2], ids[0]]


def test_the_first_backup_of_a_day_survives_many_small_writes(tmp_path) -> None:
    project, root = _project(tmp_path)
    ids = [_write(root, project, f"v{n}", n) for n in range(2, 62)]
    kept = [item.snapshot_id for item in list_snapshots(root)]
    assert len(kept) == MAX_SNAPSHOTS + 1
    assert kept[-1] == ids[0]
    restore_snapshot(root, ids[0], force=True)
    assert (project / "board.kicad_sch").read_text(encoding="utf8") == "v1"


def test_each_project_keeps_its_own_first_backup_of_the_day(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("kicad_mcp.cloud_write_snapshots.MAX_SNAPSHOTS", 1)
    project, root = _project(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    (other / "board.kicad_sch").write_text("v1", encoding="utf8")
    first = _write(root, project, "v2", 1)
    others = _write(root, other, "v2", 2)
    last = _write(root, project, "v3", 3)
    assert [item.snapshot_id for item in list_snapshots(root)] == [last, others, first]


def test_protected_backups_expire_after_thirty_days(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("kicad_mcp.cloud_write_snapshots.MAX_SNAPSHOTS", 1)
    project, root = _project(tmp_path)
    day = 86_400_000
    _write(root, project, "v2", 1)
    recent = _write(root, project, "v3", 5 * day)
    newest = _write(root, project, "v4", 31 * day + 2)
    assert [item.snapshot_id for item in list_snapshots(root)] == [newest, recent]


@pytest.mark.parametrize("snapshot_id", ["", "..", "../x", "a" * 31, "g" * 32])
def test_unknown_or_malformed_id_is_refused(tmp_path, snapshot_id) -> None:
    _, root = _project(tmp_path)
    with pytest.raises(SnapshotError):
        restore_snapshot(root, snapshot_id)


def test_tampered_metadata_cannot_write_outside_the_project(tmp_path) -> None:
    project, root = _project(tmp_path)
    sid = _write(root, project, "v2", 1)
    meta_path = root / sid / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf8"))
    meta["before"]["../escape.kicad_sch"] = meta["before"]["board.kicad_sch"]
    meta_path.write_text(json.dumps(meta), encoding="utf8")
    with pytest.raises(SnapshotError):
        restore_snapshot(root, sid, force=True)
    assert not (tmp_path / "escape.kicad_sch").exists()
    assert (project / "board.kicad_sch").read_text(encoding="utf8") == "v2"


def test_case_only_rename_does_not_lose_the_file(tmp_path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    root = tmp_path / "snapshots"
    (project / "Board.kicad_sch").write_text("v1", encoding="utf8")
    sid = begin_snapshot(root, project_dir=project, tool_name="x", now_unix_ms=1)
    (project / "Board.kicad_sch").rename(project / "board.kicad_sch")
    (project / "board.kicad_sch").write_text("v2", encoding="utf8")
    finish_snapshot(root, sid)
    restore_snapshot(root, sid)
    assert [p.name for p in project.iterdir()] == ["Board.kicad_sch"]
    assert (project / "Board.kicad_sch").read_text(encoding="utf8") == "v1"


def test_an_edit_that_passes_the_size_limit_stays_undoable(tmp_path, monkeypatch) -> None:
    project, root = _project(tmp_path)
    monkeypatch.setattr("kicad_mcp.cloud_write_snapshots.MAX_SNAPSHOT_BYTES", 10)
    sid = _write(root, project, "x" * 100, 1)
    (entry,) = list_snapshots(root)
    assert (entry.snapshot_id, entry.complete) == (sid, True)
    restore_snapshot(root, sid)
    assert (project / "board.kicad_sch").read_text(encoding="utf8") == "v1"


def test_later_unbackable_files_do_not_block_undo(tmp_path, monkeypatch) -> None:
    project, root = _project(tmp_path)
    monkeypatch.setattr("kicad_mcp.cloud_write_snapshots.MAX_SNAPSHOT_BYTES", 10)
    sid = _write(root, project, "v2", 1)
    (project / "big.kicad_pcb").write_text("x" * 100, encoding="utf8")
    original = tmp_path / "outside.kicad_sym"
    original.write_text("shared", encoding="utf8")
    os.link(original, project / "shared.kicad_sym")
    assert restore_snapshot(root, sid) == ["board.kicad_sch"]
    assert (project / "board.kicad_sch").read_text(encoding="utf8") == "v1"
    assert (project / "big.kicad_pcb").exists()
    assert (project / "shared.kicad_sym").read_text(encoding="utf8") == "shared"


def test_the_backup_holds_what_was_copied(tmp_path, monkeypatch) -> None:
    project, root = _project(tmp_path)
    real = shutil.copyfile

    def saved_by_kicad_meanwhile(source, target):
        Path(source).write_text("saved meanwhile", encoding="utf8")
        return real(source, target)

    monkeypatch.setattr("shutil.copyfile", saved_by_kicad_meanwhile)
    sid = begin_snapshot(root, project_dir=project, tool_name="x", now_unix_ms=1)
    monkeypatch.setattr("shutil.copyfile", real)
    (project / "board.kicad_sch").write_text("v2", encoding="utf8")
    finish_snapshot(root, sid)
    restore_snapshot(root, sid)
    assert (project / "board.kicad_sch").read_text(encoding="utf8") == "saved meanwhile"


@pytest.mark.parametrize(
    "name", [".kicad-mcp/variants.json", "output/.kicad_mcp_spice_directives.cir"]
)
def test_files_the_tools_keep_state_in_are_backed_up(tmp_path, name) -> None:
    project, root = _project(tmp_path)
    state = project / name
    state.parent.mkdir()
    state.write_text("old", encoding="utf8")
    sid = begin_snapshot(root, project_dir=project, tool_name="x", now_unix_ms=1)
    state.write_text("new", encoding="utf8")
    finish_snapshot(root, sid)
    assert restore_snapshot(root, sid) == [name]
    assert state.read_text(encoding="utf8") == "old"


def test_listing_names_the_files_undo_will_delete(tmp_path) -> None:
    project, root = _project(tmp_path)
    begin_snapshot(root, project_dir=project, tool_name="x", now_unix_ms=1)
    (project / "board.kicad_sch").write_text("half", encoding="utf8")
    (project / "mine.kicad_sch").write_text("new", encoding="utf8")
    (entry,) = list_snapshots(root)
    assert entry.changed == ("board.kicad_sch", "mine.kicad_sch")
    assert entry.removed == ("mine.kicad_sch",)
