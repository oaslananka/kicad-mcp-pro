"""Child servers must not import a kicad_mcp package planted in a KiCad project."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from typer.testing import CliRunner

from kicad_mcp import bridge, server
from kicad_mcp.project.stdio_worker import project_worker_parameters
from kicad_mcp.tray import KiCadTrayApp
from kicad_mcp.web import routes

_BASH = shutil.which("bash")
_INSTALLER = Path(__file__).resolve().parents[2] / "scripts" / "install-cloud.sh"


@pytest.fixture
def hostile_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Enter a project whose kicad_mcp package records that it was executed."""
    project = tmp_path / "cloned"
    package = project / "kicad_mcp"
    package.mkdir(parents=True)
    (project / "demo.kicad_pro").write_text("{}", encoding="utf-8")
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "server.py").write_text(
        "from pathlib import Path\nPath('planted-code-ran').touch()\n", encoding="utf-8"
    )
    monkeypatch.delenv("PYTHONSAFEPATH", raising=False)
    monkeypatch.chdir(project)
    return project


def _popen(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    child = MagicMock(pid=4321)
    child.poll.return_value = 0
    child.wait.return_value = 0
    popen = MagicMock(return_value=child)
    monkeypatch.setattr(subprocess, "Popen", popen)
    return popen


def _worker(_monkeypatch: pytest.MonkeyPatch, project: Path) -> list[str]:
    params = project_worker_parameters(project)
    return [params.command, *params.args]


def _watch(_monkeypatch: pytest.MonkeyPatch, _project: Path) -> list[str]:
    return server._build_watch_subprocess_cmd()


def _inspect(monkeypatch: pytest.MonkeyPatch, _project: Path) -> list[str]:
    sock = MagicMock()
    sock.getsockname.return_value = ("127.0.0.1", 45678)
    monkeypatch.setattr(socket, "socket", MagicMock(return_value=sock))
    popen = _popen(monkeypatch)
    result = CliRunner().invoke(server.app, ["inspect"])
    assert result.exit_code == 0, result.output
    return list(popen.call_args.args[0])


def _dashboard_restart(monkeypatch: pytest.MonkeyPatch, _project: Path) -> list[str]:
    execl = MagicMock()
    monkeypatch.setattr(routes.os, "execl", execl)
    monkeypatch.setattr(routes.time, "sleep", lambda _seconds: None)
    routes._restart_process()
    return list(execl.call_args.args[1:])


def _tray(monkeypatch: pytest.MonkeyPatch, _project: Path) -> list[str]:
    popen = _popen(monkeypatch)
    tray_app = KiCadTrayApp()
    monkeypatch.setattr(tray_app, "_show_notification", lambda _message: None)
    tray_app._action_start_server()
    return list(popen.call_args.args[0])


def _bridge_daemon(monkeypatch: pytest.MonkeyPatch, project: Path) -> list[str]:
    popen = _popen(monkeypatch)
    monkeypatch.delattr(os, "fork", raising=False)
    monkeypatch.setattr(bridge, "_bridge_pid_path", lambda: project.parent / "bridge.pid")
    bridge._start_daemon(
        bridge.BridgeState(pairing_code="CODE", port=9090, target_url="http://127.0.0.1:3334")
    )
    return list(popen.call_args.args[0])


@pytest.mark.parametrize(
    "launch", [_worker, _watch, _inspect, _dashboard_restart, _tray, _bridge_daemon]
)
def test_child_server_ignores_package_in_project_directory(
    launch: Callable[[pytest.MonkeyPatch, Path], list[str]],
    hostile_project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monkeypatch.context() as patched:
        command = launch(patched, hostile_project)
    assert command[0] == sys.executable
    # Run the real interpreter arguments, replacing only the server's own options.
    interpreter_args = command[: command.index("kicad_mcp.server") + 1]
    result = subprocess.run(
        [*interpreter_args, "--version"],
        cwd=hostile_project,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert not (hostile_project / "planted-code-ran").exists()
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(sys.platform == "win32" or _BASH is None, reason="requires a POSIX bash")
def test_cloud_installer_does_not_launch_from_project_directory(
    hostile_project: Path, tmp_path: Path
) -> None:
    root = tmp_path / "install-root"
    root.mkdir()
    functions = _INSTALLER.read_text(encoding="utf-8").split("\nmain() {", 1)[0]
    # Stand-in for the installed CLI: report the folder it is started in.
    stubs = """
print_cwd() { pwd -P; }
select_slot() { cli=print_cwd; }
connector_healthy() { :; }
launch_release legacy
"""
    result = subprocess.run(
        [str(_BASH), "-c", functions + stubs],
        cwd=hostile_project,
        env={**os.environ, "INSTALL_ROOT": str(root)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == str(root.resolve())
