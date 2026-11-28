"""Thin FastMCP adapter for differential-pair skew analysis."""

# pyright: reportUnusedFunction=false

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from mcp.server.mcpserver import MCPServer as FastMCP

from ..connection import get_board
from ..models.signal_integrity import DifferentialPairSkewInput
from ..models.verdict import VerdictReport
from ..pcb.pair_topology import PairGeometry, inspect_pair_geometry
from ..signal_integrity.differential_pair_skew import (
    DielectricHeightProvider,
    SignalIntegrityDifferentialPairSkewService,
    SkewBudgetResolver,
)
from ..utils.units import nm_to_mm
from .design_intent_state import resolve_design_intent

_DEFAULT_OUTER_DIELECTRIC_MM = 0.18
_DEFAULT_DIFF_SKEW_BUDGET_PS = 10.0


def _stackup_layers() -> list[object]:
    stackup = get_board().get_stackup()
    return list(getattr(stackup, "layers", []))


def _is_copper_layer(layer: object) -> bool:
    material = str(getattr(layer, "material_name", "") or "").casefold()
    if material == "copper":
        return True
    layer_name = str(getattr(layer, "layer", ""))
    return "Cu" in layer_name


def _outer_dielectric_height_mm() -> float:
    layers = _stackup_layers()
    seen_outer_copper = False
    for layer in layers:
        if _is_copper_layer(layer) and not seen_outer_copper:
            seen_outer_copper = True
            continue
        if seen_outer_copper and not _is_copper_layer(layer):
            thickness_nm = int(getattr(layer, "thickness", 0))
            if thickness_nm > 0:
                return nm_to_mm(thickness_nm)
    return _DEFAULT_OUTER_DIELECTRIC_MM


def _resolve_skew_budget_ps(net_p: str, net_n: str) -> tuple[float, str]:
    """Return the effective skew budget and its source."""
    resolution = resolve_design_intent()
    interfaces = getattr(resolution.resolved, "interfaces", []) or []
    matched: list[float] = []
    for iface in interfaces:
        budget = getattr(iface, "diff_skew_max_ps", None)
        if not budget or budget <= 0:
            continue
        prefix = (getattr(iface, "net_prefix", "") or "").strip()
        if prefix and (net_p.startswith(prefix) and net_n.startswith(prefix)):
            matched.append(budget)
    if matched:
        value = min(matched)
        return value, f"design-intent interface budget {value:.1f} ps"
    return _DEFAULT_DIFF_SKEW_BUDGET_PS, (
        f"conservative default {_DEFAULT_DIFF_SKEW_BUDGET_PS:.1f} ps — no matching interface; "
        "set diff_skew_max_ps via project_set_design_intent"
    )


@dataclass(frozen=True)
class SignalIntegrityDifferentialPairSkewDependencies:
    service: SignalIntegrityDifferentialPairSkewService
    dielectric_height_provider: DielectricHeightProvider
    budget_resolver: SkewBudgetResolver
    geometry_provider: Callable[[str, str], PairGeometry]


def _default_dependencies() -> SignalIntegrityDifferentialPairSkewDependencies:
    return SignalIntegrityDifferentialPairSkewDependencies(
        service=SignalIntegrityDifferentialPairSkewService(),
        dielectric_height_provider=lambda: _outer_dielectric_height_mm(),
        budget_resolver=lambda net_p, net_n: _resolve_skew_budget_ps(net_p, net_n),
        geometry_provider=lambda net_p, net_n: inspect_pair_geometry(get_board(), net_p, net_n),
    )


def _unverified_report(payload: DifferentialPairSkewInput, geometry: PairGeometry) -> VerdictReport:
    detail = geometry.detail()
    p, n = payload.net_p, payload.net_n
    missing_only = bool(geometry.issues) and all(
        issue.endswith(": no routed tracks.") for issue in geometry.issues
    )
    if missing_only:
        detail += (
            " Could not compute differential-pair skew because one or both nets "
            "have no routed track segments on the active board."
        )
    if p in geometry.lengths and n in geometry.lengths and p != n:
        delta = abs(geometry.lengths[p] - geometry.lengths[n])
        detail += f" Skew: {delta:.3f} mm (aggregate straight-track length difference only)."
    return VerdictReport.from_text_verdict(
        text=f"Differential-pair skew analysis (WARN): {p} / {n}. {detail}",
        summary=detail,
        verdict="WARN",
        source="si_check_differential_pair_skew",
        evidence=[
            {
                "net_p": p,
                "net_n": n,
                "topology_issues": geometry.issues,
                "aggregate_lengths_mm": geometry.lengths,
                "physical_verified": False,
            }
        ],
        remediation=(
            "Route both differential-pair nets, then rerun si_check_differential_pair_skew()."
            if missing_only
            else "Review pair identity, route endpoints and topology before estimating delay."
        ),
        failure_mode="configuration" if missing_only else "manual_review",
        metadata={"domain": "signal_integrity"},
    )


def _analyze(
    deps: SignalIntegrityDifferentialPairSkewDependencies,
    payload: DifferentialPairSkewInput,
    skew_budget_ps: float,
) -> VerdictReport:
    geometry = deps.geometry_provider(payload.net_p, payload.net_n)
    if not geometry.eligible:
        return _unverified_report(payload, geometry)
    return deps.service.analyze(
        payload=payload,
        lengths=geometry.lengths,
        skew_budget_ps=skew_budget_ps,
        track_width_provider=lambda name: sum(geometry.widths[name]) / len(geometry.widths[name]),
        dielectric_height_provider=deps.dielectric_height_provider,
        budget_resolver=deps.budget_resolver,
        geometry_note=geometry.detail(),
    )


def register(
    mcp: FastMCP,
    dependencies: SignalIntegrityDifferentialPairSkewDependencies | None = None,
) -> None:
    """Register differential-pair skew analysis tools."""
    deps = dependencies or _default_dependencies()

    @mcp.tool()
    def si_check_differential_pair_skew(
        net_p: str,
        net_n: str,
        er: float = 4.2,
        trace_type: str = "microstrip",
        skew_budget_ps: float = 0.0,
    ) -> VerdictReport:
        """Estimate differential-pair length skew and delay mismatch from board tracks.

        Review straight same-layer endpoint chains before estimating delay.
        Estimates use assumed material, stackup and spacing, not verified propagation.
        The explicit budget or matching interface budget (otherwise advisory default)
        determines estimated mismatch severity. WARN if evidence is incomplete;
        FAIL for an estimated mismatch beyond twice the budget. No physical PASS.
        """
        payload = DifferentialPairSkewInput(
            net_p=net_p,
            net_n=net_n,
            er=er,
            trace_type=trace_type,
        )
        return _analyze(deps, payload, skew_budget_ps)
