"""Bounded local placement candidate ranking (physical acceptance is separate)."""

from __future__ import annotations

import pytest

from kicad_mcp.pcb.placement_fallback import rank_local_moves
from kicad_mcp.utils.placement import PlacementComponent, PlacementNet


def test_ranked_moves_are_positive_deterministic_and_preserve_fixed_positions() -> None:
    components = [
        PlacementComponent("J1", 0, 0, fixed=True),
        PlacementComponent("R1", 4, 3),
        PlacementComponent("R2", 7, 5),
    ]
    nets = [PlacementNet("A", ["J1", "R1"], 3), PlacementNet("B", ["J1", "R2"], 1)]
    moves = rank_local_moves(components, nets, 1)
    assert [(gain, c.ref, c.x, c.y) for gain, c in moves] == [
        (3, "R1", 3, 3),
        (3, "R1", 4, 2),
        (1, "R2", 6, 5),
        (1, "R2", 7, 4),
    ]
    assert rank_local_moves(list(reversed(components)), list(reversed(nets)), 1) == moves
    assert [(c.x, c.y) for c in components] == [(0, 0), (4, 3), (7, 5)]


def test_no_moves_for_off_grid_fixed_or_unconnected_components() -> None:
    components = [
        PlacementComponent("J1", 0, 0, fixed=True),
        PlacementComponent("R1", 4.25, 3),
        PlacementComponent("R2", 7, 5),
    ]
    assert not rank_local_moves(components, [PlacementNet("A", ["J1", "R1"])], 1)


@pytest.mark.parametrize("grid", [0, -1, 0.001, 51, float("nan"), float("inf")])
def test_unsupported_grid_has_no_candidates(grid: float) -> None:
    components = [PlacementComponent("R1", 1, 1), PlacementComponent("R2", 4, 4)]
    assert not rank_local_moves(components, [PlacementNet("A", ["R1", "R2"])], grid)


@pytest.mark.parametrize(
    "net",
    [
        PlacementNet("A", ["R1"]),
        PlacementNet("A", ["R1", "R1"]),
        PlacementNet("A", ["R1", "missing"]),
        PlacementNet("A", ["R1", "R2"], 0),
        PlacementNet("A", ["R1", "R2"], float("inf")),
    ],
)
def test_unknown_net_context_refuses_search(net: PlacementNet) -> None:
    components = [PlacementComponent("R1", 1, 1), PlacementComponent("R2", 4, 4)]
    assert not rank_local_moves(components, [net], 1)


def test_search_is_bounded() -> None:
    components = [PlacementComponent("J1", 0, 0, fixed=True)] + [
        PlacementComponent(f"R{i:03}", i + 2, 10) for i in range(1, 128)
    ]
    nets = [PlacementNet(f"N{i}", ["J1", c.ref]) for i, c in enumerate(components[1:])]
    moves = rank_local_moves(components, nets, 1)
    assert len(moves) == 8
    assert all(gain == 1 for gain, _ in moves)
    assert not rank_local_moves(components + [PlacementComponent("extra", 0, 0)], nets, 1)
    assert not rank_local_moves(components, nets * 17, 1)
    assert not rank_local_moves(components, nets * 33, 1)


def test_duplicate_or_nonfinite_positions_refuse_search() -> None:
    net = PlacementNet("A", ["R1", "R2"])
    first = PlacementComponent("R1", 0, 0)
    assert not rank_local_moves([first, first], [net], 1)
    assert not rank_local_moves([first, PlacementComponent("R2", float("nan"), 0)], [net], 1)
