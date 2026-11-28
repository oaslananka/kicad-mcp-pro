"""Conservative straight-track endpoint evidence for differential pair critics.

This is a centerline graph, not electrical connectivity or propagation proof.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Protocol, cast

from kipy.board_types import ArcTrack
from kipy.proto.board.board_types_pb2 import BoardLayer

from ..utils.units import _coord_nm, nm_to_mm
from .board_access import board_nets, board_tracks, board_vias
from .geometry import track_segment_length_mm

_MAX_ITEMS = 4096
Node = tuple[int, int, int]


@dataclass
class PairGeometry:
    lengths: dict[str, float] = field(default_factory=dict)
    widths: dict[str, list[float]] = field(default_factory=dict)
    layers: set[int] = field(default_factory=set)
    issues: list[str] = field(default_factory=list)

    @property
    def eligible(self) -> bool:
        return not self.issues

    def detail(self) -> str:
        notes = self.issues or ["Single-layer straight endpoint chains observed."]
        return (
            " ".join(notes)
            + " Pad endpoints, electrical continuity and physical delay remain unverified."
        )


def _net_name(item: object) -> str:
    return str(getattr(getattr(item, "net", None), "name", "") or "")


def _node(point: object, layer: int) -> Node:
    return _coord_nm(point, "x"), _coord_nm(point, "y"), layer


class _StraightTrack(Protocol):
    layer: int
    start: object
    end: object
    width: int


def _edge(track: object) -> tuple[Node, Node, float, float]:
    if isinstance(track, ArcTrack) or getattr(track, "mid", None) is not None:
        raise ValueError("Curved tracks require separate path evidence.")
    segment = cast(_StraightTrack, track)
    layer = int(segment.layer)
    name = BoardLayer.Name(layer)
    if not name.endswith("_Cu"):
        raise ValueError("Unknown copper layer.")
    start = _node(segment.start, layer)
    end = _node(segment.end, layer)
    width = nm_to_mm(int(segment.width))
    length = track_segment_length_mm(track)
    if not math.isfinite(length) or length <= 0 or not math.isfinite(width) or width <= 0:
        raise ValueError("Invalid track length or width.")
    return start, end, length, width


def _chain_issue(graph: dict[Node, list[Node]]) -> str | None:
    if len({node[2] for node in graph}) != 1:
        return "Multiple layers; via/transition delay unverified."
    if any(len(neighbors) > 2 for neighbors in graph.values()):
        return "Branched endpoint graph."
    visited: set[Node] = set()
    pending = [next(iter(graph))]
    while pending:
        node = pending.pop()
        if node not in visited:
            visited.add(node)
            pending.extend(graph[node])
    if len(visited) != len(graph):
        return "Disconnected centerline endpoint graph."
    if sum(len(neighbors) == 1 for neighbors in graph.values()) != 2:
        return "Loop or ambiguous endpoint graph."
    return None


def _inspect_net(tracks: list[object], name: str, result: PairGeometry) -> None:
    if not tracks:
        result.issues.append(f"{name}: no routed tracks.")
        return
    graph: dict[Node, list[Node]] = defaultdict(list)
    lengths: list[float] = []
    widths: list[float] = []
    try:
        for track in tracks:
            start, end, length, width = _edge(track)
            graph[start].append(end)
            graph[end].append(start)
            lengths.append(length)
            widths.append(width)
    except (AttributeError, TypeError, ValueError, OverflowError):
        result.issues.append(f"{name}: unsupported or invalid track geometry.")
        return
    result.lengths[name] = math.fsum(lengths)
    result.widths[name] = widths
    result.layers.update(node[2] for node in graph)
    issue = _chain_issue(graph)
    if issue:
        result.issues.append(f"{name}: {issue}")


def inspect_pair_geometry(board: object, net_p: str, net_n: str) -> PairGeometry:
    """Read the requested nets once; refuse unsupported or ambiguous evidence."""
    result = PairGeometry()
    if not net_p or not net_n or net_p.casefold() == net_n.casefold():
        result.issues.append("Two distinct exact net names are required.")
        return result
    tracks = board_tracks(board)
    vias = board_vias(board)
    if len(tracks) + len(vias) > _MAX_ITEMS:
        result.issues.append("Board track/via count exceeds bounded topology review.")
        return result
    nets = board_nets(board)
    if len(nets) > _MAX_ITEMS:
        result.issues.append("Board net count exceeds bounded topology review.")
        return result
    names = {_net_name(item) for item in tracks + vias}
    names.update(str(getattr(net, "name", "") or "") for net in nets)
    for name in (net_p, net_n):
        if any(other != name and other.casefold() == name.casefold() for other in names):
            result.issues.append(f"{name}: ambiguous case-insensitive net identity.")
            continue
        _inspect_net([track for track in tracks if _net_name(track) == name], name, result)
        if any(_net_name(via) == name for via in vias):
            result.issues.append(f"{name}: via or transition delay unverified.")
    if not result.issues and len(result.layers) != 1:
        result.issues.append("Pair members are on different layers; common delay model unverified.")
    return result
