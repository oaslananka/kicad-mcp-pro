"""Local backups taken before every remote write, so the owner can undo it.

Each snapshot is a folder outside the project (remote tools are confined to the
project, so they cannot reach it) holding the previous bytes of the tracked
KiCad and tool state files and their hashes before and after the write. A write that changes
nothing leaves no snapshot; restoring one consumes it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from kicad_mcp.cloud_local_registry import default_registry_root
from kicad_mcp.export.output_safety import (
    publish_staged_export,
    require_safe_export_dir,
    require_safe_export_file,
    safe_export_file,
    staged_export_file,
)

MAX_SNAPSHOT_BYTES = 200 * 1024 * 1024
MAX_SNAPSHOTS = 50
# The first backup of each project's day also stays, so a run of small writes
# cannot push the earlier state out.
PROTECTED_DAYS = 30
_DAY_MS = 86_400_000

_SUFFIXES = (
    ".kicad_pro",
    ".kicad_sch",
    ".kicad_pcb",
    ".kicad_sym",
    ".kicad_mod",
    ".kicad_dru",
)
# The last one is where the simulation tools keep their SPICE directives.
_NAMES = frozenset({"sym-lib-table", "fp-lib-table", ".kicad_mcp_spice_directives.cir"})
_STATE_DIR = ".kicad-mcp"  # variants, rules and other state the write tools keep
_ID = re.compile(r"[0-9a-f]{32}")
_SHA = re.compile(r"[0-9a-f]{64}")
_INVALID_RECORD = "The snapshot record is not valid."


class SnapshotError(ValueError):
    """A snapshot could not be taken, read or restored safely."""


class SnapshotConflictError(SnapshotError):
    """Files changed again after the write this snapshot belongs to."""

    def __init__(self, files: tuple[str, ...]) -> None:
        super().__init__("Files changed after this edit: " + ", ".join(files))
        self.files = files


@dataclass(frozen=True, slots=True)
class Snapshot:
    snapshot_id: str
    project_dir: Path
    tool_name: str
    created_unix_ms: int
    changed: tuple[str, ...]  # POSIX paths relative to the project
    complete: bool
    removed: tuple[str, ...] = ()  # changed files that undo deletes


def default_snapshot_root() -> Path:
    return default_registry_root() / "snapshots"


def _tracked(name: str) -> bool:
    return name in _NAMES or name.lower().endswith(_SUFFIXES)


def _backable(path: Path, *, strict: bool) -> bool:
    if safe_export_file(path):
        return True
    if strict:
        raise SnapshotError("A project file cannot be backed up safely.")
    return False


def _entered(folder_name: str) -> bool:
    return folder_name != ".git" and not folder_name.endswith("-backups")


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _walk(directory: Path, *, strict: bool, state: bool = False) -> Iterator[Path]:
    """Yield tracked files without following links or entering backup folders.

    ``strict`` refuses a tracked link or unsafe file, which a backup needs. Undo
    skips them instead: it never follows one and they must not block it.
    """
    for child in sorted(directory.iterdir()):
        in_state = state or child.name == _STATE_DIR
        tracked = in_state or _tracked(child.name)
        if _is_link(child):
            if tracked and strict:
                # A tool could write through this link; it cannot be backed up safely.
                raise SnapshotError("A project file is a link and cannot be backed up.")
        elif child.is_dir():
            if _entered(child.name):
                yield from _walk(child, strict=strict, state=in_state)
        elif tracked and _backable(child, strict=strict):
            yield child


def _digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _write_meta(folder: Path, meta: dict[str, object]) -> None:
    staged = folder / "meta.json.new"
    staged.write_text(json.dumps(meta), encoding="utf-8")
    os.replace(staged, folder / "meta.json")


def _relative(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or "\\" in value
        or ":" in value
        or any(part in {"", ".", ".."} for part in value.split("/"))
    ):
        raise SnapshotError(_INVALID_RECORD)
    return value


def _hashes(value: object) -> dict[str, str]:
    if not isinstance(value, dict):
        raise SnapshotError(_INVALID_RECORD)
    result: dict[str, str] = {}
    for name, digest in value.items():
        if not isinstance(digest, str) or _SHA.fullmatch(digest) is None:
            raise SnapshotError(_INVALID_RECORD)
        result[_relative(name)] = digest
    return result


@dataclass(frozen=True, slots=True)
class _Record:
    project_dir: Path
    tool_name: str
    created_unix_ms: int
    before: dict[str, str]
    after: dict[str, str] | None


def _read(root: Path, snapshot_id: str) -> _Record:
    if not isinstance(snapshot_id, str) or _ID.fullmatch(snapshot_id) is None:
        raise SnapshotError("No snapshot has that id.")
    try:
        meta = json.loads((root / snapshot_id / "meta.json").read_text(encoding="utf-8"))
        project_dir = Path(meta["projectDir"])
        tool_name = meta["toolName"]
        created = meta["createdUnixMs"]
        before = meta["before"]
        after = meta["after"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SnapshotError("No snapshot has that id.") from exc
    if not project_dir.is_absolute() or not isinstance(tool_name, str) or type(created) is not int:
        raise SnapshotError(_INVALID_RECORD)
    return _Record(
        project_dir,
        tool_name,
        created,
        _hashes(before),
        None if after is None else _hashes(after),
    )


def _differences(left: dict[str, str], right: dict[str, str]) -> tuple[str, ...]:
    return tuple(sorted(n for n in left.keys() | right.keys() if left.get(n) != right.get(n)))


def _current_hashes(project_dir: Path) -> dict[str, str]:
    """Hash what is there now. No size limit: an existing backup must stay usable."""
    try:
        return {
            path.relative_to(project_dir).as_posix(): _digest(path)
            for path in _walk(project_dir, strict=False)
        }
    except OSError as exc:
        raise SnapshotError("The project folder cannot be read.") from exc


def begin_snapshot(root: Path, *, project_dir: Path, tool_name: str, now_unix_ms: int) -> str:
    """Copy the tracked files before a write. Raises when no safe backup is possible."""
    project = project_dir.resolve()
    if root.resolve().is_relative_to(project):
        raise SnapshotError("The backup folder is inside the project folder.")
    snapshot_id = uuid.uuid4().hex
    folder = root / snapshot_id
    try:
        (folder / "before").mkdir(parents=True, mode=0o700)
        before: dict[str, str] = {}
        total = 0
        for path in _walk(project, strict=True):
            total += path.stat().st_size
            if total > MAX_SNAPSHOT_BYTES:
                raise SnapshotError("The project is too large to back up.")
            name = path.relative_to(project).as_posix()
            target = folder / "before" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            # Hash the copy, so the record always matches what can be restored.
            before[name] = _digest(target)
        _write_meta(
            folder,
            {
                "projectDir": str(project),
                "toolName": tool_name,
                "createdUnixMs": now_unix_ms,
                "before": before,
                "after": None,
            },
        )
    except SnapshotError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    except OSError as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise SnapshotError("The project could not be backed up.") from exc
    return snapshot_id


def finish_snapshot(root: Path, snapshot_id: str, *, keep_unchanged: bool = False) -> None:
    """Record what the write changed; drop the snapshot when it changed nothing.

    ``keep_unchanged`` is for a failed call: the worker may still finish the
    write later, so the backup stays, without after-hashes.
    """
    record = _read(root, snapshot_id)
    after = _current_hashes(record.project_dir)
    if after == record.before:
        if not keep_unchanged:
            shutil.rmtree(root / snapshot_id, ignore_errors=True)
        return
    _write_meta(
        root / snapshot_id,
        {
            "projectDir": str(record.project_dir),
            "toolName": record.tool_name,
            "createdUnixMs": record.created_unix_ms,
            "before": record.before,
            "after": after,
        },
    )
    _prune(root, record.created_unix_ms)


def _prune(root: Path, now_unix_ms: int) -> None:
    entries = list_snapshots(root)
    # Newest first, so the last one seen for a project and day is its oldest.
    first_of_day = {
        (entry.project_dir, entry.created_unix_ms // _DAY_MS): entry.snapshot_id
        for entry in entries
    }
    protected = {
        snapshot_id
        for (_, day), snapshot_id in first_of_day.items()
        if now_unix_ms // _DAY_MS - day <= PROTECTED_DAYS
    }
    for stale in entries[MAX_SNAPSHOTS:]:
        if stale.snapshot_id not in protected:
            shutil.rmtree(root / stale.snapshot_id, ignore_errors=True)


def list_snapshots(root: Path) -> list[Snapshot]:
    """Return readable snapshots, newest first."""
    result: list[Snapshot] = []
    try:
        folders = list(root.iterdir())
    except FileNotFoundError:
        return result
    for folder in folders:
        try:
            record = _read(root, folder.name)
            after = record.after
            changed = _differences(
                record.before,
                _current_hashes(record.project_dir) if after is None else after,
            )
        except SnapshotError:
            continue
        result.append(
            Snapshot(
                folder.name,
                record.project_dir,
                record.tool_name,
                record.created_unix_ms,
                changed,
                after is not None,
                tuple(name for name in changed if name not in record.before),
            )
        )
    result.sort(key=lambda item: (item.created_unix_ms, item.snapshot_id), reverse=True)
    return result


def _destination(project_dir: Path, name: str) -> Path:
    """Resolve a tracked path for writing, refusing any redirected component."""
    path = project_dir
    parts = name.split("/")
    for part in parts[:-1]:
        path = require_safe_export_dir(path / part)
        path.mkdir(exist_ok=True)
    return require_safe_export_file(path / parts[-1])


def _saved_contents(
    saved: Path, changed: tuple[str, ...], before: dict[str, str]
) -> dict[str, bytes]:
    """Read and verify every saved copy before anything in the project is touched."""
    contents: dict[str, bytes] = {}
    for name in changed:
        if name not in before:
            continue
        data = (saved / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != before[name]:
            raise SnapshotError("The saved copy is damaged.")
        contents[name] = data
    return contents


def restore_snapshot(root: Path, snapshot_id: str, *, force: bool = False) -> list[str]:
    """Put back the files as they were before the write and consume the snapshot."""
    record = _read(root, snapshot_id)
    current = _current_hashes(record.project_dir)
    before, after = record.before, record.after
    changed = _differences(before, current if after is None else after)
    if after is None:
        conflicts = changed
    else:
        conflicts = tuple(n for n in changed if current.get(n) not in (after.get(n), before.get(n)))
    if conflicts and not force:
        raise SnapshotConflictError(conflicts)
    saved = root / snapshot_id / "before"
    try:
        contents = _saved_contents(saved, changed, before)
        # Delete first: on Windows a name differing only in case is the same file.
        for name in changed:
            if name not in contents:
                _destination(record.project_dir, name).unlink(missing_ok=True)
        for name in contents:
            destination = _destination(record.project_dir, name)
            with staged_export_file(destination) as staged:
                staged.write_bytes(contents[name])
                publish_staged_export(staged, destination)
    except SnapshotError:
        raise
    except (OSError, ValueError) as exc:
        raise SnapshotError("The files could not be restored.") from exc
    shutil.rmtree(root / snapshot_id, ignore_errors=True)
    return list(changed)
