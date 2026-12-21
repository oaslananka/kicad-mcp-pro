"""Service behind ``pcb_set_board_outline_file``: board lookup, open-board guard, verified write.

All KiCad-facing fragility lives in ``offline_outline``; this layer only wires the injected
board/guard/CLI callables so it stays unit-testable without a KiCad process.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .offline_outline import (
    OutlineSpec,
    OutlineWriteError,
    RunCli,
    apply_outline_to_file,
)


class PcbOutlineFileService:
    """Write the board outline into the configured ``.kicad_pcb`` file."""

    def __init__(
        self,
        *,
        board_file: Callable[[], Path | None],
        allowed_root: Callable[[], Path],
        run_cli: RunCli,
        guard: Callable[[str, bool], str | None],
        finalize: Callable[[bool], str],
    ) -> None:
        self._board_file = board_file
        self._allowed_root = allowed_root
        self._run_cli = run_cli
        self._guard = guard
        self._finalize = finalize

    def set_outline(
        self,
        x_mm: float,
        y_mm: float,
        width_mm: float,
        height_mm: float,
        corner_radius_mm: float,
        replace: bool,
        allow_open_board: bool,
    ) -> str:
        """Verify and publish the outline; return a human-readable evidence summary."""
        if refusal := self._guard("board outline write", allow_open_board):
            raise OutlineWriteError(refusal)
        board = self._board_file()
        if board is None:
            raise OutlineWriteError(
                "No PCB file is configured. Call kicad_set_project() or set KICAD_MCP_PCB_FILE."
            )
        result = apply_outline_to_file(
            board,
            OutlineSpec(x_mm, y_mm, width_mm, height_mm, corner_radius_mm),
            allowed_root=self._allowed_root(),
            run_cli=self._run_cli,
            replace=replace,
        )
        shape = (
            "rectangle" if corner_radius_mm == 0 else f"rounded rectangle r={corner_radius_mm:g}"
        )
        return (
            f"Board outline written: {shape} {width_mm:g} x {height_mm:g} mm at "
            f"({x_mm:g}, {y_mm:g}); {result.items_written} Edge.Cuts item(s) added, "
            f"{result.items_removed} replaced. Verified by kicad-cli (format "
            f"{result.board_version}). Backup: {result.backup_path.name}.\n"
            f"{self._finalize(allow_open_board)}"
        )
