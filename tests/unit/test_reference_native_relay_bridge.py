"""Exercise the byte-only bridge with real pipes and Unix sockets."""

from __future__ import annotations

import os
import socket
import sys
import threading
from pathlib import Path

import pytest

from scripts.reference_native_relay_bridge import connect_private_endpoint, relay_bytes

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux Unix socket bridge")


def test_bidirectional_bytes_and_owner_close() -> None:
    input_read, input_write = os.pipe()
    output_read, output_write = os.pipe()
    errors: list[Exception] = []
    bridge, owner = socket.socketpair()

    def run() -> None:
        try:
            relay_bytes(bridge, input_read, output_write, timeout=3)
        except Exception as exc:
            errors.append(exc)

    worker = threading.Thread(target=run)
    try:
        owner.settimeout(2)
        worker.start()
        os.write(input_write, b"request\n")
        assert owner.recv(64) == b"request\n"
        owner.sendall(b"response\n")
        assert os.read(output_read, 64) == b"response\n"
        owner.shutdown(socket.SHUT_WR)
        worker.join(4)
        assert not worker.is_alive() and not errors
    finally:
        owner.close()
        bridge.close()
        worker.join(4)
        for fd in (input_read, input_write, output_read, output_write):
            os.close(fd)


@pytest.mark.parametrize("bad_mode", [True, False])
def test_endpoint_must_be_private_socket(tmp_path: Path, bad_mode: bool) -> None:
    tmp_path.chmod(0o700 if bad_mode else 0o755)
    endpoint = tmp_path / "relay.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as owner:
        owner.bind(str(endpoint))
        endpoint.chmod(0o666 if bad_mode else 0o600)
        owner.listen(1)
        with pytest.raises(ValueError):
            connect_private_endpoint(endpoint)


def test_private_endpoint_connects(tmp_path: Path) -> None:
    tmp_path.chmod(0o700)
    endpoint = tmp_path / "relay.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as owner:
        owner.bind(str(endpoint))
        endpoint.chmod(0o600)
        owner.listen(1)
        with connect_private_endpoint(endpoint), owner.accept()[0]:
            pass


def test_bridge_timeout_without_traffic() -> None:
    read_fd, write_fd = os.pipe()
    output_read, output_write = os.pipe()
    bridge, owner = socket.socketpair()
    try:
        with pytest.raises(TimeoutError):
            relay_bytes(bridge, read_fd, output_write, timeout=0.05)
    finally:
        owner.close()
        bridge.close()
        for fd in (read_fd, write_fd, output_read, output_write):
            os.close(fd)


def test_client_eof_is_forwarded_only_as_half_close() -> None:
    input_read, input_write = os.pipe()
    output_read, output_write = os.pipe()
    bridge, owner = socket.socketpair()
    errors: list[Exception] = []

    def run() -> None:
        try:
            relay_bytes(bridge, input_read, output_write, timeout=3)
        except Exception as exc:
            errors.append(exc)

    worker = threading.Thread(target=run)
    try:
        owner.settimeout(2)
        os.write(input_write, b"last request\n")
        os.close(input_write)
        input_write = -1
        worker.start()
        received = b""
        while chunk := owner.recv(64):
            received += chunk
        assert received == b"last request\n"
        owner.sendall(b"last reply\n")
        owner.shutdown(socket.SHUT_WR)
        worker.join(4)
        assert not worker.is_alive() and not errors
        assert os.read(output_read, 64) == b"last reply\n"
    finally:
        owner.close()
        bridge.close()
        worker.join(4)
        for fd in (input_read, input_write, output_read, output_write):
            if fd >= 0:
                os.close(fd)


def test_backpressure_cannot_extend_deadline() -> None:
    input_read, input_write = os.pipe()
    output_read, output_write = os.pipe()
    bridge, owner = socket.socketpair()
    try:
        os.set_blocking(output_write, False)
        with pytest.raises(BlockingIOError):
            while True:
                os.write(output_write, b"x" * 4096)
        owner.sendall(b"reply")
        with pytest.raises(TimeoutError):
            relay_bytes(bridge, input_read, output_write, timeout=0.05)
        assert not os.get_blocking(output_write)
    finally:
        owner.close()
        bridge.close()
        for fd in (input_read, input_write, output_read, output_write):
            os.close(fd)
