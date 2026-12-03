"""Reject unsafe existing export destinations without following links.

The caller first resolves its output directory using the workspace policy.
These checks cover project-provided filesystem entries at export time; they
are not a sandbox against a concurrent process changing the filesystem.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path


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
