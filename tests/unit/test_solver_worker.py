"""Boundary checks for the native solver subprocess worker."""

from __future__ import annotations

import os
import platform
from importlib import import_module
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    platform.system() != "Linux", reason="Linux native runtime boundary"
)


def test_readback_requires_all_aggregate_controls(tmp_path: Path) -> None:
    worker = import_module("kicad_mcp.analysis.solver_worker")
    values = {
        "memory.max": "805306368",
        "memory.swap.max": "0",
        "cpu.max": "100000 100000",
        "pids.max": "32",
    }
    for name, value in values.items():
        (tmp_path / name).write_text(value)
    worker.verify_cgroup(tmp_path, 768, 32)
    for name, value in values.items():
        file = tmp_path / name
        file.write_text("max")
        with pytest.raises(ValueError):
            worker.verify_cgroup(tmp_path, 768, 32)
        file.write_text(value)
    (tmp_path / "memory.swap.max").unlink()
    with pytest.raises(OSError):
        worker.verify_cgroup(tmp_path, 768, 32)


def test_capture_rejects_symlink_fifo_and_oversized_file(tmp_path: Path) -> None:
    worker = import_module("kicad_mcp.analysis.solver_worker")
    output = tmp_path / "report"
    output.write_bytes(b"real result")
    assert worker.read_artifact(output) == b"real result"
    link = tmp_path / "link"
    link.symlink_to(output)
    with pytest.raises((ValueError, OSError)):
        worker.read_artifact(link)
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    with pytest.raises(ValueError):
        worker.read_artifact(fifo)
    output.write_bytes(b"x" * (1024 * 1024 + 1))
    with pytest.raises(ValueError):
        worker.read_artifact(output)
    output.write_bytes(b"")
    with pytest.raises(ValueError):
        worker.read_artifact(output)


def test_launch_authorization_rejects_revoked_or_dead_owner(tmp_path: Path) -> None:
    worker = import_module("kicad_mcp.analysis.solver_worker")
    marker = tmp_path / "authorization"
    token = "kicad-mcp-physics-" + "a" * 32
    identity = worker.process_identity(os.getpid())
    marker.write_text(f"{token}\n{os.getpid()}\n{identity}\n")
    worker.verify_authorization(marker, token)
    with pytest.raises(ValueError):
        worker.verify_authorization(marker, "wrong-token")
    marker.write_text(f"{token}\n{os.getpid()}\n0\n")
    with pytest.raises(ValueError):
        worker.verify_authorization(marker, token)
    marker.unlink()
    with pytest.raises(OSError):
        worker.verify_authorization(marker, token)


def test_sandbox_argv_contains_no_host_writable_bind(tmp_path: Path) -> None:
    worker = import_module("kicad_mcp.analysis.solver_worker")
    args = worker.sandbox_command(
        "ngspice", tmp_path, tmp_path / "input", tmp_path / "worker.py", 8
    )
    assert "--unshare-all" in args
    assert "--clearenv" in args
    assert "--bind" not in args
    assert "--bind-try" not in args
    assert args[args.index("--size") + 1] == str(8 * 1048576)
    assert args[args.index("--tmpfs") + 1] == "/scratch"
    assert args[-2:] == ["ngspice", "8"]
    assert all(mount in args for mount in ("/dev/pts", "/proc", "/dev", "/"))
    with pytest.raises(ValueError):
        worker.sandbox_command("ngspice", tmp_path, tmp_path, tmp_path, 65)


@pytest.mark.parametrize("kind", ["ngspice", "elmer"])
@pytest.mark.parametrize("failure", ["none", "quota", "exit", "log_limit"])
def test_capture_exports_only_fixed_artifacts(tmp_path, monkeypatch, capsys, kind, failure) -> None:
    import base64
    import json
    from types import SimpleNamespace

    worker = import_module("kicad_mcp.analysis.solver_worker")
    scratch = tmp_path / "scratch"
    output = tmp_path / "output"
    scratch.mkdir()
    output.mkdir()
    artifact_name = "divider.data" if kind == "ngspice" else "thermal.ep"
    (output / artifact_name).write_bytes(b"measurement")
    (scratch / "native.log").write_bytes(b"native log")
    monkeypatch.setattr(worker, "Path", lambda path: tmp_path / str(path).lstrip("/"))
    monkeypatch.setattr(
        worker.os,
        "statvfs",
        lambda path: SimpleNamespace(f_frsize=4096, f_blocks=1 if failure == "quota" else 256),
    )
    called = []

    def run(args, **kwargs: object):
        called.append(args)
        assert args[0] == (
            "/runtime/usr/bin/ngspice" if kind == "ngspice" else "/runtime/usr/bin/ElmerSolver_mpi"
        )
        assert kwargs["shell"] is False
        kwargs["stdout"].write(b"console")
        return SimpleNamespace(returncode=int(failure == "exit"))

    monkeypatch.setattr(worker.subprocess, "run", run)
    if failure == "log_limit":
        monkeypatch.setattr(worker, "_MAX_BYTES", 12)
        if kind == "elmer":
            (output / artifact_name).write_bytes(b"x" * 13)
    if failure != "none":
        with pytest.raises(ValueError):
            worker._capture(kind, "1")
        assert capsys.readouterr().out == ""
        assert bool(called) == (failure != "quota")
        return
    worker._capture(kind, "1")
    payload = json.loads(capsys.readouterr().out)
    assert base64.b64decode(payload["artifact"]) == b"measurement"
    assert base64.b64decode(payload["log"]) == (
        b"console\nnative log" if kind == "ngspice" else b"console"
    )


def test_launch_requires_correct_cgroup_and_checks_authorization_twice(
    tmp_path, monkeypatch
) -> None:
    worker = import_module("kicad_mcp.analysis.solver_worker")
    cgroup = tmp_path / "cgroup"
    cgroup.write_text("0::/other.service")
    original_path = worker.Path
    monkeypatch.setattr(
        worker, "Path", lambda path: cgroup if path == "/proc/self/cgroup" else original_path(path)
    )
    monkeypatch.setattr(worker, "_stage_directory", lambda: tmp_path, raising=False)
    calls = []
    monkeypatch.setattr(
        worker, "verify_authorization", lambda marker, token: calls.append((marker, token))
    )
    monkeypatch.setattr(
        worker, "verify_cgroup", lambda root, memory, tasks: calls.append((root, memory, tasks))
    )
    monkeypatch.setattr(
        worker, "sandbox_command", lambda *args: ["/usr/bin/bwrap", "--unshare-all"]
    )
    monkeypatch.setattr(
        worker.os, "execv", lambda executable, args: calls.append((executable, args))
    )
    args = (
        "ngspice",
        str(tmp_path),
        "128",
        "8",
        "1",
        "token",
    )
    with pytest.raises(ValueError, match="dedicated cgroup"):
        worker._launch(*args)
    assert len(calls) == 1
    calls.clear()
    cgroup.write_text("0::/test/kicad-mcp-physics.service")
    worker._launch(*args)
    assert calls[0] == calls[2] == (tmp_path / "authorization", "token")
    assert calls[1] == (Path("/sys/fs/cgroup/test/kicad-mcp-physics.service"), 128, 8)
    assert calls[3] == ("/usr/bin/bwrap", ["/usr/bin/bwrap", "--unshare-all"])


def test_stage_directory_rejects_unrelated_or_nonprivate_working_directory(
    tmp_path, monkeypatch
) -> None:
    worker = import_module("kicad_mcp.analysis.solver_worker")
    uid = os.getuid()
    runtime = tmp_path / str(uid)
    runtime.mkdir(mode=0o700)
    stage = runtime / "kicad-physics-123-456-abcdefgh"
    stage.mkdir(mode=0o700)

    class StagePath:
        def __new__(cls, value: str) -> Path:
            return tmp_path if value == "/run/user" else Path(value)

        cwd = staticmethod(Path.cwd)

    monkeypatch.setattr(worker, "Path", StagePath)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="private solver staging"):
        worker._stage_directory()
    monkeypatch.chdir(stage)
    assert worker._stage_directory() == stage
    stage.chmod(0o755)
    with pytest.raises(ValueError, match="Unsafe solver staging"):
        worker._stage_directory()
