"""Service behind ``pcb_add_copper_file``: board lookup, open-board guard, verified write.

All KiCad-facing fragility lives in ``offline_copper``; this layer only wires the injected
board/guard/CLI callables so it stays unit-testable without a KiCad process.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from .offline_copper import (
    CopperWriteError,
    CopperWriteResult,
    TrackSpec,
    ViaSpec,
    apply_copper_to_file,
)
from .offline_outline import RunCli

_MAX_TYPES_SHOWN = 5


class PcbCopperFileService:
    """Add tracks and vias to the configured ``.kicad_pcb`` file."""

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

    def add_copper(
        self,
        tracks: Sequence[TrackSpec],
        vias: Sequence[ViaSpec],
        allow_open_board: bool,
    ) -> str:
        """Verify and publish the copper; return a human-readable evidence summary."""
        if refusal := self._guard("track/via write", allow_open_board):
            raise CopperWriteError(refusal)
        board = self._board_file()
        if board is None:
            raise CopperWriteError(
                "No PCB file is configured. Call kicad_set_project() or set KICAD_MCP_PCB_FILE."
            )
        result = apply_copper_to_file(
            board,
            tracks,
            vias,
            allowed_root=self._allowed_root(),
            run_cli=self._run_cli,
        )
        if result.backup_path is None:
            return (
                f"No change: all {result.skipped} requested item(s) are already on the board "
                "(same net, layer and geometry)."
            )
        return (
            f"Copper written: {result.tracks_added} track(s) and {result.vias_added} via(s) added"
            f"{_skipped_note(result)}. Verified by kicad-cli: it parsed the board and kept every "
            f"new item when re-saving it (format {result.board_version}). "
            f"{_drc_note(result)} Backup: {result.backup_path.name}.\n"
            f"{self._finalize(allow_open_board)}"
        )


def _skipped_note(result: CopperWriteResult) -> str:
    return f" ({result.skipped} already present)" if result.skipped else ""


def _drc_note(result: CopperWriteResult) -> str:
    """Report DRC as information only: this writer places copper, it does not route or gate."""
    if not result.violation_count:
        return "kicad-cli DRC on the result reported no violations (run run_drc to confirm)."
    ranked = sorted(result.violation_types.items(), key=lambda item: (-item[1], item[0]))
    shown = ", ".join(f"{name} x{count}" for name, count in ranked[:_MAX_TYPES_SHOWN])
    return (
        f"kicad-cli DRC on the result reported {result.violation_count} violation(s) "
        f"({shown}); this tool does not gate on DRC, so review them with run_drc."
    )
