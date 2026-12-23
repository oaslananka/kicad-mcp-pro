"""Read-only evidence about copper-zone fill for the PCB quality gate.

Nothing here writes a board file. ``scan_zone_fill`` inspects the saved board text,
``fill_geometry_changes`` compares the stored fill with the fill of a refilled scratch copy
and ``drc_outcome_changes`` compares two DRC JSON reports, so a caller can tell whether the
fill stored in the board still matches what KiCad would compute.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field

from .drc_report import Report, report_entries

_ZONE_START = re.compile(r"\(zone(?=[\s)])")
_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|[()]')
_NAME = re.compile(r'\((?:net_name|net)\s+"((?:\\.|[^"\\])*)"\)')
_LAYERS = re.compile(r"\((?:layers|layer)((?:\s+\"(?:\\.|[^\"\\])*+\")++)\s*\)")
_LAYER_NAME = re.compile(r'"((?:\\.|[^"\\])*)"')
_FILL_ENABLED = re.compile(r"\(fill\s+yes[\s)]")
_FILLED_START = re.compile(r"\(filled_polygon(?=[\s)])")
_FILL_LAYER = re.compile(r'\(layer\s+"((?:\\.|[^"\\])*)"\)')
_UUID = re.compile(r'\(uuid\s+"([^"]*)"\)')
_NUMBER = r"(-?[\d.]+(?:e[+-]?\d+)?)"
_POINT = re.compile(rf"\((?:xy|start|mid|end)\s+{_NUMBER}\s+{_NUMBER}\)")
_OUTER_PAIR_NAME = "F&B.Cu"
_OUTER_PAIR = ("F.Cu", "B.Cu")
_WILDCARD_COPPER = "*.Cu"
_GEOMETRY_SCALE = 10_000  # 0.1 micrometre

_COMPARED_KEYS = ("violations", "unconnected_items")


@dataclass(frozen=True, slots=True)
class ZoneFillScan:
    """Result of inspecting every copper zone in a saved board."""

    copper_zones: int = 0
    unfilled: list[str] = field(default_factory=list)


def _zone_blocks(text: str) -> Iterator[str]:
    for start in _ZONE_START.finditer(text):
        depth = 0
        for token in _TOKEN.finditer(text, start.start()):
            if token.group() == "(":
                depth += 1
            elif token.group() == ")":
                depth -= 1
                if depth == 0:
                    yield text[start.start() : token.end()]
                    break


def _is_copper(layer: str) -> bool:
    return layer.endswith(".Cu")


def _intended_copper_layers(layers: list[str]) -> list[str]:
    """Expand a zone's layer list into the copper layers that each need their own fill.

    KiCad writes a zone on exactly the outer copper pair as the shorthand ``F&B.Cu``.
    """
    expanded: list[str] = []
    for layer in layers:
        names = _OUTER_PAIR if layer == _OUTER_PAIR_NAME else (layer,)
        expanded.extend(name for name in names if _is_copper(name) and name not in expanded)
    return expanded


def _filled_polygon_body(block: str, start: int) -> str | None:
    """Return a complete balanced polygon expression, if one is present."""
    depth = 0
    for token in _TOKEN.finditer(block, start):
        if token.group() == "(":
            depth += 1
        elif token.group() == ")":
            depth -= 1
            if depth == 0:
                return block[start : token.end()]
    return None


def _filled_polygon_data(body: str, zone_layers: list[str]) -> tuple[str, tuple[int, ...]]:
    layer_match = _FILL_LAYER.search(body)
    layer = layer_match.group(1) if layer_match else ""
    if not layer and len(zone_layers) == 1:
        layer = zone_layers[0]
    coords = tuple(
        round(float(value) * _GEOMETRY_SCALE)
        for pair in _POINT.finditer(body)
        for value in pair.groups()
    )
    return layer, coords


def _filled_polygons(block: str, zone_layers: list[str]) -> list[tuple[str, tuple[int, ...]]]:
    """Return ``(layer, flattened coordinates)`` for every ``filled_polygon`` of a zone."""
    polygons: list[tuple[str, tuple[int, ...]]] = []
    for start in _FILLED_START.finditer(block):
        body = _filled_polygon_body(block, start.start())
        if body is not None:
            polygons.append(_filled_polygon_data(body, zone_layers))
    return polygons


def _missing_filled_layers(block: str, intended: list[str]) -> list[str]:
    filled = {layer for layer, _ in _filled_polygons(block, intended)}
    if _WILDCARD_COPPER in intended:
        # "*.Cu" cannot be expanded without the stackup: require some fill at least.
        return [] if filled else [_WILDCARD_COPPER]
    return [layer for layer in intended if layer not in filled]


def _unfilled_zone_description(block: str, layers: list[str], missing: list[str]) -> str:
    name_match = _NAME.search(block)
    name = name_match.group(1) if name_match and name_match.group(1) else "(no net)"
    reason = "no stored fill" if _FILL_ENABLED.search(block) else "fill disabled"
    return f"zone on net {name} ({', '.join(layers)}): {reason} on {', '.join(missing)}"


def scan_zone_fill(board_text: str) -> ZoneFillScan:
    """Find copper zones that lack a stored fill on any of their copper layers.

    Rule areas (keepouts) and zones on non-copper layers are not copper pours and are
    skipped. A copper zone counts as filled only when every copper layer it is intended for
    (``F&B.Cu`` means ``F.Cu`` and ``B.Cu``) carries at least one ``filled_polygon``.
    """
    copper = 0
    unfilled: list[str] = []
    for block in _zone_blocks(board_text):
        layers_match = _LAYERS.search(block)
        if layers_match is None or "(keepout" in block:
            continue
        layers = _LAYER_NAME.findall(layers_match.group(1))
        intended = _intended_copper_layers(layers)
        if not intended:
            continue
        copper += 1
        missing = _missing_filled_layers(block, intended)
        if missing:
            unfilled.append(_unfilled_zone_description(block, layers, missing))
    return ZoneFillScan(copper_zones=copper, unfilled=unfilled)


@dataclass(slots=True)
class _ZoneData:
    uuid: str | None
    identity: tuple[str, tuple[str, ...], int, str, tuple[tuple[int, int], ...]]
    fills: dict[str, Counter[tuple[int, ...]]]


_FillSignature = tuple[tuple[tuple[int, ...], int], ...]
_PRIORITY = re.compile(r"\(priority\s+(-?\d+)\)")
_ZONE_NAME = re.compile(r'\(name\s+"((?:\\.|[^"\\])*)"\)')
_NET_RAW = re.compile(r"\(net\s+([^\s()]+)\)")
_POLYGON_START = re.compile(r"\(polygon(?=[\s)])")


def _zone_net(block: str) -> str:
    match = _NAME.search(block)
    if match is not None:
        return match.group(1)
    raw = _NET_RAW.search(block)
    return raw.group(1) if raw is not None else ""


def _min_rotation(seq: list[tuple[int, int]], starts: list[int]) -> tuple[tuple[int, int], ...]:
    """Return the smallest rotation of *seq* among the rotations at *starts*.

    Only a rotation that starts at one of the smallest points can be the smallest
    one, so only those positions are considered.
    """
    return min(tuple(seq[start:] + seq[:start]) for start in starts)


def _canonical_outline(points: tuple[tuple[int, int], ...]) -> tuple[tuple[int, int], ...]:
    """Normalize a closed polygon outline so rotation and winding do not matter."""
    if len(points) < 2:
        return points
    pts = list(points)
    if pts[0] == pts[-1]:
        pts.pop()
    if len(pts) < 2:
        return tuple(pts)
    smallest = min(pts)
    starts = [index for index, point in enumerate(pts) if point == smallest]
    if len(starts) > 16:
        return tuple(sorted(pts))
    forward = _min_rotation(pts, starts)
    backward_seq = list(reversed(pts))
    backward_starts = [index for index, point in enumerate(backward_seq) if point == smallest]
    backward = _min_rotation(backward_seq, backward_starts)
    return min(forward, backward)


def _zone_outline(block: str) -> tuple[tuple[int, int], ...]:
    match = _POLYGON_START.search(block)
    if match is None:
        return ()
    body = _filled_polygon_body(block, match.start())
    if body is None:
        return ()
    coords = [
        round(float(value) * _GEOMETRY_SCALE)
        for pair in _POINT.finditer(body)
        for value in pair.groups()
    ]
    return _canonical_outline(tuple(zip(coords[0::2], coords[1::2], strict=False)))


def _zone_identity(
    block: str, layers: tuple[str, ...]
) -> tuple[str, tuple[str, ...], int, str, tuple[tuple[int, int], ...]]:
    priority_match = _PRIORITY.search(block)
    priority = int(priority_match.group(1)) if priority_match is not None else 0
    name_match = _ZONE_NAME.search(block)
    name = name_match.group(1) if name_match is not None else ""
    return (_zone_net(block), layers, priority, name, _zone_outline(block))


def _zone_fills(block: str, intended: list[str]) -> dict[str, Counter[tuple[int, ...]]]:
    fills: dict[str, Counter[tuple[int, ...]]] = {layer: Counter() for layer in intended}
    for layer, coords in _filled_polygons(block, intended):
        pairs = sorted(zip(coords[0::2], coords[1::2], strict=False))
        polygon = tuple(value for pair in pairs for value in pair)
        fills.setdefault(layer, Counter())[polygon] += 1
    return fills


def _parse_zones(board_text: str) -> list[_ZoneData]:
    zones: list[_ZoneData] = []
    for block in _zone_blocks(board_text):
        layers_match = _LAYERS.search(block)
        if layers_match is None or "(keepout" in block:
            continue
        declared = _LAYER_NAME.findall(layers_match.group(1))
        intended = _intended_copper_layers(declared)
        if not intended:
            continue
        uuid_match = _UUID.search(block)
        uuid = uuid_match.group(1) if uuid_match is not None and uuid_match.group(1) else None
        identity = _zone_identity(block, tuple(sorted(intended)))
        zones.append(_ZoneData(uuid=uuid, identity=identity, fills=_zone_fills(block, intended)))
    return zones


def _merge_fills(zones: list[_ZoneData]) -> dict[str, Counter[tuple[int, ...]]]:
    merged: dict[str, Counter[tuple[int, ...]]] = {}
    for zone in zones:
        for layer, fill in zone.fills.items():
            merged.setdefault(layer, Counter()).update(fill)
    return merged


def _compare_zone_fills(
    zone_label: str,
    before_fills: dict[str, Counter[tuple[int, ...]]],
    after_fills: dict[str, Counter[tuple[int, ...]]],
) -> list[str]:
    changes: list[str] = []
    for layer in sorted(before_fills.keys() | after_fills.keys()):
        before = before_fills.get(layer, Counter())
        after = after_fills.get(layer, Counter())
        if before == after:
            continue
        changes.append(
            f"zone {zone_label} on {layer}: {sum(before.values())} stored polygon(s) vs "
            f"{sum(after.values())} after refill, {sum((before - after).values())} stored "
            f"polygon(s) differ"
        )
    return changes


def _fill_signature(fill: Counter[tuple[int, ...]]) -> _FillSignature:
    return tuple(sorted(fill.items()))


def _identity_label(
    identity: tuple[str, tuple[str, ...], int, str, tuple[tuple[int, int], ...]],
) -> str:
    net, layers, _priority, _name, _outline = identity
    return f"on net {net or '(no net)'} ({', '.join(layers)})"


def _zone_label(zone: _ZoneData) -> str:
    return zone.uuid if zone.uuid is not None else _identity_label(zone.identity)


_ZoneIdentity = tuple[str, tuple[str, ...], int, str, tuple[tuple[int, int], ...]]


def _zones_by_uuid(zones: list[_ZoneData]) -> dict[str, list[_ZoneData]]:
    grouped: dict[str, list[_ZoneData]] = {}
    for zone in zones:
        if zone.uuid is not None:
            grouped.setdefault(zone.uuid, []).append(zone)
    return grouped


def _zones_by_identity(zones: list[_ZoneData]) -> dict[_ZoneIdentity, list[_ZoneData]]:
    grouped: dict[_ZoneIdentity, list[_ZoneData]] = {}
    for zone in zones:
        grouped.setdefault(zone.identity, []).append(zone)
    return grouped


def _matched_uuid_changes(
    matched_uuids: set[str],
    stored_by_uuid: dict[str, list[_ZoneData]],
    fresh_by_uuid: dict[str, list[_ZoneData]],
) -> list[str]:
    changes: list[str] = []
    for uuid in sorted(matched_uuids):
        changes.extend(
            _compare_zone_fills(
                uuid,
                _merge_fills(stored_by_uuid[uuid]),
                _merge_fills(fresh_by_uuid[uuid]),
            )
        )
    return changes


def _one_sided_zone_changes(zones: list[_ZoneData], side: str) -> list[str]:
    changes: list[str] = []
    for zone in zones:
        for layer in sorted(zone.fills):
            changes.append(f"zone {_zone_label(zone)} on {layer}: changed, the zone exists {side}")
    return changes


def _layer_fill_multiset(zones: list[_ZoneData], layer: str) -> Counter[_FillSignature]:
    return Counter(_fill_signature(zone.fills.get(layer, Counter())) for zone in zones)


def _ambiguous_group_changes(
    identity: _ZoneIdentity,
    stored_group: list[_ZoneData],
    fresh_group: list[_ZoneData],
) -> list[str]:
    layers = sorted({layer for zone in stored_group + fresh_group for layer in zone.fills})
    changes: list[str] = []
    for layer in layers:
        if _layer_fill_multiset(stored_group, layer) == _layer_fill_multiset(fresh_group, layer):
            continue
        changes.append(
            f"zone fill {_identity_label(identity)} on {layer}: the fill of these "
            "zones could not be matched and must be refilled"
        )
    return changes


def _group_changes(
    identity: _ZoneIdentity,
    stored_group: list[_ZoneData],
    fresh_group: list[_ZoneData],
) -> list[str]:
    if len(stored_group) == 1 and len(fresh_group) == 1:
        stored_zone = stored_group[0]
        fresh_zone = fresh_group[0]
        label = stored_zone.uuid or fresh_zone.uuid or _identity_label(identity)
        return _compare_zone_fills(label, stored_zone.fills, fresh_zone.fills)
    if not stored_group or not fresh_group:
        if stored_group:
            return _one_sided_zone_changes(stored_group, "only in the stored board")
        return _one_sided_zone_changes(fresh_group, "only in the refilled board")
    return _ambiguous_group_changes(identity, stored_group, fresh_group)


def fill_geometry_changes(stored_text: str, refilled_text: str) -> list[str]:
    """Describe where a fresh refill's fill geometry differs from the stored fill.

    Both arguments are board texts: the original and the copy that KiCad refilled and
    saved. DRC output can be identical for different fills, so the geometry is compared.

    Zones with a uuid present on both boards are compared by uuid. Remaining zones are
    grouped by net, sorted layers, priority, name and outline; a unique pair is compared
    directly, while a group with several zones is compared by the multiset of its layer
    fills. An unmatched group is reported as not verified.
    """
    stored_zones = _parse_zones(stored_text)
    fresh_zones = _parse_zones(refilled_text)
    stored_by_uuid = _zones_by_uuid(stored_zones)
    fresh_by_uuid = _zones_by_uuid(fresh_zones)
    matched_uuids = stored_by_uuid.keys() & fresh_by_uuid.keys()
    changes = _matched_uuid_changes(matched_uuids, stored_by_uuid, fresh_by_uuid)
    stored_groups = _zones_by_identity(
        [zone for zone in stored_zones if zone.uuid not in matched_uuids]
    )
    fresh_groups = _zones_by_identity(
        [zone for zone in fresh_zones if zone.uuid not in matched_uuids]
    )
    for identity in sorted(stored_groups.keys() | fresh_groups.keys()):
        changes.extend(
            _group_changes(
                identity,
                stored_groups.get(identity, []),
                fresh_groups.get(identity, []),
            )
        )
    return changes


def _signature(report: Report, key: str) -> Counter[tuple[str, tuple[str, ...]]]:
    signature: Counter[tuple[str, tuple[str, ...]]] = Counter()
    for entry in report_entries(report, key):
        items = entry.get("items")
        descriptions = (
            sorted(str(item.get("description", "")) for item in items if isinstance(item, dict))
            if isinstance(items, list)
            else []
        )
        signature[(str(entry.get("type", "")), tuple(descriptions))] += 1
    return signature


def drc_outcome_changes(stored: Report, refilled: Report) -> list[str]:
    """Describe how a fresh refill changes the DRC result compared with the stored fill."""
    changes: list[str] = []
    for key in _COMPARED_KEYS:
        before = _signature(stored, key)
        after = _signature(refilled, key)
        if before == after:
            continue
        gone = sum((before - after).values())
        new = sum((after - before).values())
        changes.append(
            f"{key} {sum(before.values())} -> {sum(after.values())} "
            f"({gone} no longer reported, {new} newly reported)"
        )
    return changes
