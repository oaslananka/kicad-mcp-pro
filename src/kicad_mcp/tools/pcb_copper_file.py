"""Thin FastMCP adapter for the file-backed track and via tool."""

# pyright: reportUnusedFunction=false

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from mcp.server.mcpserver import MCPServer as FastMCP
from pydantic import BaseModel, ConfigDict

from ..pcb.offline_copper import TrackSpec, ViaSpec
from .metadata import headless_compatible


class FileTrack(BaseModel):
    """One straight track segment; layer accepts ``F.Cu`` or ``F_Cu`` style names."""

    model_config = ConfigDict(extra="forbid")

    x1_mm: float
    y1_mm: float
    x2_mm: float
    y2_mm: float
    layer: str = "F.Cu"
    width_mm: float = 0.25
    net_name: str = ""


class FileVia(BaseModel):
    """One through via (F.Cu to B.Cu)."""

    model_config = ConfigDict(extra="forbid")

    x_mm: float
    y_mm: float
    diameter_mm: float = 0.8
    drill_mm: float = 0.4
    net_name: str = ""


class CopperFileService(Protocol):
    """Minimal service contract required by the copper-file adapter."""

    def add_copper(
        self,
        tracks: Sequence[TrackSpec],
        vias: Sequence[ViaSpec],
        allow_open_board: bool,
    ) -> str: ...


@dataclass(frozen=True)
class PcbCopperFileDependencies:
    """Copper-file dependencies injected by the composition root."""

    service: CopperFileService


def register(mcp: FastMCP, dependencies: PcbCopperFileDependencies) -> None:
    """Register the file-backed track and via tool."""
    service = dependencies.service

    @mcp.tool()
    @headless_compatible
    def pcb_add_copper_file(
        tracks: list[FileTrack] | None = None,
        vias: list[FileVia] | None = None,
        allow_open_board: bool = False,
    ) -> str:
        """Add explicit tracks and through vias directly into the .kicad_pcb file.

        File-backed and headless: needs no KiCad GUI or IPC. This only places the copper you
        specify; it does not plan routes and does not gate on DRC, so review the result with
        run_drc. Nets are matched by name and must already exist on the board. Only KiCad 10
        boards with a verified format version are accepted; kicad-cli must parse the candidate
        and keep every new item when it re-saves it before the file is replaced, and a backup is
        kept. Repeating an identical request is a no-op. Refuses while the board is open in
        KiCad unless ``allow_open_board=True``, which asks KiCad to reload the file afterwards.

        Args:
            tracks: Straight segments with x1_mm, y1_mm, x2_mm, y2_mm, layer, width_mm, net_name.
            vias: Through vias with x_mm, y_mm, diameter_mm, drill_mm, net_name.
            allow_open_board: Write even if the board is open in KiCad, then reload it.

        Returns:
            Evidence summary of the verified write.
        """
        return service.add_copper(
            [
                TrackSpec(
                    start=(track.x1_mm, track.y1_mm),
                    end=(track.x2_mm, track.y2_mm),
                    layer=track.layer,
                    width_mm=track.width_mm,
                    net=track.net_name,
                )
                for track in tracks or []
            ],
            [
                ViaSpec(
                    at=(via.x_mm, via.y_mm),
                    diameter_mm=via.diameter_mm,
                    drill_mm=via.drill_mm,
                    net=via.net_name,
                )
                for via in vias or []
            ],
            allow_open_board,
        )
