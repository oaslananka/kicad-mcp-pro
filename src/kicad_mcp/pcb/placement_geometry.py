"""Bounded orthogonal courtyard geometry for placement previews, not native DRC."""

from __future__ import annotations

import re

from ..utils.sexpr import iter_root_children

type Point = tuple[float, float]
type Rectangle = tuple[float, float, float, float]
type Edge = tuple[Point, Point]

_NUMBER = r"-?\d{1,5}(?:\.\d{1,6})?"
_MAX_VERTICES = 64
_MAX_BLOCK_BYTES = 262_144


class _UnsupportedGeometryError(ValueError):
    """An exact supported contour could not be established."""


def _field(block: str, name: str) -> str:
    values = [item for key, item in iter_root_children(block) if key == name]
    if len(values) != 1:
        raise _UnsupportedGeometryError(name)
    return values[0]


def _point(block: str, name: str) -> Point:
    match = re.fullmatch(rf"\({name}\s+({_NUMBER})\s+({_NUMBER})\s*\)", block)
    if match is None:
        raise _UnsupportedGeometryError(name)
    return float(match[1]), float(match[2])


def _coordinate(block: str, name: str) -> Point:
    return _point(_field(block, name), name)


def _rectangle_points(a: Point, b: Point) -> list[Point]:
    return [a, (b[0], a[1]), b, (a[0], b[1])]


def _polygon_points(block: str) -> list[Point]:
    children = list(iter_root_children(_field(block, "pts")))
    if not 4 <= len(children) <= _MAX_VERTICES or any(key != "xy" for key, _ in children):
        raise _UnsupportedGeometryError("polygon")
    return [_point(item, "xy") for _, item in children]


def _chain_points(items: list[str]) -> list[Point]:
    neighbors: dict[Point, list[Point]] = {}
    for item in items:
        a, b = _coordinate(item, "start"), _coordinate(item, "end")
        neighbors.setdefault(a, []).append(b)
        neighbors.setdefault(b, []).append(a)
    if any(len(adjacent) != 2 for adjacent in neighbors.values()):
        raise _UnsupportedGeometryError("open or branched contour")
    start = min(neighbors)
    points = [start]
    previous, current = start, min(neighbors[start])
    while current != start:
        if current in points:
            raise _UnsupportedGeometryError("repeated vertex")
        points.append(current)
        a, b = neighbors[current]
        previous, current = current, b if a == previous else a
    if len(points) != len(items) or len(points) != len(neighbors):
        raise _UnsupportedGeometryError("multiple or repeated contours")
    return points


def _edges(points: list[Point]) -> list[Edge]:
    if not 4 <= len(points) <= _MAX_VERTICES or len(set(points)) != len(points):
        raise _UnsupportedGeometryError("vertices")
    edges = list(zip(points, points[1:] + points[:1], strict=True))
    for a, b in edges:
        if (a[0] == b[0]) == (a[1] == b[1]):
            raise _UnsupportedGeometryError("non-orthogonal or empty edge")
    return edges


def _edge_box(edge: Edge) -> Rectangle:
    a, b = edge
    return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])


def _touches(a: Rectangle, b: Rectangle) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _validate_simple(edges: list[Edge]) -> None:
    for i, edge in enumerate(edges):
        following = edges[(i + 1) % len(edges)]
        if (edge[0][0] == edge[1][0]) == (following[0][0] == following[1][0]):
            raise _UnsupportedGeometryError("collinear edges")
        for j in range(i + 2, len(edges)):
            if i == 0 and j == len(edges) - 1:
                continue
            if _touches(_edge_box(edge), _edge_box(edges[j])):
                raise _UnsupportedGeometryError("self-intersecting contour")


def _slabs(points: list[Point], padding: float) -> tuple[Rectangle, ...]:
    edges = _edges(points)
    _validate_simple(edges)
    ys = sorted({y for _, y in points})
    rectangles: list[Rectangle] = []
    for lo, hi in zip(ys, ys[1:], strict=False):
        mid = (lo + hi) / 2
        xs = sorted(
            a[0] for a, b in edges if a[0] == b[0] and min(a[1], b[1]) < mid < max(a[1], b[1])
        )
        if len(xs) % 2:
            raise _UnsupportedGeometryError("unpaired intersections")
        rectangles.extend(
            (left - padding, lo - padding, right + padding, hi + padding)
            for left, right in zip(xs[::2], xs[1::2], strict=True)
        )
    if not rectangles or len(rectangles) > _MAX_VERTICES:
        raise _UnsupportedGeometryError("slab limit")
    return tuple(rectangles)


def _stroke_padding(item: str) -> float:
    stroke = _field(item, "stroke")
    width = re.fullmatch(rf"\(width\s+({_NUMBER})\s*\)", _field(stroke, "width"))
    if width is None or not 0 < float(width[1]) <= 2:
        raise _UnsupportedGeometryError("stroke")
    if _field(stroke, "type") != "(type solid)":
        raise _UnsupportedGeometryError("stroke type")
    return max(0.05, float(width[1]))


def _courtyard_items(block: str) -> list[tuple[str, str]]:
    items = []
    for kind, item in iter_root_children(block):
        layers = [value for name, value in iter_root_children(item) if name == "layer"]
        if not any("CrtYd" in layer for layer in layers):
            continue
        if layers != ['(layer "F.CrtYd")'] or kind not in ("fp_rect", "fp_line", "fp_poly"):
            raise _UnsupportedGeometryError("courtyard primitive or side")
        items.append((kind, item))
    if not 1 <= len(items) <= _MAX_VERTICES:
        raise _UnsupportedGeometryError("courtyard primitive limit")
    return items


def _outline(items: list[tuple[str, str]]) -> list[Point]:
    if all(kind == "fp_line" for kind, _ in items):
        return _chain_points([item for _, item in items])
    if len(items) != 1:
        raise _UnsupportedGeometryError("multiple contours")
    kind, item = items[0]
    if kind == "fp_poly":
        return _polygon_points(item)
    if kind == "fp_rect":
        return _rectangle_points(_coordinate(item, "start"), _coordinate(item, "end"))
    raise _UnsupportedGeometryError("unsupported contour")


def _front_placement(block: str) -> tuple[float, float, float]:
    if _field(block, "layer") != '(layer "F.Cu")':
        raise _UnsupportedGeometryError("footprint side")
    at = re.fullmatch(
        rf"\(at\s+({_NUMBER})\s+({_NUMBER})(?:\s+({_NUMBER}))?\s*\)",
        _field(block, "at"),
    )
    if at is None:
        raise _UnsupportedGeometryError("placement")
    return float(at[1]), float(at[2]), float(at[3] or "0")


def courtyard_rectangles(block: str) -> tuple[Rectangle, ...] | None:
    """Return padded local courtyard slabs for a qualified front, zero-angle footprint.

    Missing, malformed, mixed-side, curved, disconnected and unsupported
    contours return None. These conservative preview rectangles are not
    clearance evidence; a native DRC comparison remains mandatory.
    """
    if len(block) > _MAX_BLOCK_BYTES:
        return None
    try:
        if _front_placement(block)[2] != 0:
            return None
        items = _courtyard_items(block)
        padding = max(_stroke_padding(item) for _, item in items)
        return _slabs(_outline(items), padding)
    except _UnsupportedGeometryError:
        return None


def _quarter_turn_rectangle(rect: Rectangle, angle: float) -> Rectangle:
    x0, y0, x1, y1 = rect
    match angle:
        case 90:
            return y0, -x1, y1, -x0
        case 180:
            return -x1, -y1, -x0, -y0
        case 270:
            return -y1, x0, -y0, x1
        case _:
            return rect


def board_courtyard_rectangles(
    block: str, *, conservative_padding: bool = False
) -> tuple[Rectangle, ...] | None:
    """Board-coordinate contour slabs for front-side orthogonal quarter turns.

    Unpadded centerline bounds preserve the RF gate's strict overlap
    convention. The optional stroke padding is conservative placement
    evidence, not a copper-clearance or native DRC measurement.
    """
    if len(block) > _MAX_BLOCK_BYTES:
        return None
    try:
        x, y, rotation = _front_placement(block)
        angle = rotation % 360
        if angle not in (0, 90, 180, 270):
            return None
        items = _courtyard_items(block)
        padding = max(_stroke_padding(item) for _, item in items)
        slabs = _slabs(_outline(items), padding if conservative_padding else 0.0)
        return tuple(
            (x + x0, y + y0, x + x1, y + y1)
            for x0, y0, x1, y1 in (_quarter_turn_rectangle(rect, angle) for rect in slabs)
        )
    except _UnsupportedGeometryError:
        return None


def conservative_courtyard_overlap(
    left: tuple[Rectangle, ...] | None,
    right: tuple[Rectangle, ...] | None,
    *,
    legacy_overlap: bool,
    both_bounds_measured: bool,
) -> bool:
    """Refine bounding-box findings only with qualified padded contours.

    Preserve the legacy result if either contour is unsupported. Measured
    centerline boxes retain their strict disjoint/touching convention.
    Fallback boxes (e.g. a polygon bounded by pads alone) cannot establish
    disjointness, so qualified contour slabs take precedence in that case.
    """
    if left is None or right is None:
        return legacy_overlap
    if both_bounds_measured and not legacy_overlap:
        return False
    return any(_touches(a, b) for a in left for b in right)


def _zone_rectangles(zone: str) -> tuple[Rectangle, ...]:
    keepout = _field(zone, "keepout")
    permissions = [_field(keepout, key) for key in ("footprints", "pads")]
    for key, permission in zip(("footprints", "pads"), permissions, strict=True):
        if permission not in (f"({key} allowed)", f"({key} not_allowed)"):
            raise _UnsupportedGeometryError("keepout permission")
    if all("not_allowed" not in permission for permission in permissions):
        return ()
    # Footprint-zone polygons in a saved board are already in board coordinates.
    return _slabs(_polygon_points(_field(zone, "polygon")), 0.0)


def placement_rule_rectangles(block: str, *, fixed: bool) -> tuple[Rectangle, ...] | None:
    """Read stationary, placement-relevant rule-area obstacles from board coordinates."""
    if len(block) > _MAX_BLOCK_BYTES:
        return None
    zones = [item for kind, item in iter_root_children(block) if kind == "zone"]
    if not zones:
        return ()
    if not fixed or len(zones) > 8:
        return None
    try:
        return tuple(rect for zone in zones for rect in _zone_rectangles(zone))
    except _UnsupportedGeometryError:
        return None


def _on_edge_cuts(item: str) -> bool:
    return any(
        name in ("layer", "layers") and '"Edge.Cuts"' in value
        for name, value in iter_root_children(item)
    )


def _rectangular_outline(content: str) -> str | None:
    outline = []
    for kind, item in iter_root_children(content):
        if kind in ("segment", "arc", "via", "zone"):
            return None
        if kind == "footprint":
            if any(_on_edge_cuts(child) for _, child in iter_root_children(item)):
                return None
            continue
        if not _on_edge_cuts(item):
            continue
        if kind != "gr_rect":
            return None
        outline.append(item)
    return outline[0] if len(outline) == 1 else None


def rectangular_board_frame(content: str) -> Rectangle | None:
    """Qualify one rectangular, unrouted board; never infer a frame from footprints."""
    if len(content) > 8_388_608:
        return None
    outline = _rectangular_outline(content)
    if outline is None:
        return None
    try:
        a, b = _coordinate(outline, "start"), _coordinate(outline, "end")
        if a[0] == b[0] or a[1] == b[1]:
            return None
        return _edge_box((a, b))
    except _UnsupportedGeometryError:
        return None
