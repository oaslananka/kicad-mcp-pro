"""Target-guided projection must respect real shape, locks, and bounded work."""

from __future__ import annotations

from dataclasses import replace

import pytest

from kicad_mcp.pcb.placement_legalization import legalize_positions
from kicad_mcp.utils.placement import PlacementComponent

_FRAME = (0.0, 0.0, 20.0, 20.0)
_SHAPES = {
    "U1": ((-5.0, -4.0, 5.0, -1.0), (-1.0, -1.0, 1.0, 4.0)),
    "R1": ((-0.5, -0.5, 0.5, 0.5),),
}


def _components() -> list[PlacementComponent]:
    return [
        PlacementComponent("U1", 10, 8, fixed=True),
        PlacementComponent("R1", 17, 16, w=1, h=1),
    ]


def test_projection_can_use_empty_courtyard_notch_without_moving_anchor() -> None:
    original = _components()
    target = [replace(original[0], x=1, y=1), replace(original[1], x=14, y=10)]
    result = legalize_positions(original, target, _SHAPES, (), _FRAME, grid_mm=1)
    assert result is not None
    assert result[0] == original[0]
    assert (result[1].x, result[1].y) == (14, 10)
    assert (original[1].x, original[1].y) == (17, 16)


def test_projection_respects_fixed_rule_area() -> None:
    original = _components()
    target = [original[0], replace(original[1], x=14, y=10)]
    result = legalize_positions(
        original, target, _SHAPES, (("U1", (12, 8, 16, 12)),), _FRAME, grid_mm=1
    )
    assert result is not None
    r = result[1]
    assert (r.x, r.y) != (14, 10)
    assert r.x <= 10 or r.x >= 18 or r.y <= 6 or r.y >= 14


@pytest.mark.parametrize("grid_mm", [0, -1, float("nan"), 0.01])
def test_projection_refuses_invalid_or_oversized_grid(grid_mm: float) -> None:
    original = _components()
    target = [original[0], replace(original[1], x=14, y=10)]
    assert legalize_positions(original, target, _SHAPES, (), _FRAME, grid_mm=grid_mm) is None


def test_projection_refuses_unknown_shape_or_reference() -> None:
    original = _components()
    target = [original[0], replace(original[1], x=14, y=10)]
    assert (
        legalize_positions(original, target, {"U1": _SHAPES["U1"]}, (), _FRAME, grid_mm=1) is None
    )
    assert legalize_positions(original, target[:1], _SHAPES, (), _FRAME, grid_mm=1) is None


def test_projection_leaves_position_if_no_closer_legal_grid_point() -> None:
    original = _components()
    target = [original[0], replace(original[1], x=14, y=10)]
    result = legalize_positions(
        original, target, _SHAPES, (("U1", (0, 0, 20, 20)),), _FRAME, grid_mm=1
    )
    assert result == original


@pytest.mark.parametrize("repair_invalid", [False, True])
def test_projection_exhausted_work_budget_returns_no_partial_candidate(
    monkeypatch: pytest.MonkeyPatch,
    repair_invalid: bool,
) -> None:
    from kicad_mcp.pcb import placement_legalization

    original = _components()
    target = [original[0], replace(original[1], x=14, y=10)]
    budget = placement_legalization._SearchBudget(remaining=0)
    monkeypatch.setattr(placement_legalization, "_SearchBudget", lambda: budget)
    assert (
        legalize_positions(
            original,
            target,
            _SHAPES,
            (),
            _FRAME,
            grid_mm=1,
            repair_invalid=repair_invalid,
        )
        is None
    )
    assert (original[1].x, original[1].y) == (17, 16)


def test_projection_rejects_unbounded_or_nonfinite_geometry() -> None:
    original = _components()
    target = [original[0], replace(original[1], x=14, y=10)]
    oversized = {**_SHAPES, "R1": _SHAPES["R1"] * 513}
    assert legalize_positions(original, target, oversized, (), _FRAME, grid_mm=1) is None
    bad_target = [target[0], replace(target[1], x=float("inf"))]
    assert legalize_positions(original, bad_target, _SHAPES, (), _FRAME, grid_mm=1) is None
    assert (
        legalize_positions(original, target, _SHAPES, (("R1", (0, 0, 1, 1)),), _FRAME, grid_mm=1)
        is None
    )
    assert legalize_positions(original[:1], target[:1], _SHAPES, (), _FRAME, grid_mm=1) is None


@pytest.mark.parametrize("repair_invalid, expected", [(False, (10, 10)), (True, (7, 10))])
def test_repair_may_move_invalid_position_farther_from_target(
    repair_invalid: bool,
    expected: tuple[int, int],
) -> None:
    original = [
        PlacementComponent("U1", 10, 10, fixed=True),
        PlacementComponent("R1", 10, 10, w=1, h=1),
    ]
    shapes = {"U1": ((-1.0, -1.0, 1.0, 1.0),), "R1": _SHAPES["R1"]}
    result = legalize_positions(
        original,
        original,
        shapes,
        (),
        _FRAME,
        grid_mm=1,
        repair_invalid=repair_invalid,
    )
    assert result is not None
    assert result[0] == original[0]
    position = (result[1].x, result[1].y)
    assert position == expected
    assert (original[1].x, original[1].y) == (10, 10)


def test_repair_does_not_move_legal_position_away_from_target() -> None:
    original = _components()
    result = legalize_positions(
        original,
        original,
        _SHAPES,
        (),
        _FRAME,
        grid_mm=1,
        repair_invalid=True,
    )
    assert result == original


def test_repair_does_not_invent_legal_slot() -> None:
    original = _components()
    target = [original[0], replace(original[1], x=14, y=10)]
    result = legalize_positions(
        original,
        target,
        _SHAPES,
        (("U1", (0, 0, 20, 20)),),
        _FRAME,
        grid_mm=1,
        repair_invalid=True,
    )
    assert result == original
