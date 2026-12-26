from __future__ import annotations

import asyncio
import json
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import anyio
import pytest
import yaml
from mcp.types import CallToolResult
from starlette.testclient import TestClient

from kicad_mcp.compatibility import MCP_LEGACY_PROTOCOL_VERSION
from kicad_mcp.config import KiCadMCPConfig, get_config, reset_config
from kicad_mcp.discovery import CliCapabilities
from kicad_mcp.server import (
    CLI_FAILURE_TOOL_NAMES,
    HEAVY_TOOL_NAMES,
    _clean_tool_error,
    _is_origin_allowed,
    build_server,
)
from scripts.check_docker_metadata import _has_digest_pinned_image
from scripts.check_github_actions_policy import has_sha_pinned_action
from tests.conftest import call_tool_text
from tests.manufacturing_approval_helpers import (
    write_manufacturing_approval as _write_manufacturing_approval,
)

EXPOSED_HOST = "0." + "0.0.0"
STRONG_TOKEN = "".join(("0123456789abcdef", "0123456789ABCDEF"))
ROTATED_STRONG_TOKEN = "".join(("fedcba9876543210", "FEDCBA9876543210"))
HTTP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


def _initialize_request() -> dict[str, object]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": MCP_LEGACY_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "compat-test", "version": "1.0.0"},
        },
    }


def _tools_list_request(request_id: int = 2) -> dict[str, object]:
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/list", "params": {}}


def test_stateful_http_config_controls_fastmcp_setting(sample_project: Path) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.stateful_http = True
    assert build_server("minimal").settings.stateless_http is False

    reset_config()
    cfg = get_config()
    cfg.stateful_http = False
    assert build_server("minimal").settings.stateless_http is True


def test_stateless_streamable_http_allows_tools_list_without_session_header(
    sample_project: Path,
) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.transport = "streamable-http"
    cfg.stateful_http = False
    server = build_server("minimal")

    with TestClient(server.streamable_http_app(), base_url="http://127.0.0.1:3334") as client:
        initialized = client.post("/mcp", headers=HTTP_HEADERS, json=_initialize_request())
        listed = client.post(
            "/mcp",
            headers={**HTTP_HEADERS, "MCP-Protocol-Version": MCP_LEGACY_PROTOCOL_VERSION},
            json=_tools_list_request(),
        )

    assert initialized.status_code == 200
    assert "mcp-session-id" not in initialized.headers
    assert listed.status_code == 200
    assert listed.json()["result"]["tools"]


def test_stateful_streamable_http_requires_session_header_after_initialize(
    sample_project: Path,
) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.transport = "streamable-http"
    cfg.stateful_http = True
    server = build_server("minimal")

    with TestClient(server.streamable_http_app(), base_url="http://127.0.0.1:3334") as client:
        initialized = client.post("/mcp", headers=HTTP_HEADERS, json=_initialize_request())
        session_id = initialized.headers.get("mcp-session-id")
        missing_session = client.post(
            "/mcp",
            headers={**HTTP_HEADERS, "MCP-Protocol-Version": MCP_LEGACY_PROTOCOL_VERSION},
            json=_tools_list_request(),
        )
        accepted_notification = client.post(
            "/mcp",
            headers={
                **HTTP_HEADERS,
                "MCP-Protocol-Version": MCP_LEGACY_PROTOCOL_VERSION,
                "Mcp-Session-Id": str(session_id),
            },
            json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        )
        listed = client.post(
            "/mcp",
            headers={
                **HTTP_HEADERS,
                "MCP-Protocol-Version": MCP_LEGACY_PROTOCOL_VERSION,
                "Mcp-Session-Id": str(session_id),
            },
            json=_tools_list_request(3),
        )

    assert initialized.status_code == 200
    assert session_id
    assert missing_session.status_code == 400
    assert missing_session.json()["error"]["message"] == (
        "Bad Request: Missing MCP-Session-Id header."
    )
    assert accepted_notification.status_code == 202
    assert listed.status_code == 200
    assert listed.json()["result"]["tools"]


@pytest.mark.anyio
async def test_metrics_increment_after_tool_call(sample_project: Path) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.transport = "streamable-http"
    cfg.enable_metrics = True
    server = build_server("minimal")

    await call_tool_text(server, "kicad_get_version", {})

    response = TestClient(server.streamable_http_app()).get("/metrics")

    assert response.status_code == 200
    assert 'kicad_mcp_tool_calls_total{tool="kicad_get_version",status="ok"}' in response.text
    assert "kicad_mcp_tool_latency_p95_ms" in response.text


@pytest.mark.mcp_mode("manufacturing")
@pytest.mark.anyio
async def test_heavy_tool_calls_are_rate_limited(sample_project: Path, monkeypatch) -> None:
    _ = sample_project
    server = build_server("full")
    active = 0
    max_active = 0

    async def fake_call_tool(
        name: str,
        arguments: dict[str, Any],
        context: object | None = None,
        convert_result: bool = False,
    ) -> list[object]:
        nonlocal active, max_active
        _ = name, arguments, context, convert_result
        active += 1
        max_active = max(max_active, active)
        await anyio.sleep(0.05)
        active -= 1
        return []

    monkeypatch.setattr(server._tool_manager, "call_tool", fake_call_tool)

    await asyncio.gather(
        server.call_tool("export_gerber", {}),
        server.call_tool("export_gerber", {}),
        server.call_tool("export_gerber", {}),
    )

    assert max_active == 2


def test_release_heavy_tools_are_rate_limited() -> None:
    expected = {
        "run_drc",
        "run_erc",
        "project_quality_gate",
        "check_design_for_manufacture",
        "export_gerber",
        "export_stepz",
        "export_xao",
        "pcb_export_3d_pdf",
        "export_manufacturing_package",
        "route_export_dsn",
        "route_autoroute_freerouting",
        "route_import_ses",
    }

    assert expected.issubset(HEAVY_TOOL_NAMES)


def test_cli_failure_tools_are_structured_error_candidates() -> None:
    expected = {
        "run_drc",
        "run_erc",
        "export_gerber",
        "export_stepz",
        "export_xao",
        "get_board_stats",
        "pcb_export_3d_pdf",
    }

    assert expected.issubset(CLI_FAILURE_TOOL_NAMES)
    # route_* tools return ToolResult directly; failures are encoded in ok=False,
    # not intercepted by the string-match layer.
    assert "route_export_dsn" not in CLI_FAILURE_TOOL_NAMES
    assert "route_autoroute_freerouting" not in CLI_FAILURE_TOOL_NAMES
    assert "route_import_ses" not in CLI_FAILURE_TOOL_NAMES


def test_clean_tool_error_preserves_actionable_sdk_v2_message() -> None:
    wrapped = RuntimeError("Error executing tool pcb_route: route failed")
    assert _clean_tool_error(wrapped) == "route failed"


def test_clean_tool_error_unwraps_sdk_v2_hidden_cause() -> None:
    try:
        try:
            raise ValueError("invalid footprint")
        except ValueError as exc:
            raise RuntimeError("Error executing tool pcb_place") from exc
    except RuntimeError as wrapped:
        assert _clean_tool_error(wrapped) == "invalid footprint"


def test_audit_log_records_keys_without_sensitive_values(monkeypatch) -> None:
    from kicad_mcp import server as server_module

    cfg = get_config()
    cfg.transport = "streamable-http"
    events: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(
        server_module.logger,
        "info",
        lambda event, **kwargs: events.append((event, kwargs)),
    )

    server_module._audit_tool_call(
        tool_name="example_tool",
        arguments={"auth_token": "super-secret", "normal": "value"},
        status="ok",
        elapsed_ms=1.0,
        error_code=None,
    )

    assert events[0][1]["argument_keys"] == ["auth_token", "normal"]
    assert "super-secret" not in str(events[0])


@pytest.mark.anyio
async def test_http_tool_call_audit_log_is_emitted(sample_project: Path, monkeypatch) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.transport = "streamable-http"
    server = build_server("minimal")
    events: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(
        "kicad_mcp.server.logger.info",
        lambda event, **kwargs: events.append((event, kwargs)),
    )

    await call_tool_text(server, "kicad_get_version", {})

    audit = [item for item in events if item[0] == "tool_call_audit"]
    started = [item for item in events if item[0] == "tool_call_started"]
    finished = [item for item in events if item[0] == "tool_call_finished"]

    assert started
    assert started[0][1]["tool"] == "kicad_get_version"
    assert started[0][1]["argument_keys"] == []
    assert finished
    assert finished[0][1]["tool"] == "kicad_get_version"
    assert finished[0][1]["status"] == "ok"
    assert finished[0][1]["latency_ms"] >= 0
    assert audit
    assert audit[0][1]["tool"] == "kicad_get_version"
    assert audit[0][1]["status"] == "ok"


def test_token_rotation_requires_current_bearer_and_updates_verifier(sample_project: Path) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.transport = "streamable-http"
    cfg.auth_token = STRONG_TOKEN
    server = build_server("minimal")
    client = TestClient(server.streamable_http_app())

    unauthorized = client.post(
        "/.well-known/mcp-server/token-rotate",
        json={"new_token": "new-token"},
    )
    assert unauthorized.status_code == 401

    rotated = client.post(
        "/.well-known/mcp-server/token-rotate",
        headers={"Authorization": f"Bearer {STRONG_TOKEN}"},
        json={"new_token": ROTATED_STRONG_TOKEN},
    )

    assert rotated.status_code == 200
    assert cfg.auth_token == ROTATED_STRONG_TOKEN
    assert asyncio.run(server._token_verifier.verify_token(STRONG_TOKEN)) is None
    assert asyncio.run(server._token_verifier.verify_token(cfg.auth_token)) is not None


def test_token_rotation_rejects_weak_token(sample_project: Path) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.transport = "streamable-http"
    cfg.auth_token = STRONG_TOKEN
    server = build_server("minimal")
    client = TestClient(server.streamable_http_app())

    response = client.post(
        "/.well-known/mcp-server/token-rotate",
        headers={"Authorization": f"Bearer {STRONG_TOKEN}"},
        json={"new_token": "short-token"},
    )

    assert response.status_code == 400
    assert cfg.auth_token == STRONG_TOKEN


def test_non_loopback_http_requires_auth_token(sample_project: Path) -> None:
    _ = sample_project
    cfg = get_config()
    try:
        cfg.transport = "streamable-http"
        cfg.host = EXPOSED_HOST
        cfg.auth_token = None

        with pytest.raises(ValueError, match="requires auth_token"):
            build_server("minimal")
    finally:
        reset_config()


def test_non_loopback_http_accepts_strong_token_behind_https_boundary(
    sample_project: Path,
) -> None:
    _ = sample_project
    cfg = get_config()
    try:
        cfg.transport = "streamable-http"
        cfg.host = EXPOSED_HOST
        cfg.auth_token = STRONG_TOKEN
        cfg.http_boundary = "tls-proxy"
        cfg.public_base_url = "https://mcp.example.test"

        assert build_server("minimal").settings.host == EXPOSED_HOST
    finally:
        reset_config()


def test_exposed_metrics_require_authentication(sample_project: Path) -> None:
    _ = sample_project
    cfg = get_config()
    try:
        cfg.transport = "streamable-http"
        cfg.host = EXPOSED_HOST
        cfg.auth_token = STRONG_TOKEN
        cfg.http_boundary = "tls-proxy"
        cfg.public_base_url = "https://mcp.example.test"
        cfg.enable_metrics = True
        server = build_server("minimal")
        client = TestClient(server.streamable_http_app())

        unauthorized = client.get("/metrics")
        authorized = client.get("/metrics", headers={"Authorization": f"Bearer {STRONG_TOKEN}"})

        assert unauthorized.status_code == 401
        assert authorized.status_code == 200
    finally:
        reset_config()


def test_http_mcp_endpoint_requires_bearer_token(sample_project: Path) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.transport = "streamable-http"
    cfg.auth_token = "required-token"  # noqa: S105 - test fixture
    server = build_server("minimal")
    client = TestClient(server.streamable_http_app())

    missing_token = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    invalid_token = client.post(
        "/mcp",
        headers={"Accept": "application/json", "Authorization": "Bearer invalid-token"},
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )

    assert missing_token.status_code == 401
    assert missing_token.json()["error"] == "invalid_token"
    assert invalid_token.status_code == 401
    assert invalid_token.json()["error"] == "invalid_token"


def test_token_rotation_rejects_non_string_token(sample_project: Path) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.transport = "streamable-http"
    cfg.auth_token = STRONG_TOKEN
    server = build_server("minimal")
    client = TestClient(server.streamable_http_app())

    response = client.post(
        "/.well-known/mcp-server/token-rotate",
        headers={"Authorization": f"Bearer {STRONG_TOKEN}"},
        json={"new_token": 123},
    )

    assert response.status_code == 400
    assert cfg.auth_token == STRONG_TOKEN


@pytest.mark.mcp_mode("manufacturing")
@pytest.mark.anyio
async def test_tool_exception_returns_structured_error() -> None:
    server = build_server("full")

    result = await server.call_tool("export_gerber", {})

    assert isinstance(result, CallToolResult)
    assert result.is_error is True
    assert result.structured_content is None
    assert len(result.content) == 1
    text = result.content[0].text
    assert "CONFIGURATION_ERROR" in text
    assert "No PCB file" in text
    assert "Hint:" in text


@pytest.mark.mcp_mode("manufacturing")
@pytest.mark.anyio
async def test_cli_nonzero_result_returns_structured_error(
    sample_project: Path,
    monkeypatch,
) -> None:
    class Result:
        returncode = 2
        stdout = ""
        stderr = "fatal export failed: private-board-reference"

    monkeypatch.setattr(
        "kicad_mcp.tools.export.get_cli_capabilities",
        lambda _cli: CliCapabilities(
            version="KiCad 10.0.1",
            gerber_command="gerber",
            drill_command="drill",
            position_command="pos",
            supports_ipc2581=True,
        ),
    )
    monkeypatch.setattr("kicad_mcp.tools.export.subprocess.run", lambda *_args, **_kwargs: Result())

    get_config().transport = "streamable-http"
    server = build_server("full")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    events: list[tuple[str, dict[str, object]]] = []
    for level in ("info", "warning", "error"):
        monkeypatch.setattr(
            f"kicad_mcp.server.logger.{level}",
            lambda event, **kwargs: events.append((event, kwargs)),
        )
    result = await server.call_tool("export_gerber", {})

    assert isinstance(result, CallToolResult)
    assert result.is_error is True
    assert result.structured_content is None
    assert len(result.content) == 1
    text = result.content[0].text
    assert "CLI_COMMAND_FAILED" in text
    assert "Gerber export failed" in text
    audit = [data for event, data in events if event == "tool_call_audit"][-1]
    assert audit["status"] == "error"
    assert audit["error_code"] == "CLI_COMMAND_FAILED"
    assert "private-board-reference" not in str(events)


def test_tool_failure_message_detects_could_not_and_failed_to_prefixes() -> None:
    """The generic fallback used to miss two common failure phrasings.

    Dozens of tool implementations report a failed operation as "Could not
    <verb> ...: <reason>" or "Failed to <verb> ...: <reason>" (as opposed to
    the "<subject> failed: <reason>" shape the heuristic already recognized).
    Neither prefix matched, so those results were returned as ordinary
    (non-error) CallToolResults.
    """
    from kicad_mcp.server import _tool_failure_message

    assert (
        _tool_failure_message("sch_instantiate_template", "Could not parse template 'x': bad")
        == "Could not parse template 'x': bad"
    )
    assert (
        _tool_failure_message("pcb_get_origin", "Failed to get origin: connection refused")
        == "Failed to get origin: connection refused"
    )
    # Case-insensitive, and only the first line needs to match.
    assert _tool_failure_message("t", "could not read the file: oops") is not None
    assert _tool_failure_message("t", "Could not write the file: oops\nDetails: ...") is not None


def test_tool_failure_message_does_not_flag_intentional_non_error_text() -> None:
    """Messages that report a successful (or intentionally no-op) outcome
    using similar vocabulary must not be reclassified as failures."""
    from kicad_mcp.server import _tool_failure_message

    assert (
        _tool_failure_message("t", "Sheet is already 'A3' (420 x 297 mm). No change made.") is None
    )
    assert (
        _tool_failure_message(
            "t",
            "Zone refill skipped — KiCad is not running. "
            "Open the PCB in KiCad and run Edit > Fill All Zones (B) manually.",
        )
        is None
    )
    assert (
        _tool_failure_message(
            "t", "The schematic was updated. Reload it manually in KiCad if needed."
        )
        is None
    )
    assert _tool_failure_message("t", "No subcircuit templates are available.") is None
    assert (
        _tool_failure_message(
            "t",
            "auto-placement completed but live postcondition verification could not complete.",
        )
        is None
    )


def test_tool_failure_message_detects_missing_dependency_and_manufacturing_evidence() -> None:
    """A handful of genuine top-level tool failures used other unrecognized shapes:

    a missing-dependency message with no "failed"/"could not" wording, a
    subprocess-timeout message, and the ``export_manufacturing_package``
    approval-evidence rejections (``_load_approval_evidence`` /
    ``_verify_approved_project_files`` / ``_current_approved_project_files``).
    None of these matched any existing prefix, so they reached the caller as
    an ordinary (non-error) result.
    """
    from kicad_mcp.server import _tool_failure_message

    assert (
        _tool_failure_message(
            "sch_list_subcircuit_templates",
            "Template tools require PyYAML. Install it to inspect bundled templates.",
        )
        is not None
    )
    assert (
        _tool_failure_message("pcb_panelize", "KiKit panelization timed out after 120 seconds.")
        is not None
    )
    assert (
        _tool_failure_message(
            "export_manufacturing_package",
            "Manufacturing evidence path is invalid: outside project\n"
            "- Run project_signoff_report() before final release export.",
        )
        is not None
    )
    assert (
        _tool_failure_message(
            "export_manufacturing_package",
            "Manufacturing reference approval requires bound project state evidence.",
        )
        is not None
    )


@pytest.mark.anyio
async def test_template_parse_failure_is_reported_as_tool_error(monkeypatch) -> None:
    """sch_instantiate_template's ``except Exception`` branch returns
    "Could not parse template ...: ..." without raising. Before widening the
    server's generic failure heuristic, this reached the caller as an
    ordinary (non-error) result."""
    import yaml

    def _raise_safe_load(_stream: object) -> object:
        raise yaml.YAMLError("mapping values are not allowed here")

    monkeypatch.setattr(yaml, "safe_load", _raise_safe_load)
    get_config().operating_mode = "write"

    server = build_server("full")
    result = await server.call_tool(
        "sch_instantiate_template", {"template_name": "CAN_transceiver"}
    )

    assert isinstance(result, CallToolResult)
    assert result.is_error is True
    text = result.content[0].text
    assert "Could not parse template 'CAN_transceiver'" in text
    assert "Hint:" in text


@pytest.mark.mcp_mode("manufacturing")
@pytest.mark.anyio
async def test_export_gerber_sends_progress_notifications(
    sample_project: Path,
    monkeypatch,
) -> None:
    progress_events: list[tuple[float, float, str]] = []

    async def fake_report_progress(
        _ctx: object,
        progress: float,
        total: float,
        message: str,
    ) -> None:
        progress_events.append((progress, total, message))

    def fake_run_cli_variants(variants: list[list[str]]) -> tuple[int, str, str]:
        command = variants[0]
        output_index = command.index("--output") + 1
        output_path = Path(command[output_index])
        output_path.mkdir(parents=True, exist_ok=True)
        (output_path / "board-F_Cu.gbr").write_text("gerber\n", encoding="utf-8")
        return 0, "", ""

    monkeypatch.setattr("kicad_mcp.tools.export._report_progress", fake_report_progress)
    monkeypatch.setattr("kicad_mcp.tools.export._run_cli_variants", fake_run_cli_variants)
    monkeypatch.setattr(
        "kicad_mcp.tools.export.get_cli_capabilities",
        lambda _cli: CliCapabilities(
            version="KiCad 10.0.1",
            gerber_command="gerber",
            drill_command="drill",
            position_command="pos",
            supports_ipc2581=True,
        ),
    )

    server = build_server("full")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    result = await call_tool_text(server, "export_gerber", {})

    assert "Gerber export completed" in result
    assert progress_events[0][0:2] == (5, 100)
    assert progress_events[-1][0:2] == (100, 100)


@pytest.mark.anyio
@pytest.mark.mcp_mode("manufacturing")
async def test_manufacturing_gate_block_returns_structured_validation_error(
    sample_project: Path,
    monkeypatch,
) -> None:
    from kicad_mcp.tools.validation import GateOutcome

    monkeypatch.setattr(
        "kicad_mcp.tools.validation._evaluate_project_gate",
        lambda **_kwargs: [
            GateOutcome(name="DRC", status="FAIL", summary="DRC failed", details=["clearance"])
        ],
    )

    server = build_server("full")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    result = await server.call_tool("export_manufacturing_package", {})

    assert isinstance(result, CallToolResult)
    assert result.is_error is True
    assert result.structured_content is None
    assert len(result.content) == 1
    text = result.content[0].text
    assert "VALIDATION_FAILED" in text


def test_run_cli_retries_transient_timeout(fake_cli: Path, monkeypatch) -> None:
    from kicad_mcp.tools import export

    attempts = 0

    def fake_run(*_args: object, **_kwargs: object):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise subprocess.TimeoutExpired(cmd="kicad-cli", timeout=0.1)

        class Result:
            returncode = 0
            stdout = "ok"
            stderr = ""

        return Result()

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    monkeypatch.setattr(export.time, "sleep", lambda _seconds: None)

    code, stdout, stderr = export._run_cli("pcb", "export", "gerber")

    assert (code, stdout, stderr) == (0, "ok", "")
    assert attempts == 3


def test_run_cli_does_not_retry_non_transient_exit(fake_cli: Path, monkeypatch) -> None:
    from kicad_mcp.tools import export

    attempts = 0

    def fake_run(*_args: object, **_kwargs: object):
        nonlocal attempts
        attempts += 1

        class Result:
            returncode = 2
            stdout = ""
            stderr = "syntax error"

        return Result()

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    monkeypatch.setattr(export.time, "sleep", lambda _seconds: None)

    code, stdout, stderr = export._run_cli("pcb", "export", "gerber")

    assert (code, stdout, stderr) == (2, "", "syntax error")
    assert attempts == 1


def test_pdn_mesh_reports_ac_impedance_violations() -> None:
    from kicad_mcp.utils.pdn_mesh import PdnDecouplingCap, PdnLoad, PdnMesh

    result = PdnMesh().solve(
        net_name="+3V3",
        source_ref="U_REG",
        loads=[PdnLoad(ref="U1", current_a=0.2, distance_mm=50.0)],
        trace_width_mm=0.25,
        copper_weight_oz=1.0,
        nominal_voltage_v=3.3,
        frequency_points_hz=[1_000_000.0, 100_000_000.0],
        decoupling_caps=[
            PdnDecouplingCap(ref="C1", capacitance_f=100e-9, esr_ohm=0.02, esl_h=1e-9)
        ],
        target_impedance_ohm=0.05,
    )

    assert result.impedance_ohm
    assert result.max_impedance_ohm > 0.0
    assert result.impedance_violations


HAS_VSCODE_EXTENSION = (Path(__file__).resolve().parents[2] / "apps" / "vscode-extension").is_dir()
_workflow_cache: dict[str, str | None] = {}


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _workflow(name: str) -> str:
    if name not in _workflow_cache:
        path = _repo_root() / ".github" / "workflows" / name
        _workflow_cache[name] = path.read_text(encoding="utf-8") if path.exists() else None
    result = _workflow_cache[name]
    if result is None:
        raise FileNotFoundError(str(_repo_root() / ".github" / "workflows" / name))
    return result


def test_release_and_publish_workflows_are_monorepo_ready() -> None:
    if not HAS_VSCODE_EXTENSION:
        pytest.skip("Standalone repo: monorepo workflows not present")
    release_please = _workflow("release-please.yml")
    publish_python = _workflow("publish-python.yml")
    publish_npm = _workflow("publish-npm.yml")
    publish_extension = _workflow("publish-extension.yml")
    publish_mcp = _workflow("publish-mcp-registry.yml")

    assert has_sha_pinned_action(release_please, "googleapis/release-please-action")
    assert "config-file: release-please-config.json" in release_please
    assert "manifest-file: .release-please-manifest.json" in release_please
    assert "set -euo pipefail" in release_please
    assert 'branch_output="$(gh pr list \\' in release_please
    assert 'startswith("release-please--branches--main")' in release_please
    assert "mapfile -t branches < <(gh pr list" not in release_please
    assert "for branch in" in release_please
    assert "HEAD:${branch}" in release_please
    assert "--head release-please--branches--main" not in release_please

    assert "id-token: write" in publish_python
    assert has_sha_pinned_action(publish_python, "pypa/gh-action-pypi-publish")
    assert "PYPI_TOKEN" not in publish_python
    assert "TEST_PYPI_TOKEN" not in publish_python

    assert "id-token: write" in publish_npm
    assert (
        'npm publish "${{ steps.npm-evidence.outputs.tarball }}" --access public --provenance'
        in publish_npm
    )
    assert "NPM_TOKEN" not in publish_npm

    assert "VSCE_PAT" in publish_extension
    assert "OVSX_PAT" in publish_extension
    assert ("dev." + "azure.com") not in publish_extension
    assert ("visual" + "studio.com") not in publish_extension

    assert "mcp-publisher login github-oidc" in publish_mcp
    assert "MCP_PUBLISHER_VERSION: v1.7.9" in publish_mcp
    assert "releases/latest" not in publish_mcp
    assert "pull_request:" in publish_mcp
    assert "apps/kicad-mcp-pro/**" in publish_mcp
    assert "./**" in publish_mcp
    assert "corepack pnpm run publish:mcp:dry-run" in publish_mcp
    assert "if: github.event_name == 'release' ||" in publish_mcp


def test_security_and_publish_workflows_emit_supply_chain_evidence() -> None:
    if not HAS_VSCODE_EXTENSION:
        pytest.skip("Standalone repo: security/extension workflows not present")
    security = _workflow("security.yml")
    publish_python = _workflow("publish-python.yml")
    publish_extension = _workflow("publish-extension.yml")

    assert has_sha_pinned_action(security, "actions/dependency-review-action")
    assert "fail-on-severity: high" in security
    assert "show-patched-versions: true" in security

    assert "corepack pnpm --filter kicadstudiokit run release:assets" in publish_extension
    assert "release-assets/vscode-extension/SHA256SUMS.txt" in publish_extension
    assert "apps/vscode-extension/sbom.cdx.json" in publish_extension
    assert "subject-checksums: release-assets/vscode-extension/SHA256SUMS.txt" in publish_extension

    assert "Generate Python release evidence" in publish_python
    assert "release-evidence/SHA256SUMS.txt" in publish_python
    assert "dist/SHA256SUMS.txt" not in publish_python
    assert "subject-checksums: release-evidence/SHA256SUMS.txt" in publish_python
    assert "\n          path: dist/*\n" not in publish_python
    assert "dist/*.whl" in publish_python
    assert "dist/*.tar.gz" in publish_python

    for workflow in (publish_python, publish_extension):
        assert "attestations: write" in workflow
        assert "artifact-metadata: write" in workflow
        assert "actions/attest@" in workflow


def test_mcpb_release_workflow_attaches_attested_versioned_bundle() -> None:
    workflow = _workflow("publish-mcpb.yml")
    package = json.loads((_repo_root() / "package.json").read_text(encoding="utf-8"))
    policy = json.loads(
        (_repo_root() / ".github" / "actions-policy.json").read_text(encoding="utf-8")
    )

    assert "release:" in workflow
    assert "types: [published]" in workflow
    assert "workflow_dispatch:" in workflow
    assert "mcp-server-v" in workflow
    assert "@anthropic-ai/mcpb@2.1.2" in workflow
    assert "validate packaging/mcpb/manifest.json" in workflow
    assert "kicad-mcp-pro-${version}.mcpb" in workflow
    assert "SHA256SUMS.txt" in workflow
    assert "kicad-mcp-pro-mcpb-release-evidence.json" in workflow
    assert 'SOURCE_COMMIT="$(git rev-parse HEAD)"' in workflow
    assert '"sourceCommit": os.environ["SOURCE_COMMIT"]' in workflow
    assert '"sourceCommit": os.environ["GITHUB_SHA"]' not in workflow
    assert has_sha_pinned_action(workflow, "actions/attest")
    assert "subject-checksums: release-assets/mcpb/kicad-mcp-pro-mcpb-SHA256SUMS.txt" in workflow
    assert "scripts.attach_published_release_assets" in workflow
    assert "--execute release-assets/mcpb/*" in workflow
    assert 'gh release upload "$release_tag"' not in workflow
    assert "attestations: write" in workflow
    assert "artifact-metadata: write" in workflow
    assert "contents: write" in workflow
    assert "id-token: write" in workflow

    assert package["scripts"]["mcpb:validate"].startswith("npx -y @anthropic-ai/mcpb@2.1.2 ")
    assert package["scripts"]["mcpb:pack"].startswith("npx -y @anthropic-ai/mcpb@2.1.2 ")
    assert policy["workflow_write_permissions"]["publish-mcpb.yml"]["publish"] == [
        "artifact-metadata",
        "attestations",
        "contents",
        "id-token",
    ]


def test_docker_metadata_contains_mcp_oci_label_and_release_image_contract() -> None:
    root = Path(__file__).resolve().parents[2]
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    if not (root / ".github" / "workflows" / "publish-mcp-registry.yml").exists():
        pytest.skip("Standalone repo: publish workflows not present")
    registry_workflow = _workflow("publish-mcp-registry.yml")
    container_workflow = _workflow("publish-mcp-container.yml")
    uv_toml = (root / "uv.toml").read_text(encoding="utf-8")
    docker_install = (root / "docs" / "install" / "docker.md").read_text(encoding="utf-8")
    publishing = (root / "docs" / "publishing.md").read_text(encoding="utf-8")
    deployment = (root / "docs" / "deployment" / "docker.md").read_text(encoding="utf-8")
    uv_version = tomllib.loads(uv_toml).get("required-version")
    assert uv_version

    assert 'io.modelcontextprotocol.server.name="io.github.oaslananka/kicad-mcp-pro"' in dockerfile
    assert (
        'org.opencontainers.image.source="https://github.com/oaslananka/kicad-mcp-pro"'
        in dockerfile
    )
    assert "ARG KICAD_MCP_VERSION" in dockerfile
    assert "ARG VCS_REF" in dockerfile
    assert "@sha256:" in dockerfile
    assert "EXPOSE 3334" in dockerfile
    assert 'CMD ["--transport", "streamable-http"]' in dockerfile
    assert "ghcr.io/astral-sh/uv:${UV_VERSION}@sha256:" in dockerfile
    assert "COPY --from=uv-bin /uv /usr/local/bin/uv" in dockerfile
    assert "uv pip install --system --no-cache --require-hashes" in dockerfile

    assert "pip install --no-cache-dir uv" not in dockerfile
    assert f"UV_VERSION={uv_version}" in dockerfile
    alpine_images = re.findall(
        r"^FROM python:(3\.14\.\d+)-alpine3\.23@sha256:([0-9a-f]{64}) "
        r"AS (builder|runtime)$",
        dockerfile,
        flags=re.MULTILINE,
    )
    assert len(alpine_images) == 2
    assert {stage for _, _, stage in alpine_images} == {"builder", "runtime"}
    assert len({(version, digest) for version, digest, _ in alpine_images}) == 1
    # Both KiCad 10 stages must use the same immutable, digest-pinned Python image.
    # Deliberately avoid hard-coding the patch version: Dependabot should be able
    # to update it without breaking an otherwise valid release contract.
    kicad10_images = re.findall(
        r"^FROM python:(3\.14\.\d+)-slim@sha256:([0-9a-f]{64}) "
        r"AS (builder-kicad10|runtime-kicad10)$",
        dockerfile,
        flags=re.MULTILINE,
    )
    assert len(kicad10_images) == 2
    assert {stage for _, _, stage in kicad10_images} == {"builder-kicad10", "runtime-kicad10"}
    assert len({(version, digest) for version, digest, _ in kicad10_images}) == 1
    assert "KICAD_MCP_HOST=0.0.0.0" in dockerfile
    assert "ARG KICAD_CLI_APK_PACKAGE" in dockerfile
    assert "apk upgrade --no-cache" in dockerfile
    assert 'apk add --no-cache "${KICAD_CLI_APK_PACKAGE}"' in dockerfile
    assert "addgroup -S kicadmcp" in dockerfile
    assert "adduser -S -G kicadmcp" in dockerfile
    assert "ARG DEBIAN_FRONTEND=noninteractive" in dockerfile
    assert "KICAD_MCP_HOST=127.0.0.1" in dockerfile
    assert _has_digest_pinned_image(compose, "ghcr.io/freerouting/freerouting")
    assert ":latest" not in compose
    assert "type=raw,value=latest" not in registry_workflow
    assert "ghcr.io/oaslananka/kicad-mcp-pro/kicad-mcp-pro" not in docker_install
    assert "ghcr.io/oaslananka/kicad-mcp-pro/kicad-mcp-pro" not in publishing
    assert "ghcr.io/oaslananka/kicad-mcp-pro/kicad-mcp-pro" not in deployment

    assert "ghcr.io/oaslananka/kicad-mcp-pro" in container_workflow
    assert "linux/amd64,linux/arm64" in container_workflow
    assert "outputs: type=cacheonly" in container_workflow
    assert "mcp-server-v" in container_workflow
    assert "ghcr.io/oaslananka/kicad-mcp-pro:latest" in container_workflow
    assert "packages: write" in container_workflow
    assert "id-token: write" in container_workflow
    assert has_sha_pinned_action(container_workflow, "docker/setup-qemu-action")
    assert re.search(r"tonistiigi/binfmt:qemu-v[\d.]+@sha256:", container_workflow)
    assert has_sha_pinned_action(container_workflow, "docker/setup-buildx-action")
    assert re.search(r"moby/buildkit:v[\d.]+@sha256:", container_workflow)
    assert has_sha_pinned_action(container_workflow, "docker/login-action")
    assert has_sha_pinned_action(container_workflow, "docker/metadata-action")
    assert has_sha_pinned_action(container_workflow, "docker/build-push-action")
    assert has_sha_pinned_action(container_workflow, "sigstore/cosign-installer")
    assert re.search(r"cosign-release: v\d+\.\d+\.\d+", container_workflow)
    assert has_sha_pinned_action(container_workflow, "aquasecurity/trivy-action")
    assert re.search(r"version: v\d+\.\d+\.\d+", container_workflow)
    assert "sbom: true" in container_workflow
    assert "provenance: mode=max" in container_workflow
    assert "cosign sign --yes" in container_workflow


def test_scorecard_workflow_uses_pinned_actions_without_artifact_storage() -> None:
    if not (_repo_root() / ".github" / "workflows" / "scorecard.yml").exists():
        pytest.skip("Standalone repo: scorecard.yml not present")
    workflow = _workflow("scorecard.yml")

    assert "security-events: write" in workflow
    assert "checks: read" in workflow
    assert "pull-requests: read" in workflow
    assert "statuses: read" in workflow
    assert has_sha_pinned_action(workflow, "ossf/scorecard-action")
    assert "results_format: sarif" in workflow
    assert has_sha_pinned_action(workflow, "actions/upload-artifact")


def test_scorecard_ci_tests_false_positive_has_auditable_evidence() -> None:
    repo = _repo_root()
    evidence_path = (
        repo / "docs" / "evidence" / "scorecard-ci-tests-rest-verification-2026-07-21.json"
    )
    assert evidence_path.exists(), "Scorecard CI-Tests exception requires checked-in REST evidence"

    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    entries = evidence["pull_requests"]
    successful_counts = [entry["successful_github_actions_check_count"] for entry in entries]

    assert evidence["scorecard"]["version"] == "v5.0.0"
    assert evidence["scorecard"]["reported_tested_pull_requests"] == 0
    assert evidence["scorecard"]["reported_merged_pull_requests"] == 30
    assert len(entries) == 30
    assert len({entry["number"] for entry in entries}) == 30
    assert len({entry["head_sha"] for entry in entries}) == 30
    assert all(count > 0 for count in successful_counts)
    assert min(successful_counts) == evidence["rest_verification"]["minimum_successful_checks"]
    assert max(successful_counts) == evidence["rest_verification"]["maximum_successful_checks"]
    assert evidence["rest_verification"]["pull_requests_with_successful_checks"] == 30

    exceptions = (repo / "docs" / "security" / "scorecard-exceptions.md").read_text(
        encoding="utf-8"
    )
    assert "| CI-Tests | Accepted upstream false positive |" in exceptions
    assert "30/30" in exceptions
    assert "long-lived PAT" in exceptions
    assert "must not be added" in exceptions
    assert "history is replaced" not in exceptions


def test_scorecard_signed_releases_exception_has_artifact_class_evidence() -> None:
    repo = _repo_root()
    evidence_path = (
        repo / "docs" / "evidence" / "scorecard-signed-releases-verification-2026-08-07.json"
    )
    assert evidence_path.exists(), "Signed-Releases exception requires checked-in evidence"

    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    scorecard = evidence["scorecard"]
    detector = evidence["detector"]
    artifacts = evidence["artifactClasses"]
    decision = evidence["decision"]

    assert scorecard["version"] == "v5.0.0"
    assert scorecard["commit"] == "ea7e27ed41b76ab879c862fa0ca4cc9c61764ee4"
    assert scorecard["reproduction"]["check"] == "Signed-Releases"
    assert scorecard["reproduction"]["score"] == 0
    assert scorecard["reproduction"]["result"] == "reproduced"
    assert len(scorecard["reproduction"]["debugFindings"]) == 10
    assert len(scorecard["evaluatedReleases"]) == detector["releaseLookback"] == 5
    assert detector["verifiedPackageProvenanceProbePresent"] is True
    assert detector["verifiedPackageProvenanceProbeWiredToSignedReleases"] is False

    assert artifacts["python"]["pypiPep740Provenance"] == "cryptographically-verified"
    assert artifacts["npm"]["registryAttestation"] == "verified-by-npm-audit-signatures"
    assert artifacts["protocolSchemas"]["registryAttestation"] == "verified-by-npm-audit-signatures"
    assert artifacts["mcpb"]["githubArtifactAttestation"] == "verified"
    assert artifacts["container"]["cosignSignature"] == "verified"
    assert artifacts["gui"]["trackingIssue"].endswith("/issues/573")
    assert artifacts["gui"]["releaseEvidenceStatus"].startswith("pending-")
    assert decision["noLongLivedSigningCredentialIntroduced"] is True
    assert len(decision["reevaluateWhen"]) >= 3

    exceptions = (repo / "docs" / "security" / "scorecard-exceptions.md").read_text(
        encoding="utf-8"
    )
    assert "| Signed-Releases | Accepted detector-visibility exception" in exceptions
    assert "#573" in exceptions
    assert "long-lived signing credential" in exceptions
    assert "must not" not in exceptions.lower() or "must not be added" in exceptions.lower()


def test_version_synchronization_across_release_manifests() -> None:
    repo = _repo_root()
    root = Path(__file__).resolve().parents[2]
    root_package = json.loads((repo / "package.json").read_text(encoding="utf-8"))
    if not HAS_VSCODE_EXTENSION:
        pytest.skip("Standalone repo: vscode extension not present")
    extension = json.loads(
        (repo / "apps" / "vscode-extension" / "package.json").read_text(encoding="utf-8")
    )
    config = (repo / "release-please-config.json").read_text(encoding="utf-8")
    release_please = json.loads(config)
    manifest = json.loads((repo / ".release-please-manifest.json").read_text(encoding="utf-8"))
    wrapper = json.loads(
        (repo / "packages" / "mcp-npm" / "package.json").read_text(encoding="utf-8")
    )
    pyproject = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    server = json.loads((root / "server.json").read_text(encoding="utf-8"))
    init_py = (root / "src" / "kicad_mcp" / "__init__.py").read_text(encoding="utf-8")

    extension_version = manifest["apps/vscode-extension"]
    mcp_version = manifest["packages/mcp-server"]
    assert set(manifest) == {
        "apps/vscode-extension",
        "packages/mcp-server",
        "packages/mcp-npm",
    }
    assert release_please["separate-pull-requests"] is True
    linked_version_components = {
        component
        for plugin in release_please["plugins"]
        if isinstance(plugin, dict)
        and plugin.get("type") == "linked-versions"
        and plugin.get("groupName") == "kicad-mcp-pro"
        for component in plugin.get("components", [])
    }
    assert linked_version_components == {"mcp-server", "mcp-npm"}
    assert "vscode-extension" not in linked_version_components
    extra_files = release_please["packages"]["packages/mcp-server"]["extra-files"]
    assert ("server.json", "$.packages[2].version") in {
        (entry["path"], entry.get("jsonpath"))
        for entry in extra_files
        if entry.get("type") == "json"
    }
    assert extension["version"] == extension_version
    assert manifest["packages/mcp-npm"] == mcp_version
    assert wrapper["version"] == pyproject["project"]["version"] == mcp_version
    assert server["version"] == mcp_version
    assert all(
        package.get("version") == mcp_version
        for package in server["packages"]
        if package.get("registryType") != "oci" and package.get("registry") != "container"
    )
    assert f'__version__ = "{mcp_version}"' in init_py
    assert "https://oaslananka.github.io/kicad-mcp-pro" in wrapper["homepage"]
    assert "release:dry-run:kicad-studio" in root_package["scripts"]
    assert "release:dry-run:kicad-mcp-pro" in root_package["scripts"]
    assert "release:dry-run" in root_package["scripts"]
    assert "release:dry-run:kicad-studio" in root_package["scripts"]["release:dry-run"]
    assert "release:dry-run:kicad-mcp-pro" in root_package["scripts"]["release:dry-run"]
    assert "release:dry-run" in root_package["scripts"]["check"]


def test_docs_workflow_deploys_only_from_canonical_repo() -> None:
    if not (_repo_root() / ".github" / "workflows" / "docs.yml").exists():
        pytest.skip("Standalone repo: docs.yml not present")
    workflow = _workflow("docs.yml")
    shell_suppression = "||" + " true"

    assert "github.repository == 'oaslananka/kicad-mcp-pro'" not in workflow
    assert "CANONICAL_PAGES_TOKEN" not in workflow
    assert "github.repository_id == vars.RELEASE_AUTOMATION_REPOSITORY_ID" in workflow
    assert "github.repository_owner" not in workflow
    legacy_repo = "github.com/oaslananka/kicad-" + "mcp-pro.git"
    assert legacy_repo not in workflow
    assert shell_suppression not in workflow


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_project_generate_design_prompt_uses_design_intent(sample_project: Path) -> None:
    server = build_server("full")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    await call_tool_text(
        server,
        "project_set_design_intent",
        {
            "critical_nets": ["USB_DP", "USB_DN"],
            "manufacturer": "JLCPCB",
            "manufacturer_tier": "standard",
            "power_rails": [
                {
                    "name": "+3V3",
                    "voltage_v": 3.3,
                    "current_max_a": 0.5,
                    "source_ref": "U_REG",
                }
            ],
        },
    )

    prompt = await call_tool_text(
        server,
        "project_generate_design_prompt",
        {"circuit_description": "USB sensor", "target_fab": ""},
    )

    assert "USB sensor" in prompt
    assert "USB_DP, USB_DN" in prompt
    assert "+3V3" in prompt
    assert "jlcpcb_standard" in prompt.lower()


@pytest.mark.anyio
@pytest.mark.mcp_mode("experimental")
async def test_export_manufacturing_package_accepts_explicit_variant(
    sample_project: Path,
    monkeypatch,
) -> None:
    commands: list[list[str]] = []

    def fake_run_cli_variants(variants: list[list[str]]) -> tuple[int, str, str]:
        command = variants[0]
        commands.append(command)
        output_index = command.index("--output") + 1
        output_path = Path(command[output_index])
        if output_path.suffix:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            content = {
                "bom": (
                    "Refs,Value,Footprint,Qty,DNP,LCSC,LCSC Part,MPN,"
                    "Manufacturer Part Number,Manufacturer,MFR\n"
                    "R1,10k,Device:R,1,,,,,,,\n"
                ),
                "pos": "Ref,Val,Package,PosX,PosY,Rot,Side\nR1,10k,R,10,-10,90,top\n",
            }.get(command[2], "generated\n")
            output_path.write_text(content, encoding="utf-8")
        else:
            output_path.mkdir(parents=True, exist_ok=True)
            name = "board.drl" if command[2] == "drill" else "board-F_Cu.gbr"
            (output_path / name).write_text("fabrication\n", encoding="utf-8")
        return 0, "", ""

    monkeypatch.setattr(
        "kicad_mcp.tools.validation._evaluate_project_gate",
        lambda **_kwargs: [],
    )
    monkeypatch.setattr("kicad_mcp.tools.export._run_cli_variants", fake_run_cli_variants)
    monkeypatch.setattr(
        "kicad_mcp.tools.export.get_cli_capabilities",
        lambda _cli: CliCapabilities(
            version="KiCad 10.0.1",
            gerber_command="gerber",
            drill_command="drill",
            position_command="pos",
            supports_ipc2581=True,
            supports_cli_variant=True,
        ),
    )

    server = build_server("full")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    await call_tool_text(server, "variant_create", {"name": "lite"})

    approval_path = _write_manufacturing_approval(sample_project)
    result = await call_tool_text(
        server,
        "export_manufacturing_package",
        {"variant": "lite", "approval_evidence_path": approval_path},
    )

    assert "Gerber export completed" in result
    assert "Manufacturing release evidence" in result
    assert "manufacturing_release_report.json" in result
    report = json.loads(
        (sample_project / "output" / "manufacturing_release_report.json").read_text(
            encoding="utf-8"
        )
    )
    assert report["schema_version"] == "manufacturing_release.v1"
    assert report["approval_evidence"]["approved_by"] == "Test Reviewer"
    assert report["artifacts"]
    assert all("sha256" in item for item in report["artifacts"])
    assert commands
    assert all("--variant" in command and "lite" in command for command in commands)
    active = await call_tool_text(server, "variant_list", {})
    assert '"active_variant": "default"' in active


def test_structured_error_code_unavailable() -> None:
    from kicad_mcp.server import _structured_tool_error_from_message

    result = _structured_tool_error_from_message("kicad-cli is missing")
    assert result.is_error is True
    assert result.structured_content is None
    assert len(result.content) == 1
    text = result.content[0].text
    assert "CLI_UNAVAILABLE" in text
    assert "kicad-cli" in text.casefold()


def test_health_doctor_schema_and_secret_masking(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ = sample_project
    reset_config()
    cfg = get_config()
    cfg.auth_token = "secret-token"  # noqa: S105
    cfg.kicad_token = "kicad-secret"  # noqa: S105

    from kicad_mcp.diagnostics import build_doctor_report, build_health_report

    health = build_health_report()
    assert health.ok is True
    config_diag = health.config
    assert config_diag.auth_token == {"configured": True}
    assert config_diag.kicad_token == {"configured": True}
    # Ensure secrets are NOT in the output
    health_json = health.model_dump_json()
    assert "secret-token" not in health_json
    assert "kicad-secret" not in health_json

    doctor = build_doctor_report()
    # doctor might not be 'ok' if KiCad is not running, but it should have stable keys
    assert hasattr(doctor, "status")
    assert hasattr(doctor, "checks")
    doctor_json = doctor.model_dump_json()
    assert "secret-token" not in doctor_json
    assert "kicad-secret" not in doctor_json


@pytest.mark.anyio
async def test_export_path_traversal_rejection_strengthened(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "kicad_mcp.tools.export.get_cli_capabilities",
        lambda _cli: CliCapabilities(
            version="KiCad 10.0.1",
            supports_step=True,
            supports_stepz=True,
            supports_xao=True,
        ),
    )
    server = build_server("full")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})

    # Test various traversal attempts
    traversals = [
        "../outside.step",
        "../../outside.step",
        "/absolute/path/board.step",
        "nested/../../outside.step",
        " ",
        ".",
        "..",
    ]

    for tool_name in ("export_step", "export_stepz", "export_xao"):
        for path in traversals:
            result = await call_tool_text(server, tool_name, {"output_path": path})
            assert "Invalid output path" in result or "traversal" in result.lower()


def test_tool_registry_invariants_and_profiles() -> None:
    from kicad_mcp.tools.router import (
        TOOL_CATEGORIES,
        available_profiles,
        categories_for_profile,
    )

    # All tools in categories must exist in some way or be registered
    for _category, info in TOOL_CATEGORIES.items():
        assert "tools" in info
        assert isinstance(info["tools"], list)

    # Critical profiles must be stable
    for profile in ["full", "minimal", "pcb", "schematic", "agent_full"]:
        assert profile in available_profiles()
        categories = categories_for_profile(profile)
        assert len(categories) > 0


@pytest.mark.anyio
async def test_lazy_startup_idempotency_and_deferral() -> None:
    from kicad_mcp.server import build_server

    server = build_server("minimal", defer_registration=True)
    assert server._lazy_registration_complete is False

    # First call should trigger registration
    tools = await server.list_tools()
    assert server._lazy_registration_complete is True
    count = len(tools)

    # Repeated calls should be idempotent and not duplicate tools
    tools_repeated = await server.list_tools()
    assert server._lazy_registration_complete is True
    assert len(tools_repeated) == count


def test_dashboard_auth_middleware(sample_project: Path) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.transport = "streamable-http"
    cfg.auth_token = "my_super_secret_test_auth_token_value_32_chars"  # noqa: S105

    server = build_server("minimal")
    client = TestClient(server.streamable_http_app())

    # 1. Without auth: should be rejected with 401
    response = client.get("/api/config")
    assert response.status_code == 401
    assert "Unauthorized" in response.json()["error"]

    # 2. With header auth: should be accepted (200)
    response = client.get(
        "/api/config",
        headers={"Authorization": "Bearer my_super_secret_test_auth_token_value_32_chars"},
    )
    assert response.status_code == 200

    # 3. Query param auth is disabled by default.
    response = client.get("/api/config?token=my_super_secret_test_auth_token_value_32_chars")
    assert response.status_code == 401

    cfg.allow_query_token_auth = True
    response = client.get("/api/config?token=my_super_secret_test_auth_token_value_32_chars")
    assert response.status_code == 200

    # 4. Health endpoint: should be open without auth (200)
    response = client.get("/api/health")
    assert response.status_code == 200


@pytest.mark.parametrize(
    ("host", "http_boundary", "public_base_url"),
    [
        (EXPOSED_HOST, "loopback-proxy", "http://127.0.0.1:3334"),
        ("127.0.0.1", "tls-proxy", "https://mcp.example.test"),
    ],
)
def test_proxy_public_origin_is_allowed(
    sample_project: Path,
    host: str,
    http_boundary: str,
    public_base_url: str,
) -> None:
    _ = sample_project
    cfg = KiCadMCPConfig(
        transport="streamable-http",
        host=host,
        auth_token=STRONG_TOKEN,
        http_boundary=http_boundary,
        public_base_url=public_base_url,
    )

    assert _is_origin_allowed(public_base_url, cfg)
    assert not _is_origin_allowed("https://malicious.example", cfg)


def test_origin_check_rejects_malformed_port_and_scheme_mismatch(sample_project: Path) -> None:
    _ = sample_project
    cfg = KiCadMCPConfig(transport="streamable-http", host="127.0.0.1")

    assert not _is_origin_allowed("http://127.0.0.1:99999", cfg)
    assert not _is_origin_allowed("http://127.0.0.1:", cfg)
    assert not _is_origin_allowed("file://127.0.0.1", cfg)
    assert not _is_origin_allowed(f"https://127.0.0.1:{cfg.port}", cfg)


def test_dashboard_origin_checks(sample_project: Path) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.transport = "streamable-http"
    cfg.auth_token = "my_super_secret_test_auth_token_value_32_chars"  # noqa: S105
    cfg.cors_origins = "http://trusted-app.local"

    server = build_server("minimal")
    client = TestClient(server.streamable_http_app())

    # Header auth + trusted origin: should be accepted (200)
    response = client.get(
        "/api/config",
        headers={
            "Authorization": "Bearer my_super_secret_test_auth_token_value_32_chars",
            "Origin": "http://trusted-app.local",
        },
    )
    assert response.status_code == 200

    # Header auth + server itself origin (loopback): should be accepted (200)
    response = client.get(
        "/api/config",
        headers={
            "Authorization": "Bearer my_super_secret_test_auth_token_value_32_chars",
            "Origin": f"http://127.0.0.1:{cfg.port}",
        },
    )
    assert response.status_code == 200

    # Header auth + untrusted origin: should be rejected (403)
    response = client.get(
        "/api/config",
        headers={
            "Authorization": "Bearer my_super_secret_test_auth_token_value_32_chars",
            "Origin": "http://malicious-website.com",
        },
    )
    assert response.status_code == 403
    assert "Forbidden" in response.json()["error"]


def test_mcp_origin_checks_apply_without_auth_token(sample_project: Path) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.transport = "streamable-http"
    cfg.auth_token = None
    cfg.cors_origins = ""

    server = build_server("minimal")
    client = TestClient(server.streamable_http_app())

    response = client.post(
        cfg.mount_path,
        headers={
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "Origin": "http://malicious-website.com",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )

    assert response.status_code == 403
    assert "Origin not allowed" in response.text


def test_dashboard_config_filtering(sample_project: Path) -> None:
    _ = sample_project
    cfg = get_config()
    cfg.transport = "streamable-http"

    server = build_server("minimal")
    client = TestClient(server.streamable_http_app())

    # Post updates: safe key (log_level) and unsafe key (kicad_cli)
    original_cli = cfg.kicad_cli
    client = TestClient(
        server.streamable_http_app(),
        base_url=f"http://127.0.0.1:{cfg.port}",
        client=("127.0.0.1", 50000),
    )
    session = client.get("/api/owner/session")
    assert session.status_code == 200
    response = client.post(
        "/api/config",
        headers={
            "Origin": f"http://127.0.0.1:{cfg.port}",
            "X-KiCad-Owner-CSRF": session.json()["csrf_token"],
        },
        json={
            "log_level": "DEBUG",
            "kicad_cli": "/path/to/malicious/binary",
        },
    )
    assert response.status_code == 200

    # Reload config and check results
    updated_cfg = get_config()
    assert updated_cfg.log_level == "DEBUG"
    # The unsafe field must NOT have changed
    assert updated_cfg.kicad_cli == original_cli


def test_development_bootstrap_workflow_proves_clean_host_and_kicad_canary() -> None:
    workflow = _workflow("dev-bootstrap.yml")

    assert "pull_request:" in workflow
    assert "workflow_dispatch:" in workflow
    assert "contents: read" in workflow
    assert 'clean_home="$RUNNER_TEMP/kicad-mcp-bootstrap-home"' in workflow
    assert 'echo "HOME=$clean_home" >> "$GITHUB_ENV"' in workflow
    assert "./scripts/bootstrap-dev.sh --core-only --ci --json" in workflow
    assert "python3 -m json.tool" in workflow
    assert "Python 3.13.18" in workflow
    assert 'test "$(uv --version | awk \'{print $2}\')" = "0.13.7"' in workflow
    assert 'test "$(uvx --version | awk \'{print $2}\')" = "0.13.7"' in workflow
    assert "v26.15.1" in workflow
    assert "11.28.6" in workflow
    assert has_sha_pinned_action(workflow, "actions/checkout")
    assert has_sha_pinned_action(workflow, "actions/upload-artifact")
    assert "kicad-canary:" in workflow
    kicad_install_step = workflow.split("      - name: Install KiCad 10.0.6 CLI", 1)[1]
    kicad_install_step = kicad_install_step.split(
        "      - name: Bootstrap exact core toolchain", 1
    )[0]
    assert "bash scripts/ci/install_kicad_10_0_6_appimage.sh" in kicad_install_step
    assert "sudo" not in kicad_install_step
    installer = (_repo_root() / "scripts/ci/install_kicad_10_0_6_appimage.sh").read_text()
    assert "if [[ \"$($cli version)\" != '10.0.6' ]]" in installer
    assert "Device.kicad_symdir" in installer
    assert "readonly symbols_archive_sha256=" in installer
    assert "KICAD_MCP_SYMBOL_LIBRARY_DIR" in installer
    assert "scripts/kicad_canary.py run" in workflow
    kicad_job = workflow.split("  kicad-canary:", 1)[1]
    bootstrap_step = kicad_job.split("      - name: Bootstrap exact core toolchain", 1)[1]
    bootstrap_step = bootstrap_step.split("      - name: Run supported KiCad canary", 1)[0]
    assert "mkdir -p artifacts/dev-bootstrap artifacts/kicad-10-0-6" in bootstrap_step
    clean_host = workflow.split("  clean-host:", 1)[1].split("  kicad-canary:", 1)[0]
    assert "sudo" not in clean_host


def test_reproducible_bootstrap_documentation_covers_setup_and_recovery() -> None:
    root = _repo_root()
    guide = (root / "docs" / "development" / "reproducible-bootstrap.md").read_text(
        encoding="utf-8"
    )
    readme = (root / "README.md").read_text(encoding="utf-8")
    installation = (root / "docs" / "installation.md").read_text(encoding="utf-8")
    mkdocs = (root / "mkdocs.yml").read_text(encoding="utf-8")

    assert "./scripts/bootstrap-dev.sh" in guide
    assert "./scripts/bootstrap-dev.sh --check" in guide
    assert "./scripts/bootstrap-dev.sh --core-only" in guide
    assert "source .dev-env.sh" in guide
    assert "pnpm run dev:doctor -- --ci" in guide
    assert "SHA-256 mismatch" in guide
    assert "rm -rf .dev-tools .dev-cache .venv .dev-env.sh node_modules" in guide
    assert "core-only" in guide
    assert "headless-kicad" in guide
    assert "gui-connected" in guide
    assert "./scripts/bootstrap-dev.sh" in readme
    assert "development/reproducible-bootstrap.md" in installation
    assert "development/reproducible-bootstrap.md" in mkdocs


def test_mcp_registry_bootstrap_verifies_reviewed_checksum_before_extract() -> None:
    workflow = _workflow("publish-mcp-registry.yml")
    digest = "ab128162b0616090b47cf245afe0a23f3ef08936fdce19074f5ba0a4469281ac"

    assert f"MCP_PUBLISHER_LINUX_AMD64_SHA256: {digest}" in workflow
    assert 'echo "${MCP_PUBLISHER_LINUX_AMD64_SHA256}  mcp-publisher.tar.gz"' in workflow
    assert "sha256sum --check --strict" in workflow
    assert workflow.index("sha256sum --check --strict") < workflow.index(
        "tar -xzf mcp-publisher.tar.gz mcp-publisher"
    )


def test_external_release_workflows_fail_closed_on_live_model_readiness() -> None:
    workflows = [
        "publish-python.yml",
        "publish-npm.yml",
        "publish-protocol-schemas.yml",
        "publish-mcp-container.yml",
        "publish-mcp-registry.yml",
        "publish-mcpb.yml",
        "publish-kicad-pcm.yml",
        "publish-windows-installer.yml",
    ]

    for name in workflows:
        workflow = _workflow(name)
        assert "Enforce live-model release readiness" in workflow, name
        assert "check_live_model_release_policy.py --require-ready release" in workflow, name


def test_live_model_release_readiness_checkouts_fetch_full_history() -> None:
    workflows_dir = Path(__file__).resolve().parents[2] / ".github" / "workflows"
    readiness_command = "check_live_model_release_policy.py --require-ready release"
    workflow_paths = sorted(
        path
        for path in workflows_dir.glob("*.yml")
        if readiness_command in path.read_text(encoding="utf-8")
    )

    assert workflow_paths
    for path in workflow_paths:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        jobs = document.get("jobs", {})
        matched = False
        for job_name, job in jobs.items():
            steps = job.get("steps", []) if isinstance(job, dict) else []
            for index, step in enumerate(steps):
                if not isinstance(step, dict) or readiness_command not in str(step.get("run", "")):
                    continue
                matched = True
                checkout = next(
                    (
                        previous
                        for previous in reversed(steps[:index])
                        if isinstance(previous, dict)
                        and str(previous.get("uses", "")).startswith("actions/checkout@")
                    ),
                    None,
                )
                assert checkout is not None, (
                    f"{path.name}:{job_name} has no checkout before readiness"
                )
                checkout_with = checkout.get("with", {})
                assert checkout_with.get("fetch-depth") == 0, (
                    f"{path.name}:{job_name} must fetch full history before live-model readiness"
                )
        assert matched, f"{path.name} readiness command was not found in parsed steps"


@pytest.mark.anyio
@pytest.mark.mcp_mode("readonly")
async def test_http_denial_audit_retains_error_code_without_arguments(
    sample_project, monkeypatch
) -> None:
    cfg = get_config()
    cfg.transport = "streamable-http"
    server = build_server("full")
    events: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(
        "kicad_mcp.server.logger.info", lambda event, **kwargs: events.append((event, kwargs))
    )

    result = await server.call_tool("pcb_move_footprint", {"reference": "private-reference-123"})

    assert isinstance(result, CallToolResult)
    assert result.is_error
    assert result.structured_content is None
    assert "MODE_FORBIDDEN" in result.content[0].text
    audit = [data for event, data in events if event == "tool_call_audit"][-1]
    assert audit["status"] == "error"
    assert audit["error_code"] == "MODE_FORBIDDEN"
    assert "private-reference-123" not in str(events)


def test_promoted_domain_failure_retains_distinct_audit_status() -> None:
    from kicad_mcp.server import _promote_failed_tool_result, _status_from_result

    result = CallToolResult(
        content=[], structuredContent={"result": {"ok": False, "errors": ["private"]}}
    )
    promoted = _promote_failed_tool_result(result)
    assert isinstance(promoted, CallToolResult)
    assert promoted.is_error
    assert promoted.structured_content == result.structured_content
    assert _status_from_result(promoted) == ("error", "TOOL_RESULT_FAILURE")


def test_native_transaction_refusal_is_classified_as_permission_denied() -> None:
    from kicad_mcp.server import _tool_error_code

    message = (
        "pcb_add_zone does not participate in the active native-live transaction. "
        "Commit or discard the transaction before using this operation."
    )
    assert _tool_error_code(message, tool_name="pcb_add_zone") == "PERMISSION_DENIED"


@pytest.mark.anyio
async def test_maintenance_refusal_finishes_audit_without_releasing_unreserved_call(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.web.state import begin_maintenance, end_maintenance

    get_config().transport = "streamable-http"
    server = build_server("minimal")
    events: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(
        "kicad_mcp.server.logger.info",
        lambda event, **kwargs: events.append((event, kwargs)),
    )
    original_context = server._telemetry_context_attributes

    def reject_catalog_during_maintenance() -> dict[str, object]:
        raise AssertionError("Maintenance refusal must not trigger tool catalog discovery")

    monkeypatch.setattr(server, "_telemetry_context_attributes", reject_catalog_during_maintenance)
    owner = "test-maintenance-owner"
    token = begin_maintenance(owner)
    assert token is not None
    try:
        denied = await server.call_tool("kicad_get_version", {})
        assert isinstance(denied, CallToolResult)
        assert denied.is_error
        assert "preparing a desktop update" in denied.content[0].text
        assert not begin_maintenance("another-owner")
        finished = [data for event, data in events if event == "tool_call_finished"]
        audits = [data for event, data in events if event == "tool_call_audit"]
        assert len(finished) == len(audits) == 1
        assert audits[0]["status"] == "error"
        assert audits[0]["error_code"] == "TOOL_EXECUTION_FAILED"
    finally:
        assert end_maintenance(owner, token)
    monkeypatch.setattr(server, "_telemetry_context_attributes", original_context)
    assert not (await server.call_tool("kicad_get_version", {})).is_error


@pytest.mark.parametrize(
    ("structured", "expected_code"),
    [
        ({"error_code": "KICAD_NOT_RUNNING"}, "KICAD_NOT_RUNNING"),
        (None, "TOOL_ERROR"),
    ],
)
def test_mcp_error_status_retains_explicit_code_or_generic_fallback(
    structured: dict[str, object] | None, expected_code: str
) -> None:
    from kicad_mcp.server import _status_from_result

    result = CallToolResult(content=[], isError=True, structuredContent=structured)
    assert _status_from_result(result) == ("error", expected_code)


@pytest.mark.anyio
async def test_unexpected_server_error_is_audited_without_raw_exception_details(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    get_config().transport = "streamable-http"
    server = build_server("minimal")
    events: list[tuple[str, dict[str, object]]] = []
    for level in ("info", "warning", "error"):
        monkeypatch.setattr(
            f"kicad_mcp.server.logger.{level}",
            lambda event, **kwargs: events.append((event, kwargs)),
        )

    async def registration_failed() -> None:
        raise RuntimeError("private-board-detail")

    monkeypatch.setattr(server, "_ensure_registered_async", registration_failed)
    with pytest.raises(RuntimeError, match="private-board-detail"):
        await server.call_tool("kicad_get_version", {})

    unexpected = [data for event, data in events if event == "tool_unexpected_error"]
    audits = [data for event, data in events if event == "tool_call_audit"]
    assert len(unexpected) == len(audits) == 1
    assert unexpected[0]["error_code"] == "RuntimeError"
    assert audits[0]["status"] == "error"
    assert audits[0]["error_code"] == "RuntimeError"
    assert "private-board-detail" not in str(events)
    assert "_exc_info" not in unexpected[0]


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_native_transaction_reconciliation_is_mcp_error(mock_board, monkeypatch) -> None:
    from kicad_mcp.pcb import live_edit_runtime
    from tests.unit.test_pcb_live_edit_session import FakeBoard, _service

    board = FakeBoard()
    epoch = [0]
    service = _service([board], epoch_ref=epoch)
    assert service.begin().startswith("Transaction group started")
    epoch[0] += 1
    with pytest.raises(RuntimeError, match="IPC session changed"):
        service.push()
    monkeypatch.setattr(live_edit_runtime, "_SERVICE", service)
    cfg = get_config()
    monkeypatch.setattr(cfg, "filter_runtime_tools", False)
    monkeypatch.setattr(cfg, "transport", "streamable-http")
    server = build_server("full")
    events: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(
        "kicad_mcp.server.logger.info", lambda event, **kwargs: events.append((event, kwargs))
    )
    for name in ("pcb_begin_commit", "pcb_push_commit", "pcb_drop_commit", "pcb_revert"):
        result = await server.call_tool(name, {})
        assert result.is_error, name
        assert "reconcile the active KiCad board" in result.content[0].text
        assert "Do not retry" in result.content[0].text
        audit = [data for event, data in events if event == "tool_call_audit"][-1]
        assert audit["status"] == "error"
        assert audit["error_code"] == "TOOL_EXECUTION_FAILED"
    assert board.calls == [("begin",)]
    assert service.status_payload()["state"] == "recovery_required"
