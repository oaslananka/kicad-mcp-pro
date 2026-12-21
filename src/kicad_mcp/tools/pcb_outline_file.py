"""Thin FastMCP adapter for the file-backed board outline tool."""

# pyright: reportUnusedFunction=false

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from mcp.server.mcpserver import MCPServer as FastMCP

from .metadata import headless_compatible


class OutlineFileService(Protocol):
    """Minimal service contract required by the outline-file adapter."""

    def set_outline(
        self,
        x_mm: float,
        y_mm: float,
        width_mm: float,
        height_mm: float,
        corner_radius_mm: float,
        replace: bool,
        allow_open_board: bool,
    ) -> str: ...


@dataclass(frozen=True)
class PcbOutlineFileDependencies:
    """Outline-file dependencies injected by the composition root."""

    service: OutlineFileService


def register(mcp: FastMCP, dependencies: PcbOutlineFileDependencies) -> None:
    """Register the file-backed board outline tool."""
    service = dependencies.service

    @mcp.tool()
    @headless_compatible
    def pcb_set_board_outline_file(
        width_mm: float,
        height_mm: float,
        x_mm: float = 100.0,
        y_mm: float = 50.0,
        corner_radius_mm: float = 0.0,
        replace: bool = False,
        allow_open_board: bool = False,
    ) -> str:
        """Write a rectangular board outline on Edge.Cuts directly into the .kicad_pcb file.

        File-backed and headless: needs no KiCad GUI or IPC. Only KiCad 10 boards with a
        verified format version are accepted; the candidate is parsed by kicad-cli before the
        file is replaced, and a backup is kept. An existing outline is only replaced when
        ``replace=True``. Refuses while the board is open in KiCad unless
        ``allow_open_board=True``, which asks KiCad to reload the file afterwards.

        Args:
            width_mm: Outline width in millimeters.
            height_mm: Outline height in millimeters.
            x_mm: Left edge X in millimeters.
            y_mm: Top edge Y in millimeters.
            corner_radius_mm: Optional corner radius, less than half the shorter side.
            replace: Replace an existing Edge.Cuts outline.
            allow_open_board: Write even if the board is open in KiCad, then reload it.

        Returns:
            Evidence summary of the verified write.
        """
        return service.set_outline(
            x_mm, y_mm, width_mm, height_mm, corner_radius_mm, replace, allow_open_board
        )
