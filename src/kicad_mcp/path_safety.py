"""Workspace-safe path helpers."""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path, PureWindowsPath

from .errors import UnsafePathError


def normalize_workspace_root(path: str | Path | None, *, fallback: Path) -> Path:
    """Return an absolute workspace root."""
    try:
        if path is None or path == "":
            return fallback.expanduser().resolve()
        return Path(path).expanduser().resolve()
    except RuntimeError as exc:
        raise UnsafePathError(f"Invalid workspace path: {exc}") from exc


def assert_within(root: Path, path: Path) -> None:
    """Raise when ``path`` is outside ``root`` after resolution."""
    try:
        resolved_root = root.expanduser().resolve()
        resolved_path = path.expanduser().resolve()
    except RuntimeError as exc:
        raise UnsafePathError(f"Invalid path user expansion: {exc}") from exc
    try:
        resolved_path.relative_to(resolved_root)
    except ValueError as exc:
        raise UnsafePathError(
            f"The requested path '{resolved_path}' escapes workspace root '{resolved_root}'."
        ) from exc


def resolve_under(root: Path, raw_path: str | Path, *, allow_absolute: bool = True) -> Path:
    """Resolve ``raw_path`` under ``root`` and block traversal outside it."""
    reject_foreign_windows_path(raw_path)
    try:
        candidate = Path(raw_path).expanduser()
    except RuntimeError as exc:
        raise UnsafePathError(f"Invalid path user expansion: {exc}") from exc
    if candidate.is_absolute():
        if not allow_absolute:
            raise UnsafePathError("Absolute paths are not allowed.")
        resolved = candidate.resolve()
    else:
        resolved = (root / candidate).resolve()
    assert_within(root, resolved)
    return resolved


def resolve_child_sheet(root: Path, parent: Path, filename: str) -> Path:
    """Resolve an untrusted, serialized sheet link inside the original project root.

    Relative links are interpreted from the containing sheet, not the root. A
    nested sheet may link to a sibling through ``..`` if the resolved target
    stays inside the project. Drive-qualified and rooted paths are rejected on
    every OS, including Windows drive-relative paths. Do not expose resolved
    outside paths or filesystem exceptions in a user-facing blocked response.
    """
    try:
        candidate = Path(filename)
        if not candidate.parts or candidate.anchor or PureWindowsPath(filename).anchor:
            raise UnsafePathError("Child sheet links must be relative paths.")
        parent_dir = parent.parent.resolve()
        return resolve_under(root, parent_dir / candidate)
    except (OSError, RuntimeError, ValueError):
        raise UnsafePathError("Child sheet path is invalid or outside the project.") from None


def resolve_repo_or_temp(raw_path: str | Path, *, repo_root: Path) -> Path:
    """Resolve a runtime path under the repository or system temp directory.

    This boundary is intended for CLI/eval/release tooling that legitimately writes
    repository artifacts and ephemeral test/runner files but must not access arbitrary
    host filesystem locations supplied through agent-controlled arguments.
    """
    reject_foreign_windows_path(raw_path)
    try:
        resolved = Path(raw_path).expanduser().resolve()
    except RuntimeError as exc:
        raise UnsafePathError(f"Invalid path user expansion: {exc}") from exc
    approved_roots = (repo_root.expanduser().resolve(), Path(tempfile.gettempdir()).resolve())
    if any(resolved.is_relative_to(root) for root in approved_roots):
        return resolved
    roots = " or ".join(str(root) for root in approved_roots)
    raise UnsafePathError(f"The requested path '{resolved}' is outside approved roots: {roots}.")


def relative_subpath(raw_path: str | Path) -> Path:
    """Return a safe relative subpath."""
    reject_foreign_windows_path(raw_path)
    candidate = Path(raw_path).expanduser()
    if candidate.is_absolute():
        raise UnsafePathError("Output subdirectories must be relative to the output directory.")
    if any(part == ".." for part in candidate.parts):
        raise UnsafePathError("Output subdirectories cannot contain parent traversal.")
    return candidate


def reject_foreign_windows_path(raw_path: str | Path) -> None:
    """Reject Windows drive/UNC paths before POSIX treats backslashes as filename bytes."""
    if os.name == "nt":
        return

    windows_path = PureWindowsPath(str(raw_path))
    if windows_path.is_absolute():
        raise UnsafePathError(
            "Windows drive or UNC paths are not valid on this platform; provide a path "
            "inside the configured workspace root using this operating system's path format."
        )


def regular_file_stat(path: Path) -> os.stat_result | None:
    """Inspect an existing write destination without following its final component."""
    try:
        result = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(result.st_mode) or result.st_nlink != 1:
        raise UnsafePathError("Destination must be a regular project file.")
    return result
