"""Read-only sources for packed and native directory symbol libraries."""

from __future__ import annotations

from pathlib import Path, PureWindowsPath


def simple_library_name(name: str) -> bool:
    """A nickname or member name is not a filesystem path."""
    return (
        bool(name)
        and name not in {".", ".."}
        and not any(char in name for char in "/\\:\0")
        and not PureWindowsPath(name).drive
    )


def unpacked_library(path: Path) -> bool:
    return (
        path.suffix == ".kicad_symdir"
        and path.is_dir()
        and not path.is_symlink()
        and not path.is_junction()
    )


def regular_member(path: Path) -> bool:
    return path.suffix == ".kicad_sym" and path.is_file() and not path.is_symlink()


def configured_library(root: Path, name: str) -> Path | None:
    if not simple_library_name(name):
        return None
    packed = root / f"{name}.kicad_sym"
    if packed.is_file():
        return packed
    directory = root / f"{name}.kicad_symdir"
    return directory if unpacked_library(directory) else None


def library_members(source: Path) -> list[Path]:
    if unpacked_library(source):
        return sorted(path for path in source.glob("*.kicad_sym") if regular_member(path))
    return [source] if source.is_file() else []


def configured_library_names(root: Path) -> list[str]:
    return sorted(
        {path.stem for path in root.glob("*.kicad_sym") if path.is_file()}
        | {path.stem for path in root.glob("*.kicad_symdir") if unpacked_library(path)}
    )


def find_member(source: Path, name: str) -> Path | None:
    """Prefer the exact native filename; handle a unique case-only mismatch."""
    if not unpacked_library(source) or not simple_library_name(name):
        return None
    candidate = source / f"{name}.kicad_sym"
    if regular_member(candidate):
        return candidate
    matches = [path for path in library_members(source) if path.stem.casefold() == name.casefold()]
    return matches[0] if len(matches) == 1 else None
