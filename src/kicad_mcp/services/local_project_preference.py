"""Local dashboard convenience state; never a project or Cloud authority source."""

from pathlib import Path

from kicad_mcp.cloud_pair_keys import _read_private_json, _write_private_json

_FILENAME = "recent-project.json"


def _preference_root() -> Path:
    return Path.home().resolve() / ".config" / "kicad-mcp-pro" / "dashboard"


def _record_path(*, create: bool = False) -> Path:
    root = _preference_root()
    path = root / _FILENAME
    # The fixed local preference is not an arbitrary browser-supplied filename.
    # Reject redirected directories and record files on both platforms.
    for component in (*reversed(root.parents), root, path):
        if component.is_symlink() or component.is_junction():
            raise ValueError("Redirected local preference")
    if create:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.exists() and not path.is_file():
        raise ValueError("Invalid local preference")
    return path


def recent_project() -> str | None:
    """Return an untrusted display hint, without opening or selecting the folder."""
    try:
        path = _record_path()
        record = _read_private_json(path.parent, path.name)
        value = record.get("directory")
        if set(record) == {"directory"} and isinstance(value, str) and Path(value).is_absolute():
            return value
    except (OSError, ValueError):
        pass
    return None


def remember_project(directory: Path) -> bool:
    """Remember only a real, explicitly selected KiCad project folder."""
    try:
        if not directory.is_absolute() or not any(
            candidate.is_file() for candidate in directory.glob("*.kicad_pro")
        ):
            return False
        path = _record_path(create=True)
        _write_private_json(path.parent, path.name, {"directory": str(directory)})
        return True
    except (OSError, ValueError):
        return False
