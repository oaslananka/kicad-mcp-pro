"""Net analysis tools: net statistics, net inspector, and board stats CLI wrapper.

FAZ 6.1 — pcb_get_net_statistics
FAZ 6.2 — pcb_net_inspector
FAZ 6.3 — pcb_export_stats
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from typing import Any, cast

from kipy.proto.board.board_types_pb2 import BoardLayer
from mcp.server.mcpserver import MCPServer as FastMCP

from ..connection import KiCadConnectionError, get_board
from ..pcb.board_access import (
    BoardAccessError,
    board_footprints,
    board_net_classes,
    board_nets,
    board_pads,
    board_tracks,
    board_vias,
)
from ..pcb.pad_mapping import MappedPad, footprint_pads, map_pads_to_footprints
from ..utils.units import nm_to_mm
from .board_file import (
    FLOAT_PATTERN,
    _iter_blocks,
    _normalize_board_content,
    _parse_board_footprint_blocks,
    block_net_name,
    board_file_nets,
    board_net_table,
)
from .export_support import _get_pcb_file
from .metadata import headless_compatible

type _Point = tuple[float, float]


def _pad_copper_layers(pad: object) -> str:
    layers = getattr(getattr(pad, "padstack", None), "layers", None) or ()
    names = [BoardLayer.Name(layer).removeprefix("BL_") for layer in layers]
    return ", ".join(name for name in names if name.endswith("_Cu")) or "unknown"


def _object_net_name(obj: object) -> str:
    """Return the stable net name for a board object without reading net codes."""
    return str(getattr(getattr(obj, "net", None), "name", "") or "")


def _track_length_nm(track: object) -> float | None:
    """Return a track's length in nanometers across both accessor shapes.

    ``kipy.board_types.Track.length`` and ``ArcTrack.length`` are plain methods,
    unlike the surrounding geometry accessors (``start``, ``end``, ``width``)
    which are properties. Reading the attribute alone therefore yields a bound
    method on a live IPC board, and dividing that by 1_000_000 raises
    ``TypeError``. Older and file-backed variants expose a plain number, so
    accept both rather than swapping one shape for the other.
    """
    length = getattr(track, "length", None)
    if callable(length):
        try:
            length = length()
        except Exception:  # noqa: BLE001 - a track that cannot measure itself has no length
            return None
    if isinstance(length, (int, float)) and not isinstance(length, bool):
        return float(length)
    return None


def _mapped_board_pads(board: object) -> list[MappedPad]:
    footprints = board_footprints(board)
    try:
        pads = board_pads(board)
    except BoardAccessError:
        # Some supported KiCad API variants expose pads only through footprint
        # definitions. Keep that compatibility fallback explicit at this caller.
        pads = [pad for footprint in footprints for pad in footprint_pads(footprint)]
    return map_pads_to_footprints(pads, footprints)


def _collect_nets_from_board() -> list[dict[str, Any]]:
    """Collect net data from a live KiCad IPC connection using net names."""
    try:
        board = get_board()
        nets = board_nets(board)
        tracks = board_tracks(board)
        vias = board_vias(board)
        classes = board_net_classes(board)
        mapped_pads = _mapped_board_pads(board)
    except (KiCadConnectionError, BoardAccessError) as exc:
        raise RuntimeError(f"Could not retrieve collections from live board: {exc}") from exc
    pads = [mapped.pad for mapped in mapped_pads]

    result: list[dict[str, Any]] = []
    for net in nets:
        name = str(getattr(net, "name", "") or "")
        net_tracks = [track for track in tracks if _object_net_name(track) == name]
        net_vias = [via for via in vias if _object_net_name(via) == name]
        net_pads = [pad for pad in pads if _object_net_name(pad) == name]
        total_length_mm = 0.0
        for track in net_tracks:
            length = _track_length_nm(track)
            if length is not None:
                total_length_mm += nm_to_mm(length)
        result.append(
            {
                "code": None,
                "name": name,
                "class_name": classes.get(name, ""),
                "track_count": len(net_tracks),
                "via_count": len(net_vias),
                "pad_count": len(net_pads),
                "total_track_length_mm": round(total_length_mm, 4),
            }
        )
    return result


def _file_arc_length_mm(start: _Point, mid: _Point, end: _Point) -> float:
    """Length of the arc through three points; a flat one is a straight line."""
    chord = math.dist(start, end)
    cross = (mid[0] - start[0]) * (end[1] - start[1]) - (mid[1] - start[1]) * (end[0] - start[0])
    if abs(cross) < 1e-9:
        return chord
    to_mid, from_mid = math.dist(start, mid), math.dist(mid, end)
    radius = to_mid * from_mid * chord / (2 * abs(cross))
    halves = (min(1.0, side / (2 * radius)) for side in (to_mid, from_mid))
    return 2 * radius * sum(math.asin(half) for half in halves)


def _file_track_length_mm(block: str) -> float:
    points: list[_Point] = [
        (float(x), float(y))
        for x, y in re.findall(
            rf"\((?:start|mid|end)\s+({FLOAT_PATTERN})\s+({FLOAT_PATTERN})\)", block
        )
    ]
    if len(points) == 3:
        return _file_arc_length_mm(*points)
    return math.dist(*points) if len(points) == 2 else 0.0


def _collect_nets_from_file() -> list[dict[str, Any]]:
    """Collect the same net data as the live board from the saved PCB file."""
    content = _normalize_board_content(_get_pcb_file().read_text(encoding="utf-8", errors="ignore"))
    net_table = board_net_table(content)
    codes = {name: int(number) for number, name in net_table.items()}
    pads, vias = (
        Counter(block_net_name(block, net_table) for block in _iter_blocks(content, keyword))
        for keyword in ("pad ", "via")
    )
    tracks: Counter[str] = Counter()
    lengths: dict[str, float] = defaultdict(float)
    for keyword in ("segment", "arc"):
        for block in _iter_blocks(content, keyword):
            name = block_net_name(block, net_table)
            tracks[name] += 1
            lengths[name] += _file_track_length_mm(block)
    return [
        {
            "code": codes.get(name),
            "name": name,
            "class_name": "",
            "track_count": tracks[name],
            "via_count": vias[name],
            "pad_count": pads[name],
            "total_track_length_mm": round(lengths[name], 4),
        }
        for name in board_file_nets(content).values()
    ]


def _nets() -> list[dict[str, Any]]:
    try:
        return _collect_nets_from_board()
    except (RuntimeError, KiCadConnectionError):
        return _collect_nets_from_file()


def _file_pad_details(net_name: str) -> list[dict[str, object]]:
    """Return footprint pad details from balanced PCB S-expression blocks."""
    content = _normalize_board_content(_get_pcb_file().read_text(encoding="utf-8", errors="ignore"))
    footprints = _parse_board_footprint_blocks(content)
    details: list[dict[str, object]] = []
    for reference, entry in footprints.items():
        pad_nets = cast(dict[str, str], entry.get("pad_nets", {}))
        layer = str(entry.get("layer_name", "unknown"))
        for pad_number, mapped_net_name in pad_nets.items():
            if mapped_net_name != net_name:
                continue
            details.append(
                {
                    "reference": reference,
                    "pad": pad_number,
                    "layer": layer,
                }
            )
    return details


def register(mcp: FastMCP) -> None:
    """Register net analysis tools."""

    @mcp.tool()
    @headless_compatible
    def pcb_get_net_statistics() -> str:
        """Return statistical data about all nets in the active PCB.

        Includes per-net counts of tracks, vias, pads, and total track length
        (mm).  Uses an active KiCad IPC connection when available; falls back
        to file-level net enumeration.
        """
        nets = _nets()
        if not nets:
            return json.dumps({"nets": [], "count": 0, "summary": {}}, indent=2)

        lengths = [
            float(net.get("total_track_length_mm", 0))
            for net in nets
            if "total_track_length_mm" in net
        ]
        summary: dict[str, object] = {
            "total_nets": len(nets),
            "nets_with_tracks": sum(1 for net in nets if net.get("track_count", 0) > 0),
            "nets_with_vias": sum(1 for net in nets if net.get("via_count", 0) > 0),
            "nets_with_pads": sum(1 for net in nets if net.get("pad_count", 0) > 0),
        }
        if lengths:
            summary["min_track_length_mm"] = round(min(lengths), 4)
            summary["max_track_length_mm"] = round(max(lengths), 4)
            summary["total_track_length_mm"] = round(sum(lengths), 4)

        return json.dumps(
            {"nets": nets[:200], "count": len(nets), "summary": summary},
            indent=2,
        )

    @mcp.tool()
    @headless_compatible
    def pcb_net_inspector(net_name: str) -> str:
        """Inspect every detail about a specific net in the PCB.

        Parameters
        ----------
        net_name : str
            The exact net name to inspect (e.g. ``GND``, ``+3V3``, ``USB_DP``).
        """
        nets = _nets()
        matches = [n for n in nets if n.get("name", "") == net_name]
        if not matches:
            available = ", ".join(sorted({n.get("name", "") for n in nets[:100]}))
            return f"Net '{net_name}' was not found in the PCB. Sample nets: {available}"

        net = matches[0]
        net_code = net.get("code")

        # Collect authoritative board pads and enrich them with containing references.
        try:
            board = get_board()
            pads_on_net = [
                {
                    "reference": mapped.reference or "(unmapped)",
                    "pad": getattr(mapped.pad, "number", ""),
                    "layer": _pad_copper_layers(mapped.pad),
                }
                for mapped in _mapped_board_pads(board)
                if _object_net_name(mapped.pad) == net_name
            ]
        except (KiCadConnectionError, BoardAccessError, OSError, AttributeError, TypeError):
            pads_on_net = _file_pad_details(net_name)

        payload: dict[str, object] = {
            "net_name": net_name,
            "net_code": net_code,
            "class_name": net.get("class_name", ""),
            "track_count": net.get("track_count", 0),
            "via_count": net.get("via_count", 0),
            "pad_count": net.get("pad_count", 0),
            "total_track_length_mm": net.get("total_track_length_mm", 0),
            "footprint_pads": pads_on_net[:100],
        }
        return json.dumps(payload, indent=2)
