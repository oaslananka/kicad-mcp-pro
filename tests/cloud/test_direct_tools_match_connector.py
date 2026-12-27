"""Every published Cloud tool must be what the owner's Connector really serves."""

from __future__ import annotations

import json
import re
import runpy
from pathlib import Path

import pytest

from kicad_mcp.cloud_generic_mcp_bridge import LONG_READ_MCP_TOOLS, is_generic_cloud_tool_safe
from kicad_mcp.config import reset_config
from kicad_mcp.operating_modes import OperatingMode, tool_required_mode
from kicad_mcp.server import build_server

ROOT = Path(__file__).resolve().parents[2]
generator = runpy.run_path(str(ROOT / "scripts" / "build_cloud_direct_tools.py"))


@pytest.mark.anyio
async def test_published_tools_match_the_connector_surface(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KICAD_MCP_OPERATING_MODE", "write")
    monkeypatch.setenv("KICAD_MCP_PROFILE", "expert")
    # Some tools are served only while the owner has the board open in KiCad.
    monkeypatch.setattr("kicad_mcp.server._ipc_runtime_allows_tool", lambda *_: True)
    reset_config()
    served = {tool.name: tool for tool in await build_server("expert").list_tools()}
    catalog = json.loads(generator["LOCAL"].read_text(encoding="utf-8"))

    for tool in [*generator["build"](catalog), *generator["build_preview"](catalog)]:
        name = tool["name"]
        assert is_generic_cloud_tool_safe(name), name
        assert name in served, name
        local = served[name].input_schema
        published = tool["inputSchema"]
        for key, value in published["properties"].items():
            expected = dict(local["properties"][key])
            if key in published.get("required", []):
                expected.pop("default", None)
            shown = {k: v for k, v in value.items() if k != "description"}
            assert shown == expected, f"{name}.{key}"
        # Cloud may ask for more, but never for less than the Connector needs.
        assert set(local.get("required", [])) <= set(published.get("required", [])), name
        required = tool_required_mode(name)
        assert required in {OperatingMode.READONLY, OperatingMode.WRITE}, name
        assert (required == OperatingMode.WRITE) == (tool["accessMode"] == "write"), name


def test_cloud_waits_as_long_as_the_connector_for_the_same_checks() -> None:
    source = (ROOT / "apps/cloud/src/connector-ws.ts").read_text(encoding="utf-8")
    listed = re.search(r"LONG_CHECK_TOOLS[^\[]*\[([^\]]*)\]", source)
    assert listed is not None
    assert set(re.findall(r'"(\w+)"', listed.group(1))) == LONG_READ_MCP_TOOLS
