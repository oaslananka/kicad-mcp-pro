"""The public tool around the BoardReadyOps run."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from threading import Event

import anyio
import pytest
from mcp.server.mcpserver import MCPServer

from kicad_mcp.models.boardreadyops import BoardReadyOpsReport
from kicad_mcp.server import build_server
from kicad_mcp.tools import boardreadyops
from kicad_mcp.tools.metadata import infer_tool_annotations
from kicad_mcp.validation import boardreadyops_runner
from tests.conftest import call_tool_payload


def test_annotations_say_that_the_tool_only_reads() -> None:
    annotations = infer_tool_annotations("run_boardreadyops")
    assert annotations.read_only_hint is True
    assert annotations.destructive_hint is None


@pytest.mark.anyio
async def test_missing_program_is_a_normal_answer(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(boardreadyops_runner, "find_command", lambda: None)
    payload = await call_tool_payload(build_server("pcb"), "run_boardreadyops", {})
    assert isinstance(payload, dict)
    assert (payload["status"], payload["outcome"]) == ("not_installed", "unknown")


@pytest.mark.anyio
async def test_cancelled_call_stops_the_run() -> None:
    started, stopped = Event(), Event()

    def run(cancel: Event | None) -> BoardReadyOpsReport:
        started.set()
        if cancel is not None and cancel.wait(10):
            stopped.set()
        return BoardReadyOpsReport(status="failed", summary="stopped")

    server = MCPServer("test")
    boardreadyops.register(server, boardreadyops.BoardReadyOpsDependencies(run=run))
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(server.call_tool, "run_boardreadyops", {})
        await anyio.to_thread.run_sync(started.wait, 10)
        tasks.cancel_scope.cancel()
    end = time.monotonic() + 5
    while not stopped.is_set() and time.monotonic() < end:
        threading.Event().wait(0.02)
    assert stopped.is_set()
