"""Thin FastMCP adapter for an installed BoardReadyOps."""

# pyright: reportUnusedFunction=false

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from threading import Event

import anyio
from mcp.server.mcpserver import MCPServer as FastMCP

from ..models.boardreadyops import BoardReadyOpsReport
from .metadata import headless_compatible


@dataclass(frozen=True)
class BoardReadyOpsDependencies:
    """The run that the tool starts, injected by the validation composition root."""

    run: Callable[[Event | None], BoardReadyOpsReport]


def register(mcp: FastMCP, dependencies: BoardReadyOpsDependencies) -> None:
    """Register the BoardReadyOps tool."""

    @mcp.tool()
    @headless_compatible
    async def run_boardreadyops() -> BoardReadyOpsReport:
        """Ask an installed BoardReadyOps for its findings on the active project.

        BoardReadyOps is a separate program with its own release, BOM and manufacturing
        rules. Returns counts, the 20 most severe findings, rules without a result, and the
        paths of its JSON and HTML reports. DRC and ERC are left to run_drc and run_erc.
        Advice only: it changes no design file and no quality gate, and installs nothing.
        """
        cancel = Event()
        try:
            return await anyio.to_thread.run_sync(
                partial(dependencies.run, cancel), abandon_on_cancel=True
            )
        finally:
            cancel.set()
