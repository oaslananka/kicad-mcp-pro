"""Bounded JSON-RPC state for an experimental, controller-owned fixture relay.

This module does not launch providers, own a socket or grant execution authority.
Only the trusted controller can seal; the native server's tool boundary remains
authoritative. The transport must enforce read limits before allocating frames,
verify the peer, serialize forwarding and sealing, and abort on I/O failure.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, NoReturn

_MAX_FRAME_BYTES = 32 * 1024 * 1024
_MAX_PENDING = 32
_REQUEST_METHODS = frozenset(
    {
        "ping",
        "tools/list",
        "tools/call",
        "resources/list",
        "resources/templates/list",
        "prompts/list",
    }
)
_NATIVE_NOTIFICATIONS = frozenset({"notifications/message", "notifications/progress"})


class RelayProtocolError(ValueError):
    """The experimental relay cannot safely complete the protocol exchange."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise RelayProtocolError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(_value: str) -> NoReturn:
    raise RelayProtocolError("non-finite JSON constant")


class RelayProtocol:
    """Track outstanding requests and refuse uncertain completion."""

    def __init__(
        self, *, max_frame_bytes: int = _MAX_FRAME_BYTES, max_pending: int = _MAX_PENDING
    ) -> None:
        if not 0 < max_frame_bytes <= _MAX_FRAME_BYTES or not 0 < max_pending <= _MAX_PENDING:
            raise ValueError("invalid relay limits")
        self._max_frame_bytes = max_frame_bytes
        self._max_pending = max_pending
        self._pending: dict[int | str, str] = {}
        self._initialize_completed = False
        self._initialized = False
        self._failed = False
        self._sealed = False

    def _reject(self, message: str) -> NoReturn:
        self._failed = True
        raise RelayProtocolError(message)

    def _frame(self, frame: bytes) -> dict[str, Any]:
        if self._failed or self._sealed:
            self._reject("relay not accepting frames")
        if len(frame) > self._max_frame_bytes or not frame.endswith(b"\n") or b"\n" in frame[:-1]:
            self._reject("invalid relay frame size or termination")
        try:
            value = json.loads(
                frame.decode("utf-8"),
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
            )
        except (ValueError, RecursionError):
            self._reject("invalid relay JSON")
        if not isinstance(value, dict) or value.get("jsonrpc") != "2.0":
            self._reject("invalid JSON-RPC envelope")
        return value

    def _request_id(self, value: object) -> int | str:
        if type(value) is int or isinstance(value, str):
            return value
        self._reject("invalid request identity")

    def client_frame(self, frame: bytes) -> None:
        """Validate one complete client frame before forwarding its bytes."""
        value = self._frame(frame)
        method = value.get("method")
        if not isinstance(method, str) or "result" in value or "error" in value:
            self._reject("unexpected client message")
        if "id" not in value:
            if (
                method != "notifications/initialized"
                or not self._initialize_completed
                or self._initialized
            ):
                self._reject("unexpected client notification")
            self._initialized = True
            return
        rid = self._request_id(value["id"])
        if method == "initialize":
            if self._initialize_completed or self._pending:
                self._reject("repeated initialization")
        elif not self._initialized or method not in _REQUEST_METHODS:
            self._reject("request outside experimental relay protocol")
        if rid in self._pending or len(self._pending) >= self._max_pending:
            self._reject("duplicate or excessive pending requests")
        self._pending[rid] = method

    def native_frame(self, frame: bytes) -> None:
        """Validate replies; native-initiated requests cannot reach the client."""
        value = self._frame(frame)
        if "method" in value:
            method = value["method"]
            if (
                "id" in value
                or not isinstance(method, str)
                or method not in _NATIVE_NOTIFICATIONS
                or "result" in value
                or "error" in value
            ):
                self._reject("unexpected native request or notification")
            return
        rid = self._request_id(value.get("id"))
        if rid not in self._pending or ("result" in value) == ("error" in value):
            self._reject("unmatched or ambiguous native response")
        method = self._pending.pop(rid)
        if method == "initialize":
            if "error" in value:
                self._reject("native initialization failed")
            self._initialize_completed = True

    def peer_lost(self) -> None:
        """Unexpected disconnect is not permission to close native stdin."""
        self._failed = True

    def seal(self) -> None:
        """Freeze forwarding; caller must separately verify native exit/evidence."""
        if self._failed or self._sealed or not self._initialized or self._pending:
            raise RelayProtocolError("relay not ready for trusted finalization")
        self._sealed = True


class BoundedFrames:
    """Accumulate newline frames without extending past the configured limit.

    The I/O owner must use bounded reads, exhaust feed(), and never seal
    with pending bytes. This class is deliberately not a socket owner.
    """

    def __init__(self, *, max_frame_bytes: int = _MAX_FRAME_BYTES) -> None:
        if not 0 < max_frame_bytes <= _MAX_FRAME_BYTES:
            raise ValueError("invalid frame limit")
        self._limit = max_frame_bytes
        self._buffer = bytearray()
        self._failed = False

    @property
    def pending(self) -> bool:
        return bool(self._buffer)

    def feed(self, chunk: bytes) -> Iterator[bytes]:
        if self._failed:
            raise RelayProtocolError("frame reader failed")
        offset = 0
        while offset < len(chunk):
            end = chunk.find(b"\n", offset)
            stop = len(chunk) if end < 0 else end + 1
            size = len(self._buffer) + stop - offset
            if size > self._limit or (end < 0 and size == self._limit):
                self._failed = True
                self._buffer.clear()
                raise RelayProtocolError("oversized relay frame")
            self._buffer.extend(memoryview(chunk)[offset:stop])
            if end >= 0:
                frame = bytes(self._buffer)
                self._buffer.clear()
                yield frame
            offset = stop

    def finish(self) -> None:
        if self._failed or self.pending:
            self._failed = True
            raise RelayProtocolError("incomplete or failed relay framing")


def read_linux_process(pid: int) -> tuple[int, int, int, int]:
    """Read parent, session, start ticks and effective UID from Linux procfs."""
    root = Path("/proc") / str(pid)
    fields = (root / "stat").read_text().rsplit(")", 1)[1].split()
    uid_line = next(
        line for line in (root / "status").read_text().splitlines() if line.startswith("Uid:")
    )
    return int(fields[1]), int(fields[3]), int(fields[19]), int(uid_line.split()[2])


def require_owned_peer(
    peer: tuple[int, int, int],
    *,
    host_pid: int,
    host_start: int,
    uid: int,
    read_process: Callable[[int], tuple[int, int, int, int]] = read_linux_process,
) -> None:
    """Check kernel peer credentials against a pinned live host session.

    This is defense in depth within a trusted OS account, not isolation from
    a hostile process running with the same UID.
    """
    pid, peer_uid, _ = peer
    if pid <= 0 or host_pid <= 0 or peer_uid != uid:
        raise RelayProtocolError("relay peer credentials mismatch")
    try:
        for _ in range(64):
            parent, session, start, process_uid = read_process(pid)
            if session != host_pid or process_uid != uid or start < host_start:
                break
            if pid == host_pid:
                if start == host_start:
                    return
                break
            if parent <= 0 or parent == pid:
                break
            pid = parent
    except (OSError, ValueError, IndexError, KeyError, StopIteration) as exc:
        raise RelayProtocolError("relay peer identity unavailable") from exc
    raise RelayProtocolError("relay peer outside owned host session")
