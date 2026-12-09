"""Experimental Linux fixture relay. The trusted caller owns both child processes.

No provider launch or model-facing finalize method is exposed. A single worker
serializes I/O and the trusted freeze decision. A successful exit is not evidence
publication: the caller must independently verify the retained manifest.
"""

from __future__ import annotations

import contextlib
import os
import select
import socket
import stat
import struct
import subprocess  # nosec B404
import sys
import threading
import time
from pathlib import Path

from scripts.reference_native_relay import (
    BoundedFrames,
    RelayProtocol,
    RelayProtocolError,
    read_linux_process,
    require_owned_peer,
)

_READ_SIZE = 65536
_POLL = 0.1


class OwnedRelay:
    """Own an already-started private native child and one authenticated peer."""

    def __init__(
        self, native: subprocess.Popen[bytes], endpoint: Path, *, timeout: float = 120
    ) -> None:
        if (
            sys.platform != "linux"
            or not 0 < timeout <= 600
            or native.stdin is None
            or native.stdout is None
            or native.poll() is not None
        ):
            raise RelayProtocolError("invalid relay prerequisites")
        parent = endpoint.parent
        info = parent.stat()
        if (
            parent.resolve(strict=True) != parent
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700
        ):
            raise RelayProtocolError("relay directory must be private")
        self.endpoint = endpoint
        self.native = native
        self._deadline = time.monotonic() + timeout
        self._protocol = RelayProtocol()
        self._client_frames = BoundedFrames()
        self._native_frames = BoundedFrames()
        self._abort = threading.Event()
        self._finalize = threading.Event()
        self._thread: threading.Thread | None = None
        self._error: Exception | None = None
        self._completed = False
        self._accepted = False
        self._decision_lock = threading.Lock()
        self._host: subprocess.Popen[bytes] | None = None
        self._host_start = 0
        self._listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._listener.bind(str(endpoint))
            self._identity = endpoint.lstat()
            endpoint.chmod(0o600)
            self._listener.listen(1)
            self._listener.setblocking(False)
        except BaseException:
            self._listener.close()
            if hasattr(self, "_identity"):
                self._remove_endpoint()
            raise

    def start(self, host: subprocess.Popen[bytes]) -> None:
        if self._thread is not None or self._abort.is_set() or host.poll() is not None:
            raise RelayProtocolError("relay host unavailable")
        _, session, start, uid = read_linux_process(host.pid)
        if session != host.pid or uid != os.getuid():
            raise RelayProtocolError("host must own its private process session")
        self._host = host
        self._host_start = start
        self._thread = threading.Thread(target=self._run, name="native-fixture-relay")
        self._thread.start()

    def _check_controller(self) -> None:
        if self._abort.is_set() or time.monotonic() >= self._deadline:
            raise RelayProtocolError("relay cancelled or timed out")
        if self._host is None or self._host.poll() is not None:
            raise RelayProtocolError("relay host exited before freeze")

    def _check_live(self) -> None:
        self._check_controller()
        if self.native.poll() is not None:
            raise RelayProtocolError("native child exited before freeze")

    def _accept(self) -> socket.socket:
        while True:
            self._check_live()
            if self._finalize.is_set():
                raise RelayProtocolError("finalize before connection")
            if select.select([self._listener], [], [], _POLL)[0]:
                conn, _ = self._listener.accept()
                try:
                    peer = struct.unpack(
                        "3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                    )
                    if self._host is None:
                        raise RelayProtocolError("host identity missing")
                    require_owned_peer(
                        peer, host_pid=self._host.pid, host_start=self._host_start, uid=os.getuid()
                    )
                    conn.setblocking(False)
                    return conn
                except BaseException:
                    conn.close()
                    raise

    def _write(self, fd: int, data: bytes) -> None:
        view = memoryview(data)
        while view:
            self._check_live()
            if not select.select([], [fd], [], _POLL)[1]:
                continue
            try:
                count = os.write(fd, view)
            except BlockingIOError:
                continue
            if count <= 0:
                raise RelayProtocolError("relay write failed")
            view = view[count:]

    def _forward(self, src: int, dest: int, *, client: bool) -> None:
        frames = self._client_frames if client else self._native_frames
        try:
            data = os.read(src, _READ_SIZE)
        except BlockingIOError:
            return
        if not data:
            frames.finish()
            raise RelayProtocolError("unexpected relay EOF")
        validate = self._protocol.client_frame if client else self._protocol.native_frame
        for frame in frames.feed(data):
            validate(frame)
            self._write(dest, frame)

    def _pump(self, conn: socket.socket) -> None:
        if self.native.stdin is None or self.native.stdout is None:
            raise RelayProtocolError("native pipes missing")
        incoming = conn.fileno()
        native_out = self.native.stdout.fileno()
        native_in = self.native.stdin.fileno()
        os.set_blocking(native_in, False)
        os.set_blocking(native_out, False)
        while True:
            self._check_live()
            readable = select.select([incoming, native_out], [], [], _POLL)[0]
            if self._finalize.is_set():
                # Freeze is an explicit controller decision, never client EOF.
                # No forwarding after this point; reject buffered or pending work.
                if readable:
                    raise RelayProtocolError("unread traffic at trusted freeze")
                self._client_frames.finish()
                self._native_frames.finish()
                self._protocol.seal()
                with self._decision_lock:
                    self._check_live()
                    self.native.stdin.close()
                self._wait_after_freeze(incoming, native_out)
                self._completed = True
                return
            for fd in readable:
                self._forward(fd, native_in if fd == incoming else incoming, client=fd == incoming)

    def _wait_after_freeze(self, incoming: int, native_out: int) -> None:
        """A native EOF is authorization to try sealing, not acceptance."""
        while True:
            self._check_controller()
            code = self.native.poll()
            if select.select([incoming], [], [], 0 if code is not None else _POLL)[0]:
                raise RelayProtocolError("peer traffic or loss during native finalization")
            if code is None:
                continue
            self._check_controller()
            if code != 0:
                raise RelayProtocolError("native finalization failed")
            if os.read(native_out, 1):
                raise RelayProtocolError("unexpected native output after freeze")
            return

    def _remove_endpoint(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            current = self.endpoint.lstat()
            if (current.st_dev, current.st_ino) == (self._identity.st_dev, self._identity.st_ino):
                self.endpoint.unlink()

    def _stop_native(self) -> None:
        if self.native.poll() is None:
            self.native.terminate()
            try:
                self.native.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.native.kill()
                self.native.wait(timeout=5)
        for pipe in (self.native.stdin, self.native.stdout):
            if pipe is not None:
                pipe.close()

    def _run(self) -> None:
        try:
            with self._accept() as conn:
                self._listener.close()
                self._pump(conn)
        except Exception as exc:
            self._error = exc
            self._protocol.peer_lost()
        finally:
            self._listener.close()
            try:
                self._stop_native()
            except Exception as exc:
                self._error = exc
            finally:
                try:
                    self._remove_endpoint()
                except Exception as exc:
                    self._error = exc

    def finalize(self) -> None:
        """Trusted caller freezes a completed exchange; errors never authorize EOF."""
        if self._thread is None:
            raise RelayProtocolError("relay not started")
        self._finalize.set()
        self._thread.join(max(0, self._deadline - time.monotonic()) + 14)
        with self._decision_lock:
            if (
                self._thread.is_alive()
                or self._error is not None
                or not self._completed
                or self._abort.is_set()
                or self._accepted
            ):
                raise RelayProtocolError("trusted relay finalization failed") from self._error
            self._accepted = True

    def abort(self) -> None:
        """Reject acceptance until committed; never claim to revoke published bytes.

        If cancellation races with a native seal, the caller must disregard
        any unaccepted artifact, even when the native child had already saved it.
        """
        with self._decision_lock:
            if self._accepted:
                return
            self._abort.set()
        if self._thread is None:
            self._listener.close()
            try:
                self._stop_native()
            finally:
                self._remove_endpoint()
        else:
            self._thread.join(max(0, self._deadline - time.monotonic()) + 14)
            if self._thread.is_alive():
                raise RelayProtocolError("relay worker did not stop")
