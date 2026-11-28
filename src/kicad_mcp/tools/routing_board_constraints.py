"""Thin FastMCP adapter for design-intent board constraints."""

# pyright: reportUnusedFunction=false

from __future__ import annotations

from dataclasses import dataclass

from mcp.server.mcpserver import MCPServer as FastMCP

from ..models.tool_result import ToolResult
from ..routing.board_constraints import (
    DesignIntentLoader,
    ReviewedRailConstraint,
    ReviewedRuleWriter,
    RoutingBoardConstraintsService,
)
from .metadata import headless_compatible
from .reviewed_rail_rules import inspect_saved_board


@dataclass(frozen=True)
class RoutingBoardConstraintsDependencies:
    service: RoutingBoardConstraintsService


def dependencies(
    *,
    load_design_intent: DesignIntentLoader,
    write_reviewed_rules: ReviewedRuleWriter,
) -> RoutingBoardConstraintsDependencies:
    return RoutingBoardConstraintsDependencies(
        service=RoutingBoardConstraintsService(
            load_design_intent=load_design_intent,
            write_reviewed_rules=write_reviewed_rules,
            inspect_saved_board=inspect_saved_board,
        )
    )


def register(
    mcp: FastMCP,
    dependencies: RoutingBoardConstraintsDependencies,
) -> None:
    """Register design-intent board-constraint tools."""
    deps = dependencies

    @mcp.tool()
    @headless_compatible
    def generate_board_constraints(
        board_sha256: str = "",
        reviewed_rails: list[ReviewedRailConstraint] | None = None,
    ) -> ToolResult:
        """Generate reviewed rail width rules on an exact saved PCB.

        Call without arguments to inspect the saved PCB identity and eligible names
        without writing. Supply its SHA256 and reviewed net/layer copper thickness,
        temperature rise and fabrication minimum width for each requested rail.
        Uses a first-order IPC-2221 estimate; not manufacturing sign-off.
        Does not infer clearance, vias, impedance, skew or interface constraints.
        Preserves existing rules and refuses ambiguous or conflicting writes.
        """
        return deps.service.generate(board_sha256, reviewed_rails)
