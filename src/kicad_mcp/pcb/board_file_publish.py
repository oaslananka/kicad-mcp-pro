"""Shared safe-publish step for file-backed ``.kicad_pcb`` edits.

Every file-backed board writer follows the same contract: confine the path under a trusted root,
refuse symlinks and non-board files, compute a candidate from the current text, let the caller
verify the candidate with the real ``kicad-cli``, keep a backup, and replace the file atomically so
a concurrent edit makes the write fail instead of being overwritten. Only the *transform* and the
*verification* differ per operation, so they are injected here.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..errors import KiCadMcpError
from ..export.output_safety import project_state_dir
from ..path_safety import resolve_under
from ..utils.file_replace import FileChangedError, replace_if_unchanged

BACKUP_DIR_NAME = ".kicad-mcp-backups"
VERSION_PATTERN = re.compile(r"\(version\s+(\d+)\s*\)")


def board_format_version(text: str) -> str:
    """Return the ``(version N)`` stamp of a board, or an empty string when absent."""
    match = VERSION_PATTERN.search(text)
    return match.group(1) if match else ""


@dataclass(frozen=True, slots=True)
class PublishedBoard[PayloadT]:
    """What a verified publish produced."""

    path: Path
    backup_path: Path
    board_version: str
    payload: PayloadT


class NothingToPublishError(Exception):
    """Raised by a transform when the board already holds the requested content."""

    def __init__(self, payload: object, board_version: str, path: Path) -> None:
        super().__init__("The board already holds the requested content.")
        self.payload = payload
        self.board_version = board_version
        self.path = path


def publish_board_edit[PayloadT](
    path: Path,
    *,
    allowed_root: Path,
    error: type[KiCadMcpError],
    staging_prefix: str,
    transform: Callable[[str], tuple[str, PayloadT]],
    verify: Callable[[str], None],
) -> PublishedBoard[PayloadT]:
    """Transform, verify, back up and atomically publish a board file.

    ``transform`` maps the current text to ``(new_text, payload)``; it may raise
    :class:`NothingToPublishError` to skip the write. ``verify`` runs on the candidate before the
    real file is touched and raises the caller's own error to reject it. Failures that happen here
    are raised as ``error``; the board file is never left half written.
    """
    safe = resolve_under(allowed_root, path)
    if safe.suffix.lower() != ".kicad_pcb":
        raise error("Only .kicad_pcb files can be edited.")
    if Path(path).is_symlink() or safe.is_symlink() or not safe.is_file():
        raise error("The board file must be an existing regular file.")
    original = safe.read_bytes()
    try:
        text = original.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise error("Board file is not valid UTF-8.") from exc
    try:
        new_text, payload = transform(text)
    except NothingToPublishError as skipped:
        raise NothingToPublishError(skipped.payload, board_format_version(text), safe) from None
    verify(new_text)

    mode = stat.S_IMODE(safe.stat().st_mode)
    backup_dir = project_state_dir(safe.parent, BACKUP_DIR_NAME)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    backup = backup_dir / f"{safe.name}.{stamp}-{uuid.uuid4().hex[:6]}"
    staged: Path | None = None
    try:
        shutil.copyfile(safe, backup)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            prefix=staging_prefix,
            dir=safe.parent,
            delete=False,
        ) as handle:
            staged = Path(handle.name)
            handle.write(new_text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(staged, mode)
        replace_if_unchanged(staged, safe, original)
        staged = None
    except FileChangedError as exc:
        backup.unlink(missing_ok=True)
        raise error(
            f"The board file changed during the edit and was not overwritten: {exc}"
        ) from exc
    except OSError as exc:
        backup.unlink(missing_ok=True)
        raise error(f"Could not publish the edit: {exc}") from exc
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
    return PublishedBoard(
        path=safe,
        backup_path=backup,
        board_version=board_format_version(text),
        payload=payload,
    )
