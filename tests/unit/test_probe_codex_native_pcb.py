"""Fixed, model-free host exchange; no task/benchmark authority."""

import sys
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


@pytest.mark.skipif(sys.platform != "linux", reason="Linux SIGTERM semantics")
def test_runner_sigterm_unwinds_and_restores_handler(monkeypatch) -> None:
    import os
    import signal

    from scripts import probe_codex_native_pcb as runner

    previous = signal.getsignal(signal.SIGTERM)
    cleaned = []

    def interrupted(*args: object) -> None:
        try:
            assert signal.getsignal(signal.SIGTERM) != previous
            os.kill(os.getpid(), signal.SIGTERM)
        finally:
            cleaned.append(True)

    monkeypatch.setattr(runner, "probe", interrupted)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "probe",
            "--revision",
            "a" * 40,
            "--fixture",
            "/fixture",
            "--fixture-digest",
            "sha256:" + "b" * 64,
            "--session-evidence-root",
            "/evidence",
            "--codex",
            "/codex",
            "--codex-sha256",
            "c" * 64,
        ],
    )
    assert runner.main() == 2
    assert cleaned == [True]
    assert signal.getsignal(signal.SIGTERM) == previous


def test_unexpected_host_executable_is_rejected_before_launch(tmp_path: Path) -> None:
    from scripts.probe_codex_native_pcb import _run_owned_exchange

    native = Mock()
    native.poll.return_value = None
    with pytest.raises(ValueError, match="unexpected host executable"):
        _run_owned_exchange(native, tmp_path, ["/unexpected"])
    native.terminate.assert_called_once()
    native.wait.assert_called_once()


@pytest.mark.parametrize("bad", ["none", "revision", "digest", "relative", "alias", "same"])
def test_native_command_binds_values_to_fixed_options(tmp_path: Path, bad: str) -> None:
    from scripts.probe_codex_native_pcb import _native_command

    source = tmp_path / "source"
    evidence = tmp_path / "evidence"
    source.mkdir()
    evidence.mkdir()
    revision = "a" * 40
    digest = "sha256:" + "b" * 64
    if bad == "revision":
        revision = "--retain-evidence"
    elif bad == "digest":
        digest = "--approved-project-digest"
    elif bad == "relative":
        source = Path("--help")
    elif bad == "alias":
        alias = tmp_path / "alias"
        alias.mkdir()
        source = alias / ".." / "source"
    elif bad == "same":
        evidence = source

    if bad != "none":
        with pytest.raises(ValueError):
            _native_command(revision, source, digest, evidence, tmp_path)
    else:
        assert _native_command(revision, source, digest, evidence, tmp_path) == [
            "./.venv/bin/python",
            "-m",
            "scripts.reference_native_pcb_transport",
            "--retain-evidence",
            f"--approved-source-revision={revision}",
            f"--fixture-project-dir={source}",
            f"--approved-project-digest={digest}",
            f"--session-evidence-root={evidence}",
        ]
