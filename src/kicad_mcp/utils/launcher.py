"""Find external programs without trusting the current or project directory.

A KiCad project is untrusted input. Windows searches the current directory
before ``PATH`` for a bare program name, and ``shutil.which`` does the same, so
every program the server starts must be resolved to an absolute path first.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from ..config import get_config


def resolve_launcher(executable: str) -> str | None:
    """Resolve an executable outside untrusted project and working directories."""
    cfg = get_config()
    requested = Path(executable).expanduser()
    roots = [Path.cwd().resolve()]
    roots.extend(
        root.resolve() for root in (cfg.project_dir, cfg.workspace_root) if root is not None
    )
    if requested.is_absolute():
        candidates = [requested]
    elif requested.name == executable and executable not in ("", ".", ".."):
        name = executable
        if os.name == "nt" and not requested.suffix:
            name += ".exe"
        candidates = [
            Path(directory) / name
            for directory in os.get_exec_path()
            if Path(directory).is_absolute()
        ]
    else:
        return None

    for candidate in candidates:
        try:
            parent = candidate.parent.resolve(strict=True)
            if any(parent.is_relative_to(root) for root in roots):
                continue
            resolved = candidate.resolve(strict=True)
            if any(resolved.is_relative_to(root) for root in roots):
                continue
            if os.name == "nt" and resolved.suffix.lower() != ".exe":
                continue
            if resolved.is_file() and os.access(resolved, os.X_OK):
                return str(resolved)
        except (OSError, RuntimeError):
            continue
    return None


def find_program(name: str) -> str | None:
    """``shutil.which`` for operator tools, never from the current directory.

    Unlike ``resolve_launcher`` this keeps folders below the current directory,
    such as ``~/.local/bin`` when a command runs from the home directory, and
    accepts script launchers. Only the current directory itself, relative
    ``PATH`` entries and the active project tree are skipped. An absolute
    ``name`` is checked as given.
    """
    if os.path.isabs(name):
        return shutil.which(name)
    if os.path.basename(name) != name or name in ("", ".", ".."):
        return None
    current = Path.cwd().resolve()
    project = get_config().project_dir
    for entry in os.get_exec_path():
        directory = Path(entry)
        if not directory.is_absolute():
            continue
        try:
            resolved = directory.resolve()
            if resolved == current or (
                project is not None and resolved.is_relative_to(project.resolve())
            ):
                continue
        except (OSError, RuntimeError):
            continue
        # A name with a directory part makes shutil.which search only there.
        found = shutil.which(os.path.join(directory, name))
        if found is not None:
            return found
    return None
