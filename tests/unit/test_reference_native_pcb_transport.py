"""Guard transport dispatch without contacting any real editor."""

import asyncio
import os
from pathlib import Path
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
@pytest.mark.parametrize("name", ["pcb_add_copper_zone", "pcb_refill_zones"])
async def test_reviewed_zone_operations_use_guarded_dispatch(name: str) -> None:
    verify = Mock()
    guard = PrivatePcbDispatch(verify=verify)
    invoke = AsyncMock(return_value=CallToolResult(content=[]))
    assert not (await guard(request(name), invoke)).is_error
    assert verify.call_count == 2
    invoke.assert_awaited_once()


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
    with pytest.raises(KeyboardInterrupt):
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
    monkeypatch.setattr(transport, "_verify_saved_trace", lambda _, **kwargs: (2, 0))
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


@pytest.mark.asyncio
@pytest.mark.parametrize("wire", [False, True])
async def test_saved_validation_denies_dirty_active_failed_save_and_changed_disk(
    tmp_path, wire
) -> None:
    import json

    from scripts.reference_native_pcb_transport import SavedDrcValidation

    report = tmp_path / "drc_report.json"
    state = Mock(return_value="idle")
    capture = Mock(return_value="sha256:" + "a" * 64)
    validation = SavedDrcValidation(capture=capture, state=state, report=report)
    guard = PrivatePcbDispatch(verify=Mock(), validation=validation)
    calls = []

    async def invoke_model(ctx):
        name = ctx.params["name"]
        calls.append(name)
        if name == "run_drc":
            report.write_text(json.dumps({"violations": [], "unconnected_items": [{}]}))
            return CallToolResult(
                content=[],
                structuredContent={
                    "metadata": {
                        "available": True,
                        "report_path": str(report),
                        "report_status": "findings",
                    },
                    "evidence": [
                        {"report_path": str(report), "violations": json.loads(report.read_text())}
                    ],
                    "verdict": "FAIL",
                },
            )
        return CallToolResult(content=[])

    async def invoke(ctx):
        result = await invoke_model(ctx)
        return result.model_dump(by_alias=True, mode="json", exclude_none=True) if wire else result

    def is_error(result):
        return result["isError"] if isinstance(result, dict) else result.is_error

    assert (await guard(request("run_drc"), invoke)).is_error
    assert not calls
    assert not is_error(await guard(request("pcb_save"), invoke))
    state.return_value = "active"
    assert (await guard(request("run_drc"), invoke)).is_error
    state.return_value = "idle"
    result = CallToolResult.model_validate(await guard(request("run_drc"), invoke))
    assert not result.is_error
    assert result.meta["saved_drc"]["project_digest"] == capture.return_value
    assert result.structured_content["verdict"] == "FAIL"
    assert validation.proof == result.meta["saved_drc"]
    await guard(request("pcb_add_track"), invoke)
    assert validation.proof is None
    assert (await guard(request("run_drc"), invoke)).is_error
    failed = AsyncMock(return_value=CallToolResult(content=[], isError=True))
    await guard(request("pcb_save"), failed)
    assert (await guard(request("run_drc"), invoke)).is_error
    await guard(request("pcb_revert"), invoke)
    assert not (await guard(request("run_drc"), invoke)).is_error
    capture.return_value = "sha256:" + "b" * 64
    assert (await guard(request("run_drc"), invoke)).is_error
    assert calls.count("run_drc") == 2


@pytest.mark.asyncio
async def test_saved_validation_rejects_report_mismatch(tmp_path) -> None:
    from scripts.reference_native_pcb_transport import SavedDrcValidation

    report = tmp_path / "drc_report.json"
    validation = SavedDrcValidation(
        capture=lambda: "sha256:" + "a" * 64, state=lambda: "idle", report=report
    )
    guard = PrivatePcbDispatch(verify=Mock(), validation=validation)
    await guard(request("pcb_save"), AsyncMock(return_value=CallToolResult(content=[])))

    async def invoke(_ctx):
        report.write_text('{"violations":[]}')
        return CallToolResult(
            content=[],
            structuredContent={
                "metadata": {
                    "available": True,
                    "report_path": str(report),
                    "report_status": "clean",
                },
                "evidence": [{"report_path": str(report), "violations": {"violations": [{}]}}],
            },
        )

    assert (await guard(request("run_drc"), invoke)).is_error
    assert validation.proof is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid",
    [
        None,
        {},
        {"content": [], "isError": True},
        {"content": [], "isError": "false"},
        {"content": [], "isError": False, "resultType": "input_required"},
        {"isError": False, "content": "not a content array"},
    ],
)
async def test_saved_validation_never_authorizes_incomplete_wire_save(tmp_path, invalid) -> None:
    from scripts.reference_native_pcb_transport import SavedDrcValidation

    capture = Mock(return_value="sha256:" + "a" * 64)
    validation = SavedDrcValidation(
        capture=capture, state=lambda: "idle", report=tmp_path / "drc_report.json"
    )
    guard = PrivatePcbDispatch(verify=Mock(), validation=validation)
    await guard(request("pcb_save"), AsyncMock(return_value=invalid))
    invoke = AsyncMock()
    assert (await guard(request("run_drc"), invoke)).is_error
    invoke.assert_not_awaited()
    capture.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("operations", "retained_drc"),
    [
        ([("pcb_save", False), ("run_drc", False)], True),
        ([("pcb_save", False), ("run_drc", False), ("pcb_save", False)], False),
        (
            [
                ("pcb_save", False),
                ("run_drc", False),
                ("pcb_add_track", False),
                ("pcb_revert", False),
            ],
            False,
        ),
        ([("pcb_save", False), ("run_drc", False), ("run_drc", True)], False),
        ([("pcb_save", False), ("run_drc", True)], False),
    ],
)
async def test_retained_drc_requires_fresh_completed_trace(
    tmp_path, operations, retained_drc
) -> None:
    from kicad_mcp.evals.reference_ops_trace import ReferenceOpsTrace
    from scripts import reference_native_pcb_transport as transport

    tmp_path.chmod(0o700)
    path = tmp_path / "ops-mcp-trace.jsonl"
    trace = ReferenceOpsTrace(path=path, attempt_id="native-fixture-prototype")
    try:
        for name, failed in operations:
            rid = await trace.emit(event_type="tool_call", name=name, status="started")
            await trace.emit(
                event_type="tool_result",
                name=name,
                status="failed" if failed else "completed",
                request_id=rid,
            )
    finally:
        trace.close()
    content = path.read_bytes()
    assert transport._verify_saved_trace(content, allow_drc=True, retained_drc=retained_drc) == (
        len(operations),
        sum(failed for _, failed in operations),
    )
    with pytest.raises(ValueError, match="DRC proof"):
        transport._verify_saved_trace(content, allow_drc=True, retained_drc=not retained_drc)
    with pytest.raises(ValueError, match="unexpected experimental tool"):
        transport._verify_saved_trace(content)


@pytest.mark.asyncio
@pytest.mark.parametrize("rules_loaded", [True, False])
async def test_drc_requires_native_rule_loading_before_execution(tmp_path, rules_loaded) -> None:
    from scripts.reference_native_pcb_transport import SavedDrcValidation

    rule_check = Mock(return_value=rules_loaded)
    validation = SavedDrcValidation(
        capture=lambda: "sha256:" + "a" * 64,
        state=lambda: "idle",
        report=tmp_path / "drc_report.json",
        rule_check=rule_check,
    )
    guard = PrivatePcbDispatch(verify=Mock(), validation=validation)
    await guard(request("pcb_save"), AsyncMock(return_value=CallToolResult(content=[])))
    invoke = AsyncMock(return_value=CallToolResult(content=[], isError=True))
    result = await guard(request("run_drc"), invoke)
    assert result.is_error and validation.proof is None
    rule_check.assert_called_once_with()
    assert invoke.await_count == int(rules_loaded)


@pytest.mark.parametrize("with_rules", [True, False])
def test_rule_loading_probe_uses_only_disposable_snapshot(
    tmp_path, monkeypatch, with_rules
) -> None:
    from kicad_mcp.pcb import route_drc_preflight
    from scripts.reference_native_pcb_handoff import PinnedProject
    from scripts.reference_native_pcb_transport import _check_snapshot_rules

    files = [("main.kicad_pcb", b"board"), ("main.kicad_pro", b"project")]
    if with_rules:
        files.append(("main.kicad_dru", b"rules"))
    snapshot = PinnedProject("main.kicad_pcb", tuple(files))
    before = snapshot.digest

    def probe(cli, board, rules):
        assert cli == Path("/usr/bin/kicad-cli")
        assert board.parent.parent == tmp_path
        assert board.read_bytes() == b"board"
        assert rules.read_bytes() == b"rules"
        assert board.with_suffix(".kicad_pro").read_bytes() == b"project"
        rules.write_bytes(b"sentinel")

    mocked = Mock(side_effect=probe)
    monkeypatch.setattr(route_drc_preflight, "_validate_native_custom_rule_loading", mocked)
    assert _check_snapshot_rules(snapshot, tmp_path)
    assert mocked.call_count == int(with_rules)
    assert not list(tmp_path.iterdir())
    assert snapshot.digest == before


@pytest.mark.skipif(os.name != "posix", reason="private Linux evidence directory")
def test_session_evidence_root_rejects_reuse_redirect_and_replacement(tmp_path: Path) -> None:
    from scripts import reference_native_pcb_transport as transport

    root = tmp_path / "kicad-reference-session-test"
    root.mkdir(mode=0o700)
    identity = transport._session_root_identity(root, tmp_path, empty=True)
    (root / "unexpected").touch()
    with pytest.raises(ValueError):
        transport._session_root_identity(root, tmp_path, empty=True)
    (root / "unexpected").unlink()
    root.rename(tmp_path / "old")
    root.mkdir(mode=0o700)
    assert transport._session_root_identity(root, tmp_path, empty=True) != identity
    root.rmdir()
    root.symlink_to(tmp_path / "old", target_is_directory=True)
    with pytest.raises(ValueError):
        transport._session_root_identity(root, tmp_path, empty=True)


@pytest.mark.skipif(os.name != "posix", reason="private Linux evidence directory")
@pytest.mark.parametrize(
    "tamper",
    [
        "none",
        "report",
        "trace",
        "revision",
        "extra",
        "root",
        "board",
        "schematic",
        "proof",
        "authority",
        "counts",
        "hardlink",
    ],
)
def test_session_evidence_acceptance(tmp_path: Path, monkeypatch, tamper: str) -> None:
    import json

    from scripts import reference_native_pcb_transport as transport
    from scripts.reference_native_pcb_handoff import read_project_snapshot

    scratch = tmp_path / "scratch"
    (scratch / "project").mkdir(parents=True, mode=0o700)
    (scratch / "runtime").mkdir()
    for name in ("main.kicad_pcb", "main.kicad_sch", "main.kicad_pro"):
        (scratch / "project" / name).write_bytes(b"{}")
    snapshot = read_project_snapshot(scratch / "project")
    root = tmp_path / "kicad-reference-session-test"
    root.mkdir(mode=0o700)
    identity = transport._session_root_identity(root, tmp_path, empty=True)
    (scratch / "runtime/ops-mcp-trace.jsonl").write_bytes(b"trace")
    (scratch / "runtime/initial-handoff.xml").write_bytes(b"<export/>")
    (scratch / "project/validation").mkdir()
    report = scratch / "project/validation/drc_report.json"
    report.write_bytes(b"{}")
    proof = {
        "project_digest": snapshot.digest,
        "report_sha256": transport.launcher._digest(report),
    }
    (scratch / "runtime/saved-board-proof.json").write_text(
        json.dumps(
            {
                "saved_board_sha256": dict(snapshot.manifest)[snapshot.board_name],
                "saved_drc": proof,
            }
        )
    )
    monkeypatch.setattr(transport, "_verify_saved_trace", lambda _, **kwargs: (2, 0))
    output = transport._retain_saved_evidence(
        scratch, root, "a" * 40, dict(snapshot.manifest)[snapshot.board_name], project=snapshot
    )
    if tamper == "report":
        (output / "drc_report.json").write_bytes(b"changed")
    elif tamper == "trace":
        (output / "ops-mcp-trace.jsonl").write_bytes(b"changed")
    elif tamper == "revision":
        manifest = output / "manifest.json"
        manifest.write_text(manifest.read_text().replace("a" * 40, "b" * 40))
    elif tamper == "extra":
        (root / "foreign").mkdir()
    elif tamper == "root":
        root.rename(tmp_path / "old")
        root.mkdir(mode=0o700)
    elif tamper == "board":
        (output / "project/main.kicad_pcb").write_bytes(b"changed")
    elif tamper == "schematic":
        (output / "project/main.kicad_sch").write_bytes(b"changed")
    elif tamper in {"proof", "authority", "counts"}:
        manifest = output / "manifest.json"
        value = json.loads(manifest.read_text())
        if tamper == "proof":
            value.pop("saved_drc")
        elif tamper == "authority":
            value["counts_as_task_success"] = True
        else:
            value["tool_calls"] = 999
        manifest.write_text(json.dumps(value))
    elif tamper == "hardlink":
        os.link(output / "drc_report.json", tmp_path / "other-report")

    def accept():
        return transport.verify_session_evidence(
            root, tmp_path, identity, "a" * 40, snapshot, proof
        )

    if tamper == "none":
        assert accept() == output
    else:
        with pytest.raises(ValueError):
            accept()


@pytest.mark.asyncio
@pytest.mark.parametrize("different", [False, True])
async def test_saved_trace_matches_fixed_exchange(tmp_path: Path, different: bool) -> None:
    from kicad_mcp.evals.reference_ops_trace import ReferenceOpsTrace
    from scripts import reference_native_pcb_transport as transport

    expected = (
        ("run_drc", "failed"),
        ("pcb_get_board_summary", "completed"),
        ("pcb_save", "completed"),
        ("run_drc", "completed"),
    )
    operations = list(expected)
    if different:
        operations[1] = ("pcb_get_nets", "completed")
    tmp_path.chmod(0o700)
    path = tmp_path / "ops-mcp-trace.jsonl"
    trace = ReferenceOpsTrace(path=path, attempt_id="native-fixture-prototype")
    try:
        for name, status in operations:
            rid = await trace.emit(event_type="tool_call", name=name, status="started")
            await trace.emit(event_type="tool_result", name=name, status=status, request_id=rid)
    finally:
        trace.close()
    content = path.read_bytes()
    assert transport._verify_saved_trace(content, allow_drc=True, retained_drc=True) == (4, 1)
    if different:
        with pytest.raises(ValueError, match="fixed exchange"):
            transport._verify_saved_trace(
                content, allow_drc=True, retained_drc=True, expected_results=expected
            )
    else:
        assert transport._verify_saved_trace(
            content, allow_drc=True, retained_drc=True, expected_results=expected
        ) == (4, 1)
