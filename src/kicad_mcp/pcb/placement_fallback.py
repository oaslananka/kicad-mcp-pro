"""Bounded deterministic local placement search using a footprint-origin HPWL proxy."""

from __future__ import annotations

import math
from dataclasses import replace

from ..utils.placement import PlacementComponent, PlacementNet

_MAX_COMPONENTS = 128
_MAX_NET_MEMBERSHIPS = 4096
_MAX_PREVIEWS = 8

Position = tuple[float, float]
IncidentSpans = list[tuple[PlacementNet, float]]
RankedMove = tuple[float, PlacementComponent]


def _span(points: list[Position]) -> float:
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return max(xs) - min(xs) + max(ys) - min(ys)


def _incident_spans(
    positions: dict[str, Position], nets: list[PlacementNet]
) -> dict[str, IncidentSpans] | None:
    incident: dict[str, IncidentSpans] = {ref: [] for ref in positions}
    for net in nets:
        if (
            len(net.refs) < 2
            or len(set(net.refs)) != len(net.refs)
            or any(ref not in positions for ref in net.refs)
            or not math.isfinite(net.weight)
            or net.weight <= 0
        ):
            return None
        old = _span([positions[ref] for ref in net.refs])
        for ref in net.refs:
            incident[ref].append((net, old))
    return incident


def _component_moves(
    comp: PlacementComponent,
    positions: dict[str, Position],
    incident: IncidentSpans,
    grid_mm: float,
) -> list[RankedMove]:
    if comp.fixed or not incident:
        return []
    if any(
        not math.isclose(value, round(value / grid_mm) * grid_mm, abs_tol=1e-6, rel_tol=0)
        for value in positions[comp.ref]
    ):
        return []
    moves = []
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        x = round(comp.x + dx * grid_mm, 4)
        y = round(comp.y + dy * grid_mm, 4)
        gain = math.fsum(
            net.weight
            * (old - _span([(x, y) if ref == comp.ref else positions[ref] for ref in net.refs]))
            for net, old in incident
        )
        if gain > 1e-6:
            moves.append((gain, replace(comp, x=x, y=y)))
    return moves


def rank_local_moves(
    components: list[PlacementComponent],
    nets: list[PlacementNet],
    grid_mm: float,
) -> list[RankedMove]:
    """Return at most eight improving one-grid-step moves, best proxy gain first.

    Off-grid starting points and fixed footprints are not moved. HPWL is
    a geometric proxy only, not evidence of routing or physical legality.
    """
    if (
        not 0.01 <= grid_mm <= 50.0
        or not 2 <= len(components) <= _MAX_COMPONENTS
        or len(nets) > _MAX_NET_MEMBERSHIPS
        or sum(len(net.refs) for net in nets) > _MAX_NET_MEMBERSHIPS
    ):
        return []
    positions = {comp.ref: (comp.x, comp.y) for comp in components}
    if len(positions) != len(components) or any(
        not math.isfinite(value) for point in positions.values() for value in point
    ):
        return []
    incident = _incident_spans(positions, nets)
    if incident is None:
        return []
    moves = [
        move
        for comp in components
        for move in _component_moves(comp, positions, incident[comp.ref], grid_mm)
    ]
    moves.sort(key=lambda item: (-item[0], item[1].ref, item[1].x, item[1].y))
    return moves[:_MAX_PREVIEWS]
