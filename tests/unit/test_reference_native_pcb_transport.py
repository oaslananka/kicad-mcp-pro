"""Guard transport dispatch without contacting any real editor."""

import asyncio
import os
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


@pytest.mark.asyncio
async def test_trace_records_only_allowed_dispatch_and_denied_identity(tmp_path) -> None:
    import json

    from kicad_mcp.evals.reference_ops_trace import ReferenceOpsTrace, ReviewedOpsTraceMiddleware

    path = tmp_path / "ops-mcp-trace.jsonl"
    tmp_path.chmod(0o700)
    trace = ReferenceOpsTrace(path=path, attempt_id="native-fixture-prototype")
    verify = Mock(side_effect=[None, None, ValueError("peer gone")])
    guard = PrivatePcbDispatch(verify=verify, trace=ReviewedOpsTraceMiddleware(trace))
    invoke = AsyncMock(return_value=CallToolResult(content=[]))
    try:
        assert not (await guard(request("pcb_save"), invoke)).is_error
        assert (await guard(request("pcb_add_track"), invoke)).is_error
        assert (await guard(request("unreviewed-secret-name"), invoke)).is_error
    finally:
        trace.close()
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [row["name"] for row in rows] == ["pcb_save"] * 2 + ["pcb_add_track"] * 2
    assert [row["status"] for row in rows] == ["started", "completed", "started", "failed"]
    assert "peer gone" not in path.read_text()
    assert "unreviewed-secret-name" not in path.read_text()


@pytest.mark.asyncio
async def test_trace_failure_after_call_invalidates_session() -> None:
    async def trace(context, invoke):
        await invoke(context)
        raise OSError("trace write failed")

    guard = PrivatePcbDispatch(verify=Mock(), trace=trace)
    invoke = AsyncMock(return_value=CallToolResult(content=[]))
    with pytest.raises(OSError):
        await guard(request("pcb_save"), invoke)
    assert (await guard(request("pcb_add_track"), invoke)).is_error
    invoke.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("operations", "accepted"),
    [
        (["pcb_add_track", "pcb_save", "pcb_get_tracks"], True),
        (["pcb_add_track", "pcb_save", "pcb_add_track"], False),
        (["pcb_add_track", "pcb_save", "pcb_add_track", "pcb_revert"], True),
        (["pcb_get_board_summary"], False),
        (["pcb_save", "pcb_begin_commit"], False),
    ],
)
async def test_saved_trace_requires_explicit_save_and_no_later_mutation(
    tmp_path, operations, accepted
) -> None:
    from kicad_mcp.evals.reference_ops_trace import ReferenceOpsTrace, ReviewedOpsTraceMiddleware
    from scripts import reference_native_pcb_transport as transport

    path = tmp_path / "ops-mcp-trace.jsonl"
    tmp_path.chmod(0o700)
    trace = ReferenceOpsTrace(path=path, attempt_id="native-fixture-prototype")
    guard = PrivatePcbDispatch(verify=Mock(), trace=ReviewedOpsTraceMiddleware(trace))
    invoke = AsyncMock(return_value=CallToolResult(content=[]))
    try:
        for name in operations:
            assert not (await guard(request(name), invoke)).is_error
    finally:
        trace.close()
    if accepted:
        assert transport._verify_saved_trace(path.read_bytes()) == (len(operations), 0)
    else:
        with pytest.raises(ValueError):
            transport._verify_saved_trace(path.read_bytes())


def test_retain_requires_native_digest_and_preserves_original(tmp_path, monkeypatch) -> None:
    import json

    from scripts import reference_native_pcb_transport as transport

    scratch = tmp_path / "scratch"
    (scratch / "project").mkdir(parents=True)
    (scratch / "runtime").mkdir()
    board = scratch / "project/fixture.kicad_pcb"
    board.write_bytes(b"saved-board")
    (scratch / "runtime/ops-mcp-trace.jsonl").write_bytes(b"trace")
    monkeypatch.setattr(transport, "_verify_saved_trace", lambda _: (2, 0))
    proof = scratch / "runtime/saved-board-proof.json"
    proof.write_text(json.dumps({"saved_board_sha256": "wrong"}))
    with pytest.raises(ValueError, match="digest mismatch"):
        transport._retain_saved_evidence(scratch, tmp_path, "a" * 40, "b" * 64)
    assert list(tmp_path.glob("kicad-reference-evidence-*")) == []
    digest = transport.launcher._digest(board)
    proof.write_text(json.dumps({"saved_board_sha256": digest}))
    output = transport._retain_saved_evidence(scratch, tmp_path, "a" * 40, "b" * 64)
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["saved_board_sha256"] == digest
    assert manifest["source_revision"] == "a" * 40
    assert not manifest["counts_as_task_success"]
    assert not manifest["attempt_reserved"]
    assert (output / "saved-board.kicad_pcb").read_bytes() == board.read_bytes()
    assert (output / "ops-mcp-trace.jsonl").read_bytes() == b"trace"
    # Windows chmod/stat expose read-only flags, not POSIX ownership modes.
    # Keep the content, digest and uniqueness assertions on every platform.
    if os.name == "posix":
        assert output.stat().st_mode & 0o777 == 0o700
        assert all(path.stat().st_mode & 0o777 == 0o600 for path in output.iterdir())
    assert transport._retain_saved_evidence(scratch, tmp_path, "a" * 40, "b" * 64) != output


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name",
    ["pcb_set_board_outline", "pcb_move_component", "pcb_place_component", "pcb_add_tracks_bulk"],
)
async def test_qualified_layout_calls_dispatch_and_require_resave(name: str) -> None:
    from scripts import reference_native_pcb_transport as transport

    verify = Mock()
    guard = PrivatePcbDispatch(verify=verify)
    invoke = AsyncMock(return_value=CallToolResult(content=[]))
    assert not (await guard(request(name), invoke)).is_error
    assert name not in transport._READ_TOOLS
    invoke.assert_awaited_once()
    assert verify.call_count == 2
