"""Post-authenticated managed reads do not authenticate a device or start a service."""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from uuid import UUID

import pytest
from websockets.exceptions import ConnectionClosed, ConnectionClosedError, ConnectionClosedOK
from websockets.frames import Close

from kicad_mcp.cloud_managed_read_transport import serve_authenticated_reads
from kicad_mcp.cloud_outbound_handshake import CloudHandshakeDeniedError, HandshakeReceipt
from kicad_mcp.cloud_read_dispatch import LocalReadDispatch
from kicad_mcp.cloud_readonly_boundary import (
    LocalReadDeniedError,
    OperatorProject,
    VerifiedLocalBinding,
)

DEVICE = "11111111-1111-4111-8111-111111111111"
PROJECT = "22222222-2222-4222-8222-222222222222"
SESSION = "33333333-3333-4333-8333-333333333333"


def request(sequence: int, **changes: object) -> str:
    frame: dict[str, object] = {
        "kind": "connector.read_request",
        "version": 1,
        "requestId": str(UUID(int=sequence + 5, version=4)),
        "deviceId": DEVICE,
        "projectId": PROJECT,
        "operation": "project_summary",
        "deadlineUnixMs": int(time.time() * 1000) + 30_000,
    }
    frame.update(changes)
    return json.dumps(
        {"kind": "connector.authorized_read", "version": 1, "sequence": sequence, "request": frame}
    )


class Socket:
    def __init__(
        self, incoming: list[str], *, revoke_after: int = 0, grant: list[bool] | None = None
    ) -> None:
        self.incoming: asyncio.Queue[str] = asyncio.Queue()
        if incoming:
            self.incoming.put_nowait(incoming[0])
        self.scheduled = list(incoming[1:])
        self.sent: list[dict[str, object]] = []
        self.revoke_after = revoke_after
        self.grant = grant

    async def recv(self) -> str:
        return await self.incoming.get()

    async def send(self, value: str) -> None:
        message = json.loads(value)
        self.sent.append(message)
        if self.grant is not None and len(self.sent) == self.revoke_after:
            self.grant[0] = False
        if message.get("kind") == "connector.read_result":
            self.incoming.put_nowait(
                json.dumps(
                    {
                        "kind": "connector.read_ack",
                        "version": 1,
                        "sequence": message["sequence"],
                        "requestId": message["result"]["requestId"],
                    }
                )
            )
        if self.scheduled:
            self.incoming.put_nowait(self.scheduled.pop(0))


def build_dispatcher(root: Path, grant: list[bool]) -> LocalReadDispatch:
    return LocalReadDispatch(
        verified=VerifiedLocalBinding(
            device_id=DEVICE,
            project_id=PROJECT,
            operations=frozenset({"project_summary"}),
            session_id=SESSION,
            session_expires_unix_ms=int(time.time() * 1000) + 240_000,
        ),
        operator_project=OperatorProject(
            device_id=DEVICE,
            project_id=PROJECT,
            directory=root,
            filename_stem="board",
        ),
        current_authorization=lambda: grant[0],
        max_reads=16,
    )


@pytest.mark.anyio
async def test_two_successive_reads_on_same_authenticated_socket(tmp_path: Path) -> None:
    (tmp_path / "board.kicad_pro").write_text('{"not_transmitted": "SECRET"}')
    grant = [True]
    socket = Socket([request(1), request(2)])
    dispatcher = build_dispatcher(tmp_path, grant)
    receipt = HandshakeReceipt(DEVICE, SESSION)
    events: list[str] = []
    assert (
        await serve_authenticated_reads(
            socket, receipt, lambda _: dispatcher, max_reads=2, on_activity=events.append
        )
        == receipt
    )
    assert events[0] == "Tool call 1: read started"
    assert re.fullmatch(r"Tool call 1: project_summary completed \(\d+ ms\)", events[1])
    assert events[2] == "Tool call 2: read started"
    assert re.fullmatch(r"Tool call 2: project_summary completed \(\d+ ms\)", events[3])
    assert [item["sequence"] for item in socket.sent] == [1, 2]
    for item in socket.sent:
        assert item["result"]["files"]["projectPresent"] is True
        assert "SECRET" not in json.dumps(item)
        assert str(tmp_path) not in json.dumps(item)


@pytest.mark.anyio
async def test_owner_off_blocks_next_read_without_delivering_anything(tmp_path: Path) -> None:
    grant = [True]
    socket = Socket([request(1), request(2)], revoke_after=1, grant=grant)
    dispatcher = build_dispatcher(tmp_path, grant)
    receipt = HandshakeReceipt(DEVICE, SESSION)
    with pytest.raises((LocalReadDeniedError, CloudHandshakeDeniedError)):
        await serve_authenticated_reads(socket, receipt, lambda _: dispatcher, max_reads=2)
    assert [item["sequence"] for item in socket.sent] == [1]
    post_revoke_frame = json.loads(request(3))["request"]
    post_revoke_payload = json.dumps(post_revoke_frame).encode()
    with pytest.raises(LocalReadDeniedError):
        dispatcher.read(post_revoke_payload, sequence=3)


@pytest.mark.anyio
@pytest.mark.parametrize("second", [1, 3, 0, -1, True])
async def test_replay_out_of_order_or_invalid_sequences_fail_closed(
    tmp_path: Path, second: object
) -> None:
    raw = json.loads(request(2))
    raw["sequence"] = second
    socket = Socket([request(1), json.dumps(raw)])
    receipt = HandshakeReceipt(DEVICE, SESSION)
    dispatcher = build_dispatcher(tmp_path, [True])
    with pytest.raises((LocalReadDeniedError, CloudHandshakeDeniedError)):
        await serve_authenticated_reads(
            socket,
            receipt,
            lambda _: dispatcher,
            max_reads=2,
        )
    assert len(socket.sent) == 1


@pytest.mark.anyio
async def test_rejects_unexpected_ack_without_next_response(tmp_path: Path) -> None:
    class InvalidAck(Socket):
        async def send(self, value: str) -> None:
            self.sent.append(json.loads(value))
            self.incoming.put_nowait(
                json.dumps(
                    {
                        "kind": "connector.read_ack",
                        "version": 1,
                        "sequence": 500,
                        "requestId": self.sent[-1]["result"]["requestId"],
                    }
                )
            )

    socket = InvalidAck([request(1), request(2)])
    receipt = HandshakeReceipt(DEVICE, SESSION)
    dispatcher = build_dispatcher(tmp_path, [True])
    with pytest.raises(CloudHandshakeDeniedError):
        await serve_authenticated_reads(
            socket,
            receipt,
            lambda _: dispatcher,
            max_reads=2,
        )
    assert len(socket.sent) == 1


@pytest.mark.anyio
async def test_cross_session_receipt_is_not_authority(tmp_path: Path) -> None:
    socket = Socket([request(1)])
    receipt = HandshakeReceipt(DEVICE, "99999999-9999-4999-8999-999999999999")
    dispatcher = build_dispatcher(tmp_path, [True])
    with pytest.raises(LocalReadDeniedError):
        await serve_authenticated_reads(
            socket,
            receipt,
            lambda _: dispatcher,
            max_reads=1,
        )
    assert socket.sent == []


@pytest.mark.anyio
async def test_revocation_while_local_inspection_is_running_drops_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    from kicad_mcp import cloud_read_dispatch

    entered = threading.Event()
    resume = threading.Event()
    original = cloud_read_dispatch.inspect_readonly

    def delayed_inspection(*args: object, **kwargs: object) -> dict[str, object]:
        entered.set()
        assert resume.wait(timeout=5)
        return original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(cloud_read_dispatch, "inspect_readonly", delayed_inspection)
    grant = [True]
    socket = Socket([request(1)])
    dispatcher = build_dispatcher(tmp_path, grant)
    task = asyncio.create_task(
        serve_authenticated_reads(
            socket, HandshakeReceipt(DEVICE, SESSION), lambda _: dispatcher, max_reads=1
        )
    )
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        grant[0] = False
    finally:
        resume.set()
    with pytest.raises(LocalReadDeniedError):
        await task
    assert socket.sent == []


@pytest.mark.anyio
async def test_native_read_is_rejected_even_on_authenticated_socket(tmp_path: Path) -> None:
    socket = Socket([request(1, operation="run_drc")])
    receipt = HandshakeReceipt(DEVICE, SESSION)
    dispatcher = build_dispatcher(tmp_path, [True])
    with pytest.raises(LocalReadDeniedError):
        await serve_authenticated_reads(
            socket,
            receipt,
            lambda _: dispatcher,
            max_reads=1,
        )
    assert socket.sent == []


@pytest.mark.anyio
@pytest.mark.parametrize("max_reads", [0, 17, True, 1.0, -1])
async def test_invalid_session_read_budgets_are_rejected(tmp_path: Path, max_reads: object) -> None:
    socket = Socket([request(1)])
    receipt = HandshakeReceipt(DEVICE, SESSION)
    dispatcher = build_dispatcher(tmp_path, [True])
    with pytest.raises(CloudHandshakeDeniedError):
        await serve_authenticated_reads(
            socket,
            receipt,
            lambda _: dispatcher,
            max_reads=max_reads,  # type: ignore[arg-type]
        )


# --- Bounded local-folder browse frames on the same signed socket -------------

FOLDER_REQUEST = "0f4a2c1e-7b60-4d21-9d3a-2f8f6e1c4b55"
BROWSE_PROJECT = "44444444-4444-4444-8444-444444444444"


def folder_frame(operation: str, **extra: object) -> str:
    body: dict[str, object] = {
        "kind": "connector.local_browser_request",
        "version": 1,
        "requestId": FOLDER_REQUEST,
        "operation": operation,
    }
    body.update(extra)
    return json.dumps(body)


class ScriptedSocket:
    """Delivers queued frames verbatim; records every outgoing frame."""

    def __init__(self, incoming: list[str]) -> None:
        self.pending = list(incoming)
        self.sent: list[dict[str, object]] = []

    async def recv(self) -> str:
        if not self.pending:
            raise AssertionError("test socket unexpectedly drained")
        return self.pending.pop(0)

    async def send(self, value: str) -> None:
        self.sent.append(json.loads(value))
        message = self.sent[-1]
        # Cloud signs every read result with an immediate sequence ack.
        if message.get("kind") == "connector.read_result":
            self.pending.append(
                json.dumps(
                    {
                        "kind": "connector.read_ack",
                        "version": 1,
                        "sequence": message["sequence"],
                        "requestId": message["result"]["requestId"],
                    }
                )
            )


class StagedFolderService:
    def __init__(self) -> None:
        self.listed: list[str] = []
        self.bound: list[tuple[str, str]] = []

    def list(self, folder_id: str) -> dict[str, object]:
        self.listed.append(folder_id)
        return {
            "folderId": folder_id,
            "name": "KiCad Projects",
            "parentId": None,
            "project": False,
            "more": False,
            "folders": [{"id": "child", "name": "Board1", "project": True}],
        }

    def bind(self, folder_id: str, project_id: str) -> bool:
        self.bound.append((folder_id, project_id))
        return True

    def choose(self) -> dict[str, object]:
        return {"status": "cancelled"}

    def project_path(self, project_id: str) -> str | None:
        return None


def _signed_socket_dispatch(db_dispatcher: LocalReadDispatch) -> LocalReadDispatch:
    """Dispatcher factory form; the same object proves scope/scope isolation."""
    return db_dispatcher


@pytest.mark.anyio
async def test_folder_frames_are_answered_without_consuming_read_sequences(
    tmp_path: Path,
) -> None:
    (tmp_path / "board.kicad_pro").write_text('{"secret": true}')
    dispatcher = build_dispatcher(tmp_path, [True])
    service = StagedFolderService()
    socket = ScriptedSocket([folder_frame("list", folderId="root"), request(1)])
    receipt = HandshakeReceipt(DEVICE, SESSION)

    def factory(_receipt: HandshakeReceipt) -> LocalReadDispatch:
        return dispatcher

    # Serve one interleaved folder frame, then one read: sequences untouched.
    events: list[str] = []
    served = await serve_authenticated_reads(
        socket, receipt, factory, max_reads=1, folder_service=service, on_activity=events.append
    )
    assert served == receipt
    assert events[0] == "Folder request completed"
    assert events[1] == "Tool call 1: read started"
    assert re.fullmatch(r"Tool call 1: project_summary completed \(\d+ ms\)", events[2])
    kinds = [item["kind"] for item in socket.sent]
    assert kinds == ["connector.local_browser_result", "connector.read_result"]
    folder_result = socket.sent[0]
    assert folder_result == {
        "kind": "connector.local_browser_result",
        "version": 1,
        "requestId": FOLDER_REQUEST,
        "operation": "list",
        "folderId": "root",
        "name": "KiCad Projects",
        "parentId": None,
        "project": False,
        "more": False,
        "folders": [{"id": "child", "name": "Board1", "project": True}],
    }
    read_result = socket.sent[1]
    assert read_result["sequence"] == 1
    assert read_result["result"]["files"]["projectPresent"] is True


@pytest.mark.anyio
async def test_native_folder_choice_cancel_logs_outcome_without_binding_project(
    tmp_path: Path,
) -> None:
    (tmp_path / "board.kicad_pro").write_text("{}", encoding="utf-8")
    dispatcher = build_dispatcher(tmp_path, [True])
    service = StagedFolderService()
    socket = ScriptedSocket([folder_frame("choose"), request(1)])
    events: list[str] = []
    receipt = HandshakeReceipt(DEVICE, SESSION)
    result = await serve_authenticated_reads(
        socket,
        receipt,
        lambda _: dispatcher,
        max_reads=1,
        folder_service=service,
        on_activity=events.append,
    )
    assert result == receipt
    assert events[:2] == [
        "Opening local project folder dialog",
        "Folder selection cancelled",
    ]
    assert events[2] == "Tool call 1: read started"
    assert service.bound == []
    assert socket.sent[0]["kind"] == "connector.local_browser_result"
    assert socket.sent[0]["status"] == "cancelled"


@pytest.mark.anyio
async def test_folder_service_is_required_before_any_browse_frame_is_answered() -> None:
    socket = ScriptedSocket([folder_frame("list", folderId="root")])
    receipt = HandshakeReceipt(DEVICE, SESSION)
    with pytest.raises(CloudHandshakeDeniedError):
        await serve_authenticated_reads(socket, receipt, _signed_socket_dispatch, max_reads=1)


@pytest.mark.anyio
async def test_managed_native_drc_requires_local_opt_in_and_returns_counts_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "board.kicad_pro").write_text('{"private": "NOT_FOR_CLOUD"}')
    calls: list[OperatorProject] = []
    monkeypatch.setattr(
        "kicad_mcp.cloud_read_dispatch.summarize_native_pcb_drc",
        lambda selected: calls.append(selected) or {"violations": 17, "unconnectedItems": 4},
    )
    dispatcher = LocalReadDispatch(
        verified=VerifiedLocalBinding(
            device_id=DEVICE,
            project_id=PROJECT,
            operations=frozenset({"project_summary", "run_drc"}),
            session_id=SESSION,
            session_expires_unix_ms=int(time.time() * 1000) + 240_000,
        ),
        operator_project=OperatorProject(DEVICE, PROJECT, tmp_path, "board"),
        current_authorization=lambda: True,
        max_reads=2,
        native_drc=True,
    )
    receipt = HandshakeReceipt(DEVICE, SESSION)
    blocked = Socket([request(1, operation="run_drc")])
    with pytest.raises(CloudHandshakeDeniedError):
        await serve_authenticated_reads(blocked, receipt, lambda _: dispatcher, max_reads=1)
    assert blocked.sent == []
    assert calls == []

    allowed = Socket([request(1), request(2, operation="run_drc")])
    assert (
        await serve_authenticated_reads(
            allowed, receipt, lambda _: dispatcher, max_reads=2, allow_native_drc=True
        )
        == receipt
    )
    assert len(calls) == 1
    assert [msg["result"]["operation"] for msg in allowed.sent] == [
        "project_summary",
        "run_drc",
    ]
    assert allowed.sent[1]["result"]["counts"] == {"violations": 17, "unconnectedItems": 4}
    assert "NOT_FOR_CLOUD" not in json.dumps(allowed.sent)
    assert str(tmp_path) not in json.dumps(allowed.sent)


@pytest.mark.anyio
async def test_native_transport_refuses_false_dispatcher_claim(tmp_path: Path) -> None:
    dispatcher = build_dispatcher(tmp_path, [True])
    socket = Socket([request(1, operation="run_drc")])
    with pytest.raises(CloudHandshakeDeniedError):
        await serve_authenticated_reads(
            socket,
            HandshakeReceipt(DEVICE, SESSION),
            lambda _: dispatcher,
            max_reads=1,
            allow_native_drc=True,
        )
    assert socket.sent == []


# --- Multiple owner-bound projects on one signed Connector session ------------

OTHER_PROJECT = "44444444-4444-4444-8444-444444444444"


@pytest.mark.anyio
async def test_owner_bound_second_project_is_readable_on_same_device(tmp_path: Path) -> None:
    """A Cloud-added project must not be a registration with an unusable MCP route."""
    primary = tmp_path / "primary"
    secondary = tmp_path / "secondary"
    primary.mkdir()
    secondary.mkdir()
    (primary / "board.kicad_pro").write_text("PRIMARY_PRIVATE")
    (secondary / "other.kicad_pro").write_text("OTHER_PRIVATE")

    allowed = {OTHER_PROJECT: secondary}
    device_grant = [True]

    def resolve(project_id: str) -> OperatorProject | None:
        folder = allowed.get(project_id)
        return OperatorProject(DEVICE, project_id, folder, "other") if folder is not None else None

    dispatcher = LocalReadDispatch(
        verified=VerifiedLocalBinding(
            device_id=DEVICE,
            project_id=PROJECT,
            operations=frozenset({"project_summary"}),
            session_id=SESSION,
            session_expires_unix_ms=int(time.time() * 1000) + 240_000,
        ),
        operator_project=OperatorProject(DEVICE, PROJECT, primary, "board"),
        current_authorization=lambda: device_grant[0],
        project_resolver=resolve,
        max_reads=3,
    )
    socket = Socket(
        [
            request(1),
            request(2, projectId=OTHER_PROJECT),
            request(3),
        ]
    )
    receipt = HandshakeReceipt(DEVICE, SESSION)
    assert (
        await serve_authenticated_reads(socket, receipt, lambda _: dispatcher, max_reads=3)
        == receipt
    )
    assert [msg["result"]["projectId"] for msg in socket.sent] == [PROJECT, OTHER_PROJECT, PROJECT]
    for msg in socket.sent:
        assert msg["result"]["files"]["projectPresent"] is True
        assert "PRIVATE" not in json.dumps(msg)
        assert str(tmp_path) not in json.dumps(msg)


@pytest.mark.anyio
async def test_removed_or_unbound_second_project_never_delivers_a_read(tmp_path: Path) -> None:
    folder = tmp_path / "other"
    folder.mkdir()
    (folder / "other.kicad_pro").write_text("{}")
    allowed = {OTHER_PROJECT: folder}
    primary = build_dispatcher(tmp_path, [True])
    mapped = LocalReadDispatch(
        verified=primary._verified,
        operator_project=primary._project,
        current_authorization=lambda: True,
        project_resolver=lambda pid: (
            OperatorProject(DEVICE, pid, allowed[pid], "other") if pid in allowed else None
        ),
        max_reads=2,
    )
    raw = json.loads(request(1, projectId=OTHER_PROJECT))["request"]
    frame = json.dumps(raw).encode()
    result = mapped.read(frame, sequence=1)
    assert result["projectId"] == OTHER_PROJECT
    del allowed[OTHER_PROJECT]
    with pytest.raises(LocalReadDeniedError):
        mapped.assert_delivery_authorized(frame, device_id=DEVICE, session_id=SESSION)

    rejected = Socket([request(1, projectId=OTHER_PROJECT)])
    with pytest.raises(LocalReadDeniedError):
        await serve_authenticated_reads(
            rejected,
            HandshakeReceipt(DEVICE, SESSION),
            lambda _: LocalReadDispatch(
                verified=primary._verified,
                operator_project=primary._project,
                current_authorization=lambda: True,
                project_resolver=lambda _id: None,
            ),
            max_reads=1,
        )
    assert rejected.sent == []


@pytest.mark.parametrize("malicious", ["wrong_device", "raiser", "wrong_project"])
def test_project_resolver_cannot_switch_device_or_leak_local_failure(
    tmp_path: Path, malicious: str
) -> None:
    def resolve(project_id: str) -> OperatorProject:
        if malicious == "raiser":
            raise RuntimeError("secret absolute path from invalid mapping")
        return OperatorProject(
            "99999999-9999-4999-8999-999999999999" if malicious == "wrong_device" else DEVICE,
            PROJECT if malicious == "wrong_project" else project_id,
            tmp_path,
            "board",
        )

    dispatcher = LocalReadDispatch(
        verified=VerifiedLocalBinding(
            device_id=DEVICE,
            project_id=PROJECT,
            operations=frozenset({"project_summary"}),
            session_id=SESSION,
            session_expires_unix_ms=int(time.time() * 1000) + 240_000,
        ),
        operator_project=OperatorProject(DEVICE, PROJECT, tmp_path, "board"),
        current_authorization=lambda: True,
        project_resolver=resolve,
    )
    message = json.loads(request(1, projectId=OTHER_PROJECT))["request"]
    encoded = json.dumps(message).encode()
    with pytest.raises(LocalReadDeniedError, match="request denied"):
        dispatcher.read(encoded, sequence=1)


@pytest.mark.anyio
async def test_activity_logger_exception_never_invalidates_a_signed_read(tmp_path: Path) -> None:
    dispatcher = build_dispatcher(tmp_path, [True])
    socket = Socket([request(1)])

    def broken_terminal(_message: str) -> None:
        raise OSError("terminal output unavailable")

    receipt = HandshakeReceipt(DEVICE, SESSION)
    assert (
        await serve_authenticated_reads(
            socket, receipt, lambda _: dispatcher, max_reads=1, on_activity=broken_terminal
        )
        == receipt
    )
    assert len(socket.sent) == 1
    assert socket.sent[0]["result"]["operation"] == "project_summary"


@pytest.mark.anyio
async def test_untrusted_activity_callback_type_is_refused(tmp_path: Path) -> None:
    socket = Socket([request(1)])
    receipt = HandshakeReceipt(DEVICE, SESSION)
    with pytest.raises(CloudHandshakeDeniedError):
        await serve_authenticated_reads(
            socket,
            receipt,
            lambda _: build_dispatcher(tmp_path, [True]),
            max_reads=1,
            on_activity="unsafe",  # type: ignore[arg-type]
        )
    assert socket.sent == []


@pytest.mark.anyio
async def test_signed_read_frames_denials_on_valid_session(tmp_path: Path) -> None:
    receipt = HandshakeReceipt(DEVICE, SESSION)

    def dispatch_factory(_: HandshakeReceipt) -> LocalReadDispatch:
        return build_dispatcher(tmp_path, [True])

    # 1. Folder frame without folder_service attached
    socket_no_folder = ScriptedSocket([folder_frame("list", folderId="root")])
    with pytest.raises(CloudHandshakeDeniedError, match="handshake denied"):
        await serve_authenticated_reads(
            socket_no_folder,
            receipt,
            dispatch_factory,
            max_reads=1,
            folder_service=None,
        )

    # 2. Unknown kind frame
    unknown_frame = json.dumps({"kind": "connector.unknown_action", "version": 1})
    socket_unknown = ScriptedSocket([unknown_frame])
    with pytest.raises(CloudHandshakeDeniedError, match="handshake denied"):
        await serve_authenticated_reads(
            socket_unknown,
            receipt,
            dispatch_factory,
            max_reads=1,
        )

    # 3. Non-string raw frame
    class BinaryFrameSocket:
        async def recv(self) -> object:
            return b"\x00\x01\x02"

        async def send(self, val: str) -> None:
            pass

    binary_socket = BinaryFrameSocket()
    with pytest.raises(CloudHandshakeDeniedError, match="handshake denied"):
        await serve_authenticated_reads(
            binary_socket,  # type: ignore[arg-type]
            receipt,
            dispatch_factory,
            max_reads=1,
        )


@pytest.mark.anyio
async def test_signed_session_rotates_at_idle_without_false_disconnect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp import cloud_managed_read_transport as transport

    monkeypatch.setattr(transport, "_SESSION_REFRESH_SECONDS", 0.02)
    socket = Socket([])
    receipt = HandshakeReceipt(DEVICE, SESSION)
    activity: list[str] = []
    assert (
        await serve_authenticated_reads(
            socket,
            receipt,
            lambda _: build_dispatcher(tmp_path, [True]),
            max_reads=2,
            on_activity=activity.append,
        )
        == receipt
    )
    assert activity == ["Refreshing signed Cloud session"]
    assert socket.sent == []


class ClosingSocket(Socket):
    """The server closes the signed session while the Connector is idle."""

    def __init__(self, incoming: list[str], close: ConnectionClosed) -> None:
        super().__init__(incoming)
        self.close = close

    async def recv(self) -> str:
        if self.incoming.empty():
            raise self.close
        return await super().recv()


@pytest.mark.anyio
@pytest.mark.parametrize("served", [0, 1])
async def test_server_side_session_renewal_is_a_clean_end(tmp_path: Path, served: int) -> None:
    # Cloud ends a session early when too little of it is left for a long check.
    # Treating that as a failure kept the device offline for half a minute.
    (tmp_path / "board.kicad_pro").write_text("{}", encoding="utf-8")
    expired = Close(1000, "session_expired")
    socket = ClosingSocket(
        [request(1)] if served else [], ConnectionClosedOK(expired, expired, True)
    )
    receipt = HandshakeReceipt(DEVICE, SESSION)
    activity: list[str] = []
    assert (
        await serve_authenticated_reads(
            socket,
            receipt,
            lambda _: build_dispatcher(tmp_path, [True]),
            max_reads=2,
            on_activity=activity.append,
        )
        == receipt
    )
    assert activity[-1] == "Refreshing signed Cloud session"
    assert len(socket.sent) == served


@pytest.mark.anyio
@pytest.mark.parametrize(
    "closed",
    [
        ConnectionClosedOK(Close(1000, ""), Close(1000, ""), True),
        ConnectionClosedOK(Close(1001, "session_expired"), Close(1001, ""), True),
        ConnectionClosedError(Close(1008, "session_expired"), Close(1008, ""), True),
        ConnectionClosedError(Close(1013, "read_timeout"), Close(1013, ""), True),
        ConnectionClosedError(None, None),
    ],
)
async def test_any_other_close_is_still_a_failure(tmp_path: Path, closed: ConnectionClosed) -> None:
    socket = ClosingSocket([], closed)
    with pytest.raises(ConnectionClosed):
        await serve_authenticated_reads(
            socket,
            HandshakeReceipt(DEVICE, SESSION),
            lambda _: build_dispatcher(tmp_path, [True]),
            max_reads=2,
        )


@pytest.mark.anyio
async def test_a_close_instead_of_an_acknowledgement_is_still_a_failure(tmp_path: Path) -> None:
    (tmp_path / "board.kicad_pro").write_text("{}", encoding="utf-8")
    expired = Close(1000, "session_expired")

    class NoAck(ClosingSocket):
        async def send(self, value: str) -> None:
            self.sent.append(json.loads(value))

    socket = NoAck([request(1)], ConnectionClosedOK(expired, expired, True))
    with pytest.raises(ConnectionClosed):
        await serve_authenticated_reads(
            socket,
            HandshakeReceipt(DEVICE, SESSION),
            lambda _: build_dispatcher(tmp_path, [True]),
            max_reads=2,
        )
    assert len(socket.sent) == 1


@pytest.mark.anyio
async def test_signed_session_does_not_cut_off_started_read_at_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp import cloud_managed_read_transport as transport
    from kicad_mcp import cloud_read_dispatch

    (tmp_path / "board.kicad_pro").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(transport, "_SESSION_REFRESH_SECONDS", 0.02)
    original = cloud_read_dispatch.inspect_readonly

    def slow_inspect(*args: object, **kwargs: object) -> object:
        time.sleep(0.06)
        return original(*args, **kwargs)

    monkeypatch.setattr(cloud_read_dispatch, "inspect_readonly", slow_inspect)
    socket = Socket([request(1)])
    activity: list[str] = []
    receipt = HandshakeReceipt(DEVICE, SESSION)
    assert (
        await serve_authenticated_reads(
            socket,
            receipt,
            lambda _: build_dispatcher(tmp_path, [True]),
            max_reads=1,
            on_activity=activity.append,
        )
        == receipt
    )
    assert socket.sent[0]["kind"] == "connector.read_result"
    assert activity[0] == "Tool call 1: read started"
    assert activity[1].startswith("Tool call 1: project_summary completed")
    assert "Refreshing signed Cloud session" not in activity


@pytest.mark.anyio
async def test_signed_session_deadline_already_elapsed_rotates_without_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp import cloud_managed_read_transport as transport

    monkeypatch.setattr(transport, "_SESSION_REFRESH_SECONDS", 0.0)
    socket = Socket([])
    receipt = HandshakeReceipt(DEVICE, SESSION)
    events: list[str] = []
    assert (
        await serve_authenticated_reads(
            socket,
            receipt,
            lambda _: build_dispatcher(tmp_path, [True]),
            max_reads=1,
            on_activity=events.append,
        )
        == receipt
    )
    assert events == ["Refreshing signed Cloud session"]
    assert socket.sent == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("method", "ok", "is_error"),
    [
        ("call", True, True),
        ("call", True, False),
        ("call", False, False),
        ("catalog", False, False),
        ("catalog", True, False),
    ],
)
async def test_mcp_tool_error_is_not_logged_as_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, method: str, ok: bool, is_error: bool
) -> None:
    # Delivery/acknowledgment success is not the same as a successful MCP tool.
    from types import SimpleNamespace

    from kicad_mcp import cloud_managed_read_transport as transport

    async def signed_mcp_reply(*_args: object, **_kwargs: object) -> dict[str, object]:
        return {
            "requestId": "example",
            "method": method,
            "ok": ok,
            "result": {
                "isError": is_error,
                "content": [{"type": "text", "text": "secret-local-project-path"}],
                "structuredContent": {"reason": "local_mcp_read_timeout"},
            },
        }

    monkeypatch.setattr(transport, "_serve_one_mcp_request", signed_mcp_reply)
    activity: list[str] = []
    served = await transport._serve_one_signed_frame(
        Socket([]),
        json.dumps({"kind": "connector.mcp_request"}),
        0,
        build_dispatcher(tmp_path, [True]),
        HandshakeReceipt(DEVICE, SESSION),
        None,
        activity.append,
        mcp_service=SimpleNamespace(dispatch=object()),
    )
    assert served == 1
    assert activity[0] == "Tool call 1: mcp started"
    outcome = "failed" if (is_error or not ok) else "completed"
    assert re.fullmatch(rf"Tool call 1: mcp {outcome} \(\d+ ms\)", activity[1])
    assert "secret-local-project-path" not in " ".join(activity)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("method", "name", "is_error", "expected_label"),
    [
        ("call", "run_drc", False, "mcp run_drc"),
        ("call", "run_erc", True, "mcp run_erc"),
        ("call", "pcb_get_info", False, "mcp pcb_get_info"),
        ("catalog", None, False, "mcp catalog"),
        ("call", "run_drc\\nPRIVATE_DATA", True, "mcp"),
        ("call", "C:/private/project", True, "mcp"),
        ("call", "x" * 150, True, "mcp"),
    ],
)
async def test_mcp_activity_labels_real_tool_without_logging_untrusted_data(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    name: str | None,
    is_error: bool,
    expected_label: str,
) -> None:
    from types import SimpleNamespace

    from kicad_mcp import cloud_managed_read_transport as transport

    async def signed_reply(*_args: object, **_kwargs: object) -> dict[str, object]:
        return {
            "requestId": "example",
            "method": method,
            "ok": True,
            "result": {"isError": is_error},
        }

    monkeypatch.setattr(transport, "_serve_one_mcp_request", signed_reply)
    nested: dict[str, object] = {
        "kind": "connector.mcp_request",
        "version": 1,
        "requestId": "00000000-0000-4000-8000-000000000001",
        "projectId": PROJECT,
        "method": method,
    }
    if name is not None:
        nested["toolName"] = name
    if method == "call":
        nested["argumentsJson"] = '{"local_path":"SECRET_ARGUMENTS"}'
    frame = {
        "kind": "connector.mcp_request",
        "version": 1,
        "sequence": 1,
        "request": nested,
    }
    activity: list[str] = []
    count = await transport._serve_one_signed_frame(
        Socket([]),
        json.dumps(frame),
        0,
        build_dispatcher(tmp_path, [True]),
        HandshakeReceipt(DEVICE, SESSION),
        None,
        activity.append,
        mcp_service=SimpleNamespace(dispatch=object()),
    )
    assert count == 1
    assert activity[0] == f"Tool call 1: {expected_label} started"
    outcome = "failed" if is_error else "completed"
    assert activity[1].startswith(f"Tool call 1: {expected_label} {outcome} (")
    assert activity[1].endswith(" ms)")
    assert "PRIVATE_DATA" not in " ".join(activity)
    assert "C:/private/project" not in " ".join(activity)
    assert "SECRET_ARGUMENTS" not in " ".join(activity)


@pytest.mark.anyio
async def test_update_drain_closes_idle_socket_promptly(tmp_path: Path) -> None:
    drain = asyncio.Event()
    socket = Socket([])
    receipt = HandshakeReceipt(DEVICE, SESSION)
    dispatcher = build_dispatcher(tmp_path, [True])
    task = asyncio.create_task(
        serve_authenticated_reads(socket, receipt, lambda _: dispatcher, drain=drain)
    )
    await asyncio.sleep(0)
    drain.set()
    assert await asyncio.wait_for(task, 1) == receipt
    assert not socket.sent


@pytest.mark.anyio
@pytest.mark.parametrize("revoke", [False, True])
async def test_update_drain_finishes_current_read_but_respects_revocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, revoke: bool
) -> None:
    import threading

    from kicad_mcp import cloud_read_dispatch

    entered = threading.Event()
    resume = threading.Event()
    original = cloud_read_dispatch.inspect_readonly

    def delayed(*args: object, **kwargs: object) -> dict[str, object]:
        entered.set()
        assert resume.wait(timeout=5)
        return original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(cloud_read_dispatch, "inspect_readonly", delayed)
    grant = [True]
    socket = Socket([request(1), request(2)])
    dispatcher = build_dispatcher(tmp_path, grant)
    receipt = HandshakeReceipt(DEVICE, SESSION)
    drain = asyncio.Event()
    task = asyncio.create_task(
        serve_authenticated_reads(socket, receipt, lambda _: dispatcher, drain=drain)
    )
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        drain.set()
        grant[0] = not revoke
        await asyncio.sleep(0)
        assert not task.done()
    finally:
        resume.set()
    if revoke:
        with pytest.raises(LocalReadDeniedError):
            await asyncio.wait_for(task, 2)
        assert socket.sent == []
    else:
        assert await asyncio.wait_for(task, 2) == receipt
        assert [item["sequence"] for item in socket.sent] == [1]


@pytest.mark.parametrize("kind", ["connector.authorized_read", "connector.write_ack"])
def test_ordinary_frames_keep_the_strict_byte_limit(kind: str) -> None:
    from kicad_mcp.cloud_outbound_handshake import _read_strict_json

    oversized = json.dumps({"kind": kind, "padding": "x" * 1024})
    with pytest.raises(CloudHandshakeDeniedError, match="handshake denied"):
        _read_strict_json(oversized, kind)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "kind", ["connector.authorized_write", "connector.prepare_write_revisions"]
)
async def test_removed_legacy_write_frames_are_refused(tmp_path: Path, kind: str) -> None:
    socket = Socket([json.dumps({"kind": kind, "version": 1, "projectId": PROJECT})])
    with pytest.raises(CloudHandshakeDeniedError, match="handshake denied"):
        await serve_authenticated_reads(
            socket,
            HandshakeReceipt(DEVICE, SESSION),
            lambda _: build_dispatcher(tmp_path, [True]),
            max_reads=1,
        )
    assert socket.sent == []
