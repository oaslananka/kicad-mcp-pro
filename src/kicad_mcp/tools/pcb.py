"""PCB read/write tools backed by KiCad IPC."""

from __future__ import annotations

import json
import math
import os
import re
import stat
import threading
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Annotated, Any, Literal, Protocol, cast

import structlog
from kipy.board import Board
from kipy.board_types import (
    BoardCircle,
    BoardItem,
    BoardRectangle,
    BoardSegment,
    BoardText,
    FootprintInstance,
    Net,
    Track,
    Via,
    Zone,
)
from kipy.errors import ApiError
from kipy.geometry import PolygonWithHoles, PolyLine, PolyLineNode, Vector2
from kipy.proto.board import board_commands_pb2, board_types_pb2
from kipy.proto.board.board_types_pb2 import BoardLayer, ViaType, ZoneType
from kipy.proto.common import types as common_types
from mcp.server.mcpserver import MCPServer as FastMCP
from pydantic import Field

from ..config import get_config
from ..connection import KiCadConnectionError, get_board, get_connection_epoch, get_kicad
from ..errors import KiCadNotRunningError, UnsafePathError
from ..export.output_safety import (
    project_state_file,
    require_safe_export_file,
    safe_export_file,
    write_export_text,
    write_state_json,
)
from ..file_formats import GENERATED_SEXPR_DIALECT_VERSION, upgrade_generated_file
from ..library_resolution import footprint_file as _footprint_file
from ..models.common import _FootprintLike, _PadLike
from ..models.pcb import (
    AddCircleInput,
    AddFiducialMarksInput,
    AddMountingHolesInput,
    AddRectangleInput,
    AddSegmentInput,
    AddTeardropsInput,
    AddTextInput,
    AddTrackInput,
    AddViaInput,
    AddZoneInput,
    AlignFootprintsInput,
    AutoPlaceBySchematicInput,
    BulkTrackItem,
    CreepageCheckInput,
    FootprintPlacementInput,
    GroupFootprintsInput,
    ImpedanceForTraceInput,
    KeepoutLayerIntents,
    KeepoutZoneInput,
    LayerViaInput,
    PlaceDecouplingCapsInput,
    PlaceFootprintsInput,
    SetBoardOutlineInput,
    SetDesignRulesInput,
    StackupLayerSpec,
    SyncPcbFromSchematicInput,
    ZoneCornerInput,
    ZoneCorners,
)
from ..models.verdict import Finding, SuggestedFix, VerdictReport, stable_finding_id
from ..operating_modes import OperatingMode, active_operating_mode
from ..pcb.basic_inspection import PcbBasicInspectionService
from ..pcb.board_access import (
    BoardAccessError,
    board_footprints,
    board_net_classes,
    board_nets_filtered,
    board_pads,
    board_tracks,
)
from ..pcb.board_inspection import PcbBoardInspectionService
from ..pcb.copper_file_service import PcbCopperFileService
from ..pcb.file_inspection import PcbFileInspectionService
from ..pcb.footprint_index import FileFootprintIndex
from ..pcb.footprint_transform import (
    FootprintRotationError,
    RotationAttribute,
    apply_footprint_rotation,
    footprint_pose_matches,
    get_current_footprint_rotation,
    native_text_rotation,
    reject_lossy_polygon_resubmission,
    reject_silent_loss_update_items,
    verify_footprint_rotation,
)
from ..pcb.groups_inspection import PcbGroupsInspectionService
from ..pcb.live_edit_runtime import (
    execute_live_board_mutation,
    get_live_edit_service,
)
from ..pcb.origin_management import PcbOriginService
from ..pcb.outline_file_service import PcbOutlineFileService
from ..pcb.pad_mapping import pad_reference, pad_references
from ..pcb.placement_drc_preflight import (
    PlacementConnectivityRegressionError,
    PlacementDrcError,
    run_placement_drc_preflight,
)
from ..pcb.placement_fallback import rank_local_moves
from ..pcb.placement_geometry import (
    Rectangle,
    courtyard_rectangles,
    placement_rule_rectangles,
    rectangular_board_frame,
)
from ..pcb.placement_legalization import legalize_positions
from ..pcb.rule_layer_intent import (
    COPPER_LAYERS,
    mark_library_keepout_intent,
    reconcile_footprint_keepouts,
    remap_cloned_rule_intents,
)
from ..pcb.saved_state import SavedPcbStateService
from ..pcb.session_inspection import PcbSessionInspectionService
from ..pcb.stackup_management import PcbStackupManagementService
from ..pcb.title_block_management import PcbTitleBlockService
from ..utils.cache import clear_ttl_cache
from ..utils.file_replace import replace_if_unchanged
from ..utils.impedance import TraceType, copper_thickness_mm, trace_impedance
from ..utils.layers import CANONICAL_LAYER_NAMES, resolve_layer, resolve_layer_name
from ..utils.metadata_write import atomic_metadata_write, serialized_metadata_write
from ..utils.pcb_readability import run_pcb_readability
from ..utils.placement import (
    BGABall,
    ForceDirectedConfig,
    PlacementComponent,
    PlacementNet,
    force_directed_placement,
    generate_bga_fanout_plan,
)
from ..utils.sexpr import (
    _extract_block,
    _sexpr_string,
    _unescape_sexpr_string,
    iter_root_children,
)
from ..utils.units import _coord_nm, mm_to_nm, nm_to_mm
from . import (
    pcb_basic_inspection,
    pcb_board_inspection,
    pcb_copper_file,
    pcb_edit_group,
    pcb_file_inspection,
    pcb_groups_inspection,
    pcb_origin_management,
    pcb_outline_file,
    pcb_session_inspection,
    pcb_stackup_management,
    pcb_title_block_management,
    pcb_transaction_lifecycle,
)
from .board_file import (
    _bbox_from_block,
    _board_frame_mm,
    _default_board_text,
    _edge_cuts_bounds,
    _iter_blocks,
    _normalize_board_content,
    _parse_board_footprint_blocks,
    _parse_unique_board_footprints,
    _placement_boxes_overlap,
    _set_footprint_dnp,
    _validate_board_text,
    block_net_name,
    board_file_nets,
    board_net_table,
)
from .export_support import _run_cli, _run_cli_variants
from .metadata import headless_compatible, requires_kicad_running
from .native_variant_sync import apply_native_dnp_updates, plan_native_dnp_updates
from .schematic import (
    SchematicFileRevision,
    _iter_child_sheet_paths,
    _symbol_property_values,
    parse_schematic_file,
)
from .schematic_transfer import (
    _capture_erc_sheet_revisions,
    _hierarchy_sync_evidence,
    _HierarchySyncEvidence,
    _legacy_sync_placeholders,
    _sync_dnp_flag,
    _verify_erc_sheet_revisions,
)
from .schematic_transfer import _export_schematic_net_map as _shared_export_schematic_net_map
from .schematic_transfer import _parse_netlist_text as _parse_netlist_text

if TYPE_CHECKING:
    from .validation import PlacementAnalysis

logger = structlog.get_logger(__name__)
_BOARD_FILE_WRITE_LOCK = threading.RLock()
_KeepoutRegion = Annotated[list[float], Field(min_length=4, max_length=4)]
BOARD_FILE_VERSION = GENERATED_SEXPR_DIALECT_VERSION
_BOARD_SUFFIX = ".kicad_pcb"
_DIAGNOSTICS_HEADER = "Diagnostics:"
_FILE_BACKED_SOURCE_LABEL = "- Source: file-backed"
_MANUAL_BOARD_RELOAD_MESSAGE = "The PCB file was updated. Reload it manually in KiCad if needed."
_NOT_CONFIGURED_LABEL = "(not configured)"
_UNKNOWN_LABEL = "(unknown)"
_NONE_LABEL = "(none)"
_PCB_BLOCKS_STATE_FILENAME = "pcb_blocks.json"
STRING_PATTERN = r'"((?:\\.|[^"\\])*)"'
FLOAT_PATTERN = r"-?\d+(?:\.\d+)?"
_LAYERS_BLOCK_RE = re.compile(r"\(layers\s++([^)]++)\)")
PLACEMENT_MARGIN_MM = 1.27
DECOUPLING_RULES: dict[str, dict[str, object]] = {
    "100n": {"max_dist_mm": 2.5, "prefer_side": "same"},
    "1u": {"max_dist_mm": 5.0, "prefer_side": "same"},
    "10u": {"max_dist_mm": 10.0, "prefer_side": "same"},
}
STACKUP_STATE_FILE = "stackup_profile.json"
_FRONT_SILKSCREEN_LAYER = "F.SilkS"
# Stackup entries that are neither copper nor dielectric:
# key -> (board-file name, KiCad stackup type, carries a thickness).
_STACKUP_TECH_LAYERS: dict[str, tuple[str, str, bool]] = {
    "F_SilkS": (_FRONT_SILKSCREEN_LAYER, "Top Silk Screen", False),
    "F_Paste": ("F.Paste", "Top Solder Paste", False),
    "F_Mask": ("F.Mask", "Top Solder Mask", True),
    "B_Mask": ("B.Mask", "Bottom Solder Mask", True),
    "B_Paste": ("B.Paste", "Bottom Solder Paste", False),
    "B_SilkS": ("B.SilkS", "Bottom Silk Screen", False),
}
_DIELECTRIC_NAME_RE = re.compile(r"dielectric[ _]?(\d+)", re.IGNORECASE)
# Layer-table ids of the stackup technical layers: (KiCad 8 and older, KiCad 9+).
_TECH_LAYER_TABLE_IDS: dict[str, tuple[int, int]] = {
    "F_Mask": (39, 1),
    "B_Mask": (38, 3),
    "F_SilkS": (37, 5),
    "B_SilkS": (36, 7),
    "F_Paste": (35, 13),
    "B_Paste": (34, 15),
}
_COPPER_LAYER_SEQUENCE = [
    "F_Cu",
    "In1_Cu",
    "In2_Cu",
    "In3_Cu",
    "In4_Cu",
    "In5_Cu",
    "In6_Cu",
    "In7_Cu",
    "In8_Cu",
    "B_Cu",
]


def _run_queued_ipc_mutation[T](operation: str, command: Callable[[], T]) -> T:
    """Serialize one live KiCad GUI mutation through the canonical native-live service."""
    return execute_live_board_mutation(
        operation,
        lambda _board: command(),
        verifier=None,
    )


def _native_live_transaction_active() -> bool:
    """Return whether the canonical native-live service has a staged transaction."""
    state = get_live_edit_service().status_payload()["state"]
    if state == "recovery_required":
        raise RuntimeError(
            "Native-live transaction recovery is required before another mutation can run."
        )
    return state == "active"


def _staged_message(operation: str) -> str:
    return (
        f"{operation} staged in the active native-live transaction. "
        "Final live verification is pending pcb_push_commit."
    )


def _item_id_value(item: object) -> str:
    return str(getattr(getattr(item, "id", None), "value", ""))


def _reload_created_items(board: Board, created: Iterable[object]) -> list[object]:
    try:
        created_items = list(created)
    except TypeError:
        return []
    ids = [getattr(item, "id", None) for item in created_items]
    if not ids or any(item_id is None for item_id in ids):
        return []
    get_items_by_id = getattr(board, "get_items_by_id", None)
    if not callable(get_items_by_id):
        return []
    reloaded = list(get_items_by_id(ids))
    expected_ids = {_item_id_value(item) for item in created_items}
    actual_ids = {_item_id_value(item) for item in reloaded}
    if "" in expected_ids or expected_ids != actual_ids:
        return []
    return reloaded


def _net_name(item: object) -> str:
    return str(getattr(getattr(item, "net", None), "name", ""))


def _verify_created_track(board: Board, created: Iterable[object], expected: Track) -> bool:
    reloaded = _reload_created_items(board, created)
    if len(reloaded) != 1:
        return False
    actual = cast(Any, reloaded[0])
    try:
        return (
            _coord_nm(actual.start, "x") == _coord_nm(expected.start, "x")
            and _coord_nm(actual.start, "y") == _coord_nm(expected.start, "y")
            and _coord_nm(actual.end, "x") == _coord_nm(expected.end, "x")
            and _coord_nm(actual.end, "y") == _coord_nm(expected.end, "y")
            and int(actual.layer) == int(expected.layer)
            and int(actual.width) == int(expected.width)
            and _net_name(actual) == _net_name(expected)
        )
    except (AttributeError, TypeError, ValueError):
        return False


def _verify_created_via(board: Board, created: Iterable[object], expected: Via) -> bool:
    reloaded = _reload_created_items(board, created)
    if len(reloaded) != 1:
        return False
    actual = cast(Any, reloaded[0])
    try:
        return (
            _coord_nm(actual.position, "x") == _coord_nm(expected.position, "x")
            and _coord_nm(actual.position, "y") == _coord_nm(expected.position, "y")
            and int(actual.diameter) == int(expected.diameter)
            and int(actual.drill_diameter) == int(expected.drill_diameter)
            and int(actual.type) == int(expected.type)
            and _net_name(actual) == _net_name(expected)
        )
    except (AttributeError, TypeError, ValueError):
        return False


def _remove_existing_items_by_id(
    board: Board, item_ids: tuple[common_types.KIID, ...]
) -> tuple[common_types.KIID, ...]:
    """Preflight every requested UUID before any destructive IPC operation."""
    requested = {item_id.value.casefold() for item_id in item_ids}
    try:
        found = list(board.get_items_by_id(list(item_ids)))
    except ApiError as exc:
        if str(exc).casefold().endswith("none of the requested ids were found or valid"):
            raise ValueError("No matching PCB items were found for the supplied IDs.") from exc
        raise
    existing = {_item_id_value(item).casefold() for item in found}
    missing = requested - existing
    if missing:
        raise ValueError(f"Unknown PCB item IDs: {', '.join(sorted(missing))}")
    board.remove_items_by_id(list(item_ids))
    return item_ids


def _verify_deleted_items(board: Board, item_ids: tuple[object, ...]) -> bool:
    get_items_by_id = getattr(board, "get_items_by_id", None)
    if not callable(get_items_by_id):
        return False
    try:
        return len(list(get_items_by_id(list(item_ids)))) == 0
    except ApiError as exc:
        # KiCad 10 raises instead of returning an empty list when all IDs are absent.
        if str(exc).casefold().endswith("none of the requested ids were found or valid"):
            return True
        raise


class _ComponentPlacement(Protocol):
    reference: str
    value: str
    footprint: str
    x: float
    y: float
    rotation: int


def _limit[T](items: Iterable[T]) -> tuple[list[T], int]:
    cfg = get_config()
    collected = list(items)
    return collected[: cfg.max_items_per_response], len(collected)


def _page_size(requested: int) -> int:
    if requested < 1:
        raise ValueError("page_size must be at least 1.")
    return min(requested, get_config().max_items_per_response)


def _paginate[T](items: Iterable[T], *, page: int, page_size: int) -> tuple[list[T], int, int]:
    if page < 1:
        raise ValueError("page must be at least 1.")
    normalized_page_size = _page_size(page_size)
    collected = list(items)
    total = len(collected)
    if total == 0:
        return [], 0, 0
    page_count = max(math.ceil(total / normalized_page_size), 1)
    if page > page_count:
        return [], total, page_count
    start = (page - 1) * normalized_page_size
    stop = start + normalized_page_size
    return collected[start:stop], total, page_count


def _matches_layer_filter(layer: int, filter_layer: str) -> bool:
    if not filter_layer:
        return True
    board_layer_name = BoardLayer.Name(layer)
    if board_layer_name.startswith("BL_"):
        board_layer_name = board_layer_name[3:]
    return resolve_layer_name(filter_layer) == resolve_layer_name(board_layer_name)


def _find_net(name: str) -> Net:
    net = Net()
    net.name = name
    return net


def _board_file_layer_name(layer_name: str) -> str:
    canonical = resolve_layer_name(layer_name)
    return canonical.replace("_", ".")


def _stackup_layer_key(name: str) -> str:
    return name.strip().replace(".", "_")


def _is_copper_stackup_layer(layer: StackupLayerSpec) -> bool:
    """Return whether a stackup entry is copper, judged by its layer name only.

    ``StackupLayerSpec.material`` defaults to ``"Copper"``, so a material-based
    test would turn every dielectric that omits its material into copper.
    """
    key = _stackup_layer_key(layer.name)
    return key in CANONICAL_LAYER_NAMES and key.endswith("_Cu")


def _is_tech_stackup_layer(layer: StackupLayerSpec) -> bool:
    """Return whether a stackup entry is a silkscreen, paste or solder-mask layer."""
    return _stackup_layer_key(layer.name) in _STACKUP_TECH_LAYERS


def _is_dielectric_stackup_layer(layer: StackupLayerSpec) -> bool:
    return not _is_copper_stackup_layer(layer) and not _is_tech_stackup_layer(layer)


def _stackup_layer_has_thickness(layer: StackupLayerSpec) -> bool:
    """Silkscreen and paste carry no thickness in a KiCad stackup; everything else does."""
    tech = _STACKUP_TECH_LAYERS.get(_stackup_layer_key(layer.name))
    return tech is None or tech[2]


def _validate_stackup_copper_sequence(layers: list[StackupLayerSpec]) -> list[str]:
    """Check that copper layers run F.Cu, In1.Cu ... In(n-2).Cu, B.Cu, top to bottom.

    KiCad derives the copper layer count from these names, so a gap or a reordering
    cannot be represented in a board file.
    """
    copper = [
        _board_file_layer_name(layer.name) for layer in layers if _is_copper_stackup_layer(layer)
    ]
    inner_count = max(len(copper) - 2, 0)
    expected = ["F.Cu", *(f"In{index}.Cu" for index in range(1, inner_count + 1)), "B.Cu"]
    if len(copper) < 2 or copper != expected:
        raise ValueError(
            "Stackup copper layers must be listed top to bottom as "
            f"{', '.join(expected)} (got: {', '.join(copper) or 'none'})."
        )
    return copper


def _quoted_character_state(char: str, in_string: bool, escaped: bool) -> tuple[bool, bool]:
    """Advance the lexer quote state without interpreting parentheses inside strings."""
    if not in_string:
        return char == '"', False
    if escaped:
        return True, False
    if char == "\\":
        return True, True
    return char != '"', False


def _direct_child_spans(block: str) -> list[tuple[str, int, int]]:
    """Return ``(keyword, start, end)`` for each direct child list of an S-expression."""
    spans: list[tuple[str, int, int]] = []
    depth = 0
    in_string = False
    escaped = False
    index = 0
    while index < len(block):
        char = block[index]
        if in_string or char == '"':
            in_string, escaped = _quoted_character_state(char, in_string, escaped)
            index += 1
            continue
        if char == "(" and depth == 1:
            child, length = _extract_block(block, index)
            if not child:
                break
            keyword = re.match(r'\(\s*([^\s()"]+)', child)
            spans.append((keyword.group(1) if keyword else "", index, index + length))
            index += length
            continue
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth <= 0:
                break
        index += 1
    return spans


def _child_span(block: str, keyword: str) -> tuple[int, int] | None:
    return next(
        ((start, end) for name, start, end in _direct_child_spans(block) if name == keyword),
        None,
    )


def _layer_table_type(layer: StackupLayerSpec) -> str:
    layer_type = layer.type.casefold()
    if layer_type in {"power", "ground", "gnd", "plane"}:
        return "power"
    if layer_type in {"mixed", "jumper"}:
        return layer_type
    return "signal"


def _drop_line(text: str, start: int, end: int) -> str:
    """Remove ``text[start:end]`` together with its line's indentation and line break."""
    line_start = text.rfind("\n", 0, start) + 1
    if text[line_start:start].strip():
        line_start = start
    line_end = end
    while line_end < len(text) and text[line_end] in " \t":
        line_end += 1
    if line_end < len(text) and text[line_end] == "\n":
        line_end += 1
    return text[:line_start] + text[line_end:]


def _layer_table_entries(table: str) -> dict[str, tuple[int, int, int]]:
    """Map each layer-table name to ``(layer id, start, end)`` within ``table``."""
    entries: dict[str, tuple[int, int, int]] = {}
    for _keyword, start, end in _direct_child_spans(table):
        entry = re.match(rf"\(\s*(\d+)\s+{STRING_PATTERN}", table[start:end])
        if entry is not None:
            entries[entry.group(2)] = (int(entry.group(1)), start, end)
    return entries


def _line_indent(text: str, position: int) -> str:
    line_start = text.rfind("\n", 0, position) + 1
    indent = text[line_start:position]
    return indent if not indent.strip() else ""


def _check_dropped_layers_are_unused(content: str, removals: list[str]) -> None:
    used = {name.replace("_", ".") for name in _infer_layers_from_board_items(content)}
    if busy := sorted(set(removals) & used):
        raise ValueError(
            "The new stackup drops copper layers that still carry board items: "
            f"{', '.join(busy)}. Move or delete those items first."
        )


def _stackup_layer_table_edits(
    content: str,
    table: str,
    entries: dict[str, tuple[int, int, int]],
    layers: list[StackupLayerSpec],
    legacy: bool,
) -> list[tuple[int, int, str]]:
    wanted_inner = {
        name: layer
        for layer in layers
        if _is_copper_stackup_layer(layer)
        and (name := _board_file_layer_name(layer.name)) not in {"F.Cu", "B.Cu"}
    }
    removals = [n for n in entries if re.fullmatch(r"In\d+\.Cu", n) and n not in wanted_inner]
    copper_additions = [name for name in wanted_inner if name not in entries]
    tech_additions = [
        (_TECH_LAYER_TABLE_IDS[key][0 if legacy else 1], file_name)
        for layer in layers
        if (key := _stackup_layer_key(layer.name)) in _STACKUP_TECH_LAYERS
        and (file_name := _STACKUP_TECH_LAYERS[key][0]) not in entries
    ]
    if removals:
        _check_dropped_layers_are_unused(content, removals)

    edits: list[tuple[int, int, str]] = [
        (entries[name][1], entries[name][2], "") for name in removals
    ]
    if copper_additions:
        if "B.Cu" not in entries:
            raise ValueError("The board layer table has no B.Cu entry to add inner layers before.")
        b_cu_start = entries["B.Cu"][1]
        indent = _line_indent(table, b_cu_start)
        inserted = "".join(
            f"({index if legacy else 2 * index + 2} {_sexpr_string(name)} "
            f"{_layer_table_type(wanted_inner[name])})\n{indent}"
            for name in copper_additions
            for index in [int(name[2:-3])]
        )
        edits.append((b_cu_start, b_cu_start, inserted))
    if tech_additions and entries:
        last_end = max(end for _layer_id, _start, end in entries.values())
        indent = _line_indent(table, max(start for _layer_id, start, _end in entries.values()))
        inserted = "".join(
            f"\n{indent}({layer_id} {_sexpr_string(name)} user)"
            for layer_id, name in tech_additions
        )
        edits.append((last_end, last_end, inserted))

    return edits


def _sync_layer_table_with_stackup(content: str, layers: list[StackupLayerSpec]) -> str:
    """Make the root ``(layers ...)`` table agree with the stackup.

    KiCad resolves stackup entries through this table and takes the copper layer
    count from it. A stackup naming a layer the table lacks (an inner copper layer,
    or a solder mask on a minimal board) is loaded with that entry turned into a
    dielectric, so the table has to follow the stackup: inner copper layers are added
    or, when nothing uses them, removed, and missing mask/silk/paste layers are added.
    """
    table_span = _child_span(content, "layers")
    if table_span is None:
        return content
    table_start, table_end = table_span
    table = content[table_start:table_end]
    entries = _layer_table_entries(table)
    legacy = entries.get("B.Cu", (2, 0, 0))[0] == 31  # KiCad 8 numbering: B.Cu = 31

    edits = _stackup_layer_table_edits(content, table, entries, layers, legacy)
    if not edits:
        return content
    for start, end, replacement in sorted(edits, reverse=True):
        if replacement:
            table = table[:start] + replacement + table[end:]
        else:
            table = _drop_line(table, start, end)
    return content[:table_start] + table + content[table_end:]


def _indent_block(block: str, level: int) -> str:
    prefix = "\t" * level
    return "\n".join(f"{prefix}{line}" for line in block.strip().splitlines())


def _replace_or_append_root_block(content: str, keyword: str, block: str) -> str:
    normalized = _normalize_board_content(content)
    replacement = _indent_block(block, 1)
    match = re.search(rf"(?m)^\s*\({re.escape(keyword)}\b", normalized)
    if match is None:
        return _append_board_blocks(normalized, [block])
    existing, length = _extract_block(normalized, match.start())
    if not existing:
        return _append_board_blocks(normalized, [block])
    return normalized[: match.start()] + replacement + normalized[match.start() + length :]


def _replace_or_append_child_block(parent_block: str, keyword: str, child_block: str) -> str:
    replacement = _indent_block(child_block, 2)
    match = re.search(rf"(?m)^\s*\({re.escape(keyword)}\b", parent_block)
    if match is not None:
        existing, length = _extract_block(parent_block, match.start())
        if existing:
            return (
                parent_block[: match.start()] + replacement + parent_block[match.start() + length :]
            )

    insert_at = parent_block.rfind(")")
    if insert_at == -1:
        raise ValueError("Unable to update the board setup block.")
    before = parent_block[:insert_at].rstrip()
    after = parent_block[insert_at:]
    return f"{before}\n{replacement}\n\t{after.lstrip()}"


def _stackup_state_path() -> Path:
    return require_safe_export_file(get_config().ensure_output_dir() / STACKUP_STATE_FILE)


def _write_stackup_state(layers: list[StackupLayerSpec]) -> Path:
    path = _stackup_state_path()
    atomic_metadata_write(path, json.dumps([layer.model_dump() for layer in layers], indent=2))
    return path


def _load_stackup_state() -> list[StackupLayerSpec] | None:
    path = _stackup_state_path()
    if not path.exists():
        return None
    payload = cast(list[dict[str, Any]], json.loads(path.read_text(encoding="utf-8")))
    return [StackupLayerSpec.model_validate(item) for item in payload]


def _stackup_layer_material(normalized_name: str, raw_material: object) -> str:
    material = str(raw_material or "")
    if material:
        return material
    return "Copper" if normalized_name.endswith("_Cu") else "FR4"


def _stackup_layer_type(normalized_name: str, raw_type: object) -> str:
    layer_type = str(raw_type or "")
    if layer_type:
        return layer_type
    return "signal" if normalized_name.endswith("_Cu") else "dielectric"


def _stackup_layer_name(index: int, raw_layer: object) -> tuple[str, str]:
    if isinstance(raw_layer, int):
        name = BoardLayer.Name(raw_layer).removeprefix("BL_")
    else:
        name = str(raw_layer or f"dielectric_{index}")
    normalized_name = name.replace(".", "_")
    final_name = normalized_name if normalized_name in CANONICAL_LAYER_NAMES else name
    return name, final_name


def _stackup_layer_from_kipy(index: int, layer: object) -> StackupLayerSpec | None:
    name, final_name = _stackup_layer_name(index, getattr(layer, "layer", ""))
    normalized_name = name.replace(".", "_")
    thickness_nm = int(getattr(layer, "thickness", 0))
    if not thickness_nm:
        # Silkscreen and paste have no thickness in KiCad; they add nothing to the board.
        return None
    material = _stackup_layer_material(normalized_name, getattr(layer, "material_name", ""))
    raw_type = getattr(layer, "type_name", "") or getattr(layer, "type", "")
    layer_type = _stackup_layer_type(normalized_name, raw_type)
    spec_kwargs: dict[str, Any] = {
        "name": final_name,
        "type": layer_type,
        "thickness_mm": nm_to_mm(thickness_nm),
        "material": material,
    }
    epsilon_r = getattr(layer, "epsilon_r", None)
    if isinstance(epsilon_r, int | float) and epsilon_r != 0:
        spec_kwargs["epsilon_r"] = float(epsilon_r)
    loss_tangent = getattr(layer, "loss_tangent", None)
    if isinstance(loss_tangent, int | float) and loss_tangent != 0:
        spec_kwargs["loss_tangent"] = float(loss_tangent)
    return StackupLayerSpec.model_validate(spec_kwargs)


def _stackup_specs_from_board() -> list[StackupLayerSpec] | None:
    if not _board_is_open():
        return None

    stackup = get_board().get_stackup()
    specs = [
        spec
        for index, layer in enumerate(getattr(stackup, "layers", []))
        if (spec := _stackup_layer_from_kipy(index, layer)) is not None
    ]
    return specs or None


def _extract_board_stackup_block(content: str) -> str | None:
    match = re.search(r"(?m)^\s*\(setup\b", content)
    if match is None:
        return None
    setup_block, _ = _extract_block(content, match.start())
    stackup_match = re.search(r"(?m)^\s*\(stackup\b", setup_block)
    if stackup_match is None:
        return None
    stackup_block, _ = _extract_block(setup_block, stackup_match.start())
    return stackup_block or None


def _stackup_layer_name_from_header(layer_block: str) -> str | None:
    """Map a stackup ``(layer ...)`` header to a spec name, or ``None`` if unrecognised.

    Accepts KiCad's own syntax (``(layer "F.Cu" ...)``, ``(layer "dielectric 1" ...)``)
    and the positional form older releases of this server wrote
    (``(layer "F.Cu" 0 ...)``, ``(layer dielectric 1 ...)``).
    """
    stripped = layer_block.lstrip()
    bare = re.match(r"\(layer\s+dielectric\s+(\d+)", stripped)
    if bare is not None:
        return f"dielectric_{bare.group(1)}"
    quoted = re.match(rf"\(layer\s+{STRING_PATTERN}", stripped)
    if quoted is None:
        return None
    raw_name = quoted.group(1)
    if (dielectric := _DIELECTRIC_NAME_RE.fullmatch(raw_name.strip())) is not None:
        return f"dielectric_{dielectric.group(1)}"
    key = _stackup_layer_key(raw_name)
    if (key in CANONICAL_LAYER_NAMES and key.endswith("_Cu")) or key in _STACKUP_TECH_LAYERS:
        return key
    return None


def _parse_single_stackup_layer(layer_block: str) -> StackupLayerSpec | None:
    layer_name = _stackup_layer_name_from_header(layer_block)
    if layer_name is None:
        return None

    thickness_match = re.search(rf"\(thickness\s+({FLOAT_PATTERN})\)", layer_block)
    if thickness_match is None or float(thickness_match.group(1)) <= 0:
        # Silkscreen and paste entries carry no thickness.
        return None
    if layer_name.endswith("_Cu"):
        default_material = "Copper"
    elif layer_name in _STACKUP_TECH_LAYERS:
        default_material = "Not specified"
    else:
        default_material = "FR4"

    type_match = re.search(r'\(type\s+"([^"]+)"\)', layer_block)
    material_match = re.search(r'\(material\s+"([^"]+)"\)', layer_block)
    epsilon_match = re.search(rf"\(epsilon_r\s+({FLOAT_PATTERN})\)", layer_block)
    loss_match = re.search(rf"\(loss_tangent\s+({FLOAT_PATTERN})\)", layer_block)
    epsilon_text = epsilon_match.group(1) if epsilon_match is not None else None
    loss_text = loss_match.group(1) if loss_match is not None else None

    return StackupLayerSpec.model_validate(
        {
            "name": layer_name,
            "type": type_match.group(1) if type_match else "signal",
            "thickness_mm": float(thickness_match.group(1)),
            "material": material_match.group(1) if material_match else default_material,
            "epsilon_r": float(epsilon_text) if epsilon_text is not None else None,
            "loss_tangent": float(loss_text) if loss_text is not None else None,
        }
    )


def _parse_stackup_specs_from_board_text(content: str) -> list[StackupLayerSpec] | None:
    stackup_block = _extract_board_stackup_block(content)
    if not stackup_block:
        return None

    specs: list[StackupLayerSpec] = []
    cursor = 0
    while cursor < len(stackup_block):
        layer_match = re.search(r"(?m)^\s*\(layer\b", stackup_block[cursor:])
        if layer_match is None:
            break
        start = cursor + layer_match.start()
        layer_block, length = _extract_block(stackup_block, start)
        if not layer_block:
            break
        cursor = start + length
        spec = _parse_single_stackup_layer(layer_block)
        if spec is not None:
            specs.append(spec)
    return specs or None


def _current_stackup_specs(*, prefer_project_state: bool = False) -> list[StackupLayerSpec]:
    if prefer_project_state and (state_specs := _load_stackup_state()):
        return state_specs
    if (board_specs := _stackup_specs_from_board()) is not None:
        return board_specs
    if state_specs := _load_stackup_state():
        return state_specs
    board_text = _get_pcb_file_for_sync().read_text(encoding="utf-8", errors="ignore")
    if (parsed_specs := _parse_stackup_specs_from_board_text(board_text)) is not None:
        return parsed_specs
    raise ValueError(
        "No stackup data is available. Configure one with pcb_set_stackup() "
        "or open the board in KiCad."
    )


def _total_stackup_thickness_mm(layers: list[StackupLayerSpec]) -> float:
    return round(
        sum(layer.thickness_mm for layer in layers if _stackup_layer_has_thickness(layer)), 4
    )


def _render_general_block(total_thickness_mm: float) -> str:
    return f"(general\n\t(thickness {total_thickness_mm:.4f})\n)"


def _set_general_thickness(content: str, total_thickness_mm: float) -> str:
    """Set ``(general (thickness ...))`` while keeping the block's other children."""
    general_span = _child_span(content, "general")
    if general_span is None:
        return _replace_or_append_root_block(
            content, "general", _render_general_block(total_thickness_mm)
        )
    start, end = general_span
    general = content[start:end]
    thickness = f"(thickness {total_thickness_mm:.4f})"
    if (thickness_span := _child_span(general, "thickness")) is not None:
        updated = general[: thickness_span[0]] + thickness + general[thickness_span[1] :]
    else:
        updated = _replace_or_append_child_block(general, "thickness", thickness)
    return content[:start] + updated + content[end:]


def _dielectric_property_lines(layer: StackupLayerSpec) -> list[str]:
    lines: list[str] = []
    if layer.epsilon_r is not None:
        lines.append(f"\t(epsilon_r {layer.epsilon_r:.4f})")
    if layer.loss_tangent is not None:
        lines.append(f"\t(loss_tangent {layer.loss_tangent:.4f})")
    return lines


def _render_stackup_layer_block(layer: StackupLayerSpec, dielectric_index: int) -> str:
    """Render one stackup entry in KiCad's own board-file syntax."""
    tech = _STACKUP_TECH_LAYERS.get(_stackup_layer_key(layer.name))
    material_given = layer.material.casefold() != "copper"
    if _is_copper_stackup_layer(layer):
        lines = [
            f"(layer {_sexpr_string(_board_file_layer_name(layer.name))}",
            '\t(type "copper")',
            f"\t(thickness {layer.thickness_mm:.4f})",
        ]
    elif tech is not None:
        file_name, kicad_type, has_thickness = tech
        lines = [f"(layer {_sexpr_string(file_name)}", f"\t(type {_sexpr_string(kicad_type)})"]
        if has_thickness:
            lines.append(f"\t(thickness {layer.thickness_mm:.4f})")
            if material_given:
                lines.append(f"\t(material {_sexpr_string(layer.material)})")
            lines.extend(_dielectric_property_lines(layer))
    else:
        layer_type = layer.type.casefold() if layer.type.casefold() == "prepreg" else "core"
        lines = [
            f'(layer "dielectric {dielectric_index}"',
            f'\t(type "{layer_type}")',
            f"\t(thickness {layer.thickness_mm:.4f})",
            f"\t(material {_sexpr_string(layer.material if material_given else 'FR4')})",
            *_dielectric_property_lines(layer),
        ]
    lines.append(")")
    return "\n".join(lines)


def _existing_stackup_properties(content: str) -> list[str]:
    """Return the non-layer children (finish, edge plating, ...) of the board's stackup."""
    stackup = _extract_board_stackup_block(content)
    if not stackup:
        return []
    return [
        stackup[start:end]
        for keyword, start, end in _direct_child_spans(stackup)
        if keyword != "layer"
    ]


def _render_stackup_block(
    layers: list[StackupLayerSpec], properties: list[str] | None = None
) -> str:
    blocks: list[str] = []
    dielectric_index = 0
    for layer in layers:
        if _is_dielectric_stackup_layer(layer):
            dielectric_index += 1
        blocks.append(_render_stackup_layer_block(layer, dielectric_index))
    blocks.extend(properties or ['(copper_finish "None")', "(dielectric_constraints no)"])
    rendered = "\n".join(_indent_block(block, 1) for block in blocks)
    return f"(stackup\n{rendered}\n)"


def _copper_layer_order(layer_name: str) -> int:
    canonical = resolve_layer_name(layer_name)
    if canonical not in _COPPER_LAYER_SEQUENCE:
        raise ValueError(f"Layer '{layer_name}' is not a copper routing layer.")
    return _COPPER_LAYER_SEQUENCE.index(canonical)


def _require_enabled_layers(*layer_names: str) -> None:
    """KiCad accepts a via that ends on a layer the board does not have, so check first."""
    enabled = set(get_board().get_enabled_layers())
    missing = [name for name in layer_names if resolve_layer(name) not in enabled]
    if missing:
        raise ValueError(
            f"The board has no layer {', '.join(resolve_layer_name(name) for name in missing)}. "
            "Use pcb_get_layers to see its layers."
        )


def _configure_layer_via(via: Via, *, from_layer: str, to_layer: str) -> None:
    start_layer = resolve_layer(from_layer)
    end_layer = resolve_layer(to_layer)
    via.padstack.proto.ClearField("layers")
    layer_container = cast(Any, via.padstack.layers)
    layer_container.extend([start_layer, end_layer])
    via.padstack.drill.start_layer = start_layer
    via.padstack.drill.end_layer = end_layer


def _impedance_context_for_layer(
    specs: list[StackupLayerSpec],
    layer_name: str,
) -> tuple[TraceType, float, float, float]:
    canonical = resolve_layer_name(layer_name)
    target_index = next(
        (index for index, layer in enumerate(specs) if layer.name.replace(".", "_") == canonical),
        None,
    )
    if target_index is None:
        available = ", ".join(layer.name for layer in specs)
        raise ValueError(f"Layer '{layer_name}' was not found in the current stackup: {available}")

    copper_indices = [index for index, layer in enumerate(specs) if _is_copper_stackup_layer(layer)]
    target = specs[target_index]
    previous_dielectric = next(
        (
            specs[index]
            for index in range(target_index - 1, -1, -1)
            if _is_dielectric_stackup_layer(specs[index])
        ),
        None,
    )
    next_dielectric = next(
        (
            specs[index]
            for index in range(target_index + 1, len(specs))
            if _is_dielectric_stackup_layer(specs[index])
        ),
        None,
    )
    adjacent_dielectrics = [
        layer for layer in (previous_dielectric, next_dielectric) if layer is not None
    ]
    if not adjacent_dielectrics:
        raise ValueError(
            "The current stackup does not define dielectric spacing around that layer."
        )

    is_outer = target_index in {copper_indices[0], copper_indices[-1]}
    if is_outer:
        dielectric = previous_dielectric or next_dielectric
        if dielectric is None:
            raise ValueError(
                "The current stackup does not define dielectric spacing around that layer."
            )
        trace_type: TraceType = "microstrip"
        height_mm = dielectric.thickness_mm
        er = dielectric.epsilon_r or 4.2
    else:
        trace_type = "stripline"
        height_mm = sum(layer.thickness_mm for layer in adjacent_dielectrics) / len(
            adjacent_dielectrics
        )
        er_values = [layer.epsilon_r or 4.2 for layer in adjacent_dielectrics]
        er = sum(er_values) / len(er_values)

    copper_oz = target.thickness_mm / copper_thickness_mm(1.0)
    return trace_type, height_mm, er, max(copper_oz, 0.1)


def _required_creepage_mm(
    voltage_v: float,
    pollution_degree: int,
    material_group: int,
) -> float:
    base_table: dict[int, list[tuple[float, float]]] = {
        1: [(50.0, 0.2), (100.0, 0.4), (150.0, 0.6), (300.0, 1.2), (600.0, 2.4)],
        2: [(50.0, 0.6), (100.0, 1.0), (150.0, 1.5), (300.0, 2.5), (600.0, 5.0)],
        3: [(50.0, 1.0), (100.0, 1.5), (150.0, 2.5), (300.0, 4.0), (600.0, 8.0)],
        4: [(50.0, 1.6), (100.0, 2.5), (150.0, 4.0), (300.0, 6.3), (600.0, 12.5)],
    }
    group_multiplier = {1: 0.8, 2: 0.9, 3: 1.0, 4: 1.1}
    table = base_table[pollution_degree]
    required_mm = table[-1][1]
    for threshold_v, creepage_mm in table:
        if voltage_v <= threshold_v:
            required_mm = creepage_mm
            break
    if voltage_v > table[-1][0]:
        required_mm += ((voltage_v - table[-1][0]) / 100.0) * 1.5
    return round(required_mm * group_multiplier[material_group], 3)


def _apply_stackup_to_board(
    content: str,
    layers: list[StackupLayerSpec],
    keepout_layer_intents: KeepoutLayerIntents | None = None,
) -> str:
    """Write ``layers`` as the board stackup, keeping KiCad's layer table in step.

    KiCad reads the copper layer count from the root ``(layers ...)`` table, so inner
    copper layers are added to (or, when unused, removed from) that table as well.
    """
    copper = _validate_stackup_copper_sequence(layers)
    updated = _normalize_board_content(content)
    if table_span := _child_span(updated, "layers"):
        start, end = table_span
        old_copper = set(_layer_table_entries(updated[start:end])) & COPPER_LAYERS
        updated = reconcile_footprint_keepouts(updated, old_copper, copper, keepout_layer_intents)
    elif keepout_layer_intents:
        raise ValueError("Cannot resolve rule intent without a board layer table.")
    updated = _sync_layer_table_with_stackup(updated, layers)
    updated = _set_general_thickness(updated, _total_stackup_thickness_mm(layers))
    stackup_block = _render_stackup_block(layers, _existing_stackup_properties(updated))
    match = re.search(r"(?m)^\s*\(setup\b", updated)
    if match is None:
        setup_block = "(setup\n" + _indent_block(stackup_block, 1) + "\n)"
        return _replace_or_append_root_block(updated, "setup", setup_block)

    existing_setup, _ = _extract_block(updated, match.start())
    refreshed_setup = _replace_or_append_child_block(existing_setup, "stackup", stackup_block)
    return _replace_or_append_root_block(updated, "setup", refreshed_setup)


def _find_footprint_on_board(board: object, reference: str) -> _FootprintLike | None:
    for footprint in cast(Iterable[_FootprintLike], board_footprints(board)):
        if footprint.reference_field.text.value == reference:
            return footprint
    return None


def _native_footprint_uuid(value: str) -> str | None:
    try:
        parsed = uuid.UUID(value)
    except ValueError:
        return None
    if not parsed.int or str(parsed) != value.lower():
        return None
    return str(parsed)


def _find_move_footprint(board: object, selector: str) -> tuple[_FootprintLike, str] | None:
    """Resolve exactly one live footprint, never a file-backed inspection ID."""
    if selector.startswith("file:"):
        raise ValueError(
            "File-backed inspection identifiers cannot be used for live edits. "
            "Use a unique reference or the native UUID from a live footprint listing."
        )
    native_id = _native_footprint_uuid(selector)
    footprints = cast(list[_FootprintLike], board_footprints(board))
    matches = [
        footprint
        for footprint in footprints
        if (
            _item_id_value(footprint).lower() == native_id
            if native_id is not None
            else footprint.reference_field.text.value == selector
        )
    ]
    if len(matches) > 1:
        raise ValueError(
            "Ambiguous footprint identity; use a unique native UUID from the live board."
        )
    if not matches:
        return None
    selected = matches[0]
    selected_id = _native_footprint_uuid(_item_id_value(selected))
    if selected_id is None:
        raise ValueError("Footprint has no verifiable native UUID; no changes were made.")
    if sum(_item_id_value(item).lower() == selected_id for item in footprints) != 1:
        raise ValueError("Ambiguous native footprint UUID; no changes were made.")
    return selected, selected_id


def _verify_footprint_position(footprint: _FootprintLike, x_mm: float, y_mm: float) -> None:
    if _coord_nm(footprint.position, "x") != mm_to_nm(x_mm) or _coord_nm(
        footprint.position, "y"
    ) != mm_to_nm(y_mm):
        raise FootprintRotationError("Footprint position verification failed after the move.")


def _verify_footprint_transform(
    board: object,
    _updated: object,
    *,
    native_id: str,
    x_mm: float,
    y_mm: float,
    rotation_attribute: RotationAttribute,
    rotation_deg: float,
) -> bool:
    try:
        resolved = _find_move_footprint(board, native_id)
        if resolved is None:
            return False
        refreshed, _ = resolved
        _verify_footprint_position(refreshed, x_mm, y_mm)
        verify_footprint_rotation(
            refreshed,
            rotation_attribute,
            rotation_deg,
        )
        return True
    except (AttributeError, FootprintRotationError, TypeError, ValueError):
        return False


def _footprint_flip_layer_map(expected_layer: int) -> dict[int, int]:
    front_to_back = {
        int(BoardLayer.BL_F_Cu): int(BoardLayer.BL_B_Cu),
        int(BoardLayer.BL_F_Adhes): int(BoardLayer.BL_B_Adhes),
        int(BoardLayer.BL_F_Paste): int(BoardLayer.BL_B_Paste),
        int(BoardLayer.BL_F_SilkS): int(BoardLayer.BL_B_SilkS),
        int(BoardLayer.BL_F_Mask): int(BoardLayer.BL_B_Mask),
        int(BoardLayer.BL_F_CrtYd): int(BoardLayer.BL_B_CrtYd),
        int(BoardLayer.BL_F_Fab): int(BoardLayer.BL_B_Fab),
    }
    if int(expected_layer) == int(BoardLayer.BL_B_Cu):
        return front_to_back
    if int(expected_layer) == int(BoardLayer.BL_F_Cu):
        return {back: front for front, back in front_to_back.items()}
    return {}


def _footprint_item_key(item: object) -> str:
    item_id = getattr(getattr(item, "id", None), "value", None)
    if item_id is not None:
        return str(item_id)
    name = getattr(item, "name", None)
    if name:
        return str(name)
    text_value = getattr(getattr(item, "text", None), "value", None)
    if text_value is None:
        text_value = getattr(item, "value", None)
    if text_value is not None:
        return f"{type(item).__name__}:{text_value}"
    return type(item).__name__


def _footprint_flip_child_side(
    snapshot: tuple[
        tuple[tuple[str, int], ...],
        tuple[tuple[str, int], ...],
        tuple[tuple[str, tuple[int, ...]], ...],
    ],
) -> int | None:
    front_to_back = _footprint_flip_layer_map(int(BoardLayer.BL_B_Cu))
    front_layers = set(front_to_back)
    back_layers = set(front_to_back.values())
    child_layers = [layer for _, layer in (*snapshot[0], *snapshot[1])]
    child_layers.extend(layer for _, pad_layers in snapshot[2] for layer in pad_layers)
    has_front = any(layer in front_layers for layer in child_layers)
    has_back = any(layer in back_layers for layer in child_layers)
    if has_front and not has_back:
        return int(BoardLayer.BL_F_Cu)
    if has_back and not has_front:
        return int(BoardLayer.BL_B_Cu)
    return None


def _set_footprint_layer_tag(
    board: object,
    footprint: object,
    target_layer: int,
) -> list[object]:
    cast(Any, footprint).layer = target_layer
    reject_silent_loss_update_items([footprint])
    return list(cast(Any, board).update_items([footprint]))


def _flip_footprint_native(
    board: object,
    footprint: object,
    *,
    restore_layer: int | None = None,
) -> list[object]:
    board_api = cast(Any, board)
    flipped = list(
        board_api.flip_items(
            cast(BoardItem, footprint),
            direction=board_commands_pb2.BoardFlipDirection.BFD_LEFT_RIGHT,
        )
    )
    if restore_layer is not None:
        for item in flipped:
            item.layer = restore_layer
        reject_silent_loss_update_items(flipped)
        return list(board_api.update_items(flipped))
    return flipped


def _footprint_flip_layer_snapshot(
    footprint: FootprintInstance,
) -> tuple[
    tuple[tuple[str, int], ...],
    tuple[tuple[str, int], ...],
    tuple[tuple[str, tuple[int, ...]], ...],
]:
    definition = footprint.definition
    text_layers = tuple(
        sorted((_footprint_item_key(item), int(item.layer)) for item in footprint.texts_and_fields)
    )
    shape_layers = tuple(
        sorted((_footprint_item_key(item), int(item.layer)) for item in definition.shapes)
    )
    pad_layers = tuple(
        sorted(
            (
                _footprint_item_key(pad),
                tuple(sorted(int(layer) for layer in pad.padstack.layers)),
            )
            for pad in definition.pads
        )
    )
    return text_layers, shape_layers, pad_layers


def _verify_footprint_flip(
    board: object,
    flipped_items: object,
    *,
    reference: str,
    expected_layer: int,
    before_snapshot: tuple[
        tuple[tuple[str, int], ...],
        tuple[tuple[str, int], ...],
        tuple[tuple[str, tuple[int, ...]], ...],
    ],
    flip_children: bool = True,
) -> bool:
    if not isinstance(flipped_items, Sequence) or len(flipped_items) != 1:
        return False
    flipped = flipped_items[0]
    refreshed = _find_footprint_on_board(board, reference)
    if refreshed is None:
        return False
    try:
        layer_map = _footprint_flip_layer_map(expected_layer) if flip_children else {}
        if flip_children and not layer_map:
            return False
        # A native flip swaps both sides, including dual-sided through-hole
        # copper/mask sets. A one-way map incorrectly duplicates target layers.
        layer_map |= {back: front for front, back in layer_map.items()}
        after_snapshot = _footprint_flip_layer_snapshot(cast(FootprintInstance, refreshed))
        expected_text_layers = tuple(
            sorted((key, layer_map.get(layer, layer)) for key, layer in before_snapshot[0])
        )
        expected_shape_layers = tuple(
            sorted((key, layer_map.get(layer, layer)) for key, layer in before_snapshot[1])
        )
        expected_pad_layers = tuple(
            sorted(
                (
                    key,
                    tuple(sorted(layer_map.get(layer, layer) for layer in layers)),
                )
                for key, layers in before_snapshot[2]
            )
        )
        return (
            flipped.reference_field.text.value == reference
            and int(flipped.layer) == int(expected_layer)
            and int(refreshed.layer) == int(expected_layer)
            and after_snapshot == (expected_text_layers, expected_shape_layers, expected_pad_layers)
        )
    except (AttributeError, TypeError, ValueError):
        return False


def _format_selection_id(item: object) -> str:
    # Callers must be able to pass the complete identifier back to mutation tools.
    return _item_id_value(item)


def _get_pcb_file_for_sync() -> Path:
    cfg = get_config()
    if cfg.pcb_file is not None:
        path = cfg.pcb_file
    elif cfg.project_file is not None:
        path = cfg.project_file.with_suffix(_BOARD_SUFFIX)
        cfg.pcb_file = path
    else:
        raise ValueError(
            "No PCB file is configured. Call kicad_set_project() or set KICAD_MCP_PCB_FILE."
        )
    if not path.exists():
        write_export_text(path, _default_board_text())
        format_upgrade = upgrade_generated_file(
            path, "pcb", _run_cli, allowed_root=get_config().workspace
        )
        if not format_upgrade.upgraded:
            logger.warning(
                "generated_board_format_migration_unavailable",
                path=str(path),
                detail=format_upgrade.detail,
            )
    return path


def run_auto_refill_zones() -> str:
    """Module-level zone refill — callable from project_auto_fix_loop.

    Tries to refill all copper zones via KiCad IPC.  Gracefully returns an
    informational message (not an exception) when no KiCad session is running,
    so the auto-fix loop can continue to the next gate without aborting.
    """
    from ..connection import KiCadConnectionError
    from ..connection import get_board as _get_board

    try:
        _run_queued_ipc_mutation(
            "pcb_refill_zones",
            lambda: _get_board().refill_zones(block=True, max_poll_seconds=60.0),
        )
        return "Zones refilled successfully."
    except KiCadConnectionError:
        return (
            "Zone refill skipped — KiCad is not running. "
            "Open the PCB in KiCad and run Edit > Fill All Zones (B) manually."
        )
    except Exception as exc:
        return f"Zone refill failed: {exc}"


def _transactional_board_write(mutator: Callable[[str], str]) -> str:
    with _BOARD_FILE_WRITE_LOCK:
        board_file = _get_pcb_file_for_sync()
        original = board_file.read_bytes()
        original_mode = stat.S_IMODE(board_file.stat().st_mode)
        current = _normalize_board_content(
            original.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        )
        updated = mutator(current)
        _validate_board_text(updated)
        temp_path: Path | None = None
        try:
            with NamedTemporaryFile(
                "w", encoding="utf-8", delete=False, dir=board_file.parent
            ) as handle:
                temp_path = Path(handle.name)
                handle.write(updated)
                handle.flush()
                os.fsync(handle.fileno())
            temp_path.chmod(original_mode)
            replace_if_unchanged(temp_path, board_file, original)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
        format_upgrade = upgrade_generated_file(
            board_file, "pcb", _run_cli, allowed_root=get_config().workspace
        )
        if not format_upgrade.upgraded:
            logger.warning(
                "generated_board_format_migration_unavailable",
                path=str(board_file),
                detail=format_upgrade.detail,
            )
        clear_ttl_cache()
        return str(board_file)


def _board_is_open() -> bool:
    try:
        get_board()
    except (KiCadConnectionError, OSError) as exc:
        logger.debug("board_not_open", error=str(exc))
        return False
    return True


def _first_error_line(error: BaseException) -> str:
    return str(error).splitlines()[0] if str(error).splitlines() else type(error).__name__


def _configured_board_file() -> Path | None:
    cfg = get_config()
    candidates: list[Path] = []
    if cfg.pcb_file is not None:
        candidates.append(cfg.pcb_file)
    if cfg.project_file is not None:
        candidates.append(cfg.project_file.with_suffix(_BOARD_SUFFIX))
    if cfg.project_dir is not None:
        candidates.extend(sorted(cfg.project_dir.glob("*.kicad_pcb")))
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0] if candidates else None


def _ipc_endpoint_label() -> str:
    socket_path = get_config().kicad_socket_path
    return str(socket_path) if socket_path is not None else "auto-discovery"


def _format_file_backed_diagnostics(
    ipc_error: BaseException,
    *,
    board_file: Path | None,
    fallback_status: str,
) -> list[str]:
    cfg = get_config()
    project_path = cfg.project_dir if cfg.project_dir is not None else _NOT_CONFIGURED_LABEL
    return [
        _DIAGNOSTICS_HEADER,
        _FILE_BACKED_SOURCE_LABEL,
        f"- IPC endpoint: {_ipc_endpoint_label()}",
        f"- KiCad board from IPC: unavailable ({_first_error_line(ipc_error)})",
        f"- Active project path: {project_path}",
        f"- Board file: {board_file if board_file is not None else _NOT_CONFIGURED_LABEL}",
        f"- Fallback status: {fallback_status}",
    ]


def _format_board_file_diagnostics(
    *,
    board_file: Path | None,
    status: str,
) -> list[str]:
    """Render configured board-file diagnostics for file-only PCB tools."""
    cfg = get_config()
    project_path = cfg.project_dir if cfg.project_dir is not None else _NOT_CONFIGURED_LABEL
    return [
        _DIAGNOSTICS_HEADER,
        _FILE_BACKED_SOURCE_LABEL,
        f"- Active project path: {project_path}",
        f"- Board file: {board_file if board_file is not None else _NOT_CONFIGURED_LABEL}",
        f"- Fallback status: {status}",
    ]


def _board_file_diagnostic_payload(
    *,
    board_file: Path | None,
    status: str,
) -> dict[str, str]:
    """Return machine-readable configured board-file diagnostics."""
    cfg = get_config()
    return {
        "source": "file-backed",
        "active_project_path": str(cfg.project_dir) if cfg.project_dir is not None else "",
        "board_file": str(board_file) if board_file is not None else "",
        "fallback_status": status,
    }


def _with_pcb_diagnostics(message: str) -> str:
    """Append active board diagnostics to a live-IPC empty-state read response.

    Used when KiCad IPC is available but the board has empty results (no nets,
    no vias, etc.).  For the file-backed fallback path the diagnostics are
    already added by ``_format_file_backed_diagnostics``.
    """
    cfg = get_config()
    board_file = _configured_board_file()
    project_path = cfg.project_dir if cfg.project_dir is not None else _NOT_CONFIGURED_LABEL
    return "\n".join(
        [
            message,
            _DIAGNOSTICS_HEADER,
            "- Source: live-gui",
            f"- Active project path: {project_path}",
            f"- Board file: {board_file if board_file is not None else _NOT_CONFIGURED_LABEL}",
        ]
    )


def _load_file_backed_board(
    ipc_error: BaseException, *, strict: bool = False
) -> tuple[Path, str, list[str]] | str:
    board_file = _configured_board_file()
    if board_file is None:
        return "\n".join(
            [
                "Live PCB context is unavailable and no configured .kicad_pcb file was found.",
                *_format_file_backed_diagnostics(
                    ipc_error,
                    board_file=None,
                    fallback_status="unavailable: no configured board file",
                ),
            ]
        )
    if not board_file.exists():
        return "\n".join(
            [
                "Live PCB context is unavailable and the configured .kicad_pcb file is missing.",
                *_format_file_backed_diagnostics(
                    ipc_error,
                    board_file=board_file,
                    fallback_status="unavailable: board file does not exist",
                ),
            ]
        )
    try:
        before = board_file.stat() if strict else None
        content = board_file.read_text(encoding="utf-8", errors="strict" if strict else "ignore")
        if before is not None:
            after = board_file.stat()
            if (
                before.st_dev,
                before.st_ino,
                before.st_size,
                before.st_mtime_ns,
                before.st_ctime_ns,
            ) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise ValueError("board changed while reading")
        content = _normalize_board_content(content)
    except (OSError, ValueError) as exc:
        if not strict:
            raise
        return "\n".join(
            [
                "File-backed PCB inspection unavailable: "
                "the saved board could not be read consistently.",
                *_format_file_backed_diagnostics(
                    ipc_error,
                    board_file=board_file,
                    fallback_status=f"unavailable: {exc}",
                ),
            ]
        )
    diagnostics = _format_file_backed_diagnostics(
        ipc_error,
        board_file=board_file,
        fallback_status="using file-backed .kicad_pcb parser",
    )
    return board_file, content, diagnostics


def _block_net_label(block: str, net_table: dict[str, str]) -> str:
    name = block_net_name(block, net_table)
    if name:
        return name
    number = re.search(r"\(net\s+(\d+)\)", block)
    return f"net-{number.group(1)}" if number is not None else _NONE_LABEL


def _board_file_segments(content: str) -> list[dict[str, object]]:
    net_table = board_net_table(content)
    segments: list[dict[str, object]] = []
    for index, block in enumerate(_iter_blocks(content, "segment"), start=1):
        start = re.search(rf"\(start\s+({FLOAT_PATTERN})\s+({FLOAT_PATTERN})\)", block)
        end = re.search(rf"\(end\s+({FLOAT_PATTERN})\s+({FLOAT_PATTERN})\)", block)
        layer = re.search(r'\(layer\s+"([^"]+)"\)', block)
        width = re.search(rf"\(width\s+({FLOAT_PATTERN})\)", block)
        segments.append(
            {
                "index": index,
                "start": (float(start.group(1)), float(start.group(2))) if start else None,
                "end": (float(end.group(1)), float(end.group(2))) if end else None,
                "layer": layer.group(1) if layer else _UNKNOWN_LABEL,
                "width_mm": float(width.group(1)) if width else None,
                "net": _block_net_label(block, net_table),
            }
        )
    return segments


def _quoted_values(text: str) -> list[str]:
    return [match.group(1) for match in re.finditer(STRING_PATTERN, text)]


def _board_file_vias(content: str) -> list[dict[str, object]]:
    net_table = board_net_table(content)
    vias: list[dict[str, object]] = []
    for index, block in enumerate(_iter_blocks(content, "via"), start=1):
        position = re.search(rf"\(at\s+({FLOAT_PATTERN})\s+({FLOAT_PATTERN})", block)
        size = re.search(rf"\(size\s+({FLOAT_PATTERN})\)", block)
        drill = re.search(rf"\(drill\s+({FLOAT_PATTERN})\)", block)
        layers = _LAYERS_BLOCK_RE.search(block)
        via_type_match = re.match(r"\(via\s+([A-Za-z_-]+)", block.strip())
        via_type = via_type_match.group(1) if via_type_match is not None else "through"
        vias.append(
            {
                "index": index,
                "position": (
                    (float(position.group(1)), float(position.group(2))) if position else None
                ),
                "diameter_mm": float(size.group(1)) if size else None,
                "drill_mm": float(drill.group(1)) if drill else None,
                "layers": _quoted_values(layers.group(1)) if layers else [],
                "net": _block_net_label(block, net_table),
                "type": via_type,
            }
        )
    return vias


def _board_file_zones(content: str) -> list[dict[str, object]]:
    net_table = board_net_table(content)
    zones: list[dict[str, object]] = []
    for index, block in enumerate(_iter_blocks(content, "zone"), start=1):
        name = re.search(rf"\(name\s+{STRING_PATTERN}\)", block)
        net_name = re.search(rf"\(net_name\s+{STRING_PATTERN}\)", block)
        layer = re.search(rf"\(layer\s+{STRING_PATTERN}\)", block)
        layers_match = _LAYERS_BLOCK_RE.search(block)
        layers = _quoted_values(layers_match.group(1)) if layers_match else []
        if not layers and layer is not None:
            layers = [layer.group(1)]
        if net_name is not None:
            zone_net = net_name.group(1)
        else:
            zone_net = _block_net_label(block, net_table)
        zones.append(
            {
                "index": index,
                "name": name.group(1) if name else "",
                "net": zone_net,
                "layers": layers,
            }
        )
    return zones


def _file_layer_sort_key(name: str) -> tuple[int, str]:
    normalized = name.replace(".", "_")
    try:
        return CANONICAL_LAYER_NAMES.index(normalized), name
    except ValueError:
        return len(CANONICAL_LAYER_NAMES) + 1, name


def _infer_layers_from_board_items(content: str) -> set[str]:
    """Collect layer names from board entities when no layer table is present."""
    inferred: set[str] = set()
    for segment in _board_file_segments(content):
        layer = str(segment.get("layer", "")).strip()
        if layer and layer != _UNKNOWN_LABEL:
            inferred.add(layer)
    for via in _board_file_vias(content):
        inferred.update(str(layer) for layer in cast(list[object], via.get("layers", [])) if layer)
    for zone in _board_file_zones(content):
        inferred.update(str(layer) for layer in cast(list[object], zone.get("layers", [])) if layer)
    for entry in _parse_board_footprint_blocks(content).values():
        layer_name = str(entry.get("layer_name", "")).strip()
        if layer_name:
            inferred.add(layer_name)
        inferred.update(_footprint_layers_from_block(str(entry.get("block", ""))))

    return inferred


def _board_file_layers(content: str) -> list[dict[str, object]]:
    root_layers = re.search(r"(?m)^\s*\(layers\b", content)
    if root_layers is not None:
        block, _ = _extract_block(content, root_layers.start())
        rows: list[dict[str, object]] = []
        for match in re.finditer(rf"(?m)^\s*\((\d+)\s+{STRING_PATTERN}(?:\s+([^\s)]+))?", block):
            rows.append(
                {
                    "index": int(match.group(1)),
                    "name": match.group(2),
                    "type": match.group(3) or "(unspecified)",
                }
            )
        if rows:
            return rows

    inferred = _infer_layers_from_board_items(content)

    if not inferred:
        # Standard KiCad default 2-layer board layers
        return [
            {"index": 0, "name": "F.Cu", "type": "signal"},
            {"index": 31, "name": "B.Cu", "type": "signal"},
            {"index": 34, "name": "F.Paste", "type": "surface"},
            {"index": 35, "name": "B.Paste", "type": "surface"},
            {"index": 36, "name": _FRONT_SILKSCREEN_LAYER, "type": "user"},
            {"index": 37, "name": "B.SilkS", "type": "user"},
            {"index": 38, "name": "F.Mask", "type": "user"},
            {"index": 39, "name": "B.Mask", "type": "user"},
            {"index": 40, "name": "Dwgs.User", "type": "user"},
            {"index": 41, "name": "Cmts.User", "type": "user"},
            {"index": 42, "name": "Eco1.User", "type": "user"},
            {"index": 43, "name": "Eco2.User", "type": "user"},
            {"index": 44, "name": "Edge.Cuts", "type": "user"},
            {"index": 45, "name": "Margin", "type": "user"},
            {"index": 46, "name": "F.CrtYd", "type": "user"},
            {"index": 47, "name": "B.CrtYd", "type": "user"},
            {"index": 48, "name": "F.Fab", "type": "user"},
            {"index": 49, "name": "B.Fab", "type": "user"},
        ]

    return [
        {"index": None, "name": layer, "type": "inferred"}
        for layer in sorted(inferred, key=_file_layer_sort_key)
    ]


def _matches_file_layer_filter(layer_name: str, filter_layer: str) -> bool:
    if not filter_layer:
        return True
    return resolve_layer_name(filter_layer) == resolve_layer_name(layer_name)


def _board_summary_report(
    *,
    text: str,
    source: str,
    tracks: int = 0,
    vias: int = 0,
    footprints: int = 0,
    zones: int = 0,
    nets: int = 0,
    shapes: int = 0,
    findings: list[Finding] | None = None,
) -> VerdictReport:
    resolved_findings = findings or []
    unavailable = any(finding.severity == "error" for finding in resolved_findings)
    return VerdictReport(
        text=text,
        summary=(
            "Board summary unavailable: neither live IPC nor a valid board file can be read."
            if unavailable
            else f"Board summary from {source}: {footprints} footprint(s), {nets} net(s)."
        ),
        verdict=VerdictReport.verdict_for([finding.severity for finding in resolved_findings]),
        failure_mode=resolved_findings[0].failure_mode if resolved_findings else "none",
        retryable=any(finding.retryable for finding in resolved_findings),
        findings=resolved_findings,
        next_action=(
            "Repair KiCad IPC connectivity or configure a valid .kicad_pcb project."
            if unavailable
            else "Use pcb_get_tracks(), pcb_get_footprints(), or run_drc() for details."
        ),
        metadata={
            "source": source,
            "available": not unavailable,
            **(
                {}
                if unavailable
                else {
                    "tracks": tracks,
                    "vias": vias,
                    "footprints": footprints,
                    "zones": zones,
                    "nets": nets,
                    "shapes": shapes,
                }
            ),
        },
    )


def _file_backed_board_summary(ipc_error: BaseException) -> VerdictReport:
    loaded = _load_file_backed_board(ipc_error)
    if isinstance(loaded, str):
        # An unreachable IPC session is an environment failure, not evidence
        # that the PCB is invalid. A missing configured board without an IPC
        # disconnect instead needs configuration repair, not blind retries.
        disconnected = isinstance(ipc_error, KiCadNotRunningError)
        return _board_summary_report(
            text=loaded,
            source="file-backed",
            findings=[
                Finding(
                    id=stable_finding_id("board_summary", "unavailable", loaded),
                    severity="error",
                    location=str(_configured_board_file() or ""),
                    description=loaded.splitlines()[0],
                    failure_mode="environment" if disconnected else "configuration",
                    retryable=disconnected,
                    remediation=(
                        "Reconnect the configured KiCad IPC endpoint or select an existing "
                        ".kicad_pcb project with kicad_set_project(project_dir=...)."
                    ),
                )
            ],
        )
    board_file, content, diagnostics = loaded
    footprints = _parse_board_footprint_blocks(content)
    tracks = _board_file_segments(content)
    vias = list(_iter_blocks(content, "via"))
    zones = list(_iter_blocks(content, "zone"))
    nets = board_file_nets(content)
    shapes = re.findall(r"(?m)^\s*\(gr_[a-zA-Z_]+", content)
    text = "\n".join(
        [
            "Board summary (file-backed fallback):",
            f"- Board file: {board_file}",
            f"- Tracks: {len(tracks)}",
            f"- Vias: {len(vias)}",
            f"- Footprints: {len(footprints)}",
            f"- Zones: {len(zones)}",
            f"- Nets: {len(nets)}",
            f"- Shapes: {len(shapes)}",
            *diagnostics,
        ]
    )
    return _board_summary_report(
        text=text,
        source="file-backed",
        tracks=len(tracks),
        vias=len(vias),
        footprints=len(footprints),
        zones=len(zones),
        nets=len(nets),
        shapes=len(shapes),
        findings=[
            Finding(
                id=stable_finding_id("board_summary", "ipc-fallback", board_file),
                severity="warning",
                location=str(board_file),
                description="Live KiCad IPC is unavailable; using file-backed board parser.",
                failure_mode="environment",
                retryable=True,
                remediation="Reconnect the KiCad IPC endpoint before relying on live-board state.",
                suggested_fix=SuggestedFix(tool="kicad_get_version", args={}),
            )
        ],
    )


def _file_backed_tracks(
    ipc_error: BaseException,
    *,
    page: int,
    page_size: int,
    filter_layer: str,
    filter_net: str,
) -> str:
    loaded = _load_file_backed_board(ipc_error)
    if isinstance(loaded, str):
        return loaded
    _, content, diagnostics = loaded
    all_tracks = [
        track
        for track in _board_file_segments(content)
        if _matches_file_layer_filter(str(track["layer"]), filter_layer)
        and (not filter_net or str(track["net"]).casefold() == filter_net.casefold())
    ]
    tracks, total, page_count = _paginate(all_tracks, page=page, page_size=page_size)
    if total == 0:
        message = (
            "No tracks match the supplied filters in the file-backed fallback."
            if filter_layer or filter_net
            else "No tracks are present in the file-backed fallback."
        )
        return "\n".join([message, *diagnostics])
    if not tracks:
        return "\n".join(
            [
                f"Track page {page} is out of range for file-backed fallback. "
                f"Available pages: 1-{page_count}.",
                *diagnostics,
            ]
        )

    lines = [
        f"Tracks (file-backed fallback, {total} total):",
        f"- Page {page}/{page_count} | Showing {len(tracks)}",
    ]
    for index, track in enumerate(tracks, start=1):
        start = cast(tuple[float, float] | None, track["start"])
        end = cast(tuple[float, float] | None, track["end"])
        start_text = f"({start[0]:.2f}, {start[1]:.2f})" if start else _UNKNOWN_LABEL
        end_text = f"({end[0]:.2f}, {end[1]:.2f})" if end else _UNKNOWN_LABEL
        width = track["width_mm"]
        width_text = f"{float(width):.3f} mm" if isinstance(width, int | float) else _UNKNOWN_LABEL
        lines.append(
            f"{index}. {start_text} -> {end_text} mm "
            f"layer={track['layer']} width={width_text} net={track['net']} "
            f"id=file:segment:{track['index']}"
        )
    lines.extend(diagnostics)
    return "\n".join(lines)


def _file_backed_footprints(
    ipc_error: BaseException,
    *,
    page: int,
    page_size: int,
    filter_layer: str,
    index: FileFootprintIndex | None = None,
) -> str:
    loaded = _load_file_backed_board(ipc_error, strict=True)
    if isinstance(loaded, str):
        if index is not None:
            index.clear()
        return loaded
    board_file, content, diagnostics = loaded
    try:
        refreshed = index.refresh(board_file, content) if index is not None else None
    except ValueError as exc:
        return "\n".join([f"File-backed footprint inventory unavailable: {exc}", *diagnostics])
    entries = (
        [
            (row.reference, row.as_entry())
            for row in sorted(
                refreshed.records.values(), key=lambda item: (item.reference, item.native_uuid)
            )
        ]
        if refreshed is not None
        else sorted(_parse_board_footprint_blocks(content).items())
    )
    all_footprints = [
        (reference, entry)
        for reference, entry in entries
        if _matches_file_layer_filter(str(entry.get("layer_name", "F.Cu")), filter_layer)
    ]
    footprints, total, page_count = _paginate(all_footprints, page=page, page_size=page_size)
    if total == 0:
        message = (
            "No footprints match the supplied layer filter in the file-backed fallback."
            if filter_layer
            else "No footprints are present in the file-backed fallback."
        )
        return "\n".join([message, *diagnostics])
    if not footprints:
        return "\n".join(
            [
                f"Footprint page {page} is out of range for file-backed fallback. "
                f"Available pages: 1-{page_count}.",
                *diagnostics,
            ]
        )

    lines = [
        f"Footprints (file-backed fallback, {total} total):",
        f"- Page {page}/{page_count} | Showing {len(footprints)}",
    ]
    for reference, entry in footprints:
        x_mm = entry.get("x_mm")
        y_mm = entry.get("y_mm")
        position = (
            f"({float(x_mm):.2f}, {float(y_mm):.2f})"
            if isinstance(x_mm, int | float) and isinstance(y_mm, int | float)
            else _UNKNOWN_LABEL
        )
        identifier = entry.get("native_uuid", reference)
        lines.append(
            f"- {reference} ({entry.get('value', '')}) @ {position} mm "
            f"layer={entry.get('layer_name', 'F.Cu')} id=file:footprint:{identifier}"
        )
    lines.extend(diagnostics)
    return "\n".join(lines)


def _file_backed_vias(ipc_error: BaseException) -> str:
    loaded = _load_file_backed_board(ipc_error)
    if isinstance(loaded, str):
        return loaded
    _, content, diagnostics = loaded
    vias, total = _limit(_board_file_vias(content))
    if total == 0:
        return "\n".join(["No vias are present in the file-backed fallback.", *diagnostics])
    lines = [f"Vias (file-backed fallback, {total} total):"]
    for via in vias:
        position = cast(tuple[float, float] | None, via["position"])
        position_text = f"({position[0]:.2f}, {position[1]:.2f})" if position else _UNKNOWN_LABEL
        diameter = via["diameter_mm"]
        drill = via["drill_mm"]
        diameter_text = (
            f"{float(diameter):.3f} mm" if isinstance(diameter, int | float) else _UNKNOWN_LABEL
        )
        drill_text = f"{float(drill):.3f} mm" if isinstance(drill, int | float) else _UNKNOWN_LABEL
        layers = cast(list[str], via["layers"])
        layer_text = ",".join(layers) if layers else _UNKNOWN_LABEL
        lines.append(
            f"{via['index']}. {position_text} mm diameter={diameter_text} "
            f"drill={drill_text} net={via['net']} type={via['type']} "
            f"layers={layer_text} id=file:via:{via['index']}"
        )
    lines.extend(diagnostics)
    return "\n".join(lines)


def _file_backed_nets(ipc_error: BaseException) -> str:
    loaded = _load_file_backed_board(ipc_error)
    if isinstance(loaded, str):
        return loaded
    _, content, diagnostics = loaded
    nets = sorted(set(board_file_nets(content).values()))
    if not nets:
        return "\n".join(["No nets are present in the file-backed fallback.", *diagnostics])
    lines = [f"Nets (file-backed fallback, {len(nets)} total):"]
    lines.extend(f"- {net or '(unnamed)'}" for net in nets)
    lines.extend(diagnostics)
    return "\n".join(lines)


def _file_backed_zones(ipc_error: BaseException) -> str:
    loaded = _load_file_backed_board(ipc_error)
    if isinstance(loaded, str):
        return loaded
    _, content, diagnostics = loaded
    zones, total = _limit(_board_file_zones(content))
    if total == 0:
        return "\n".join(["No zones are present in the file-backed fallback.", *diagnostics])
    lines = [f"Zones (file-backed fallback, {total} total):"]
    for zone in zones:
        layers = cast(list[str], zone["layers"])
        layer_text = ",".join(layers) if layers else _UNKNOWN_LABEL
        lines.append(
            f"{zone['index']}. name={zone['name'] or '(unnamed)'} "
            f"net={zone['net']} layers={layer_text} id=file:zone:{zone['index']}"
        )
    lines.extend(diagnostics)
    return "\n".join(lines)


def _file_backed_layers(ipc_error: BaseException) -> str:
    loaded = _load_file_backed_board(ipc_error)
    if isinstance(loaded, str):
        return loaded
    _, content, diagnostics = loaded
    has_explicit = re.search(r"(?m)^\s*\(layers\b", content) is not None
    if not has_explicit:
        diagnostics = [
            line.replace("using file-backed .kicad_pcb parser", "using KiCad defaults")
            for line in diagnostics
        ]
    layers = _board_file_layers(content)
    if not layers:
        return "\n".join(
            ["No enabled layers were found in the file-backed fallback.", *diagnostics]
        )
    lines = [f"Enabled layers (file-backed fallback, {len(layers)} total):"]
    for layer in layers:
        prefix = f"{layer['index']}: " if layer["index"] is not None else ""
        lines.append(f"- {prefix}{layer['name']} ({layer['type']})")
    lines.extend(diagnostics)
    return "\n".join(lines)


def _reload_board_after_file_sync() -> str:
    try:
        board = get_board()
    except (KiCadConnectionError, OSError) as exc:
        logger.debug("board_reload_skipped", error=str(exc))
        return _MANUAL_BOARD_RELOAD_MESSAGE

    try:
        revert = cast(Callable[[], None], board.revert)
        revert()
        return "The PCB file was updated and KiCad was asked to reload it."
    except Exception as exc:
        logger.debug("board_reload_after_sync_failed", error=str(exc))
        return _MANUAL_BOARD_RELOAD_MESSAGE


def _footprint_size_from_assignment(assignment: str) -> tuple[float, float]:
    library, footprint = _split_footprint_assignment(assignment)
    path = _footprint_file(library, footprint)
    if not path.exists():
        raise FileNotFoundError(f"Footprint '{assignment}' was not found.")
    return _bbox_from_block(path.read_text(encoding="utf-8", errors="ignore"))


def _footprint_pad_numbers_from_assignment(assignment: str) -> list[str]:
    library, footprint = _split_footprint_assignment(assignment)
    path = _footprint_file(library, footprint)
    if not path.exists():
        raise FileNotFoundError(f"Footprint '{assignment}' was not found.")
    block = path.read_text(encoding="utf-8", errors="ignore")
    pad_numbers: list[str] = []
    for pad_block in _iter_blocks(block, "pad"):
        match = re.match(rf"\(pad\s+{STRING_PATTERN}", pad_block.lstrip())
        if match is None or not match.group(1):
            continue
        pad_numbers.append(match.group(1))
    return pad_numbers


def _inspect_component_pad_nets(
    reference: str,
    pad_numbers: list[str],
    net_map: dict[tuple[str, str], str],
) -> tuple[int, int, str | None]:
    named = 0
    unresolved = 0
    for pad_number in pad_numbers:
        if net_map.get((reference, pad_number)):
            named += 1
        else:
            unresolved += 1
    unresolved_ref = (
        f"{reference} ({unresolved}/{len(pad_numbers)} pad(s) without net names)"
        if unresolved
        else None
    )
    return named, unresolved, unresolved_ref


def _determine_pad_net_quality(total_pads: int, named_pads: int, coverage_pct: float) -> str:
    if total_pads == 0:
        return "UNKNOWN"
    if named_pads == total_pads:
        return "CLEAN"
    if coverage_pct >= 50.0:
        return "DEGRADED"
    return "POOR"


def _schematic_pad_net_summary(
    components: list[dict[str, Any]],
    net_map: dict[tuple[str, str], str],
) -> dict[str, Any]:
    total_pads = 0
    named_pads = 0
    unresolved_refs: list[str] = []
    fully_named_refs = 0
    partial_refs = 0
    for component in components:
        reference = str(component["reference"])
        pad_numbers = _footprint_pad_numbers_from_assignment(str(component["footprint"]))
        if not pad_numbers:
            continue
        c_named, c_unresolved, unresolved_ref = _inspect_component_pad_nets(
            reference, pad_numbers, net_map
        )
        total_pads += len(pad_numbers)
        named_pads += c_named
        if c_unresolved == 0:
            fully_named_refs += 1
        else:
            partial_refs += 1
        if unresolved_ref is not None:
            unresolved_refs.append(unresolved_ref)
    coverage_pct = round((named_pads / total_pads) * 100, 1) if total_pads else 100.0
    quality = _determine_pad_net_quality(total_pads, named_pads, coverage_pct)
    return {
        "total_pads": total_pads,
        "named_pads": named_pads,
        "no_net_pads": total_pads - named_pads,
        "coverage_pct": coverage_pct,
        "quality": quality,
        "fully_named_refs": fully_named_refs,
        "partial_refs": partial_refs,
        "unresolved_refs": unresolved_refs,
    }


def _transform_zone_arc(node: str, transform_point: Callable[[str], str]) -> str:
    for name, arc_start, arc_end in reversed(_direct_child_spans(node)):
        if name not in {"start", "mid", "end"}:
            raise ValueError("Unsupported arc in footprint zone polygon.")
        node = node[:arc_start] + transform_point(node[arc_start:arc_end]) + node[arc_end:]
    return node


def _transform_zone_points(points: str, transform_point: Callable[[str], str]) -> str:
    for keyword, start, end in reversed(_direct_child_spans(points)):
        node = points[start:end]
        if keyword == "xy":
            replacement = transform_point(node)
        elif keyword == "arc":
            replacement = _transform_zone_arc(node, transform_point)
        else:
            raise ValueError("Unsupported footprint zone polygon node; placement refused.")
        points = points[:start] + replacement + points[end:]
    return points


def _transform_zone_polygons(zone: str, transform_point: Callable[[str], str]) -> str:
    for name, poly_start, poly_end in reversed(_direct_child_spans(zone)):
        if name not in {"polygon", "filled_polygon"}:
            continue
        polygon = zone[poly_start:poly_end]
        span = _child_span(polygon, "pts")
        if span is None:
            raise ValueError("Missing footprint zone polygon points; placement refused.")
        pts_start, pts_end = span
        polygon = (
            polygon[:pts_start]
            + _transform_zone_points(polygon[pts_start:pts_end], transform_point)
            + polygon[pts_end:]
        )
        zone = zone[:poly_start] + polygon + zone[poly_end:]
    return zone


def _transform_footprint_zone_geometry(
    block: str,
    *,
    old_pose: tuple[float, float, float],
    new_pose: tuple[float, float, float],
) -> str:
    """Transform footprint-owned zone polygons, which use board coordinates.

    Library zone points start at the library origin; existing board zones
    already use world coordinates. Pads, graphics, and quoted metadata must
    not be transformed here.
    """
    if old_pose == new_pose:
        return block
    old_x, old_y, old_angle = old_pose
    new_x, new_y, new_angle = new_pose
    radians = math.radians(new_angle - old_angle)
    cosine, sine = math.cos(radians), math.sin(radians)
    point_pattern = re.compile(
        rf"\((xy|start|mid|end)\s+({FLOAT_PATTERN})\s+({FLOAT_PATTERN})\s*\)"
    )

    def transform_point(point: str) -> str:
        match = point_pattern.fullmatch(point)
        if match is None:
            raise ValueError("Unsupported coordinate in footprint zone polygon; placement refused.")
        x, y = float(match.group(2)) - old_x, float(match.group(3)) - old_y
        # KiCad's positive angle rotates clockwise in the mathematical XY frame.
        tx = round(new_x + x * cosine + y * sine, 6)
        ty = round(new_y - x * sine + y * cosine, 6)
        return f"({match.group(1)} {tx:.6f} {ty:.6f})"

    for keyword, start, end in reversed(_direct_child_spans(block)):
        if keyword == "zone":
            block = (
                block[:start]
                + _transform_zone_polygons(block[start:end], transform_point)
                + block[end:]
            )
    return block


def _replace_root_at(block: str, *, x_mm: float, y_mm: float, rotation: int) -> str:
    span = _child_span(block, "at")
    if span is None:
        # The old pose is not known. Never guess a zone's coordinate frame.
        if _child_span(block, "zone") is not None:
            raise ValueError("Footprint with zone has no root placement; placement refused.")
        return _inject_root_placement(block, x_mm=x_mm, y_mm=y_mm, rotation=rotation)
    start, end = span
    match = re.fullmatch(
        rf"\(at\s+({FLOAT_PATTERN})\s+({FLOAT_PATTERN})(?:\s+({FLOAT_PATTERN}))?\s*\)",
        block[start:end],
    )
    if match is None:
        raise ValueError("Unsupported footprint root placement; placement refused.")
    old_pose = (float(match.group(1)), float(match.group(2)), float(match.group(3) or 0))
    new_pose = (round(x_mm, 4), round(y_mm, 4), float(rotation))
    block = block[:start] + f"(at {x_mm:.4f} {y_mm:.4f} {rotation})" + block[end:]
    block = _rotate_footprint_child_angles(block, new_pose[2] - old_pose[2])
    return _transform_footprint_zone_geometry(block, old_pose=old_pose, new_pose=new_pose)


def _collect_occupied_boxes(
    footprints: dict[str, dict[str, Any]],
    *,
    exclude_refs: set[str] | None = None,
) -> list[dict[str, float]]:
    excluded = exclude_refs or set()
    return [
        {
            "x_mm": float(entry["x_mm"]),
            "y_mm": float(entry["y_mm"]),
            "width_mm": float(entry["width_mm"]),
            "height_mm": float(entry["height_mm"]),
        }
        for reference, entry in footprints.items()
        if reference not in excluded and entry["x_mm"] is not None and entry["y_mm"] is not None
    ]


def _editor_lock_file() -> Path | None:
    """Return the lock file pcbnew holds next to the configured board, if present.

    A KiCad editor running without the IPC API is invisible to ``_board_is_open``
    but still holds ``~<board>.kicad_pcb.lck``.
    """
    cfg = get_config()
    board = cfg.pcb_file
    if board is None and cfg.project_file is not None:
        board = cfg.project_file.with_suffix(_BOARD_SUFFIX)
    if board is None:
        return None
    lock = board.with_name(f"~{board.name}.lck")
    return lock if lock.exists() else None


def _guard_file_based_board_edit(operation: str, allow_open_board: bool) -> str | None:
    board_open = _board_is_open()
    if allow_open_board:
        return None
    if board_open:
        return (
            f"Refusing file-based {operation} while a board is open in KiCad. "
            "Close the board first. A local server also accepts allow_open_board=True, "
            "which makes KiCad reload the updated file from disk."
        )
    if (lock := _editor_lock_file()) is not None:
        return (
            f"Refusing file-based {operation} because the KiCad lock file {lock.name} exists, "
            "so an editor may have this board open. Close the board first. If KiCad is not "
            "running and the lock is left over, delete it. A local server also accepts "
            "allow_open_board=True."
        )
    return None


def _finalize_file_based_board_edit(allow_open_board: bool) -> str:
    if allow_open_board and _board_is_open():
        return _reload_board_after_file_sync()
    return _MANUAL_BOARD_RELOAD_MESSAGE


def _strategy_board_positions(
    components: list[dict[str, Any]],
    payload: AutoPlaceBySchematicInput,
    occupied_boxes: list[dict[str, float]],
) -> dict[str, tuple[float, float]]:
    sync_payload = SyncPcbFromSchematicInput(
        origin_x_mm=payload.origin_x_mm,
        origin_y_mm=payload.origin_y_mm,
        scale_x=payload.scale_x,
        scale_y=payload.scale_y,
        grid_mm=payload.grid_mm,
        allow_open_board=payload.allow_open_board,
    )
    if payload.strategy == "cluster":
        return _planned_board_positions(components, sync_payload, occupied_boxes)

    positions: dict[str, tuple[float, float]] = {}
    occupied = list(occupied_boxes)
    ordered = sorted(components, key=lambda item: str(item["reference"]))

    if payload.strategy == "linear":
        cursor_x_mm = payload.origin_x_mm
        base_y_mm = payload.origin_y_mm
        for component in ordered:
            width_mm, height_mm = _footprint_size_from_assignment(str(component["footprint"]))
            resolved_x_mm, resolved_y_mm = _find_open_position(
                cursor_x_mm,
                base_y_mm,
                width_mm,
                height_mm,
                sync_payload,
                occupied,
            )
            positions[str(component["reference"])] = (resolved_x_mm, resolved_y_mm)
            occupied.append(
                {
                    "x_mm": resolved_x_mm,
                    "y_mm": resolved_y_mm,
                    "width_mm": width_mm,
                    "height_mm": height_mm,
                }
            )
            cursor_x_mm = resolved_x_mm + width_mm + payload.grid_mm + PLACEMENT_MARGIN_MM
        return positions

    angle_step = (2 * math.pi) / max(6, len(ordered) - 1)
    for index, component in enumerate(ordered):
        width_mm, height_mm = _footprint_size_from_assignment(str(component["footprint"]))
        if index == 0:
            seed_x_mm = payload.origin_x_mm
            seed_y_mm = payload.origin_y_mm
        else:
            ring = ((index - 1) // 6) + 1
            angle = (index - 1) * angle_step
            radius_mm = ring * max(10.0, payload.grid_mm * 6)
            seed_x_mm = payload.origin_x_mm + (math.cos(angle) * radius_mm)
            seed_y_mm = payload.origin_y_mm + (math.sin(angle) * radius_mm)
        resolved_x_mm, resolved_y_mm = _find_open_position(
            seed_x_mm,
            seed_y_mm,
            width_mm,
            height_mm,
            sync_payload,
            occupied,
        )
        positions[str(component["reference"])] = (resolved_x_mm, resolved_y_mm)
        occupied.append(
            {
                "x_mm": resolved_x_mm,
                "y_mm": resolved_y_mm,
                "width_mm": width_mm,
                "height_mm": height_mm,
            }
        )
    return positions


def _placement_net_weight(net_name: str) -> float:
    normalized = net_name.upper()
    if not normalized or normalized in {"NC", "NO_CONNECT", "N/C"}:
        return 0.0
    if normalized in {"GND", "GNDA", "GNDD", "VCC", "VDD", "VSS"} or normalized.startswith(
        ("+", "-")
    ):
        return 3.0
    if normalized.endswith(("_P", "_N", "+", "-")):
        return 5.0
    return 1.0


def _placement_nets_from_footprints(
    footprints: dict[str, dict[str, Any]],
) -> list[PlacementNet]:
    refs_by_net: dict[str, set[str]] = {}
    for reference, entry in footprints.items():
        pad_nets = cast(dict[str, str], entry.get("pad_nets", {}))
        for net_name in pad_nets.values():
            if net_name:
                refs_by_net.setdefault(net_name, set()).add(reference)
    return [
        PlacementNet(
            name=net_name,
            refs=sorted(refs),
            weight=_placement_net_weight(net_name),
        )
        for net_name, refs in sorted(refs_by_net.items())
        if len(refs) >= 2 and _placement_net_weight(net_name) > 0.0
    ]


def _decoupling_rule_for_value(value: str, fallback_max_distance_mm: float) -> dict[str, object]:
    normalized = value.strip().lower().replace(" ", "")
    for key, rule in DECOUPLING_RULES.items():
        if normalized == key.lower():
            return dict(rule)
    return {"max_dist_mm": fallback_max_distance_mm, "prefer_side": "same"}


def _degrading_placement_message(
    before_score: int,
    before_failures: list[str],
    candidate_score: int,
    candidate_failures: list[str],
) -> str | None:
    """Describe a score or hard-failure regression before touching the PCB file."""
    new_failures = [item for item in candidate_failures if item not in before_failures]
    if candidate_score >= before_score and not new_failures:
        return None
    reasons = []
    if candidate_score < before_score:
        reasons.append("placement score would decrease")
    if new_failures:
        reasons.append(f"{len(new_failures)} new hard placement failure(s)")
    details = ""
    if new_failures:
        details = "\nNew hard failures (up to 5):\n- " + "\n- ".join(new_failures[:5])
    return (
        "Auto-placement candidate rejected: "
        + "; ".join(reasons)
        + f". Current board preserved. Score {before_score}/100"
        + f" -> {candidate_score}/100."
        + details
        + "\nThis rejected candidate is not proof that the board is infeasible. "
        "Review the reported constraints and adjust placement before retrying."
    )


def _footprint_placement_locked(block: str) -> bool:
    span = _child_span(block, "locked")
    if span is None:
        return False
    start, end = span
    return re.fullmatch(r"\(locked\s+no\s*\)", block[start:end]) is None


def _placement_candidate_replacements(
    footprints: dict[str, dict[str, Any]],
    result: list[PlacementComponent],
) -> dict[str, str]:
    """Build replacement blocks without rewriting fixed footprints."""
    replacements: dict[str, str] = {}
    for placed in result:
        if placed.fixed:
            continue
        entry = footprints[placed.ref]
        replacements[placed.ref] = _replace_root_at(
            str(entry["block"]),
            x_mm=placed.x,
            y_mm=placed.y,
            rotation=int(entry["rotation"]),
        )
    return replacements


def _decoupling_regressions(before: PlacementAnalysis, after: PlacementAnalysis) -> list[str]:
    """Protect measured intent-limit excess; never promote center proxies to evidence."""
    problems = []
    for key, old in before.decoupling_pad_distances.items():
        ic, caps, limit = key
        new = after.decoupling_pad_distances.get(key)
        label = f"{ic} / {', '.join(caps)}"
        if new is None or not math.isfinite(new):
            problems.append(f"{label}: measured decoupling pad-distance evidence unavailable.")
        elif new > max(old, limit) + 1e-6:
            problems.append(
                f"{label}: decoupling pad distance would increase from {old:.2f} to "
                f"{new:.2f} mm (intent limit {limit:.2f} mm)."
            )
    return problems


def _placement_preview_acceptable(
    before: PlacementAnalysis, after: PlacementAnalysis | None
) -> bool:
    return (
        after is not None
        and after.score >= before.score
        and not after.hard_failures
        and not _decoupling_regressions(before, after)
    )


def _local_placement_candidate(
    board_content: str,
    footprints: dict[str, dict[str, Any]],
    components: list[PlacementComponent],
    nets: list[PlacementNet],
    *,
    origin: tuple[float, float],
    grid_mm: float,
    before_analysis: PlacementAnalysis,
) -> tuple[str, PlacementAnalysis, dict[str, str], float] | None:
    from .validation import _placement_analysis_from_content

    for gain, move in rank_local_moves(components, nets, grid_mm):
        move.x += origin[0]
        move.y += origin[1]
        replacements = _placement_candidate_replacements(footprints, [move])
        candidate = _replace_board_blocks(board_content, replacements, [])
        analysis = _placement_analysis_from_content(candidate)
        if analysis is not None and _placement_preview_acceptable(before_analysis, analysis):
            return candidate, analysis, replacements, gain
    return None


_LOCAL_PLACEMENT_STEPS = 6


type _PlacementPreview = tuple[str, PlacementAnalysis, dict[str, str], float]


def _local_placement_batch(
    board_content: str,
    footprints: dict[str, dict[str, Any]],
    components: list[PlacementComponent],
    nets: list[PlacementNet],
    *,
    origin: tuple[float, float],
    grid_mm: float,
    before_analysis: PlacementAnalysis,
) -> tuple[_PlacementPreview, _PlacementPreview] | None:
    """Preview a bounded improving sequence against a fixed board frame."""
    if before_analysis.hard_failures:
        return None
    current = board_content
    entries = footprints
    positions = components
    current_analysis = before_analysis
    cumulative_gain = 0.0
    combined: dict[str, str] = {}
    first: _PlacementPreview | None = None
    batch: _PlacementPreview | None = None
    for _ in range(_LOCAL_PLACEMENT_STEPS):
        candidate = _local_placement_candidate(
            current,
            entries,
            positions,
            nets,
            origin=origin,
            grid_mm=grid_mm,
            before_analysis=current_analysis,
        )
        if candidate is None:
            break
        if first is None:
            first = candidate
        current, analysis, replacements, gain = candidate
        cumulative_gain += gain
        combined = {**combined, **replacements}
        batch = (current, analysis, combined, cumulative_gain)
        entries = _parse_board_footprint_blocks(current)
        positions = [
            replace(
                comp,
                x=float(entries[comp.ref]["x_mm"]) - origin[0],
                y=float(entries[comp.ref]["y_mm"]) - origin[1],
            )
            for comp in positions
        ]
        current_analysis = analysis
    return (first, batch) if first is not None and batch is not None else None


def _placement_shapes(
    footprints: dict[str, dict[str, Any]],
    components: list[PlacementComponent],
) -> tuple[dict[str, tuple[Rectangle, ...]], tuple[tuple[str, Rectangle], ...]] | None:
    shapes: dict[str, tuple[Rectangle, ...]] = {}
    obstacles: list[tuple[str, Rectangle]] = []
    for comp in components:
        block = str(footprints[comp.ref]["block"])
        slabs = courtyard_rectangles(block)
        zones = placement_rule_rectangles(block, fixed=comp.fixed)
        if slabs is None or zones is None:
            return None
        shapes[comp.ref] = (*slabs, (-comp.w / 2, -comp.h / 2, comp.w / 2, comp.h / 2))
        obstacles.extend((comp.ref, zone) for zone in zones)
    return shapes, tuple(obstacles)


def _weighted_origin_hpwl(components: list[PlacementComponent], nets: list[PlacementNet]) -> float:
    positions = {c.ref: (c.x, c.y) for c in components}
    return math.fsum(
        net.weight
        * (
            max(positions[r][0] for r in net.refs)
            - min(positions[r][0] for r in net.refs)
            + max(positions[r][1] for r in net.refs)
            - min(positions[r][1] for r in net.refs)
        )
        for net in nets
    )


def _projected_placement_preview(
    board_content: str,
    footprints: dict[str, dict[str, Any]],
    absolute: list[PlacementComponent],
    placed: list[PlacementComponent],
    gain: float,
    before_analysis: PlacementAnalysis,
) -> _PlacementPreview | None:
    from .validation import _placement_analysis_from_content

    if not math.isfinite(gain) or gain <= 1e-6:
        return None
    changed = [c for c, old in zip(placed, absolute, strict=True) if (c.x, c.y) != (old.x, old.y)]
    replacements = _placement_candidate_replacements(footprints, changed)
    candidate = _replace_board_blocks(board_content, replacements, [])
    analysis = _placement_analysis_from_content(candidate)
    if analysis is None or not _placement_preview_acceptable(before_analysis, analysis):
        return None
    return candidate, analysis, replacements, gain


def _courtyard_placement_preview(
    board_content: str,
    footprints: dict[str, dict[str, Any]],
    components: list[PlacementComponent],
    targets: list[PlacementComponent],
    nets: list[PlacementNet],
    *,
    grid_mm: float,
    before_analysis: PlacementAnalysis,
) -> _PlacementPreview | None:
    if not 2 <= len(components) <= 64 or len(components) != len(footprints):
        return None
    frame = rectangular_board_frame(board_content)
    if frame is None or sum(
        kind == "footprint" for kind, _ in iter_root_children(board_content)
    ) != len(footprints):
        return None
    refs = set(footprints)
    if sum(len(net.refs) for net in nets) > 4096 or any(
        len(net.refs) < 2
        or not set(net.refs) <= refs
        or not math.isfinite(net.weight)
        or net.weight <= 0
        for net in nets
    ):
        return None
    absolute = [
        replace(c, x=float(footprints[c.ref]["x_mm"]), y=float(footprints[c.ref]["y_mm"]))
        for c in components
    ]
    geometry = _placement_shapes(footprints, absolute)
    if geometry is None:
        return None
    shapes, obstacles = geometry
    initial_hpwl = _weighted_origin_hpwl(absolute, nets)
    repair_modes = (False, True) if before_analysis.hard_failures else (False,)
    for repair_invalid in repair_modes:
        placed = legalize_positions(
            absolute,
            targets,
            shapes,
            obstacles,
            frame,
            grid_mm=grid_mm,
            repair_invalid=repair_invalid,
        )
        if placed is None:
            return None
        gain = initial_hpwl - _weighted_origin_hpwl(placed, nets)
        preview = _projected_placement_preview(
            board_content, footprints, absolute, placed, gain, before_analysis
        )
        if preview is not None:
            return preview
    return None


def _rejected_placement_review(baseline: str, candidate: str) -> str:
    """Describe a bounded unrouted proposal without making it an apply contract."""
    frame = rectangular_board_frame(baseline)
    if frame is None or rectangular_board_frame(candidate) != frame:
        return ""
    before = _parse_board_footprint_blocks(baseline)
    after = _parse_board_footprint_blocks(candidate)
    if not 2 <= len(before) <= 64 or before.keys() != after.keys():
        return ""
    moves = []
    for ref, original in sorted(before.items()):
        new = after[ref]
        start = (original["x_mm"], original["y_mm"])
        end = (new["x_mm"], new["y_mm"])
        if start == end:
            continue
        if (
            len(ref) > 80
            or _footprint_placement_locked(str(original["block"]))
            or original["rotation"] != new["rotation"]
            or not all(isinstance(v, (float, int)) and math.isfinite(v) for v in (*start, *end))
        ):
            return ""
        moves.append({"ref": ref, "from_mm": start, "to_mm": end})
    if not moves:
        return ""
    return (
        "\n\nReview only: rejected placement; no candidate moves or copper applied. "
        "Do not apply these coordinates as an approved placement. "
        "Inspect the proposal on a disposable board copy, verify required pad "
        "connections and rerun native DRC before considering any application. "
        "Coordinates are absolute board mm for the evaluated snapshot. "
        "Recompute if the board changes.\nProposed moves (JSON):\n"
        + json.dumps(moves, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    )


def _commit_placement_candidate(
    board_file: Path,
    board_content: str,
    candidate_content: str,
    *,
    fallback_candidate: str | None = None,
    final_fallback_candidate: str | None = None,
) -> tuple[str | None, int]:
    """Apply only a candidate with verified native evidence and unchanged sources."""
    try:
        config = get_config()
        evidence = run_placement_drc_preflight(
            board_content,
            candidate_content,
            project_file=board_file.with_suffix(".kicad_pro"),
            project_root=config.project_root,
            workspace_root=config.workspace,
            run_cli=_run_cli,
            fallback_candidate=fallback_candidate,
            final_fallback_candidate=final_fallback_candidate,
        )
        index = evidence.selected_index
        choices = (candidate_content, fallback_candidate, final_fallback_candidate)
        if index not in (0, 1, 2):
            raise PlacementDrcError("Native DRC selected an unavailable fallback candidate.")
        selected = choices[index]
        if selected is None:
            raise PlacementDrcError("Native DRC selected an unavailable fallback candidate.")
    except PlacementConnectivityRegressionError as exc:
        review = (
            _rejected_placement_review(board_content, candidate_content)
            if fallback_candidate is None and final_fallback_candidate is None
            else ""
        )
        return f"Auto-placement candidate rejected: {exc} Current board preserved.{review}", 0
    except PlacementDrcError as exc:
        return f"Auto-placement candidate rejected: {exc} Current board preserved.", 0

    def commit_if_unchanged(current: str) -> str:
        if current != board_content:
            raise RuntimeError("PCB changed during auto-placement; candidate not applied.")
        evidence.verify_sources()
        return selected

    # The normal transaction validates the proposed PCB before atomic replacement.
    try:
        _transactional_board_write(commit_if_unchanged)
    except PlacementDrcError as exc:
        return f"Auto-placement candidate rejected: {exc} Current board preserved.", 0
    return None, index


def _placement_convergence(
    stats: dict[str, object], local_gain: float | None, outcome: str | None
) -> str:
    if local_gain is not None:
        return (
            f"global candidate rejected; {outcome} "
            f"(weighted footprint-origin HPWL proxy improvement {local_gain:.4f})"
        )
    iterations = stats.get("iterations_run")
    if stats.get("converged"):
        return f"converged after {iterations} iterations"
    return f"stopped after {iterations} iterations (iteration ceiling)"


def _restore_placement_origin(
    result: list[PlacementComponent],
    footprints: dict[str, dict[str, Any]],
    origin: tuple[float, float],
) -> bool:
    """Restore board coordinates and report whether positions are unchanged."""
    for placed in result:
        placed.x += origin[0]
        placed.y += origin[1]
    return all(
        abs(placed.x - float(footprints[placed.ref]["x_mm"])) < 1e-6
        and abs(placed.y - float(footprints[placed.ref]["y_mm"])) < 1e-6
        for placed in result
    )


def _finish_placement_preview(
    board_file: Path,
    board_content: str,
    preview: tuple[str, PlacementAnalysis, dict[str, str], float | None],
    alternatives: tuple[_PlacementPreview | None, _PlacementPreview | None],
    outcomes: tuple[str | None, str | None, str | None],
    stats: dict[str, object],
    before_score: int,
    net_count: int,
) -> str:
    from .validation import _format_placement_score

    candidate_content, candidate_analysis, replacements, local_gain = preview
    if candidate_content == board_content:
        return "Auto-placement skipped: candidate leaves footprint positions unchanged."

    refusal, index = _commit_placement_candidate(
        board_file,
        board_content,
        candidate_content,
        fallback_candidate=alternatives[0][0] if alternatives[0] is not None else None,
        final_fallback_candidate=alternatives[1][0] if alternatives[1] is not None else None,
    )
    if refusal is not None:
        return refusal
    if index:
        selected = alternatives[index - 1]
        if selected is None:
            raise RuntimeError("Native DRC selection does not match the placement preview.")
        candidate_content, candidate_analysis, replacements, local_gain = selected
    convergence = _placement_convergence(stats, local_gain, outcomes[index])
    candidate_analysis.score_before = before_score
    return (
        "Force-directed auto-placement completed after PCB sync: "
        f"{len(replacements)} footprint(s), {net_count} weighted net(s); {convergence}.\n\n"
        + "Native DRC preflight: no new reported findings or additional unconnected items per net. "
        "Existing findings and disabled checks remain possible.\n\n"
        + _format_placement_score(candidate_analysis)
    )


def _placement_candidate_rejection(
    before: PlacementAnalysis, after: PlacementAnalysis
) -> str | None:
    rejection = _degrading_placement_message(
        before.score,
        before.hard_failures,
        after.score,
        after.hard_failures,
    )
    decoupling = _decoupling_regressions(before, after)
    if decoupling:
        detail = "\n- ".join(decoupling[:5])
        rejection = (
            (rejection or "Auto-placement candidate rejected: Current board preserved.")
            + "\nDecoupling intent regression:\n- "
            + detail
            + "\nThis is not proof that the board is infeasible. Review measured "
            "supply-pad proximity and adjust placement before retrying."
        )
    return rejection


def _auto_place_force_directed_board_file(
    *,
    grid_mm: float = 1.0,
    max_seconds: float = 0.0,
) -> str:
    from .validation import _placement_analysis_from_content

    board_file = _get_pcb_file_for_sync()
    board_content = _normalize_board_content(
        board_file.read_text(encoding="utf-8", errors="ignore")
    )
    footprints = _parse_board_footprint_blocks(board_content)
    movable = [
        (reference, entry)
        for reference, entry in sorted(footprints.items())
        if entry["x_mm"] is not None and entry["y_mm"] is not None
    ]
    if len(movable) < 2:
        return "Auto-placement skipped: fewer than two placed footprints."

    # Score the exact board snapshot before attempting any write.
    before_analysis = _placement_analysis_from_content(board_content)
    if before_analysis is None:
        return "Auto-placement skipped: current board placement could not be evaluated."

    x_min, y_min, x_max, y_max = _board_frame_mm(board_content, footprints)
    components = [
        PlacementComponent(
            ref=reference,
            x=float(entry["x_mm"]) - x_min,
            y=float(entry["y_mm"]) - y_min,
            w=float(entry["width_mm"]),
            h=float(entry["height_mm"]),
            fixed=_footprint_placement_locked(str(entry["block"])),
        )
        for reference, entry in movable
    ]
    nets = _placement_nets_from_footprints(footprints)
    if not nets:
        return "Auto-placement skipped: no multi-footprint named nets were found."

    stats: dict[str, object] = {}
    result = force_directed_placement(
        components,
        nets,
        ForceDirectedConfig(
            iterations=300,
            k_spring=0.4,
            k_repel=80.0,
            board_w=max(1.0, x_max - x_min),
            board_h=max(1.0, y_max - y_min),
            seed=42,
            grid_mm=grid_mm,
            max_seconds=max_seconds,
        ),
        stats=stats,
    )
    if _restore_placement_origin(result, footprints, (x_min, y_min)):
        return "Auto-placement skipped: candidate leaves footprint positions unchanged."

    replacements = _placement_candidate_replacements(footprints, result)
    candidate_content = _replace_board_blocks(board_content, replacements, [])
    candidate_analysis = _placement_analysis_from_content(candidate_content)
    if candidate_analysis is None:
        return "Auto-placement candidate rejected: placement could not be evaluated."
    rejection = _placement_candidate_rejection(before_analysis, candidate_analysis)
    preview = (candidate_content, candidate_analysis, replacements, None)
    if rejection is None:
        return _finish_placement_preview(
            board_file,
            board_content,
            preview,
            (None, None),
            (None, None, None),
            stats,
            before_analysis.score,
            len(nets),
        )
    if max_seconds != 0:
        return rejection
    fallback = _local_placement_batch(
        board_content,
        footprints,
        components,
        nets,
        origin=(x_min, y_min),
        grid_mm=grid_mm,
        before_analysis=before_analysis,
    )
    geometry = _courtyard_placement_preview(
        board_content,
        footprints,
        components,
        result,
        nets,
        grid_mm=grid_mm,
        before_analysis=before_analysis,
    )
    first, batch = fallback if fallback is not None else (None, None)
    if geometry is not None and (batch is None or geometry[3] > batch[3]):
        return _finish_placement_preview(
            board_file,
            board_content,
            geometry,
            (batch, first),
            (
                "courtyard-guided placement accepted",
                "courtyard-guided candidate rejected by native DRC; "
                "bounded local grid search accepted",
                "local batch rejected by native DRC; first move accepted",
            ),
            stats,
            before_analysis.score,
            len(nets),
        )
    if batch is None:
        return rejection
    return _finish_placement_preview(
        board_file,
        board_content,
        batch,
        (first, None),
        (
            "bounded local grid search accepted",
            "local batch rejected by native DRC; first move accepted",
            None,
        ),
        stats,
        before_analysis.score,
        len(nets),
    )


_KEEPOUT_POLYGON_SIDES = 36


def _mounting_hole_keepout_zone(
    radius_mm: float, allow_pours: bool, *, x_mm: float, y_mm: float
) -> list[str]:
    """Footprint rule area on F.Cu and B.Cu covering a circle of ``radius_mm``.

    Board-file zone points are absolute, unlike the footprint's local pad and
    courtyard coordinates. The circumscribed polygon covers the full courtyard.
    Tracks, vias, pads and other footprints are not allowed; copper pours as chosen.
    """
    sides = _KEEPOUT_POLYGON_SIDES
    outer = radius_mm / math.cos(math.pi / sides)
    points = " ".join(
        f"(xy {x_mm + outer * math.cos(2 * math.pi * i / sides):.4f} "
        f"{y_mm + outer * math.sin(2 * math.pi * i / sides):.4f})"
        for i in range(sides)
    )
    pours = "allowed" if allow_pours else "not_allowed"
    return [
        "\t(zone",
        '\t\t(layers "F.Cu" "B.Cu")',
        f'\t\t(uuid "{uuid.uuid4()}")',
        "\t\t(hatch edge 0.5)",
        "\t\t(connect_pads (clearance 0))",
        "\t\t(min_thickness 0.25)",
        "\t\t(keepout (tracks not_allowed) (vias not_allowed) (pads not_allowed) "
        f"(copperpour {pours}) (footprints not_allowed))",
        "\t\t(fill (thermal_gap 0.5) (thermal_bridge_width 0.5))",
        f"\t\t(polygon (pts {points}))",
        "\t)",
    ]


def _mounting_hole_block(
    reference: str,
    x_mm: float,
    y_mm: float,
    diameter_mm: float,
    clearance_mm: float,
    *,
    keepout: bool = False,
    keepout_allow_pours: bool = True,
    hole_clearance_mm: float | None = None,
) -> str:
    outer_radius_mm = max((diameter_mm / 2) + clearance_mm, diameter_mm)
    pad_clearance = f" (clearance {hole_clearance_mm:.4f})" if hole_clearance_mm is not None else ""
    keepout_lines = (
        _mounting_hole_keepout_zone(outer_radius_mm, keepout_allow_pours, x_mm=x_mm, y_mm=y_mm)
        if keepout
        else []
    )
    # An NPTH mounting hole has no copper annulus. With a rule area, omit its
    # own copper layers so KiCad does not reject the mechanical hole as a pad
    # in that keepout. Drill geometry, mask openings and hole clearance remain
    # intact; the area still disallows every copper pad. Preserve legacy layers
    # when keepout is not requested.
    pad_layers = '"*.Mask"' if keepout else '"*.Cu" "*.Mask"'
    # Screw-head clearance is represented by the courtyard, never by enlarging the pad.
    return "\n".join(
        [
            f'(footprint "MountingHole_{diameter_mm:.2f}mm"',
            '\t(layer "F.Cu")',
            f'\t(uuid "{uuid.uuid4()}")',
            f"\t(at {x_mm:.4f} {y_mm:.4f} 0)",
            f'\t(property "Reference" {_sexpr_string(reference)}',
            "\t\t(at 0 -4.0 0)",
            '\t\t(layer "F.SilkS")',
            "\t)",
            f'\t(property "Value" "MountingHole_{diameter_mm:.2f}mm"',
            "\t\t(at 0 4.0 0)",
            '\t\t(layer "F.Fab")',
            "\t)",
            "\t(attr board_only exclude_from_pos_files exclude_from_bom)",
            (
                f"\t(fp_circle (center 0 0) (end {outer_radius_mm:.4f} 0) "
                '(stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd"))'
            ),
            (
                f"\t(fp_circle (center 0 0) (end {(diameter_mm / 2):.4f} 0) "
                '(stroke (width 0.1) (type solid)) (fill none) (layer "Cmts.User"))'
            ),
            (
                f'\t(pad "" np_thru_hole circle (at 0 0) '
                f"(size {diameter_mm:.4f} {diameter_mm:.4f}) "
                f"(drill {diameter_mm:.4f}) (layers {pad_layers}){pad_clearance})"
            ),
            *keepout_lines,
            ")",
        ]
    )


def _fiducial_block(reference: str, x_mm: float, y_mm: float, diameter_mm: float) -> str:
    courtyard_radius_mm = max((diameter_mm / 2) + 0.5, diameter_mm)
    return "\n".join(
        [
            f'(footprint "Fiducial_{diameter_mm:.2f}mm"',
            '\t(layer "F.Cu")',
            f'\t(uuid "{uuid.uuid4()}")',
            f"\t(at {x_mm:.4f} {y_mm:.4f} 0)",
            f'\t(property "Reference" {_sexpr_string(reference)}',
            "\t\t(at 0 -2.2 0)",
            '\t\t(layer "F.SilkS")',
            "\t)",
            f'\t(property "Value" "Fiducial_{diameter_mm:.2f}mm"',
            "\t\t(at 0 2.2 0)",
            '\t\t(layer "F.Fab")',
            "\t)",
            "\t(attr smd board_only exclude_from_pos_files exclude_from_bom)",
            (
                f"\t(fp_circle (center 0 0) (end {courtyard_radius_mm:.4f} 0) "
                '(stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd"))'
            ),
            (
                f'\t(pad "1" smd circle (at 0 0) (size {diameter_mm:.4f} {diameter_mm:.4f}) '
                '(layers "F.Cu" "F.Mask"))'
            ),
            ")",
        ]
    )


def _next_reference(existing_refs: set[str], prefix: str) -> str:
    index = 1
    while f"{prefix}{index}" in existing_refs:
        index += 1
    reference = f"{prefix}{index}"
    existing_refs.add(reference)
    return reference


def _rectangle_polygon(
    x_mm: float,
    y_mm: float,
    width_mm: float,
    height_mm: float,
) -> PolygonWithHoles:
    polygon = PolygonWithHoles()
    outline = PolyLine()
    left_mm = x_mm - (width_mm / 2)
    right_mm = x_mm + (width_mm / 2)
    top_mm = y_mm - (height_mm / 2)
    bottom_mm = y_mm + (height_mm / 2)
    for point_x_mm, point_y_mm in [
        (left_mm, top_mm),
        (right_mm, top_mm),
        (right_mm, bottom_mm),
        (left_mm, bottom_mm),
    ]:
        outline.append(PolyLineNode.from_point(Vector2.from_xy_mm(point_x_mm, point_y_mm)))
    outline.closed = True
    polygon.outline = outline
    return polygon


def _polygon_from_points(points_nm: list[tuple[int, int]]) -> PolygonWithHoles:
    polygon = PolygonWithHoles()
    outline = PolyLine()
    for point_x_nm, point_y_nm in points_nm:
        outline.append(PolyLineNode.from_point(Vector2.from_xy(point_x_nm, point_y_nm)))
    outline.closed = True
    polygon.outline = outline
    return polygon


def _polygon_from_mm_points(points_mm: list[tuple[float, float]]) -> PolygonWithHoles:
    polygon = PolygonWithHoles()
    outline = PolyLine()
    for point_x_mm, point_y_mm in points_mm:
        outline.append(PolyLineNode.from_point(Vector2.from_xy_mm(point_x_mm, point_y_mm)))
    outline.closed = True
    polygon.outline = outline
    return polygon


def _board_art_rect_block(
    x1_mm: float,
    y1_mm: float,
    x2_mm: float,
    y2_mm: float,
    layer: str,
) -> str:
    return (
        f"(gr_rect (start {x1_mm:.4f} {y1_mm:.4f}) (end {x2_mm:.4f} {y2_mm:.4f}) "
        "(stroke (width 0.0000) (type solid)) "
        f"(fill yes) (layer {_sexpr_string(layer)}) (uuid {_sexpr_string(str(uuid.uuid4()))}))"
    )


def _validate_bitmap_board_art_inputs(
    image_path: Path,
    width_mm: float,
    threshold: int,
    max_pixels: int,
    max_rects: int,
) -> None:
    if not image_path.is_file():
        raise FileNotFoundError(f"Bitmap source does not exist: {image_path}")
    if width_mm <= 0.0:
        raise ValueError("width_mm must be positive.")
    if not 0 <= threshold <= 255:
        raise ValueError("threshold must be between 0 and 255.")
    if max_pixels < 4:
        raise ValueError("max_pixels must be at least 4.")
    if max_rects < 1:
        raise ValueError("max_rects must be at least 1.")


class _BitmapImageLike(Protocol):
    def getpixel(self, xy: tuple[int, int]) -> object: ...


def _is_bitmap_pixel_active(raw_value: object, threshold: int, invert: bool) -> bool:
    if isinstance(raw_value, int):
        value = raw_value
    elif isinstance(raw_value, tuple):
        value = int(raw_value[0])
    else:
        value = int(cast(int, raw_value or 0))
    return value >= threshold if invert else value <= threshold


def _scan_bitmap_row(
    gray: _BitmapImageLike,
    row: int,
    *,
    width_px: int,
    pixel_w: float,
    pixel_h: float,
    x_mm: float,
    y_mm: float,
    layer: str,
    threshold: int,
    invert: bool,
) -> list[str]:
    blocks: list[str] = []
    run_start: int | None = None
    y1 = y_mm + (row * pixel_h)
    y2 = y1 + pixel_h
    for col in range(width_px + 1):
        active = False
        if col < width_px:
            active = _is_bitmap_pixel_active(gray.getpixel((col, row)), threshold, invert)
        if active and run_start is None:
            run_start = col
        elif (not active or col == width_px) and run_start is not None:
            x1 = x_mm + (run_start * pixel_w)
            x2 = x_mm + (col * pixel_w)
            blocks.append(_board_art_rect_block(x1, y1, x2, y2, layer))
            run_start = None
    return blocks


def _bitmap_board_art_blocks(
    image_path: Path,
    *,
    x_mm: float,
    y_mm: float,
    width_mm: float,
    layer: str,
    threshold: int,
    invert: bool,
    max_pixels: int,
    max_rects: int,
) -> tuple[list[str], int, int]:
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - depends on optional runtime extra
        raise RuntimeError(
            "Bitmap board-art import requires Pillow. Install the tray/dev extra or provide "
            "a runtime with the Pillow package available."
        ) from exc

    _validate_bitmap_board_art_inputs(image_path, width_mm, threshold, max_pixels, max_rects)

    with Image.open(image_path) as source:
        gray = source.convert("L")
        source_w, source_h = gray.size
        if source_w <= 0 or source_h <= 0:
            raise ValueError("Bitmap source is empty.")
        scale = min(1.0, max_pixels / max(source_w, source_h))
        target_size = (max(1, round(source_w * scale)), max(1, round(source_h * scale)))
        if target_size != gray.size:
            gray = gray.resize(target_size)
        width_px, height_px = gray.size
        pixel_w = width_mm / width_px
        pixel_h = pixel_w
        blocks: list[str] = []
        for row in range(height_px):
            row_blocks = _scan_bitmap_row(
                gray,
                row,
                width_px=width_px,
                pixel_w=pixel_w,
                pixel_h=pixel_h,
                x_mm=x_mm,
                y_mm=y_mm,
                layer=layer,
                threshold=threshold,
                invert=invert,
            )
            blocks.extend(row_blocks)
            if len(blocks) > max_rects:
                raise ValueError(
                    f"Bitmap board-art import would create more than {max_rects} shapes. "
                    "Lower max_pixels, increase threshold, or simplify the source image."
                )
    return blocks, width_px, height_px


def _append_board_blocks(content: str, blocks: list[str]) -> str:
    normalized = _normalize_board_content(content).rstrip()
    if not normalized.endswith(")"):
        raise ValueError("The active PCB file does not end with a closing parenthesis.")
    body = normalized[:-1].rstrip()
    rendered = "\n".join("\n".join("\t" + line for line in block.splitlines()) for block in blocks)
    return f"{body}\n{rendered}\n)\n"


def _replace_board_blocks(
    content: str,
    replacements: dict[str, str],
    additions: list[str],
    *,
    unique_identity: bool = False,
) -> str:
    normalized = _normalize_board_content(content)
    if replacements:
        parser = (
            _parse_unique_board_footprints if unique_identity else _parse_board_footprint_blocks
        )
        parsed = parser(normalized)
        pieces: list[str] = []
        cursor = 0
        for reference, entry in sorted(
            parsed.items(),
            key=lambda item: int(cast(int, item[1]["start"])),
        ):
            start = int(entry["start"])
            end = int(entry["end"])
            pieces.append(normalized[cursor:start])
            pieces.append(replacements.get(reference, str(entry["block"])))
            cursor = end
        pieces.append(normalized[cursor:])
        normalized = "".join(pieces)
    if additions:
        normalized = _append_board_blocks(normalized, additions)
    return normalized


def _pcb_state_path(filename: str) -> Path:
    cfg = get_config()
    if cfg.project_dir is None:
        raise ValueError("No active project is configured.")
    return project_state_file(cfg.project_dir, ".kicad-mcp", filename)


def _load_pcb_state(filename: str, default: dict[str, Any]) -> dict[str, Any]:
    path = _pcb_state_path(filename)
    if not path.exists():
        write_state_json(path, default)
        return dict(default)
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


def _save_pcb_state(filename: str, payload: dict[str, Any]) -> Path:
    return write_state_json(_pcb_state_path(filename), payload)


def _footprint_layers_from_block(block: str) -> list[str]:
    layers = set(re.findall(r'\(layer\s+"([^"]+)"\)', block))
    for match in _LAYERS_BLOCK_RE.findall(block):
        layers.update(re.findall(r'"([^"]+)"', match))
    return sorted(layers)


def _append_to_footprint_block(block: str, child_block: str) -> str:
    insert_at = block.rfind("\n)")
    if insert_at == -1:
        insert_at = block.rfind(")")
    if insert_at == -1:
        raise ValueError("Could not update the footprint block.")
    return block[:insert_at] + "\n" + child_block + block[insert_at:]


def _refresh_uuid_fields(block: str) -> str:
    uuid_map: dict[str, str] = {}

    def refresh(match: re.Match[str]) -> str:
        identity = str(uuid.uuid4())
        uuid_map[match.group()] = identity
        return identity

    updated = re.sub(r'(?<=\(uuid\s")[0-9a-fA-F-]{36}(?="\))', refresh, block)
    return remap_cloned_rule_intents(updated, uuid_map)


def _inner_layer_graphic_block(
    shape_type: str,
    layer: str,
    x1_mm: float,
    y1_mm: float,
    x2_mm: float,
    y2_mm: float,
    text: str,
    stroke_width_mm: float,
) -> str:
    layer_name = layer.replace("_", ".")
    if shape_type == "line":
        return (
            f"\t(fp_line (start {x1_mm:.4f} {y1_mm:.4f}) (end {x2_mm:.4f} {y2_mm:.4f}) "
            f'(stroke (width {stroke_width_mm:.4f}) (type solid)) (layer "{layer_name}") '
            f'(uuid "{uuid.uuid4()}"))'
        )
    if shape_type == "rect":
        return (
            f"\t(fp_rect (start {x1_mm:.4f} {y1_mm:.4f}) (end {x2_mm:.4f} {y2_mm:.4f}) "
            f"(stroke (width {stroke_width_mm:.4f}) (type solid)) (fill none) "
            f'(layer "{layer_name}") (uuid "{uuid.uuid4()}"))'
        )
    if shape_type == "text":
        rendered_text = text or "INNER"
        return (
            f'\t(fp_text user "{rendered_text}" (at {x1_mm:.4f} {y1_mm:.4f} 0) '
            f'(layer "{layer_name}") (effects (font (size 1.0000 1.0000))) '
            f'(uuid "{uuid.uuid4()}"))'
        )
    raise ValueError("shape_type must be one of: line, rect, text.")


def _split_footprint_assignment(assignment: str) -> tuple[str, str]:
    if ":" not in assignment:
        raise ValueError(
            f"Footprint assignment '{assignment}' must use the 'Library:Footprint' format."
        )
    library, footprint = assignment.split(":", 1)
    if not library or not footprint:
        raise ValueError(
            f"Footprint assignment '{assignment}' must use the 'Library:Footprint' format."
        )
    return library, footprint


def _snap_board_coord(value: float, grid_mm: float) -> float:
    snapped = round(round(value / grid_mm) * grid_mm, 4)
    return 0.0 if abs(snapped) < 1e-6 else snapped


def _replace_property_value(block: str, field_name: str, value: str) -> str:
    pattern = re.compile(rf'(\(property\s+"{re.escape(field_name)}"\s+){STRING_PATTERN}')
    return pattern.sub(lambda match: f"{match.group(1)}{_sexpr_string(value)}", block, count=1)


def _set_pad_net_name(pad_block: str, net_name: str) -> str:
    net_pattern = re.compile(rf"(\(net\s+){STRING_PATTERN}")
    if net_pattern.search(pad_block):
        return net_pattern.sub(
            lambda match: f"{match.group(1)}{_sexpr_string(net_name)}",
            pad_block,
            count=1,
        )
    insert_at = pad_block.rfind("\n)")
    if insert_at == -1:
        insert_at = pad_block.rfind(")")
    if insert_at == -1:
        return pad_block
    return pad_block[:insert_at] + f"\n\t\t(net {_sexpr_string(net_name)})" + pad_block[insert_at:]


def _assign_pad_nets(block: str, pad_nets: dict[str, str]) -> str:
    rebuilt: list[str] = []
    cursor = 0
    while cursor < len(block):
        if block.startswith("(pad", cursor):
            pad_block, length = _extract_block(block, cursor)
            if pad_block:
                pad_match = re.match(rf"\(pad\s+{STRING_PATTERN}", pad_block.lstrip())
                if pad_match and pad_match.group(1) in pad_nets:
                    pad_block = _set_pad_net_name(pad_block, pad_nets[pad_match.group(1)])
                rebuilt.append(pad_block)
                cursor += length
                continue
        rebuilt.append(block[cursor])
        cursor += 1
    return "".join(rebuilt)


_PAD_NET_RE = re.compile(rf"\(net\s+{STRING_PATTERN}\s*\)")


def _pad_net_difference(pad_block: str, pad_nets: dict[str, str]) -> tuple[str, str, str] | None:
    """Identify one schematic versus board pad-net mismatch."""
    pad_match = re.match(rf"\(pad\s+{STRING_PATTERN}", pad_block.lstrip())
    if pad_match is None or pad_match.group(1) not in pad_nets:
        return None
    name = pad_match.group(1)
    net_match = _PAD_NET_RE.search(pad_block)
    current = net_match.group(1) if net_match else ""
    wanted = pad_nets[name]
    return (name, current, wanted) if current != wanted else None


def _pad_net_differences(block: str, pad_nets: dict[str, str]) -> list[tuple[str, str, str]]:
    """Return ``(pad, board net, schematic net)`` for pads whose net differs.

    Only pads the schematic names a net for are compared; a pad the schematic
    leaves unconnected keeps whatever the board has.
    """
    differences: list[tuple[str, str, str]] = []
    cursor = 0
    while cursor < len(block):
        if block.startswith("(pad", cursor):
            pad_block, length = _extract_block(block, cursor)
            if pad_block:
                difference = _pad_net_difference(pad_block, pad_nets)
                if difference is not None:
                    differences.append(difference)
                cursor += length
                continue
        cursor += 1
    return differences


def _apply_schematic_footprint_fields(block: str, properties: dict[str, str]) -> str:
    for name, value in properties.items():
        if name in {"Reference", "Value", "Footprint"}:
            continue
        existing = re.search(rf"\(property\s+{re.escape(_sexpr_string(name))}\s+", block)
        if existing is not None:
            block = _replace_property_value(block, name, value)
            continue
        # KiCad's PCB field format stores non-visible schematic user fields
        # in footprint properties, not in the pad/net records.
        addition = (
            f"\n\t(property {_sexpr_string(name)} {_sexpr_string(value)}"
            '\n\t\t(at 0 0 0)\n\t\t(layer "F.Fab")\n\t\t(hide yes)'
            "\n\t\t(effects (font (size 1 1)))\n\t)"
        )
        first_property = re.search(r"\n\s*\(property\s+", block)
        insertion = first_property.start() if first_property else block.rfind(")")
        block = block[:insertion] + addition + block[insertion:]
    return block


def _text_keeps_upright(child: str, *, legacy_unlocked: bool) -> bool:
    unlocked = _child_span(child, "unlocked")
    if unlocked is None:
        return not legacy_unlocked
    start, end = unlocked
    match = re.fullmatch(r"\(unlocked\s+(yes|no)\s*\)", child[start:end])
    if match is None:
        raise ValueError("Unsupported footprint text upright flag; rotation refused.")
    return match.group(1) == "no"


def _reverse_text_justification(child: str) -> str:
    effects = _child_span(child, "effects")
    if effects is None:
        return child
    start, end = effects
    effect = child[start:end]
    justify = _child_span(effect, "justify")
    if justify is None:
        return child
    jstart, jend = justify
    opposite = {"left": "right", "right": "left", "top": "bottom", "bottom": "top"}
    tokens = re.sub(
        r"\b(left|right|top|bottom)\b",
        lambda match: opposite[match.group()],
        effect[jstart:jend],
    )
    return child[:start] + effect[:jstart] + tokens + effect[jend:] + child[end:]


def _rotate_footprint_child_angle(
    child: str, keyword: str, rotation: float, at: re.Pattern[str]
) -> str:
    span = _child_span(child, "at")
    if span is None:
        return child
    at_start, at_end = span
    match = at.fullmatch(child[at_start:at_end])
    if match is None or (keyword == "pad" and match.group(4)):
        raise ValueError("Unsupported footprint child placement; rotation refused.")
    legacy = match.group(4) or ""
    keep_upright = keyword != "pad" and _text_keeps_upright(child, legacy_unlocked=bool(legacy))
    angle, flipped = native_text_rotation(
        float(match.group(3) or 0) + rotation, keep_upright=keep_upright
    )
    position = f"(at {match.group(1)} {match.group(2)} {angle:g}{legacy})"
    child = child[:at_start] + position + child[at_end:]
    return _reverse_text_justification(child) if flipped else child


def _rotate_footprint_child_angles(block: str, rotation: float) -> str:
    """Pad/text local XY stays fixed; KiCad PCB child angles are absolute."""
    if rotation % 360 == 0:
        return block
    at = re.compile(
        rf"\(at\s+({FLOAT_PATTERN})\s+({FLOAT_PATTERN})(?:\s+({FLOAT_PATTERN}))?"
        r"(\s+unlocked)?\s*\)"
    )
    for keyword, start, end in reversed(_direct_child_spans(block)):
        if keyword in {"pad", "property", "fp_text"}:
            child = _rotate_footprint_child_angle(block[start:end], keyword, rotation, at)
            block = block[:start] + child + block[end:]
    return block


def _inject_root_placement(block: str, *, x_mm: float, y_mm: float, rotation: int) -> str:
    layer_match = re.search(r'\n(\s*\(layer\s+"[^"]+"\))', block)
    insertion = (
        f"\n\t(uuid {_sexpr_string(str(uuid.uuid4()))})\n\t(at {x_mm:.4f} {y_mm:.4f} {rotation})"
    )
    if layer_match:
        end = layer_match.end()
        return block[:end] + insertion + block[end:]
    line_end = block.find("\n")
    if line_end == -1:
        return block[:-1] + insertion + "\n)"
    return block[:line_end] + insertion + block[line_end:]


def _render_board_footprint_block(
    footprint_assignment: str,
    *,
    reference: str,
    value: str,
    x_mm: float,
    y_mm: float,
    rotation: int,
    pad_nets: dict[str, str],
    properties: dict[str, str] | None = None,
    dnp: bool | None = None,
) -> str:
    library, footprint = _split_footprint_assignment(footprint_assignment)
    path = _footprint_file(library, footprint)
    if not path.exists():
        raise FileNotFoundError(f"Footprint '{footprint_assignment}' was not found.")
    block = path.read_text(encoding="utf-8", errors="ignore").strip()
    block = re.sub(
        rf"\(footprint\s+{STRING_PATTERN}",
        lambda _match: f"(footprint {_sexpr_string(footprint_assignment)}",
        block,
        count=1,
    )
    block = _replace_property_value(block, "Reference", reference)
    block = _replace_property_value(block, "Value", value)
    block = _apply_schematic_footprint_fields(block, properties or {})
    if dnp is not None:
        block = _set_footprint_dnp(block, dnp)
    block = mark_library_keepout_intent(block)
    block = _assign_pad_nets(block, pad_nets)
    block = _rotate_footprint_child_angles(block, rotation)
    block = _transform_footprint_zone_geometry(
        block,
        old_pose=(0.0, 0.0, 0.0),
        new_pose=(round(x_mm, 4), round(y_mm, 4), float(rotation)),
    )
    return _inject_root_placement(block, x_mm=x_mm, y_mm=y_mm, rotation=rotation)


def _find_open_position(
    seed_x_mm: float,
    seed_y_mm: float,
    width_mm: float,
    height_mm: float,
    payload: SyncPcbFromSchematicInput,
    occupied: list[dict[str, float]],
) -> tuple[float, float]:
    margin_mm = PLACEMENT_MARGIN_MM

    def is_free(candidate_x_mm: float, candidate_y_mm: float) -> bool:
        return not any(
            _placement_boxes_overlap(
                candidate_x_mm,
                candidate_y_mm,
                width_mm,
                height_mm,
                box["x_mm"],
                box["y_mm"],
                box["width_mm"],
                box["height_mm"],
                margin_mm,
            )
            for box in occupied
        )

    snapped_seed = (
        _snap_board_coord(seed_x_mm, payload.grid_mm),
        _snap_board_coord(seed_y_mm, payload.grid_mm),
    )
    if is_free(*snapped_seed):
        return snapped_seed

    step_x_mm = max(
        payload.grid_mm,
        _snap_board_coord(width_mm + margin_mm, payload.grid_mm),
    )
    step_y_mm = max(
        payload.grid_mm,
        _snap_board_coord(height_mm + margin_mm, payload.grid_mm),
    )

    for radius in range(1, 25):
        candidates: list[tuple[int, int]] = []
        for delta_x in range(-radius, radius + 1):
            candidates.append((delta_x, -radius))
            candidates.append((delta_x, radius))
        for delta_y in range(-radius + 1, radius):
            candidates.append((-radius, delta_y))
            candidates.append((radius, delta_y))
        seen: set[tuple[int, int]] = set()
        for delta_x, delta_y in candidates:
            if (delta_x, delta_y) in seen:
                continue
            seen.add((delta_x, delta_y))
            candidate_x_mm = _snap_board_coord(seed_x_mm + (delta_x * step_x_mm), payload.grid_mm)
            candidate_y_mm = _snap_board_coord(seed_y_mm + (delta_y * step_y_mm), payload.grid_mm)
            if is_free(candidate_x_mm, candidate_y_mm):
                return candidate_x_mm, candidate_y_mm

    return snapped_seed


def _export_schematic_net_map() -> tuple[dict[tuple[str, str], str], str]:
    return _shared_export_schematic_net_map(_run_cli_variants)


def _schematic_files_for_pcb_sync() -> list[Path]:
    cfg = get_config()
    if cfg.sch_file is None or not cfg.sch_file.exists():
        raise ValueError(
            "No schematic file is configured. Call kicad_set_project() or set KICAD_MCP_SCH_FILE."
        )
    active = cfg.sch_file.resolve()
    files: list[Path] = [active]
    for _name, child_path in _iter_child_sheet_paths(active):
        if child_path.exists():
            files.append(child_path.resolve())
    seen: set[Path] = set()
    unique: list[Path] = []
    for file_path in files:
        if file_path in seen:
            continue
        seen.add(file_path)
        unique.append(file_path)
    return unique


def _placed_schematic_sync_metadata(
    sch_file: Path,
) -> tuple[dict[str, dict[str, str]], dict[str, set[bool]]]:
    """Recover saved fields and default DNP state unavailable in the schematic backend."""
    content = sch_file.read_text(encoding="utf-8")
    legacy_placeholders = _legacy_sync_placeholders(content)
    result: dict[str, dict[str, str]] = {}
    population: dict[str, set[bool]] = {}
    for tag, block in iter_root_children(content):
        if tag != "symbol":
            continue
        properties = {
            name: value
            for kind, child in iter_root_children(block)
            if kind == "property"
            for name, value in _symbol_property_values(child).items()
        }
        reference = properties.get("Reference", "")
        if reference:
            values = result.setdefault(reference, {})
            for name, value in properties.items():
                values.setdefault(name, "" if legacy_placeholders and value == "~" else value)
            population.setdefault(reference, set()).add(_sync_dnp_flag(block))
    return result, population


def _group_schematic_sync_components() -> tuple[dict[str, dict[str, Any]], list[str]]:
    grouped: dict[str, dict[str, Any]] = {}
    issues: list[str] = []
    for sch_file in _schematic_files_for_pcb_sync():
        data = parse_schematic_file(sch_file)
        placed_properties, population = _placed_schematic_sync_metadata(sch_file)
        for symbol in data["symbols"]:
            reference = str(symbol["reference"])
            component = grouped.setdefault(
                reference,
                {
                    "reference": reference,
                    "value": str(symbol["value"]),
                    "footprints": set(),
                    "properties": {},
                    "dnp_states": set(),
                    "positions": [],
                    "rotations": [],
                },
            )
            if reference not in population:
                issues.append(f"{reference} has no saved population metadata.")
                continue
            component["dnp_states"].update(population[reference])
            instance_fields = placed_properties.get(reference, {})
            component_fields = cast(dict[str, str], component["properties"])
            for name, field_value in instance_fields.items():
                component_fields.setdefault(name, field_value)
            footprint = str(symbol["footprint"]).strip()
            if footprint:
                component["footprints"].add(footprint)
            component["positions"].append((float(symbol["x"]), float(symbol["y"])))
            component["rotations"].append(int(symbol["rotation"]))
    return grouped, issues


def _collect_schematic_components() -> tuple[list[dict[str, Any]], list[str]]:
    grouped, issues = _group_schematic_sync_components()
    components: list[dict[str, Any]] = []
    for reference, component in grouped.items():
        footprints = cast(set[str], component["footprints"])
        if len(footprints) > 1:
            footprint_list = ", ".join(sorted(footprints))
            issues.append(f"{reference} has conflicting footprint assignments: {footprint_list}")
            continue
        dnp_states = cast(set[bool], component["dnp_states"])
        if len(dnp_states) != 1:
            issues.append(f"{reference} has missing or conflicting DNP flags.")
            continue
        positions = cast(list[tuple[float, float]], component["positions"])
        rotations = cast(list[int], component["rotations"])
        components.append(
            {
                "reference": reference,
                "value": str(component["value"]),
                "footprint": next(iter(footprints), ""),
                "properties": dict(component["properties"]),
                "dnp": next(iter(dnp_states)),
                "x": sum(position[0] for position in positions) / len(positions),
                "y": sum(position[1] for position in positions) / len(positions),
                "rotation": rotations[0] if rotations else 0,
            }
        )
    return components, issues


def _pcb_sync_gate_failures(*, force: bool = False) -> list[str]:
    from .validation import _evaluate_pre_sync_gate

    outcome = _evaluate_pre_sync_gate()
    if outcome.status == "PASS" or force:
        return []

    lines = ["PCB sync aborted because the schematic is not ready:"]
    lines.append(f"- {outcome.name} quality gate: {outcome.status}")
    lines.append(f"  {outcome.summary}")
    for detail in outcome.details[:12]:
        lines.append(f"  {detail}")
    lines.append(
        "Re-run `schematic_quality_gate()` and `schematic_connectivity_gate()` after fixing "
        "the schematic, or rerun with force=True to override for debugging."
    )
    return lines


def _planned_board_positions(
    components: list[dict[str, Any]],
    payload: SyncPcbFromSchematicInput,
    occupied_boxes: list[dict[str, float]] | None = None,
) -> dict[str, tuple[float, float]]:
    if not components:
        return {}
    min_x = min(float(component["x"]) for component in components)
    min_y = min(float(component["y"]) for component in components)
    positions: dict[str, tuple[float, float]] = {}
    occupied = list(occupied_boxes or [])
    for component in sorted(
        components,
        key=lambda item: (float(item["y"]), float(item["x"]), str(item["reference"])),
    ):
        seed_x_mm = payload.origin_x_mm + ((float(component["x"]) - min_x) * payload.scale_x)
        seed_y_mm = payload.origin_y_mm + ((float(component["y"]) - min_y) * payload.scale_y)
        width_mm, height_mm = _footprint_size_from_assignment(str(component["footprint"]))
        resolved_x_mm, resolved_y_mm = _find_open_position(
            seed_x_mm,
            seed_y_mm,
            width_mm,
            height_mm,
            payload,
            occupied,
        )
        positions[str(component["reference"])] = (resolved_x_mm, resolved_y_mm)
        occupied.append(
            {
                "x_mm": resolved_x_mm,
                "y_mm": resolved_y_mm,
                "width_mm": width_mm,
                "height_mm": height_mm,
            }
        )
    return positions


def _pad_radius_nm(pad: _PadLike) -> float:
    """Half the longest side of the pad's copper, on the layer where it is widest."""
    layers = getattr(getattr(pad, "padstack", None), "copper_layers", None) or ()
    spans = [max(_coord_nm(layer.size, "x"), _coord_nm(layer.size, "y")) for layer in layers]
    return max(spans, default=mm_to_nm(1.0)) / 2


def _creepage_candidate_for_pad_pair(
    right_pad: _PadLike,
    left_net: str,
    left_radius_mm: float,
    left_x_mm: float,
    left_y_mm: float,
    left_ref: str,
    left_pin: str,
    references: dict[str, str],
) -> tuple[float, str, str, str, str] | None:
    right_net = str(getattr(getattr(right_pad, "net", None), "name", "") or "")
    if not right_net or right_net == left_net:
        return None
    right_radius_mm = nm_to_mm(int(_pad_radius_nm(right_pad)))
    right_x_mm = nm_to_mm(_coord_nm(right_pad.position, "x"))
    right_y_mm = nm_to_mm(_coord_nm(right_pad.position, "y"))
    center_distance_mm = math.hypot(left_x_mm - right_x_mm, left_y_mm - right_y_mm)
    edge_distance_mm = max(0.0, center_distance_mm - left_radius_mm - right_radius_mm)
    right_ref = pad_reference(right_pad, references)
    right_pin = str(right_pad.number)
    return (
        edge_distance_mm,
        f"{left_ref}.{left_pin}",
        left_net,
        f"{right_ref}.{right_pin}",
        right_net,
    )


def _closest_named_net_pad_pair(
    pads: list[_PadLike], references: dict[str, str]
) -> tuple[float, str, str, str, str] | None:
    worst_pair: tuple[float, str, str, str, str] | None = None
    for left_index, left_pad in enumerate(pads):
        left_net = str(getattr(getattr(left_pad, "net", None), "name", "") or "")
        if not left_net:
            continue
        left_radius_mm = nm_to_mm(int(_pad_radius_nm(left_pad)))
        left_x_mm = nm_to_mm(_coord_nm(left_pad.position, "x"))
        left_y_mm = nm_to_mm(_coord_nm(left_pad.position, "y"))
        left_ref = pad_reference(left_pad, references)
        left_pin = str(left_pad.number)
        for right_pad in pads[left_index + 1 :]:
            candidate = _creepage_candidate_for_pad_pair(
                right_pad,
                left_net,
                left_radius_mm,
                left_x_mm,
                left_y_mm,
                left_ref,
                left_pin,
                references,
            )
            if candidate is not None and (worst_pair is None or candidate[0] < worst_pair[0]):
                worst_pair = candidate
    return worst_pair


def _register_impedance_and_creepage_tools(mcp: FastMCP) -> None:
    """Register impedance and creepage analysis tools."""

    @mcp.tool()
    @headless_compatible
    def pcb_get_impedance_for_trace(width_mm: float, layer_name: str) -> str:
        """Estimate trace impedance for the supplied width on the named stackup layer."""
        payload = ImpedanceForTraceInput(width_mm=width_mm, layer_name=layer_name)
        specs = _current_stackup_specs()
        trace_type, height_mm, er, copper_oz = _impedance_context_for_layer(
            specs,
            payload.layer_name,
        )
        impedance_ohm, effective_er = trace_impedance(
            payload.width_mm,
            height_mm,
            er,
            trace_type=trace_type,
            copper_oz=copper_oz,
        )
        return "\n".join(
            [
                "Trace impedance from current stackup:",
                f"- Layer: {resolve_layer_name(payload.layer_name)}",
                f"- Trace type: {trace_type}",
                f"- Width: {payload.width_mm:.4f} mm",
                f"- Reference dielectric height: {height_mm:.4f} mm",
                f"- Effective dielectric constant: {effective_er:.3f}",
                f"- Copper weight estimate: {copper_oz:.3f} oz",
                f"- Estimated impedance: {impedance_ohm:.2f} ohm",
            ]
        )

    @mcp.tool()
    @headless_compatible
    def pcb_check_creepage_clearance(
        voltage_v: float,
        pollution_degree: int = 2,
        material_group: int = 3,
    ) -> str:
        """Run a heuristic creepage clearance review against pad spacing."""
        payload = CreepageCheckInput(
            voltage_v=voltage_v,
            pollution_degree=pollution_degree,
            material_group=material_group,
        )
        if not _board_is_open():
            return (
                "Creepage review requires an active PCB opened through KiCad IPC. "
                "Open the board in KiCad and rerun this tool."
            )

        board = get_board()
        pads = cast(list[_PadLike], list(board_pads(board)))
        if len(pads) < 2:
            return "At least two pads are required to evaluate creepage clearance."

        required_mm = _required_creepage_mm(
            payload.voltage_v,
            payload.pollution_degree,
            payload.material_group,
        )
        worst_pair = _closest_named_net_pad_pair(
            pads, pad_references(pads, board_footprints(board))
        )

        if worst_pair is None:
            return "No pad pairs on different named nets were available for creepage analysis."

        actual_mm, left_name, left_net, right_name, right_net = worst_pair
        verdict = "PASS" if actual_mm >= required_mm else "WARN"
        return "\n".join(
            [
                f"Creepage clearance review ({verdict}):",
                f"- Voltage: {payload.voltage_v:.1f} V",
                f"- Pollution degree: {payload.pollution_degree}",
                f"- Material group: {payload.material_group}",
                f"- Required creepage (IEC-inspired heuristic): {required_mm:.3f} mm",
                f"- Worst pad pair: {left_name} ({left_net}) vs {right_name} ({right_net})",
                f"- Estimated edge-to-edge clearance: {actual_mm:.3f} mm",
                "- Method: center spacing minus approximate pad radius on different nets.",
            ]
        )


def _file_backed_ratsnest_report(exc: Exception) -> str:
    loaded = _load_file_backed_board(exc)
    if isinstance(loaded, str):
        return loaded
    _, content, diagnostics = loaded
    file_nets = board_file_nets(content)
    if not file_nets:
        return "\n".join(
            [
                "The file-backed board has no nets to analyze.",
                *diagnostics,
            ]
        )
    return "\n".join(
        [
            ("File-backed ratsnest extraction requires a DRC report to list open connections."),
            "Run `get_unconnected_nets()` or `run_drc()` for an actionable list.",
            *diagnostics,
        ]
    )


def _read_design_rule_text(path: Path, limit: int) -> str:
    """Read a bounded UTF-8 prefix from a regular, singly linked file."""
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    try:
        with os.fdopen(os.open(path, flags), "r", encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise ValueError("Refusing redirected or non-regular design rules file.")
            return stream.read(limit + 1)
    except (OSError, UnicodeError):
        raise ValueError("Cannot safely read selected PCB design rules.") from None


def _register_board_rules_inspection_tools(mcp: FastMCP) -> None:
    """Register the board rules inspection tools."""

    @mcp.tool()
    @headless_compatible
    def pcb_get_ratsnest() -> str:
        """Report currently unconnected board items using the latest DRC view."""
        try:
            board = get_board()
            nets = board_nets_filtered(board, netclass_filter=None)
        except (KiCadConnectionError, BoardAccessError, OSError) as exc:
            return _file_backed_ratsnest_report(exc)
        if not nets:
            return "The active board has no nets to analyze."
        return (
            "Live ratsnest extraction is not exposed by KiCad 10.x IPC. "
            "Run `get_unconnected_nets()` or `run_drc()` for an actionable list."
        )

    @mcp.tool()
    @headless_compatible
    def pcb_get_design_rules() -> str:
        """Read the active board design rules file when available."""
        cfg = get_config()
        if cfg.project_dir is None:
            return "\n".join(
                [
                    "No active project is configured.",
                    *_format_board_file_diagnostics(
                        board_file=_configured_board_file(),
                        status="unavailable: no active project",
                    ),
                ]
            )

        board_file = cfg.pcb_file
        target = board_file.with_suffix(".kicad_dru") if board_file is not None else None
        if target is not None:
            try:
                resolved = cfg.resolve_within_project(target)
            except (UnsafePathError, OSError, RuntimeError):
                raise ValueError("Refusing unsafe design rules path.") from None
            if resolved != target or not safe_export_file(target):
                raise ValueError("Refusing redirected or non-regular design rules file.")
        if target is None or not target.exists():
            return "\n".join(
                [
                    "No .kicad_dru design rules file was found for the selected PCB.",
                    *_format_board_file_diagnostics(
                        board_file=board_file,
                        status="design rules file not present",
                    ),
                ]
            )

        content = _read_design_rule_text(target, cfg.max_text_response_chars)
        if len(content) > cfg.max_text_response_chars:
            content = f"{content[: cfg.max_text_response_chars]}\n... [truncated]"
        return "\n".join(
            [
                "Design rules (file-backed):",
                _FILE_BACKED_SOURCE_LABEL,
                f"- Design rules file: {target}",
                "",
                content,
            ]
        )


def _register_board_rules_mutation_tools(mcp: FastMCP) -> None:
    """Register the board rules mutation tools."""

    @mcp.tool()
    @headless_compatible
    @serialized_metadata_write
    def pcb_set_design_rules(
        min_trace_width_mm: float = 0.15,
        min_clearance_mm: float = 0.15,
        min_via_drill_mm: float = 0.3,
        min_via_diameter_mm: float = 0.6,
        min_annular_ring_mm: float = 0.13,
        min_hole_to_hole_mm: float = 0.25,
    ) -> str:
        """Write board-level manufacturing constraints into the active .kicad_dru file."""
        from .routing_rules import (
            _load_rules_content,
            _mm,
            _rules_file_path,
            _upsert_rule,
            _write_rules_content,
        )

        payload = SetDesignRulesInput(
            min_trace_width_mm=min_trace_width_mm,
            min_clearance_mm=min_clearance_mm,
            min_via_drill_mm=min_via_drill_mm,
            min_via_diameter_mm=min_via_diameter_mm,
            min_annular_ring_mm=min_annular_ring_mm,
            min_hole_to_hole_mm=min_hole_to_hole_mm,
        )

        rule_definitions = [
            (
                "Board minimum track width",
                "A.Type == 'track'",
                [
                    f"  (constraint track_width (min {_mm(payload.min_trace_width_mm)}) "
                    f"(opt {_mm(payload.min_trace_width_mm)}))",
                ],
            ),
            (
                "Board minimum clearance",
                (
                    "A.Type == 'track' || A.Type == 'via' || A.Type == 'pad' || "
                    "B.Type == 'track' || B.Type == 'via' || B.Type == 'pad'"
                ),
                [
                    f"  (constraint clearance (min {_mm(payload.min_clearance_mm)}))",
                    f"  (constraint hole_to_hole (min {_mm(payload.min_hole_to_hole_mm)}))",
                ],
            ),
            (
                "Board minimum via geometry",
                "A.Type == 'via' || A.Type == 'micro_via' || A.Type == 'buried_via'",
                [
                    f"  (constraint via_diameter (min {_mm(payload.min_via_diameter_mm)}))",
                    f"  (constraint hole_size (min {_mm(payload.min_via_drill_mm)}))",
                    f"  (constraint annular_width (min {_mm(payload.min_annular_ring_mm)}))",
                ],
            ),
        ]

        try:
            path = _rules_file_path()
            content = _load_rules_content(path)
            for rule_name, condition, constraints in rule_definitions:
                rule_body = "\n".join(
                    [
                        f"(rule {_sexpr_string(rule_name)}",
                        f'  (condition "{condition}")',
                        *constraints,
                        ")",
                    ]
                )
                content = _upsert_rule(content, rule_name, rule_body)
            path = _write_rules_content(path, content)
        except (OSError, ValueError) as exc:
            return f"Board design rule update failed: {exc}"

        return (
            f"Board design rules written to {path}.\n"
            f"- Min trace width: {payload.min_trace_width_mm:.3f} mm\n"
            f"- Min clearance: {payload.min_clearance_mm:.3f} mm\n"
            f"- Min via drill: {payload.min_via_drill_mm:.3f} mm\n"
            f"- Min via diameter: {payload.min_via_diameter_mm:.3f} mm\n"
            f"- Min annular ring: {payload.min_annular_ring_mm:.3f} mm\n"
            f"- Min hole-to-hole: {payload.min_hole_to_hole_mm:.3f} mm"
        )


def _register_board_rules_tools(mcp: FastMCP) -> None:
    """Register ratsnest and design-rule tools."""

    _register_board_rules_inspection_tools(mcp)
    _register_board_rules_mutation_tools(mcp)


def _register_track_authoring_tools(mcp: FastMCP) -> pcb_edit_group.NativeMutation:
    """Register the track authoring tools."""

    @mcp.tool()
    @requires_kicad_running
    def pcb_add_track(
        x1_mm: float,
        y1_mm: float,
        x2_mm: float,
        y2_mm: float,
        layer: str = "F_Cu",
        width_mm: float = 0.25,
        net_name: str = "",
    ) -> str:
        """Add one caller-specified straight track segment; no path planning or DRC."""
        payload = AddTrackInput(
            x1_mm=x1_mm,
            y1_mm=y1_mm,
            x2_mm=x2_mm,
            y2_mm=y2_mm,
            layer=layer,
            width_mm=width_mm,
            net_name=net_name,
        )
        track = Track()
        track.start = Vector2.from_xy_mm(payload.x1_mm, payload.y1_mm)
        track.end = Vector2.from_xy_mm(payload.x2_mm, payload.y2_mm)
        track.layer = resolve_layer(payload.layer)
        track.width = mm_to_nm(payload.width_mm)
        if payload.net_name:
            track.net = _find_net(payload.net_name)
        execute_live_board_mutation(
            "pcb_add_track",
            lambda board: list(board.create_items([track])),
            verifier=lambda board, created: _verify_created_track(board, created, track),
        )
        if _native_live_transaction_active():
            return _staged_message("Track")
        return "Track added successfully."

    @mcp.tool()
    @requires_kicad_running
    def pcb_add_track_segment(
        x1_mm: float,
        y1_mm: float,
        x2_mm: float,
        y2_mm: float,
        layer: str = "F_Cu",
        width_mm: float = 0.25,
        net_name: str = "",
    ) -> str:
        """Add exactly one explicit straight segment; not an autorouter or path planner."""
        return str(
            pcb_add_track(
                x1_mm=x1_mm,
                y1_mm=y1_mm,
                x2_mm=x2_mm,
                y2_mm=y2_mm,
                layer=layer,
                width_mm=width_mm,
                net_name=net_name,
            )
        )

    @mcp.tool()
    @requires_kicad_running
    def pcb_route_trace(
        x1_mm: float,
        y1_mm: float,
        x2_mm: float,
        y2_mm: float,
        layer: str = "F_Cu",
        width_mm: float = 0.25,
        net_name: str = "",
    ) -> str:
        """Legacy single straight segment alias; no routing, collision avoidance, or DRC."""
        return str(
            pcb_add_track(
                x1_mm=x1_mm,
                y1_mm=y1_mm,
                x2_mm=x2_mm,
                y2_mm=y2_mm,
                layer=layer,
                width_mm=width_mm,
                net_name=net_name,
            )
        )

    @mcp.tool()
    def pcb_add_tracks_bulk(tracks: list[BulkTrackItem]) -> str:
        """Add multiple tracks in a single operation."""
        validated = [BulkTrackItem.model_validate(track) for track in tracks]
        created: list[Track] = []
        for track_input in validated:
            track = Track()
            track.start = Vector2.from_xy_mm(track_input.x1, track_input.y1)
            track.end = Vector2.from_xy_mm(track_input.x2, track_input.y2)
            track.layer = resolve_layer(track_input.layer)
            track.width = mm_to_nm(track_input.width)
            if track_input.net:
                track.net = _find_net(track_input.net)
            created.append(track)
        execute_live_board_mutation(
            "pcb_add_tracks_bulk",
            lambda board: list(board.create_items(created)),
            verifier=None,
        )
        return f"Added {len(created)} tracks."

    return pcb_add_track


def _register_standard_via_tools(mcp: FastMCP) -> pcb_edit_group.NativeMutation:
    """Register the standard via tools."""

    @mcp.tool()
    @requires_kicad_running
    def pcb_add_via(
        x_mm: float,
        y_mm: float,
        diameter_mm: float = 0.8,
        drill_mm: float = 0.4,
        net_name: str = "",
        via_type: str = "through",
        from_layer: str = "",
        to_layer: str = "",
    ) -> str:
        """Add a via."""
        payload = AddViaInput(
            x_mm=x_mm,
            y_mm=y_mm,
            diameter_mm=diameter_mm,
            drill_mm=drill_mm,
            net_name=net_name,
            via_type=via_type,
        )
        type_map: dict[str, ViaType.ValueType] = {
            "through": ViaType.VT_THROUGH,
            "blind": ViaType.VT_BLIND_BURIED,
            "micro": ViaType.VT_MICRO,
        }
        via = Via()
        via.position = Vector2.from_xy_mm(payload.x_mm, payload.y_mm)
        via.diameter = mm_to_nm(payload.diameter_mm)
        via.drill_diameter = mm_to_nm(payload.drill_mm)
        via.type = type_map[payload.via_type]
        if payload.via_type in ("blind", "micro"):
            if not from_layer or not to_layer:
                raise ValueError(
                    f"from_layer and to_layer are required when via_type='{payload.via_type}'."
                )
            _configure_layer_via(via, from_layer=from_layer, to_layer=to_layer)
        if payload.net_name:
            via.net = _find_net(payload.net_name)
        execute_live_board_mutation(
            "pcb_add_via",
            lambda board: list(board.create_items([via])),
            verifier=lambda board, created: _verify_created_via(board, created, via),
        )
        if _native_live_transaction_active():
            return _staged_message("Via")
        return "Via added successfully."

    return pcb_add_via


def _register_blind_via_tools(mcp: FastMCP) -> None:
    """Register the blind via tools."""

    @mcp.tool()
    def pcb_add_blind_via(
        x_mm: float,
        y_mm: float,
        from_layer: str,
        to_layer: str,
        drill_mm: float = 0.2,
        diameter_mm: float = 0.45,
        net_name: str = "",
    ) -> str:
        """Add a blind or buried via between the requested copper layers."""
        payload = LayerViaInput(
            x_mm=x_mm,
            y_mm=y_mm,
            from_layer=from_layer,
            to_layer=to_layer,
            drill_mm=drill_mm,
            diameter_mm=diameter_mm,
            net_name=net_name,
        )
        start_order = _copper_layer_order(payload.from_layer)
        end_order = _copper_layer_order(payload.to_layer)
        if start_order == end_order:
            raise ValueError("Blind vias require two different copper layers.")
        if {start_order, end_order} == {0, len(_COPPER_LAYER_SEQUENCE) - 1}:
            raise ValueError("Use pcb_add_via for full-stack through vias.")

        _require_enabled_layers(payload.from_layer, payload.to_layer)
        via = Via()
        via.position = Vector2.from_xy_mm(payload.x_mm, payload.y_mm)
        via.diameter = mm_to_nm(payload.diameter_mm)
        via.drill_diameter = mm_to_nm(payload.drill_mm)
        via.type = ViaType.VT_BLIND_BURIED
        _configure_layer_via(via, from_layer=payload.from_layer, to_layer=payload.to_layer)
        if payload.net_name:
            via.net = _find_net(payload.net_name)
        execute_live_board_mutation(
            "pcb_add_blind_via",
            lambda board: list(board.create_items([via])),
            verifier=None,
        )
        from_name = resolve_layer_name(payload.from_layer)
        to_name = resolve_layer_name(payload.to_layer)
        return f"Blind or buried via added successfully from {from_name} to {to_name}."


def _register_microvia_tools(mcp: FastMCP) -> None:
    """Register the microvia tools."""

    @mcp.tool()
    def pcb_add_microvia(
        x_mm: float,
        y_mm: float,
        from_layer: str,
        to_layer: str,
        drill_mm: float = 0.1,
        diameter_mm: float = 0.25,
        net_name: str = "",
    ) -> str:
        """Add a microvia between adjacent copper layers."""
        payload = LayerViaInput(
            x_mm=x_mm,
            y_mm=y_mm,
            from_layer=from_layer,
            to_layer=to_layer,
            drill_mm=drill_mm,
            diameter_mm=diameter_mm,
            net_name=net_name,
        )
        start_order = _copper_layer_order(payload.from_layer)
        end_order = _copper_layer_order(payload.to_layer)
        if start_order == end_order:
            raise ValueError("Microvias require two different copper layers.")
        if abs(start_order - end_order) != 1:
            raise ValueError("Microvias should connect adjacent copper layers.")

        _require_enabled_layers(payload.from_layer, payload.to_layer)
        via = Via()
        via.position = Vector2.from_xy_mm(payload.x_mm, payload.y_mm)
        via.diameter = mm_to_nm(payload.diameter_mm)
        via.drill_diameter = mm_to_nm(payload.drill_mm)
        via.type = ViaType.VT_MICRO
        _configure_layer_via(via, from_layer=payload.from_layer, to_layer=payload.to_layer)
        if payload.net_name:
            via.net = _find_net(payload.net_name)
        execute_live_board_mutation(
            "pcb_add_microvia",
            lambda board: list(board.create_items([via])),
            verifier=None,
        )
        from_name = resolve_layer_name(payload.from_layer)
        to_name = resolve_layer_name(payload.to_layer)
        return f"Microvia added successfully from {from_name} to {to_name}."


def _register_track_segment_tools(mcp: FastMCP) -> None:
    """Register the track segment tools."""

    @mcp.tool()
    def pcb_add_segment(
        x1_mm: float,
        y1_mm: float,
        x2_mm: float,
        y2_mm: float,
        layer: str = "Edge_Cuts",
        width_mm: float = 0.05,
    ) -> str:
        """Add a board graphic segment."""
        payload = AddSegmentInput(
            x1_mm=x1_mm,
            y1_mm=y1_mm,
            x2_mm=x2_mm,
            y2_mm=y2_mm,
            layer=layer,
            width_mm=width_mm,
        )
        segment = BoardSegment()
        segment.layer = resolve_layer(payload.layer)
        segment.start = Vector2.from_xy_mm(payload.x1_mm, payload.y1_mm)
        segment.end = Vector2.from_xy_mm(payload.x2_mm, payload.y2_mm)
        segment.attributes.stroke.width = mm_to_nm(payload.width_mm)
        execute_live_board_mutation(
            "pcb_add_segment",
            lambda board: list(board.create_items([segment])),
            verifier=None,
        )
        return "Graphic segment added successfully."


def _register_routing_authoring_tools(mcp: FastMCP) -> dict[str, pcb_edit_group.NativeMutation]:
    """Register track, via, and segment authoring tools."""

    track = _register_track_authoring_tools(mcp)
    via = _register_standard_via_tools(mcp)
    _register_blind_via_tools(mcp)
    _register_microvia_tools(mcp)
    _register_track_segment_tools(mcp)
    return {"pcb_add_track": track, "pcb_add_via": via}


def _rectangle_corner_radius_nm(rectangle: BoardRectangle) -> int:
    # kipy 0.8 does not wrap the KiCad 10 API field; it lives on the protobuf.
    return int(rectangle.proto.shape.rectangle.corner_radius.value_nm)


def _apply_board_outline_if_safe(board: Board, rectangle: BoardRectangle) -> str:
    """Create a missing outline, but avoid duplicate or destructive retries."""
    existing_edges = [
        shape for shape in board.get_shapes() if shape.layer == BoardLayer.BL_Edge_Cuts
    ]
    if existing_edges:
        if (
            len(existing_edges) == 1
            and isinstance(existing_edges[0], BoardRectangle)
            and existing_edges[0].top_left == rectangle.top_left
            and existing_edges[0].bottom_right == rectangle.bottom_right
            and _rectangle_corner_radius_nm(existing_edges[0])
            == _rectangle_corner_radius_nm(rectangle)
        ):
            return "Board outline already matches requested rectangle; no change."
        return (
            "Board outline unchanged: existing Edge.Cuts geometry must be "
            "reviewed or removed explicitly before setting another outline."
        )
    created = list(board.create_items([rectangle]))
    requested_radius = _rectangle_corner_radius_nm(rectangle)
    if requested_radius and any(
        isinstance(item, BoardRectangle) and _rectangle_corner_radius_nm(item) != requested_radius
        for item in created
    ):
        return (
            "Board outline added, but KiCad did not keep the corner radius (rounded "
            "rectangles need KiCad 10). Check the corners in KiCad."
        )
    return "Board outline added successfully."


def _register_board_barcode_tool(mcp: FastMCP) -> None:
    """Register the PCB barcode tool."""

    @mcp.tool()
    @headless_compatible
    def pcb_add_barcode(
        content: str,
        x_mm: float,
        y_mm: float,
        layer: str = "F.Fab",
        barcode_type: str = "qr",
        size_mm: float = 10.0,
        text_height_mm: float | None = None,
        hide_text: bool = True,
        allow_open_board: bool = False,
    ) -> str:
        """Add a production barcode marker to the board file using KiCad's native barcode format.

        File-based: refuses while the board is open in KiCad unless
        ``allow_open_board=True``, which makes KiCad reload the file afterwards.
        """
        if refusal := _guard_file_based_board_edit("barcode insertion", allow_open_board):
            return refusal
        normalized_type = barcode_type.casefold()
        if normalized_type not in {"qr", "datamatrix", "code128", "code39"}:
            return "barcode_type must be one of 'qr', 'datamatrix', 'code128', or 'code39'."
        text_h = text_height_mm if text_height_mm is not None else size_mm / 4
        board_block = (
            f"(barcode (at {x_mm:.4f} {y_mm:.4f} 0) "
            f'(layer "{layer}") '
            f"(size {size_mm:.4f} {size_mm:.4f}) "
            f'(text "{content}") '
            f"(text_height {text_h:.4f}) "
            f'(type "{normalized_type}") '
            f"(hide {'yes' if hide_text else 'no'})"
            f")"
        )
        _transactional_board_write(lambda current: _append_board_blocks(current, [board_block]))
        return (
            f"Barcode added at ({x_mm:.2f}, {y_mm:.2f}) mm on {layer} "
            f"with type '{normalized_type}'.\n"
            f"{_finalize_file_based_board_edit(allow_open_board)}"
        )


def _register_board_bitmap_board_art_tool(mcp: FastMCP) -> None:
    """Register the PCB bitmap board-art tool."""

    @mcp.tool()
    @headless_compatible
    def pcb_add_bitmap_board_art(
        source_image: str,
        x_mm: float,
        y_mm: float,
        width_mm: float = 20.0,
        layer: str = _FRONT_SILKSCREEN_LAYER,
        threshold: int = 128,
        invert: bool = False,
        max_pixels: int = 64,
        max_rects: int = 1500,
        allow_open_board: bool = False,
    ) -> str:
        """Import a bitmap/logo as deterministic board-art rectangles on a PCB layer.

        File-based: refuses while the board is open in KiCad unless
        ``allow_open_board=True``, which makes KiCad reload the file afterwards.
        """
        if refusal := _guard_file_based_board_edit("bitmap board-art import", allow_open_board):
            return refusal
        try:
            canonical_layer = resolve_layer_name(layer).replace("_", ".")
            image_path = Path(source_image).expanduser()
            image_path = (
                image_path.resolve()
                if image_path.is_absolute()
                else get_config().resolve_within_project(image_path)
            )
            blocks, width_px, height_px = _bitmap_board_art_blocks(
                image_path,
                x_mm=x_mm,
                y_mm=y_mm,
                width_mm=width_mm,
                layer=canonical_layer,
                threshold=threshold,
                invert=invert,
                max_pixels=max_pixels,
                max_rects=max_rects,
            )
            if not blocks:
                return (
                    "No active bitmap pixels were found for board-art import. "
                    "Adjust threshold or invert and retry."
                )
            _transactional_board_write(lambda current: _append_board_blocks(current, blocks))
        except (FileNotFoundError, RuntimeError, ValueError) as exc:
            return str(exc)
        return (
            f"Bitmap board art imported from '{image_path.name}' as {len(blocks)} shape(s) "
            f"on {canonical_layer}. Source raster: {width_px}x{height_px} px; "
            f"placed at ({x_mm:.2f}, {y_mm:.2f}) mm with width {width_mm:.2f} mm.\n"
            f"{_finalize_file_based_board_edit(allow_open_board)}"
        )


def _register_board_graphics_tools(mcp: FastMCP) -> None:
    """Register board graphics and text authoring tools."""

    @mcp.tool()
    def pcb_add_circle(
        cx_mm: float,
        cy_mm: float,
        radius_mm: float,
        layer: str = "Edge_Cuts",
        width_mm: float = 0.05,
    ) -> str:
        """Add a board graphic circle."""
        payload = AddCircleInput(
            cx_mm=cx_mm,
            cy_mm=cy_mm,
            radius_mm=radius_mm,
            layer=layer,
            width_mm=width_mm,
        )
        circle = BoardCircle()
        circle.layer = resolve_layer(payload.layer)
        circle.center = Vector2.from_xy_mm(payload.cx_mm, payload.cy_mm)
        circle.radius_point = Vector2.from_xy_mm(payload.cx_mm + payload.radius_mm, payload.cy_mm)
        circle.attributes.stroke.width = mm_to_nm(payload.width_mm)
        execute_live_board_mutation(
            "pcb_add_circle",
            lambda board: list(board.create_items([circle])),
            verifier=None,
        )
        return "Graphic circle added successfully."

    @mcp.tool()
    def pcb_add_rectangle(
        x1_mm: float,
        y1_mm: float,
        x2_mm: float,
        y2_mm: float,
        layer: str = "Edge_Cuts",
        width_mm: float = 0.05,
    ) -> str:
        """Add a board graphic rectangle."""
        payload = AddRectangleInput(
            x1_mm=x1_mm,
            y1_mm=y1_mm,
            x2_mm=x2_mm,
            y2_mm=y2_mm,
            layer=layer,
            width_mm=width_mm,
        )
        rectangle = BoardRectangle()
        rectangle.layer = resolve_layer(payload.layer)
        rectangle.top_left = Vector2.from_xy_mm(payload.x1_mm, payload.y1_mm)
        rectangle.bottom_right = Vector2.from_xy_mm(payload.x2_mm, payload.y2_mm)
        rectangle.attributes.stroke.width = mm_to_nm(payload.width_mm)
        execute_live_board_mutation(
            "pcb_add_rectangle",
            lambda board: list(board.create_items([rectangle])),
            verifier=None,
        )
        return "Graphic rectangle added successfully."

    @mcp.tool()
    def pcb_set_board_outline(
        width_mm: float,
        height_mm: float,
        origin_x_mm: float = 0.0,
        origin_y_mm: float = 0.0,
        corner_radius_mm: float = 0.0,
    ) -> str:
        """Draw a rectangular board outline on Edge.Cuts.

        ``corner_radius_mm`` rounds the four corners (KiCad 10 rounded
        rectangle); it must not exceed half the shorter side. 0 keeps sharp corners.
        """
        payload = SetBoardOutlineInput(
            width_mm=width_mm,
            height_mm=height_mm,
            origin_x_mm=origin_x_mm,
            origin_y_mm=origin_y_mm,
            corner_radius_mm=corner_radius_mm,
        )
        rectangle = BoardRectangle()
        rectangle.layer = BoardLayer.BL_Edge_Cuts
        rectangle.top_left = Vector2.from_xy_mm(payload.origin_x_mm, payload.origin_y_mm)
        rectangle.bottom_right = Vector2.from_xy_mm(
            payload.origin_x_mm + payload.width_mm,
            payload.origin_y_mm + payload.height_mm,
        )
        rectangle.attributes.stroke.width = mm_to_nm(0.05)
        if payload.corner_radius_mm:
            rectangle.proto.shape.rectangle.corner_radius.value_nm = mm_to_nm(
                payload.corner_radius_mm
            )

        return execute_live_board_mutation(
            "pcb_set_board_outline",
            lambda board: _apply_board_outline_if_safe(board, rectangle),
            verifier=None,
        )

    @mcp.tool()
    def pcb_add_text(
        text: str,
        x_mm: float,
        y_mm: float,
        layer: str = "F_SilkS",
        size_mm: float = 1.0,
        rotation_deg: float = 0.0,
        bold: bool = False,
        italic: bool = False,
    ) -> str:
        """Add board text."""
        payload = AddTextInput(
            text=text,
            x_mm=x_mm,
            y_mm=y_mm,
            layer=layer,
            size_mm=size_mm,
            rotation_deg=rotation_deg,
            bold=bold,
            italic=italic,
        )
        text_item = BoardText()
        text_item.layer = resolve_layer(payload.layer)
        text_item.position = Vector2.from_xy_mm(payload.x_mm, payload.y_mm)
        text_item.value = payload.text
        text_item.attributes.size = Vector2.from_xy_mm(payload.size_mm, payload.size_mm)
        text_item.attributes.bold = payload.bold
        text_item.attributes.italic = payload.italic
        text_item.attributes.horizontal_alignment = common_types.HA_LEFT
        text_item.attributes.vertical_alignment = common_types.VA_BOTTOM
        try:
            text_item.attributes.angle = payload.rotation_deg
        except Exception as exc:
            logger.debug("board_text_angle_not_supported", error=str(exc))
        execute_live_board_mutation(
            "pcb_add_text",
            lambda board: list(board.create_items([text_item])),
            verifier=None,
        )
        return "Board text added successfully."

    _register_board_barcode_tool(mcp)
    _register_board_bitmap_board_art_tool(mcp)


def _validated_delete_kiids(item_ids: list[str]) -> list[Any] | str:
    """Preflight full UUIDs before any destructive KiCad IPC operation."""
    from kipy.proto.common.types import KIID

    if not item_ids:
        return "No item IDs were supplied."
    kiids: list[Any] = []
    seen: set[str] = set()
    for item_id in item_ids:
        try:
            canonical = str(uuid.UUID(item_id))
        except (AttributeError, TypeError, ValueError):
            return f"Failed to delete items: full KiCad UUID required, got {item_id!r}."
        if canonical != item_id.casefold():
            return f"Failed to delete items: full KiCad UUID required, got {item_id!r}."
        if canonical in seen:
            return "Failed to delete items: duplicate item IDs were supplied."
        seen.add(canonical)
        kiid = KIID()
        kiid.value = canonical
        kiids.append(kiid)
    return kiids


def _register_board_deletion_tools(mcp: FastMCP) -> pcb_edit_group.NativeMutation:
    """Register the board deletion tools."""

    @mcp.tool()
    @requires_kicad_running
    def pcb_delete_items(item_ids: list[str]) -> str:
        """Delete items by UUID."""
        kiids = _validated_delete_kiids(item_ids)
        if isinstance(kiids, str):
            return kiids
        try:
            execute_live_board_mutation(
                "pcb_delete_items",
                lambda board: _remove_existing_items_by_id(board, tuple(kiids)),
                verifier=_verify_deleted_items,
            )
        except Exception as exc:
            return f"Failed to delete items: {exc}"
        if _native_live_transaction_active():
            return _staged_message(f"Deletion of {len(kiids)} item(s)")
        return f"Deleted {len(kiids)} item(s)."

    @mcp.tool()
    @requires_kicad_running
    def pcb_delete_object(object_id: str) -> str:
        """Delete a single PCB object by UUID through KiCad IPC."""
        return str(pcb_delete_items([object_id]))

    return pcb_delete_items


def _register_board_state_tools(mcp: FastMCP, saved_state: SavedPcbStateService) -> None:
    """Register the board state tools."""

    @mcp.tool()
    def pcb_save() -> str:
        """Save the active board."""

        return execute_live_board_mutation(
            "pcb_save",
            lambda board: saved_state.save(
                board,
                get_config=get_config,
                get_board=get_board,
                get_epoch=get_connection_epoch,
                run_cli=_run_cli,
            ),
            verifier=None,
        )

    @mcp.tool()
    def pcb_refill_zones() -> str:
        """Refill all copper zones."""
        _run_queued_ipc_mutation(
            "pcb_refill_zones",
            lambda: get_board().refill_zones(block=True, max_poll_seconds=60.0),
        )
        return "Zones refilled."

    @mcp.tool()
    def pcb_highlight_net(net_name: str) -> str:
        """Attempt to highlight a net in the GUI when supported."""
        if active_operating_mode(get_config()) is not OperatingMode.EXPERIMENTAL:
            return "Net highlighting is experimental. Enable experimental tools to try it."
        return (
            "Net highlighting is not exposed as a stable KiCad 10.x IPC operation. "
            "Use `pcb_get_nets()` to confirm "
            f"the net '{net_name}' exists and highlight it in the GUI."
        )

    @mcp.tool()
    def pcb_set_net_class(net_name: str, class_name: str) -> str:
        """Assign a net class when the runtime supports it."""
        if active_operating_mode(get_config()) is not OperatingMode.EXPERIMENTAL:
            return "Net class assignment is experimental. Enable experimental tools to try it."
        return (
            "Direct net class assignment is not exposed as a stable KiCad 10.x IPC operation. "
            f"Update the project rules for net '{net_name}' to use class '{class_name}'."
        )


_FootprintMoveResult = tuple[str, RotationAttribute, float, bool] | None


def _move_footprint_on_board(
    board: Board,
    *,
    reference: str,
    x_mm: float,
    y_mm: float,
    rotation_deg: float | None,
    transaction_active: bool,
) -> _FootprintMoveResult:
    resolved = _find_move_footprint(board, reference)
    if resolved is None:
        if transaction_active:
            raise FootprintRotationError(
                f"Footprint '{reference}' was not found on the active board."
            )
        return None
    footprint, native_id = resolved
    if footprint_pose_matches(footprint, x_mm, y_mm, rotation_deg):
        # Native GetItems exposes the committed pose, not necessarily
        # an earlier staged change. Do not invent a mutation receipt.
        if transaction_active:
            raise FootprintRotationError(
                "The committed footprint already has the requested pose, "
                "but the staged pose cannot be verified. Commit or discard "
                "the transaction before checking or requesting this move again."
            )
        attribute, degrees = get_current_footprint_rotation(footprint)
        return native_id, attribute, degrees, False

    reject_lossy_polygon_resubmission(footprint)
    footprint.position = Vector2.from_xy(mm_to_nm(x_mm), mm_to_nm(y_mm))
    if rotation_deg is None:
        attribute, degrees = get_current_footprint_rotation(footprint)
    else:
        attribute = apply_footprint_rotation(footprint, rotation_deg)
        degrees = rotation_deg
    reject_silent_loss_update_items([footprint])
    list(board.update_items([cast(BoardItem, footprint)]))
    return native_id, attribute, degrees, True


def _verify_footprint_move_result(
    board: Board, result: _FootprintMoveResult, *, x_mm: float, y_mm: float
) -> bool:
    if result is None:
        return False
    native_id, attribute, degrees, changed = result
    return changed and _verify_footprint_transform(
        board,
        result,
        native_id=native_id,
        x_mm=x_mm,
        y_mm=y_mm,
        rotation_attribute=attribute,
        rotation_deg=degrees,
    )


def _execute_footprint_move(
    reference: str, x_mm: float, y_mm: float, rotation_deg: float | None
) -> str:
    transaction_active = _native_live_transaction_active()
    result = execute_live_board_mutation(
        "pcb_move_footprint",
        partial(
            _move_footprint_on_board,
            reference=reference,
            x_mm=x_mm,
            y_mm=y_mm,
            rotation_deg=rotation_deg,
            transaction_active=transaction_active,
        ),
        verifier=(
            partial(_verify_footprint_move_result, x_mm=x_mm, y_mm=y_mm)
            if transaction_active
            else None
        ),
    )
    if result is None:
        return f"Footprint '{reference}' was not found on the active board."
    native_id, rotation_attribute, expected_rotation, changed = result

    if transaction_active:
        return _staged_message(f"Footprint move for '{reference}'")

    reloaded = _find_move_footprint(get_board(), native_id)
    if reloaded is None:
        raise FootprintRotationError(
            f"Footprint '{reference}' could not be reloaded by its native UUID."
        )
    refreshed, _ = reloaded
    actual_rotation = verify_footprint_rotation(
        refreshed,
        rotation_attribute,
        expected_rotation,
        tolerance_deg=1e-3 if changed else 0.0,
    )
    _verify_footprint_position(refreshed, x_mm, y_mm)
    if not changed:
        return (
            f"Footprint '{reference}' is already at ({x_mm}, {y_mm}) mm "
            f"with verified rotation {actual_rotation:.3f} degrees; no changes were made."
        )
    return (
        f"Moved footprint '{reference}' to ({x_mm}, {y_mm}) mm "
        f"with verified rotation {actual_rotation:.3f} degrees."
    )


def _register_footprint_placement_tools(mcp: FastMCP) -> pcb_edit_group.NativeMutation:
    """Register the footprint placement tools."""

    @mcp.tool()
    @requires_kicad_running
    def pcb_place_component(
        reference: str, x_mm: float, y_mm: float, rotation_deg: float = 0.0
    ) -> str:
        """Place an already-synced PCB component at an absolute location."""
        return str(
            pcb_move_footprint(
                reference=reference,
                x_mm=x_mm,
                y_mm=y_mm,
                rotation_deg=rotation_deg,
            )
        )

    @mcp.tool()
    @requires_kicad_running
    def pcb_move_component(
        reference: str, x_mm: float, y_mm: float, rotation_deg: float | None = None
    ) -> str:
        """Move a component, preserving its angle unless rotation_deg is explicitly provided."""
        return str(
            pcb_move_footprint(
                reference=reference,
                x_mm=x_mm,
                y_mm=y_mm,
                rotation_deg=rotation_deg,
            )
        )

    @mcp.tool()
    @requires_kicad_running
    def pcb_move_footprint(
        reference: str, x_mm: float, y_mm: float, rotation_deg: float | None = None
    ) -> str:
        """Move by unique footprint reference or live UUID; preserve angle unless specified."""
        return _execute_footprint_move(reference, x_mm, y_mm, rotation_deg)

    return pcb_move_footprint


_FootprintSideAction = Literal["already", "flip", "restore_children", "restore_tag"]


def _footprint_side_action(
    current_layer: int, expected_layer: int, child_side: int | None
) -> _FootprintSideAction:
    if current_layer == expected_layer:
        opposite = (
            int(BoardLayer.BL_B_Cu)
            if expected_layer == int(BoardLayer.BL_F_Cu)
            else int(BoardLayer.BL_F_Cu)
        )
        return "restore_children" if child_side == opposite else "already"
    return "restore_tag" if child_side == expected_layer else "flip"


def _footprint_side_support_error(board: object, action: _FootprintSideAction) -> str | None:
    if action == "restore_tag":
        if not callable(getattr(board, "update_items", None)):
            return (
                "The footprint layer tag cannot be reconciled because the installed "
                "kicad-python SDK does not expose Board.update_items; no changes were made."
            )
        return None

    version = get_kicad().get_version()
    try:
        version_tuple = (int(version.major), int(version.minor), int(version.patch))
    except (AttributeError, TypeError, ValueError) as exc:
        raise RuntimeError(
            "Could not verify the KiCad IPC version required for native "
            "footprint flipping; no changes were made."
        ) from exc
    if version_tuple < (10, 0, 6):
        detected = getattr(
            version,
            "full_version",
            f"{version_tuple[0]}.{version_tuple[1]}.{version_tuple[2]}",
        )
        raise RuntimeError(
            "Native footprint flipping requires KiCad 10.0.6 or newer; "
            f"detected {detected}. No changes were made."
        )
    if not callable(getattr(board, "flip_items", None)):
        return (
            "Native footprint flipping is unavailable because the installed "
            "kicad-python SDK does not expose Board.flip_items; no changes were made."
        )
    return None


def _mutate_footprint_side(
    board: object, footprint: object, expected_layer: int, action: _FootprintSideAction
) -> list[object]:
    if action in {"restore_tag", "restore_children"}:
        reject_lossy_polygon_resubmission(footprint)
    if action == "restore_tag":
        return _set_footprint_layer_tag(board, footprint, expected_layer)
    return _flip_footprint_native(
        board,
        footprint,
        restore_layer=expected_layer if action == "restore_children" else None,
    )


def _footprint_side_result(reference: str, target_name: str, action: _FootprintSideAction) -> str:
    if action == "restore_children":
        return (
            f"Repaired footprint '{reference}' on {target_name}: its layer tag had changed "
            "without moving its pads and graphics. KiCad native IPC restored the correct side."
        )
    if action == "restore_tag":
        return (
            f"Reconciled footprint '{reference}' to {target_name}: its pads and graphics "
            "were already on the requested side, so only the stale layer tag was corrected."
        )
    return (
        f"Flipped footprint '{reference}' to {target_name} using KiCad native IPC; "
        "pads and footprint graphics were mirrored to the target side."
    )


def _register_footprint_layer_tools(mcp: FastMCP) -> pcb_edit_group.NativeMutation:
    """Register the footprint layer tools."""

    @mcp.tool()
    @requires_kicad_running
    def pcb_set_footprint_layer(reference: str, layer: str) -> str:
        """Flip a footprint to F.Cu or B.Cu using KiCad 10.0.6+ native IPC."""
        board = get_board()
        footprint = _find_footprint_on_board(board, reference)
        if footprint is None:
            return f"Footprint '{reference}' was not found on the active board."

        expected_layer = int(resolve_layer(layer))
        front_layer = int(BoardLayer.BL_F_Cu)
        back_layer = int(BoardLayer.BL_B_Cu)
        if expected_layer not in {front_layer, back_layer}:
            return "Only F.Cu and B.Cu are valid footprint sides; no changes were made."

        current_layer = int(footprint.layer)
        if current_layer not in {front_layer, back_layer}:
            return (
                f"Footprint '{reference}' is not currently on F.Cu or B.Cu; "
                "native side flipping was refused without changes."
            )

        before_snapshot = _footprint_flip_layer_snapshot(cast(FootprintInstance, footprint))
        action = _footprint_side_action(
            current_layer, expected_layer, _footprint_flip_child_side(before_snapshot)
        )
        target_name = "F.Cu" if expected_layer == front_layer else "B.Cu"
        if action == "already":
            return f"Footprint '{reference}' is already on {target_name}; no flip was needed."

        error = _footprint_side_support_error(board, action)
        if error is not None:
            return error

        transaction_active = _native_live_transaction_active()
        execute_live_board_mutation(
            "pcb_set_footprint_layer",
            lambda board: _mutate_footprint_side(board, footprint, expected_layer, action),
            verifier=lambda board, updated: _verify_footprint_flip(
                board,
                updated,
                reference=reference,
                expected_layer=expected_layer,
                before_snapshot=before_snapshot,
                flip_children=action != "restore_tag",
            ),
        )
        if transaction_active:
            return _staged_message(f"Footprint layer update for '{reference}'")
        return _footprint_side_result(reference, target_name, action)

    return pcb_set_footprint_layer


def _register_inner_layer_graphic_tools(mcp: FastMCP) -> None:
    """Register the inner layer graphic tools."""

    @mcp.tool()
    @headless_compatible
    def add_footprint_inner_layer_graphic(
        reference: str,
        layer: str,
        shape_type: str,
        x1_mm: float = 0.0,
        y1_mm: float = 0.0,
        x2_mm: float = 2.0,
        y2_mm: float = 2.0,
        text: str = "",
        stroke_width_mm: float = 0.15,
        allow_open_board: bool = False,
    ) -> str:
        """Inject an inner-layer graphic primitive into a footprint block.

        File-based: refuses while the board is open in KiCad unless
        ``allow_open_board=True``, which makes KiCad reload the file afterwards.
        """
        if refusal := _guard_file_based_board_edit(
            "footprint inner-layer graphic edit", allow_open_board
        ):
            return refusal
        canonical_layer = resolve_layer_name(layer)
        if not canonical_layer.startswith("In") or not canonical_layer.endswith("_Cu"):
            return "Inner-layer footprint graphics must target In1_Cu through In30_Cu."
        try:
            stackup_specs = _current_stackup_specs(prefer_project_state=True)
        except ValueError as exc:
            return str(exc)
        copper_layers = [entry for entry in stackup_specs if _is_copper_stackup_layer(entry)]
        if len(copper_layers) < 4:
            return (
                "Inner-layer footprint graphics require a board stackup with at least "
                "four copper layers."
            )
        if canonical_layer not in {layer.name.replace(".", "_") for layer in copper_layers}:
            return (
                f"Layer '{canonical_layer}' is not present in the current stackup. "
                "Update the board stackup before writing inner-layer graphics."
            )

        board_content = _normalize_board_content(
            _get_pcb_file_for_sync().read_text(encoding="utf-8")
        )
        footprints = _parse_board_footprint_blocks(board_content)
        entry = footprints.get(reference)
        if entry is None:
            return f"Footprint '{reference}' was not found in the board file."

        graphic = _inner_layer_graphic_block(
            shape_type=shape_type.casefold(),
            layer=canonical_layer,
            x1_mm=x1_mm,
            y1_mm=y1_mm,
            x2_mm=x2_mm,
            y2_mm=y2_mm,
            text=text,
            stroke_width_mm=stroke_width_mm,
        )
        updated_block = _append_to_footprint_block(str(entry["block"]), graphic)
        _transactional_board_write(
            lambda current: _replace_board_blocks(current, {reference: updated_block}, [])
        )
        return (
            f"Added {shape_type} inner-layer graphic to footprint '{reference}' "
            f"on {canonical_layer}.\n"
            f"{_finalize_file_based_board_edit(allow_open_board)}"
        )


def _register_board_mutation_tools(
    mcp: FastMCP, saved_state: SavedPcbStateService
) -> dict[str, pcb_edit_group.NativeMutation]:
    """Register board mutation and basic placement tools."""

    delete = _register_board_deletion_tools(mcp)
    _register_board_state_tools(mcp, saved_state)
    move = _register_footprint_placement_tools(mcp)
    _register_footprint_layer_tools(mcp)
    _register_inner_layer_graphic_tools(mcp)
    return {"pcb_delete_items": delete, "pcb_move_footprint": move}


def _pcb_sync_source_error(
    revisions: list[SchematicFileRevision] | None, *, hierarchical: bool
) -> str | None:
    if revisions is not None:
        try:
            _verify_erc_sheet_revisions(revisions)
        except (OSError, ValueError) as exc:
            scope = "hierarchy" if hierarchical else "schematic"
            return f"PCB sync aborted: {scope} changed ({exc})."
    return None


def _validate_pcb_sync_preconditions(
    payload: SyncPcbFromSchematicInput,
    source_revisions: list[SchematicFileRevision] | None = None,
) -> tuple[list[dict[str, Any]] | None, str | None, str, _HierarchySyncEvidence | None]:
    if refusal := _guard_file_based_board_edit("PCB sync", payload.allow_open_board):
        return None, refusal, "", None
    force_note = "Pre-sync gate was overridden by force=True." if payload.force else ""
    try:
        hierarchy = _hierarchy_sync_evidence(source_revisions)
    except (OSError, ValueError) as exc:
        return None, f"PCB sync aborted: hierarchy evidence unavailable ({exc}).", force_note, None
    if blocking_lines := _pcb_sync_gate_failures(force=payload.force):
        return None, "\n".join(blocking_lines), "", None
    revisions = hierarchy.revisions if hierarchy is not None else source_revisions
    if error := _pcb_sync_source_error(revisions, hierarchical=hierarchy is not None):
        return None, error, force_note, None
    if hierarchy is None:
        try:
            components, issues = _collect_schematic_components()
        except (OSError, ValueError) as exc:
            return None, f"PCB sync aborted: {exc}", force_note, None
    else:
        components, issues = hierarchy.components, []
    if issues:
        return (
            None,
            "PCB sync aborted:\n" + "\n".join(f"- {issue}" for issue in issues),
            force_note,
            None,
        )
    if not components:
        return None, "No schematic symbols were found to sync.", force_note, None
    missing_assignments = [
        component["reference"]
        for component in components
        if not str(component["footprint"]).strip()
    ]
    if missing_assignments:
        msg = (
            "PCB sync aborted because some schematic symbols are missing "
            "footprint assignments:\n"
            + "\n".join(f"- {reference}" for reference in missing_assignments)
        )
        return None, msg, force_note, None
    return components, None, force_note, hierarchy


def _build_sync_additions(
    components_to_add: list[dict[str, Any]],
    placements: dict[str, tuple[float, float]],
    net_map: dict[tuple[str, str], str],
) -> list[str]:
    additions: list[str] = []
    for component in components_to_add:
        reference = str(component["reference"])
        x_mm, y_mm = placements[reference]
        pad_nets = {pin: name for (ref, pin), name in net_map.items() if ref == reference and name}
        additions.append(
            _render_board_footprint_block(
                str(component["footprint"]),
                reference=reference,
                value=str(component["value"]),
                x_mm=x_mm,
                y_mm=y_mm,
                rotation=int(component["rotation"]),
                pad_nets=pad_nets,
                properties=cast(dict[str, str], component["properties"]),
                dnp=component.get("dnp"),
            )
        )
    return additions


def _with_board_net_spelling(
    net_map: dict[tuple[str, str], str], board_content: str
) -> dict[tuple[str, str], str]:
    """Use the board's own spelling for nets it already has.

    KiCad saves a "/" inside a label as ``{slash}`` but exports the netlist with a
    plain "/", so the same net would look renamed and be written back wrongly.
    """
    on_board = {
        _unescape_sexpr_string(match.group(1))
        for match in re.finditer(rf"\(net\s+(?:\d+\s+)?{STRING_PATTERN}\s*\)", board_content)
    }
    escaped: dict[str, set[str]] = {}
    for name in on_board:
        if "{slash}" in name:
            escaped.setdefault(name.replace("{slash}", "/"), set()).add(name)

    def spelled(name: str) -> str:
        candidates = escaped.get(name, set())
        return next(iter(candidates)) if name not in on_board and len(candidates) == 1 else name

    return {pad: spelled(name) for pad, name in net_map.items()}


def _build_sync_pad_net_updates(
    existing: dict[str, dict[str, Any]],
    replaced: set[str],
    net_map: dict[tuple[str, str], str],
) -> tuple[dict[str, str], list[str]]:
    """Return rewritten blocks for existing footprints with stale pad nets, and a change list.

    Only the ``(net ...)`` of the changed pads is rewritten: position, rotation,
    fields and graphics stay as they are on the board.
    """
    updates: dict[str, str] = {}
    changes: list[str] = []
    for reference, entry in sorted(existing.items()):
        if reference in replaced:
            continue
        pad_nets = {pin: name for (ref, pin), name in net_map.items() if ref == reference and name}
        if not pad_nets:
            continue
        block = str(entry["block"])
        differences = _pad_net_differences(block, pad_nets)
        if not differences:
            continue
        updates[reference] = _assign_pad_nets(
            block, {pad: wanted for pad, _current, wanted in differences}
        )
        changes.extend(
            f"{reference}.{pad}: {current or '<no net>'} -> {wanted}"
            for pad, current, wanted in differences
        )
    return updates, changes


def _footprint_value(block: str) -> str | None:
    match = re.search(rf'\(property\s+"Value"\s+{STRING_PATTERN}', block)
    return _unescape_sexpr_string(match.group(1)) if match else None


def _apply_sync_value_updates(
    components: list[dict[str, Any]],
    existing: dict[str, dict[str, Any]],
    replaced: set[str],
    updates: dict[str, str],
) -> list[str]:
    """Carry changed values to placed footprints, as KiCad's own update does.

    Only the text of the Value field is rewritten. A footprint in the old
    ``fp_text`` format has no such field and is left alone.
    """
    changes: list[str] = []
    for component in components:
        reference = str(component["reference"])
        if reference not in existing or reference in replaced:
            continue
        block = updates.get(reference, str(existing[reference]["block"]))
        current = _footprint_value(block)
        wanted = str(component["value"])
        if current is None or current == wanted:
            continue
        updates[reference] = _replace_property_value(block, "Value", wanted)
        changes.append(f"{reference}: {current} -> {wanted}")
    return changes


def _apply_sync_population_updates(
    components: list[dict[str, Any]],
    existing: dict[str, dict[str, Any]],
    replaced: set[str],
    updates: dict[str, str],
) -> list[str]:
    """Compose DNP changes with opt-in pad updates without replacing placed footprints."""
    changes: list[str] = []
    for component in components:
        reference = str(component["reference"])
        if reference not in existing or reference in replaced:
            continue
        block = updates.get(reference, str(existing[reference]["block"]))
        desired = component.get("dnp")
        if desired is None:
            continue
        updated = _set_footprint_dnp(block, desired)
        if updated != block:
            updates[reference] = updated
            changes.append(f"{reference}: {'DNP' if desired else 'Populate'}")
    return changes


def _build_sync_replacements(
    mismatched_references: list[str],
    components_by_reference: dict[str, dict[str, Any]],
    existing: dict[str, dict[str, Any]],
    net_map: dict[tuple[str, str], str],
    payload: SyncPcbFromSchematicInput,
) -> dict[str, str]:
    replacements: dict[str, str] = {}
    for reference in mismatched_references:
        component = components_by_reference[reference]
        existing_entry = existing[reference]
        x_mm = (
            float(existing_entry["x_mm"])
            if existing_entry["x_mm"] is not None
            else payload.origin_x_mm
        )
        y_mm = (
            float(existing_entry["y_mm"])
            if existing_entry["y_mm"] is not None
            else payload.origin_y_mm
        )
        pad_nets = {pin: name for (ref, pin), name in net_map.items() if ref == reference and name}
        replacements[reference] = _render_board_footprint_block(
            str(component["footprint"]),
            reference=reference,
            value=str(component["value"]),
            x_mm=x_mm,
            y_mm=y_mm,
            rotation=int(existing_entry["rotation"]),
            pad_nets=pad_nets,
            properties=cast(dict[str, str], component["properties"]),
            dnp=component.get("dnp"),
        )
    return replacements


def _append_sync_pad_net_changes(
    lines: list[str], changes: list[str] | None, update_pad_nets: bool
) -> None:
    """Explain stale pad nets and the explicit opt-in reconciliation path."""
    if not changes:
        return
    verb = "updated" if update_pad_nets else "out of date"
    lines.append(f"Pad nets {verb} on existing footprints: {len(changes)}")
    lines.extend(f"- {change}" for change in changes[:20])
    if len(changes) > 20:
        lines.append(f"... and {len(changes) - 20} more")
    if not update_pad_nets:
        lines.append("Rerun with update_pad_nets=True to update those pad nets in place.")


def _format_pcb_sync_report(
    *,
    components: list[dict[str, Any]],
    existing: dict[str, dict[str, Any]],
    additions: list[str],
    replacements: dict[str, str],
    pad_summary: dict[str, Any],
    mismatches: list[str],
    payload: SyncPcbFromSchematicInput,
    notes: tuple[str, ...],
    pad_net_changes: list[str] | None = None,
    value_changes: list[str] | None = None,
    population_changes: list[str] | None = None,
    variant_changes: list[str] | None = None,
) -> str:
    lines = [
        f"Schematic components considered: {len(components)}",
        f"Existing PCB footprints kept: {len(existing) - len(replacements)}",
        f"New footprints added: {len(additions)}",
        f"Mismatched footprints replaced: {len(replacements)}",
        f"Total pads considered: {pad_summary['total_pads']}",
        f"Pads with named nets: {pad_summary['named_pads']}",
        f"Pads left as <no net>: {pad_summary['no_net_pads']}",
        f"Transfer quality: {pad_summary['quality']} ({pad_summary['coverage_pct']}% pad coverage)",
        f"Fully net-mapped refs: {pad_summary['fully_named_refs']}",
        f"Partially net-mapped refs: {pad_summary['partial_refs']}",
    ]
    unresolved_refs = cast(list[str], pad_summary["unresolved_refs"])
    lines.append(
        "Refs with unresolved pad nets: "
        + (", ".join(unresolved_refs[:12]) if unresolved_refs else _NONE_LABEL)
    )
    if len(unresolved_refs) > 12:
        lines.append(f"... and {len(unresolved_refs) - 12} more")
    if mismatches:
        lines.append("Existing footprint mismatches:")
        lines.extend(f"- {mismatch}" for mismatch in mismatches[:20])
        if len(mismatches) > 20:
            lines.append(f"... and {len(mismatches) - 20} more")
        if not payload.replace_mismatched:
            lines.append("Rerun with replace_mismatched=True to replace those footprints in place.")
    _append_sync_pad_net_changes(lines, pad_net_changes, payload.update_pad_nets)
    if value_changes:
        lines.append(f"Values updated on existing footprints: {len(value_changes)}")
        lines.extend(f"- {change}" for change in value_changes[:20])
        if len(value_changes) > 20:
            lines.append(f"... and {len(value_changes) - 20} more")
    if population_changes:
        lines.append(f"Default DNP state updated on existing footprints: {len(population_changes)}")
        lines.extend(f"- {change}" for change in population_changes[:20])
    if variant_changes:
        lines.append(f"Native variant DNP overrides updated: {len(variant_changes)}")
        lines.extend(f"- {ref}" for ref in variant_changes[:20])
    lines.extend(note for note in notes if note)
    return "\n".join(lines)


def _pcb_sync_mismatched_assignments(
    components: list[dict[str, Any]],
    existing: dict[str, dict[str, Any]],
) -> tuple[list[str], list[str]]:
    expected_names = {
        str(component["reference"]): str(component["footprint"]) for component in components
    }
    mismatched_references = [
        reference
        for reference, entry in existing.items()
        if reference in expected_names and entry["name"] != expected_names[reference]
    ]
    mismatches = [
        (
            f"{reference}: board has {existing[reference]['name']}, "
            f"schematic expects {expected_names[reference]}"
        )
        for reference in mismatched_references
    ]
    return mismatched_references, mismatches


def _pcb_sync_additions_for_board(
    components: list[dict[str, Any]],
    existing: dict[str, dict[str, Any]],
    payload: SyncPcbFromSchematicInput,
    net_map: dict[tuple[str, str], str],
) -> list[str]:
    occupied_boxes = [
        {
            "x_mm": float(entry["x_mm"]),
            "y_mm": float(entry["y_mm"]),
            "width_mm": float(entry["width_mm"]),
            "height_mm": float(entry["height_mm"]),
        }
        for entry in existing.values()
        if entry["x_mm"] is not None and entry["y_mm"] is not None
    ]
    components_to_add = [
        component for component in components if str(component["reference"]) not in existing
    ]
    placements = _planned_board_positions(components_to_add, payload, occupied_boxes)
    return _build_sync_additions(components_to_add, placements, net_map)


def _pcb_sync_net_data(
    components: list[dict[str, Any]],
    payload: SyncPcbFromSchematicInput,
    hierarchy: _HierarchySyncEvidence | None = None,
) -> tuple[dict[tuple[str, str], str], str, dict[str, Any]]:
    net_map: dict[tuple[str, str], str] = {}
    net_note = ""
    if payload.use_net_names:
        if hierarchy is None:
            net_map, net_note = _export_schematic_net_map()
        else:
            net_map = hierarchy.nets
    return net_map, net_note, _schematic_pad_net_summary(components, net_map)


def _pcb_sync_replacements(
    components: list[dict[str, Any]],
    mismatched_references: list[str],
    existing: dict[str, dict[str, Any]],
    net_map: dict[tuple[str, str], str],
    payload: SyncPcbFromSchematicInput,
) -> dict[str, str]:
    if not payload.replace_mismatched:
        return {}
    by_reference = {str(component["reference"]): component for component in components}
    return _build_sync_replacements(mismatched_references, by_reference, existing, net_map, payload)


def _apply_pcb_sync_changes(
    payload: SyncPcbFromSchematicInput,
    additions: list[str],
    replacements: dict[str, str],
    pad_net_updates: dict[str, str] | None = None,
    *,
    expected_content: str | None = None,
    source_revisions: list[SchematicFileRevision] | None = None,
) -> tuple[str, str]:
    pad_net_updates = pad_net_updates or {}
    if not (additions or replacements or pad_net_updates):
        return "", ""
    blocks = {**pad_net_updates, **replacements}

    def apply(current: str) -> str:
        if source_revisions is not None:
            _verify_erc_sheet_revisions(source_revisions)
        if expected_content is not None and current != expected_content:
            raise ValueError("PCB changed after synchronization planning; retry.")
        if expected_content is not None:
            return _replace_board_blocks(current, blocks, additions, unique_identity=True)
        return _replace_board_blocks(current, blocks, additions)

    _transactional_board_write(apply)
    # Updating pad nets alone must not move footprints that are already placed.
    auto_place_note = (
        _auto_place_force_directed_board_file(grid_mm=1.0)
        if payload.auto_place and (additions or replacements)
        else ""
    )
    reload_note = (
        _reload_board_after_file_sync()
        if payload.allow_open_board
        else _MANUAL_BOARD_RELOAD_MESSAGE
    )
    return auto_place_note, reload_note


def _sync_existing_footprints(
    content: str, components: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    entries = _parse_unique_board_footprints(content)
    required = {str(component["reference"]) for component in components}
    conflicts = sorted(ref for ref in required & entries.keys() if entries[ref]["board_only"])
    if conflicts:
        raise ValueError(
            "Board-only footprints collide with schematic references: " + ", ".join(conflicts[:20])
        )
    return entries


def _sync_pcb_from_saved_sources(
    payload: SyncPcbFromSchematicInput,
    components: list[dict[str, Any]],
    source_revisions: list[SchematicFileRevision],
    hierarchy: _HierarchySyncEvidence | None,
    force_note: str,
) -> str:
    """Plan and apply a synchronization against the checked source snapshots."""
    try:
        board_file = _get_pcb_file_for_sync()
        board_content = _normalize_board_content(board_file.read_text(encoding="utf-8"))
        existing = _sync_existing_footprints(board_content, components)
        variant_updates = plan_native_dnp_updates(source_revisions, components, existing)
    except (OSError, ValueError) as exc:
        return f"PCB sync aborted: {exc}"
    mismatched_references, mismatches = _pcb_sync_mismatched_assignments(components, existing)
    net_map, net_note, pad_summary = _pcb_sync_net_data(components, payload, hierarchy)
    net_map = _with_board_net_spelling(net_map, board_content)
    additions = _pcb_sync_additions_for_board(components, existing, payload, net_map)
    replacements = _pcb_sync_replacements(
        components, mismatched_references, existing, net_map, payload
    )

    pad_net_updates, pad_net_changes = _build_sync_pad_net_updates(
        existing, set(replacements), net_map
    )

    updates = pad_net_updates if payload.update_pad_nets else {}
    value_changes = _apply_sync_value_updates(components, existing, set(replacements), updates)
    population_changes = _apply_sync_population_updates(
        components, existing, set(replacements), updates
    )

    for ref, wanted in variant_updates.items():
        updates[ref] = apply_native_dnp_updates(
            updates.get(ref, str(existing[ref]["block"])), wanted
        )
    if error := _pcb_sync_source_error(source_revisions, hierarchical=hierarchy is not None):
        return error
    if not (
        additions
        or mismatches
        or pad_net_changes
        or value_changes
        or population_changes
        or variant_updates
    ):
        return "The PCB already contains all schematic footprint assignments."
    auto_place_note, reload_note = _apply_pcb_sync_changes(
        payload,
        additions,
        replacements,
        updates,
        expected_content=board_content,
        source_revisions=source_revisions,
    )

    return _format_pcb_sync_report(
        components=components,
        existing=existing,
        additions=additions,
        replacements=replacements,
        pad_summary=pad_summary,
        mismatches=mismatches,
        payload=payload,
        notes=(net_note, force_note, auto_place_note, reload_note),
        pad_net_changes=pad_net_changes,
        value_changes=value_changes,
        population_changes=population_changes,
        variant_changes=list(variant_updates),
    )


def _register_schematic_sync_tools(mcp: FastMCP) -> None:
    """Register schematic-to-PCB synchronization tools."""

    @mcp.tool()
    @headless_compatible
    def pcb_sync_from_schematic(
        origin_x_mm: float = 20.0,
        origin_y_mm: float = 20.0,
        scale_x: float = 1.0,
        scale_y: float = 1.0,
        grid_mm: float = 2.54,
        allow_open_board: bool = False,
        use_net_names: bool = True,
        replace_mismatched: bool = False,
        force: bool = False,
        auto_place: bool = True,
        update_pad_nets: bool = False,
    ) -> str:
        """Sync missing PCB footprints from schematic footprint assignments.

        This is a file-based operation intended for initial board bring-up. It adds
        missing footprint instances to the `.kicad_pcb` file using schematic
        references, values, rotations, and assigned `Library:Footprint` names.
        When `replace_mismatched=True`, existing footprints with the same
        reference but the wrong footprint name are replaced in place.
        A value changed in the schematic is written to the placed footprint; its
        position, pads and other fields stay as they are.
        Pads of existing footprints whose net differs from the schematic (for
        example after a pin swap) are reported; with `update_pad_nets=True` only
        those pads' nets are rewritten, leaving placement and fields untouched.
        """
        payload = SyncPcbFromSchematicInput(
            origin_x_mm=origin_x_mm,
            origin_y_mm=origin_y_mm,
            scale_x=scale_x,
            scale_y=scale_y,
            grid_mm=grid_mm,
            allow_open_board=allow_open_board,
            use_net_names=use_net_names,
            replace_mismatched=replace_mismatched,
            force=force,
            auto_place=auto_place,
            update_pad_nets=update_pad_nets,
        )
        try:
            active = get_config().sch_file
            source_revisions = _capture_erc_sheet_revisions(active) if active else []
        except (OSError, ValueError) as exc:
            return f"PCB sync aborted: schematic evidence unavailable ({exc})."
        components, abort_reason, force_note, hierarchy = _validate_pcb_sync_preconditions(
            payload, source_revisions
        )
        if abort_reason is not None or components is None:
            return abort_reason or ""

        return _sync_pcb_from_saved_sources(
            payload, components, source_revisions, hierarchy, force_note
        )


def _auto_place_by_schematic_impl(payload: AutoPlaceBySchematicInput) -> str:
    if refusal := _guard_file_based_board_edit("auto-placement", payload.allow_open_board):
        return refusal

    components, issues = _collect_schematic_components()
    if issues:
        return "Auto-placement aborted:\n" + "\n".join(f"- {issue}" for issue in issues)
    if not components:
        return "No schematic symbols were found to place."

    board_file = _get_pcb_file_for_sync()
    board_content = _normalize_board_content(
        board_file.read_text(encoding="utf-8", errors="ignore")
    )
    existing = _parse_board_footprint_blocks(board_content)
    component_refs = {str(component["reference"]) for component in components}
    occupied = _collect_occupied_boxes(existing, exclude_refs=component_refs)
    positions = _strategy_board_positions(components, payload, occupied)

    additions: list[str] = []
    replacements: dict[str, str] = {}
    missing_refs: list[str] = []
    moved_existing = 0

    for component in components:
        reference = str(component["reference"])
        x_mm, y_mm = positions[reference]
        rotation = int(component["rotation"])
        if reference in existing:
            replacements[reference] = _replace_root_at(
                str(existing[reference]["block"]),
                x_mm=x_mm,
                y_mm=y_mm,
                rotation=rotation,
            )
            moved_existing += 1
            continue
        if not payload.sync_missing:
            missing_refs.append(reference)
            continue
        additions.append(
            _render_board_footprint_block(
                str(component["footprint"]),
                reference=reference,
                value=str(component["value"]),
                x_mm=x_mm,
                y_mm=y_mm,
                rotation=rotation,
                pad_nets={},
            )
        )

    if replacements or additions:
        _transactional_board_write(
            lambda current: _replace_board_blocks(current, replacements, additions)
        )

    lines = [
        f"Auto-placement strategy: {payload.strategy}",
        f"Existing footprints moved: {moved_existing}",
        f"Missing footprints added: {len(additions)}",
    ]
    if missing_refs:
        lines.append("Missing schematic references left untouched:")
        lines.extend(f"- {reference}" for reference in missing_refs[:20])
        if len(missing_refs) > 20:
            lines.append(f"... and {len(missing_refs) - 20} more")
        lines.append("Rerun with sync_missing=True to add them automatically.")
    if replacements or additions:
        lines.append(_finalize_file_based_board_edit(payload.allow_open_board))
    return "\n".join(lines)


def _place_decoupling_caps_impl(payload: PlaceDecouplingCapsInput) -> str:
    if refusal := _guard_file_based_board_edit(
        "decoupling capacitor placement", payload.allow_open_board
    ):
        return refusal

    board_file = _get_pcb_file_for_sync()
    board_content = _normalize_board_content(
        board_file.read_text(encoding="utf-8", errors="ignore")
    )
    existing = _parse_board_footprint_blocks(board_content)
    if payload.ic_ref not in existing:
        return f"Footprint '{payload.ic_ref}' was not found on the PCB file."

    missing_caps = [reference for reference in payload.cap_refs if reference not in existing]
    if missing_caps:
        return (
            "Decoupling placement aborted because some capacitor references are missing:\n"
            + "\n".join(f"- {reference}" for reference in missing_caps)
        )

    ic_entry = existing[payload.ic_ref]
    ic_x_mm = float(ic_entry["x_mm"] or 0.0)
    ic_y_mm = float(ic_entry["y_mm"] or 0.0)
    ic_height_mm = float(ic_entry["height_mm"])
    ordered_caps = [existing[reference] for reference in payload.cap_refs]
    pitch_mm = max(float(entry["width_mm"]) for entry in ordered_caps) + payload.grid_mm
    base_x_mm = ic_x_mm - (((len(payload.cap_refs) - 1) * pitch_mm) / 2)
    occupied = _collect_occupied_boxes(existing, exclude_refs=set(payload.cap_refs))

    replacements: dict[str, str] = {}
    placement_report: list[str] = []
    moved = 0
    for index, reference in enumerate(payload.cap_refs):
        entry = existing[reference]
        rule = _decoupling_rule_for_value(str(entry["value"]), payload.max_distance_mm)
        rule_max_distance_mm = float(cast(float | int | str, rule["max_dist_mm"]))
        width_mm = float(entry["width_mm"])
        height_mm = float(entry["height_mm"])
        preferred_y_mm = (
            ic_y_mm - ((ic_height_mm / 2) + rule_max_distance_mm)
            if payload.side == "same"
            else ic_y_mm + ((ic_height_mm / 2) + rule_max_distance_mm)
        )
        resolved_x_mm, resolved_y_mm = _find_open_position(
            base_x_mm + (index * pitch_mm),
            preferred_y_mm,
            width_mm,
            height_mm,
            SyncPcbFromSchematicInput(grid_mm=payload.grid_mm),
            occupied,
        )
        replacements[reference] = _replace_root_at(
            str(entry["block"]),
            x_mm=resolved_x_mm,
            y_mm=resolved_y_mm,
            rotation=int(entry["rotation"]),
        )
        occupied.append(
            {
                "x_mm": resolved_x_mm,
                "y_mm": resolved_y_mm,
                "width_mm": width_mm,
                "height_mm": height_mm,
            }
        )
        moved += 1
        distance_mm = math.dist((resolved_x_mm, resolved_y_mm), (ic_x_mm, ic_y_mm))
        status_mark = "OK" if distance_mm <= rule_max_distance_mm + ic_height_mm else "WARN"
        placement_report.append(
            f"{reference} placed {distance_mm:.1f}mm from {payload.ic_ref} "
            f"({str(entry['value'])}, {status_mark})"
        )

    _transactional_board_write(lambda current: _replace_board_blocks(current, replacements, []))

    lines = [
        f"Placed {moved} decoupling capacitor(s) near {payload.ic_ref}.",
        f"Preferred placement band: {payload.side}.",
    ]
    lines.extend(placement_report)
    if payload.side == "opposite":
        lines.append(
            "Note: file-based placement keeps the current copper side; "
            "only the preferred placement band changes."
        )
    lines.append(_finalize_file_based_board_edit(payload.allow_open_board))
    return "\n".join(lines)


def _group_by_function_impl(payload: GroupFootprintsInput) -> str:
    if refusal := _guard_file_based_board_edit("functional grouping", payload.allow_open_board):
        return refusal

    board_file = _get_pcb_file_for_sync()
    board_content = _normalize_board_content(
        board_file.read_text(encoding="utf-8", errors="ignore")
    )
    existing = _parse_board_footprint_blocks(board_content)
    refs_in_groups = {
        reference for group_refs in payload.groups.values() for reference in group_refs
    }
    replacements: dict[str, str] = {}
    missing_refs: list[str] = []
    moved = 0

    occupied = _collect_occupied_boxes(existing, exclude_refs=refs_in_groups)
    for group_index, (_group_name, references) in enumerate(payload.groups.items()):
        group_x_mm = payload.origin_x_mm + (group_index * payload.group_spacing_mm)
        cursor_y_mm = payload.origin_y_mm
        for reference in references:
            entry = existing.get(reference)
            if entry is None:
                missing_refs.append(reference)
                continue
            width_mm = float(entry["width_mm"])
            height_mm = float(entry["height_mm"])
            resolved_x_mm, resolved_y_mm = _find_open_position(
                group_x_mm,
                cursor_y_mm,
                width_mm,
                height_mm,
                SyncPcbFromSchematicInput(grid_mm=payload.grid_mm),
                occupied,
            )
            replacements[reference] = _replace_root_at(
                str(entry["block"]),
                x_mm=resolved_x_mm,
                y_mm=resolved_y_mm,
                rotation=int(entry["rotation"]),
            )
            occupied.append(
                {
                    "x_mm": resolved_x_mm,
                    "y_mm": resolved_y_mm,
                    "width_mm": width_mm,
                    "height_mm": height_mm,
                }
            )
            cursor_y_mm = resolved_y_mm + height_mm + payload.item_spacing_mm
            moved += 1

    if not replacements:
        return "No existing footprints were moved by functional grouping."

    _transactional_board_write(lambda current: _replace_board_blocks(current, replacements, []))
    lines = [
        f"Functional groups placed: {len(payload.groups)}",
        f"Footprints moved: {moved}",
    ]
    if missing_refs:
        lines.append("Missing references:")
        lines.extend(f"- {reference}" for reference in missing_refs[:20])
    lines.append(_finalize_file_based_board_edit(payload.allow_open_board))
    return "\n".join(lines)


def _register_placement_automation_tools(mcp: FastMCP) -> None:
    """Register deterministic placement automation tools."""

    @mcp.tool()
    @headless_compatible
    def pcb_auto_place_by_schematic(
        strategy: str = "cluster",
        origin_x_mm: float = 20.0,
        origin_y_mm: float = 20.0,
        scale_x: float = 1.0,
        scale_y: float = 1.0,
        grid_mm: float = 2.54,
        allow_open_board: bool = False,
        sync_missing: bool = True,
    ) -> str:
        """Place PCB footprints from the current schematic using deterministic heuristics."""
        payload = AutoPlaceBySchematicInput(
            strategy=strategy,
            origin_x_mm=origin_x_mm,
            origin_y_mm=origin_y_mm,
            scale_x=scale_x,
            scale_y=scale_y,
            grid_mm=grid_mm,
            allow_open_board=allow_open_board,
            sync_missing=sync_missing,
        )
        return _auto_place_by_schematic_impl(payload)

    @mcp.tool()
    @headless_compatible
    def pcb_place_decoupling_caps(
        ic_ref: str,
        cap_refs: list[str],
        side: str = "same",
        max_distance_mm: float = 2.0,
        grid_mm: float = 1.27,
        allow_open_board: bool = False,
    ) -> str:
        """Move capacitor footprints into a tight row near a target IC footprint."""
        payload = PlaceDecouplingCapsInput(
            ic_ref=ic_ref,
            cap_refs=cap_refs,
            side=side,
            max_distance_mm=max_distance_mm,
            grid_mm=grid_mm,
            allow_open_board=allow_open_board,
        )
        return _place_decoupling_caps_impl(payload)

    @mcp.tool()
    @headless_compatible
    def pcb_group_by_function(
        groups: dict[str, list[str]],
        origin_x_mm: float = 20.0,
        origin_y_mm: float = 20.0,
        group_spacing_mm: float = 20.0,
        item_spacing_mm: float = 5.08,
        grid_mm: float = 1.27,
        allow_open_board: bool = False,
    ) -> str:
        """Cluster existing footprints into named functional groups."""
        payload = GroupFootprintsInput(
            groups=groups,
            origin_x_mm=origin_x_mm,
            origin_y_mm=origin_y_mm,
            group_spacing_mm=group_spacing_mm,
            item_spacing_mm=item_spacing_mm,
            grid_mm=grid_mm,
            allow_open_board=allow_open_board,
        )
        return _group_by_function_impl(payload)


def _aligned_footprint_replacements(
    existing: dict[str, dict[str, Any]], ordered_refs: list[str], payload: AlignFootprintsInput
) -> dict[str, str]:
    anchor = existing[ordered_refs[0]]
    anchor_x_mm = float(anchor["x_mm"] or 0.0)
    anchor_y_mm = float(anchor["y_mm"] or 0.0)
    replacements: dict[str, str] = {}
    for index, reference in enumerate(ordered_refs):
        entry = existing[reference]
        x_mm = anchor_x_mm + (index * payload.spacing_mm) if payload.axis == "x" else anchor_x_mm
        y_mm = anchor_y_mm if payload.axis == "x" else anchor_y_mm + (index * payload.spacing_mm)
        replacements[reference] = _replace_root_at(
            str(entry["block"]),
            x_mm=x_mm,
            y_mm=y_mm,
            rotation=int(entry["rotation"]),
        )
    return replacements


def _register_footprint_alignment_tools(mcp: FastMCP) -> None:
    """Register the footprint alignment tools."""

    @mcp.tool()
    @headless_compatible
    def pcb_align_footprints(
        refs: list[str],
        axis: str = "x",
        spacing_mm: float = 2.54,
        allow_open_board: bool = False,
    ) -> str:
        """Arrange selected footprints into a straight row or column."""
        payload = AlignFootprintsInput(
            refs=refs,
            axis=axis,
            spacing_mm=spacing_mm,
            allow_open_board=allow_open_board,
        )
        if refusal := _guard_file_based_board_edit("footprint alignment", payload.allow_open_board):
            return refusal

        board_file = _get_pcb_file_for_sync()
        board_content = _normalize_board_content(
            board_file.read_text(encoding="utf-8", errors="ignore")
        )
        existing = _parse_board_footprint_blocks(board_content)
        ordered_refs = [reference for reference in payload.refs if reference in existing]
        missing_refs = [reference for reference in payload.refs if reference not in existing]
        if len(ordered_refs) < 2:
            return "At least two existing footprint references are required for alignment."

        replacements = _aligned_footprint_replacements(existing, ordered_refs, payload)

        _transactional_board_write(lambda current: _replace_board_blocks(current, replacements, []))
        lines = [
            f"Aligned {len(ordered_refs)} footprint(s) along the {payload.axis}-axis.",
            f"Origin spacing: {payload.spacing_mm:.2f} mm",
        ]
        if missing_refs:
            lines.append("Missing references:")
            lines.extend(f"- {reference}" for reference in missing_refs[:20])
        lines.append(_finalize_file_based_board_edit(payload.allow_open_board))
        return "\n".join(lines)


def _exact_placement_replacements(
    existing: dict[str, dict[str, Any]], payload: PlaceFootprintsInput
) -> tuple[dict[str, str], str | None]:
    """Return every moved block, or a refusal; a request is applied whole or not at all."""
    references = [item.reference for item in payload.placements]
    repeated = sorted({ref for ref in references if references.count(ref) > 1})
    missing = [ref for ref in references if ref not in existing]
    if repeated:
        return {}, f"Listed more than once: {', '.join(repeated)}. No changes were made."
    if missing:
        return {}, f"Not on the board: {', '.join(missing[:20])}. No changes were made."
    locked = [ref for ref in references if _footprint_placement_locked(str(existing[ref]["block"]))]
    if locked:
        return {}, f"Placement is locked for: {', '.join(locked[:20])}. No changes were made."
    return {
        item.reference: _replace_root_at(
            str(existing[item.reference]["block"]),
            x_mm=item.x_mm,
            y_mm=item.y_mm,
            rotation=int(existing[item.reference]["rotation"])
            if item.rotation_deg is None
            else item.rotation_deg % 360,
        )
        for item in payload.placements
    }, None


def _exact_placement_report(content: str, references: list[str]) -> list[str]:
    """List routable pad centres and the placement problems of the written board."""
    from .validation import _placement_analysis_from_content

    placed = _parse_board_footprint_blocks(content)
    pads = [
        f"- {ref}.{pad['number']} [{pad['net']}] ({pad['x_mm']:.4f}, {pad['y_mm']:.4f})"
        for ref in references
        for pad in placed[ref]["pad_positions_mm"]
    ]
    lines = []
    if pads:
        lines.append("Pad centres in board mm (front-side parts):")
        lines.extend(pads[:200])
        if len(pads) > 200:
            lines.append(f"- {len(pads) - 200} more pads not shown")
    analysis = _placement_analysis_from_content(content)
    problems = [] if analysis is None else analysis.hard_failures
    if problems:
        lines.append("Placement problems:")
        lines.extend(f"- {problem}" for problem in problems[:20])
    else:
        lines.append("Placement problems: none")
    return lines


def _register_exact_placement_tools(mcp: FastMCP) -> None:
    """Register the exact file-based placement tool."""

    @mcp.tool()
    @headless_compatible
    def pcb_place_footprints_file(
        placements: list[FootprintPlacementInput],
        allow_open_board: bool = False,
    ) -> str:
        """Put footprints at exact positions directly in the .kicad_pcb file.

        File-backed and headless: needs no KiCad GUI or IPC. All placements are applied together
        or none are. Unknown, repeated or locked references are refused. Parts keep their board
        side, and existing tracks do not follow a moved part, so review the result with run_drc.
        The answer lists the pad centres to route to with pcb_add_copper_file.

        Args:
            placements: Items with reference, x_mm, y_mm and optional whole-degree rotation_deg.
            allow_open_board: Write even if the board is open in KiCad, then reload it.

        Returns:
            Placed footprints, pad centres, and overlap or outside-board problems.
        """
        payload = PlaceFootprintsInput(placements=placements, allow_open_board=allow_open_board)
        if refusal := _guard_file_based_board_edit("footprint placement", payload.allow_open_board):
            return refusal
        references = [item.reference for item in payload.placements]
        problem: str | None = None

        def place(current: str) -> str:
            nonlocal problem
            replacements, problem = _exact_placement_replacements(
                _parse_unique_board_footprints(current), payload
            )
            if problem is not None:
                raise ValueError(problem)
            return _replace_board_blocks(current, replacements, [], unique_identity=True)

        try:
            board_file = Path(_transactional_board_write(place))
        except ValueError:
            if problem is None:
                raise
            return problem
        written = _normalize_board_content(board_file.read_text(encoding="utf-8"))
        return "\n".join(
            [
                f"Placed {len(references)} footprint(s): {', '.join(references[:20])}",
                *_exact_placement_report(written, references),
                _finalize_file_based_board_edit(payload.allow_open_board),
            ]
        )


def _unique_copper_zone_points(corners: Sequence[ZoneCornerInput]) -> list[tuple[float, float]]:
    unique_points: list[tuple[float, float]] = []
    seen_points: set[tuple[float, float]] = set()
    for corner in corners:
        point = (float(corner.x_mm), float(corner.y_mm))
        if point not in seen_points:
            unique_points.append(point)
            seen_points.add(point)
    if len(unique_points) >= 2 and unique_points[0] == unique_points[-1]:
        unique_points.pop()
    return unique_points


def _register_copper_zone_tools(mcp: FastMCP) -> None:
    """Register the copper zone tools."""

    @mcp.tool()
    @requires_kicad_running
    def pcb_add_zone(
        net_name: str,
        layer: str,
        corners: ZoneCorners,
        clearance_mm: float = 0.3,
        min_width_mm: float = 0.25,
        thermal_relief: bool = True,
        thermal_gap_mm: float = 0.5,
        thermal_bridge_width_mm: float = 0.5,
        priority: int = 0,
        name: str = "",
    ) -> str:
        """Add and refill a copper zone on one layer, outside an active transaction.

        Supply 3?128 polygon corners as objects with x_mm and y_mm coordinates.
        This mutation does not participate in native-live transaction groups.
        Check pcb_get_live_edit_state; explicitly finish or discard any active
        group before calling this tool. It never commits or drops a group for you.
        """
        payload = AddZoneInput(
            net_name=net_name,
            layer=layer,
            corners=corners,
            clearance_mm=clearance_mm,
            min_width_mm=min_width_mm,
            thermal_relief=thermal_relief,
            thermal_gap_mm=thermal_gap_mm,
            thermal_bridge_width_mm=thermal_bridge_width_mm,
            priority=priority,
            name=name,
        )
        layer_value = resolve_layer(payload.layer)
        if "_Cu" not in BoardLayer.Name(layer_value):
            return "Copper zones can only be added to copper layers."

        unique_points = _unique_copper_zone_points(payload.corners)
        if len(unique_points) < 3:
            return "Copper zones require at least three unique polygon corners."

        zone = Zone()
        zone.name = payload.name or f"{payload.net_name}_{resolve_layer_name(payload.layer)}_ZONE"
        zone.net = _find_net(payload.net_name)
        zone.layers = [layer_value]
        zone.priority = payload.priority
        zone.outline = _polygon_from_mm_points(unique_points)
        zone.clearance = mm_to_nm(payload.clearance_mm)
        zone.min_thickness = mm_to_nm(payload.min_width_mm)
        zone.proto.copper_settings.connection.zone_connection = (
            board_types_pb2.ZCS_THERMAL if payload.thermal_relief else board_types_pb2.ZCS_FULL
        )
        zone.proto.copper_settings.connection.thermal_spokes.gap.value_nm = mm_to_nm(
            payload.thermal_gap_mm
        )
        zone.proto.copper_settings.connection.thermal_spokes.width.value_nm = mm_to_nm(
            payload.thermal_bridge_width_mm
        )

        def _create_zone(board: Board) -> Sequence[object]:
            created = list(board.create_items([zone]))
            board.refill_zones(block=True, max_poll_seconds=60.0)
            return created

        execute_live_board_mutation("pcb_add_zone", _create_zone, verifier=None)

        return (
            f"Added copper zone '{zone.name}' for net '{payload.net_name}' on {payload.layer}.\n"
            f"- Corners: {len(unique_points)}\n"
            f"- Clearance: {payload.clearance_mm:.3f} mm\n"
            f"- Minimum width: {payload.min_width_mm:.3f} mm\n"
            f"- Thermal relief: {'enabled' if payload.thermal_relief else 'solid'}\n"
            f"- Priority: {payload.priority}"
        )

    @mcp.tool()
    @requires_kicad_running
    def pcb_add_copper_zone(
        net_name: str,
        layer: str,
        corners: ZoneCorners,
        clearance_mm: float = 0.3,
        min_width_mm: float = 0.25,
        thermal_relief: bool = True,
        thermal_gap_mm: float = 0.5,
        thermal_bridge_width_mm: float = 0.5,
        priority: int = 0,
        name: str = "",
    ) -> str:
        """Alias for pcb_add_zone; use only outside an active transaction.

        Supply 3?128 polygon corners as objects with x_mm and y_mm coordinates.
        Zone creation and refill do not participate in native-live transaction groups.
        """
        return str(
            pcb_add_zone(
                net_name=net_name,
                layer=layer,
                corners=corners,
                clearance_mm=clearance_mm,
                min_width_mm=min_width_mm,
                thermal_relief=thermal_relief,
                thermal_gap_mm=thermal_gap_mm,
                thermal_bridge_width_mm=thermal_bridge_width_mm,
                priority=priority,
                name=name,
            )
        )


def _register_keepout_zone_tools(mcp: FastMCP) -> None:
    """Register the keepout zone tools."""

    @mcp.tool()
    @requires_kicad_running
    def pcb_set_keepout_zone(
        x_mm: float,
        y_mm: float,
        w_mm: float,
        h_mm: float,
        rules: list[str] | None = None,
        name: str = "MCP_Keepout",
    ) -> str:
        """Add a rectangular PCB keepout / rule area to the active board."""
        payload = KeepoutZoneInput(
            x_mm=x_mm,
            y_mm=y_mm,
            w_mm=w_mm,
            h_mm=h_mm,
            rules=rules or ["no_tracks", "no_vias", "no_copper"],
            name=name,
        )
        zone = Zone()
        zone.type = ZoneType.ZT_RULE_AREA
        zone.name = payload.name
        board = get_board()
        copper_layers = [
            layer
            for layer in board.get_enabled_layers()
            if BoardLayer.Name(layer).endswith("_Cu")  # "BL_Edge_Cuts" also contains "_Cu"
        ]
        zone.layers = copper_layers or [BoardLayer.BL_F_Cu, BoardLayer.BL_B_Cu]
        zone.outline = _rectangle_polygon(
            payload.x_mm,
            payload.y_mm,
            payload.w_mm,
            payload.h_mm,
        )
        zone.proto.rule_area_settings.keepout_tracks = "no_tracks" in payload.rules
        zone.proto.rule_area_settings.keepout_vias = "no_vias" in payload.rules
        zone.proto.rule_area_settings.keepout_copper = "no_copper" in payload.rules
        zone.proto.rule_area_settings.keepout_pads = "no_pads" in payload.rules
        zone.proto.rule_area_settings.keepout_footprints = "no_footprints" in payload.rules
        execute_live_board_mutation(
            "pcb_set_keepout_zone",
            lambda current_board: list(current_board.create_items([zone])),
            verifier=None,
        )
        return (
            f"Added keepout zone '{payload.name}' on {len(zone.layers)} copper layer(s) "
            f"with rules: {', '.join(payload.rules)}."
        )


def _register_zone_authoring_tools(mcp: FastMCP) -> None:
    """Register alignment and zone authoring tools."""

    _register_footprint_alignment_tools(mcp)
    _register_exact_placement_tools(mcp)
    _register_copper_zone_tools(mcp)
    _register_keepout_zone_tools(mcp)


def _register_mechanical_hole_tools(mcp: FastMCP) -> None:
    """Register the mechanical hole tools."""

    @mcp.tool()
    @headless_compatible
    def pcb_add_mounting_holes(
        diameter_mm: float = 3.2,
        clearance_mm: float = 6.35,
        pattern: str = "corners",
        margin_mm: float = 3.0,
        allow_open_board: bool = False,
        keepout: bool = False,
        keepout_allow_pours: bool = True,
        hole_clearance_mm: float | None = None,
    ) -> str:
        """Append standard mounting-hole footprints around the current board frame.

        The screw-head area (hole radius + ``clearance_mm``) is drawn as the
        courtyard. ``keepout=True`` also adds a rule area on F.Cu and B.Cu over
        it that allows no tracks, vias, pads or footprints; copper pours may fill
        it unless ``keepout_allow_pours=False``. ``hole_clearance_mm`` sets the
        copper clearance around the hole itself.
        """
        payload = AddMountingHolesInput(
            diameter_mm=diameter_mm,
            clearance_mm=clearance_mm,
            pattern=pattern,
            margin_mm=margin_mm,
            allow_open_board=allow_open_board,
            keepout=keepout,
            keepout_allow_pours=keepout_allow_pours,
            hole_clearance_mm=hole_clearance_mm,
        )
        if refusal := _guard_file_based_board_edit(
            "mounting-hole insertion",
            payload.allow_open_board,
        ):
            return refusal

        board_file = _get_pcb_file_for_sync()
        board_content = _normalize_board_content(
            board_file.read_text(encoding="utf-8", errors="ignore")
        )
        # A guessed footprint bounding box is not a manufacturable board outline.
        # Do not modify a board when mounting-hole positions have no real frame.
        if _edge_cuts_bounds(board_content) is None:
            return (
                "Mounting holes not added: no supported Edge.Cuts board outline was found. "
                "Create the board outline before placing mounting holes."
            )
        existing = _parse_board_footprint_blocks(board_content)
        min_x_mm, min_y_mm, max_x_mm, max_y_mm = _board_frame_mm(board_content, existing)
        courtyard_radius_mm = max(
            (payload.diameter_mm / 2) + payload.clearance_mm, payload.diameter_mm
        )
        margin_mm = max(payload.margin_mm, courtyard_radius_mm)
        if max_x_mm - min_x_mm <= 2 * margin_mm or max_y_mm - min_y_mm <= 2 * margin_mm:
            return (
                "Mounting holes not added: board frame is too small to fit "
                f"the {courtyard_radius_mm:.2f} mm courtyard radius at "
                f"a {margin_mm:.2f} mm edge margin."
            )
        positions = [
            (min_x_mm + margin_mm, min_y_mm + margin_mm),
            (max_x_mm - margin_mm, min_y_mm + margin_mm),
            (min_x_mm + margin_mm, max_y_mm - margin_mm),
            (max_x_mm - margin_mm, max_y_mm - margin_mm),
        ]
        if payload.pattern == "top_bottom":
            positions = [
                ((min_x_mm + max_x_mm) / 2, min_y_mm + margin_mm),
                ((min_x_mm + max_x_mm) / 2, max_y_mm - margin_mm),
            ]
        elif payload.pattern == "left_right":
            positions = [
                (min_x_mm + margin_mm, (min_y_mm + max_y_mm) / 2),
                (max_x_mm - margin_mm, (min_y_mm + max_y_mm) / 2),
            ]
        existing_refs = set(existing)
        additions: list[str] = []
        added_refs: list[str] = []
        for x_mm, y_mm in positions:
            reference = _next_reference(existing_refs, "H")
            added_refs.append(reference)
            additions.append(
                _mounting_hole_block(
                    reference,
                    x_mm,
                    y_mm,
                    payload.diameter_mm,
                    payload.clearance_mm,
                    keepout=payload.keepout,
                    keepout_allow_pours=payload.keepout_allow_pours,
                    hole_clearance_mm=payload.hole_clearance_mm,
                )
            )

        _transactional_board_write(lambda current: _replace_board_blocks(current, {}, additions))
        return "\n".join(
            [
                f"Added {len(additions)} mounting hole(s): {', '.join(added_refs)}.",
                (
                    f"Edge margin increased to {margin_mm:.2f} mm to keep the "
                    "mounting-hole courtyards inside the board frame."
                    if margin_mm > payload.margin_mm
                    else f"Edge margin: {margin_mm:.2f} mm."
                ),
                _finalize_file_based_board_edit(payload.allow_open_board),
            ]
        )


def _register_fiducial_tools(mcp: FastMCP) -> None:
    """Register the fiducial tools."""

    @mcp.tool()
    @headless_compatible
    def pcb_add_fiducial_marks(
        count: int = 3,
        diameter_mm: float = 1.0,
        margin_mm: float = 2.0,
        allow_open_board: bool = False,
    ) -> str:
        """Append simple fiducial footprints near the board corners."""
        payload = AddFiducialMarksInput(
            count=count,
            diameter_mm=diameter_mm,
            margin_mm=margin_mm,
            allow_open_board=allow_open_board,
        )
        if refusal := _guard_file_based_board_edit("fiducial insertion", payload.allow_open_board):
            return refusal

        board_file = _get_pcb_file_for_sync()
        board_content = _normalize_board_content(
            board_file.read_text(encoding="utf-8", errors="ignore")
        )
        existing = _parse_board_footprint_blocks(board_content)
        min_x_mm, min_y_mm, max_x_mm, max_y_mm = _board_frame_mm(board_content, existing)
        candidate_positions = [
            (min_x_mm + payload.margin_mm, min_y_mm + payload.margin_mm),
            (max_x_mm - payload.margin_mm, min_y_mm + payload.margin_mm),
            (min_x_mm + payload.margin_mm, max_y_mm - payload.margin_mm),
            (max_x_mm - payload.margin_mm, max_y_mm - payload.margin_mm),
            ((min_x_mm + max_x_mm) / 2, min_y_mm + payload.margin_mm),
            ((min_x_mm + max_x_mm) / 2, max_y_mm - payload.margin_mm),
        ]
        existing_refs = set(existing)
        additions: list[str] = []
        added_refs: list[str] = []
        for x_mm, y_mm in candidate_positions[: payload.count]:
            reference = _next_reference(existing_refs, "FID")
            added_refs.append(reference)
            additions.append(_fiducial_block(reference, x_mm, y_mm, payload.diameter_mm))

        _transactional_board_write(lambda current: _replace_board_blocks(current, {}, additions))
        return "\n".join(
            [
                f"Added {len(additions)} fiducial mark(s): {', '.join(added_refs)}.",
                _finalize_file_based_board_edit(payload.allow_open_board),
            ]
        )


def _register_reusable_board_block_tools(mcp: FastMCP) -> None:
    """Register the reusable board block tools."""

    @mcp.tool()
    @headless_compatible
    def pcb_block_list() -> str:
        """List stored PCB design blocks created from selected footprints."""
        state = _load_pcb_state(_PCB_BLOCKS_STATE_FILENAME, {"blocks": {}})
        blocks = cast(dict[str, dict[str, Any]], state.get("blocks", {}))
        payload = {
            "blocks": {
                name: {
                    "footprint_count": len(cast(list[object], block.get("footprints", []))),
                }
                for name, block in sorted(blocks.items())
            },
            "diagnostics": {
                "source": "file-backed",
                "state_file": str(_pcb_state_path(_PCB_BLOCKS_STATE_FILENAME)),
            },
        }
        return json.dumps(payload, indent=2)

    @mcp.tool()
    @headless_compatible
    def pcb_block_create_from_selection(name: str, references: list[str]) -> str:
        """Capture a reusable PCB design block from selected footprint references."""
        if not references:
            return "At least one footprint reference is required."

        board_content = _normalize_board_content(
            _get_pcb_file_for_sync().read_text(encoding="utf-8")
        )
        footprints = _parse_board_footprint_blocks(board_content)
        missing = [reference for reference in references if reference not in footprints]
        if missing:
            return f"These references were not found on the board: {', '.join(missing)}"

        selected = [footprints[reference] for reference in references]
        min_x = min(float(item["x_mm"]) for item in selected if item["x_mm"] is not None)
        min_y = min(float(item["y_mm"]) for item in selected if item["y_mm"] is not None)
        state = _load_pcb_state(_PCB_BLOCKS_STATE_FILENAME, {"blocks": {}})
        blocks = cast(dict[str, object], state.setdefault("blocks", {}))
        blocks[name] = {
            "footprints": [
                {
                    "reference": reference,
                    "block": str(footprints[reference]["block"]),
                    "dx_mm": float(footprints[reference]["x_mm"]) - min_x,
                    "dy_mm": float(footprints[reference]["y_mm"]) - min_y,
                    "rotation": int(footprints[reference]["rotation"]),
                }
                for reference in references
            ]
        }
        path = _save_pcb_state(_PCB_BLOCKS_STATE_FILENAME, state)
        return f"PCB block '{name}' saved to {path}."

    @mcp.tool()
    @headless_compatible
    def pcb_block_place(
        block_name: str,
        x_mm: float,
        y_mm: float,
        rotation_deg: int = 0,
        allow_open_board: bool = False,
    ) -> str:
        """Place a stored PCB design block by cloning its saved footprint blocks.

        File-based: refuses while the board is open in KiCad unless
        ``allow_open_board=True``, which makes KiCad reload the file afterwards.
        """
        if refusal := _guard_file_based_board_edit("PCB block placement", allow_open_board):
            return refusal
        state = _load_pcb_state(_PCB_BLOCKS_STATE_FILENAME, {"blocks": {}})
        blocks = cast(dict[str, dict[str, Any]], state.get("blocks", {}))
        block = blocks.get(block_name)
        if block is None:
            return f"PCB block '{block_name}' was not found."

        board_content = _normalize_board_content(
            _get_pcb_file_for_sync().read_text(encoding="utf-8")
        )
        existing = _parse_board_footprint_blocks(board_content)
        existing_refs = set(existing.keys())
        additions: list[str] = []
        radians = math.radians(rotation_deg)
        for item in cast(list[dict[str, Any]], block.get("footprints", [])):
            original_ref = str(item.get("reference", "U"))
            prefix_match = re.match(r"([A-Za-z#]+)", original_ref)
            prefix = prefix_match.group(1) if prefix_match else "U"
            new_ref = _next_reference(existing_refs, prefix)
            dx_mm = float(item.get("dx_mm", 0.0))
            dy_mm = float(item.get("dy_mm", 0.0))
            rotated_dx = (dx_mm * math.cos(radians)) - (dy_mm * math.sin(radians))
            rotated_dy = (dx_mm * math.sin(radians)) + (dy_mm * math.cos(radians))
            updated_block = _refresh_uuid_fields(str(item.get("block", "")))
            updated_block = _replace_property_value(updated_block, "Reference", new_ref)
            updated_block = _replace_root_at(
                updated_block,
                x_mm=x_mm + rotated_dx,
                y_mm=y_mm + rotated_dy,
                rotation=(int(item.get("rotation", 0)) + rotation_deg) % 360,
            )
            additions.append(updated_block)

        _transactional_board_write(lambda current: _replace_board_blocks(current, {}, additions))
        return (
            f"Placed PCB block '{block_name}' at ({x_mm:.2f}, {y_mm:.2f}) mm "
            f"with {len(additions)} cloned footprint(s).\n"
            f"{_finalize_file_based_board_edit(allow_open_board)}"
        )


def _register_mechanical_and_block_tools(mcp: FastMCP) -> None:
    """Register mechanical and reusable block tools."""

    _register_mechanical_hole_tools(mcp)
    _register_fiducial_tools(mcp)
    _register_reusable_board_block_tools(mcp)


def _teardrop_zone_for_track(
    track: Track,
    payload: AddTeardropsInput,
    pad_x_nm: int,
    pad_y_nm: int,
    pad_radius_nm: float,
    track_net_name: str,
    reference: str,
) -> Zone | None:
    start_dx = _coord_nm(track.start, "x") - pad_x_nm
    start_dy = _coord_nm(track.start, "y") - pad_y_nm
    end_dx = _coord_nm(track.end, "x") - pad_x_nm
    end_dy = _coord_nm(track.end, "y") - pad_y_nm
    start_distance = math.hypot(start_dx, start_dy)
    end_distance = math.hypot(end_dx, end_dy)
    tolerance_nm = max(pad_radius_nm * 1.2, track.width * 2)

    if start_distance > tolerance_nm and end_distance > tolerance_nm:
        return None

    _, _, far_x_nm, far_y_nm = (
        (
            _coord_nm(track.start, "x"),
            _coord_nm(track.start, "y"),
            _coord_nm(track.end, "x"),
            _coord_nm(track.end, "y"),
        )
        if start_distance <= end_distance
        else (
            _coord_nm(track.end, "x"),
            _coord_nm(track.end, "y"),
            _coord_nm(track.start, "x"),
            _coord_nm(track.start, "y"),
        )
    )
    vector_x_nm = far_x_nm - pad_x_nm
    vector_y_nm = far_y_nm - pad_y_nm
    vector_length_nm = math.hypot(vector_x_nm, vector_y_nm)
    if vector_length_nm == 0:
        return None
    unit_x = vector_x_nm / vector_length_nm
    unit_y = vector_y_nm / vector_length_nm
    perp_x = -unit_y
    perp_y = unit_x
    base_half_nm = max((track.width * payload.width_ratio) / 2, track.width / 2)
    tip_distance_nm = min(
        pad_radius_nm * payload.length_ratio,
        vector_length_nm * 0.9,
    )
    base_center_x_nm = pad_x_nm + int(round(unit_x * (pad_radius_nm * 0.6)))
    base_center_y_nm = pad_y_nm + int(round(unit_y * (pad_radius_nm * 0.6)))
    tip_center_x_nm = pad_x_nm + int(round(unit_x * tip_distance_nm))
    tip_center_y_nm = pad_y_nm + int(round(unit_y * tip_distance_nm))
    polygon = _polygon_from_points(
        [
            (
                int(round(base_center_x_nm + (perp_x * pad_radius_nm * 0.7))),
                int(round(base_center_y_nm + (perp_y * pad_radius_nm * 0.7))),
            ),
            (
                int(round(tip_center_x_nm + (perp_x * base_half_nm))),
                int(round(tip_center_y_nm + (perp_y * base_half_nm))),
            ),
            (
                int(round(tip_center_x_nm - (perp_x * base_half_nm))),
                int(round(tip_center_y_nm - (perp_y * base_half_nm))),
            ),
            (
                int(round(base_center_x_nm - (perp_x * pad_radius_nm * 0.7))),
                int(round(base_center_y_nm - (perp_y * pad_radius_nm * 0.7))),
            ),
        ]
    )
    zone = Zone()
    zone.name = f"MCP_Teardrop_{reference}"
    zone.layers = [track.layer]
    zone.net = track.net if hasattr(track.net, "proto") else _find_net(track_net_name)
    zone.outline = polygon
    return zone


def _teardrop_zones_for_pad(
    pad: _PadLike,
    tracks: list[Track],
    payload: AddTeardropsInput,
    remaining: int,
    references: dict[str, str],
    net_classes: dict[str, str],
) -> list[Zone]:
    net_name = str(getattr(getattr(pad, "net", None), "name", ""))
    wanted = payload.net_classes
    if wanted and net_name not in wanted and net_classes.get(net_name) not in wanted:
        return []
    pad_x_nm = _coord_nm(pad.position, "x")
    pad_y_nm = _coord_nm(pad.position, "y")
    pad_radius_nm = _pad_radius_nm(pad)
    reference = pad_reference(pad, references)
    found: list[Zone] = []
    for track in tracks:
        track_net_name = str(getattr(getattr(track, "net", None), "name", ""))
        if track_net_name != net_name:
            continue
        zone = _teardrop_zone_for_track(
            track,
            payload,
            pad_x_nm,
            pad_y_nm,
            pad_radius_nm,
            track_net_name,
            reference,
        )
        if zone is not None:
            found.append(zone)
            if len(found) >= remaining:
                break
    return found


def _collect_teardrop_zones(
    pads: list[_PadLike],
    tracks: list[Track],
    payload: AddTeardropsInput,
    references: dict[str, str],
    net_classes: dict[str, str],
) -> list[Zone]:
    zones: list[Zone] = []
    for pad in pads:
        remaining = payload.max_count - len(zones)
        zones.extend(
            _teardrop_zones_for_pad(pad, tracks, payload, remaining, references, net_classes)
        )
        if len(zones) >= payload.max_count and zones:
            break
    return zones


def _register_teardrop_tools(mcp: FastMCP) -> None:
    """Register teardrop authoring tools."""

    @mcp.tool()
    @requires_kicad_running
    def pcb_add_teardrops(
        net_classes: list[str] | None = None,
        length_ratio: float = 1.4,
        width_ratio: float = 1.2,
        max_count: int = 100,
    ) -> str:
        """Create small copper helper zones at simple pad-to-track junctions."""
        payload = AddTeardropsInput(
            net_classes=net_classes,
            length_ratio=length_ratio,
            width_ratio=width_ratio,
            max_count=max_count,
        )
        if not _board_is_open():
            return (
                "Teardrop generation requires an active PCB opened through KiCad IPC. "
                "Open the board in KiCad and rerun this tool."
            )

        board = get_board()
        pads = cast(list[_PadLike], board_pads(board))
        tracks = cast(list[Track], board_tracks(board))
        references = pad_references(pads, board_footprints(board))
        classes = board_net_classes(board) if payload.net_classes else {}
        zones = _collect_teardrop_zones(pads, tracks, payload, references, classes)

        if not zones:
            return "No simple pad-to-track teardrop candidates were found on the active board."

        def _create_teardrops(current_board: Board) -> Sequence[object]:
            created_items = list(current_board.create_items(zones))
            current_board.refill_zones(block=True, max_poll_seconds=60.0)
            return created_items

        execute_live_board_mutation("pcb_add_teardrops", _create_teardrops, verifier=None)
        return f"Added {len(zones)} teardrop helper zone(s) to the active board."


def _register_advanced_placement_tools(mcp: FastMCP) -> None:
    """Register advanced placement and fanout tools."""

    @mcp.tool()
    @headless_compatible
    def pcb_auto_place_force_directed(
        component_positions: list[dict[str, object]],
        nets: list[dict[str, object]],
        board_width_mm: float = 100.0,
        board_height_mm: float = 80.0,
        iterations: int = 300,
        k_spring: float = 0.4,
        k_repel: float = 80.0,
        seed: int = 42,
        grid_mm: float = 0.5,
        max_seconds: float = 0.0,
        keepout_regions: list[_KeepoutRegion] | None = None,
    ) -> str:
        """Run a force-directed spring-embedder placement algorithm on a set of components.

        This tool computes optimised X/Y positions for components based on their net
        connectivity without requiring KiCad to be open. Stopping is deterministic:
        iteration halts on convergence (or the ``iterations`` ceiling), never on
        wall-clock, so the same seed + same inputs yield bit-for-bit identical
        output on any machine. Use it to get a placement suggestion, then apply
        the result with pcb_move_footprint for each component.

        Args:
            component_positions: List of component dicts with keys:
                ref (str), x (float, mm), y (float, mm),
                w (float, mm, optional default 2), h (float, mm, optional default 2),
                fixed (bool, optional default false).
            nets: List of net dicts with keys:
                name (str), refs (list[str]), weight (float, optional default 1.0).
            board_width_mm: Soft boundary width in mm (default 100).
            board_height_mm: Soft boundary height in mm (default 80).
            iterations: Number of spring-embedder iterations (default 300).
            k_spring: Spring attraction coefficient (default 0.4).
            k_repel: Coulomb repulsion coefficient (default 80.0).
            seed: Deterministic tie-break seed used for fallback searches.
            grid_mm: Final snap-to-grid spacing in mm (default 0.5).
            max_seconds: Opt-in wall-clock safety valve in seconds. 0 (default)
                keeps placement deterministic and convergence-bounded; a positive
                value caps runtime on pathologically large boards but makes the
                result depend on host speed (not reproducible).
            keepout_regions: Optional rectangular keepouts as
                ``[[x_min, y_min, x_max, y_max], ...]`` in mm.

        Returns:
            JSON string with optimised positions for each component.
        """
        comps = [
            PlacementComponent(
                ref=str(c["ref"]),
                x=float(cast(float | int | str, c.get("x", 10.0))),
                y=float(cast(float | int | str, c.get("y", 10.0))),
                w=float(cast(float | int | str, c.get("w", 2.0))),
                h=float(cast(float | int | str, c.get("h", 2.0))),
                fixed=bool(c.get("fixed", False)),
            )
            for c in component_positions
        ]
        placement_nets = [
            PlacementNet(
                name=str(n["name"]),
                refs=[str(ref) for ref in cast(list[object], n.get("refs", []))],
                weight=float(cast(float | int | str, n.get("weight", 1.0))),
            )
            for n in nets
        ]
        cfg = ForceDirectedConfig(
            iterations=iterations,
            k_spring=k_spring,
            k_repel=k_repel,
            board_w=board_width_mm,
            board_h=board_height_mm,
            seed=seed,
            grid_mm=grid_mm,
            max_seconds=max_seconds,
            keepout_regions=[
                (region[0], region[1], region[2], region[3]) for region in keepout_regions or []
            ],
        )
        stats: dict[str, object] = {}
        result = force_directed_placement(comps, placement_nets, cfg, stats=stats)
        output = [
            {"ref": c.ref, "x": round(c.x, 4), "y": round(c.y, 4), "fixed": c.fixed} for c in result
        ]
        return json.dumps(
            {
                "placements": output,
                "iterations": iterations,
                "iterations_run": stats.get("iterations_run"),
                "converged": stats.get("converged"),
                "max_displacement_mm": stats.get("max_displacement_mm"),
                "deterministic": max_seconds <= 0.0,
                "seed": seed,
                "grid_mm": grid_mm,
                "max_seconds": max_seconds,
            },
            indent=2,
        )

    # -----------------------------------------------------------------------
    # BGA fanout helper (v2.1.0)
    # -----------------------------------------------------------------------

    @mcp.tool()
    @headless_compatible
    def pcb_bga_fanout(
        balls: list[dict[str, object]],
        pitch_mm: float,
        via_drill_mm: float = 0.2,
        via_annular_mm: float = 0.1,
        escape_layer: str = "In1.Cu",
        strategy: str = "dog_ear",
    ) -> str:
        """Generate a BGA fanout via-placement plan (dog-ear or inline strategy).

        Returns per-ball via coordinates and suggested track widths so the agent
        can call pcb_add_via and pcb_add_track to physically fanout the BGA.
        Actual pad coordinates must come from the board footprint (use pcb_get_pads).

        Args:
            balls: List of ball dicts with keys:
                row (str, e.g. "A"), col (int, 1-based), net (str),
                x_mm (float, ball centre X), y_mm (float, ball centre Y).
            pitch_mm: Ball pitch in mm (e.g. 0.5, 0.65, 0.8, 1.0).
            via_drill_mm: Via drill diameter in mm (default 0.2).
            via_annular_mm: Via annular ring width in mm (default 0.1).
            escape_layer: Inner copper layer to fan out to (default "In1.Cu").
            strategy: "dog_ear" (diagonal escape, most common) or
                      "inline" (horizontal escape, for large pitch).

        Returns:
            JSON string with via placement plan for each ball.
        """
        ball_objs = [
            BGABall(
                row=str(b["row"]),
                col=int(cast(int | str, b["col"])),
                net=str(b["net"]),
                x_mm=float(cast(float | int | str, b.get("x_mm", 0.0))),
                y_mm=float(cast(float | int | str, b.get("y_mm", 0.0))),
            )
            for b in balls
        ]
        plan = generate_bga_fanout_plan(
            ball_objs,
            pitch_mm=pitch_mm,
            via_drill_mm=via_drill_mm,
            via_annular_mm=via_annular_mm,
            escape_layer=escape_layer,
            strategy=strategy,
        )
        summary = (
            f"BGA fanout plan: {len(plan)} vias, pitch={pitch_mm}mm, "
            f"strategy={strategy}, escape_layer={escape_layer}, "
            f"via={via_drill_mm}mm drill / {via_annular_mm}mm annular."
        )
        return json.dumps({"summary": summary, "vias": plan}, indent=2)


def _register_placement_critique_tools(mcp: FastMCP) -> None:
    """Register placement critique tools."""

    @mcp.tool()
    @headless_compatible
    def pcb_critique_placement(
        max_decap_distance_mm: float = 5.0,
        max_crystal_distance_mm: float = 8.0,
        max_smps_loop_area_mm2: float = 200.0,
        analog_digital_separation_mm: float = 5.0,
    ) -> str:
        """Analyse PCB component placement for common design-quality issues.

        Runs four constraint-driven rules against the active board file:

        - **PLR-001** Decoupling-cap-to-IC distance — bypass caps should be ≤
          ``max_decap_distance_mm`` mm from the IC they serve.
        - **PLR-002** Crystal-to-IC distance — oscillator crystals should be ≤
          ``max_crystal_distance_mm`` mm from the companion MCU/IC.
        - **PLR-003** SMPS hot-loop area — the bounding box of a switching IC,
          its inductor, and nearby caps should not exceed ``max_smps_loop_area_mm2`` mm².
        - **PLR-004** Analog / digital region mixing — components carrying AGND /
          AVCC nets should not co-mingle with digital-supply components within
          ``analog_digital_separation_mm`` mm.

        Returns a JSON summary with per-rule findings and an overall verdict.
        """
        from ..utils.placement_rules import PlacementThresholds, critique_placement

        cfg = get_config()
        if cfg.pcb_file is None or not cfg.pcb_file.exists():
            return json.dumps(
                {
                    "status": "error",
                    "message": "No PCB file configured. Call kicad_set_project() first.",
                },
                indent=2,
            )

        board_content = cfg.pcb_file.read_text(encoding="utf-8")
        footprints = _parse_board_footprint_blocks(board_content)

        if not footprints:
            return json.dumps(
                {
                    "status": "empty_board",
                    "message": "No footprints found in the PCB file.",
                    "findings": [],
                    "verdict": "pass",
                },
                indent=2,
            )

        thresholds = PlacementThresholds(
            decap_max_distance_mm=max_decap_distance_mm,
            crystal_max_distance_mm=max_crystal_distance_mm,
            smps_hotloop_max_area_mm2=max_smps_loop_area_mm2,
            analog_digital_min_separation_mm=analog_digital_separation_mm,
        )
        findings = critique_placement(footprints, thresholds)

        errors = [f for f in findings if f.severity == "error"]
        warnings = [f for f in findings if f.severity == "warning"]
        if errors:
            verdict = "fail"
        elif warnings:
            verdict = "warn"
        else:
            verdict = "pass"

        result = {
            "status": "ok",
            "footprint_count": len(footprints),
            "finding_count": len(findings),
            "error_count": len(errors),
            "warning_count": len(warnings),
            "verdict": verdict,
            "thresholds": {
                "max_decap_distance_mm": max_decap_distance_mm,
                "max_crystal_distance_mm": max_crystal_distance_mm,
                "max_smps_loop_area_mm2": max_smps_loop_area_mm2,
                "analog_digital_separation_mm": analog_digital_separation_mm,
            },
            "findings": [f.to_dict() for f in findings],
        }
        return json.dumps(result, indent=2)


def register(mcp: FastMCP) -> None:
    """Register PCB tools."""

    footprint_index = FileFootprintIndex()
    saved_state = SavedPcbStateService(footprint_index)
    pcb_board_inspection.register(
        mcp,
        pcb_board_inspection.PcbBoardInspectionDependencies(
            service=PcbBoardInspectionService(
                get_board=get_board,
                file_backed_board_summary=_file_backed_board_summary,
                board_summary_report=_board_summary_report,
                file_backed_tracks=_file_backed_tracks,
                file_backed_vias=_file_backed_vias,
                file_backed_footprints=partial(_file_backed_footprints, index=footprint_index),
                paginate=_paginate,
                limit_items=_limit,
                matches_layer_filter=_matches_layer_filter,
                with_pcb_diagnostics=_with_pcb_diagnostics,
                layer_name=BoardLayer.Name,
                via_type_name=ViaType.Name,
                format_selection_id=_format_selection_id,
                coord_nm=_coord_nm,
                nm_to_mm=nm_to_mm,
                connection_errors=(KiCadConnectionError, OSError),
            )
        ),
    )

    pcb_file_inspection.register(
        mcp,
        pcb_file_inspection.PcbFileInspectionDependencies(
            service=PcbFileInspectionService(
                get_board_file=_get_pcb_file_for_sync,
                normalize_board_content=_normalize_board_content,
                parse_board_footprints=_parse_board_footprint_blocks,
                footprint_layers=_footprint_layers_from_block,
                board_file_diagnostics=_board_file_diagnostic_payload,
                edge_cuts_bounds=_edge_cuts_bounds,
                readability_report=run_pcb_readability,
            )
        ),
    )

    pcb_basic_inspection.register(
        mcp,
        pcb_basic_inspection.PcbBasicInspectionDependencies(
            service=PcbBasicInspectionService(
                get_board=get_board,
                limit_items=_limit,
                file_backed_nets=_file_backed_nets,
                file_backed_zones=_file_backed_zones,
                file_backed_layers=_file_backed_layers,
                with_pcb_diagnostics=_with_pcb_diagnostics,
                layer_name=BoardLayer.Name,
                undefined_layer=BoardLayer.BL_UNDEFINED,
                coord_nm=_coord_nm,
                nm_to_mm=nm_to_mm,
                connection_errors=(KiCadConnectionError, OSError),
            )
        ),
    )

    pcb_stackup_management.register(
        mcp,
        pcb_stackup_management.PcbStackupDependencies(
            service=PcbStackupManagementService(
                current_stackup_specs=_current_stackup_specs,
                total_stackup_thickness_mm=_total_stackup_thickness_mm,
                configured_board_file=_configured_board_file,
                board_file_diagnostics=_format_board_file_diagnostics,
                is_copper_stackup_layer=_is_copper_stackup_layer,
                write_stackup_state=_write_stackup_state,
                validate_stackup_state=_stackup_state_path,
                transactional_board_write=_transactional_board_write,
                apply_stackup_to_board=_apply_stackup_to_board,
                reload_board_after_file_sync=_reload_board_after_file_sync,
                guard_file_based_board_edit=_guard_file_based_board_edit,
                finalize_file_based_board_edit=_finalize_file_based_board_edit,
            )
        ),
    )

    _register_impedance_and_creepage_tools(mcp)

    pcb_session_inspection.register(
        mcp,
        pcb_session_inspection.PcbSessionInspectionDependencies(
            service=PcbSessionInspectionService(
                get_board=get_board,
                load_file_backed_board=_load_file_backed_board,
                format_selection_id=_format_selection_id,
                get_max_text_response_chars=lambda: get_config().max_text_response_chars,
                connection_errors=(KiCadConnectionError, OSError),
            )
        ),
    )

    _register_board_rules_tools(mcp)

    routing_mutations = _register_routing_authoring_tools(mcp)

    _register_board_graphics_tools(mcp)

    board_mutations = _register_board_mutation_tools(mcp, saved_state)
    pcb_edit_group.register(
        mcp,
        get_service=get_live_edit_service,
        get_expected_board=_configured_board_file,
        mutations=routing_mutations | board_mutations,
    )

    _register_schematic_sync_tools(mcp)

    _register_placement_automation_tools(mcp)

    _register_zone_authoring_tools(mcp)

    _register_mechanical_and_block_tools(mcp)

    _register_teardrop_tools(mcp)

    # -----------------------------------------------------------------------
    # Force-directed placement (v2.1.0)
    # -----------------------------------------------------------------------

    _register_advanced_placement_tools(mcp)

    pcb_transaction_lifecycle.register(
        mcp,
        pcb_transaction_lifecycle.PcbTransactionLifecycleDependencies(
            get_service=get_live_edit_service
        ),
    )

    pcb_groups_inspection.register(
        mcp,
        pcb_groups_inspection.PcbGroupsInspectionDependencies(
            service=PcbGroupsInspectionService(
                get_board=get_board,
                connection_errors=(KiCadConnectionError, OSError),
            )
        ),
    )

    pcb_origin_management.register(
        mcp,
        pcb_origin_management.PcbOriginDependencies(
            service=PcbOriginService(
                get_board=get_board,
                run_mutation=_run_queued_ipc_mutation,
                drill_origin=board_commands_pb2.BoardOriginType.BOT_DRILL,
                vector_from_xy=Vector2.from_xy,
                mm_to_nm=mm_to_nm,
                coord_nm=_coord_nm,
                nm_to_mm=nm_to_mm,
                connection_errors=(KiCadConnectionError, OSError),
            )
        ),
    )

    pcb_outline_file.register(
        mcp,
        pcb_outline_file.PcbOutlineFileDependencies(
            service=PcbOutlineFileService(
                board_file=_configured_board_file,
                allowed_root=lambda: get_config().workspace,
                run_cli=_run_cli,
                guard=_guard_file_based_board_edit,
                finalize=_finalize_file_based_board_edit,
            )
        ),
    )

    pcb_copper_file.register(
        mcp,
        pcb_copper_file.PcbCopperFileDependencies(
            service=PcbCopperFileService(
                board_file=_configured_board_file,
                allowed_root=lambda: get_config().workspace,
                run_cli=_run_cli,
                guard=_guard_file_based_board_edit,
                finalize=_finalize_file_based_board_edit,
            )
        ),
    )

    pcb_title_block_management.register(
        mcp,
        pcb_title_block_management.PcbTitleBlockDependencies(
            service=PcbTitleBlockService(
                get_board=get_board,
                run_mutation=_run_queued_ipc_mutation,
                connection_errors=(KiCadConnectionError, OSError),
            )
        ),
    )

    _register_placement_critique_tools(mcp)
