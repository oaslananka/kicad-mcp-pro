"""Generate explicitly reviewed, layer-scoped power trace width constraints."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, Field

from ..models.intent import PowerRailSpec
from ..models.tool_result import ArtifactRef, StateDelta, ToolResult
from ..power_integrity.copper_weight import required_width_mm
from ..utils.sexpr import _sexpr_string


class DesignIntentLike(Protocol):
    @property
    def power_rails(self) -> Sequence[PowerRailSpec]: ...
    @property
    def interfaces(self) -> Sequence[object]: ...


DesignIntentLoader = Callable[[], DesignIntentLike]
TOOL_NAME = "generate_board_constraints"


class ReviewedRailConstraint(BaseModel):
    """Caller-reviewed inputs for one rail on one copper layer."""

    net_name: str = Field(min_length=1, max_length=64)
    layer: str = Field(pattern=r"^(F|B|In([1-9]|[12][0-9]|30))\.Cu$")
    copper_thickness_mm: float = Field(ge=0.001, le=1.0)
    max_temp_rise_c: float = Field(ge=0.1, le=100.0)
    fabrication_min_width_mm: float = Field(gt=0.0, le=100.0)


RuleBatch = list[tuple[str, str]]
ReviewedRuleWriter = Callable[[str, list[ReviewedRailConstraint], RuleBatch], tuple[Path, bool]]


def _literal_name(name: str) -> bool:
    return name.isprintable() and not any(char in name for char in "*?[]\\\"'")


def _rail_rule(rail: ReviewedRailConstraint, current_a: float) -> tuple[str, str]:
    if not _literal_name(rail.net_name):
        raise ValueError("Net name is not a safe literal for native KiCad DRC.")
    if not math.isfinite(current_a) or current_a <= 0:
        raise ValueError("Rail current must be finite and positive.")
    estimate = required_width_mm(
        current_a,
        rail.copper_thickness_mm,
        external=rail.layer in {"F.Cu", "B.Cu"},
        max_temp_rise_c=rail.max_temp_rise_c,
    )
    width = math.ceil(max(estimate, rail.fabrication_min_width_mm) * 10_000) / 10_000
    if not math.isfinite(width) or width > 100:
        raise ValueError("Estimated width exceeds supported rule range; review rail design.")
    name = f"Reviewed rail width {rail.net_name} {rail.layer}"
    condition = f"A.NetName == '{rail.net_name}' && A.Layer == '{rail.layer}'"
    return name, (
        f"(rule {_sexpr_string(name)}\n"
        f"  (condition {_sexpr_string(condition)})\n"
        f"  (constraint track_width (min {width:.4f}mm))\n"
        "  (severity error))"
    )


def _plan_rails(intent: DesignIntentLike, reviewed: list[ReviewedRailConstraint]) -> RuleBatch:
    currents: dict[str, float] = {}
    for spec in intent.power_rails:
        if spec.name in currents:
            raise ValueError(f"Duplicate power rail in intent: {spec.name}")
        currents[spec.name] = spec.current_max_a
    rules: RuleBatch = []
    seen: set[tuple[str, str]] = set()
    for rail in reviewed:
        key = rail.net_name, rail.layer
        if key in seen:
            raise ValueError(f"Duplicate reviewed rail/layer: {rail.net_name} {rail.layer}")
        if rail.net_name not in currents:
            raise ValueError(f"No exact power rail in design intent: {rail.net_name}")
        seen.add(key)
        rules.append(_rail_rule(rail, currents[rail.net_name]))
    return rules


@dataclass(frozen=True)
class RoutingBoardConstraintsService:
    """Write only reviewed rail width rules, with explicit saved-board identity."""

    load_design_intent: DesignIntentLoader
    write_reviewed_rules: ReviewedRuleWriter
    inspect_saved_board: Callable[[], dict[str, object]] | None = None

    def generate(
        self,
        board_sha256: str = "",
        reviewed_rails: list[ReviewedRailConstraint] | None = None,
    ) -> ToolResult:
        intent = self.load_design_intent()
        if not intent.power_rails and not intent.interfaces:
            return ToolResult.failure(
                TOOL_NAME, "No power_rails or interfaces found. Call import_design_spec() first."
            )
        if not reviewed_rails or not board_sha256:
            extra: dict[str, object] = {}
            if self.inspect_saved_board is not None:
                try:
                    extra["saved_board"] = self.inspect_saved_board()
                except (OSError, ValueError) as exc:
                    extra["inspection_error"] = str(exc)
            return ToolResult.failure(
                TOOL_NAME,
                "Provide the saved PCB SHA256 and explicit reviewed_rails: exact net, copper "
                "layer, copper thickness, temperature rise and fabrication minimum width. "
                "High-level intent alone cannot establish physical constraints.",
                extra=extra,
            )
        if len(reviewed_rails) > 128:
            return ToolResult.failure(TOOL_NAME, "At most 128 reviewed rail/layer rules per call.")
        try:
            rules = _plan_rails(intent, reviewed_rails)
            path, changed = self.write_reviewed_rules(board_sha256, reviewed_rails, rules)
        except (OSError, ValueError, OverflowError) as exc:
            return ToolResult.failure(TOOL_NAME, str(exc))
        warnings = [
            "Widths are first-order IPC-2221 estimates using caller-reviewed inputs, "
            "not thermal or manufacturing sign-off. Copper thickness and physical "
            "assumptions require independent verification.",
            "Only explicitly selected rail/layer combinations are covered; "
            "via capacity, clearance, creepage, impedance and skew are not generated.",
        ]
        if intent.interfaces:
            warnings.append(
                "Interface constraints require separately reviewed pair geometry and "
                "stackup evidence; use the dedicated routing and signal-integrity tools."
            )
        return ToolResult.success(
            TOOL_NAME,
            changed=changed,
            warnings=warnings,
            artifacts=[ArtifactRef(path=str(path), kind="dru")],
            extra={
                "saved_board_sha256": board_sha256,
                "reviewed_rails": [rail.model_dump() for rail in reviewed_rails],
                "physical_inputs_verified": False,
                "method": "IPC-2221 first-order estimate",
            },
            state_delta=StateDelta(
                summary="Reviewed rail width rules: "
                + ", ".join(name for name, _ in rules)
                + ". Run drc_check_rule_conflicts() and native DRC.",
                changed_files=[str(path)] if changed else [],
            ),
        )
