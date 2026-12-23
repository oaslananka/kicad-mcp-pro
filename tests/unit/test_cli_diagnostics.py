from __future__ import annotations

import inspect
import json
import subprocess
import zipfile
from pathlib import Path

from typer.testing import CliRunner

from kicad_mcp.config import reset_config
from kicad_mcp.connection import KiCadConnectionError
from kicad_mcp.diagnostics import (
    CheckResult,
    ConfigDiagnostics,
    DiagnosticReport,
    KiCadDiagnostics,
    McpDiagnostics,
    _development_contract,
    _development_tool_version,
    build_development_diagnostics,
    build_diagnostic_report,
)
from kicad_mcp.server import app


def _diagnostic_report(checks: list[CheckResult]) -> DiagnosticReport:
    return DiagnosticReport(
        ok=not any(check.status == "error" for check in checks),
        status="error"
        if any(check.status == "error" for check in checks)
        else "degraded"
        if any(check.status == "warn" for check in checks)
        else "ok",
        mcp=McpDiagnostics(transport_default="stdio", profile="agent_full"),
        kicad=KiCadDiagnostics(cli_path=None, cli_found=False),
        config=ConfigDiagnostics(
            workspace_root=None,
            project_dir=None,
            output_dir=None,
            timeout_ms=5000,
            retries=2,
            headless=True,
            log_level="INFO",
            log_format="console",
            transport="stdio",
            auth_token={"configured": False},
            kicad_token={"configured": False},
        ),
        checks=checks,
    )


def test_cli_health_json_does_not_require_kicad(sample_project: Path) -> None:
    _ = sample_project
    result = CliRunner().invoke(app, ["health", "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["ok"] is True
    assert payload["package"]["name"] == "kicad-mcp-pro"
    assert payload["kicad"]["ipc_reachable"] is False
    assert payload["checks"][-1]["name"] == "kicad_ipc"
    assert payload["checks"][-1]["status"] == "skipped"


def test_cli_doctor_json_reports_unavailable_kicad_without_stack_trace(
    sample_project: Path,
    monkeypatch,
) -> None:
    _ = sample_project
    monkeypatch.setattr("kicad_mcp.diagnostics.find_kicad_version", lambda _path: "KiCad 10.0.1")
    monkeypatch.setattr(
        "kicad_mcp.diagnostics.get_board",
        lambda: (_ for _ in ()).throw(KiCadConnectionError("IPC not reachable")),
    )

    result = CliRunner().invoke(app, ["doctor", "--json"])

    assert result.exit_code == 0, result.output
    assert "Traceback" not in result.output
    payload = json.loads(result.output)
    assert payload["status"] == "degraded"
    assert payload["kicad"]["version"] == "KiCad 10.0.1"
    assert any(check["name"] == "kicad_ipc" for check in payload["checks"])


def test_cli_doctor_json_includes_schema_validated_setup_diagnostics(
    sample_project: Path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("KICAD_MCP_TRANSPORT", "http")
    monkeypatch.setenv("KICAD_MCP_HOST", "127.0.0.1")
    monkeypatch.setenv("KICAD_MCP_PORT", "4173")
    monkeypatch.setenv("KICAD_MCP_MOUNT_PATH", "/custom-mcp")
    monkeypatch.setenv("KICAD_MCP_STATEFUL_HTTP", "true")
    monkeypatch.setattr("kicad_mcp.diagnostics.find_kicad_version", lambda _path: "KiCad 10.0.4")
    monkeypatch.setattr(
        "kicad_mcp.diagnostics.get_board",
        lambda: (_ for _ in ()).throw(KiCadConnectionError("IPC not reachable token=super-secret")),
    )
    reset_config()

    result = CliRunner().invoke(app, ["doctor", "--json"])

    assert result.exit_code == 0, result.output
    assert "super-secret" not in result.output
    payload = json.loads(result.output)
    DiagnosticReport.model_validate(payload)
    schema = DiagnosticReport.model_json_schema(by_alias=True)
    assert "schemaVersion" in schema["properties"]
    assert payload["schemaVersion"] == "1.0.0"
    assert payload["mcp"]["transport_default"] == "streamable-http"
    assert payload["mcp"]["host"] == "127.0.0.1"
    assert payload["mcp"]["port"] == 4173
    assert payload["mcp"]["mount_path"] == "/custom-mcp"
    assert payload["mcp"]["stateful_http"] is True
    assert payload["config"]["project_file"].endswith("demo.kicad_pro")
    assert payload["config"]["pcb_file"].endswith("demo.kicad_pcb")
    assert payload["config"]["sch_file"].endswith("demo.kicad_sch")
    assert payload["tools"]["tool_count"] > 0
    assert payload["tools"]["category_count"] > 0
    assert payload["tools"]["capability_summary"]["tiers"]["read"] > 0
    assert payload["live_context"]["available"] is False
    assert payload["recent_errors"]
    assert "super-secret" not in json.dumps(payload["recent_errors"])


def test_doctor_reports_checkout_version_drift(
    tmp_path: Path,
    monkeypatch,
) -> None:
    checkout = tmp_path / "kicad-mcp"
    checkout.mkdir()
    (checkout / "pyproject.toml").write_text(
        '[project]\nname = "kicad-mcp-pro"\nversion = "99.0.0"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("KICAD_MCP_REPO_PATH", str(checkout))
    monkeypatch.setattr("kicad_mcp.diagnostics._agent_config_checks", lambda: [])

    report = build_diagnostic_report(probe_cli=True, probe_ipc=False)

    assert report.status == "degraded"
    assert report.package.location
    assert report.package.repo_path == str(checkout.resolve())
    assert report.package.repo_version == "99.0.0"
    assert report.package.version_drift is True
    drift = [check for check in report.checks if check.name == "package_version_drift"]
    assert len(drift) == 1
    assert drift[0].status == "warn"
    assert "Active server version" in drift[0].message
    assert "Restart the MCP server" in drift[0].hint


def test_doctor_reports_checkout_uv_required_version_mismatch(
    tmp_path: Path,
    monkeypatch,
) -> None:
    checkout = tmp_path / "kicad-mcp"
    checkout.mkdir()
    (checkout / "pyproject.toml").write_text(
        '[project]\nname = "kicad-mcp-pro"\nversion = "3.12.1"\n',
        encoding="utf-8",
    )
    (checkout / "uv.toml").write_text('required-version = "0.10.8"\n', encoding="utf-8")
    monkeypatch.setenv("KICAD_MCP_REPO_PATH", str(checkout))
    monkeypatch.setattr("kicad_mcp.diagnostics._agent_config_checks", lambda: [])
    monkeypatch.setattr(
        "kicad_mcp.diagnostics._detect_uv_version",
        lambda: ("0.11.19", "C:/tools/uv.exe"),
    )

    report = build_diagnostic_report(probe_cli=True, probe_ipc=False)

    checks = [check for check in report.checks if check.name == "uv_version"]
    assert len(checks) == 1
    assert checks[0].status == "warn"
    assert "Checkout requires uv 0.10.8" in checks[0].message
    assert "uv run will fail before tests or tools start" in checks[0].message
    assert "uv self update 0.10.8" in checks[0].hint


def test_cli_doctor_bundle_writes_redacted_debug_zip(
    sample_project: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("KICAD_MCP_AUTH_TOKEN", "bundle-secret-token")
    monkeypatch.setenv("KICAD_API_TOKEN", "bundle-kicad-token")
    monkeypatch.setattr("kicad_mcp.diagnostics.find_kicad_version", lambda _path: "KiCad 10.0.4")
    monkeypatch.setattr(
        "kicad_mcp.diagnostics.get_board",
        lambda: (_ for _ in ()).throw(KiCadConnectionError("IPC unavailable")),
    )
    reset_config()
    bundle_path = tmp_path / "mcp-debug.zip"

    result = CliRunner().invoke(app, ["doctor", "--json", "--bundle", str(bundle_path)])

    assert result.exit_code == 0, result.output
    assert bundle_path.exists()
    with zipfile.ZipFile(bundle_path) as bundle:
        assert set(bundle.namelist()) == {
            "diagnostic-schema.json",
            "doctor.json",
            "environment.json",
            "README.txt",
        }
        doctor_payload = json.loads(bundle.read("doctor.json"))
        DiagnosticReport.model_validate(doctor_payload)
        combined = "\n".join(
            bundle.read(name).decode("utf-8", errors="replace") for name in bundle.namelist()
        )
    assert doctor_payload["schemaVersion"] == "1.0.0"
    assert "bundle-secret-token" not in combined
    assert "bundle-kicad-token" not in combined
    assert "configured" in combined


def test_cli_version_and_serve_help(sample_project: Path) -> None:
    _ = sample_project
    runner = CliRunner()

    version = runner.invoke(app, ["version", "--json"])
    serve_help = runner.invoke(app, ["serve", "--help"])

    assert version.exit_code == 0, version.output
    assert json.loads(version.output)["package"]["version"]
    assert serve_help.exit_code == 0, serve_help.output
    assert "Start the MCP server explicitly" in serve_help.output


def test_root_and_serve_share_cli_server_options(monkeypatch) -> None:
    from kicad_mcp import server as server_module

    callback_options: list[dict] = []
    server_options: list[dict] = []
    watch_options: list[dict] = []
    monkeypatch.setattr(server_module, "_apply_cli_env", lambda **kw: callback_options.append(kw))
    monkeypatch.setattr(
        server_module, "_run_server_from_options", lambda **kw: server_options.append(kw)
    )
    monkeypatch.setattr(server_module, "_run_with_watch", lambda **kw: watch_options.append(kw))
    runner = CliRunner()

    root = runner.invoke(
        server_module.app, ["--transport", "stdio", "--mode", "readonly", "--no-telemetry"]
    )
    assert root.exit_code == 0, root.output
    assert callback_options[0]["transport"] == "stdio"
    assert callback_options[0]["operating_mode"] == "readonly"
    assert callback_options[0]["telemetry"] is False
    assert server_options[0] == {}

    serve = runner.invoke(
        server_module.app, ["serve", "--transport", "stdio", "--mode", "readonly", "--no-telemetry"]
    )
    assert serve.exit_code == 0, serve.output
    assert server_options[1]["transport"] == "stdio"
    assert server_options[1]["operating_mode"] == "readonly"
    assert server_options[1]["telemetry"] is False

    for args in (["--watch"], ["serve", "--watch"]):
        result = runner.invoke(server_module.app, args)
        assert result.exit_code == 0, result.output
    assert len(watch_options) == 2


def test_cli_dashboard_help_exposes_mode_option(sample_project: Path) -> None:
    """The dashboard subcommand runs --help cleanly (sanity check for the added option)."""
    _ = sample_project
    runner = CliRunner()

    dashboard_help = runner.invoke(app, ["dashboard", "--help"])

    assert dashboard_help.exit_code == 0, dashboard_help.output


def test_cli_dashboard_rejects_non_loopback_host(sample_project: Path, monkeypatch) -> None:
    _ = sample_project
    monkeypatch.setattr("kicad_mcp.server._run_server_from_options", lambda **_kwargs: None)

    result = CliRunner().invoke(app, ["dashboard", "--host", "192.168.1.42"])

    assert result.exit_code != 0
    assert "loopback" in result.output.casefold()


def test_cli_dashboard_normalizes_loopback_host_for_urls_and_runtime(
    sample_project: Path, monkeypatch
) -> None:
    _ = sample_project
    calls: list[dict[str, object]] = []
    opened: list[str] = []
    monkeypatch.setenv("KICAD_MCP_TRANSPORT", "stdio")
    monkeypatch.setenv("KICAD_MCP_HOST", "127.0.0.1")
    monkeypatch.setenv("KICAD_MCP_PORT", "3334")
    monkeypatch.setattr(
        "kicad_mcp.server._run_server_from_options", lambda **kwargs: calls.append(kwargs)
    )
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url))

    result = CliRunner().invoke(
        app, ["dashboard", "--host", " localhost ", "--port", "4444", "--open"]
    )

    assert result.exit_code == 0, result.output
    assert opened == ["http://localhost:4444/ui"]
    assert calls == [
        {
            "transport": "streamable-http",
            "host": "localhost",
            "port": 4444,
            "operating_mode": None,
        }
    ]


def test_cli_dashboard_accepts_mode_option() -> None:
    """The dashboard subcommand declares --mode, matching serve's operating-mode option.

    Inspects the Typer callback's parameter declarations directly rather than
    parsing --help text, since Rich-rendered help output wraps differently
    depending on the terminal width detected in CI vs. local dev shells.
    """
    dashboard_info = next(c for c in app.registered_commands if c.callback.__name__ == "dashboard")
    sig = inspect.signature(dashboard_info.callback)
    operating_mode_param = sig.parameters["operating_mode"]
    assert operating_mode_param.default.param_decls == ("--mode",)


def test_cli_tools_list_json(sample_project: Path) -> None:
    _ = sample_project

    result = CliRunner().invoke(app, ["tools", "list", "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    names = {tool["name"] for tool in payload}
    assert "kicad_get_project_info" in names
    assert "kicad_list_tool_categories" in names
    assert all("inputSchema" in tool for tool in payload)
    by_name = {tool["name"]: tool for tool in payload}
    assert by_name["kicad_get_version"]["inputSchema"]["type"] == "object"
    assert by_name["kicad_get_version"]["annotations"]["readOnlyHint"] is True
    assert "category" in by_name["kicad_get_tools_in_category"]["inputSchema"]["properties"]


def test_cli_tools_list_json_preserves_write_contract(sample_project: Path) -> None:
    _ = sample_project
    result = CliRunner().invoke(
        app, ["tools", "list", "--json", "--profile", "expert", "--mode", "write"]
    )
    assert result.exit_code == 0, result.output
    by_name = {tool["name"]: tool for tool in json.loads(result.output)}
    symbol_move = by_name["sch_move_symbol"]
    assert symbol_move["inputSchema"]["required"] == ["reference", "x_mm", "y_mm"]
    assert symbol_move["annotations"]["destructiveHint"] is True
    assert symbol_move["annotations"].get("readOnlyHint", False) is False


def test_cli_capabilities_json(sample_project: Path) -> None:
    _ = sample_project

    result = CliRunner().invoke(app, ["capabilities", "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    by_name = {record["name"]: record for record in payload}
    assert by_name["export_manufacturing_package"]["human_gate_required"] is True
    assert by_name["kicad_health"]["verification_level"] == "verified"


def test_cli_mcp_config_generator_outputs_supported_clients(sample_project: Path) -> None:
    _ = sample_project
    runner = CliRunner()

    claude = runner.invoke(app, ["mcp-config", "generate", "--client", "claude"])
    codex = runner.invoke(app, ["mcp-config", "generate", "--client", "codex"])

    assert claude.exit_code == 0, claude.output
    assert json.loads(claude.output)["mcpServers"]["kicad-mcp-pro"]["command"] == "uvx"
    assert codex.exit_code == 0, codex.output
    assert "[mcp_servers.kicad-mcp-pro]" in codex.output
    assert 'args = ["kicad-mcp-pro"]' in codex.output


def test_cli_doctor_strict_exit_codes(monkeypatch) -> None:
    runner = CliRunner()

    monkeypatch.setattr(
        "kicad_mcp.server.build_doctor_report",
        lambda: _diagnostic_report(
            [CheckResult(name="kicad_ipc", status="warn", message="IPC not reachable")]
        ),
    )
    degraded = runner.invoke(app, ["doctor", "--json", "--strict"])
    assert degraded.exit_code == 1, degraded.output

    monkeypatch.setattr(
        "kicad_mcp.server.build_doctor_report",
        lambda: _diagnostic_report(
            [CheckResult(name="kicad_cli", status="warn", message="kicad-cli missing")]
        ),
    )
    missing_external = runner.invoke(app, ["doctor", "--json", "--strict"])
    assert missing_external.exit_code == 3, missing_external.output


def test_development_diagnostics_classify_required_optional_and_live_tools(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repository_root = Path(__file__).resolve().parents[2]
    root = tmp_path / "checkout"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "dev-toolchain.env").write_text(
        (repository_root / "scripts" / "dev-toolchain.env").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    versions = {
        "node": "v26.15.1",
        "pnpm": "11.28.6",
        "python": "Python 3.13.18",
        "task": "Task version: v3.52.0",
        "uv": "uv 0.10.8",
        "uvx": "uvx 0.10.8",
    }
    monkeypatch.setattr(
        "kicad_mcp.diagnostics._development_tool_version",
        lambda name, _path, _arguments: versions.get(name),
    )

    core = build_development_diagnostics(root, cli_found=False, ipc_reachable=False)
    assert core.capability_mode == "core-only"
    assert core.prepared is False
    classes = {tool.name: tool.classification for tool in core.tools}
    assert classes == {
        "kicad-cli": "live-kicad",
        "node": "required",
        "pnpm": "required",
        "python": "required",
        "task": "optional",
        "uv": "required",
        "uvx": "required",
    }
    assert all(tool.remediation for tool in core.tools)
    assert all(root == Path(item.path) or root in Path(item.path).parents for item in core.roots)

    headless = build_development_diagnostics(root, cli_found=True, ipc_reachable=False)
    assert headless.capability_mode == "headless-kicad"
    connected = build_development_diagnostics(root, cli_found=True, ipc_reachable=True)
    assert connected.capability_mode == "gui-connected"


def test_public_doctor_report_includes_source_checkout_development_section(
    sample_project: Path,
    monkeypatch,
) -> None:
    root = Path(__file__).resolve().parents[2]
    monkeypatch.setenv("KICAD_MCP_REPO_PATH", str(root))
    monkeypatch.setattr("kicad_mcp.diagnostics.find_kicad_version", lambda _path: "KiCad 10.0.4")
    monkeypatch.setattr(
        "kicad_mcp.diagnostics.get_board",
        lambda: (_ for _ in ()).throw(KiCadConnectionError("IPC unavailable")),
    )

    result = CliRunner().invoke(app, ["doctor", "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["development"]["capability_mode"] in {"core-only", "headless-kicad"}
    assert {tool["classification"] for tool in payload["development"]["tools"]} == {
        "required",
        "optional",
        "live-kicad",
    }


def test_development_contract_ignores_non_assignment_lines(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    contract = checkout / "scripts" / "dev-toolchain.env"
    contract.parent.mkdir(parents=True)
    contract.write_text(
        "\n"
        "# reviewed development versions\n"
        "not-an-assignment\n"
        "PYTHON_VERSION=3.13.12\n"
        "UV_VERSION=0.10.8\n"
        "NODE_VERSION=24.22.1\n"
        "PNPM_VERSION=11.5.0\n"
        "TASK_VERSION=3.52.0\n"
        "KICAD_CLI_VERSION=10.0.4\n",
        encoding="utf-8",
    )

    values = _development_contract(checkout)

    assert values is not None
    assert values["PYTHON_VERSION"] == "3.13.12"
    assert "not-an-assignment" not in values


def test_development_tool_version_treats_nonzero_exit_as_unavailable(
    tmp_path: Path,
    monkeypatch,
) -> None:
    executable = tmp_path / "tool"
    executable.write_text("tool", encoding="utf-8")
    monkeypatch.setattr(
        "kicad_mcp.diagnostics.subprocess.run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            [str(executable), "--version"],
            2,
            stdout="tool 1.0.0",
            stderr="failed",
        ),
    )

    assert _development_tool_version("tool", executable, ["--version"]) is None


def test_cli_top_level_version_alias_does_not_start_mcp_server(monkeypatch) -> None:
    from kicad_mcp import __version__

    monkeypatch.setattr(
        "kicad_mcp.server._run_server_from_options",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("must not start server")),
    )
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == __version__


def test_development_doctor_current_stable_cli_reference(monkeypatch) -> None:
    root = Path(__file__).resolve().parents[2]
    monkeypatch.setattr(
        "kicad_mcp.diagnostics._development_tool_version",
        lambda name, _path, _args: "10.0.9" if name == "kicad-cli" else None,
    )
    development = build_development_diagnostics(root, cli_found=True, ipc_reachable=False)
    cli = next(tool for tool in development.tools if tool.name == "kicad-cli")
    assert cli.classification == "live-kicad"
    assert cli.expected_version == "10.0.9"
    assert cli.actual_version == "10.0.9"
    assert cli.status == "ok"
    assert development.capability_mode == "headless-kicad"
