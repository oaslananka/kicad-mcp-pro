"""Private, deliberately unbound IPC endpoint for offline reference hosts."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

from ..config import reset_config

_AMBIENT_IPC_KEYS = (
    "KICAD_API_SOCKET",
    "KICAD_MCP_KICAD_SOCKET_PATH",
    "KICAD_API_TOKEN",
    "KICAD_MCP_KICAD_TOKEN",
)


def has_ambient_reference_ipc() -> bool:
    """Detect inherited socket or token settings without exposing their values."""
    return any(key in os.environ for key in _AMBIENT_IPC_KEYS)


@contextlib.contextmanager
def guard_offline_reference_ipc() -> Iterator[None]:
    """Prevent KiPy from implicitly discovering an unrelated open editor."""
    if has_ambient_reference_ipc():
        raise ValueError("reviewed reference host forbids inherited KiCad IPC credentials")
    # A process-private directory with no listening socket, including after config resets.
    with TemporaryDirectory(prefix="kicad-reference-no-ambient-ipc-") as directory:
        endpoint = "ipc://" + str(Path(directory) / "api.sock")
        os.environ["KICAD_MCP_KICAD_SOCKET_PATH"] = endpoint
        # SDK discovery can bypass the MCP configuration and read its own alias.
        os.environ["KICAD_API_SOCKET"] = endpoint
        try:
            yield
        finally:
            os.environ.pop("KICAD_MCP_KICAD_SOCKET_PATH", None)
            os.environ.pop("KICAD_API_SOCKET", None)
            reset_config()
