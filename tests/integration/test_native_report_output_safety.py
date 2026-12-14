"""Native read-only stdio acceptance for confined report generation."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from kicad_mcp.config import reset_config
from kicad_mcp.server import build_server
from kicad_mcp.tools import pcb
from kicad_mcp.tools.schematic import _symbol_library_file
from tests.conftest import call_tool_text, tool_text
from tests.integration.test_kicad_cli_smoke import _run_kicad_cli
from tests.unit.test_report_output_safety import _unsafe_entry


@pytest.mark.anyio
@pytest.mark.slow
@pytest.mark.mcp_mode("write")
async def test_native_report_destinations_are_confined(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = shutil.which("kicad-cli")
    if cli is None:
        pytest.skip("Native KiCad CLI required")
    if not _run_kicad_cli(Path(cli), "version").stdout.strip().startswith("10."):
        pytest.skip("Native acceptance uses KiCad 10")
    home = tmp_path / "home"
    home.mkdir()
    env = {
        "HOME": str(home),
        "USERPROFILE": str(home),
        "PATH": os.environ.get("PATH", ""),
        "KICAD_CONFIG_HOME": str(tmp_path / "config"),
        "KICAD_DOCUMENTS_HOME": str(tmp_path / "documents"),
        "KICAD_MCP_KICAD_CLI": cli,
        "KICAD_MCP_KICAD_SOCKET_PATH": str(tmp_path / "unbound.sock"),
        "KICAD_MCP_WORKSPACE_ROOT": str(tmp_path),
        "KICAD_MCP_TELEMETRY_ENABLED": "false",
        "KICAD_MCP_HEADLESS": "true",
    }
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    reset_config()
    symbol = _symbol_library_file("Device")
    if symbol is None:
        pytest.skip("Official Device symbol library required")
    try:
        footprint = pcb._footprint_file("Resistor_SMD", "R_0805_2012Metric")
    except FileNotFoundError:
        pytest.skip("Official resistor footprint required")
    if not footprint.is_file():
        pytest.skip("Official resistor footprint required")
    server = build_server("full")
    assert "Created project" in await call_tool_text(
        server,
        "kicad_create_new_project",
        {"path": str(tmp_path), "name": "safe", "confirm_overwrite": False},
    )
    project = tmp_path / "safe"
    (project / "sym-lib-table").write_text(
        '(sym_lib_table (version 7) (lib (name "Device")(type "KiCad")'
        f'(uri "{symbol.as_posix()}")(options "")(descr "")))',
        encoding="utf-8",
    )
    (project / "fp-lib-table").write_text(
        '(fp_lib_table (version 7) (lib (name "Resistor_SMD")(type "KiCad")'
        f'(uri "{footprint.parent.as_posix()}")(options "")(descr "")))',
        encoding="utf-8",
    )
    result = await call_tool_text(
        server,
        "sch_build_circuit",
        {
            "symbols": [
                {
                    "library": "Device",
                    "symbol_name": "R",
                    "reference": ref,
                    "value": "10k",
                    "footprint": "Resistor_SMD:R_0805_2012Metric",
                }
                for ref in ("R1", "R2")
            ],
            "nets": [
                {"name": "TEST_A", "endpoints": ["R1.1", "R2.1"]},
                {"name": "TEST_B", "endpoints": ["R1.2", "R2.2"]},
            ],
            "auto_layout": True,
        },
    )
    assert "collision-safe" in result, result
    result = await call_tool_text(server, "pcb_sync_from_schematic", {"auto_place": False})
    assert "New footprints added: 2" in result, result
    output = project / "output"
    assert output.is_dir()
    sentinel = tmp_path / "sentinel.txt"
    sentinel.write_bytes(b"private scratch sentinel")
    board, schematic = project / "safe.kicad_pcb", project / "safe.kicad_sch"
    source = (board.read_bytes(), schematic.read_bytes())
    env.update(
        {
            "KICAD_MCP_PROJECT_DIR": str(project),
            "KICAD_MCP_WORKSPACE_ROOT": str(project),
            "KICAD_MCP_OPERATING_MODE": "readonly",
            "KICAD_MCP_SYMBOL_LIBRARY_DIR": str(symbol.parent),
            "KICAD_MCP_FOOTPRINT_LIBRARY_DIR": str(footprint.parent.parent),
        }
    )
    for profile in ("default", "full"):
        params = StdioServerParameters(
            command=sys.executable,
            args=["-c", "from kicad_mcp.cli_bootstrap import main; main()"],
            env={**env, "KICAD_MCP_PROFILE": profile},
            cwd=str(home),
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            if profile == "default":
                name = "erc_report.json"
                result = await session.call_tool("run_erc", {"save_report": True})
                assert "ERC summary" in tool_text(result)
                assert "sheets" in json.loads((output / name).read_text(encoding="utf-8"))
                bounded = await session.call_tool("run_erc", {"detail_limit": 0})
                assert not bounded.is_error
                summary = json.loads(tool_text(bounded))
                token = summary["metadata"]["report_token"]
                assert token
                report_bytes = (output / name).read_bytes()
                continued = await session.call_tool(
                    "run_erc", {"detail_limit": 5, "report_token": token}
                )
                assert not continued.is_error
                page = json.loads(tool_text(continued))
                assert page["verdict"] == summary["verdict"]
                assert page["metadata"]["total_findings"] == summary["metadata"]["total_findings"]
                assert (output / name).read_bytes() == report_bytes
                resource = await session.read_resource("kicad://erc/latest")
                assert "ERC latest results" in tool_text(resource.contents)
            else:
                name = "pcb_sync.net"
                result = await session.call_tool("pcb_transfer_quality_gate", {})
                assert "PCB transfer quality gate: PASS" in tool_text(result), tool_text(result)
                assert (output / name).is_file()
            target = output / name
            target.unlink()
            _unsafe_entry(target, "symlink", sentinel)
            try:
                if profile == "default":
                    result = await session.call_tool("run_erc", {"save_report": True})
                    assert "redirected or non-regular" in tool_text(result)
                    resource = await session.read_resource("kicad://erc/latest")
                    assert "redirected or non-regular" in tool_text(resource.contents)
                else:
                    result = await session.call_tool("pcb_transfer_quality_gate", {})
                    assert "PCB transfer quality gate: BLOCKED" in tool_text(result)
                assert sentinel.read_bytes() == b"private scratch sentinel"
                assert target.is_symlink()
                assert (board.read_bytes(), schematic.read_bytes()) == source
            finally:
                target.unlink()
    # Exercise the write-mode consumer as well: forcing the electrical gate
    # must not bypass unsafe destination validation or mutate the PCB.
    target = output / "pcb_sync.net"
    _unsafe_entry(target, "symlink", sentinel)
    try:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-c", "from kicad_mcp.cli_bootstrap import main; main()"],
            env={**env, "KICAD_MCP_PROFILE": "full", "KICAD_MCP_OPERATING_MODE": "write"},
            cwd=str(home),
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(
                "pcb_sync_from_schematic",
                {"force": True, "auto_place": False, "update_pad_nets": True},
            )
            assert "redirected or non-regular" in tool_text(result)
            assert sentinel.read_bytes() == b"private scratch sentinel"
            assert target.is_symlink()
            assert (board.read_bytes(), schematic.read_bytes()) == source
    finally:
        target.unlink()
    assert not list(output.glob(".report-*"))
