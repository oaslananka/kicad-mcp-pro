"""Endpoint-graph evidence must not imply native electrical continuity."""

from types import SimpleNamespace as S

import pytest
from kipy.proto.board.board_types_pb2 import BoardLayer

from kicad_mcp.pcb import pair_topology as topology


def _track(
    net: str,
    start: tuple[int, int],
    end: tuple[int, int],
    layer: int = BoardLayer.BL_F_Cu,
    **extra: object,
) -> S:
    return S(
        net=S(name=net),
        start=S(x_nm=start[0], y_nm=start[1]),
        end=S(x_nm=end[0], y_nm=end[1]),
        width=200000,
        layer=layer,
        **extra,
    )


def _board(tracks: list[S], vias: list[S] | None = None) -> S:
    return S(get_tracks=lambda: tracks, get_vias=lambda: vias or [])


def test_simple_chain_retains_lengths_and_unverified_physics() -> None:
    tracks = [
        _track("P", (0, 0), (1000000, 0)),
        _track("P", (1000000, 0), (2000000, 0)),
        _track("N", (0, 1000000), (2000000, 1000000)),
    ]
    evidence = topology.inspect_pair_geometry(_board(tracks), "P", "N")
    assert evidence.eligible
    assert evidence.lengths == {"P": 2.0, "N": 2.0}
    assert evidence.widths == {"P": [0.2, 0.2], "N": [0.2]}
    assert "remain unverified" in evidence.detail()


@pytest.mark.parametrize(
    ("positive", "reason"),
    [
        (
            [
                _track("P", (0, 0), (1000000, 0)),
                _track("P", (1000000, 0), (1000000, 1000000)),
                _track("P", (1000000, 1000000), (0, 0)),
            ],
            "Loop",
        ),
        ([_track("P", (0, 0), (0, 0))], "invalid track geometry"),
        (
            [_track("P", (0, 0), (1000000, 0), mid=S(x_nm=500000, y_nm=200000))],
            "invalid track geometry",
        ),
        (
            [_track("P", (0, 0), (1000000, 0), layer=BoardLayer.BL_Edge_Cuts)],
            "invalid track geometry",
        ),
        ([_track("P", (0, 0), (1000000, 0), layer=BoardLayer.BL_B_Cu)], "different layers"),
        ([_track("P", (0, 0), (1000000, 0)), _track("p", (0, 0), (1000000, 0))], "ambiguous case"),
        ([], "no routed tracks"),
    ],
)
def test_unverified_topologies(positive: list[S], reason: str) -> None:
    evidence = topology.inspect_pair_geometry(
        _board(positive + [_track("N", (0, 1000000), (1000000, 1000000))]), "P", "N"
    )
    assert not evidence.eligible
    assert reason in evidence.detail()


def test_pair_via_and_bound_refuse_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    board = _board(
        [_track("P", (0, 0), (1000000, 0)), _track("N", (0, 1000000), (1000000, 1000000))],
        [S(net=S(name="P"))],
    )
    assert (
        "via or transition delay unverified"
        in topology.inspect_pair_geometry(board, "P", "N").detail()
    )
    monkeypatch.setattr(topology, "_MAX_ITEMS", 2)
    assert "exceeds bounded" in topology.inspect_pair_geometry(board, "P", "N").detail()
