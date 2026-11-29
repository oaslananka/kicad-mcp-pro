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
