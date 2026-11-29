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
    assert "--unshare-all" in args and "--clearenv" in args
    assert "--bind" not in args and "--bind-try" not in args
    assert args[args.index("--size") + 1] == str(8 * 1048576)
    assert args[args.index("--tmpfs") + 1] == "/scratch"
    assert args[-2:] == ["ngspice", "8"]
    assert all(mount in args for mount in ("/dev/pts", "/proc", "/dev", "/"))
    with pytest.raises(ValueError):
        worker.sandbox_command("ngspice", tmp_path, tmp_path, tmp_path, 65)
