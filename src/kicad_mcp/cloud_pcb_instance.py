"""Local-only native editor instance binding for an atomic Cloud worker.

The SDK learns an instance token on a successful read. Keep it in memory
only, pass it only to a trusted local subprocess, and persist only digests.
A new server on the same IPC endpoint rejects the old instance token.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from kipy.kicad import KiCad

from kicad_mcp.cloud_readonly_boundary import OperatorProject


@dataclass(frozen=True)
class NativePcbInstance:
    endpoint: str = field(repr=False)
    token: str = field(repr=False)

    @property
    def fingerprint(self) -> tuple[str, str]:
        return (
            hashlib.sha256(self.endpoint.encode("utf8")).hexdigest(),
            hashlib.sha256(self.token.encode("utf8")).hexdigest(),
        )


def _valid_snapshot(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def probe_native_pcb_instance(project: OperatorProject) -> NativePcbInstance:
    """Read the exact owner board using a fresh client, never mutate or save it."""
    from kicad_mcp.cloud_write_native_ipc import require_approved_live_board
    from kicad_mcp.config import get_config

    cfg = get_config()
    socket = str(cfg.kicad_socket_path) if cfg.kicad_socket_path else None
    if socket is not None and "://" not in socket:
        socket = f"ipc://{socket}"
    client = KiCad(socket_path=socket, kicad_token=cfg.kicad_token or "", timeout_ms=2000)
    try:
        client.get_version()
        board = client.get_board()
        require_approved_live_board(board, project)
        snapshot = board.get_as_string()
        if not _valid_snapshot(snapshot):
            raise ValueError("Native PCB inspection unavailable.")
        # The supported SDK range does not expose a public token/endpoint
        # accessor. Missing fields are a fail-closed compatibility boundary.
        transport = getattr(client, "_client", None)
        token: object = getattr(transport, "_kicad_token", None)
        endpoint: object = getattr(transport, "_socket_path", None)
        if not isinstance(token, str) or not token or len(token) > 1024:
            raise ValueError("Native instance identity unavailable.")
        if not isinstance(endpoint, str) or not endpoint or len(endpoint) > 4096:
            raise ValueError("Native instance endpoint unavailable.")
        client.get_version()  # the SDK now sends its learned instance token
        return NativePcbInstance(endpoint=endpoint, token=token)
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            close()
