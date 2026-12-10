"""Byte-only Linux stdio bridge to the trusted native fixture controller.

The bridge cannot launch an editor, choose tools, or authorize finalization.
Its exit status is not an evidence verdict.
"""

from __future__ import annotations

import argparse
import os
import select
import socket
import stat
import struct
import sys
import time
from pathlib import Path

_CHUNK = 65536


def connect_private_endpoint(endpoint: Path) -> socket.socket:
    """Connect only to a private, local Unix socket."""
    parent = endpoint.parent
    info = parent.stat()
    sock_info = endpoint.lstat()
    if (
        sys.platform != "linux"
        or endpoint.resolve(strict=True) != endpoint
        or parent.resolve(strict=True) != parent
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o700
        or not stat.S_ISSOCK(sock_info.st_mode)
        or sock_info.st_uid != os.getuid()
        or stat.S_IMODE(sock_info.st_mode) != 0o600
    ):
        raise ValueError("bridge endpoint is not private")
    conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        conn.settimeout(5)
        conn.connect(str(endpoint))
        _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        current = endpoint.lstat()
        if uid != os.getuid() or (current.st_dev, current.st_ino) != (
            sock_info.st_dev,
            sock_info.st_ino,
        ):
            raise ValueError("bridge endpoint identity changed")
        return conn
    except BaseException:
        conn.close()
        raise


def relay_bytes(
    conn: socket.socket, input_fd: int, output_fd: int, *, timeout: float = 150
) -> None:
    """Bound buffering in both directions; EOF never grants native authority."""
    if not 0 < timeout <= 600:
        raise ValueError("invalid bridge timeout")
    deadline = time.monotonic() + timeout
    previous = {f: os.get_blocking(f) for f in (input_fd, output_fd)}
    conn.setblocking(False)
    try:
        for pipe in previous:
            os.set_blocking(pipe, False)
        _pump(conn, input_fd, output_fd, deadline)
    finally:
        for pipe, blocking in previous.items():
            os.set_blocking(pipe, blocking)


def _pump(conn: socket.socket, input_fd: int, output_fd: int, deadline: float) -> None:
    fd = conn.fileno()
    outbound = inbound = b""
    input_open = peer_open = True
    write_closed = False
    while peer_open or inbound:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("bridge deadline exceeded")
        reads = ([input_fd] if input_open and peer_open and not outbound else []) + (
            [fd] if peer_open and not inbound else []
        )
        writes = ([fd] if outbound and peer_open else []) + ([output_fd] if inbound else [])
        readable, writable, _ = select.select(reads, writes, [], min(remaining, 0.25))
        if fd in readable:
            inbound = os.read(fd, _CHUNK)
            peer_open = bool(inbound)
            if not peer_open and outbound:
                raise OSError("bridge peer closed with undelivered bytes")
        if input_fd in readable and peer_open:
            outbound = os.read(input_fd, _CHUNK)
            input_open = bool(outbound)
        if fd in writable and peer_open:
            outbound = outbound[os.write(fd, outbound) :]
        if output_fd in writable:
            inbound = inbound[os.write(output_fd, inbound) :]
        if peer_open and not input_open and not outbound and not write_closed:
            conn.shutdown(socket.SHUT_WR)
            write_closed = True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint", type=Path)
    args = parser.parse_args()
    try:
        with connect_private_endpoint(args.endpoint) as conn:
            relay_bytes(conn, 0, 1)
        return 0
    except (OSError, ValueError):
        print("Experimental native relay bridge blocked", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
