"""Dependency-light entry point for the installed command."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import __version__

_PACKAGE = "kicad-mcp-pro"


def install_manager(executable: str | Path | None = None) -> str:
    """Infer only recognizable tool-managed virtual environments."""
    path = str(executable if executable is not None else sys.executable)
    normalized = path.replace(chr(92), "/").casefold()
    if "/uv/tools/kicad-mcp-pro/" in normalized:
        return "uv"
    if "/pipx/venvs/kicad-mcp-pro/" in normalized:
        return "pipx"
    # uv supports an explicit UV_TOOL_DIR, including company-managed and
    # portable installations outside the default uv home. Do not classify
    # an unrelated interpreter just because the variable is present.
    tool_root = os.environ.get("UV_TOOL_DIR")
    if tool_root:
        try:
            # POSIX uv virtual environments typically use a Python symlink
            # into an external managed interpreter. Resolving that symlink
            # erases the actual tool installation directory, so compare
            # lexical absolute paths (with '..' normalized) instead.
            candidate = Path(os.path.abspath(os.path.expanduser(path)))
            managed = Path(os.path.abspath(os.path.expanduser(tool_root))) / _PACKAGE
            if candidate.is_relative_to(managed) and candidate.parent.name.casefold() in {
                "scripts",
                "bin",
            }:
                return "uv"
        except (OSError, RuntimeError, ValueError):
            pass
    return "unknown"


def _recovery_hint(manager: str) -> str:
    if manager == "uv":
        return "uv tool upgrade --reinstall --no-cache kicad-mcp-pro"
    if manager == "pipx":
        return "pipx reinstall kicad-mcp-pro"
    return "Reinstall kicad-mcp-pro using the package manager that installed this launcher."


def main() -> None:
    """Keep version reporting independent of server imports."""
    if sys.argv[1:] == ["--version"]:
        print(__version__)
        return

    try:
        from .server import main as server_main
    except ImportError as exc:
        module = exc.name or "unknown"
        print(
            f"KiCad MCP Pro {__version__}: cannot import runtime module {module}.", file=sys.stderr
        )
        print("Close running KiCad MCP clients before repairing the installation.", file=sys.stderr)
        print(_recovery_hint(install_manager()), file=sys.stderr)
        raise SystemExit(1) from None

    server_main()
