"""The trusted controller, never a client RPC, decides when to seal."""

import json

import pytest

from scripts.reference_native_relay import RelayProtocol, RelayProtocolError


def frame(**fields: object) -> bytes:
    return (json.dumps({"jsonrpc": "2.0", **fields}) + "\n").encode()


def test_completed_requests_allow_seal_and_stop_forwarding() -> None:
    protocol = RelayProtocol()
    protocol.client_frame(frame(id=1, method="initialize"))
    protocol.native_frame(frame(id=1, result={}))
    protocol.client_frame(frame(method="notifications/initialized"))
    protocol.client_frame(frame(id="call", method="tools/call"))
    protocol.native_frame(frame(id="call", result={"isError": False}))
    protocol.seal()
    with pytest.raises(RelayProtocolError):
        protocol.client_frame(frame(id=2, method="tools/call"))


@pytest.mark.parametrize(
    "invalid",
    [
        b"{}\n",
        b'{"jsonrpc":"2.0","method":"tools/list"}',
        b'{"jsonrpc":"2.0","id":1,"id":2,"method":"tools/list"}\n',
        frame(id=True, method="tools/list"),
        frame(id=1, method="finalize"),
        frame(id=1, result={}),
        frame(method="notifications/cancelled", params={"requestId": 1}),
    ],
)
def test_bad_client_frame_latches_failure(invalid: bytes) -> None:
    protocol = RelayProtocol()
    with pytest.raises(RelayProtocolError):
        protocol.client_frame(invalid)
    with pytest.raises(RelayProtocolError):
        protocol.seal()


def test_pending_requests_prevent_seal_and_peer_loss_latches() -> None:
    protocol = RelayProtocol()
    protocol.client_frame(frame(id=1, method="initialize"))
    with pytest.raises(RelayProtocolError):
        protocol.seal()
    protocol.native_frame(frame(id=1, result={}))
    protocol.client_frame(frame(method="notifications/initialized"))
    protocol.peer_lost()
    with pytest.raises(RelayProtocolError):
        protocol.seal()


def test_out_of_order_responses_and_error_results_are_accounted_for() -> None:
    protocol = RelayProtocol()
    protocol.client_frame(frame(id=1, method="initialize"))
    protocol.native_frame(frame(id=1, result={}))
    protocol.client_frame(frame(method="notifications/initialized"))
    protocol.client_frame(frame(id=2, method="tools/list"))
    protocol.client_frame(frame(id=3, method="tools/call"))
    protocol.native_frame(frame(id=3, error={"code": -32602, "message": "invalid"}))
    protocol.native_frame(frame(id=2, result={}))
    protocol.seal()


@pytest.mark.parametrize(
    "bad",
    [
        frame(id=9, result={}),
        frame(id=1, method="sampling/createMessage"),
        frame(id=1, result={}, error={}),
        frame(method=[]),
        frame(method="notifications/progress", result={}),
    ],
)
def test_unexpected_native_messages_latch_failure(bad: bytes) -> None:
    protocol = RelayProtocol()
    protocol.client_frame(frame(id=1, method="initialize"))
    with pytest.raises(RelayProtocolError):
        protocol.native_frame(bad)
    with pytest.raises(RelayProtocolError):
        protocol.seal()


def test_limits_and_duplicate_ids() -> None:
    protocol = RelayProtocol(max_frame_bytes=128, max_pending=1)
    protocol.client_frame(frame(id=1, method="initialize"))
    with pytest.raises(RelayProtocolError):
        protocol.client_frame(frame(id=1, method="initialize"))
    protocol = RelayProtocol(max_frame_bytes=128, max_pending=1)
    protocol.client_frame(frame(id=1, method="initialize"))
    protocol.native_frame(frame(id=1, result={}))
    protocol.client_frame(frame(method="notifications/initialized"))
    protocol.client_frame(frame(id=1, method="tools/list"))
    with pytest.raises(RelayProtocolError, match="excessive"):
        protocol.client_frame(frame(id=2, method="tools/list"))
    protocol = RelayProtocol(max_frame_bytes=128)
    with pytest.raises(RelayProtocolError):
        protocol.client_frame(frame(id=1, method="tools/call", params={"x": "x" * 128}))


def test_bounded_frames_fragmentation_and_multiple_frames() -> None:
    from scripts.reference_native_relay import BoundedFrames

    reader = BoundedFrames(max_frame_bytes=8)
    assert list(reader.feed(b"abc")) == []
    assert reader.pending
    assert list(reader.feed(b"de\nx\n")) == [b"abcde\n", b"x\n"]
    assert not reader.pending
    reader.finish()


@pytest.mark.parametrize("chunks", [[b"12345678"], [b"1234", b"5678\n"], [b"123456789\n"]])
def test_bounded_frames_reject_oversize_and_latch(chunks: list[bytes]) -> None:
    from scripts.reference_native_relay import BoundedFrames

    reader = BoundedFrames(max_frame_bytes=8)
    with pytest.raises(RelayProtocolError):
        for chunk in chunks:
            list(reader.feed(chunk))
    with pytest.raises(RelayProtocolError):
        reader.finish()
    with pytest.raises(RelayProtocolError):
        list(reader.feed(b"x\n"))


def test_partial_frame_cannot_finish() -> None:
    from scripts.reference_native_relay import BoundedFrames

    reader = BoundedFrames(max_frame_bytes=8)
    list(reader.feed(b"partial"))
    with pytest.raises(RelayProtocolError):
        reader.finish()


def test_peer_must_belong_to_owned_host() -> None:
    from scripts.reference_native_relay import require_owned_peer

    # pid -> (parent, session, start ticks, uid)
    procs = {
        10: (1, 10, 100, 1000),
        11: (10, 10, 101, 1000),
        12: (11, 10, 102, 1000),
        13: (1, 10, 103, 1000),
        14: (10, 14, 104, 1000),
        15: (10, 10, 105, 1001),
    }
    require_owned_peer(
        (12, 1000, 1000), host_pid=10, host_start=100, uid=1000, read_process=procs.__getitem__
    )
    for peer in [
        (13, 1000, 1000),
        (14, 1000, 1000),
        (15, 1000, 1000),
        (12, 1001, 1000),
        (999, 1000, 1000),
    ]:
        with pytest.raises(RelayProtocolError):
            require_owned_peer(
                peer, host_pid=10, host_start=100, uid=1000, read_process=procs.__getitem__
            )
    with pytest.raises(RelayProtocolError):
        require_owned_peer(
            (12, 1000, 1000), host_pid=10, host_start=99, uid=1000, read_process=procs.__getitem__
        )
