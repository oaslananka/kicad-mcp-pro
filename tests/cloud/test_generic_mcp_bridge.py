"""Generic, project-bound local MCP bridge acceptance."""

from __future__ import annotations

import contextlib
import io
import json
import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp.types import Tool

from kicad_mcp.cloud_generic_mcp_bridge import (
    GenericMcpDeniedError,
    GenericProjectMcpBridge,
    is_generic_cloud_tool_safe,
    remote_tool_mode,
)
from kicad_mcp.cloud_readonly_boundary import OperatorProject, VerifiedLocalBinding
from kicad_mcp.cloud_write_snapshots import list_snapshots, restore_snapshot
from kicad_mcp.operating_modes import OperatingMode, tool_required_mode
from kicad_mcp.server import build_server

DEVICE = "11111111-1111-4111-8111-111111111111"
PROJECT = "22222222-2222-4222-8222-222222222222"
SESSION = "33333333-3333-4333-8333-333333333333"


def snapshots_for(project) -> Path:
    return project.parent / (project.name + "-snapshots")


def bridge(
    tmp_path, *, edit=False, authorized=lambda: True, now=lambda: 3000000000000, snapshot_root=None
) -> GenericProjectMcpBridge:
    (tmp_path / "board.kicad_pro").write_text("{}", encoding="utf8")
    return GenericProjectMcpBridge(
        verified=VerifiedLocalBinding(
            device_id=DEVICE,
            project_id=PROJECT,
            session_id=SESSION,
            operations=frozenset({"mcp_bridge"}),
            session_expires_unix_ms=4000000000000,
        ),
        operator_project=OperatorProject(
            device_id=DEVICE,
            project_id=PROJECT,
            directory=tmp_path,
            filename_stem="board",
        ),
        current_authorization=authorized,
        allow_native_write=edit,
        profile="expert",
        now_ms=now,
        snapshot_root=snapshot_root or snapshots_for(tmp_path),
    )


class FakeSession:
    def __init__(self) -> None:
        self.calls = []

    async def list_tools(self) -> SimpleNamespace:
        return SimpleNamespace(
            tools=[
                Tool(
                    name="kicad_get_version",
                    description="Read version",
                    inputSchema={"type": "object", "properties": {}},
                ),
                Tool(
                    name="sch_add_symbol",
                    description="Add a symbol",
                    inputSchema={"type": "object", "properties": {"reference": {"type": "string"}}},
                ),
                Tool(
                    name="export_manufacturing_package",
                    description="Manufacturing",
                    inputSchema={"type": "object", "properties": {}},
                ),
                Tool(
                    name="variant_export_manufacturing_package",
                    description="Hidden manufacturing export",
                    inputSchema={"type": "object", "properties": {}},
                ),
                Tool(
                    name="kicad_set_project",
                    description="Switch project",
                    inputSchema={"type": "object", "properties": {}},
                ),
                Tool(
                    name="unexpected_external_tool",
                    description="Unregistered",
                    inputSchema={"type": "object", "properties": {}},
                ),
            ]
        )

    async def call_tool(self, name, arguments) -> SimpleNamespace:
        self.calls.append((name, arguments))
        return SimpleNamespace(
            model_dump=lambda **_: {"content": [{"type": "text", "text": "ok"}], "isError": False}
        )


@pytest.mark.asyncio
async def test_catalog_reuses_registered_local_tools_and_excludes_manufacturing(tmp_path) -> None:
    session = FakeSession()
    local = bridge(tmp_path, edit=True)
    catalog = await local.list_tools(session, project_id=PROJECT, session_id=SESSION)
    assert [t["name"] for t in catalog] == ["kicad_get_version", "sch_add_symbol"]
    assert catalog[1]["inputSchema"]["properties"]["reference"]["type"] == "string"
    assert catalog[0]["accessMode"] == "readonly"
    assert catalog[1]["accessMode"] == "write"


@pytest.mark.asyncio
async def test_project_session_and_revocation_fail_closed(tmp_path) -> None:
    local = bridge(tmp_path)
    session = FakeSession()
    with pytest.raises(GenericMcpDeniedError):
        await local.list_tools(
            session, project_id="99999999-9999-4999-8999-999999999999", session_id=SESSION
        )
    revoked = bridge(tmp_path, authorized=lambda: False)
    with pytest.raises(GenericMcpDeniedError):
        await revoked.list_tools(session, project_id=PROJECT, session_id=SESSION)


@pytest.mark.asyncio
async def test_read_tool_works_and_write_requires_owner_proof(tmp_path) -> None:
    session = FakeSession()
    local = bridge(tmp_path, edit=True)
    result = await local.call_tool(
        session,
        project_id=PROJECT,
        session_id=SESSION,
        name="kicad_get_version",
        arguments={},
        write_approved=False,
    )
    assert result["content"][0]["text"] == "ok"
    with pytest.raises(GenericMcpDeniedError):
        await local.call_tool(
            session,
            project_id=PROJECT,
            session_id=SESSION,
            name="sch_add_symbol",
            arguments={"reference": "R1"},
            write_approved=False,
        )
    with pytest.raises(GenericMcpDeniedError):
        await local.call_tool(
            session,
            project_id=PROJECT,
            session_id=SESSION,
            name="export_manufacturing_package",
            arguments={},
            write_approved=True,
        )
    with pytest.raises(GenericMcpDeniedError):
        await local.call_tool(
            session,
            project_id=PROJECT,
            session_id=SESSION,
            name="kicad_set_project",
            arguments={"path": "../other"},
            write_approved=True,
        )
    with pytest.raises(GenericMcpDeniedError):
        await local.call_tool(
            session,
            project_id=PROJECT,
            session_id=SESSION,
            name="variant_export_manufacturing_package",
            arguments={},
            write_approved=True,
        )
    assert session.calls == [("kicad_get_version", {})]


@pytest.mark.asyncio
async def test_valid_approved_write_uses_original_name_and_arguments(tmp_path) -> None:
    session = FakeSession()
    local = bridge(tmp_path, edit=True)
    result = await local.call_tool(
        session,
        project_id=PROJECT,
        session_id=SESSION,
        name="sch_add_symbol",
        arguments={"reference": "R2"},
        write_approved=True,
        not_after_unix_ms=4_000_000_000_000,
    )
    assert result["isError"] is False
    assert session.calls == [("sch_add_symbol", {"reference": "R2"})]

    with pytest.raises(GenericMcpDeniedError, match="deadline_expired"):
        await local.call_tool(
            session,
            project_id=PROJECT,
            session_id=SESSION,
            name="sch_add_symbol",
            arguments={"reference": "R3"},
            write_approved=True,
            not_after_unix_ms=3_000_000_000_000,
        )
    assert session.calls == [("sch_add_symbol", {"reference": "R2"})]


def test_project_worker_can_choose_existing_expert_write_profile(tmp_path) -> None:
    from kicad_mcp.project.stdio_worker import project_worker_parameters

    options = project_worker_parameters(tmp_path, profile="expert", operating_mode="write")
    assert options.env["KICAD_MCP_PROFILE"] == "expert"
    assert options.env["KICAD_MCP_OPERATING_MODE"] == "write"
    assert options.env["KICAD_MCP_PROJECT_DIR"] == str(tmp_path.resolve())
    with pytest.raises(ValueError):
        project_worker_parameters(tmp_path, profile="unknown", operating_mode="experimental")


@pytest.mark.asyncio
async def test_explicit_paths_outside_owner_project_are_rejected(tmp_path) -> None:
    session = FakeSession()
    local = bridge(tmp_path, edit=True)
    with pytest.raises(GenericMcpDeniedError):
        await local.call_tool(
            session,
            project_id=PROJECT,
            session_id=SESSION,
            name="sch_add_symbol",
            arguments={"reference": "R3", "path": "C:\\Users\\secret\\other.kicad_sch"},
            write_approved=True,
        )
    with pytest.raises(GenericMcpDeniedError):
        await local.call_tool(
            session,
            project_id=PROJECT,
            session_id=SESSION,
            name="sch_add_symbol",
            arguments={"reference": "R3", "output": "../another/board.kicad_pcb"},
            write_approved=True,
        )


@pytest.mark.asyncio
async def test_private_windows_paths_redacted_from_generic_result(tmp_path) -> None:
    local = bridge(tmp_path)

    class PathSession(FakeSession):
        async def call_tool(self, name, arguments) -> SimpleNamespace:
            return SimpleNamespace(
                model_dump=lambda **_: {
                    "content": [
                        {"type": "text", "text": "C:\\Users\\Admin\\Secret\\board.kicad_pcb"}
                    ],
                    "structuredContent": {"path": str(tmp_path / "board.kicad_pcb")},
                }
            )

    value = await local.call_tool(
        PathSession(),
        project_id=PROJECT,
        session_id=SESSION,
        name="kicad_get_version",
        arguments={},
        write_approved=False,
    )
    assert "C:\\Users" not in str(value)
    assert str(tmp_path) not in str(value)
    assert "[local-path]" in str(value)


@pytest.mark.asyncio
async def test_reviewed_cloud_pilot_matches_expert_write_worker_schemas(tmp_path) -> None:
    root = Path(__file__).resolve().parents[2]
    generator = runpy.run_path(str(root / "scripts" / "build_cloud_direct_tools.py"))
    source = json.loads(
        (root / "integrations" / "common" / "capability-catalog.json").read_text(encoding="utf-8")
    )
    pilot = generator["build"](source)

    # Match the project worker's expert/write policy, while disabling live IPC
    # filtering so the registered schemas can be compared without a KiCad GUI.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        server = build_server("expert")
    server.operating_mode = OperatingMode.WRITE
    server.allow_experimental_tools = False
    server.filter_runtime_tools = False
    runtime_tools = {tool.name: tool for tool in server.list_tools_sync()}

    class RuntimeSession:
        async def list_tools(self):
            return SimpleNamespace(
                tools=[
                    Tool(
                        name=tool.name,
                        description=tool.description or "",
                        inputSchema=tool.input_schema or {},
                    )
                    for tool in runtime_tools.values()
                ]
            )

    local = bridge(tmp_path, edit=True)
    visible = await local.list_tools(RuntimeSession(), project_id=PROJECT, session_id=SESSION)
    visible_by_name = {item["name"]: item for item in visible}

    def canonical(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    for expected in pilot:
        name = expected["name"]
        assert name in runtime_tools, f"{name} is not registered in the expert/write worker"
        assert name in visible_by_name, f"{name} is filtered by the local Cloud bridge"
        exposed = visible_by_name[name]
        # Cloud words the parameters for people; what each accepts stays the same.
        for schema in (runtime_tools[name].input_schema, exposed["inputSchema"]):
            for key, value in expected["inputSchema"]["properties"].items():
                accepted = {k: v for k, v in value.items() if k not in {"description", "default"}}
                local_value = {k: v for k, v in schema["properties"][key].items() if k != "default"}
                assert canonical(accepted) == canonical(local_value), f"{name}.{key}"
        assert exposed["accessMode"] == expected["accessMode"]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, True),
        ({"success": False, "outcome": "dropped", "reason": "edit_group_rolled_back"}, True),
        (
            {
                "success": False,
                "outcome": "not_started",
                "reason": "selected_board_required",
                "mutation_count": 0,
            },
            True,
        ),
        (
            {
                "success": False,
                "outcome": "not_started",
                "reason": "native_transaction_unavailable",
                "mutation_count": 0,
            },
            True,
        ),
        ({"success": False, "outcome": "not_started", "reason": "unverified"}, False),
        ({"success": None}, False),
        ({"success": True, "mutation_count": 0}, False),
        ({"mutation_count": True}, False),
        ({"mutation_count": 2}, False),
        ({"recovery_required": True}, False),
        ({"saved_to_disk": True}, False),
        ({"outcome": "dropped"}, False),
    ],
)
def test_group_terminal_requires_verified_outcome_and_receipts(changes, expected) -> None:
    from kicad_mcp.cloud_generic_mcp_bridge import _verified_group_terminal

    result = {
        "success": True,
        "outcome": "committed",
        "reason": "verified",
        "mutation_count": 1,
        "saved_to_disk": False,
        "recovery_required": False,
    }
    result.update(changes)
    assert (
        _verified_group_terminal(
            {"structuredContent": result, "isError": False}, count=1, disposition="commit"
        )
        is expected
    )
    assert not _verified_group_terminal(
        {"structuredContent": result, "isError": True}, count=1, disposition="commit"
    )
    assert not _verified_group_terminal({}, count=1, disposition="commit")


def test_typed_group_rejects_missing_or_invalid_operation_before_marker() -> None:
    from kicad_mcp.cloud_generic_mcp_bridge import _safe_arguments, _validated_group_count

    for args in ({}, {"operations": [{"tool_name": "pcb_move_footprint"}]}):
        with pytest.raises(GenericMcpDeniedError, match="invalid_native_edit_group"):
            _validated_group_count(args)
    for args in (
        {"operations": ["invalid"]},
        {"operations": [{"tool_name": "pcb_move_footprint"}], "disposition": "invalid"},
    ):
        assert not _safe_arguments(args, tool_name="pcb_apply_edit_group")


class WritingSession(FakeSession):
    def __init__(self, target, *, fail=False, land=True) -> None:
        super().__init__()
        self.target, self.fail, self.land = target, fail, land

    async def call_tool(self, name, arguments=None, **_: object) -> object:
        self.calls.append((name, arguments))
        if self.land:
            self.target.write_text("changed", encoding="utf8")
        if self.fail:
            raise RuntimeError("tool failed")
        return SimpleNamespace(model_dump=lambda **_: {"ok": True})


def _approved_write(local, session, *, not_after=3000000005000):
    return local.call_tool(
        session,
        project_id=PROJECT,
        session_id=SESSION,
        name="sch_add_symbol",
        arguments={"reference": "R1"},
        write_approved=True,
        not_after_unix_ms=not_after,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", [False, True])
async def test_write_is_restorable_even_when_the_tool_fails(tmp_path, fail) -> None:
    local = bridge(tmp_path, edit=True)
    target = tmp_path / "board.kicad_sch"
    target.write_text("original", encoding="utf8")
    call = _approved_write(local, WritingSession(target, fail=fail))
    if fail:
        with pytest.raises(RuntimeError):
            await call
    else:
        await call
    root = snapshots_for(tmp_path)
    (entry,) = list_snapshots(root)
    assert entry.tool_name == "sch_add_symbol"
    restore_snapshot(root, entry.snapshot_id)
    assert target.read_text(encoding="utf8") == "original"


@pytest.mark.asyncio
async def test_failed_write_that_lands_late_keeps_its_backup(tmp_path) -> None:
    local = bridge(tmp_path, edit=True)
    target = tmp_path / "board.kicad_sch"
    target.write_text("original", encoding="utf8")
    with pytest.raises(RuntimeError):
        await _approved_write(local, WritingSession(target, fail=True, land=False))
    target.write_text("landed after the error", encoding="utf8")
    root = snapshots_for(tmp_path)
    (entry,) = list_snapshots(root)
    restore_snapshot(root, entry.snapshot_id, force=True)
    assert target.read_text(encoding="utf8") == "original"


@pytest.mark.asyncio
async def test_snapshot_failure_blocks_the_write(tmp_path) -> None:
    local = bridge(tmp_path, edit=True, snapshot_root=tmp_path / "inside")
    target = tmp_path / "board.kicad_sch"
    target.write_text("original", encoding="utf8")
    session = WritingSession(target)
    result = await _approved_write(local, session)
    assert result["isError"] is True
    assert result["structuredContent"]["reason"] == "backup_failed"
    assert result["structuredContent"]["backupError"] == (
        "The backup folder is inside the project folder."
    )
    assert "No edit was made" in result["content"][0]["text"]
    assert session.calls == []
    assert target.read_text(encoding="utf8") == "original"


@pytest.mark.asyncio
async def test_deadline_is_rechecked_after_the_backup(tmp_path, monkeypatch) -> None:
    from kicad_mcp import cloud_generic_mcp_bridge as module

    clock = [3000000000000]
    real_begin = module.begin_snapshot

    def slow_begin(*args: object, **kwargs: object):
        clock[0] += 60_000
        return real_begin(*args, **kwargs)

    monkeypatch.setattr(module, "begin_snapshot", slow_begin)
    local = bridge(tmp_path, edit=True, now=lambda: clock[0])
    target = tmp_path / "board.kicad_sch"
    target.write_text("original", encoding="utf8")
    session = WritingSession(target)
    with pytest.raises(GenericMcpDeniedError, match="deadline_expired"):
        await _approved_write(local, session)
    assert session.calls == []
    assert list_snapshots(snapshots_for(tmp_path)) == []


def test_extracting_an_embedded_file_is_not_remotely_available() -> None:
    assert not is_generic_cloud_tool_safe("project_extract_embedded_file")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name",
    [
        "lib_generate_footprint_ipc7351",
        "lib_generate_symbol_from_pintable",
        "project_release_readiness",
    ],
)
async def test_a_remote_write_cannot_choose_its_destination_file(tmp_path, name) -> None:
    class ToolSession(FakeSession):
        async def list_tools(self) -> SimpleNamespace:
            schema = {"type": "object", "properties": {"output_path": {"type": "string"}}}
            return SimpleNamespace(tools=[Tool(name=name, description="d", inputSchema=schema)])

    local = bridge(tmp_path, edit=True)
    session = ToolSession()
    result = await local.call_tool(
        session,
        project_id=PROJECT,
        session_id=SESSION,
        name=name,
        arguments={"output_path": "BOM-final.csv"},
        write_approved=True,
        not_after_unix_ms=3000000005000,
    )
    assert result["isError"] is True
    assert result["structuredContent"]["reason"] == "destination_not_allowed"
    assert session.calls == []


@pytest.mark.asyncio
async def test_too_many_writes_in_a_minute_are_refused_before_any_backup(tmp_path) -> None:
    clock = [3000000000000]
    target = tmp_path / "board.kicad_sch"
    target.write_text("original", encoding="utf8")
    session = WritingSession(target)

    def write():
        # A reconnect builds a new bridge; the limit must survive it.
        local = bridge(tmp_path, edit=True, now=lambda: clock[0])
        return _approved_write(local, session, not_after=clock[0] + 5000)

    for _ in range(60):
        await write()
    target.write_text("original", encoding="utf8")
    saved = len(list_snapshots(snapshots_for(tmp_path)))

    refused = await write()
    assert refused["isError"] is True
    assert refused["structuredContent"]["reason"] == "too_many_changes"
    assert "No edit was made" in refused["content"][0]["text"]
    assert target.read_text(encoding="utf8") == "original"
    assert len(session.calls) == 60
    assert len(list_snapshots(snapshots_for(tmp_path))) == saved

    clock[0] += 60_000
    await write()
    assert len(session.calls) == 61


@pytest.mark.asyncio
async def test_a_clock_set_back_does_not_lock_editing(tmp_path) -> None:
    clock = [3000000000000]
    target = tmp_path / "board.kicad_sch"
    target.write_text("original", encoding="utf8")
    session = WritingSession(target)

    def write():
        local = bridge(tmp_path, edit=True, now=lambda: clock[0])
        return _approved_write(local, session, not_after=clock[0] + 5000)

    for _ in range(60):
        await write()
    clock[0] -= 3_600_000
    await write()
    assert len(session.calls) == 61


@pytest.mark.parametrize(
    "name",
    [
        "vcs_init_git",
        "kicad_scan_directory",
        "kicad_list_recent_projects",
        "lib_set_3d_model_path",
        "lib_bulk_assign_3d_models",
        "lib_remove_3d_model",
    ],
)
def test_tools_that_reach_outside_the_selected_project_are_not_remote(name) -> None:
    assert not is_generic_cloud_tool_safe(name)


@pytest.mark.asyncio
async def test_a_read_grant_cannot_overwrite_a_project_file(tmp_path) -> None:
    class ToolSession(FakeSession):
        async def list_tools(self) -> SimpleNamespace:
            schema = {"type": "object", "properties": {"output_path": {"type": "string"}}}
            tool = Tool(name="drc_export_rules", description="d", inputSchema=schema)
            return SimpleNamespace(tools=[tool])

    local = bridge(tmp_path, edit=False)
    session = ToolSession()
    result = await local.call_tool(
        session,
        project_id=PROJECT,
        session_id=SESSION,
        name="drc_export_rules",
        arguments={"output_path": "board.kicad_pcb"},
        write_approved=False,
    )
    assert result["structuredContent"]["reason"] == "destination_not_allowed"
    assert session.calls == []


def _tool_session(name: str, *properties: str) -> FakeSession:
    class ToolSession(FakeSession):
        async def list_tools(self) -> SimpleNamespace:
            schema = {
                "type": "object",
                "properties": {key: {"type": "string"} for key in properties},
            }
            return SimpleNamespace(tools=[Tool(name=name, description="d", inputSchema=schema)])

    return ToolSession()


_LEAVES_A_FILE = [
    "export_bom",
    "export_pcb_pdf",
    "export_step",
    "pcb_export_3d_pdf",
    "pcb_export_stats",
    "variant_export_bom",
    "variant_export_schematic",
    "pcb_add_test_point",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", _LEAVES_A_FILE)
async def test_a_tool_that_leaves_a_file_needs_edit_access(tmp_path, name) -> None:
    session = _tool_session(name)
    call = {"project_id": PROJECT, "session_id": SESSION}
    read_only = bridge(tmp_path, edit=False)
    assert await read_only.list_tools(session, **call) == []
    with pytest.raises(GenericMcpDeniedError):
        await read_only.call_tool(session, **call, name=name, arguments={}, write_approved=False)

    editing = bridge(tmp_path, edit=True)
    assert [t["accessMode"] for t in await editing.list_tools(session, **call)] == ["write"]
    with pytest.raises(GenericMcpDeniedError):
        await editing.call_tool(session, **call, name=name, arguments={}, write_approved=False)
    assert session.calls == []


def test_only_tools_that_are_local_reads_or_writes_are_offered() -> None:
    assert remote_tool_mode("run_drc") is OperatingMode.READONLY
    assert remote_tool_mode("sch_add_symbol") is OperatingMode.WRITE
    assert remote_tool_mode("export_bom") is OperatingMode.WRITE
    # A stricter local rule is never relaxed to "write".
    assert remote_tool_mode("export_gerber") is tool_required_mode("export_gerber")
    assert remote_tool_mode("export_gerber") not in (OperatingMode.READONLY, OperatingMode.WRITE)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "argument"),
    [
        ("export_step", "output_path"),
        ("export_3d_render", "output_file"),
        ("sch_render_png", "output_file"),
        ("variant_export_schematic", "output_name"),
    ],
)
async def test_no_remote_caller_chooses_an_output_file(tmp_path, name, argument) -> None:
    session = _tool_session(name, argument)
    result = await bridge(tmp_path, edit=True).call_tool(
        session,
        project_id=PROJECT,
        session_id=SESSION,
        name=name,
        arguments={argument: "board.kicad_pcb"},
        write_approved=True,
        not_after_unix_ms=3000000005000,
    )
    assert result["structuredContent"]["reason"] == "destination_not_allowed"
    assert session.calls == []
