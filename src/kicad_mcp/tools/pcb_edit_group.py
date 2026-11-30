"""One-call native PCB edit groups for clients without process affinity."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer as FastMCP
from pydantic import BaseModel, ConfigDict, Field

from kicad_mcp.models.pcb import AddTrackInput, AddViaInput, CoordMM
from kicad_mcp.pcb.live_edit_runtime import REVIEWED_LIVE_MUTATIONS
from kicad_mcp.pcb.transaction_lifecycle import PcbTransactionLifecycleService

from .metadata import requires_kicad_running


class MoveEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    tool_name: Literal["pcb_move_footprint"]
    reference: str = Field(min_length=1, max_length=128)
    x_mm: CoordMM
    y_mm: CoordMM
    rotation_deg: float | None = None


class TrackEdit(AddTrackInput):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    tool_name: Literal["pcb_add_track"]


class ViaEdit(AddViaInput):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    tool_name: Literal["pcb_add_via"]
    from_layer: str = ""
    to_layer: str = ""


class DeleteEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_name: Literal["pcb_delete_items"]
    item_ids: list[str] = Field(min_length=1, max_length=100)


class FlipEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_name: Literal["pcb_set_footprint_layer"]
    reference: str = Field(min_length=1, max_length=128)
    layer: Literal["F.Cu", "B.Cu", "F_Cu", "B_Cu"]


type EditOperation = Annotated[
    MoveEdit | TrackEdit | ViaEdit | DeleteEdit | FlipEdit,
    Field(discriminator="tool_name"),
]
type EditOperations = Annotated[list[EditOperation], Field(min_length=1, max_length=16)]
type NativeMutation = Callable[..., str]


def register(
    mcp: FastMCP,
    *,
    get_service: Callable[[], PcbTransactionLifecycleService],
    get_expected_board: Callable[[], Path | None],
    mutations: Mapping[str, NativeMutation],
) -> None:
    """Register a bounded composition of the same reviewed native tools."""
    expected = {
        "pcb_move_footprint",
        "pcb_add_track",
        "pcb_add_via",
        "pcb_delete_items",
        "pcb_set_footprint_layer",
    }
    if set(mutations) != expected or not all(
        REVIEWED_LIVE_MUTATIONS.get(name) for name in expected
    ):
        raise ValueError("Invalid native edit-group registry.")

    @mcp.tool()
    @requires_kicad_running
    def pcb_apply_edit_group(
        operations: EditOperations, disposition: Literal["commit", "drop"] = "commit"
    ) -> dict[str, object]:
        """Apply up to 16 reviewed native PCB edits as one verified undo step.

        All operations and their arguments are submitted together. Use commit
        to publish or drop to stage and verify restoration without publishing.
        A failed/refused mutation rolls back the group when that can be proved;
        recovery-required means inspect KiCad before another edit. Does not
        save the board to disk. Use pcb_save separately after verification.
        """
        expected_board = get_expected_board()
        if expected_board is None:
            return {
                "success": False,
                "outcome": "not_started",
                "mutation_count": 0,
                "reason": "selected_board_required",
                "saved_to_disk": False,
                "recovery_required": False,
            }
        callbacks = [
            (
                operation.tool_name,
                partial(
                    mutations[operation.tool_name],
                    **operation.model_dump(exclude={"tool_name"}),
                ),
            )
            for operation in operations
        ]
        return get_service().apply_group(
            callbacks, disposition=disposition, expected_board=expected_board
        )
