"""Fixed, model-free host exchange; no task/benchmark authority."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts.probe_codex_native_pcb import _fixed_exchange, _host_command, _host_config
from scripts.reference_native_pcb_transport import _NATIVE_TOOLS


def test_host_mounts_and_config_are_fixed(tmp_path: Path) -> None:
    command = _host_command(tmp_path / "codex", tmp_path / "bridge.py", tmp_path / "host")
    assert command[:4] == ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--clearenv"]
    assert command[-4:] == ["--", "/codex", "app-server", "--stdio"]
    assert "--share-net" not in command
    assert command[command.index("--bind") + 1 : command.index("--bind") + 3] == [
        str(tmp_path / "host"),
        "/work",
    ]
    assert command.count("--bind") == 1
    config = _host_config()
    assert 'command = "/usr/bin/python3"' in config
    assert 'args = ["/bridge.py", "/work/relay.sock"]' in config
    assert 'approval_policy = "never"' in config
    assert 'sandbox_mode = "read-only"' in config


@pytest.mark.parametrize("bad", ["none", "inventory", "pre-save", "proof"])
def test_only_fixed_direct_mcp_exchange(bad: str) -> None:
    proof = {"project_digest": "sha256:" + "a" * 64, "report_sha256": "b" * 64}
    tools = dict.fromkeys(_NATIVE_TOOLS | {"run_drc"}, {})
    if bad == "inventory":
        tools["extra"] = {}
    rpc = Mock()
    rpc.request.side_effect = [
        {},
        {"thread": {"id": "private"}},
        {"data": [{"name": "kicad", "runtimeStatus": "connected", "tools": tools}]},
        {"isError": bad != "pre-save"},
        {"isError": False},
        {"isError": False},
        {
            "isError": False,
            "_meta": {"saved_drc": {} if bad == "proof" else proof},
            "structuredContent": {"verdict": "FAIL"},
        },
    ]
    if bad != "none":
        with pytest.raises(ValueError):
            _fixed_exchange(rpc)
    else:
        assert _fixed_exchange(rpc) == proof
        assert [call.args[1] for call in rpc.request.call_args_list] == [
            "initialize",
            "thread/start",
            "mcpServerStatus/list",
            *["mcpServer/tool/call"] * 4,
        ]
