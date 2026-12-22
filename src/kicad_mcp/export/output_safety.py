"""Reject unsafe existing export destinations without following links.

The caller first resolves its output directory using the workspace policy.
These checks cover project-provided filesystem entries at export time; they
are not a sandbox against a concurrent process changing the filesystem.
"""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from ..errors import UnsafePathError


def _redirected(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _regular(info: os.stat_result) -> bool:
    return not _redirected(info) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def safe_export_file(path: Path) -> bool:
    """Allow a missing destination or an ordinary, singly linked file."""
    try:
        return _regular(path.lstat())
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False


def safe_export_tree(path: Path) -> bool:
    """Check an existing output tree without traversing redirected entries."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False
    if _redirected(info) or not stat.S_ISDIR(info.st_mode):
        return False
    pending = [path]
    try:
        while pending:
            directory = pending.pop()
            info = directory.lstat()
            if _redirected(info) or not stat.S_ISDIR(info.st_mode):
                return False
            for child in directory.iterdir():
                info = child.lstat()
                if _redirected(info):
                    return False
                if stat.S_ISDIR(info.st_mode):
                    pending.append(child)
                elif not _regular(info):
                    return False
    except (OSError, ValueError):
        return False
    return True


def require_safe_export_dir(path: Path) -> Path:
    """Allow a missing directory or an ordinary one; reject links and other entries."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return path
    except (OSError, ValueError) as exc:
        raise UnsafePathError("Refusing unreadable output directory.") from exc
    if _redirected(info) or not stat.S_ISDIR(info.st_mode):
        raise UnsafePathError("Refusing redirected or non-directory output directory.")
    return path


def require_safe_export_file(path: Path) -> Path:
    """Reject a redirected, hard-linked, or non-regular output entry."""
    if not safe_export_file(path):
        raise UnsafePathError("Refusing redirected or non-regular output file.")
    return path


def require_safe_export_target(path: Path) -> Path:
    """Reject a CLI destination, file or directory, that is or contains a link.

    ``kicad-cli`` follows links at ``--output``, so check before handing it over.
    """
    if not (safe_export_file(path) or safe_export_tree(path)):
        raise UnsafePathError("Refusing redirected or non-regular output destination.")
    return path


@contextmanager
def staged_export_file(destination: Path) -> Iterator[Path]:
    """Give the CLI a fresh file in the already confined output directory.

    The caller must validate and explicitly publish the result. A failed
    generation never reads or republishes a pre-existing report.
    """
    require_safe_export_file(destination)
    with TemporaryDirectory(prefix=".report-", dir=destination.parent) as stage:
        yield Path(stage) / destination.name


def publish_staged_export(staged: Path, destination: Path) -> None:
    """Publish a regular freshly generated file without following destination links."""
    require_safe_export_file(staged)
    require_safe_export_file(destination)
    staged.replace(destination)


def write_export_text(destination: Path, text: str, *, encoding: str = "utf-8") -> Path:
    """Write a fixed-name output without following a link at the destination.

    The text is written to a fresh private file in the destination directory and
    then replaces the destination entry itself, so a committed symlink or hard
    link is refused (or replaced), never written through.
    """
    require_safe_export_file(destination)
    with staged_export_file(destination) as staged:
        staged.write_text(text, encoding=encoding)
        publish_staged_export(staged, destination)
    return destination


def project_state_dir(project_dir: Path, *parts: str) -> Path:
    """Create or return a project-local state directory without following links.

    Every component below ``project_dir`` is checked with ``lstat`` before and
    after it is created, so a committed symlink (live or dangling) or a regular
    file under a state name such as ``.kicad-mcp`` is refused and nothing is
    created through it.
    """
    current = project_dir
    for part in parts:
        current = current / part
        require_safe_export_dir(current)
        current.mkdir(exist_ok=True)
        require_safe_export_dir(current)
    return current


def project_state_file(project_dir: Path, *parts: str) -> Path:
    """Return a project-local state file path whose directories and entry are safe.

    The last element of ``parts`` is the file name. An existing symlink, hard
    link or non-regular entry at that name is refused for reads and writes.
    """
    *directories, filename = parts
    directory = project_state_dir(project_dir, *directories)
    return require_safe_export_file(directory / filename)


def write_state_json(path: Path, payload: object) -> Path:
    """Persist JSON state through a staged file; never write through a link."""
    return write_export_text(path, json.dumps(payload, indent=2))
