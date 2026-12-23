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


def _zone_identifier(block: str) -> dict[str, str | None]:
    """Extract zone identifying attributes from a zone block.

    Returns a dict with keys: net, layers (as pipe-joined string), name.
    The net is extracted from ``(net ...)`` or ``(net_name \"...)``;
    layers from ``(layers ...)``; name from ``(net_name \"...)``.
    """
    net_match = re.search(r'\(net\s+"([^"]*)"\)', block)
    if not net_match:
        net_match = re.search(r'\(net\s+(\S+)\)', block)
    net = net_match.group(1) if net_match else None

    layers_match = re.search(r'\(layers\s+"([^"]*)"\)', block)
    if layers_match:
        layer_names = re.findall(r'"([^"]*)"', layers_match.group(1))
        layers = " | ".join(layer_names)
    else:
        layers = None

    name_match = re.search(r'\(net_name\s+"([^"]*)"\)', block)
    name = name_match.group(1) if name_match else None

    return {"net": net, "layers": layers, "name": name}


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


def _fill_geometry(board_text: str) -> tuple[dict[tuple[str, str], Counter[tuple[int, ...]]], dict[tuple[str, str], dict[str, str | None]]]:
    """Normalised stored fill per ``(zone, layer)``.

    Returns a tuple ``(geometry, identifiers)`` where *geometry* maps
    ``(zone_id, layer)`` to polygon counters, and *identifiers* maps the same
    keys to zone-attributing dicts (net, layers, name) for cross-board matching
    when uuids differ.

    Each polygon is reduced to its sorted set of integer-nanometre-ish points, so the
    start vertex, winding direction and whitespace of the file do not matter.
    """
    geometry: dict[tuple[str, str], Counter[tuple[int, ...]]] = {}
    identifiers: dict[tuple[str, str], dict[str, str | None]] = {}
    index = 0
    for block in _zone_blocks(board_text):
        layers_match = _LAYERS.search(block)
        if layers_match is None or "(keepout" in block:
            continue
        intended = _intended_copper_layers(_LAYER_NAME.findall(layers_match.group(1)))
        if not intended:
            continue
        uuid_match = _UUID.search(block)
        zone_id = uuid_match.group(1) if uuid_match else f"#{index}"
        index += 1
        identifier = _zone_identifier(block)
        identifiers[(zone_id, identifier.get("layers", ""))] = identifier
        for layer in intended:
            geometry[(zone_id, layer)] = Counter()
        for layer, coords in _filled_polygons(block, intended):
            pairs = sorted(zip(coords[0::2], coords[1::2], strict=False))
            polygon = tuple(value for pair in pairs for value in pair)
            geometry.setdefault((zone_id, layer), Counter())[polygon] += 1
    return geometry, identifiers


def _zones_by_identifier(geo: dict, idents: dict) -> dict[tuple[str, ...], list[tuple[str, str]]]:
    """Group geometry keys by their net/layers/name identifier."""
    by_id: dict[tuple[str, ...], list[tuple[str, str]]] = {}
    for (zid, layer), ident in idents.items():
        key = (ident.get("net") or "", ident.get("layers") or "", ident.get("name") or "")
        by_id.setdefault(key, []).append((zid, layer))
    return by_id


def fill_geometry_changes(stored_text: str, refilled_text: str) -> list[str]:
    """Describe where a fresh refill's fill geometry differs from the stored fill.

    Both arguments are board texts: the original and the copy that KiCad refilled and
    saved. DRC output can be identical for different fills, so the geometry is compared.

    When a zone's uuid changed between stored and refilled (e.g. KiCad-generated zones),
    the zones are first paired by net, layers, name and outline.  If a pair is not unique
    the fill for those zones is not counted as changed.
    """
    stored_geo, stored_idents = _fill_geometry(stored_text)
    fresh_geo, fresh_idents = _fill_geometry(refilled_text)

    # Group zones by their identifying attributes (net, layers, name)
    stored_by_id = _zones_by_identifier(stored_geo, stored_idents)
    fresh_by_id = _zones_by_identifier(fresh_geo, fresh_idents)

    # Collect all zone keys from both boards, grouped by zone ID
    all_zone_ids: set[str] = set()
    for key in stored_geo.keys() | fresh_geo.keys():
        all_zone_ids.add(key[0])

    changes: list[str] = []
    matched_stored_ids: set[str] = set()
    matched_fresh_ids: set[str] = set()

    # Process each unique zone ID
    for zone_id in sorted(all_zone_ids):
        # Find all (zone_id, layer) keys for this zone in stored and fresh
        stored_keys = [k for k in stored_geo.keys() if k[0] == zone_id]
        fresh_keys = [k for k in fresh_geo.keys() if k[0] == zone_id]

        if not stored_keys and not fresh_keys:
            continue

        # Get identifiers for this zone
        stored_ident = stored_idents.get((zone_id, ""), {})
        fresh_ident = fresh_idents.get((zone_id, ""), {})

        stored_key = (
            stored_ident.get("net") or "",
            stored_ident.get("layers") or "",
            stored_ident.get("name") or "",
        )
        fresh_key = (
            fresh_ident.get("net") or "",
            fresh_ident.get("layers") or "",
            fresh_ident.get("name") or "",
        )

        # Check if identifiers match (same net/layers/name)
        id_match = stored_key == fresh_key

        if id_match:
            # Same identifier - compare geometries layer by layer
            # Get all layers involved for this zone
            all_layers = set()
            for k in stored_keys + fresh_keys:
                all_layers.add(k[1])

            for layer in sorted(all_layers):
                # Get before/after counts for this layer
                before = Counter()
                after = Counter()

                for sk in stored_keys:
                    if sk[1] == layer:
                        before += stored_geo.get(sk, Counter())

                for fk in fresh_keys:
                    if fk[1] == layer:
                        after += fresh_geo.get(fk, Counter())

                if before == after:
                    continue  # No change on this layer

                diff = sum((before - after).values())
                if diff > 0:
                    changes.append(
                        f"zone {zone_id} on {layer}: {sum(before.values())} stored polygon(s) vs "
                        f"{sum(after.values())} after refill, {diff} stored polygon(s) differ"
                    )
                    matched_stored_ids.add(zone_id)
                elif sum((after - before).values()) > 0:
                    changes.append(
                        f"zone {zone_id} on {layer}: {sum(before.values())} stored polygon(s) vs "
                        f"{sum(after.values())} after refill, {sum((after - before).values())} newly reported"
                    )
                    matched_fresh_ids.add(zone_id)
        else:
            # Identifiers don't match - report as different zones
            # Different net/layers/name means these are different zones, report regardless of geometry
            for sk in stored_keys:
                before = stored_geo.get(sk, Counter())
                for fk in fresh_keys:
                    after = fresh_geo.get(fk, Counter())
                    changes.append(
                        f"zone {zone_id} on {sk[1]}: {sum(before.values())} stored polygon(s) vs "
                        f"{sum(after.values())} after refill, "
                        f"{sum((before - after).values())} stored polygon(s) differ"
                    )
                    matched_stored_ids.add(zone_id)
                    matched_fresh_ids.add(zone_id)
                    break
            if zone_id in matched_stored_ids:
                break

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
