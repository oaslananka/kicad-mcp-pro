"""Guard transport dispatch without contacting any real editor."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from mcp.types import CallToolResult

from scripts.reference_native_pcb_transport import PrivatePcbDispatch


def request(name: str) -> Mock:
    return Mock(method="tools/call", params={"name": name, "arguments": {}})


@pytest.mark.asyncio
async def test_serialized_dispatch_verifies_before_and_after() -> None:
    events = []
    guard = PrivatePcbDispatch(verify=lambda: events.append("verify"))

    async def invoke(_context):
        events.append("call")
        await asyncio.sleep(0)
        events.append("done")
        return CallToolResult(content=[])

    results = await asyncio.gather(
        guard(request("pcb_add_track"), invoke),
        guard(request("pcb_save"), invoke),
    )
    assert events == ["verify", "call", "done", "verify"] * 2
    assert all(not result.is_error for result in results)


@pytest.mark.asyncio
async def test_unverified_peer_denies_and_latches() -> None:
    verify = Mock(side_effect=ValueError("private path"))
    guard = PrivatePcbDispatch(verify=verify)
    invoke = AsyncMock()
    result = await guard(request("pcb_add_track"), invoke)
    assert result.is_error
    assert "private path" not in str(result)
    verify.side_effect = None
    assert (await guard(request("pcb_save"), invoke)).is_error
    assert verify.call_count == 1
    invoke.assert_not_awaited()


@pytest.mark.asyncio
async def test_post_call_identity_loss_is_not_success() -> None:
    verify = Mock(side_effect=[None, ValueError("wrong peer")])
    invoke = AsyncMock(return_value=CallToolResult(content=[]))
    guard = PrivatePcbDispatch(verify=verify)
    result = await guard(request("pcb_add_track"), invoke)
    assert result.is_error
    assert "uncertain" in str(result)
    assert (await guard(request("pcb_save"), invoke)).is_error
    invoke.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["kicad_set_project", "pcb_sync_from_schematic", "export_gerbers"])
async def test_unqualified_tools_never_dispatch(name: str) -> None:
    verify = Mock()
    guard = PrivatePcbDispatch(verify=verify)
    invoke = AsyncMock()
    assert (await guard(request(name), invoke)).is_error
    verify.assert_not_called()
    invoke.assert_not_awaited()


@pytest.mark.asyncio
async def test_cancellation_invalidates_session() -> None:
    guard = PrivatePcbDispatch(verify=Mock())
    invoke = AsyncMock(side_effect=asyncio.CancelledError)
    with pytest.raises(asyncio.CancelledError):
        await guard(request("pcb_add_track"), invoke)
    assert (await guard(request("pcb_save"), invoke)).is_error
    invoke.assert_awaited_once()


def test_direct_child_outside_private_mounts_never_starts_editor(monkeypatch) -> None:
    from scripts import reference_native_pcb_transport as transport

    monkeypatch.setattr(transport.launcher, "_private_mounts", lambda **_: False)
    start = Mock()
    monkeypatch.setattr(transport.subprocess, "Popen", start)
    assert transport._child() == 2
    start.assert_not_called()


def test_invalid_source_pin_never_launches(monkeypatch, tmp_path) -> None:
    from scripts import reference_native_pcb_transport as transport

    start = Mock()
    monkeypatch.setattr(transport.subprocess, "run", start)
    assert transport.serve_fixture(tmp_path, "bad") == 2
    start.assert_not_called()


def test_sigterm_unwinds_and_restores_handler() -> None:
    import signal

    from scripts import reference_native_pcb_transport as transport

    previous = signal.getsignal(signal.SIGTERM)
    with pytest.raises(transport.SessionTerminated):
        with transport._termination_guard():
            handler = signal.getsignal(signal.SIGTERM)
            assert callable(handler)
            handler(signal.SIGTERM, None)
    assert signal.getsignal(signal.SIGTERM) == previous


def test_replaced_socket_rejected_before_peer_probe(monkeypatch, tmp_path) -> None:
    from scripts import reference_native_pcb_transport as transport

    endpoint = tmp_path / "api.sock"
    endpoint.write_text("test", encoding="utf-8")
    peer = Mock()
    monkeypatch.setattr(transport, "_require_private_editor", peer)
    with pytest.raises(transport.NativeWriteError, match="socket identity"):
        transport._verify_socket(endpoint, 11, (0, 0))
    peer.assert_not_called()


@pytest.mark.asyncio
async def test_recovery_required_cannot_return_success() -> None:
    verify = Mock()
    guard = PrivatePcbDispatch(verify=verify)
    invoke = AsyncMock(return_value=CallToolResult(content=[]))
    verify.side_effect = [None, RuntimeError("transaction recovery required")]
    result = await guard(request("pcb_push_commit"), invoke)
    assert result.is_error
    assert (await guard(request("pcb_revert"), invoke)).is_error
    invoke.assert_awaited_once()


@pytest.mark.parametrize("state", ["active", "recovery_required", "unknown"])
def test_unfinished_transaction_is_not_clean_exit(state: str) -> None:
    from scripts import reference_native_pcb_transport as transport

    guard = PrivatePcbDispatch(verify=Mock())
    assert transport._session_exit_status(guard, lambda: state) == 2


@pytest.mark.asyncio
async def test_invalidated_dispatch_is_not_clean_exit() -> None:
    from scripts import reference_native_pcb_transport as transport

    verify = Mock(side_effect=ValueError("peer gone"))
    guard = PrivatePcbDispatch(verify=verify)
    await guard(request("pcb_save"), AsyncMock())
    assert transport._session_exit_status(guard, lambda: "idle") == 2


def test_idle_verified_session_is_clean_exit() -> None:
    from scripts import reference_native_pcb_transport as transport

    verify = Mock()
    guard = PrivatePcbDispatch(verify=verify)
    assert transport._session_exit_status(guard, lambda: "idle") == 0
    verify.assert_called_once()
