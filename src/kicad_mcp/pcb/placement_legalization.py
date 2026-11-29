"""Bounded, target-guided grid projection using conservative courtyard shapes."""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..utils.placement import PlacementComponent
from .placement_geometry import Point, Rectangle

_MAX_COMPONENTS = 64
_MAX_RECTANGLES = 512
_MAX_GRID_POINTS = 4096
_MAX_COMPARISONS = 2_000_000
_PASSES = 2
# A search spacing preference, not a manufacturing clearance or rule override.
_MARGIN_MM = 1.25


class _WorkLimitError(ValueError):
    """The deterministic search budget has been exhausted."""


@dataclass
class _SearchBudget:
    remaining: int = _MAX_COMPARISONS

    def intersects(self, a: Rectangle, b: Rectangle) -> bool:
        self.remaining -= 1
        if self.remaining < 0:
            raise _WorkLimitError
        margin = _MARGIN_MM
        return not (
            a[2] + margin <= b[0]
            or b[2] + margin <= a[0]
            or a[3] + margin <= b[1]
            or b[3] + margin <= a[1]
        )


def _valid_rectangle(box: Rectangle) -> bool:
    return all(math.isfinite(v) for v in box) and box[0] < box[2] and box[1] < box[3]


def _grid(frame: Rectangle, grid_mm: float) -> list[Point]:
    if not _valid_rectangle(frame) or not 0.01 <= grid_mm <= 50 or not math.isfinite(grid_mm):
        return []
    x0, y0, x1, y1 = frame
    nx, ny = math.floor((x1 - x0) / grid_mm) + 1, math.floor((y1 - y0) / grid_mm) + 1
    if nx * ny > _MAX_GRID_POINTS:
        return []
    return [
        (round(x0 + i * grid_mm, 4), round(y0 + j * grid_mm, 4))
        for i in range(nx)
        for j in range(ny)
    ]


def _positions(components: list[PlacementComponent]) -> dict[str, Point]:
    return {c.ref: (c.x, c.y) for c in components}


def _valid_shapes(
    initial: dict[str, Point],
    targets: dict[str, Point],
    shapes: dict[str, tuple[Rectangle, ...]],
    obstacles: tuple[tuple[str, Rectangle], ...],
) -> bool:
    if initial.keys() != targets.keys() or initial.keys() != shapes.keys():
        return False
    if not all(math.isfinite(v) for p in (*initial.values(), *targets.values()) for v in p):
        return False
    if sum(map(len, shapes.values())) + len(obstacles) > _MAX_RECTANGLES:
        return False
    return all(
        boxes and all(_valid_rectangle(box) for box in boxes) for boxes in shapes.values()
    ) and all(owner in initial and _valid_rectangle(box) for owner, box in obstacles)


def _translated(boxes: tuple[Rectangle, ...], position: Point) -> list[Rectangle]:
    x, y = position
    return [(x + left, y + top, x + right, y + bottom) for left, top, right, bottom in boxes]


def _inside(box: Rectangle, frame: Rectangle) -> bool:
    return (
        frame[0] + _MARGIN_MM <= box[0]
        and frame[1] + _MARGIN_MM <= box[1]
        and box[2] <= frame[2] - _MARGIN_MM
        and box[3] <= frame[3] - _MARGIN_MM
    )


def _position_is_legal(
    point: Point,
    shapes: tuple[Rectangle, ...],
    occupied: list[Rectangle],
    frame: Rectangle,
    budget: _SearchBudget,
) -> bool:
    boxes = _translated(shapes, point)
    return all(_inside(box, frame) for box in boxes) and not any(
        budget.intersects(box, other) for box in boxes for other in occupied
    )


def _nearest_position(
    current: Point,
    target: Point,
    grid: list[Point],
    shapes: tuple[Rectangle, ...],
    occupied: list[Rectangle],
    frame: Rectangle,
    budget: _SearchBudget,
    *,
    repair_invalid: bool,
) -> Point:
    previous_distance = math.dist(current, target)
    if repair_invalid and not _position_is_legal(current, shapes, occupied, frame, budget):
        previous_distance = math.inf
    for point in sorted(grid, key=lambda p: (math.dist(p, target), p)):
        if math.dist(point, target) >= previous_distance:
            break
        if _position_is_legal(point, shapes, occupied, frame, budget):
            return point
    return current


def _project_pass(
    positions: dict[str, Point],
    targets: dict[str, Point],
    movable: list[str],
    shapes: dict[str, tuple[Rectangle, ...]],
    obstacles: tuple[tuple[str, Rectangle], ...],
    frame: Rectangle,
    grid: list[Point],
    budget: _SearchBudget,
    *,
    repair_invalid: bool,
) -> None:
    order = sorted(movable, key=lambda r: (-math.dist(positions[r], targets[r]), r))
    for ref in order:
        occupied = [
            box
            for other, pos in positions.items()
            if other != ref
            for box in _translated(shapes[other], pos)
        ]
        occupied.extend(box for owner, box in obstacles if owner != ref)
        positions[ref] = _nearest_position(
            positions[ref],
            targets[ref],
            grid,
            shapes[ref],
            occupied,
            frame,
            budget,
            repair_invalid=repair_invalid,
        )


def legalize_positions(
    components: list[PlacementComponent],
    targets: list[PlacementComponent],
    shapes: dict[str, tuple[Rectangle, ...]],
    obstacles: tuple[tuple[str, Rectangle], ...],
    frame: Rectangle,
    *,
    grid_mm: float,
    repair_invalid: bool = False,
) -> list[PlacementComponent] | None:
    """Preview closer legal grid positions without mutating inputs or doing I/O.

    All coordinates are in the original board frame. Fixed references are
    never moved. When repair_invalid is enabled, a position violating the
    conservative geometry may move farther from its target to reach a legal
    grid point. Retaining a position does not prove that it was legal;
    the caller must validate the entire final candidate using native DRC.
    """
    if not 2 <= len(components) <= _MAX_COMPONENTS or len(targets) != len(components):
        return None
    initial, desired = _positions(components), _positions(targets)
    if len(initial) != len(components) or not _valid_shapes(initial, desired, shapes, obstacles):
        return None
    movable = sorted(c.ref for c in components if not c.fixed)
    if any(owner in movable for owner, _ in obstacles):
        return None
    grid = _grid(frame, grid_mm)
    if not grid:
        return None
    budget = _SearchBudget()
    try:
        for _ in range(_PASSES):
            _project_pass(
                initial,
                desired,
                movable,
                shapes,
                obstacles,
                frame,
                grid,
                budget,
                repair_invalid=repair_invalid,
            )
    except _WorkLimitError:
        return None
    return [
        PlacementComponent(c.ref, *initial[c.ref], w=c.w, h=c.h, fixed=c.fixed) for c in components
    ]
