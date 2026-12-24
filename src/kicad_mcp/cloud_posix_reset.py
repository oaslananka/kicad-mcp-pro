"""Linux and macOS owner reset of a saved Cloud pairing.

Nothing is deleted. The saved device keys and project selection are moved into
a private backup folder, so a pairing whose project folder is gone no longer
blocks a new one.
"""

from __future__ import annotations

from pathlib import Path

from kicad_mcp.cloud_managed_connector import _connector_session_lock

_SAVED = (
    "projects",
    "keys",
    "project-bindings",
    "write-markers",
    "connector-foreground.json",
    "connector-application.json",
    "connector-enabled.json",
    "connector-status.json",
)


def forget_posix_pairing(root: Path, *, stamp: str) -> list[str]:
    """Move the saved pairing under ``pairing-backups/<stamp>``; return what moved.

    The Connector session lock is held for the move, so a running Connector
    raises ``ConnectorAlreadyRunningError`` and nothing changes.
    """
    if not root.is_dir():
        return []
    with _connector_session_lock(root):
        saved = [name for name in _SAVED if (root / name).exists()]
        if not saved:
            return []
        backups = root / "pairing-backups"
        backups.mkdir(mode=0o700, exist_ok=True)
        target = backups / stamp
        target.mkdir(mode=0o700)
        for name in saved:
            (root / name).rename(target / name)
    return saved
