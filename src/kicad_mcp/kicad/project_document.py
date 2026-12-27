"""Tell whether a document open in KiCad belongs to the selected project.

KiCad may show several projects. Its answers are untrusted here: anything
missing, relative or unreadable counts as another project.
"""

from __future__ import annotations

from pathlib import Path


def is_project_folder(reported: object, folder: Path) -> bool:
    """Compare the folder KiCad reports with the selected one on disk."""
    if not isinstance(reported, str) or not Path(reported).is_absolute():
        return False
    try:
        return Path(reported).samefile(folder)
    except OSError:
        return False


def is_project_board(board: object, board_file: Path | None) -> bool:
    """Return True only for the exact board file of the selected project."""
    if board_file is None or getattr(board, "name", None) != board_file.name:
        return False
    get_project = getattr(board, "get_project", None)
    if not callable(get_project):
        return False
    try:
        reported = getattr(get_project(), "path", None)
    except Exception:
        return False
    return is_project_folder(reported, board_file.parent)
