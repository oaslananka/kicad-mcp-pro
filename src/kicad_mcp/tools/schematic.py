"""Schematic tools with parser-based reads and transactional writes."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import re
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal, Protocol, TextIO, TypedDict, cast

import structlog
from defusedxml import ElementTree as SafeET
from mcp.server.mcpserver import MCPServer as FastMCP

from ..config import get_config
from ..connection import KiCadConnectionError, get_kicad
from ..discovery import is_numbered_duplicate_kicad_file
from ..errors import SchematicWriteUnsafeError, UnsafePathError
from ..file_formats import upgrade_generated_file
from ..library.symbol_sources import (
    configured_library,
    find_member,
    library_members,
    unpacked_library,
)
from ..models.schematic import (
    STANDARD_SYMBOL_FIELDS,
    AddLabelInput,
    AddSymbolInput,
    AddWireInput,
    PowerSymbolInput,
    UpdatePropertiesInput,
)
from ..models.visual_qa import (
    detect_field_body_intrusion,
    parse_labels,
    parse_paper_extent,
    parse_placed_symbols,
)
from ..models.visual_qa import run_visual_qa as _run_visual_qa
from ..path_safety import resolve_child_sheet, resolve_under
from ..schematic.back_annotation import SchematicBackAnnotationService
from ..schematic.basic_authoring import SchematicBasicAuthoringService
from ..schematic.circuit_compilation import (
    PreparedCircuitInputs,
    SchematicCircuitCompilationService,
)
from ..schematic.connectivity_authoring import (
    BoundingBoxLike,
    SchematicConnectivityAuthoringService,
    SchematicTargetLike,
)
from ..schematic.destructive_edit import SchematicDestructiveEditService
from ..schematic.document_settings import SchematicDocumentSettingsService
from ..schematic.hierarchy_authoring import (
    ChildSchematic,
    RootSchematic,
    SchematicHierarchyAuthoringService,
)
from ..schematic.inspection import SchematicInspectionService
from ..schematic.instance_paths import (
    find_instance_path,
    rewrite_placed_symbol_references,
    rewrite_symbol_instance_reference,
)
from ..schematic.layout_automation import (
    FunctionalDesignIntentLike,
    SchematicLayoutAutomationService,
    SchematicLike,
)
from ..schematic.layout_inspection import SchematicLayoutInspectionService
from ..schematic.lifecycle_authoring import SchematicLifecycleAuthoringService
from ..schematic.references import project_references
from ..schematic.rendering import SchematicRenderingService
from ..schematic.semantic_ir import (
    CircuitLike,
    FindingLike,
    SchematicSemanticIRService,
)
from ..schematic.sheet_pins import (
    outward_normal_for_rotation,
    parse_sheet_blocks,
)
from ..schematic.symbol_mutation import SchematicSymbolMutationService
from ..schematic.template_catalog import SchematicTemplateCatalogService
from ..schematic.template_instantiation import SchematicTemplateInstantiationService
from ..schematic.topology import SchematicTopologyService
from ..utils.cache import clear_ttl_cache
from ..utils.field_placer import FieldPlacement, FieldSpec, autoplace_fields
from ..utils.geometry import Box as GeoBox
from ..utils.geometry import body_box_from_pins, horizontal_symbol_field_justify, text_extent, union
from ..utils.schematic_roundtrip import dropped_nodes
from ..utils.schematic_router import (
    PinOrientation,
    RouterBBox,
    SchematicRouter,
    hugs_boundary,
    module_boundary_edges,
    perpendicular_crossing,
    point_on_segment,
    segments_merge,
)
from ..utils.sexpr import (
    _extract_block,
    _sexpr_string,
    _unescape_sexpr_string,
    iter_root_children,
)
from . import (
    schematic_back_annotation,
    schematic_basic_authoring,
    schematic_circuit_compilation,
    schematic_connectivity_authoring,
    schematic_destructive_edit,
    schematic_document_settings,
    schematic_hierarchy_authoring,
    schematic_inspection,
    schematic_layout_automation,
    schematic_layout_inspection,
    schematic_lifecycle_authoring,
    schematic_rendering,
    schematic_semantic_ir,
    schematic_symbol_mutation,
    schematic_template_catalog,
    schematic_template_instantiation,
    schematic_topology,
)
from .export_support import _run_cli
from .schematic_constants import (
    _SCHEMATIC_STATE_DIRNAME,
    _SHEET_MARGIN_MM,
    AUTO_LAYOUT_COLUMN_SPACING_MM,
    AUTO_LAYOUT_COLUMNS,
    AUTO_LAYOUT_ORIGIN_X_MM,
    AUTO_LAYOUT_ORIGIN_Y_MM,
    AUTO_LAYOUT_ROW_SPACING_MM,
    DEFAULT_SHEET_HEIGHT_MM,
    DEFAULT_SHEET_WIDTH_MM,
    NETLIST_LABEL_OFFSET_MM,
    NETLIST_LAYOUT_COLUMN_SPACING_MM,
    NETLIST_LAYOUT_ROW_SPACING_MM,
    NETLIST_POWER_OFFSET_MM,
    ORIGIN_PIN_POWER_SYMBOL_NAMES,
    PAPER_SIZES_MM,
    POWER_NET_NAMES,
    SCHEMATIC_GRID_MM,
    SNAP_TOLERANCE_MM,
)

# Re-export the public tool-name list (consumed by the router and tests) from the
# extracted constants module without tripping the unused-import lint.
from .schematic_constants import (
    SCHEMATIC_PUBLIC_TOOL_NAMES as SCHEMATIC_PUBLIC_TOOL_NAMES,
)

_SCHEMATIC_WRITE_LOCK = threading.RLock()
logger = structlog.get_logger(__name__)

SchematicCapabilityStatus = Literal["native", "wrapper_needed"]


class SchematicCapabilityEntry(TypedDict):
    kicad_sch_api_support: SchematicCapabilityStatus
    verified_surface: list[str]
    notes: str


_API_COMPONENT_COLLECTION_GET = "ComponentCollection.get"
_API_COMPONENT_COLLECTION_ADD = "ComponentCollection.add"
_API_SCHEMATIC_GET_NET_FOR_PIN = "Schematic.get_net_for_pin"
_API_SHEET_MANAGER_GET_SHEET_BY_NAME = "SheetManager.get_sheet_by_name"
_POWER_LIB_PREFIX = "power:"
_SEXPR_SYMBOL_OPEN = "(symbol"


SCHEMATIC_BACKEND_CAPABILITY_MATRIX: dict[str, SchematicCapabilityEntry] = {
    "sch_get_symbols": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [
            _API_COMPONENT_COLLECTION_GET,
            "ComponentCollection.filter",
            "Component.to_dict",
        ],
        "notes": (
            "kicad-sch-api exposes component collections, but the current text surface needs "
            "a compatibility wrapper."
        ),
    },
    "sch_get_wires": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": ["WireCollection.all"],
        "notes": "Wire summaries are rebuilt from the verified WireCollection API.",
    },
    "sch_get_labels": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": ["LabelCollection.all"],
        "notes": (
            "kicad-sch-api exposes local labels; compatibility readers extend that "
            "surface with global and hierarchical labels."
        ),
    },
    "sch_get_net_names": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [_API_SCHEMATIC_GET_NET_FOR_PIN, "Schematic.get_connected_pins"],
        "notes": (
            "Net-name summaries can be rebuilt from pin connectivity helpers, but require "
            "a compatibility wrapper."
        ),
    },
    "sch_add_symbol": {
        "kicad_sch_api_support": "native",
        "verified_surface": [_API_COMPONENT_COLLECTION_ADD],
        "notes": "Component placement maps directly to ComponentCollection.add().",
    },
    "sch_add_wire": {
        "kicad_sch_api_support": "native",
        "verified_surface": ["Schematic.add_wire"],
        "notes": "Straight wire creation exists directly in the verified public API.",
    },
    "sch_add_label": {
        "kicad_sch_api_support": "native",
        "verified_surface": ["Schematic.add_label"],
        "notes": "Local label creation exists directly in the verified public API.",
    },
    "sch_add_power_symbol": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [_API_COMPONENT_COLLECTION_ADD],
        "notes": (
            "Power symbols can be added as components, but hidden reference/value formatting "
            "needs a wrapper."
        ),
    },
    "sch_add_bus": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [],
        "notes": "Bus creation remains a compatibility wrapper around the KiCad file format.",
    },
    "sch_add_bus_wire_entry": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [],
        "notes": "Bus-entry creation remains a compatibility wrapper around the KiCad file format.",
    },
    "sch_add_no_connect": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [],
        "notes": "No-connect markers remain a compatibility wrapper around the KiCad file format.",
    },
    "sch_add_missing_junctions": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [],
        "notes": "Missing schematic junctions are repaired from file-level wire geometry.",
    },
    "sch_update_properties": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [_API_COMPONENT_COLLECTION_GET, "Component.set_property"],
        "notes": (
            "Property updates are supported through component objects, but the current tool "
            "contract needs a wrapper."
        ),
    },
    "sch_build_circuit": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [
            "create_schematic",
            _API_COMPONENT_COLLECTION_ADD,
            "Schematic.add_wire",
            "Schematic.add_label",
        ],
        "notes": (
            "Circuit construction can be rebuilt on top of verified primitives, but "
            "auto-layout and formatting require a wrapper."
        ),
    },
    "sch_get_pin_positions": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [
            "Component.get_pin_position",
            "Schematic.list_component_pins",
            "get_symbol_info",
        ],
        "notes": (
            "Pin positions are available through component and symbol helpers, but the "
            "current library-oriented contract needs a wrapper."
        ),
    },
    "sch_check_power_flags": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [
            "Schematic.run_erc",
            "Schematic.validate",
            "Schematic.get_validation_summary",
        ],
        "notes": (
            "Power-flag analysis can be derived from ERC/validation output, but there is "
            "no direct one-shot helper."
        ),
    },
    "sch_annotate": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": ["ComponentCollection.all", _API_COMPONENT_COLLECTION_GET],
        "notes": "Annotation remains a deterministic wrapper built on top of component metadata.",
    },
    "sch_reload": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": ["KiCad IPC reload helper outside kicad-sch-api"],
        "notes": (
            "Reload is a KiCad IPC concern and will remain a wrapper around the active "
            "editor/session."
        ),
    },
    "sch_live_preview": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [
            "kicad-cli sch export svg",
            "KiCad IPC reload helper outside kicad-sch-api",
        ],
        "notes": (
            "Live preview is an opt-in polling wrapper over file signatures, safe PNG "
            "rendering, and optional KiCad reload; it is intentionally not a blind "
            "GUI hot-reload."
        ),
    },
    "sch_create_sheet": {
        "kicad_sch_api_support": "native",
        "verified_surface": ["Schematic.add_sheet", "create_schematic", "Schematic.save"],
        "notes": "Child sheet creation maps directly to the verified sheet manager helpers.",
    },
    "sch_add_hierarchical_label": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": ["Schematic.add_hierarchical_label"],
        "notes": (
            "The public API can create hierarchical labels, but the wrapper preserves "
            "shape and formatting compatibility."
        ),
    },
    "sch_add_global_label": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": ["Schematic.add_global_label"],
        "notes": (
            "The public API can create global labels, but the wrapper preserves shape "
            "and formatting compatibility."
        ),
    },
    "sch_list_sheets": {
        "kicad_sch_api_support": "native",
        "verified_surface": [
            "SheetManager.get_sheet_hierarchy",
            _API_SHEET_MANAGER_GET_SHEET_BY_NAME,
        ],
        "notes": "Sheet listing is available directly from the verified sheet manager APIs.",
    },
    "sch_get_sheet_info": {
        "kicad_sch_api_support": "native",
        "verified_surface": [_API_SHEET_MANAGER_GET_SHEET_BY_NAME],
        "notes": (
            "Detailed sheet metadata is available directly from SheetManager.get_sheet_by_name()."
        ),
    },
    "sch_route_wire_between_pins": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": ["Schematic.add_wire_between_pins", "Component.get_pin_position"],
        "notes": (
            "Pin-to-pin routing is exposed in kicad-sch-api, but the wrapper keeps the "
            "current Manhattan-routing contract deterministic."
        ),
    },
    "sch_get_connectivity_graph": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [
            "Schematic.get_connected_pins",
            _API_SCHEMATIC_GET_NET_FOR_PIN,
            "WireCollection.all",
        ],
        "notes": (
            "Connectivity summaries are composed from verified wire and component helpers "
            "to match the existing textual MCP surface."
        ),
    },
    "sch_trace_net": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [
            _API_SCHEMATIC_GET_NET_FOR_PIN,
            "SheetManager.get_sheet_hierarchy",
            _API_SHEET_MANAGER_GET_SHEET_BY_NAME,
        ],
        "notes": (
            "Net tracing uses verified sheet metadata plus compatibility parsing to report "
            "cross-sheet matches."
        ),
    },
    "sch_auto_place_symbols": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [_API_COMPONENT_COLLECTION_GET, "Component.move", "Schematic.save"],
        "notes": (
            "Auto-placement is implemented as a deterministic wrapper around component "
            "move helpers."
        ),
    },
    "sch_autoplace_fields": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [_API_COMPONENT_COLLECTION_GET],
        "notes": (
            "Reference/Value field auto-placement is a deterministic S-expression "
            "wrapper; kicad-sch-api does not expose KiCad's autoplace_fields."
        ),
    },
    "sch_fix_readability": {
        "kicad_sch_api_support": "wrapper_needed",
        "verified_surface": [_API_COMPONENT_COLLECTION_GET],
        "notes": (
            "Closed-loop readability fixer orchestrating headless visual-QA, field "
            "auto-placement, and sheet resizing; no direct kicad-sch-api surface."
        ),
    },
}


class _SchematicBackendAdapter(Protocol):
    name: str
    capability_matrix: dict[str, SchematicCapabilityEntry]

    def parse_schematic_file(self, sch_file: Path) -> dict[str, Any]:
        raise NotImplementedError

    def transactional_write(self, mutator: Callable[[str], str]) -> str:
        raise NotImplementedError

    def update_symbol_property(self, reference: str, field: str, value: str) -> str:
        raise NotImplementedError

    def reload_schematic(self) -> str:
        raise NotImplementedError


class _PointLike(Protocol):
    x: float
    y: float


class _PlacedComponentLike(Protocol):
    lib_id: str
    reference: str
    value: str
    footprint: str
    position: _PointLike
    rotation: float
    _data: object

    def set_property(self, name: str, value: str) -> object:
        raise NotImplementedError

    def move(self, x: float, y: float) -> object:
        raise NotImplementedError


class _ComponentCollectionLike(Protocol):
    def all(self) -> Iterable[_PlacedComponentLike]:
        raise NotImplementedError

    def get(self, reference: str) -> _PlacedComponentLike | None:
        raise NotImplementedError


class _LabelLike(Protocol):
    text: str
    position: _PointLike
    rotation: float


class _LabelCollectionLike(Protocol):
    def all(self) -> Iterable[_LabelLike]:
        raise NotImplementedError


class _WireLike(Protocol):
    start: _PointLike
    end: _PointLike


class _WireCollectionLike(Protocol):
    def all(self) -> Iterable[_WireLike]:
        raise NotImplementedError


class _SheetManagerLike(Protocol):
    def get_sheet_hierarchy(self) -> dict[str, Any]:
        raise NotImplementedError

    def get_sheet_by_name(self, name: str) -> dict[str, Any] | None:
        raise NotImplementedError


class _LoadedSchematicLike(Protocol):
    components: _ComponentCollectionLike
    labels: _LabelCollectionLike
    wires: _WireCollectionLike
    sheets: _SheetManagerLike

    def add_sheet(
        self,
        name: str,
        filename: str,
        position: tuple[float, float],
        size: tuple[float, float],
        stroke_width: float | None = None,
        stroke_type: str = "solid",
        project_name: str | None = None,
        page_number: str | None = None,
        uuid: str | None = None,
    ) -> str:
        raise NotImplementedError

    def save(self, file_path: Path | str | None = None, preserve_format: bool = True) -> object:
        raise NotImplementedError


def _load_kicad_schematic(sch_file: Path) -> _LoadedSchematicLike:
    from kicad_sch_api import load_schematic

    return cast(_LoadedSchematicLike, load_schematic(str(sch_file)))


def _load_hierarchy_schematic(sch_file: Path) -> RootSchematic:
    return cast(RootSchematic, _load_kicad_schematic(sch_file))


def _resolve_create_schematic() -> Callable[[str], ChildSchematic]:
    from kicad_sch_api import create_schematic

    return cast(Callable[[str], ChildSchematic], create_schematic)


def _component_unit(component: _PlacedComponentLike) -> int:
    return int(getattr(getattr(component, "_data", None), "unit", 1) or 1)


def _component_to_symbol_dict(component: _PlacedComponentLike) -> dict[str, Any]:
    return {
        "lib_id": str(component.lib_id),
        "reference": str(component.reference),
        "value": str(component.value),
        "footprint": str(component.footprint or ""),
        # The kicad-sch-api SchematicSymbol models in_bom/on_board but not the
        # native dnp flag, so dnp is recovered from the file by callers that
        # need it (see native_population_flags).
        "dnp": bool(getattr(getattr(component, "_data", None), "dnp", False)),
        "in_bom": bool(getattr(component, "in_bom", True)),
        "x": round(float(component.position.x), 4),
        "y": round(float(component.position.y), 4),
        "rotation": int(round(float(component.rotation))),
        "unit": _component_unit(component),
    }


def _api_labels(schematic: _LoadedSchematicLike) -> list[dict[str, Any]]:
    labels: list[dict[str, Any]] = []
    for label in cast(list[_LabelLike], list(schematic.labels.all())):
        labels.append(
            {
                "name": str(label.text),
                "x": round(float(label.position.x), 4),
                "y": round(float(label.position.y), 4),
                "rotation": int(round(float(getattr(label, "rotation", 0.0) or 0.0))),
            }
        )
    return labels


def _api_components_by_power_flag(
    components: list[_PlacedComponentLike], power_flags: dict[str, bool]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    symbols: list[dict[str, Any]] = []
    power_symbols: list[dict[str, Any]] = []
    for component in components:
        parsed = _component_to_symbol_dict(component)
        # The embedded power flag also covers nonstandard power libraries.
        is_power = power_flags.get(parsed["lib_id"])
        if is_power is None:
            is_power = parsed["lib_id"].startswith(_POWER_LIB_PREFIX)
        if is_power:
            power_symbols.append(parsed)
        else:
            symbols.append(parsed)
    return symbols, power_symbols


def _merged_api_schematic_wires(
    api_wires: list[_WireLike], compatibility_wires: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    wires: list[dict[str, Any]] = []
    compatibility_lookup = {
        _wire_signature(wire["x1"], wire["y1"], wire["x2"], wire["y2"]): wire
        for wire in compatibility_wires
    }
    seen_wire_signatures: set[tuple[tuple[float, float], tuple[float, float]]] = set()
    for wire in api_wires:
        parsed_wire = {
            "x1": round(float(wire.start.x), 4),
            "y1": round(float(wire.start.y), 4),
            "x2": round(float(wire.end.x), 4),
            "y2": round(float(wire.end.y), 4),
        }
        signature = _wire_signature(
            parsed_wire["x1"], parsed_wire["y1"], parsed_wire["x2"], parsed_wire["y2"]
        )
        seen_wire_signatures.add(signature)
        compatibility_wire = compatibility_lookup.get(signature)
        if compatibility_wire is not None and compatibility_wire.get("uuid"):
            parsed_wire["uuid"] = compatibility_wire["uuid"]
        wires.append(parsed_wire)
    for compat_wire in compatibility_wires:
        signature = _wire_signature(
            compat_wire["x1"], compat_wire["y1"], compat_wire["x2"], compat_wire["y2"]
        )
        if signature not in seen_wire_signatures:
            wires.append(compat_wire)
    return wires


@dataclass(frozen=True)
class _KicadSchApiBackend:
    name: str = "kicad_sch_api"
    capability_matrix: dict[str, SchematicCapabilityEntry] = field(
        default_factory=lambda: deepcopy(SCHEMATIC_BACKEND_CAPABILITY_MATRIX)
    )

    def parse_schematic_file(self, sch_file: Path) -> dict[str, Any]:
        try:
            schematic = _load_kicad_schematic(sch_file)
        except Exception as exc:
            raise RuntimeError(
                f"Could not load schematic '{sch_file}' through kicad-sch-api."
            ) from exc

        compatibility = _read_schematic_compatibility_data(sch_file)

        try:
            symbols, power_symbols = _api_components_by_power_flag(
                cast(list[_PlacedComponentLike], list(schematic.components.all())),
                cast(dict[str, bool], compatibility["lib_symbol_power_flags"]),
            )

            labels = compatibility["labels"]
            seen_labels = {
                (
                    label["name"],
                    round(float(label["x"]), 4),
                    round(float(label["y"]), 4),
                    int(label["rotation"]),
                )
                for label in labels
            }
            for label in _api_labels(schematic):
                key = (
                    label["name"],
                    round(float(label["x"]), 4),
                    round(float(label["y"]), 4),
                    int(label["rotation"]),
                )
                if key not in seen_labels:
                    labels.append(label)

            wires = _merged_api_schematic_wires(
                cast(list[_WireLike], list(schematic.wires.all())),
                list(cast(list[dict[str, Any]], compatibility["wires"])),
            )

            return {
                "uuid": compatibility["uuid"],
                "symbols": symbols,
                "power_symbols": power_symbols,
                "wires": wires,
                "labels": labels,
                "buses": compatibility["buses"],
            }
        except Exception as exc:
            logger.debug(
                "schematic_backend_parse_failed",
                schematic_file=str(sch_file),
                error=str(exc),
            )
            raise RuntimeError(f"Could not parse schematic '{sch_file}'.") from exc

    def transactional_write(self, mutator: Callable[[str], str]) -> str:
        return _transactional_write_to_schematic(mutator)

    def update_symbol_property(self, reference: str, field: str, value: str) -> str:
        _ = self
        return _update_symbol_property_text_fallback(reference, field, value)

    def reload_schematic(self) -> str:
        return _reload_schematic_via_ipc()


_SCHEMATIC_BACKENDS: dict[str, _SchematicBackendAdapter] = {
    "kicad_sch_api": cast(_SchematicBackendAdapter, _KicadSchApiBackend()),
}
_DEFAULT_SCHEMATIC_BACKEND = "kicad_sch_api"


def get_schematic_backend() -> _SchematicBackendAdapter:
    """Return the currently active schematic backend adapter."""
    return _SCHEMATIC_BACKENDS[_DEFAULT_SCHEMATIC_BACKEND]


_SCHEMATIC_EXTENSION = ".kicad_sch"


@dataclass(frozen=True)
class _SchematicTarget:
    path: Path
    is_root: bool
    description: str


def _format_target_detail(target: _SchematicTarget) -> str:
    kind = "root" if target.is_root else "child"
    return f"Target schematic ({kind}): {target.path}"


def _available_sheet_names(root_schematic: Path) -> list[str]:
    return [name for name, _ in _iter_child_sheet_paths(root_schematic)]


def _resolve_target_by_file(sheet_file: str, project_root: Path, root: Path) -> _SchematicTarget:
    target = resolve_under(project_root, sheet_file).resolve()
    if target.suffix != _SCHEMATIC_EXTENSION:
        raise ValueError("sheet_file must point to a .kicad_sch file.")
    if not target.exists():
        raise ValueError(f"Target schematic file does not exist: {target}")
    return _SchematicTarget(
        path=target,
        is_root=target == root,
        description="root" if target == root else "child",
    )


def _resolve_target_by_name(sheet: str, project_root: Path, root: Path) -> _SchematicTarget:
    discovered = _iter_child_sheet_paths(root)
    matches = [
        (name, path.resolve())
        for name, path in discovered
        if name == sheet or name.rsplit("/", 1)[-1] == sheet
    ]
    if not matches:
        available = ", ".join(_available_sheet_names(root)) or "(none)"
        raise ValueError(f"Sheet '{sheet}' was not found. Available sheets: {available}")
    if len(matches) > 1:
        available = ", ".join(name for name, _ in matches)
        raise ValueError(f"Sheet '{sheet}' is ambiguous. Matching sheets: {available}")
    name, target = matches[0]
    if not target.exists():
        raise ValueError(f"Sheet '{name}' points to missing file: {target}")
    resolve_under(project_root, target)
    return _SchematicTarget(path=target, is_root=target == root, description=name)


def _resolve_schematic_target(
    sheet: str | None = None,
    sheet_file: str | None = None,
) -> _SchematicTarget:
    """Resolve an optional child-sheet target for file-backed tools."""
    if sheet and sheet_file:
        raise ValueError("Use only one of sheet or sheet_file.")

    root = _get_schematic_file().resolve()
    cfg = get_config()
    project_root = (cfg.project_dir or root.parent).resolve()

    if sheet_file:
        return _resolve_target_by_file(sheet_file, project_root, root)
    if sheet:
        return _resolve_target_by_name(sheet, project_root, root)
    return _SchematicTarget(path=root, is_root=True, description="root")


def new_uuid() -> str:
    """Create a KiCad UUID string."""
    return str(uuid.uuid4())


def _hierarchy_root_file() -> Path | None:
    """Return the project's top-level schematic, even when a child sheet is active."""
    cfg = get_config()
    if cfg.project_file is not None:
        candidate = cfg.project_file.with_suffix(_SCHEMATIC_EXTENSION)
        if candidate.exists():
            return candidate
    if cfg.sch_file is not None and cfg.sch_file.exists():
        return cfg.sch_file
    return None


def _symbol_instance_path(target: Path) -> str | None:
    """Return the hierarchical instance path for symbols written into ``target``."""
    root = _hierarchy_root_file()
    return None if root is None else find_instance_path(root, target)


_STRING_PATTERN = r'"((?:\\.|[^"\\])*)"'
_FLOAT_PATTERN = r"-?\d+(?:\.\d+)?"

# Property used to record why a component is marked Do Not Populate.
DNP_REASON_PROPERTY = "DNP Reason"


def _snap_schematic_coord(value: float) -> float:
    snapped = round(round(value / SCHEMATIC_GRID_MM) * SCHEMATIC_GRID_MM, 4)
    return 0.0 if abs(snapped) < SNAP_TOLERANCE_MM else snapped


def _snap_point(x: float, y: float, enabled: bool) -> tuple[float, float]:
    if not enabled:
        return x, y
    return _snap_schematic_coord(x), _snap_schematic_coord(y)


def _snap_line(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    enabled: bool,
) -> tuple[float, float, float, float]:
    if not enabled:
        return x1, y1, x2, y2
    return (
        _snap_schematic_coord(x1),
        _snap_schematic_coord(y1),
        _snap_schematic_coord(x2),
        _snap_schematic_coord(y2),
    )


def _snap_notice(original: tuple[float, ...], snapped: tuple[float, ...]) -> str:
    if all(
        abs(before - after) <= SNAP_TOLERANCE_MM
        for before, after in zip(original, snapped, strict=True)
    ):
        return ""
    return f"Grid snap: {original} -> {snapped}"


def _fmt_mm(value: float) -> str:
    rounded = round(value, 4)
    if abs(rounded) < SNAP_TOLERANCE_MM:
        rounded = 0.0
    formatted = f"{rounded:.4f}".rstrip("0").rstrip(".")
    return formatted or "0"


def _auto_layout_point(index: int) -> tuple[float, float]:
    column = index % AUTO_LAYOUT_COLUMNS
    row = index // AUTO_LAYOUT_COLUMNS
    return (
        AUTO_LAYOUT_ORIGIN_X_MM + (column * AUTO_LAYOUT_COLUMN_SPACING_MM),
        AUTO_LAYOUT_ORIGIN_Y_MM + (row * AUTO_LAYOUT_ROW_SPACING_MM),
    )


# ---------------------------------------------------------------------------
# Spatial awareness helpers (v2.1.0)
# ---------------------------------------------------------------------------

# Approximate bounding box half-sizes for common symbol categories (mm).
# These are heuristic estimates; KiCad doesn't expose symbol extents via the
# file-level API, so we size conservatively.
_SYMBOL_HALF_W_MM = 10.16  # ~4 pins wide  (2 × 2.54 × 2)
_SYMBOL_HALF_H_MM = 7.62  # ~3 pins tall


@dataclass(frozen=True)
class BBox:
    """Axis-aligned schematic obstacle bounds in millimetres."""

    x_min: float
    y_min: float
    x_max: float
    y_max: float

    def padded(self, amount_mm: float) -> BBox:
        return BBox(
            self.x_min - amount_mm,
            self.y_min - amount_mm,
            self.x_max + amount_mm,
            self.y_max + amount_mm,
        )


# ---------------------------------------------------------------------------
# Footprint validation (v2.1.1)
# ---------------------------------------------------------------------------

# KiCad system footprint search paths (platform-ordered)
_KICAD_FP_SEARCH_PATHS: list[Path] = [
    Path("C:/Program Files/KiCad/10.0/share/kicad/footprints"),
    Path("C:/Program Files/KiCad/9.0/share/kicad/footprints"),
    Path("C:/Program Files/KiCad/8.0/share/kicad/footprints"),
    Path("/usr/share/kicad/footprints"),
    Path("/usr/local/share/kicad/footprints"),
    Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints"),
]


def _fp_search_roots() -> list[Path]:
    """Return existing KiCad footprint roots (system + project custom)."""
    roots = [p for p in _KICAD_FP_SEARCH_PATHS if p.exists()]
    # Also check project-local .pretty dirs
    try:
        cfg = get_config()
        if cfg.project_dir:
            for pretty in cfg.project_dir.rglob("*.pretty"):
                if pretty.is_dir():
                    roots.append(pretty.parent)
    except Exception as exc:
        logger.debug("footprint_search_roots_failed", error=str(exc))
    return roots


def _validate_footprint(footprint: str) -> str | None:
    """Return a warning string if the footprint cannot be found in any known library.

    Returns None if the footprint is valid (or empty/not provided).
    Format expected: ``LibraryName:FootprintName``
    """
    if not footprint or ":" not in footprint:
        if footprint:
            return (
                f"Footprint '{footprint}' has invalid format — expected 'Library:Name'. "
                "Symbol was placed but footprint assignment may fail in KiCad."
            )
        return None

    lib, name = footprint.split(":", 1)
    roots = _fp_search_roots()
    if not roots:
        return None  # Can't validate without knowing the path — don't block

    for root in roots:
        candidate = root / f"{lib}.pretty" / f"{name}.kicad_mod"
        if candidate.exists():
            return None  # Found — valid

    # Not found anywhere; suggest closest alternative
    suggestions: list[str] = []
    for root in roots:
        lib_dir = root / f"{lib}.pretty"
        if lib_dir.exists():
            # Library exists but footprint name wrong — suggest similar names
            mods = list(lib_dir.glob("*.kicad_mod"))
            name_lower = name.lower()
            close = [m.stem for m in mods if name_lower in m.stem.lower()][:3]
            if close:
                suggestions = [f"{lib}:{s}" for s in close]
            break

    hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
    return (
        f"WARNING: Footprint '{footprint}' not found in KiCad library.{hint} "
        "Symbol placed — fix footprint in KiCad Properties dialog."
    )


# ---------------------------------------------------------------------------
# Functional category classifier (v2.1.1)
# ---------------------------------------------------------------------------

# Zone layout — (start_col, start_row) for each functional group.
#
# A4 landscape = 297 × 210 mm.  Usable columns with origin=50.8 and
# spacing=25.4: (297 - 50.8 - 15 margin) / 25.4 ≈ 9.1 → max col 8.
# Usable rows: (210 - 50.8 - 15) / 17.78 ≈ 8.1 → max row 7.
# All zones start at col ≤ 6 so they (+ max 3 sub-cols) stay within col 8.
#
#   col →    0-2          3-5          6-8
#   row 0:   connectors   MCU          UI / LED / SW
#   row 3:   power IC     sensors/IC   protection
#   row 5:   power pass   passives     transistors / filter
#   row 7:   test points  ---          ---
_FUNCTIONAL_ZONES: dict[str, tuple[int, int]] = {
    "connector": (0, 0),  # Left — connectors, headers
    "mcu": (3, 0),  # Centre-left — main processor
    "ui": (6, 0),  # Right — LED, buzzer, button, switch
    "power_ic": (0, 3),  # Left-mid — LDO, buck, PMU
    "sensor": (3, 3),  # Centre-mid — sensors
    "ic": (3, 3),  # Generic IC — shares sensor zone
    "protection": (6, 3),  # Right-mid — ESD, TVS, fuse, diode
    "power_pass": (0, 5),  # Left-lower — bulk caps, ferrite, input
    "passive_cap": (2, 5),  # Lower-centre-left — decoupling caps
    "passive_res": (4, 5),  # Lower-centre — resistors
    "transistor": (6, 5),  # Right-lower — MOSFET, BJT
    "filter": (6, 6),  # Right-bottom — ferrite, LC filter
    "testpoint": (0, 7),  # Bottom-left — test points
    "misc": (5, 7),  # Bottom-right — anything else
}

# Maximum sub-columns per zone before wrapping to the next sub-row within it.
_ZONE_MAX_COLS = 3


_PREFIX_CATEGORY_MAP: dict[str, str] = {
    "J": "connector",
    "CN": "connector",
    "P": "connector",
    "X": "connector",
    "SV": "connector",
    "TP": "testpoint",
    "TEST": "testpoint",
    "SW": "ui",
    "BTN": "ui",
    "BT": "ui",
    "S": "ui",
    "LED": "ui",
    "D_LED": "ui",
    "BZ": "ui",
    "SP": "ui",
    "LS": "ui",
    "F": "protection",
    "FU": "protection",
    "FB": "filter",
    "L": "filter",
    "FL": "filter",
    "C": "passive_cap",
    "R": "passive_res",
    "Q": "transistor",
    "T": "transistor",
    "D": "protection",
}

_MCU_KEYWORDS: tuple[str, ...] = ("ESP32", "STM32", "ATMEGA", "NRF5", "RP2", "PIC", "RF_MODULE")
_SENSOR_KEYWORDS: tuple[str, ...] = (
    "SENSOR",
    "ADXL",
    "BME",
    "BMP",
    "BMI",
    "MPU",
    "ICM",
    "LIS",
    "VEML",
    "OPT",
    "SPH",
    "ICS",
)
_POWER_IC_LIB_KEYWORDS: tuple[str, ...] = (
    "REGUL",
    "LDO",
    "BUCK",
    "BOOST",
    "AP2112",
    "AMS",
    "MIC55",
    "AP3",
    "TPS",
    "LM",
    "XC6",
)
_POWER_IC_VAL_KEYWORDS: tuple[str, ...] = (
    "LDO",
    "REGUL",
    "AP2112",
    "AMS1117",
    "LM317",
    "XC6",
)
_PROTECTION_LIB_KEYWORDS: tuple[str, ...] = ("PROTECTION", "USBLC", "PRTR", "ESD")


def _classify_ic_symbol(lib_up: str, val_up: str) -> str:
    if any(k in lib_up for k in _MCU_KEYWORDS):
        return "mcu"
    if any(k in lib_up for k in _SENSOR_KEYWORDS):
        return "sensor"
    if any(k in lib_up for k in _POWER_IC_LIB_KEYWORDS) or any(
        k in val_up for k in _POWER_IC_VAL_KEYWORDS
    ):
        return "power_ic"
    if any(k in lib_up for k in _PROTECTION_LIB_KEYWORDS):
        return "protection"
    return "ic"


def _classify_symbol(ref: str, value: str, lib_id: str) -> str:
    """Return a functional category string for a symbol."""
    prefix = "".join(c for c in ref if c.isalpha()).upper().rstrip("0123456789")
    category = _PREFIX_CATEGORY_MAP.get(prefix)
    if category is not None:
        return category
    if prefix == "U":
        return _classify_ic_symbol(lib_id.upper(), value.upper())
    return "misc"


def _estimate_occupied_cells(
    symbols: list[dict[str, Any]],
    cell_w: float = AUTO_LAYOUT_COLUMN_SPACING_MM,
    cell_h: float = AUTO_LAYOUT_ROW_SPACING_MM,
) -> set[tuple[int, int]]:
    """Return the set of grid cells already occupied by placed symbols.

    Each symbol is assumed to occupy a rectangle of cell_w × cell_h mm
    centred on its (x, y) position.  We mark the grid cell of the centre
    plus the four neighbouring cells as occupied to give a clearance buffer.
    """
    occupied: set[tuple[int, int]] = set()
    for sym in symbols:
        x = sym.get("x", sym.get("x_mm", 0.0))
        y = sym.get("y", sym.get("y_mm", 0.0))
        if x is None or y is None:
            continue
        col = int(round((float(x) - AUTO_LAYOUT_ORIGIN_X_MM) / cell_w))
        row = int(round((float(y) - AUTO_LAYOUT_ORIGIN_Y_MM) / cell_h))
        for dc in (-1, 0, 1):
            for dr in (-1, 0, 1):
                occupied.add((col + dc, row + dr))
    return occupied


def _sheet_usable_cols(
    paper: str = "A4",
    cell_w: float = AUTO_LAYOUT_COLUMN_SPACING_MM,
) -> int:
    """Return the max column index that fits inside the given paper size."""
    w, _ = PAPER_SIZES_MM.get(paper, PAPER_SIZES_MM["A4"])
    usable_w = w - AUTO_LAYOUT_ORIGIN_X_MM - _SHEET_MARGIN_MM
    return max(1, int(usable_w / cell_w))


def _sheet_usable_rows(
    paper: str = "A4",
    cell_h: float = AUTO_LAYOUT_ROW_SPACING_MM,
) -> int:
    """Return the max row index that fits inside the given paper size."""
    _, h = PAPER_SIZES_MM.get(paper, PAPER_SIZES_MM["A4"])
    usable_h = h - AUTO_LAYOUT_ORIGIN_Y_MM - _SHEET_MARGIN_MM
    return max(1, int(usable_h / cell_h))


# Standard ISO-A landscape ladder, smallest first. Auto-layout climbs this ladder
# when a circuit does not fit the current sheet so generated symbols never spill
# past the sheet boundary (the off-sheet defect `sch_visual_qa` reports).
_PAPER_LADDER: tuple[str, ...] = ("A4", "A3", "A2", "A1", "A0")


def _paper_capacity_rows(
    paper: str,
    *,
    cell_w: float = AUTO_LAYOUT_COLUMN_SPACING_MM,
    cell_h: float = AUTO_LAYOUT_ROW_SPACING_MM,
) -> tuple[int, int]:
    """Return ``(usable_cols, usable_rows)`` for a paper at a given cell pitch."""
    return _sheet_usable_cols(paper, cell_w), _sheet_usable_rows(paper, cell_h)


def _ladder_cap_index(max_paper: str | None) -> int:
    """Return the ladder index the auto-layout climb may not exceed.

    ``max_paper=None`` means "no cap" (the historical unbounded behaviour) and
    yields the largest ladder entry. Any other value must be a known ladder
    entry; validation is the caller's responsibility (see
    ``_prepare_build_circuit_inputs``).
    """
    if max_paper is None:
        return len(_PAPER_LADDER) - 1
    try:
        return _PAPER_LADDER.index(max_paper)
    except ValueError as exc:
        raise ValueError(
            f"Invalid max_paper {max_paper!r}. Expected one of {', '.join(_PAPER_LADDER)} or None."
        ) from exc


def select_paper_for_capacity(
    required_rows: int,
    *,
    start_paper: str = "A4",
    max_paper: str | None = None,
    cell_w: float = AUTO_LAYOUT_COLUMN_SPACING_MM,
    cell_h: float = AUTO_LAYOUT_ROW_SPACING_MM,
) -> str:
    """Return the smallest standard paper (>= ``start_paper``) holding ``required_rows``.

    Never downsizes below ``start_paper`` so an explicit large sheet is preserved.
    The climb never grows the sheet beyond ``max_paper``: if ``required_rows`` does
    not fit at the cap, the cap is returned and callers place multi-column /
    multi-row within it rather than climbing higher. ``max_paper=None`` restores
    the historical unbounded climb (largest ladder entry is the effective cap).
    """
    start = start_paper if start_paper in _PAPER_LADDER else "A4"
    start_index = _PAPER_LADDER.index(start)
    cap_index = max(start_index, _ladder_cap_index(max_paper))
    for paper in _PAPER_LADDER[start_index : cap_index + 1]:
        _, usable_rows = _paper_capacity_rows(paper, cell_w=cell_w, cell_h=cell_h)
        if usable_rows >= required_rows:
            return paper
    return _PAPER_LADDER[cap_index]


def _read_sheet_paper(sch_file: Path) -> str:
    """Read the paper size keyword from a .kicad_sch file, defaulting to 'A4'."""
    try:
        text = sch_file.read_text(encoding="utf-8", errors="replace")
        m = re.search(r'\(paper\s+"([^"]+)"', text)
        if m:
            return m.group(1)
    except Exception as exc:
        logger.debug("sheet_paper_parse_failed", error=str(exc))
    return "A4"


def _read_sheet_paper_declaration(sch_file: Path) -> str:
    """Read the full paper declaration from a schematic, including User dimensions."""
    try:
        text = sch_file.read_text(encoding="utf-8", errors="replace")
        match = re.search(r'\(paper\s+"[^"]+"(?:\s+[\d.]+\s+[\d.]+)?\)', text)
        if match:
            return match.group(0)
    except Exception as exc:
        logger.debug("sheet_paper_declaration_parse_failed", error=str(exc))
    return '(paper "A4")'


def _symbol_bbox_bounds(symbol: dict[str, Any]) -> tuple[float, float, float, float]:
    """Estimate a symbol bounding box and widen it to include routed pin tips."""
    x = float(symbol.get("x", symbol.get("x_mm", 0.0)) or 0.0)
    y = float(symbol.get("y", symbol.get("y_mm", 0.0)) or 0.0)
    x_min = x - _SYMBOL_HALF_W_MM
    y_min = y - _SYMBOL_HALF_H_MM
    x_max = x + _SYMBOL_HALF_W_MM
    y_max = y + _SYMBOL_HALF_H_MM

    lib_id = str(symbol.get("lib_id", "") or "")
    if not lib_id:
        return x_min, y_min, x_max, y_max

    try:
        library, symbol_name = _split_lib_id(lib_id)
    except ValueError:
        return x_min, y_min, x_max, y_max

    try:
        rotation = int(round(float(symbol.get("rotation", 0.0) or 0.0)))
        unit = int(symbol.get("unit", 1) or 1)
    except (TypeError, ValueError):
        return x_min, y_min, x_max, y_max

    try:
        pins = get_pin_positions(
            library=library,
            symbol_name=symbol_name,
            sym_x=x,
            sym_y=y,
            rotation=rotation,
            unit=unit,
        )
    except (OSError, ValueError) as exc:
        logger.debug("symbol_bbox_pin_lookup_failed", lib_id=lib_id, error=str(exc))
        return x_min, y_min, x_max, y_max
    if not pins:
        return x_min, y_min, x_max, y_max

    pin_xs = [point[0] for point in pins.values()]
    pin_ys = [point[1] for point in pins.values()]
    return (
        min(x_min, min(pin_xs)),
        min(y_min, min(pin_ys)),
        max(x_max, max(pin_xs)),
        max(y_max, max(pin_ys)),
    )


def _normalize_keepout_region(
    region: tuple[float, float, float, float],
) -> tuple[float, float, float, float]:
    x1, y1, x2, y2 = region
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


def _keepout_occupied_cells(
    keepout_regions: list[tuple[float, float, float, float]],
    *,
    cell_w: float,
    cell_h: float,
) -> set[tuple[int, int]]:
    """Map rectangular keepouts to blocked grid cells for placement search."""
    blocked: set[tuple[int, int]] = set()
    for region in keepout_regions:
        x_min, y_min, x_max, y_max = _normalize_keepout_region(region)
        start_col = int(math.floor((x_min - _SYMBOL_HALF_W_MM - AUTO_LAYOUT_ORIGIN_X_MM) / cell_w))
        end_col = int(math.ceil((x_max + _SYMBOL_HALF_W_MM - AUTO_LAYOUT_ORIGIN_X_MM) / cell_w))
        start_row = int(math.floor((y_min - _SYMBOL_HALF_H_MM - AUTO_LAYOUT_ORIGIN_Y_MM) / cell_h))
        end_row = int(math.ceil((y_max + _SYMBOL_HALF_H_MM - AUTO_LAYOUT_ORIGIN_Y_MM) / cell_h))
        for col in range(start_col, end_col + 1):
            for row in range(start_row, end_row + 1):
                blocked.add((col, row))
    return blocked


def _next_free_cell(
    occupied: set[tuple[int, int]],
    cell_w: float = AUTO_LAYOUT_COLUMN_SPACING_MM,
    cell_h: float = AUTO_LAYOUT_ROW_SPACING_MM,
    start_col: int = 0,
    start_row: int = 0,
    max_cols: int | None = None,
    paper: str = "A4",
) -> tuple[float, float]:
    """Return the (x_mm, y_mm) of the next unoccupied grid cell.

    Scans row-major order starting at (start_col, start_row).
    Column count is clamped to the usable width of ``paper`` so symbols
    never overflow the sheet boundary.
    """
    if max_cols is None:
        max_cols = _sheet_usable_cols(paper, cell_w)

    col, row = start_col, start_row
    # Safety: if start_col is beyond the sheet, wrap it back
    if col >= max_cols:
        col = 0

    while True:
        if (col, row) not in occupied:
            occupied.add((col, row))
            x = AUTO_LAYOUT_ORIGIN_X_MM + col * cell_w
            y = AUTO_LAYOUT_ORIGIN_Y_MM + row * cell_h
            return x, y
        col += 1
        if col >= max_cols:
            col = 0
            row += 1


def _point_near_existing(
    x: float,
    y: float,
    existing: list[dict[str, Any]],
    min_dist_mm: float = _SYMBOL_HALF_W_MM,
) -> str | None:
    """Return a warning string if (x, y) is too close to any existing symbol, else None."""
    for sym in existing:
        sx = float(sym.get("x", sym.get("x_mm", 0.0)) or 0.0)
        sy = float(sym.get("y", sym.get("y_mm", 0.0)) or 0.0)
        dist = math.hypot(x - sx, y - sy)
        if dist < min_dist_mm:
            ref = sym.get("reference", "?")
            return (
                f"WARNING: coordinate ({x:.2f}, {y:.2f}) is {dist:.1f} mm from '{ref}' "
                f"at ({sx:.2f}, {sy:.2f}) — symbols may overlap. "
                f"Use sch_find_free_placement to get a safe coordinate."
            )
    return None


def _normalize_anchor_refs(anchor_ref: str | list[str] | None) -> list[str]:
    if anchor_ref is None:
        return []
    if isinstance(anchor_ref, str):
        refs = [anchor_ref]
    else:
        refs = list(anchor_ref)

    normalized: list[str] = []
    seen: set[str] = set()
    for ref in refs:
        cleaned = ref.strip()
        if cleaned and cleaned not in seen:
            normalized.append(cleaned)
            seen.add(cleaned)
    return normalized


def _functional_zone_origin(
    category: str,
    *,
    max_cols: int,
    max_rows: int,
    spacing_mm: float,
) -> tuple[int, int]:
    zone_col, zone_row = _FUNCTIONAL_ZONES.get(category, (5, 7))
    unique_cols = sorted({col for col, _ in _FUNCTIONAL_ZONES.values()})
    unique_rows = sorted({row for _, row in _FUNCTIONAL_ZONES.values()})
    extra_cols = max(0, math.ceil(spacing_mm / AUTO_LAYOUT_COLUMN_SPACING_MM) - 1)
    extra_rows = max(0, math.ceil(spacing_mm / AUTO_LAYOUT_ROW_SPACING_MM) - 1)
    zone_col += unique_cols.index(zone_col) * extra_cols
    zone_row += unique_rows.index(zone_row) * extra_rows
    return (
        min(zone_col, max(0, max_cols - _ZONE_MAX_COLS)),
        min(zone_row, max(0, max_rows - 1)),
    )


def _netlist_layout_point(index: int) -> tuple[float, float]:
    column = index % AUTO_LAYOUT_COLUMNS
    row = index // AUTO_LAYOUT_COLUMNS
    return (
        AUTO_LAYOUT_ORIGIN_X_MM + (column * NETLIST_LAYOUT_COLUMN_SPACING_MM),
        AUTO_LAYOUT_ORIGIN_Y_MM + (row * NETLIST_LAYOUT_ROW_SPACING_MM),
    )


def _coord_value(item: dict[str, Any], name: str) -> float | None:
    value = item.get(f"{name}_mm", item.get(name))
    return float(value) if value is not None else None


def _has_point(item: dict[str, Any]) -> bool:
    return _coord_value(item, "x") is not None and _coord_value(item, "y") is not None


def _set_point(item: dict[str, Any], x: float, y: float) -> None:
    item["x_mm"] = _snap_schematic_coord(x)
    item["y_mm"] = _snap_schematic_coord(y)
    item.setdefault("snap_to_grid", True)


def _net_name(net: dict[str, Any]) -> str:
    value = net.get("name", net.get("net", net.get("label", "")))
    return str(value)


_NET_SCOPE_TO_LABEL_KIND = {
    "local": "label",
    "global": "global_label",
    "hierarchical": "hierarchical_label",
}


def _net_label_kind(net: dict[str, Any]) -> str | None:
    """Map an optional per-net ``scope`` to a label ``kind`` for terminal labels.

    Returns ``None`` when ``scope`` is omitted so callers keep the historical
    default (global labels).  ``local`` → plain label, ``global`` → global label,
    ``hierarchical`` → hierarchical label.  Any other value raises ``ValueError``.
    """
    scope = net.get("scope")
    if scope is None:
        return None
    try:
        return _NET_SCOPE_TO_LABEL_KIND[scope]
    except (KeyError, TypeError):
        allowed = ", ".join(sorted(_NET_SCOPE_TO_LABEL_KIND))
        raise ValueError(f"Invalid net scope {scope!r}; expected one of: {allowed}.") from None


def _is_power_net(name: str) -> bool:
    upper_name = name.upper()
    if upper_name in POWER_NET_NAMES or upper_name.startswith(("+", "-")):
        return True
    if re.match(r"^\d+(?:V\d*)?(?:_[A-Z0-9]+)?$", upper_name):
        return "V" in upper_name
    if upper_name.startswith(("V", "VBUS", "VBAT", "VPOE")) and any(
        char.isdigit() for char in upper_name
    ):
        return True
    return False


def _has_power_symbol_definition(name: str) -> bool:
    return load_lib_symbol("power", name) is not None


def _should_place_power_terminal_symbol(name: str) -> bool:
    return _is_power_net(name) and _has_power_symbol_definition(name)


def _is_origin_pin_power_symbol(symbol_name: str, value: str) -> bool:
    """Return whether a no-pin power symbol is conventionally anchored at origin."""
    candidates = {symbol_name, value}
    for candidate in candidates:
        normalized = candidate.strip()
        if not normalized:
            continue
        upper = normalized.upper()
        if _is_power_net(normalized) or upper in {
            name.upper() for name in ORIGIN_PIN_POWER_SYMBOL_NAMES
        }:
            return True
        if upper.startswith(("#PWR", "PWR_FLAG", "GNDPWR", "GNDREF")):
            return True
    return False


def _normalize_net_endpoint(endpoint: object) -> dict[str, Any]:
    if isinstance(endpoint, str):
        for separator in (".", ":"):
            if separator in endpoint:
                reference, pin = endpoint.split(separator, 1)
                return {"reference": reference, "pin": pin}
        if _is_power_net(endpoint):
            return {"power": endpoint}
        return {"label": endpoint}
    if isinstance(endpoint, dict):
        return dict(endpoint)
    return {}


def _net_endpoints(net: dict[str, Any]) -> list[dict[str, Any]]:
    for key in ("endpoints", "connections", "pins", "nodes"):
        value = net.get(key)
        if isinstance(value, list):
            return [_normalize_net_endpoint(item) for item in value]

    from_ref = net.get("from_ref", net.get("from_reference"))
    to_ref = net.get("to_ref", net.get("to_reference"))
    if from_ref is not None and to_ref is not None:
        return [
            {"reference": from_ref, "pin": net.get("from_pin")},
            {"reference": to_ref, "pin": net.get("to_pin")},
        ]
    return []


def _endpoint_reference(endpoint: dict[str, Any]) -> str | None:
    value = endpoint.get("reference", endpoint.get("ref", endpoint.get("symbol")))
    return str(value) if value is not None else None


def _endpoint_pin(endpoint: dict[str, Any]) -> str | None:
    value = endpoint.get(
        "pin",
        endpoint.get(
            "pin_number",
            endpoint.get("number", endpoint.get("pin_name", endpoint.get("pad"))),
        ),
    )
    return str(value) if value is not None else None


def _endpoint_power(endpoint: dict[str, Any]) -> str | None:
    value = endpoint.get("power", endpoint.get("power_symbol", endpoint.get("rail")))
    if value is None and endpoint.get("type") == "power":
        value = endpoint.get("name")
    return str(value) if value is not None else None


def _endpoint_label(endpoint: dict[str, Any]) -> str | None:
    value = endpoint.get("label", endpoint.get("net_label"))
    if value is None and endpoint.get("type") == "label":
        value = endpoint.get("name")
    return str(value) if value is not None else None


def _refs_for_net(net: dict[str, Any], known_refs: set[str]) -> list[str]:
    refs: list[str] = []
    for endpoint in _net_endpoints(net):
        reference = _endpoint_reference(endpoint)
        if reference in known_refs and reference not in refs:
            refs.append(reference)
    return refs


def _order_refs_by_connectivity(refs: list[str], nets: list[dict[str, Any]]) -> list[str]:
    input_order = {reference: index for index, reference in enumerate(refs)}
    known_refs = set(refs)
    adjacency: dict[str, set[str]] = {reference: set() for reference in refs}
    for net in nets:
        net_refs = _refs_for_net(net, known_refs)
        for index, reference in enumerate(net_refs):
            for connected in net_refs[index + 1 :]:
                adjacency[reference].add(connected)
                adjacency[connected].add(reference)

    ordered: list[str] = []
    unvisited = set(refs)
    while unvisited:
        leaves = [reference for reference in unvisited if len(adjacency[reference]) <= 1]
        if leaves:
            start = min(leaves, key=lambda reference: input_order[reference])
        else:
            start = max(
                unvisited,
                key=lambda reference: (len(adjacency[reference]), -input_order[reference]),
            )

        queue = [start]
        unvisited.remove(start)
        for reference in queue:
            ordered.append(reference)
            neighbors = sorted(adjacency[reference] & unvisited, key=lambda item: input_order[item])
            for neighbor in neighbors:
                unvisited.remove(neighbor)
                queue.append(neighbor)
    return ordered


def _average_position(
    refs: list[str],
    positions: dict[str, tuple[float, float]],
) -> tuple[float, float] | None:
    points = [positions[reference] for reference in refs if reference in positions]
    if not points:
        return None
    return (
        sum(point[0] for point in points) / len(points),
        sum(point[1] for point in points) / len(points),
    )


def _ensure_netlist_terminals(
    power_symbols: list[dict[str, Any]],
    labels: list[dict[str, Any]],
    nets: list[dict[str, Any]],
) -> None:
    existing_powers = {str(item.get("name", "")).upper() for item in power_symbols}
    existing_labels = {str(item.get("name", "")) for item in labels}
    for net in nets:
        name = _net_name(net)
        if not name:
            continue
        endpoints = _net_endpoints(net)
        has_power_endpoint = any(_endpoint_power(endpoint) for endpoint in endpoints)
        has_label_endpoint = any(_endpoint_label(endpoint) for endpoint in endpoints)
        if _is_power_net(name):
            if name.upper() not in existing_powers and not has_power_endpoint:
                power_symbols.append({"name": name})
                existing_powers.add(name.upper())
        elif name not in existing_labels and not has_label_endpoint:
            labels.append({"name": name})
            existing_labels.add(name)


# Room reserved around a symbol body for its terminal stubs + global-label text,
# so a connected neighbour (and its labels) cannot land on top of this symbol.
_NETLIST_LABEL_MARGIN_W_MM = 22.0
_NETLIST_LABEL_MARGIN_H_MM = 12.0


def _symbol_local_extent(symbol: dict[str, Any]) -> tuple[float, float, float, float] | None:
    """Return ``(min_dx, min_dy, width, height)`` of a symbol's pins about its origin.

    Offsets are relative to the placement point, so a caller can align the body
    inside a reserved grid block. ``None`` when the symbol's pins cannot be read.
    """
    library = str(symbol.get("library", "") or "")
    name = str(symbol.get("symbol_name", "") or "")
    if not library or not name:
        return None
    try:
        pins = get_pin_positions(
            library,
            name,
            0.0,
            0.0,
            int(symbol.get("rotation", 0) or 0),
            int(symbol.get("unit", 1) or 1),
        )
    except (OSError, ValueError):
        return None
    if not pins:
        return None
    xs = [p[0] for p in pins.values()]
    ys = [p[1] for p in pins.values()]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def _symbol_footprint_cells(
    extent: tuple[float, float, float, float] | None, cell_w: float, cell_h: float
) -> tuple[int, int]:
    """Cells a symbol (body + label margin) needs, at least 1×1."""
    if extent is None:
        return (1, 1)
    _, _, width, height = extent
    cols = max(1, math.ceil((width + _NETLIST_LABEL_MARGIN_W_MM) / cell_w))
    rows = max(1, math.ceil((height + _NETLIST_LABEL_MARGIN_H_MM) / cell_h))
    return (cols, rows)


def _next_free_block(
    occupied: set[tuple[int, int]],
    fcols: int,
    frows: int,
    *,
    cell_w: float,
    paper: str,
) -> tuple[int, int]:
    """Reserve a free ``fcols×frows`` block of grid cells; return its ``(col, row)``.

    Row-major first fit. Columns are bounded by the paper so a wide block never
    overflows the sheet width (the block itself may exceed it for very wide parts,
    in which case it starts at column 0).
    """
    max_cols = max(_sheet_usable_cols(paper, cell_w), fcols)
    col, row = 0, 0
    while True:
        if col + fcols <= max_cols:
            block = [(col + dc, row + dr) for dc in range(fcols) for dr in range(frows)]
            if not any(cell in occupied for cell in block):
                occupied.update(block)
                return col, row
        col += 1
        if col + fcols > max_cols:
            col, row = 0, row + 1


def _compute_netlist_paper(
    sym_by_ref: dict[str, dict[str, Any]],
    paper: str,
    max_paper: str | None,
    cell_w: float,
    cell_h: float,
) -> tuple[dict[str, tuple[int, int]], dict[str, tuple[float, float, float, float] | None], str]:
    footprints: dict[str, tuple[int, int]] = {}
    offsets: dict[str, tuple[float, float, float, float] | None] = {}
    for reference, symbol in sym_by_ref.items():
        extent = _symbol_local_extent(symbol)
        offsets[reference] = extent
        footprints[reference] = _symbol_footprint_cells(extent, cell_w, cell_h)

    start_paper = paper if paper in _PAPER_LADDER else "A4"
    usable_cols = max(1, _sheet_usable_cols(start_paper, cell_w))
    total_cells = sum(fc * fr for fc, fr in footprints.values()) or 1
    required_rows = math.ceil(total_cells / usable_cols) + 2
    chosen_paper = select_paper_for_capacity(
        required_rows,
        start_paper=start_paper,
        max_paper=max_paper,
        cell_w=cell_w,
        cell_h=cell_h,
    )
    return footprints, offsets, chosen_paper


def _generated_netlist_symbol_position(
    cell_x: float,
    cell_y: float,
    extent: tuple[float, float, float, float] | None,
) -> tuple[float, float]:
    """Account for the symbol's own extent when choosing a grid-cell anchor."""
    if extent is None:
        return cell_x, cell_y
    min_dx, min_dy, _, _ = extent
    raw_x = cell_x - min_dx + _NETLIST_LABEL_MARGIN_W_MM / 2.0
    raw_y = cell_y - min_dy + _NETLIST_LABEL_MARGIN_H_MM / 2.0
    return _snap_point(raw_x, raw_y, True)


def _existing_netlist_occupied_cells(
    laid_out_symbols: list[dict[str, Any]], cell_w: float, cell_h: float
) -> set[tuple[int, int]]:
    """Reserve positions already occupied by user-positioned schematic symbols."""
    occupied: set[tuple[int, int]] = set()
    for symbol in laid_out_symbols:
        if _has_point(symbol):
            sx = _coord_value(symbol, "x") or 0.0
            sy = _coord_value(symbol, "y") or 0.0
            col = int(round((sx - AUTO_LAYOUT_ORIGIN_X_MM) / cell_w))
            row = int(round((sy - AUTO_LAYOUT_ORIGIN_Y_MM) / cell_h))
            occupied.add((col, row))
    return occupied


def _position_netlist_symbols(
    laid_out_symbols: list[dict[str, Any]],
    ordered_refs: list[str],
    footprints: dict[str, tuple[int, int]],
    offsets: dict[str, tuple[float, float, float, float] | None],
    chosen_paper: str,
    cell_w: float,
    cell_h: float,
) -> dict[str, tuple[float, float]]:
    netlist_occupied = _existing_netlist_occupied_cells(laid_out_symbols, cell_w, cell_h)

    generated_positions: dict[str, tuple[float, float]] = {}
    for reference in ordered_refs:
        fcols, frows = footprints.get(reference, (1, 1))
        col, row = _next_free_block(
            netlist_occupied, fcols, frows, cell_w=cell_w, paper=chosen_paper
        )
        cell_x = AUTO_LAYOUT_ORIGIN_X_MM + col * cell_w
        cell_y = AUTO_LAYOUT_ORIGIN_Y_MM + row * cell_h
        generated_positions[reference] = _generated_netlist_symbol_position(
            cell_x, cell_y, offsets.get(reference)
        )

    symbol_positions: dict[str, tuple[float, float]] = {}
    for symbol in laid_out_symbols:
        reference = str(symbol.get("reference", ""))
        if not _has_point(symbol):
            if reference in generated_positions:
                x, y = generated_positions[reference]
            else:
                x, y = _next_free_cell(
                    netlist_occupied,
                    cell_w=cell_w,
                    cell_h=cell_h,
                    paper=chosen_paper,
                )
            _set_point(symbol, x, y)
        point = (_coord_value(symbol, "x"), _coord_value(symbol, "y"))
        if point[0] is not None and point[1] is not None and reference:
            symbol_positions[reference] = (point[0], point[1])
    return symbol_positions


def _net_matches_power_symbol(net: dict[str, Any], name: str) -> bool:
    """Match a power symbol by net name or an explicit endpoint's power identity."""
    net_name = _net_name(net)
    endpoints = _net_endpoints(net)
    return net_name.upper() == name.upper() or any(
        (power := _endpoint_power(endpoint)) and power.upper() == name.upper()
        for endpoint in endpoints
    )


def _position_netlist_powers(
    laid_out_powers: list[dict[str, Any]],
    nets: list[dict[str, Any]],
    known_refs: set[str],
    symbol_positions: dict[str, tuple[float, float]],
) -> None:
    for index, power_symbol in enumerate(laid_out_powers):
        if _has_point(power_symbol):
            continue
        name = str(power_symbol.get("name", ""))
        power_connected_refs: list[str] = []
        for net in nets:
            if _net_matches_power_symbol(net, name):
                power_connected_refs.extend(_refs_for_net(net, known_refs))
        center = _average_position(power_connected_refs, symbol_positions)
        if center is None:
            x, y = _netlist_layout_point(index)
        else:
            x = center[0]
            y_values = [
                symbol_positions[reference][1]
                for reference in power_connected_refs
                if reference in symbol_positions
            ]
            y = (
                max(y_values) + NETLIST_POWER_OFFSET_MM
                if name.upper().startswith("GND")
                else min(y_values) - NETLIST_POWER_OFFSET_MM
            )
        _set_point(power_symbol, x, y)


def _position_netlist_labels(
    laid_out_labels: list[dict[str, Any]],
    nets: list[dict[str, Any]],
    known_refs: set[str],
    symbol_positions: dict[str, tuple[float, float]],
) -> None:
    for index, label in enumerate(laid_out_labels):
        if _has_point(label):
            continue
        name = str(label.get("name", ""))
        label_connected_refs: list[str] = []
        for net in nets:
            if _net_name(net) == name:
                label_connected_refs.extend(_refs_for_net(net, known_refs))
        center = _average_position(label_connected_refs, symbol_positions)
        if center is None:
            x, y = _netlist_layout_point(index)
            y += NETLIST_LABEL_OFFSET_MM
        else:
            x = center[0]
            y = center[1] + NETLIST_LABEL_OFFSET_MM
        _set_point(label, x, y)


def _apply_netlist_auto_layout(
    symbols: list[dict[str, Any]],
    power_symbols: list[dict[str, Any]],
    labels: list[dict[str, Any]],
    nets: list[dict[str, Any]],
    *,
    paper: str = "A4",
    max_paper: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], str]:
    laid_out_symbols = [dict(item) for item in symbols]
    laid_out_powers = [dict(item) for item in power_symbols]
    laid_out_labels = [dict(item) for item in labels]

    # Connectivity groups symbol *references*, but an IC can have several
    # graphical units with the same reference. Give each symbol occurrence its
    # own layout slot; do not change its real reference or KiCad unit identity.
    refs = list(
        dict.fromkeys(
            str(symbol["reference"]) for symbol in laid_out_symbols if symbol.get("reference")
        )
    )
    ordered_refs = _order_refs_by_connectivity(refs, nets)
    slots_by_ref: dict[str, list[str]] = {ref: [] for ref in refs}
    layout_symbols: list[dict[str, Any]] = []
    for index, symbol in enumerate(laid_out_symbols):
        slot = f"__netlist_layout_slot_{index}"
        layout_symbols.append({**symbol, "reference": slot})
        reference = str(symbol.get("reference", ""))
        if reference:
            slots_by_ref[reference].append(slot)
    ordered_slots = [slot for reference in ordered_refs for slot in slots_by_ref[reference]]
    # Anonymous symbols still receive a layout slot.
    ordered_slot_set = set(ordered_slots)
    ordered_slots.extend(
        symbol["reference"]
        for symbol in layout_symbols
        if symbol["reference"] not in ordered_slot_set
    )
    by_slot = {symbol["reference"]: symbol for symbol in layout_symbols}

    cell_w = NETLIST_LAYOUT_COLUMN_SPACING_MM
    cell_h = NETLIST_LAYOUT_ROW_SPACING_MM
    footprints, offsets, chosen_paper = _compute_netlist_paper(
        by_slot, paper, max_paper, cell_w, cell_h
    )
    _position_netlist_symbols(
        layout_symbols, ordered_slots, footprints, offsets, chosen_paper, cell_w, cell_h
    )
    symbol_positions: dict[str, tuple[float, float]] = {}
    for original, positioned in zip(laid_out_symbols, layout_symbols, strict=True):
        if not _has_point(original):
            x = _coord_value(positioned, "x")
            y = _coord_value(positioned, "y")
            if x is not None and y is not None:
                _set_point(original, x, y)
        reference = str(original.get("reference", ""))
        x = _coord_value(original, "x")
        y = _coord_value(original, "y")
        if reference and x is not None and y is not None:
            symbol_positions.setdefault(reference, (x, y))
    known_refs = set(symbol_positions)
    _position_netlist_powers(laid_out_powers, nets, known_refs, symbol_positions)
    _position_netlist_labels(laid_out_labels, nets, known_refs, symbol_positions)

    return laid_out_symbols, laid_out_powers, laid_out_labels, chosen_paper


def _basic_layout_bottom_row(n_symbols: int, n_gnd: int, n_labels: int, cols: int) -> int:
    """Return the 0-based index of the lowest row the basic layout will fill.

    Symbols fill rows ``0..symbol_rows-1`` at ``cols`` per row, GND power symbols
    sit on the next row band, and labels below those. Used to size the sheet so
    nothing is placed past the bottom margin.
    """
    cols = max(1, cols)
    symbol_rows = max(1, math.ceil(max(n_symbols, 1) / cols))
    bottom = symbol_rows - 1
    gnd_row = symbol_rows
    if n_gnd:
        bottom = max(bottom, gnd_row + math.ceil(n_gnd / cols) - 1)
    if n_labels:
        label_row = gnd_row + 1
        bottom = max(bottom, label_row + math.ceil(n_labels / cols) - 1)
    return bottom


def _apply_basic_auto_layout(
    symbols: list[dict[str, Any]],
    power_symbols: list[dict[str, Any]],
    labels: list[dict[str, Any]],
    *,
    paper: str = "A4",
    max_paper: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], str]:
    laid_out_symbols = [dict(item) for item in symbols]
    laid_out_powers = [dict(item) for item in power_symbols]
    laid_out_labels = [dict(item) for item in labels]

    # Grow the sheet up the paper ladder while the layout fits the candidate.
    # The climb is capped at ``max_paper``; once the cap is reached, placement
    # continues using that paper's column grid instead of selecting a larger
    # sheet. Extremely dense inputs can still exceed the capped page height, so
    # callers must rely on visual/layout validation rather than the cap alone.
    n_gnd = sum(1 for p in laid_out_powers if str(p.get("name", "")).upper().startswith("GND"))
    start_paper = paper if paper in _PAPER_LADDER else "A4"
    start_index = _PAPER_LADDER.index(start_paper)
    cap_index = max(start_index, _ladder_cap_index(max_paper))
    chosen_paper = start_paper
    for candidate in _PAPER_LADDER[start_index : cap_index + 1]:
        cols = _sheet_usable_cols(candidate)
        bottom = _basic_layout_bottom_row(len(laid_out_symbols), n_gnd, len(laid_out_labels), cols)
        # +1 for the GND/label bands' own rows already counted; the positive-rail
        # band sits at row -1 which the origin margin always accommodates.
        if bottom < _sheet_usable_rows(candidate):
            chosen_paper = candidate
            break
        chosen_paper = candidate
    max_cols = _sheet_usable_cols(chosen_paper)

    # Use occupancy grid so every symbol gets a unique, non-overlapping slot.
    occupied: set[tuple[int, int]] = set()
    for symbol in laid_out_symbols:
        x, y = _next_free_cell(occupied, max_cols=max_cols)
        symbol["x_mm"] = x
        symbol["y_mm"] = y
        symbol.setdefault("snap_to_grid", True)

    symbol_rows = max(1, math.ceil(max(len(laid_out_symbols), 1) / max_cols))
    gnd_row = symbol_rows
    positive_row = -1  # above origin row

    pwr_occupied_gnd: set[tuple[int, int]] = set()
    pwr_occupied_pos: set[tuple[int, int]] = set()

    for power_symbol in laid_out_powers:
        name = str(power_symbol.get("name", "")).upper()
        if name.startswith("GND"):
            x, y = _next_free_cell(pwr_occupied_gnd, start_row=gnd_row, max_cols=max_cols)
        else:
            x, y = _next_free_cell(pwr_occupied_pos, start_row=positive_row, max_cols=max_cols)
        power_symbol["x_mm"] = x
        power_symbol["y_mm"] = y
        power_symbol.setdefault("snap_to_grid", True)

    label_row = gnd_row + 1
    lbl_occupied: set[tuple[int, int]] = set()
    for label in laid_out_labels:
        x, y = _next_free_cell(lbl_occupied, start_row=label_row, max_cols=max_cols)
        label["x_mm"] = x
        label["y_mm"] = y
        label.setdefault("snap_to_grid", True)

    return laid_out_symbols, laid_out_powers, laid_out_labels, chosen_paper


def _read_schematic_compatibility_data(sch_file: Path) -> dict[str, Any]:
    """Read schematic data that kicad-sch-api 0.5.x does not yet surface directly."""
    content = sch_file.read_text(encoding="utf-8", errors="ignore")
    return {
        "uuid": _extract_uuid(content),
        "wires": _extract_wires(content),
        "labels": _extract_labels(content),
        "buses": _extract_buses(content),
        "lib_symbol_power_flags": _extract_lib_symbol_power_flags(content),
    }


_LIB_SYMBOL_POWER_FLAG = re.compile(r"\(power(?:\s+\w+)?\)")
_SEXPR_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')


def _extract_lib_symbol_power_flags(content: str) -> dict[str, bool]:
    """Map each embedded ``lib_symbols`` entry to whether it carries KiCad's
    ``(power)`` / ``(power global)`` / ``(power local)`` flag."""
    match = re.search(r"\(lib_symbols\b", content)
    if match is None:
        return {}
    block, _ = _extract_block(content, match.start())
    flags: dict[str, bool] = {}
    for name, symbol_block in _extract_child_symbol_blocks(block):
        own_tokens = _SEXPR_STRING.sub('""', _strip_child_symbol_blocks(symbol_block))
        flags[name] = _LIB_SYMBOL_POWER_FLAG.search(own_tokens) is not None
    return flags


def parse_schematic_file(sch_file: Path) -> dict[str, Any]:
    """Parse a schematic file through the active backend adapter."""
    scope = _SCOPED_SCHEMATIC_PARSES.get()
    if scope is None:
        return get_schematic_backend().parse_schematic_file(sch_file)
    path = sch_file.resolve()
    if path not in scope.revisions:
        return get_schematic_backend().parse_schematic_file(sch_file)
    revision = scope.revisions[path]
    revision.verify_unchanged()
    if path not in scope.parsed:
        data = get_schematic_backend().parse_schematic_file(sch_file)
        revision.verify_unchanged()
        scope.parsed[path] = deepcopy(data)
        return data
    return deepcopy(scope.parsed[path])


def _extract_uuid(content: str) -> str:
    # The root sheet UUID is the first ``(uuid ...)`` after ``(kicad_sch`` — but
    # ``(version ...)`` / ``(generator ...)`` sit between them, so a ``[^(]*`` gap
    # never matches a real file. Use a non-greedy DOTALL span to reach the first
    # UUID (the root), not a later symbol/wire UUID.
    match = re.search(r'\(kicad_sch\b.*?\(uuid\s+"([^"]+)"', content, re.DOTALL)
    return match.group(1) if match else ""


def _find_title_block(content: str) -> tuple[int, str] | None:
    for match in re.finditer(r"\(title_block\b", content):
        block, length = _extract_block(content, match.start())
        if block:
            return match.start(), block[:length]
    return None


def _replace_or_insert_title_line(block: str, pattern: re.Pattern[str], line: str) -> str:
    if pattern.search(block):
        return pattern.sub(line, block, count=1)
    insert_at = block.rfind("\n")
    if insert_at == -1:
        return f"(title_block\n\t\t{line}\n\t)"
    return f"{block[:insert_at]}\n\t\t{line}{block[insert_at:]}"


def _new_title_block_text(updates: dict[str, str]) -> str:
    """Construct the missing title block without altering field or comment ordering."""
    lines = ["\t(title_block"]
    for key in ("title", "date", "rev", "company"):
        if key in updates:
            lines.append(f"\t\t({key} {_sexpr_string(updates[key])})")
    for index in range(1, 5):
        key = f"comment{index}"
        if key in updates:
            lines.append(f"\t\t(comment {index} {_sexpr_string(updates[key])})")
    lines.append("\t)")
    return "\n".join(lines)


def _apply_title_block_updates(content: str, updates: dict[str, str]) -> str:
    field_patterns = {
        "title": re.compile(rf"\(title\s+{_STRING_PATTERN}\)"),
        "date": re.compile(rf"\(date\s+{_STRING_PATTERN}\)"),
        "rev": re.compile(rf"\(rev\s+{_STRING_PATTERN}\)"),
        "company": re.compile(rf"\(company\s+{_STRING_PATTERN}\)"),
    }
    comment_patterns = {
        f"comment{index}": re.compile(rf"\(comment\s+{index}\s+{_STRING_PATTERN}\)")
        for index in range(1, 5)
    }

    found = _find_title_block(content)
    if found is None:
        block = _new_title_block_text(updates)
        paper_match = re.search(r"(\n\s*\(paper\b[^\n]*\)\n)", content)
        if paper_match:
            return content[: paper_match.end()] + block + "\n" + content[paper_match.end() :]
        return _append_before_sheet_instances(content, block)

    start, block = found
    updated = block
    for key, pattern in field_patterns.items():
        if key in updates:
            updated = _replace_or_insert_title_line(
                updated,
                pattern,
                f"({key} {_sexpr_string(updates[key])})",
            )
    for index in range(1, 5):
        key = f"comment{index}"
        if key in updates:
            updated = _replace_or_insert_title_line(
                updated,
                comment_patterns[key],
                f"(comment {index} {_sexpr_string(updates[key])})",
            )
    return f"{content[:start]}{updated}{content[start + len(block) :]}"


def _safe_render_output_path(raw_name: str | None, *, default_name: str) -> Path:
    from .export_support import _ensure_output_dir

    name = (raw_name or default_name).strip()
    if not name:
        raise ValueError("output_file cannot be empty.")
    if "/" in name or "\\" in name or Path(name).name != name:
        raise ValueError("output_file must be a file name relative to the schematic render dir.")
    if Path(name).suffix.lower() not in {"", ".png"}:
        raise ValueError("output_file must use the .png extension.")
    if not name.lower().endswith(".png"):
        name = f"{name}.png"
    return _ensure_output_dir("schematic-renders") / name


def _schematic_has_renderable_content(data: dict[str, Any]) -> bool:
    for key in ("symbols", "power_symbols", "wires", "labels", "buses"):
        if data.get(key):
            return True
    return False


def _schematic_live_preview_state_filename(sch_file: Path, include_child_sheets: bool) -> str:
    suffix = "tree" if include_child_sheets else "sheet"
    key = hashlib.sha256(f"{sch_file.resolve()}::{suffix}".encode()).hexdigest()[:16]
    return f"live-preview-{suffix}-{key}.json"


def _schematic_live_preview_files(root: Path, include_child_sheets: bool) -> list[Path]:
    files = [root.resolve()]
    if include_child_sheets:
        for _name, child in _iter_child_sheet_paths(root):
            resolved = child.resolve()
            if resolved not in files:
                files.append(resolved)
    return files


def _schematic_live_preview_signature(paths: list[Path]) -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    for path in paths:
        item: dict[str, Any] = {"path": str(path), "exists": path.exists()}
        if path.exists():
            stat = path.stat()
            content = path.read_bytes()
            item.update(
                {
                    "size": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                    "sha256": hashlib.sha256(content).hexdigest(),
                }
            )
        files.append(item)
    return {"files": files}


def _schematic_live_preview_changed_files(
    before: dict[str, Any] | None,
    after: dict[str, Any],
) -> list[str]:
    before_files = {
        str(item.get("path")): item
        for item in cast(list[dict[str, Any]], (before or {}).get("files", []))
    }
    changed: list[str] = []
    for item in cast(list[dict[str, Any]], after.get("files", [])):
        path = str(item.get("path"))
        if before_files.get(path) != item:
            changed.append(path)
    for path in before_files:
        if path not in {
            str(item.get("path")) for item in cast(list[dict[str, Any]], after.get("files", []))
        }:
            changed.append(path)
    return sorted(set(changed))


def _schematic_live_preview_render_path(
    *,
    target_path: Path,
    watched_files: list[Path],
    changed_files: list[str],
) -> Path:
    """Choose the schematic sheet to render for a live-preview refresh."""
    changed = {str(Path(path).resolve()) for path in changed_files}
    for path in watched_files:
        resolved = path.resolve()
        if str(resolved) in changed and resolved.exists():
            try:
                if _schematic_has_renderable_content(parse_schematic_file(resolved)):
                    return resolved
            except Exception as exc:
                logger.debug(
                    "schematic_live_preview_render_candidate_failed",
                    schematic_file=str(resolved),
                    error=str(exc),
                )
                continue
    return target_path.resolve()


def _schematic_live_preview_payload(
    *,
    status: str,
    target: _SchematicTarget,
    files: list[Path],
    signature: dict[str, Any],
    changed_files: list[str] | None = None,
    message: str | None = None,
    reload_result: str | None = None,
    render_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "status": status,
        "target": target.description,
        "target_path": str(target.path),
        "watch_files": [str(path) for path in files],
        "signature": signature,
        "changed_files": changed_files or [],
    }
    if message:
        payload["message"] = message
    if reload_result:
        payload["reload_result"] = reload_result
    if render_metadata:
        payload["render"] = render_metadata
    contract = __import__(
        "kicad_mcp.models.live_preview", fromlist=["LivePreviewPayload"]
    ).LivePreviewPayload.from_legacy_payload(payload)  # noqa: E501
    normalized = contract.model_dump(mode="json", exclude_none=True)  # noqa: E501
    payload.update(normalized)
    payload["watch_files"] = list(contract.watched_files)
    payload["changed_files"] = list(contract.changed_files)
    return payload


def _schematic_live_preview_state_read(filename: str) -> dict[str, Any] | None:
    path = _schematic_state_path(filename)
    if not path.exists():
        return None
    try:
        return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return None


def _schematic_live_preview_state_write(filename: str, state: dict[str, Any]) -> None:
    path = _schematic_state_path(filename)
    _atomic_write_state(path, json.dumps(state, indent=2, sort_keys=True))


def _export_schematic_svg_for_render(
    sch_file: Path,
    out_dir: Path,
    *,
    include_title_block: bool,
) -> tuple[int, str, str]:
    from .export_support import _run_cli_variants

    common_args = ["--no-background-color"]
    if not include_title_block:
        common_args.append("--exclude-drawing-sheet")
    return _run_cli_variants(
        [
            ["sch", "export", "svg", *common_args, "--output", str(out_dir), str(sch_file)],
            [
                "sch",
                "export",
                "svg",
                *common_args,
                "--input",
                str(sch_file),
                "--output",
                str(out_dir),
            ],
        ]
    )


def _latest_svg_file(out_dir: Path, known_files: set[Path]) -> Path | None:
    candidates = sorted(out_dir.glob("*.svg"), key=lambda path: path.stat().st_mtime)
    new_files = [path for path in candidates if path not in known_files]
    if new_files:
        return new_files[-1]
    return candidates[-1] if candidates else None


def _require_self_contained_svg_resource(href: str, *, allow_fragment: bool) -> None:
    if allow_fragment and href.startswith("#"):
        return
    header, separator, encoded = href.partition(",")
    signature = {
        "data:image/png;base64": b"\x89PNG\r\n\x1a\n",
        "data:image/jpeg;base64": b"\xff\xd8\xff",
    }.get(header)
    if not separator or signature is None:
        raise RuntimeError("External or unsupported SVG resource.")
    try:
        image = base64.b64decode("".join(encoded.split()), validate=True)
    except ValueError as exc:
        raise RuntimeError("Invalid embedded SVG resource.") from exc
    if not image.startswith(signature):
        raise RuntimeError("Invalid embedded SVG resource.")


def _checked_schematic_svg(svg_file: Path) -> str:
    """Only render self-contained KiCad SVGs; the rasterizer can read file hrefs."""
    try:
        content = svg_file.read_text(encoding="utf-8")
        # KiCad emits the public SVG 1.1 DOCTYPE even for self-contained
        # sheets. Never resolve its external DTD or any declared entities.
        root = SafeET.fromstring(content, forbid_entities=True, forbid_external=True)
    except (OSError, ValueError, SafeET.ParseError) as exc:
        raise RuntimeError("Invalid schematic SVG.") from exc

    for node in root.iter():
        # Ordinary datasheet hyperlinks are not resources loaded by the renderer.
        if node.tag == "{http://www.w3.org/2000/svg}a":
            continue
        allow_fragment = node.tag not in {
            "{http://www.w3.org/2000/svg}image",
            "{http://www.w3.org/2000/svg}feImage",
        }
        for attribute in ("href", "{http://www.w3.org/1999/xlink}href"):
            href = node.get(attribute)
            if href is not None:
                _require_self_contained_svg_resource(href, allow_fragment=allow_fragment)
    # Only pass the checked XML tree onward, not the original DOCTYPE.
    return SafeET.tostring(root, encoding="unicode")


def _render_svg_to_png(
    svg_file: Path,
    output_file: Path,
    *,
    dpi: int,
    crop_to_content: bool,
) -> dict[str, object]:
    try:
        import resvg_py
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "PNG rendering dependencies are missing. Reinstall kicad-mcp-pro."
        ) from exc

    content = _checked_schematic_svg(svg_file)
    try:
        png = resvg_py.svg_to_bytes(svg_string=content, dpi=dpi)
        with Image.open(io.BytesIO(png)) as image:
            rgba = image.convert("RGBA")
            bbox = rgba.getbbox()
            cropped = crop_to_content and bbox is not None
            if crop_to_content and bbox is not None:
                margin = max(4, int(dpi * 0.04))
                rgba = rgba.crop(
                    (
                        max(0, bbox[0] - margin),
                        max(0, bbox[1] - margin),
                        min(rgba.width, bbox[2] + margin),
                        min(rgba.height, bbox[3] + margin),
                    )
                )
            rgba.save(output_file)
            return {"width_px": rgba.width, "height_px": rgba.height, "cropped": cropped}
    except (OSError, ValueError) as exc:
        raise RuntimeError("Schematic SVG rasterization failed.") from exc


def _render_schematic_png_artifact(
    sch_file: Path,
    output_file: Path,
    *,
    dpi: int,
    crop_to_content: bool,
    include_title_block: bool,
) -> tuple[Path, dict[str, object]]:
    svg_dir = output_file.parent / "_svg"
    svg_dir.mkdir(parents=True, exist_ok=True)
    known_svg_files = set(svg_dir.glob("*.svg"))
    code, stdout, stderr = _export_schematic_svg_for_render(
        sch_file,
        svg_dir,
        include_title_block=include_title_block,
    )
    if code != 0:
        reason = stderr or stdout or "unknown error"
        raise RuntimeError(f"during SVG export: {reason}")
    svg_file = _latest_svg_file(svg_dir, known_svg_files)
    if svg_file is None:
        raise RuntimeError("kicad-cli did not produce an SVG file.")
    image_metadata = _render_svg_to_png(
        svg_file,
        output_file,
        dpi=dpi,
        crop_to_content=crop_to_content,
    )
    return svg_file, image_metadata


def _render_png_visual_diff(
    before_file: Path,
    after_file: Path,
    output_file: Path,
) -> dict[str, object]:
    try:
        from PIL import Image, ImageChops
    except ImportError as exc:
        raise RuntimeError(
            "Visual diff rendering dependencies are missing. Reinstall kicad-mcp-pro."
        ) from exc

    with Image.open(before_file) as before_source, Image.open(after_file) as after_source:
        before = before_source.convert("RGBA")
        after = after_source.convert("RGBA")
        width = max(before.width, after.width)
        height = max(before.height, after.height)
        if before.size != (width, height):
            padded = Image.new("RGBA", (width, height), (255, 255, 255, 0))
            padded.alpha_composite(before)
            before = padded
        if after.size != (width, height):
            padded = Image.new("RGBA", (width, height), (255, 255, 255, 0))
            padded.alpha_composite(after)
            after = padded

        # Flatten onto white so alpha differences register as RGB differences.
        white = Image.new("RGBA", (width, height), (255, 255, 255, 255))
        before_flat = Image.alpha_composite(white.copy(), before).convert("RGB")
        after_flat = Image.alpha_composite(white.copy(), after).convert("RGB")
        delta = ImageChops.difference(before_flat, after_flat).convert("L")
        mask = delta.point(lambda value: 255 if value > 8 else 0)
        changed_pixels = mask.histogram()[255]
        faded = Image.blend(
            after,
            Image.new("RGBA", after.size, (255, 255, 255, 255)),
            0.22,
        )
        highlight = Image.new("RGBA", after.size, (239, 34, 74, 255))
        Image.composite(highlight, faded, mask).save(output_file)
        changed_bbox = mask.getbbox()

    return {
        "width_px": width,
        "height_px": height,
        "changed_pixels": changed_pixels,
        "changed_bbox_px": list(changed_bbox) if changed_bbox is not None else None,
    }


def _coord_pair_key(x: float, y: float) -> tuple[float, float]:
    return round(float(x), 4), round(float(y), 4)


def _wire_signature(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> tuple[tuple[float, float], tuple[float, float]]:
    start = _coord_pair_key(x1, y1)
    end = _coord_pair_key(x2, y2)
    return (start, end) if start <= end else (end, start)


def _parse_symbol_block(block: str) -> dict[str, Any] | None:
    lib_id_match = re.search(rf"\(lib_id\s+{_STRING_PATTERN}\)", block)
    if lib_id_match is None:
        return None
    at_match = re.search(r"\(at\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\)", block)
    unit_match = re.search(r"\(unit\s+(\d+)\)", block)
    ref_match = re.search(rf'\(property\s+"Reference"\s+{_STRING_PATTERN}', block)
    value_match = re.search(rf'\(property\s+"Value"\s+{_STRING_PATTERN}', block)
    footprint_match = re.search(rf'\(property\s+"Footprint"\s+{_STRING_PATTERN}', block)
    return {
        "lib_id": _unescape_sexpr_string(lib_id_match.group(1)),
        "reference": _unescape_sexpr_string(ref_match.group(1)) if ref_match else "?",
        "value": _unescape_sexpr_string(value_match.group(1)) if value_match else "?",
        "footprint": _unescape_sexpr_string(footprint_match.group(1)) if footprint_match else "",
        "properties": _symbol_property_values(block),
        "dnp": _symbol_bool_flag(block, "dnp", default=False),
        "in_bom": _symbol_bool_flag(block, "in_bom", default=True),
        "x": float(at_match.group(1)) if at_match else 0.0,
        "y": float(at_match.group(2)) if at_match else 0.0,
        "rotation": int(round(float(at_match.group(3)))) if at_match else 0,
        "unit": int(unit_match.group(1)) if unit_match else 1,
    }


def _placed_symbol_key(symbol: dict[str, Any]) -> tuple[str, int, float, float]:
    return (
        str(symbol["reference"]),
        int(symbol["unit"]),
        round(float(symbol["x"]), 4),
        round(float(symbol["y"]), 4),
    )


def _placed_symbol_mirrors(content: str) -> dict[tuple[str, int, float, float], str]:
    """Return each placed symbol's ``(mirror x|y)`` axis; kicad-sch-api does not expose it."""
    mirrors: dict[tuple[str, int, float, float], str] = {}
    for match in re.finditer(r"\(symbol\s+\(lib_id\b", content):
        block, _ = _extract_block(content, match.start())
        if not block:
            continue
        parsed = _parse_symbol_block(block)
        mirror = re.search(r"\(mirror\s+([xy])\)", block)
        if parsed is not None and mirror is not None:
            mirrors[_placed_symbol_key(parsed)] = mirror.group(1)
    return mirrors


def _symbol_property_values(block: str) -> dict[str, str]:
    """Return every ``(property "name" "value")`` pair declared on a symbol."""
    return {
        _unescape_sexpr_string(match.group(1)): _unescape_sexpr_string(match.group(2))
        for match in re.finditer(
            rf"\(property\s+{_STRING_PATTERN}\s+{_STRING_PATTERN}",
            block,
        )
    }


def _symbol_bool_flag(block: str, flag: str, *, default: bool) -> bool:
    """Read a native ``(flag yes|no)`` toggle (e.g. ``dnp``, ``in_bom``)."""
    match = re.search(rf"\({re.escape(flag)}\s+(yes|no)\)", block)
    if match is None:
        return default
    return match.group(1) == "yes"


def _extract_buses(content: str) -> list[dict[str, float]]:
    buses: list[dict[str, float]] = []
    for match in re.finditer(
        r"\(bus\s+\(pts\s+\(xy\s+([-\d.]+)\s+([-\d.]+)\)\s+\(xy\s+([-\d.]+)\s+([-\d.]+)\)\)",
        content,
    ):
        buses.append(
            {
                "x1": float(match.group(1)),
                "y1": float(match.group(2)),
                "x2": float(match.group(3)),
                "y2": float(match.group(4)),
            }
        )
    return buses


def _nonquoted_parentheses(content: str) -> Iterable[tuple[int, str]]:
    """Yield parentheses only when outside escaped KiCad string values."""
    in_string = False
    escaped = False
    for index, char in enumerate(content):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char in "()":
            yield index, char


_SEXPR_HEAD = re.compile(r"[a-zA-Z0-9_-]+")


def _top_level_sexpr_blocks(content: str) -> list[tuple[str, int, int]]:
    """Locate KiCad root children, never quoted text posing as a wire."""
    blocks: list[tuple[str, int, int]] = []
    depth = 0
    child_start = -1
    child_name = ""
    for index, paren in _nonquoted_parentheses(content):
        if paren == "(":
            if depth == 1:
                child_start = index
                name_match = _SEXPR_HEAD.match(content, index + 1)
                child_name = name_match.group(0) if name_match else ""
            depth += 1
        else:
            if depth == 2 and child_start >= 0:
                blocks.append((child_name, child_start, index + 1))
                child_start = -1
            depth -= 1
    return blocks


def _extract_wires(content: str) -> list[dict[str, Any]]:
    wires: list[dict[str, Any]] = []
    for name, start, end in _top_level_sexpr_blocks(content):
        if name != "wire":
            continue
        block = content[start:end]
        pts_match = re.search(
            (
                r"\(pts\s+\(xy\s+([-\d.]+)\s+([-\d.]+)\)\s+"
                r"\(xy\s+([-\d.]+)\s+([-\d.]+)\)\s*\)"
            ),
            block,
        )
        if pts_match is None:
            continue
        wire_record: dict[str, Any] = {
            "x1": float(pts_match.group(1)),
            "y1": float(pts_match.group(2)),
            "x2": float(pts_match.group(3)),
            "y2": float(pts_match.group(4)),
        }
        uuid_match = re.search(r'\(uuid\s+"([^"]+)"\)', block)
        if uuid_match is not None:
            wire_record["uuid"] = uuid_match.group(1)
        wires.append(wire_record)
    return wires


def _wire_endpoints(content: str) -> tuple[tuple[float, float], ...]:
    """Return both endpoints of every wire in the document."""
    points: list[tuple[float, float]] = []
    for wire in _extract_wires(content):
        points.append((wire["x1"], wire["y1"]))
        points.append((wire["x2"], wire["y2"]))
    return tuple(points)


def _wire_segments_from_content(content: str) -> list[tuple[float, float, float, float]]:
    return [
        (float(wire["x1"]), float(wire["y1"]), float(wire["x2"]), float(wire["y2"]))
        for wire in _extract_wires(content)
    ]


_XY_RE = re.compile(r"\(xy\s+([-\d.]+)\s+([-\d.]+)\)")
_START_END_MID_RE = re.compile(r"\((?:start|end|mid)\s+([-\d.]+)\s+([-\d.]+)\)")
_CIRCLE_RE = re.compile(r"\(circle\s+\(center\s+([-\d.]+)\s+([-\d.]+)\)\s+\(radius\s+([-\d.]+)\)")
_PIN_AT_RE = re.compile(r"\(pin\s+[a-z_]+\s+[a-z_]+\s+\(at\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\)")

_ARC_RE = re.compile(
    r"\(arc\s+\(start\s+([-\d.]+)\s+([-\d.]+)\)\s+"
    r"\(mid\s+([-\d.]+)\s+([-\d.]+)\)\s+"
    r"\(end\s+([-\d.]+)\s+([-\d.]+)\)"
)


def _arc_extent_points(
    start: tuple[float, float],
    mid: tuple[float, float],
    end: tuple[float, float],
) -> tuple[tuple[float, float], ...]:
    """Return arc endpoints plus every cardinal extremum on the selected sweep."""
    x1, y1 = start
    x2, y2 = mid
    x3, y3 = end
    denominator = 2.0 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(denominator) <= 1e-12:
        return (start, mid, end)

    p1 = x1 * x1 + y1 * y1
    p2 = x2 * x2 + y2 * y2
    p3 = x3 * x3 + y3 * y3
    center_x = (p1 * (y2 - y3) + p2 * (y3 - y1) + p3 * (y1 - y2)) / denominator
    center_y = (p1 * (x3 - x2) + p2 * (x1 - x3) + p3 * (x2 - x1)) / denominator
    radius = math.hypot(x1 - center_x, y1 - center_y)

    start_angle = math.atan2(y1 - center_y, x1 - center_x) % math.tau
    mid_angle = math.atan2(y2 - center_y, x2 - center_x) % math.tau
    end_angle = math.atan2(y3 - center_y, x3 - center_x) % math.tau
    ccw_span = (end_angle - start_angle) % math.tau
    mid_ccw = (mid_angle - start_angle) % math.tau
    counterclockwise = mid_ccw <= ccw_span + 1e-12

    def on_sweep(angle: float) -> bool:
        if counterclockwise:
            return (angle - start_angle) % math.tau <= ccw_span + 1e-12
        clockwise_span = (start_angle - end_angle) % math.tau
        return (start_angle - angle) % math.tau <= clockwise_span + 1e-12

    points = [start, mid, end]
    for angle in (0.0, math.pi / 2.0, math.pi, 3.0 * math.pi / 2.0):
        if on_sweep(angle):
            points.append(
                (
                    center_x + radius * math.cos(angle),
                    center_y + radius * math.sin(angle),
                )
            )
    return tuple(points)


def _place_rotated_points(
    xs: list[float],
    ys: list[float],
    points: Iterable[tuple[float, float]],
    origin: tuple[float, float],
    rotation: int,
) -> None:
    """Map library-local points onto the sheet, rotating as KiCad does.

    Split out because the same rotate-and-place step is needed for ``(xy ...)``,
    ``(start|end|mid ...)`` and circle geometry, and three copies of it inside one
    function is what made that function's branching hard to follow.
    """
    sym_x, sym_y = origin
    for local_x, local_y in points:
        rotated_x, rotated_y = rotate_point(local_x, -local_y, -rotation)
        xs.append(sym_x + rotated_x)
        ys.append(sym_y + rotated_y)


def _add_symbol_primitive_points(
    xs: list[float],
    ys: list[float],
    target: str,
    origin: tuple[float, float],
    rotation: int,
) -> None:
    """Append all primitive points required to bound one symbol block."""
    _place_rotated_points(
        xs,
        ys,
        ((float(px), float(py)) for px, py in _XY_RE.findall(target)),
        origin,
        rotation,
    )
    _place_rotated_points(
        xs,
        ys,
        ((float(px), float(py)) for px, py in _START_END_MID_RE.findall(target)),
        origin,
        rotation,
    )
    for center_x, center_y, radius in _CIRCLE_RE.findall(target):
        cx, cy, r = float(center_x), float(center_y), float(radius)
        _place_rotated_points(
            xs,
            ys,
            ((cx - r, cy), (cx + r, cy), (cx, cy - r), (cx, cy + r)),
            origin,
            rotation,
        )
    for values in _ARC_RE.findall(target):
        start = (float(values[0]), float(values[1]))
        mid = (float(values[2]), float(values[3]))
        end = (float(values[4]), float(values[5]))
        _place_rotated_points(
            xs,
            ys,
            _arc_extent_points(start, mid, end),
            origin,
            rotation,
        )
    _place_rotated_points(
        xs,
        ys,
        ((float(px), float(py)) for px, py, _ in _PIN_AT_RE.findall(target)),
        origin,
        rotation,
    )


def get_symbol_primitive_bounds(
    library: str,
    symbol_name: str,
    sym_x: float,
    sym_y: float,
    rotation: int = 0,
    unit: int = 1,
) -> tuple[float, float, float, float] | None:
    """Extent of a placed symbol from its library primitives.

    Covers polylines, rectangles, circles, arcs and pins, so plates, optical
    arrows and enclosing circles are all inside the box rather than clipped.
    """
    sym_file = _symbol_library_file(library)
    if sym_file is None:
        return None

    blocks = _read_symbol_blocks(sym_file, symbol_name)
    if not blocks:
        return None

    xs: list[float] = []
    ys: list[float] = []

    for block in blocks:
        block_name = _symbol_block_name(block)
        child_blocks = _extract_child_symbol_blocks(block) if block_name is not None else []
        unit_prefixes = (f"{block_name}_{unit}_", f"{block_name}_0_")
        target_blocks = [
            cblock for cname, cblock in child_blocks if cname.startswith(unit_prefixes)
        ]
        if not target_blocks:
            # Symbols that carry their primitives inline -- flattened ``extends``
            # chains and imported parts -- have no matching unit children, so the
            # root block is parsed as-is.
            target_blocks = [block]

        origin = (sym_x, sym_y)
        for target in target_blocks:
            _add_symbol_primitive_points(xs, ys, target, origin, rotation)

    if not xs or not ys:
        return None
    return (round(min(xs), 4), round(min(ys), 4), round(max(xs), 4), round(max(ys), 4))


def get_sheet_pin_outward_normals(
    content: str,
) -> dict[tuple[float, float], tuple[float, float]]:
    """Direction a wire leaves each hierarchical sheet pin in.

    Sheet pins live in ``(sheet ...)`` blocks, so ``get_pin_outward_normals`` --
    which resolves a library symbol -- never sees them, and the router had no
    grain to work from.  A sheet pin's rotation already says which edge of the
    sheet it sits on, and the sheet's own rectangle says which way that edge
    faces, so the direction is read rather than guessed.

    Keyed by pin coordinate because that is how a caller routing to a sheet pin
    holds it -- sheet pins have no ``reference`` to look a symbol up by.
    """
    normals: dict[tuple[float, float], tuple[float, float]] = {}
    for sheet in parse_sheet_blocks(content):
        for pin in sheet.pins:
            normal = outward_normal_for_rotation(pin.rotation)
            if normal is not None:
                normals[(round(pin.x_mm, 3), round(pin.y_mm, 3))] = normal
    return normals


def _get_sheet_bboxes(sexpr_content: str) -> list[BBox]:
    """Hierarchical sheet rectangles, as routing keepouts.

    A sheet block is not a symbol, so it never reached ``_get_symbol_bboxes`` and
    the router treated a sheet's rectangle as empty space -- it would run a wire
    straight through one, and ``_owning_bbox`` would find no owner for a pin
    sitting on the sheet's edge, which is what left sheet pins without an escape
    stub (and therefore without a usable outward direction).

    Sheet pins sit *on* these edges, exactly as symbol pins sit on their
    keepout outline, so the existing interior-penetration rule already lets a
    route reach them while refusing to pass through.
    """
    boxes: list[BBox] = []
    for sheet in parse_sheet_blocks(sexpr_content):
        origin_x, origin_y = sheet.origin
        width, height = sheet.size
        if width <= 0 or height <= 0:
            continue
        boxes.append(BBox(origin_x, origin_y, origin_x + width, origin_y + height))
    return boxes


#: Name token immediately after a ``(`` in the S-expression text.  No ``^``:
#: ``Pattern.match(text, pos)`` already anchors at ``pos``, whereas ``^`` would
#: keep matching only at the start of the whole document.
_SEXPR_NAME_RE = re.compile("[A-Za-z_]\\w*", re.ASCII)
#: A graphic rectangle's own corner pair, wherever it sits inside its block.
_RECTANGLE_CORNERS_RE = re.compile(
    r"\(start\s+(-?[\d.]+)\s+(-?[\d.]+)\)\s*\(end\s+(-?[\d.]+)\s+(-?[\d.]+)\)"
)


def _skip_quoted_string(content: str, quote_index: int) -> int:
    """Return the first index after one quoted S-expression string."""
    index = quote_index + 1
    length = len(content)
    while index < length and content[index] != '"':
        if content[index] == "\\" and index + 1 < length:
            index += 2
        else:
            index += 1
    return min(index + 1, length)


def _matching_paren(content: str, open_index: int) -> int:
    """Index of the ``)`` closing the ``(`` at ``open_index``, or ``-1``.

    Quoted strings are skipped so a paren inside a label or a title never
    unbalances the count.
    """
    depth = 0
    index = open_index
    length = len(content)
    while index < length:
        character = content[index]
        if character == '"':
            index = _skip_quoted_string(content, index)
            continue
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


def _iter_named_sexpr_blocks_at_depth(
    content: str,
    target_depth: int,
) -> Iterable[tuple[str, str]]:
    """Yield named S-expression blocks opened at one nesting depth."""
    depth = 0
    index = 0
    length = len(content)
    while index < length:
        character = content[index]
        if character == '"':
            index = _skip_quoted_string(content, index)
            continue
        if character == ")":
            depth -= 1
            index += 1
            continue
        if character != "(":
            index += 1
            continue
        open_index = index
        depth += 1
        index += 1
        if depth != target_depth:
            continue
        name = _SEXPR_NAME_RE.match(content, index)
        if name is None:
            continue
        close_index = _matching_paren(content, open_index)
        if close_index > open_index:
            yield name.group(0), content[open_index : close_index + 1]


def _rectangle_bounds_from_block(
    block: str,
) -> tuple[float, float, float, float] | None:
    corners = _RECTANGLE_CORNERS_RE.search(block)
    if corners is None:
        return None
    x1, y1, x2, y2 = (float(value) for value in corners.groups())
    return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


def _sheet_graphic_rectangles(
    sexpr_content: str,
) -> list[tuple[float, float, float, float]]:
    """Return bare rectangles drawn directly at the sheet level."""
    rectangles: list[tuple[float, float, float, float]] = []
    for name, block in _iter_named_sexpr_blocks_at_depth(sexpr_content, 2):
        if name != "rectangle":
            continue
        bounds = _rectangle_bounds_from_block(block)
        if bounds is not None:
            rectangles.append(bounds)
    return rectangles


def _get_module_boundaries(sexpr_content: str) -> list[BBox]:
    """Rectangles the router must not run alongside.

    Two kinds of drawn boundary mean the same thing to a reader -- "this is a
    block of its own": a hierarchical sheet's rectangle, and a bare rectangle
    drawn around a circuit.  Neither is solid to the router, because both have
    pins inside them that wires have to reach; what is refused is a run that
    travels *along* an edge rather than crossing it.
    """
    boundaries = list(_get_sheet_bboxes(sexpr_content))
    boundaries.extend(
        BBox(x1, y1, x2, y2) for x1, y1, x2, y2 in _sheet_graphic_rectangles(sexpr_content)
    )
    return boundaries


def _module_boundary_edges(
    boundaries: list[BBox] | None,
) -> list[tuple[bool, float, float, float]]:
    return module_boundary_edges(
        (box.x_min, box.y_min, box.x_max, box.y_max) for box in boundaries or []
    )


def _placed_symbol_bbox(symbol: dict[str, Any]) -> BBox:
    """Resolve one placed symbol's primitive bounds with parser fallback."""
    x = float(symbol.get("x", symbol.get("x_mm", 0.0)) or 0.0)
    y = float(symbol.get("y", symbol.get("y_mm", 0.0)) or 0.0)
    lib_id = str(symbol.get("lib_id", "") or "")
    rotation = int(round(float(symbol.get("rotation", 0.0) or 0.0)))
    unit = int(symbol.get("unit", 1) or 1)
    bounds = None
    if lib_id and ":" in lib_id:
        library, symbol_name = _split_lib_id(lib_id)
        bounds = get_symbol_primitive_bounds(library, symbol_name, x, y, rotation, unit)
    return BBox(*(bounds if bounds is not None else _symbol_bbox_bounds(symbol)))


def _get_symbol_bboxes(sexpr_content: str) -> list[BBox]:
    symbols: list[dict[str, Any]] = []
    cursor = 0
    while cursor < len(sexpr_content):
        if sexpr_content.startswith(_SEXPR_SYMBOL_OPEN, cursor):
            block, length = _extract_block(sexpr_content, cursor)
            if block:
                parsed = _parse_symbol_block(block)
                if parsed is not None:
                    symbols.append(parsed)
                cursor += length
                continue
        cursor += 1
    bboxes = [_placed_symbol_bbox(symbol) for symbol in symbols]
    # Hierarchical sheets occupy space too: a wire crossing one is as wrong as a
    # wire crossing a symbol, and a sheet pin needs its sheet's box to be found
    # by _owning_bbox before it can be given an escape stub.
    bboxes.extend(_get_sheet_bboxes(sexpr_content))
    return bboxes


def _is_degenerate_wire_segment(segment: tuple[float, float, float, float]) -> bool:
    x1, y1, x2, y2 = segment
    return abs(x1 - x2) <= SNAP_TOLERANCE_MM and abs(y1 - y2) <= SNAP_TOLERANCE_MM


def _remove_wire_blocks(content: str) -> str:
    """Remove normalizable root wires, preserving zero-length native wire nodes."""
    spans: list[tuple[int, int]] = []
    for name, start, end in _top_level_sexpr_blocks(content):
        if name != "wire":
            continue
        parsed = _parse_wire_block(content[start:end])
        if parsed is None:
            continue
        coords = (parsed["x1"], parsed["y1"], parsed["x2"], parsed["y2"])
        if not _is_degenerate_wire_segment(coords):
            spans.append((start, end))
    if not spans:
        return content
    pieces: list[str] = []
    last = 0
    for start, end in spans:
        pieces.append(content[last:start])
        last = end
    pieces.append(content[last:])
    return "".join(pieces)


def _normalize_schematic_wire_connectivity(content: str) -> str:
    """Normalize exact wire duplicates without merging KiCad-authored runs."""
    wires = _extract_wires(content)
    segments = _wire_segments_from_content(content)
    deduped: list[tuple[float, float, float, float]] = []
    seen: set[tuple[tuple[float, float], tuple[float, float]]] = set()
    for segment in segments:
        if _is_degenerate_wire_segment(segment):
            continue
        key = _segment_key(segment)
        if key in seen:
            continue
        seen.add(key)
        (sx, sy), (ex, ey) = key
        deduped.append((sx, sy, ex, ey))
    if not deduped:
        return content

    uuid_map: dict[tuple[tuple[float, float], tuple[float, float]], str] = {}
    for wire in wires:
        if "uuid" not in wire:
            continue
        segment = (wire["x1"], wire["y1"], wire["x2"], wire["y2"])
        uuid_map[_segment_key(segment)] = wire["uuid"]

    updated = _remove_wire_blocks(content)
    normalized_blocks = [
        wire_block(*segment, uuid_str=uuid_map.get(_segment_key(segment))) for segment in deduped
    ]
    updated = _append_before_sheet_instances(updated, "\n".join(normalized_blocks))
    updated = _insert_junctions_for_batch(updated, _detect_t_intersections(deduped))

    # The normalizer may deduplicate wire nodes and add T-junctions, but it
    # must not change covered geometry or any non-wire/non-junction root node.
    # This is also enforced when sch_build_circuit opts into allow_node_loss.
    non_wire_before = [
        content[start:end]
        for name, start, end in _top_level_sexpr_blocks(content)
        if name not in {"wire", "junction"}
    ]
    non_wire_after = [
        updated[start:end]
        for name, start, end in _top_level_sexpr_blocks(updated)
        if name not in {"wire", "junction"}
    ]
    if non_wire_before != non_wire_after or {
        _segment_key(segment) for segment in segments if not _is_degenerate_wire_segment(segment)
    } != {
        _segment_key(segment)
        for segment in _wire_segments_from_content(updated)
        if not _is_degenerate_wire_segment(segment)
    }:
        raise SchematicWriteUnsafeError(
            "Refusing schematic wire normalization: it would change "
            "non-wire content or covered wire geometry."
        )
    return updated


def _extract_labels(content: str) -> list[dict[str, Any]]:
    labels: list[dict[str, Any]] = []
    for match in re.finditer(
        rf"\((?:label|global_label|hierarchical_label)\s+{_STRING_PATTERN}\s+"
        r"(?:\(shape\s+\w+\)\s+)?\(at\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\)",
        content,
    ):
        block, _ = _extract_block(content, match.start())
        labels.append(
            {
                "name": _unescape_sexpr_string(match.group(1)),
                "x": float(match.group(2)),
                "y": float(match.group(3)),
                "rotation": int(round(float(match.group(4)))),
                "justify": _label_justify_from_block(block) if block else "",
            }
        )
    return labels


def _label_justify_from_block(block: str) -> str:
    """Read the raw ``(justify ...)`` token string from a label block, if any."""
    justify_match = re.search(r"\(justify\s++([^)]*+)\)", block)
    return justify_match.group(1).strip() if justify_match else ""


def _strip_whitespace_before_closing_parens(effects_block: str) -> str:
    cleaned: list[str] = []
    cursor = 0
    while cursor < len(effects_block):
        if effects_block[cursor].isspace():
            end = cursor + 1
            while end < len(effects_block) and effects_block[end].isspace():
                end += 1
            if end == len(effects_block) or effects_block[end] != ")":
                cleaned.append(effects_block[cursor:end])
            cursor = end
        else:
            cleaned.append(effects_block[cursor])
            cursor += 1
    return "".join(cleaned)


def _set_label_justify(block: str, justify_value: str) -> str:
    """Insert, replace, or remove the ``(justify ...)`` node inside a label's
    ``(effects ...)`` block. An empty ``justify_value`` removes any existing
    override, restoring KiCad's centered default."""
    idx = block.find("(effects")
    if idx == -1:
        return block
    effects_block, eff_len = _extract_block(block, idx)
    jidx = effects_block.find("(justify")
    if jidx != -1:
        _, jlen = _extract_block(effects_block, jidx)
        effects_block = effects_block[:jidx] + effects_block[jidx + jlen :]
        effects_block = _strip_whitespace_before_closing_parens(effects_block)
    if justify_value:
        effects_block = effects_block[:-1].rstrip() + f" (justify {justify_value}))"
    return block[:idx] + effects_block + block[idx + eff_len :]


def _parse_label_block(block: str) -> dict[str, Any] | None:
    """Parse a single ``(label|global_label|hierarchical_label ...)`` block."""
    match = re.match(
        rf"\((label|global_label|hierarchical_label)\s+{_STRING_PATTERN}\s+"
        r"(?:\(shape\s+\w+\)\s+)?\(at\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\)",
        block,
    )
    if match is None:
        return None
    return {
        "kind": match.group(1),
        "name": _unescape_sexpr_string(match.group(2)),
        "x": float(match.group(3)),
        "y": float(match.group(4)),
        "rotation": int(round(float(match.group(5)))),
        "justify": _label_justify_from_block(block),
    }


def _extract_symbol_records(content: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    cursor = 0
    while cursor < len(content):
        if content.startswith(_SEXPR_SYMBOL_OPEN, cursor):
            block, length = _extract_block(content, cursor)
            if block:
                parsed = _parse_symbol_block(block)
                if parsed is not None:
                    records.append({"kind": "symbol", **parsed})
                cursor += length
                continue
        cursor += 1
    return records


def _extract_label_records(content: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for match in re.finditer(r"\((?:label|global_label|hierarchical_label)\b", content):
        block, _ = _extract_block(content, match.start())
        parsed = _parse_label_block(block)
        if parsed is not None:
            records.append(
                {
                    "kind": "label",
                    "label_type": parsed["kind"],
                    "name": parsed["name"],
                    "x": parsed["x"],
                    "y": parsed["y"],
                    "rotation": parsed["rotation"],
                }
            )
    return records


def _extract_wire_and_bus_records(content: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for wire in _extract_wires(content):
        signature = _wire_signature(
            float(wire["x1"]),
            float(wire["y1"]),
            float(wire["x2"]),
            float(wire["y2"]),
        )
        records.append(
            {
                "kind": "wire",
                "start": list(signature[0]),
                "end": list(signature[1]),
            }
        )
    for bus in _extract_buses(content):
        signature = _wire_signature(bus["x1"], bus["y1"], bus["x2"], bus["y2"])
        records.append(
            {
                "kind": "bus",
                "start": list(signature[0]),
                "end": list(signature[1]),
            }
        )
    return records


def _extract_point_records(content: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for kind in ("junction", "no_connect"):
        for match in re.finditer(
            rf"\({kind}\s+\(at\s+([-\d.]+)\s+([-\d.]+)\)",
            content,
        ):
            records.append(
                {
                    "kind": kind,
                    "x": float(match.group(1)),
                    "y": float(match.group(2)),
                }
            )
    return records


def _extract_document_records(content: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    title_block = _find_title_block(content)
    if title_block is not None:
        records.append({"kind": "document", "name": "title_block", "value": title_block[1]})
    paper_match = re.search(r"\(paper\b[^\n]*\)", content)
    if paper_match is not None:
        records.append({"kind": "document", "name": "paper", "value": paper_match.group(0)})
    return records


def _object_record_base_key(record: Mapping[str, Any]) -> str:
    kind = str(record["kind"])
    if kind == "symbol":
        return f"symbol:{record['reference']}:unit={record['unit']}"
    if kind == "label":
        return f"label:{record['label_type']}:{record['name']}"
    if kind in {"wire", "bus"}:
        return f"{kind}:{record['start']}->{record['end']}"
    if kind in {"junction", "no_connect"}:
        return f"{kind}:{record['x']},{record['y']}"
    return f"document:{record['name']}"


def _build_indexed_object_map(records: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        base = _object_record_base_key(record)
        grouped.setdefault(base, []).append(record)

    result: dict[str, dict[str, Any]] = {}
    for base, items in sorted(grouped.items()):
        ordered = sorted(items, key=lambda item: json.dumps(item, sort_keys=True))
        for index, item in enumerate(ordered, start=1):
            object_id = base if len(ordered) == 1 else f"{base}:occurrence={index}"
            result[object_id] = item
    return result


def _schematic_object_map(content: str) -> dict[str, dict[str, Any]]:
    records = [
        *_extract_symbol_records(content),
        *_extract_label_records(content),
        *_extract_wire_and_bus_records(content),
        *_extract_point_records(content),
        *_extract_document_records(content),
    ]
    return _build_indexed_object_map(records)


def _schematic_object_diff(before: str, after: str) -> list[dict[str, Any]]:
    before_objects = _schematic_object_map(before)
    after_objects = _schematic_object_map(after)
    changes: list[dict[str, Any]] = []
    for object_id in sorted(set(before_objects) | set(after_objects)):
        before_object = before_objects.get(object_id)
        after_object = after_objects.get(object_id)
        if before_object == after_object:
            continue
        if before_object is None:
            change = "added"
        elif after_object is None:
            change = "removed"
        else:
            change = "modified"
        source = after_object or before_object or {}
        changes.append(
            {
                "id": object_id,
                "kind": source.get("kind", "unknown"),
                "change": change,
                "before": before_object,
                "after": after_object,
            }
        )
    if not changes and before != after:
        changes.append(
            {
                "id": "document:schematic",
                "kind": "document",
                "change": "modified",
                "before": None,
                "after": None,
            }
        )
    return changes


def _visual_diff_state_names(sch_file: Path) -> tuple[str, str]:
    key = hashlib.sha256(str(sch_file.resolve()).encode("utf-8")).hexdigest()[:16]
    return f"visual-diff-{key}.json", f"visual-diff-{key}-before.kicad_sch"


def _record_schematic_visual_diff(sch_file: Path, before: str, after: str) -> None:
    state_name, snapshot_name = _visual_diff_state_names(sch_file)
    snapshot_path = _schematic_state_path(snapshot_name)
    _atomic_write_state(snapshot_path, before)
    changed_objects = _schematic_object_diff(before, after)
    changed_refs = sorted(
        {
            str(item.get("reference"))
            for change in changed_objects
            for item in (change.get("before"), change.get("after"))
            if isinstance(item, dict) and item.get("reference")
        }
    )
    changed_nets = sorted(
        {
            str(item.get("name"))
            for change in changed_objects
            for item in (change.get("before"), change.get("after"))
            if isinstance(item, dict) and item.get("kind") == "label" and item.get("name")
        }
    )
    _save_schematic_state(
        state_name,
        {
            "status": "ready",
            "schematic_path": str(sch_file.resolve()),
            "before_snapshot": str(snapshot_path),
            "before_sha256": hashlib.sha256(before.encode("utf-8")).hexdigest(),
            "after_sha256": hashlib.sha256(after.encode("utf-8")).hexdigest(),
            "changed_objects": changed_objects,
            "changed_refs": changed_refs,
            "changed_nets": changed_nets,
        },
    )


def _load_schematic_visual_diff(sch_file: Path) -> dict[str, Any] | None:
    state_name, _ = _visual_diff_state_names(sch_file)
    state_path = _schematic_state_path(state_name)
    if not state_path.is_file():
        return None
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return cast(dict[str, Any], payload)


def _get_schematic_file() -> Path:
    cfg = get_config()
    if cfg.sch_file is None or not cfg.sch_file.exists():
        raise ValueError(
            "No schematic file is configured. Call kicad_set_project() or set KICAD_MCP_SCH_FILE."
        )
    return cfg.sch_file


def _format_schematic_diagnostics(sch_file: Path) -> list[str]:
    """Render active schematic path diagnostics for file-backed read tools."""
    cfg = get_config()
    project_path = cfg.project_dir if cfg.project_dir is not None else "(not configured)"
    return [
        "Diagnostics:",
        "- Source: file-backed",
        f"- Active project path: {project_path}",
        f"- Schematic file: {sch_file}",
    ]


def _with_schematic_diagnostics(message: str, sch_file: Path) -> str:
    """Append active schematic diagnostics to an empty-state read response."""
    return "\n".join([message, *_format_schematic_diagnostics(sch_file)])


def project_schematic_files() -> list[Path]:
    """Return the active project's schematic files, including flat sibling sheets."""
    active = _get_schematic_file().resolve()
    cfg = get_config()
    root = cfg.project_file.parent if cfg.project_file is not None else active.parent
    if cfg.project_dir is not None:
        root = cfg.project_dir
    try:
        candidates = sorted(
            path.resolve()
            for path in root.glob("*.kicad_sch")
            if path.is_file() and not is_numbered_duplicate_kicad_file(path)
        )
    except OSError:
        candidates = []
    if active not in candidates and active.exists():
        candidates.insert(0, active)
    return candidates or [active]


def _sheet_contains_reference(
    path: Path, root: Path, active: Path, project_root: Path, reference: str
) -> bool:
    """Read only active or reachable project sheets when locating a symbol."""
    if not path.is_file():
        return False
    if path != root and path != active and find_instance_path(root, path) is None:
        return False
    resolve_under(project_root, path)
    return bool(_find_placed_symbol_blocks(path.read_text(encoding="utf-8"), reference))


def _resolve_symbol_schematic_file(reference: str) -> Path:
    """Resolve a unique placed reference within the active project hierarchy.

    Never guess which file to mutate when a reference occurs in distinct sheets.
    Reused multi-unit symbols in the *same* file remain a single edit target.
    """
    active = _get_schematic_file().resolve()
    root = _hierarchy_root_file() or active
    project_root = (get_config().project_dir or root.parent).resolve()
    candidates = [root, active, *(path for _name, path in _iter_child_sheet_paths(root))]
    # Retain the existing sibling-sheet discovery as a fallback if the native
    # hierarchy reader is not available; only accept linked project sheets.
    candidates.extend(project_schematic_files())
    found: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        path = candidate.resolve()
        if path in seen:
            continue
        seen.add(path)
        if _sheet_contains_reference(path, root.resolve(), active, project_root, reference):
            found.append(path)
    if len(found) > 1:
        names = ", ".join(path.name for path in sorted(found))
        raise ValueError(
            f"Reference '{reference}' is ambiguous across schematic sheets: {names}. "
            "Resolve duplicate references before editing."
        )
    return found[0] if found else active


def _transactional_write_for_symbol(
    reference: str, mutator: Callable[[str], str], *, allow_node_loss: bool = False
) -> str:
    """Route an existing-symbol mutation to its actual schematic file."""
    target = _resolve_symbol_schematic_file(reference)
    return transactional_write(mutator, target, allow_node_loss=allow_node_loss)


def _hierarchy_annotation_files() -> list[Path]:
    """Return project root and reachable child files, excluding unrelated siblings."""
    root = _hierarchy_root_file() or _get_schematic_file()
    cfg = get_config()
    project_root = (cfg.project_dir or root.parent).resolve()
    paths = [root, *(file for _name, file in _iter_child_sheet_paths(root))]
    paths.extend(project_schematic_files())
    ordered: list[Path] = []
    seen: set[Path] = set()
    for candidate in paths:
        resolved = candidate.resolve()
        if resolved in seen or not resolved.is_file():
            continue
        if resolved != root.resolve() and find_instance_path(root, resolved) is None:
            continue
        resolve_under(project_root, resolved)
        seen.add(resolved)
        ordered.append(resolved)
    return ordered


def _replace_schematic_with(value: str) -> Callable[[str], str]:
    """Capture a prevalidated schematic replacement for a transactional writer."""

    def replace(_original: str) -> str:
        return value

    return replace


def _commit_project_annotation(
    planned: dict[Path, list[tuple[str, str]]],
) -> None:
    """Preflight every sheet, write via existing atomic writer, roll back on failure."""
    with _SCHEMATIC_WRITE_LOCK:
        originals: dict[Path, str] = {}
        replacements: dict[Path, str] = {}
        for path, updates in planned.items():
            original = path.read_text(encoding="utf-8")
            mutated = rewrite_placed_symbol_references(original, updates, _project_name())
            _guard_schematic_structural_loss(path, original, mutated)
            mutated = _normalize_schematic_wire_connectivity(mutated)
            _validate_schematic_text(mutated)
            originals[path] = original
            replacements[path] = mutated

        committed: list[Path] = []
        try:
            for path, replacement in replacements.items():
                if replacement == originals[path]:
                    continue
                _transactional_write_to_schematic_file(path, _replace_schematic_with(replacement))
                committed.append(path)
        except Exception:
            for path in reversed(committed):
                _transactional_write_to_schematic_file(
                    path, _replace_schematic_with(originals[path]), allow_node_loss=True
                )
            raise


def _sort_symbols_for_annotation(symbols: list[dict[str, Any]], order: str) -> None:
    """Order symbols in place for sequential reference annotation.

    ``sheet`` numbers top-to-bottom then left-to-right; ``left_to_right`` numbers
    left-to-right then top-to-bottom; everything else falls back to alphabetical
    by existing reference.
    """
    if order == "sheet":
        symbols.sort(key=lambda item: (item["y"], item["x"]))
    elif order == "left_to_right":
        symbols.sort(key=lambda item: (item["x"], item["y"]))
    else:
        symbols.sort(key=lambda item: item["reference"])


def run_auto_annotate(start_number: int = 1, order: str = "alpha") -> str:
    """Module-level annotation runner — callable from project_auto_fix_loop.

    Renumbers all schematic references sequentially without requiring an MCP
    tool invocation.  Returns a human-readable summary string.
    """
    from ..models.schematic import AnnotateInput

    sch_file = _get_schematic_file()
    payload = AnnotateInput(start_number=start_number, order=order)
    data = parse_schematic_file(sch_file)
    symbols = list(data["symbols"])
    _sort_symbols_for_annotation(symbols, payload.order)

    counters: dict[str, int] = {}
    updates: list[tuple[str, str]] = []
    for symbol in symbols:
        prefix_match = re.match(r"([A-Za-z#]+)", symbol["reference"])
        prefix = prefix_match.group(1) if prefix_match else "U"
        counters.setdefault(prefix, payload.start_number)
        new_reference = f"{prefix}{counters[prefix]}"
        counters[prefix] += 1
        updates.append((symbol["reference"], new_reference))

    def mutator(current: str) -> str:
        return rewrite_placed_symbol_references(current, updates, _project_name())

    transactional_write(mutator)
    return f"Auto-annotated {len(updates)} symbol(s)."


def _placed_pin_points(sch_file: Path, content: str) -> list[tuple[tuple[float, float], str]]:
    """Return ``(point, "REF pin N")`` for every pin end of the placed symbols in a sheet."""
    data = parse_schematic_file(sch_file)
    mirrors = _placed_symbol_mirrors(content)
    points: list[tuple[tuple[float, float], str]] = []
    for symbol in data["symbols"]:
        library, symbol_name = _split_lib_id(str(symbol["lib_id"]))
        pins = get_pin_positions(
            library,
            symbol_name,
            float(symbol["x"]),
            float(symbol["y"]),
            int(symbol["rotation"]),
            int(symbol["unit"]),
            mirror=mirrors.get(_placed_symbol_key(symbol), ""),
        )
        for number, (x_mm, y_mm) in sorted(pins.items()):
            points.append((_coord_pair_key(x_mm, y_mm), f"{symbol['reference']} pin {number}"))
    for power in data["power_symbols"]:
        point = _coord_pair_key(float(power["x"]), float(power["y"]))
        points.append((point, f"{power.get('reference') or power.get('value', 'power')} pin 1"))
    return points


def _junction_points_by_end_count(
    wires: list[tuple[float, float, float, float]],
    pin_points: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Points where three or more wire ends and pin ends meet (KiCad's junction rule).

    A point that also lies on another wire's middle is left to the T detection;
    a point on a wire's middle with only pin ends is never returned, because a
    dot there would connect a pin KiCad leaves unconnected.
    """
    counts: dict[tuple[float, float], int] = {}
    for x1, y1, x2, y2 in wires:
        for point in (_coord_pair_key(x1, y1), _coord_pair_key(x2, y2)):
            counts[point] = counts.get(point, 0) + 1
    for point in pin_points:
        counts[point] = counts.get(point, 0) + 1
    return sorted(
        point
        for point, count in counts.items()
        if count >= 3 and not any(_point_on_segment_midpoint(point, wire) for wire in wires)
    )


def _pins_on_wire_middles(
    wires: list[tuple[float, float, float, float]],
    pin_points: list[tuple[tuple[float, float], str]],
) -> list[str]:
    """Describe pins that sit on a wire's middle where no wire ends (left unconnected)."""
    wire_ends = {_coord_pair_key(x, y) for x1, y1, x2, y2 in wires for x, y in ((x1, y1), (x2, y2))}
    return [
        f"{name} at ({point[0]:g}, {point[1]:g})"
        for point, name in pin_points
        if point not in wire_ends and any(_point_on_segment_midpoint(point, w) for w in wires)
    ]


def run_auto_add_missing_junctions(sheet: str | None = None, sheet_file: str | None = None) -> str:
    """Module-level missing-junction fixer for project_auto_fix_loop and sch_add_missing_junctions.

    Adds a junction where a wire ends on another wire's middle (a T) and where
    three or more wire ends and pin ends meet. Pins on a wire's middle are only
    reported. ``sheet``/``sheet_file`` select a child sheet; default is the
    active schematic.
    """
    if sheet or sheet_file:
        sch_file = _resolve_schematic_target(sheet=sheet, sheet_file=sheet_file).path
    else:
        sch_file = _get_schematic_file()
    before = sch_file.read_text(encoding="utf-8", errors="ignore")
    before_count = len(_existing_junction_points(before))
    pin_points = _placed_pin_points(sch_file, before)
    pin_ends = [point for point, _name in pin_points]

    def mutator(current: str) -> str:
        raw_wires = _wire_segments_from_content(current)
        points = _detect_t_intersections(_deduplicate_segments(raw_wires))
        points += _junction_points_by_end_count(raw_wires, pin_ends)
        return _insert_junctions_for_batch(current, points)

    transactional_write(mutator, sch_file)
    after = sch_file.read_text(encoding="utf-8", errors="ignore")
    inserted = max(0, len(_existing_junction_points(after)) - before_count)
    lines = [f"Inserted {inserted} missing junction(s)."]
    unconnected = _pins_on_wire_middles(_wire_segments_from_content(after), pin_points)
    if unconnected:
        lines.append(
            "Pins on a wire's middle with no junction (KiCad leaves these unconnected; "
            "add a junction only if the connection is intended):"
        )
        lines.extend(f"- {entry}" for entry in unconnected)
    return "\n".join(lines)


def _get_symbol_library_dir() -> Path:
    cfg = get_config()
    if cfg.symbol_library_dir is None or not cfg.symbol_library_dir.exists():
        raise FileNotFoundError("No KiCad symbol library directory is configured.")
    return cfg.symbol_library_dir


def _schematic_project_dir() -> Path | None:
    cfg = get_config()
    if cfg.project_file is not None:
        return cfg.project_file.parent
    if cfg.project_dir is not None:
        return cfg.project_dir
    return None


def _resolve_kicad_table_uri(uri: str, project_dir: Path | None) -> str:
    def _sub(match: re.Match[str]) -> str:
        name = match.group(1)
        if name == "KIPRJMOD" and project_dir is not None:
            return str(project_dir)
        return os.environ.get(name, match.group(0))

    return re.sub(r"\$\{([A-Za-z_]\w*)\}", _sub, uri)


def _project_symbol_library_files() -> dict[str, Path]:
    project_dir = _schematic_project_dir()
    if project_dir is None:
        return {}
    table = project_dir / "sym-lib-table"
    try:
        content = table.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return {}

    files: dict[str, Path] = {}
    for chunk in re.split(r"\(lib\b", content)[1:]:
        name = re.search(r'\(name\s+"?([^")\s]+)"?\)', chunk)
        type_ = re.search(r'\(type\s+"?([^")\s]+)"?\)', chunk)
        uri = re.search(r'\(uri\s+"([^"]+)"\)', chunk)
        if not (name and uri):
            continue
        if type_ and type_.group(1).lower() != "kicad":
            continue
        resolved = Path(_resolve_kicad_table_uri(uri.group(1), project_dir))
        if resolved.exists():
            files.setdefault(name.group(1), resolved)
    return files


def _symbol_library_file(library: str) -> Path | None:
    try:
        configured = configured_library(_get_symbol_library_dir(), library)
    except FileNotFoundError:
        configured = None
    if configured is not None:
        return configured
    project_file = _project_symbol_library_files().get(library)
    if project_file is not None and (project_file.is_file() or unpacked_library(project_file)):
        return project_file
    return None


def rotate_point(x: float, y: float, angle_deg: float) -> tuple[float, float]:
    """Rotate a point around the origin."""
    radians = math.radians(angle_deg)
    cos_a = math.cos(radians)
    sin_a = math.sin(radians)
    return (round(x * cos_a - y * sin_a, 4), round(x * sin_a + y * cos_a, 4))


def _place_pin(
    px: float, py: float, sym_x: float, sym_y: float, rotation: int, mirror: str = ""
) -> tuple[float, float]:
    """Map a library pin coordinate to its schematic position, as KiCad does."""
    # Library Y points up and schematic Y points down, so KiCad's
    # counter-clockwise symbol rotation is -rotation after the Y flip.
    rx, ry = rotate_point(px, -py, -rotation)
    # KiCad applies (mirror x|y) after rotating, in schematic space.
    if mirror == "x":
        ry = -ry
    elif mirror == "y":
        rx = -rx
    return (round(sym_x + rx, 4), round(sym_y + ry, 4))


def load_lib_symbol(library: str, symbol_name: str) -> str | None:
    """Load a symbol definition from a KiCad symbol library.

    Plain symbols are returned with their top-level name qualified by the
    library prefix. Derived ``(extends ...)`` symbols are *flattened* into a
    single self-contained symbol -- the way KiCad caches symbols inside a
    schematic -- so the embedded body/pins render at exactly the coordinates
    ``get_pin_positions`` reports. (Embedding the raw extends form instead left
    the derived symbol's pins rendered off their reported positions, so labels
    placed on them dangled in ERC.)
    """
    sym_file = _symbol_library_file(library)
    if sym_file is None:
        return None

    blocks = _read_symbol_blocks(sym_file, symbol_name)
    if not blocks:
        return None

    if len(blocks) == 1:
        block = blocks[0]
        block_name = _symbol_block_name(block)
        if block_name is not None and not block_name.startswith(f"{library}:"):
            block = block.replace(f'(symbol "{block_name}"', f'(symbol "{library}:{block_name}"', 1)
        return block

    return _flatten_extends_symbol(library, symbol_name, blocks)


def _flatten_extends_symbol(library: str, symbol_name: str, blocks: list[str]) -> str:
    """Collapse an ``(extends ...)`` chain into one self-contained symbol.

    ``blocks`` must be nonempty and ordered from oldest ancestor to leaf; an
    empty list raises ``IndexError``. Top-level properties introduced at each
    derived level are retained, with later definitions taking precedence.

    KiCad does not keep the extends relationship when it caches a symbol inside a
    schematic: it copies the base symbol's graphic child units into the derived
    symbol and renames them to the derived symbol's prefix. We reproduce that so
    the embedded derived symbol behaves like a normal (non-derived) symbol and
    its pins land where ``get_pin_positions`` reports.
    """
    # The base is the nearest ancestor that actually defines body/pin child
    # units; _collect_symbol_blocks returns ancestors first, the derived last.
    base = blocks[0]
    base_name = _symbol_block_name(base) or ""
    for block in blocks:
        if _extract_child_symbol_blocks(block):
            base = block
            base_name = _symbol_block_name(block) or ""
            break

    flat = base
    # Re-prefix the graphic child units (e.g. "BASE_0_1" -> "DERIVED_0_1") so
    # KiCad associates them with the flattened, derived-named symbol.
    if base_name and base_name != symbol_name:
        flat = flat.replace(f'(symbol "{base_name}_', f'(symbol "{symbol_name}_')
    # Qualify the top-level symbol name with the library prefix and derived name.
    if base_name:
        flat = flat.replace(f'(symbol "{base_name}"', f'(symbol "{library}:{symbol_name}"', 1)
    # Keep values introduced or overridden at every level of the inheritance chain.
    for derived in blocks[1:]:
        for prop_name, derived_prop in _symbol_property_blocks(derived).items():
            # KiCad treats a blank Footprint in an inherited symbol as
            # "use the parent's default", not an override to an empty string.
            # Flattening it to "" creates a lib_symbol_mismatch in native ERC.
            if (
                prop_name == "Footprint"
                and re.match(r'\(property\s+"Footprint"\s+""\s', derived_prop)
                and "Footprint" in _symbol_property_blocks(flat)
            ):
                continue
            flat = _merge_inherited_symbol_property(flat, prop_name, derived_prop)
    return flat


def _merge_inherited_symbol_property(flat: str, name: str, property_block: str) -> str:
    """Return ``flat`` with the top-level property ``name`` replaced or inserted.

    ``property_block`` is the complete ``(property ...)`` expression. Missing
    properties are inserted before the first child geometry unit, or before the
    symbol's closing parenthesis when no such unit is found.
    """
    inherited = _symbol_property_blocks(flat).get(name)
    if inherited:
        return flat.replace(inherited, property_block, 1)
    # Insert before the first child graphic unit; never put a property inside it.
    match = re.search(r'(?m)^([ \t]*)\(symbol "[^"\n]+_\d+_\d+"', flat)
    if match:
        at = match.start()
        return flat[:at] + match.group(1) + property_block + "\n" + flat[at:]
    at = flat.rfind(")")
    return flat[:at] + "\n\t\t" + property_block + "\n\t" + flat[at:]


def _symbol_property_blocks(block: str) -> dict[str, str]:
    """Return ``{property_name: "(property ...)" block}`` for a symbol's own
    top-level properties (nested child sub-symbols are ignored)."""
    shell = _strip_child_symbol_blocks(block)
    props: dict[str, str] = {}
    cursor = 0
    while True:
        idx = shell.find('(property "', cursor)
        if idx < 0:
            break
        prop_block, consumed = _extract_block(shell, idx)
        cursor = idx + max(consumed, 1)
        if not prop_block:
            continue
        match = re.match(r'\(property\s+"([^"]+)"', prop_block)
        if match:
            props.setdefault(match.group(1), prop_block)
    return props


def _find_symbol_block(content: str, symbol_name: str) -> str | None:
    """Extract a single symbol block from a KiCad symbol library file."""
    start_marker = f'(symbol "{symbol_name}"'
    start = content.find(start_marker)
    if start == -1:
        return None
    block, _ = _extract_block(content, start)
    return block or None


def _find_symbol_extends(block: str) -> str | None:
    match = re.search(r'\(extends\s+"([^"]+)"\)', block)
    return match.group(1) if match else None


_LIBRARY_SYMBOL_NAME = re.compile(r'\(symbol\s+"((?:\\.|[^"\\])*)"')
_MAX_CACHED_LIBRARY_BYTES = 4 * 1024 * 1024


def _library_symbol_blocks(content: str) -> dict[str, str]:
    """Index actual library-root definitions, not child drawing units."""
    symbols: dict[str, str] = {}
    for kind, block in iter_root_children(content):
        if kind == "symbol" and (match := _LIBRARY_SYMBOL_NAME.match(block)):
            symbols.setdefault(_unescape_sexpr_string(match.group(1)), block)
    return symbols


@lru_cache(maxsize=4)
def _read_cached_library_symbols(content: str) -> dict[str, str]:
    return _library_symbol_blocks(content)


def _library_symbols_from_file(path: Path) -> dict[str, str]:
    if unpacked_library(path):
        symbols: dict[str, str] = {}
        for member in library_members(path):
            for name, block in _library_symbols_from_file(member).items():
                symbols.setdefault(name, block)
        return symbols
    # Filesystems can report identical metadata for different contents, notably
    # after rapid same-size edits on Windows. Cache parsing, not disk reads.
    raw = path.read_bytes()
    content = raw.decode("utf-8", errors="ignore").replace("\r\n", "\n").replace("\r", "\n")
    if len(raw) > _MAX_CACHED_LIBRARY_BYTES:
        return _library_symbol_blocks(content)
    return _read_cached_library_symbols(content)


def _symbol_inheritance_chain(
    symbols: Mapping[str, str], symbol_name: str, visited: set[str] | None = None
) -> list[str]:
    seen = visited if visited is not None else set()
    chain: list[str] = []
    current: str | None = symbol_name
    while current is not None and current not in seen:
        seen.add(current)
        block = symbols.get(current)
        if block is None:
            break
        chain.append(block)
        current = _find_symbol_extends(block)
    chain.reverse()
    return chain


def _collect_symbol_blocks(
    content: str, symbol_name: str, visited: set[str] | None = None
) -> list[str]:
    return _symbol_inheritance_chain(_library_symbol_blocks(content), symbol_name, visited)


def _unpacked_symbol_chain(path: Path, symbol_name: str) -> list[str]:
    """Resolve the exact member and every ancestor; never embed a partial chain."""
    chain: list[str] = []
    seen: set[str] = set()
    current: str | None = symbol_name
    while current is not None:
        if current in seen:
            return []
        seen.add(current)
        member = find_member(path, current)
        if member is None:
            return []
        definitions = _library_symbols_from_file(member)
        block = definitions.get(current)
        if block is None or len(definitions) != 1:
            return []
        chain.append(block)
        current = _find_symbol_extends(block)
    return list(reversed(chain))


def _read_symbol_blocks(path: Path, symbol_name: str) -> list[str]:
    if unpacked_library(path):
        return _unpacked_symbol_chain(path, symbol_name)
    return _symbol_inheritance_chain(_library_symbols_from_file(path), symbol_name)


def _symbol_block_name(block: str) -> str | None:
    match = re.match(r'\(symbol\s+"([^"]+)"', block.lstrip())
    return match.group(1) if match else None


def _skip_quoted_symbol_text(block: str, cursor: int) -> int:
    """Move past a quoted S-expression string, including escaped quote characters."""
    cursor += 1
    escaped = False
    while cursor < len(block):
        char = block[cursor]
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == '"':
            return cursor + 1
        cursor += 1
    return cursor


def _extract_child_symbol_blocks(block: str) -> list[tuple[str, str]]:
    children: list[tuple[str, str]] = []
    depth = 0
    cursor = 0
    while cursor < len(block):
        char = block[cursor]
        if char == '"':
            cursor = _skip_quoted_symbol_text(block, cursor)
            continue
        if char == "(":
            if depth == 1 and block.startswith('(symbol "', cursor):
                child_block, length = _extract_block(block, cursor)
                child_name = _symbol_block_name(child_block)
                if child_block and child_name is not None:
                    children.append((child_name, child_block))
                cursor += max(length, 1)
                continue
            depth += 1
        elif char == ")":
            depth -= 1
        cursor += 1
    return children


def _strip_child_symbol_blocks(block: str) -> str:
    stripped = block
    for _, child_block in _extract_child_symbol_blocks(block):
        stripped = stripped.replace(child_block, "")
    return stripped


def _extract_pin_definitions(block: str) -> dict[str, tuple[float, float]]:
    return {
        record["number"]: (float(record["x"]), float(record["y"]))
        for record in _extract_pin_records(block)
    }


def _extract_pin_records(block: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    cursor = 0
    while cursor < len(block):
        pin_start = block.find("(pin", cursor)
        if pin_start < 0:
            break
        pin_block, consumed = _extract_block(block, pin_start)
        cursor = pin_start + max(consumed, 1)
        if not pin_block:
            continue
        at_match = re.search(
            r"\(at\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\)",
            pin_block,
        )
        number_match = re.search(r'\(number\s+"([^"]+)"', pin_block)
        if at_match is None or number_match is None:
            continue
        name_match = re.search(r'\(name\s+"([^"]*)"', pin_block)
        # The electrical type is the first token after "(pin", e.g. "(pin power_in line".
        etype_match = re.match(r"\(pin\s+([a-z_]+)\b", pin_block)
        records.append(
            {
                "x": float(at_match.group(1)),
                "y": float(at_match.group(2)),
                # KiCad's pin angle points from the connection point toward the
                # symbol body, so a wire leaves at ``orientation + 180``.
                "orientation": float(at_match.group(3)),
                "name": name_match.group(1) if name_match else "",
                "number": number_match.group(1),
                "etype": etype_match.group(1) if etype_match else "unspecified",
            }
        )
    return records


def _normalize_pin_alias(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.casefold())


def _merge_pin_alias(
    aliases: dict[str, tuple[float, float]],
    conflicts: set[str],
    alias: str,
    point: tuple[float, float],
) -> None:
    if not alias:
        return
    existing = aliases.get(alias)
    if existing is None:
        aliases[alias] = point
        return
    if existing != point:
        conflicts.add(alias)


def _pin_alias_positions(
    block: str,
    sym_x: float,
    sym_y: float,
    rotation: int,
    mirror: str = "",
) -> dict[str, tuple[float, float]]:
    """Return ``{alias: position}`` for a symbol block's pins.

    Exact identifiers (pin number, pin name, and their case-folds) use *keep the
    first occurrence* semantics: a connector that repeats a name across contacts
    of the same signal (a USB-C receptacle exposes ``D+``/``D-`` on two contacts
    each) still resolves that name instead of being dropped as ambiguous. Only
    the *normalized* aliases (which fold ``D+`` and ``D-`` both to ``d``) are
    conflict-dropped, so a genuinely ambiguous fuzzy match never mis-resolves.
    """
    exact: dict[str, tuple[float, float]] = {}
    fuzzy: dict[str, tuple[float, float]] = {}
    fuzzy_conflicts: set[str] = set()
    for record in _extract_pin_records(block):
        point = _place_pin(
            float(record["x"]),
            float(record["y"]),
            sym_x,
            sym_y,
            rotation,
            mirror,
        )
        number = str(record["number"])
        name = str(record["name"])
        for identifier in (number, name, number.casefold(), name.casefold()):
            if identifier:
                exact.setdefault(identifier, point)
        for alias in (_normalize_pin_alias(number), _normalize_pin_alias(name)):
            _merge_pin_alias(fuzzy, fuzzy_conflicts, alias, point)
    for alias in fuzzy_conflicts:
        fuzzy.pop(alias, None)
    merged = dict(fuzzy)
    merged.update(exact)  # exact identifiers win over normalized aliases
    return merged


def _child_units_from_block(block_name: str, block: str) -> tuple[set[int], bool]:
    """Read unit suffixes and detect unit-zero shared pins without losing fallback."""
    units: set[int] = set()
    has_shared_pins = False
    prefix = f"{block_name}_"
    for child_name, child_block in _extract_child_symbol_blocks(block):
        if not child_name.startswith(prefix):
            continue
        unit_str, _, _ = child_name[len(prefix) :].partition("_")
        if not unit_str.isdigit():
            continue
        unit_value = int(unit_str)
        if unit_value >= 1:
            units.add(unit_value)
        elif _extract_pin_definitions(child_block):
            has_shared_pins = True
    return units, has_shared_pins


def _available_units_from_blocks(blocks: list[str]) -> set[int]:
    units: set[int] = set()
    has_pins = False
    for block in blocks:
        if _extract_pin_definitions(_strip_child_symbol_blocks(block)):
            has_pins = True
        block_name = _symbol_block_name(block)
        if block_name is None:
            continue
        block_units, shared_pins = _child_units_from_block(block_name, block)
        units.update(block_units)
        has_pins = has_pins or shared_pins
    if not units and has_pins:
        units.add(1)
    return units


def _child_pin_definitions_for_unit(block: str, unit: int) -> dict[str, tuple[float, float]]:
    """Collect requested unit pins, including the KiCad shared unit-zero pins."""
    block_name = _symbol_block_name(block)
    if block_name is None:
        return {}
    unit_prefixes = (f"{block_name}_{unit}_", f"{block_name}_0_")
    pins: dict[str, tuple[float, float]] = {}
    for child_name, child_block in _extract_child_symbol_blocks(block):
        if child_name.startswith(unit_prefixes):
            pins.update(_extract_pin_definitions(child_block))
    return pins


def get_pin_positions(
    library: str,
    symbol_name: str,
    sym_x: float,
    sym_y: float,
    rotation: int = 0,
    unit: int = 1,
    mirror: str = "",
) -> dict[str, tuple[float, float]]:
    """Calculate absolute pin tip positions for a symbol placement.

    ``mirror`` is the placed symbol's ``(mirror x|y)`` axis, or ``""``.
    """
    sym_file = _symbol_library_file(library)
    if sym_file is None:
        return {}

    blocks = _read_symbol_blocks(sym_file, symbol_name)
    if not blocks:
        return {}
    available_units = _available_units_from_blocks(blocks)
    if available_units and unit not in available_units:
        return {}

    pins: dict[str, tuple[float, float]] = {}
    for block in blocks:
        direct_pins = _extract_pin_definitions(_strip_child_symbol_blocks(block))
        for pin_number, (px, py) in direct_pins.items():
            pins[pin_number] = _place_pin(px, py, sym_x, sym_y, rotation, mirror)

        for pin_number, (px, py) in _child_pin_definitions_for_unit(block, unit).items():
            # KiCad's pin (at x y angle) coordinate is the electrical connection point.
            pins[pin_number] = _place_pin(px, py, sym_x, sym_y, rotation, mirror)
    return pins


def _load_symbol_blocks_for_unit(
    library: str,
    symbol_name: str,
    unit: int,
    sch_dir: Path | None,
) -> list[str] | None:
    sym_file = _symbol_library_file(library)
    if sym_file is None and sch_dir is not None:
        sym_file = configured_library(sch_dir / "symbols", library)
    if sym_file is None:
        return None
    blocks = _read_symbol_blocks(sym_file, symbol_name)
    if not blocks:
        return None
    available_units = _available_units_from_blocks(blocks)
    if available_units and unit not in available_units:
        return None
    return blocks


def get_pin_metadata(
    library: str,
    symbol_name: str,
    unit: int = 1,
    *,
    sch_dir: Path | None = None,
) -> dict[str, dict[str, str]]:
    """Return ``{pin_number: {"name", "etype"}}`` for a symbol's pins.

    Mirrors :func:`get_pin_positions`' block/unit traversal but carries the pin
    name and electrical type so design-rule checks can reason about power, input,
    and no-connect pins rather than only geometry.

    ``sch_dir`` is an optional fallback directory; if the library is not found
    via the global config, the function also checks ``<sch_dir>/symbols/``.
    """
    blocks = _load_symbol_blocks_for_unit(library, symbol_name, unit, sch_dir)
    if blocks is None:
        return {}

    meta: dict[str, dict[str, str]] = {}

    def _record(record: dict[str, Any]) -> None:
        meta[record["number"]] = {
            "name": str(record.get("name", "")),
            "etype": str(record.get("etype", "unspecified")),
        }

    for block in blocks:
        for record in _extract_pin_records(_strip_child_symbol_blocks(block)):
            _record(record)
        block_name = _symbol_block_name(block)
        if block_name is None:
            continue
        unit_prefixes = (f"{block_name}_{unit}_", f"{block_name}_0_")
        for child_name, child_block in _extract_child_symbol_blocks(block):
            if not child_name.startswith(unit_prefixes):
                continue
            for record in _extract_pin_records(child_block):
                _record(record)
    return meta


def _column_stub_direction(
    px: float, py: float, ox: float, oy: float, edge_tol: float
) -> tuple[float, float]:
    if abs(ox - px) <= edge_tol:
        return (0.0, (1.0 if py >= oy else -1.0))
    return ((1.0 if px >= ox else -1.0), 0.0)


def _row_stub_direction(
    px: float, py: float, ox: float, oy: float, edge_tol: float
) -> tuple[float, float]:
    if abs(oy - py) <= edge_tol:
        return ((1.0 if px >= ox else -1.0), 0.0)
    return (0.0, (1.0 if py >= oy else -1.0))


def _degenerate_stub_direction(
    px: float,
    py: float,
    ox: float,
    oy: float,
    x_span: float,
    y_span: float,
    edge_tol: float,
) -> tuple[float, float] | None:
    if x_span <= edge_tol and y_span > edge_tol:
        return _column_stub_direction(px, py, ox, oy, edge_tol)
    if y_span <= edge_tol and x_span > edge_tol:
        return _row_stub_direction(px, py, ox, oy, edge_tol)
    return None


def _edge_stub_direction(
    px: float,
    py: float,
    min_x: float,
    max_x: float,
    min_y: float,
    max_y: float,
    x_span: float,
    y_span: float,
    edge_tol: float,
) -> tuple[float, float] | None:
    if x_span > edge_tol:
        if abs(px - min_x) <= edge_tol:
            return (-1.0, 0.0)
        if abs(px - max_x) <= edge_tol:
            return (1.0, 0.0)
    if y_span > edge_tol:
        if abs(py - min_y) <= edge_tol:
            return (0.0, -1.0)
        if abs(py - max_y) <= edge_tol:
            return (0.0, 1.0)
    return None


def _origin_pin_label_stub_direction(
    px: float, py: float, ox: float, oy: float
) -> tuple[float, float]:
    """Preserve the original dominant-axis fallback for interior symbol pins."""
    dx, dy = px - ox, py - oy
    if abs(dx) >= abs(dy):
        return ((1.0 if dx >= 0 else -1.0), 0.0)
    return (0.0, (1.0 if dy >= 0 else -1.0))


def _pin_label_stub_direction(
    pin_point: tuple[float, float],
    symbol_origin: tuple[float, float],
    all_pin_points: Iterable[tuple[float, float]],
) -> tuple[float, float]:
    """Return an outward unit vector for a pin-label stub.

    Dense/tall symbols such as MCU modules often have side pins whose
    vertical distance from the symbol origin is larger than their horizontal
    distance.  Using the origin as a dominant-axis proxy makes those side pins
    stub vertically, which can overlap adjacent side-pin stubs and short nets.

    Prefer the actual outer pin extents: pins on the left/right edge stub
    horizontally, pins on the top/bottom edge stub vertically.  Fall back to
    the historical origin-based dominant axis only for interior pins or
    degenerate one-dimensional symbols.

    For a degenerate row/column the body center decides the axis: a center on
    the row/column means the pins point along it (two-terminal parts), so the
    stub follows the axis and the terminal label stays horizontal; a center off
    it means a connector edge, so the stub stays perpendicular.
    """
    px, py = pin_point
    ox, oy = symbol_origin
    points = list(all_pin_points)
    if points:
        xs = [x for x, _ in points]
        ys = [y for _, y in points]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        edge_tol = 1e-3
        x_span = max_x - min_x
        y_span = max_y - min_y
        if degen := _degenerate_stub_direction(px, py, ox, oy, x_span, y_span, edge_tol):
            return degen
        if edge := _edge_stub_direction(
            px, py, min_x, max_x, min_y, max_y, x_span, y_span, edge_tol
        ):
            return edge

    return _origin_pin_label_stub_direction(px, py, ox, oy)


def _merge_symbol_block_pin_aliases(
    aliases: dict[str, tuple[float, float]],
    block: str,
    unit: int,
    sym_x: float,
    sym_y: float,
    rotation: int,
    mirror: str,
) -> None:
    """Merge direct and eligible child-unit aliases, preserving first-wins order."""
    for alias, point in _pin_alias_positions(
        _strip_child_symbol_blocks(block), sym_x, sym_y, rotation, mirror
    ).items():
        aliases.setdefault(alias, point)

    block_name = _symbol_block_name(block)
    if block_name is None:
        return
    unit_prefixes = (f"{block_name}_{unit}_", f"{block_name}_0_")
    for child_name, child_block in _extract_child_symbol_blocks(block):
        if not child_name.startswith(unit_prefixes):
            continue
        for alias, point in _pin_alias_positions(
            child_block, sym_x, sym_y, rotation, mirror
        ).items():
            aliases.setdefault(alias, point)


def get_pin_alias_positions(
    library: str,
    symbol_name: str,
    sym_x: float,
    sym_y: float,
    rotation: int = 0,
    unit: int = 1,
    mirror: str = "",
) -> dict[str, tuple[float, float]]:
    """Return a lookup for pin numbers, names, and normalized aliases."""
    sym_file = _symbol_library_file(library)
    if sym_file is None:
        return {}

    blocks = _read_symbol_blocks(sym_file, symbol_name)
    if not blocks:
        return {}
    available_units = _available_units_from_blocks(blocks)
    if available_units and unit not in available_units:
        return {}

    # Each block already resolves its own exact/normalized aliases; merge blocks
    # with keep-first so a name resolved in one block is not dropped by a repeat
    # in another.
    aliases: dict[str, tuple[float, float]] = {}
    for block in blocks:
        _merge_symbol_block_pin_aliases(aliases, block, unit, sym_x, sym_y, rotation, mirror)

    return aliases


def get_symbol_available_units(library: str, symbol_name: str) -> set[int]:
    """Return supported symbol units from the KiCad library."""
    sym_file = _symbol_library_file(library)
    if sym_file is None:
        return set()

    blocks = _read_symbol_blocks(sym_file, symbol_name)
    if not blocks:
        return set()
    return _available_units_from_blocks(blocks)


def symbol_exists(library: str, symbol_name: str) -> bool | None:
    """Return whether ``library:symbol_name`` is present in the library.

    ``None`` means the library file itself could not be located by this headless
    reader, so callers must NOT treat the symbol as missing (it may resolve via a
    library table this reader does not see). ``False`` means the library was found
    but does not contain the symbol — a genuine "not found".
    """
    sym_file = _symbol_library_file(library)
    if sym_file is None:
        return None
    return bool(_read_symbol_blocks(sym_file, symbol_name))


def suggest_symbol_names(library: str, symbol_name: str, *, limit: int = 3) -> list[str]:
    """Return up to ``limit`` close top-level symbol names from ``library``.

    Used to turn a wrong/non-existent symbol name into an actionable hint (e.g.
    ``USB_C_Receptacle_USB2.0`` -> ``USB_C_Receptacle_USB2.0_16P``).
    """
    sym_file = _symbol_library_file(library)
    if sym_file is None:
        return []
    tops = _library_symbols_from_file(sym_file)
    target = symbol_name.lower()

    def _score(name: str) -> int:
        low = name.lower()
        if low == target:
            return 0
        if low.startswith(target) or target.startswith(low):
            return 1
        # longest shared prefix length (higher = closer); negate for ascending sort
        shared = 0
        for a, b in zip(low, target, strict=False):
            if a != b:
                break
            shared += 1
        return 100 - shared if shared >= 4 else 999

    scored = sorted(((_score(n), n) for n in tops), key=lambda t: (t[0], t[1]))
    return [name for score, name in scored if score < 999][:limit]


def _validate_symbol_resolves(library: str, symbol_name: str) -> None:
    """Raise a clear error if ``library:symbol_name`` is provably missing.

    No-op when the library cannot be located (``symbol_exists`` returns ``None``)
    so symbols from library tables this reader does not see are not false-rejected.
    """
    if symbol_exists(library, symbol_name) is False:
        suggestions = suggest_symbol_names(library, symbol_name)
        hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
        raise ValueError(
            f"Symbol '{library}:{symbol_name}' was not found in library '{library}'. "
            f"Search with lib_search_symbols and use the exact symbol name.{hint}"
        )


def _format_available_units(units: set[int]) -> str:
    return ", ".join(str(unit) for unit in sorted(units)) if units else "unknown"


def _manhattan_segments(
    start: tuple[float, float],
    end: tuple[float, float],
    snap_to_grid: bool,
) -> list[tuple[float, float, float, float]]:
    x1, y1, x2, y2 = _snap_line(start[0], start[1], end[0], end[1], snap_to_grid)
    if abs(x1 - x2) <= SNAP_TOLERANCE_MM and abs(y1 - y2) <= SNAP_TOLERANCE_MM:
        return []
    if abs(x1 - x2) <= SNAP_TOLERANCE_MM or abs(y1 - y2) <= SNAP_TOLERANCE_MM:
        return [(x1, y1, x2, y2)]
    return [(x1, y1, x2, y1), (x2, y1, x2, y2)]


def _segment_key(
    segment: tuple[float, float, float, float],
) -> tuple[tuple[float, float], tuple[float, float]]:
    start = (round(segment[0], 4), round(segment[1], 4))
    end = (round(segment[2], 4), round(segment[3], 4))
    return (start, end) if start <= end else (end, start)


def _point_on_segment_midpoint(
    point: tuple[float, float],
    segment: tuple[float, float, float, float],
) -> bool:
    px, py = point
    x1, y1, x2, y2 = segment
    endpoints = {_coord_pair_key(x1, y1), _coord_pair_key(x2, y2)}
    if _coord_pair_key(px, py) in endpoints:
        return False
    if abs(x1 - x2) <= SNAP_TOLERANCE_MM:
        return (
            abs(px - x1) <= SNAP_TOLERANCE_MM
            and min(y1, y2) + SNAP_TOLERANCE_MM < py < max(y1, y2) - SNAP_TOLERANCE_MM
        )
    if abs(y1 - y2) <= SNAP_TOLERANCE_MM:
        return (
            abs(py - y1) <= SNAP_TOLERANCE_MM
            and min(x1, x2) + SNAP_TOLERANCE_MM < px < max(x1, x2) - SNAP_TOLERANCE_MM
        )
    return False


def _detect_t_intersections(
    wires: list[tuple[float, float, float, float]],
) -> list[tuple[float, float]]:
    """Return wire endpoints that land on another wire's interior."""
    junctions: set[tuple[float, float]] = set()
    for index, segment in enumerate(wires):
        endpoints = ((segment[0], segment[1]), (segment[2], segment[3]))
        for point in endpoints:
            if any(
                other_index != index and _point_on_segment_midpoint(point, other)
                for other_index, other in enumerate(wires)
            ):
                junctions.add(_coord_pair_key(point[0], point[1]))
    return sorted(junctions)


def _unique_non_zero_segments(
    segments: Sequence[tuple[float, float, float, float]],
) -> list[tuple[float, float, float, float]]:
    unique: dict[
        tuple[tuple[float, float], tuple[float, float]],
        tuple[float, float, float, float],
    ] = {}
    for segment in segments:
        x1, y1, x2, y2 = segment
        if abs(x1 - x2) <= SNAP_TOLERANCE_MM and abs(y1 - y2) <= SNAP_TOLERANCE_MM:
            continue
        key = _segment_key(segment)
        if key not in unique:
            (sx, sy), (ex, ey) = key
            unique[key] = (sx, sy, ex, ey)
    return list(unique.values())


def _partition_segments(
    segments: Iterable[tuple[float, float, float, float]],
) -> tuple[
    dict[float, list[tuple[float, float]]],
    dict[float, list[tuple[float, float]]],
    list[tuple[float, float, float, float]],
]:
    horizontal: dict[float, list[tuple[float, float]]] = {}
    vertical: dict[float, list[tuple[float, float]]] = {}
    diagonal: list[tuple[float, float, float, float]] = []
    for x1, y1, x2, y2 in segments:
        if abs(y1 - y2) <= SNAP_TOLERANCE_MM:
            horizontal.setdefault(round(y1, 4), []).append((min(x1, x2), max(x1, x2)))
        elif abs(x1 - x2) <= SNAP_TOLERANCE_MM:
            vertical.setdefault(round(x1, 4), []).append((min(y1, y2), max(y1, y2)))
        else:
            diagonal.append((x1, y1, x2, y2))
    return horizontal, vertical, diagonal


def _merge_1d_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    merged: list[tuple[float, float]] = []
    if not intervals:
        return merged
    sorted_intervals = sorted(intervals)
    current_start, current_end = sorted_intervals[0]
    for start, end in sorted_intervals[1:]:
        if start <= current_end + SNAP_TOLERANCE_MM:
            current_end = max(current_end, end)
        else:
            merged.append((current_start, current_end))
            current_start, current_end = start, end
    merged.append((current_start, current_end))
    return merged


def _merge_horizontal_segments(
    horizontal: Mapping[float, list[tuple[float, float]]],
) -> list[tuple[float, float, float, float]]:
    merged: list[tuple[float, float, float, float]] = []
    for y, intervals in sorted(horizontal.items()):
        for start, end in _merge_1d_intervals(intervals):
            merged.append((start, y, end, y))
    return merged


def _merge_vertical_segments(
    vertical: Mapping[float, list[tuple[float, float]]],
) -> list[tuple[float, float, float, float]]:
    merged: list[tuple[float, float, float, float]] = []
    for x, intervals in sorted(vertical.items()):
        for start, end in _merge_1d_intervals(intervals):
            merged.append((x, start, x, end))
    return merged


def _deduplicate_segments(
    segments: list[tuple[float, float, float, float]],
) -> list[tuple[float, float, float, float]]:
    """Remove duplicate wire segments and merge collinear touching runs."""
    unique = _unique_non_zero_segments(segments)
    horizontal, vertical, diagonal = _partition_segments(unique)
    return [
        *_merge_horizontal_segments(horizontal),
        *_merge_vertical_segments(vertical),
        *diagonal,
    ]


def _existing_junction_points(content: str) -> set[tuple[float, float]]:
    points: set[tuple[float, float]] = set()
    for match in re.finditer(r"\(junction\s+\(at\s+([-\d.]+)\s+([-\d.]+)\)", content):
        points.add(_coord_pair_key(float(match.group(1)), float(match.group(2))))
    return points


def _junction_block(x_mm: float, y_mm: float) -> str:
    return (
        f"\t(junction (at {_fmt_mm(x_mm)} {_fmt_mm(y_mm)})\n"
        "\t\t(diameter 0)\n"
        f'\t\t(uuid "{new_uuid()}")\n'
        "\t)"
    )


def _insert_junctions_for_batch(
    sexpr_content: str,
    points: list[tuple[float, float]],
) -> str:
    """Insert missing KiCad junction blocks for the supplied coordinates."""
    existing = _existing_junction_points(sexpr_content)
    updated = sexpr_content
    for x_mm, y_mm in sorted({_coord_pair_key(x, y) for x, y in points}):
        if (x_mm, y_mm) in existing:
            continue
        updated = _append_before_sheet_instances(updated, _junction_block(x_mm, y_mm))
        existing.add((x_mm, y_mm))
    return updated


def _segment_intersects_bbox(
    segment: tuple[float, float, float, float],
    bbox: BBox,
) -> bool:
    x1, y1, x2, y2 = segment
    if abs(y1 - y2) <= SNAP_TOLERANCE_MM:
        if bbox.y_min - SNAP_TOLERANCE_MM <= y1 <= bbox.y_max + SNAP_TOLERANCE_MM:
            return max(min(x1, x2), bbox.x_min - SNAP_TOLERANCE_MM) <= min(
                max(x1, x2), bbox.x_max + SNAP_TOLERANCE_MM
            )
        return False
    if abs(x1 - x2) <= SNAP_TOLERANCE_MM:
        if bbox.x_min - SNAP_TOLERANCE_MM <= x1 <= bbox.x_max + SNAP_TOLERANCE_MM:
            return max(min(y1, y2), bbox.y_min - SNAP_TOLERANCE_MM) <= min(
                max(y1, y2), bbox.y_max + SNAP_TOLERANCE_MM
            )
        return False
    return False


def _route_crosses_obstacle(
    segments: list[tuple[float, float, float, float]],
    obstacles: list[BBox],
) -> bool:
    return any(
        _segment_intersects_bbox(segment, obstacle)
        for segment in segments
        for obstacle in obstacles
    )


def _owning_bbox(point: tuple[float, float], obstacles: list[BBox]) -> BBox | None:
    """Return the keepout that contains ``point``, if any.

    Pins sit on their symbol's keepout outline, so matching a routed pin to its
    own box needs a tolerance wider than the snap epsilon.
    """
    tol = SNAP_TOLERANCE_MM * 10
    for obstacle in obstacles:
        if (
            obstacle.x_min - tol <= point[0] <= obstacle.x_max + tol
            and obstacle.y_min - tol <= point[1] <= obstacle.y_max + tol
        ):
            return obstacle
    return None


def _grid_step(normal: tuple[float, float] | None) -> tuple[int, int] | None:
    """Snap an outward unit normal onto the router's four grid directions."""
    if normal is None:
        return None
    dx, dy = normal
    if abs(dx) >= abs(dy) and abs(dx) > SNAP_TOLERANCE_MM:
        return (1, 0) if dx > 0 else (-1, 0)
    if abs(dy) > SNAP_TOLERANCE_MM:
        return (0, 1) if dy > 0 else (0, -1)
    return None


def _place_normal(dx: float, dy: float, rotation: int, mirror: str = "") -> tuple[float, float]:
    """Map a symbol-space direction to schematic space, as ``_place_pin`` does.

    Kept next to ``_place_pin`` so a pin's position and its direction can never
    drift apart.
    """
    rx, ry = rotate_point(dx, -dy, -rotation)
    if mirror == "x":
        ry = -ry
    elif mirror == "y":
        rx = -rx
    return (round(rx, 4), round(ry, 4))


def _pin_record_normal(record: dict[str, Any], rotation: int, mirror: str) -> tuple[float, float]:
    orientation = float(record.get("orientation", 0.0))
    ox, oy = rotate_point(1.0, 0.0, orientation + 180.0)
    return _place_normal(ox, oy, rotation, mirror)


def _unit_pin_records(block: str, unit: int) -> list[dict[str, Any]]:
    """Collect direct and requested-unit pin records for one symbol block."""
    records = list(_extract_pin_records(_strip_child_symbol_blocks(block)))
    block_name = _symbol_block_name(block)
    if block_name is None:
        return records
    unit_prefixes = (f"{block_name}_{unit}_", f"{block_name}_0_")
    for child_name, child_block in _extract_child_symbol_blocks(block):
        if child_name.startswith(unit_prefixes):
            records.extend(_extract_pin_records(child_block))
    return records


def _pin_normal_map(
    blocks: list[str],
    unit: int,
    rotation: int,
    mirror: str,
) -> dict[str, tuple[float, float]]:
    normals: dict[str, tuple[float, float]] = {}
    for block in blocks:
        for record in _unit_pin_records(block, unit):
            normals[record["number"]] = _pin_record_normal(record, rotation, mirror)
    return normals


def get_pin_outward_normals(
    library: str,
    symbol_name: str,
    rotation: int = 0,
    unit: int = 1,
    mirror: str = "",
) -> dict[str, tuple[float, float]]:
    """Direction a wire leaves each pin in, in schematic space.

    Real data from the symbol definition -- the pin's ``(at x y angle)`` -- not a
    guess from the keepout box.  The nearest-edge heuristic agrees with it only
    while the pin sits on its symbol's perimeter, a precondition the tests
    already flag as fragile: a graphic overhanging a pin by more than one grid
    unit picks the wrong edge, and a pin whose symbol is drawn asymmetrically
    can too.
    """
    sym_file = _symbol_library_file(library)
    if sym_file is None:
        return {}

    blocks = _read_symbol_blocks(sym_file, symbol_name)
    if not blocks:
        return {}
    available_units = _available_units_from_blocks(blocks)
    if available_units and unit not in available_units:
        return {}

    return _pin_normal_map(blocks, unit, rotation, mirror)


def _escape_direction(point: tuple[float, float], owner: BBox) -> tuple[float, float]:
    """Outward unit vector for a pin's 1-grid escape stub.

    A pin lies on the perimeter of its symbol's keepout, so its distance to that
    edge is zero and the nearest-edge test selects the pin's own edge exactly.  A
    pin drawn inside the box -- a graphic that overhangs the pin, such as an LED
    arrow -- falls back to the nearest edge, which is still the way out.
    """
    distances = (
        (abs(point[0] - owner.x_min), (-1.0, 0.0)),
        (abs(point[0] - owner.x_max), (1.0, 0.0)),
        (abs(point[1] - owner.y_min), (0.0, -1.0)),
        (abs(point[1] - owner.y_max), (0.0, 1.0)),
    )
    return min(distances, key=lambda candidate: candidate[0])[1]


#: Bend budget for one routed connection.  Ducking a crossing normally costs two
#: extra bends, so the earlier cap of 8 was reachable by an otherwise ordinary
#: detour; 12 leaves room for that without letting a route become spaghetti.
MAX_ROUTE_BENDS = 12

#: How far an escape stub may walk along its pin's outward normal before giving
#: up.  One step clears a pin sitting on its keepout outline, which is the normal
#: case; the rest is headroom for a pin whose own symbol overhangs it -- a wide
#: reference-circuit box, a graphic drawn past the pin -- so the pin is escaped
#: rather than declared unroutable.
MAX_ESCAPE_GRID = 6


def _route_merges_with_occupied(
    segments: list[tuple[float, float, float, float]],
    occupied: list[tuple[float, float, float, float]] | None,
) -> bool:
    """True when any run would union with a wire owned by another net."""
    if not occupied:
        return False
    return any(segments_merge(segment, other) for segment in segments for other in occupied)


def _segment_penetrates_bbox(
    segment: tuple[float, float, float, float],
    bbox: BBox,
) -> bool:
    """True only when a run crosses into the *interior* of a keepout."""
    x1, y1, x2, y2 = segment
    if abs(y1 - y2) <= SNAP_TOLERANCE_MM:
        if bbox.y_min + SNAP_TOLERANCE_MM < y1 < bbox.y_max - SNAP_TOLERANCE_MM:
            return max(min(x1, x2), bbox.x_min) < min(max(x1, x2), bbox.x_max) - SNAP_TOLERANCE_MM
        return False
    if abs(x1 - x2) <= SNAP_TOLERANCE_MM:
        if bbox.x_min + SNAP_TOLERANCE_MM < x1 < bbox.x_max - SNAP_TOLERANCE_MM:
            return max(min(y1, y2), bbox.y_min) < min(max(y1, y2), bbox.y_max) - SNAP_TOLERANCE_MM
        return False
    return False


def _route_hits_keepouts(
    segments: list[tuple[float, float, float, float]],
    obstacles: list[BBox],
    owners: set[int],
) -> bool:
    """Whether a run touches a foreign body, or cuts into one of its own.

    A pin lies on its symbol's keepout outline, so a run leaving that pin starts
    on the edge by construction.  Counting that touch as a collision is what
    pushed ordinary two-segment routes into the escape machinery, where they
    collected crossings on the way around.  Touching *another* symbol is still a
    defect, and entering either symbol's interior always is.
    """
    for segment in segments:
        for obstacle in obstacles:
            if id(obstacle) in owners:
                if _segment_penetrates_bbox(segment, obstacle):
                    return True
            elif _segment_intersects_bbox(segment, obstacle):
                return True
    return False


def _net_crossings(
    segments: list[tuple[float, float, float, float]],
    occupied: list[tuple[float, float, float, float]] | None,
) -> int:
    """Perpendicular passes over wires owned by other nets.

    These do not connect in KiCad -- no junction is placed and both nets stay
    separate -- so they are a readability defect rather than an electrical one,
    and worth reporting rather than forbidding.
    """
    if not occupied:
        return 0
    return sum(
        1 for segment in segments for other in occupied if perpendicular_crossing(segment, other)
    )


def _net_wire_segments(
    wires: list[tuple[float, float, float, float]],
    anchors: list[tuple[float, float]],
) -> list[tuple[float, float, float, float]]:
    """Existing wires joined to ``anchors`` -- the net a route is extending.

    KiCad derives nets from geometry alone, so "the same net" is exactly the
    connected component of touching wires that reaches a pin of that net.
    """
    seen: set[int] = {
        index
        for index in range(len(wires))
        if any(point_on_segment(anchor, wires[index]) for anchor in anchors)
    }
    frontier = sorted(seen)
    while frontier:
        reached: list[int] = []
        for index in frontier:
            for other in range(len(wires)):
                if other in seen:
                    continue
                if segments_merge(wires[index], wires[other]):
                    seen.add(other)
                    reached.append(other)
        frontier = reached
    return [wires[index] for index in sorted(seen)]


def _foreign_wire_segments(
    content: str,
    anchors: list[tuple[float, float]],
) -> list[tuple[float, float, float, float]]:
    """Existing wires that belong to a different net than the anchored one."""
    wires = _wire_segments_from_content(content)
    if not wires:
        return []
    own = {_segment_key(segment) for segment in _net_wire_segments(wires, anchors)}
    return [segment for segment in wires if _segment_key(segment) not in own]


def _escape_point(
    point: tuple[float, float],
    owner: BBox,
    obstacles: list[BBox],
    occupied: list[tuple[float, float, float, float]] | None,
    grid_mm: float,
    snap_to_grid: bool,
    normal: tuple[float, float] | None = None,
) -> tuple[float, float]:
    """First free landing spot for a pin's escape stub.

    The stub leaves along the pin's outward normal.  That one grid step can
    already be taken -- a wire another net routed earlier may pass through it,
    and a stub ending on that wire unions the two nets -- so the outward run is
    lengthened first, which merely steps across a wire lying in the way, and only
    then are the other three edges tried.  A landing inside the pin's own keepout
    is never a candidate: escaping into the body of the symbol being left is how
    a route ends up walled in.  The search reaches ``MAX_ESCAPE_GRID`` steps, so a
    pin whose own symbol overhangs it by more than one grid unit still gets out.
    Falling back to the plain outward normal keeps an impossible escape visible
    downstream instead of hiding it.
    """
    primary = normal if normal is not None else _escape_direction(point, owner)
    edges = ((-1.0, 0.0), (1.0, 0.0), (0.0, -1.0), (0.0, 1.0))
    distances = range(1, MAX_ESCAPE_GRID + 1)
    attempts = [(primary, distance) for distance in distances]
    attempts += [(edge, distance) for edge in edges if edge != primary for distance in distances]
    for direction, distance in attempts:
        landed = _snap_point(
            point[0] + direction[0] * grid_mm * distance,
            point[1] + direction[1] * grid_mm * distance,
            snap_to_grid,
        )
        if owner.x_min <= landed[0] <= owner.x_max and owner.y_min <= landed[1] <= owner.y_max:
            continue
        stub = (point[0], point[1], landed[0], landed[1])
        if _route_merges_with_occupied([stub], occupied):
            continue
        if any(_segment_intersects_bbox(stub, other) for other in obstacles if other is not owner):
            continue
        return landed
    return _snap_point(
        point[0] + primary[0] * grid_mm, point[1] + primary[1] * grid_mm, snap_to_grid
    )


def _unit_step(delta: tuple[float, float]) -> tuple[int, int] | None:
    """Reduce a segment delta to the grid direction it travels."""
    dx, dy = delta
    if abs(dx) <= SNAP_TOLERANCE_MM and abs(dy) <= SNAP_TOLERANCE_MM:
        return None
    if abs(dx) >= abs(dy):
        return (1, 0) if dx > 0 else (-1, 0)
    return (0, 1) if dy > 0 else (0, -1)


def _opposite_step(step: tuple[int, int] | None) -> tuple[int, int] | None:
    return None if step is None else (-step[0], -step[1])


def _router_grid_node(point: tuple[float, float], grid_mm: float) -> tuple[float, float]:
    """Nearest node of the lattice the router actually searches on.

    ``SchematicRouter`` quantises every node it visits with
    ``round(point / grid_mm)``, so this is the only kind of coordinate that a
    stitched stub can meet.
    """
    return (round(point[0] / grid_mm) * grid_mm, round(point[1] / grid_mm) * grid_mm)


def _escape_stub(
    pin: tuple[float, float],
    node: tuple[float, float],
    landing: tuple[float, float] | None = None,
) -> list[tuple[float, float, float, float]]:
    """Axis-aligned segments joining a pin to its grid node.

    ``_escape_point`` works in millimetres and can land *between* two nodes -- a
    pin at (10.0, 12.0) escapes to (8.73, 12.0) on a 1.27 mm lattice, which the
    router immediately reads as (8.89, 11.43).  Stitching the stub to the raw
    landing left the two ends 0.70 mm apart, and nothing checked that they met:
    the result was a polyline with four free ends that renders exactly like a
    route while being an open wire.

    Snapping the landing straight onto the lattice would fix the meeting point
    but bend the stub off the direction the pin escapes in, and that direction
    is the one thing a wire leaving a pin has to respect.  So the offset is
    taken out as a second, perpendicular step instead: out along the escape
    direction, then across onto the node.  Which axis that is comes from the raw
    landing, because that is the direction the pin actually left in.
    """
    if abs(pin[0] - node[0]) <= SNAP_TOLERANCE_MM and abs(pin[1] - node[1]) <= SNAP_TOLERANCE_MM:
        return []
    reference = landing if landing is not None else node
    moved_along_x = abs(pin[0] - reference[0]) > SNAP_TOLERANCE_MM
    corner = (node[0], pin[1]) if moved_along_x else (pin[0], node[1])
    segments: list[tuple[float, float, float, float]] = []
    if abs(pin[0] - corner[0]) > SNAP_TOLERANCE_MM or abs(pin[1] - corner[1]) > SNAP_TOLERANCE_MM:
        segments.append((pin[0], pin[1], corner[0], corner[1]))
    if abs(corner[0] - node[0]) > SNAP_TOLERANCE_MM or abs(corner[1] - node[1]) > SNAP_TOLERANCE_MM:
        segments.append((corner[0], corner[1], node[0], node[1]))
    return segments


def _route_avoids_pin_hinge(
    segments: list[tuple[float, float, float, float]],
    start_normal: tuple[float, float] | None,
    end_normal: tuple[float, float] | None,
) -> bool:
    """True when a candidate run turns at either pin instead of leaving straight.

    A wire leaves a pin along the pin's outward normal and arrives at the far
    pin travelling against it.  A run that does either across the grain turns at
    the pin -- a real bend in the finished wire.  The direct shortcut returns
    without weighing alternatives, so it is only honest to take it when it does
    not smuggle in that unpriced turn.
    """
    if not segments:
        return False
    first, last = segments[0], segments[-1]
    wanted_start = _grid_step(start_normal)
    wanted_arrival = _opposite_step(_grid_step(end_normal))
    travelled_start = _unit_step((first[2] - first[0], first[3] - first[1]))
    travelled_arrival = _unit_step((last[2] - last[0], last[3] - last[1]))
    if wanted_start is not None and travelled_start != wanted_start:
        return True
    return wanted_arrival is not None and travelled_arrival != wanted_arrival


def _is_direct_route_clean(
    direct: list[tuple[float, float, float, float]],
    obstacles: list[BBox],
    owners: set[int],
    occupied: list[tuple[float, float, float, float]] | None,
    start_normal: tuple[float, float] | None,
    end_normal: tuple[float, float] | None,
    boundary_edges: list[tuple[bool, float, float, float]],
    clearance: float,
) -> bool:
    if not direct:
        return False
    if _route_hits_keepouts(direct, obstacles, owners):
        return False
    if _route_merges_with_occupied(direct, occupied):
        return False
    if _net_crossings(direct, occupied):
        return False
    if _route_avoids_pin_hinge(direct, start_normal, end_normal):
        return False
    return not any(hugs_boundary(segment, boundary_edges, clearance) for segment in direct)


def _endpoint_escape_node(
    point: tuple[float, float],
    owner: BBox | None,
    obstacles: list[BBox],
    occupied: list[tuple[float, float, float, float]] | None,
    grid: float,
    snap_to_grid: bool,
    normal: tuple[float, float] | None,
) -> tuple[tuple[float, float], tuple[float, float]]:
    landing = (
        _escape_point(point, owner, obstacles, occupied, grid, snap_to_grid, normal)
        if owner is not None
        else point
    )
    return landing, _router_grid_node(landing, grid)


def _handle_unrouted_fallback(
    direct: list[tuple[float, float, float, float]],
    obstacles: list[BBox],
    owners: set[int],
    occupied: list[tuple[float, float, float, float]] | None,
) -> tuple[list[tuple[float, float, float, float]], str]:
    if (
        direct
        and not _route_hits_keepouts(direct, obstacles, owners)
        and not _route_merges_with_occupied(direct, occupied)
    ):
        return direct, "WARNING: net_crossing_unavoidable"
    return direct, "WARNING: obstacle_bypass_failed"


def _stitch_and_isolate_route(
    start: tuple[float, float],
    start_esc: tuple[float, float],
    start_landing: tuple[float, float],
    end: tuple[float, float],
    end_esc: tuple[float, float],
    end_landing: tuple[float, float],
    routed: Sequence[tuple[float, float, float, float]],
    direct: list[tuple[float, float, float, float]],
    occupied: list[tuple[float, float, float, float]] | None,
) -> tuple[list[tuple[float, float, float, float]], str | None]:
    full_segments: list[tuple[float, float, float, float]] = []
    full_segments.extend(_escape_stub(start, start_esc, start_landing))
    full_segments.extend(routed)
    full_segments.extend(_escape_stub(end_esc, end, end_landing))
    segments = _deduplicate_segments(full_segments)
    if _route_merges_with_occupied(segments, occupied):
        return direct, "WARNING: net_isolation_failed"
    return segments, None


def _route_avoiding_obstacles(
    start: tuple[float, float],
    end: tuple[float, float],
    obstacles: list[BBox],
    snap_to_grid: bool,
    occupied: list[tuple[float, float, float, float]] | None = None,
    start_normal: tuple[float, float] | None = None,
    end_normal: tuple[float, float] | None = None,
    boundaries: list[BBox] | None = None,
) -> tuple[list[tuple[float, float, float, float]], str | None]:
    """Route orthogonal wire segments between two pins around obstacles.

    Escape-and-route: step one grid unit along each pin's outward normal so A*
    starts in free space rather than inside the symbol's own keepout, route
    between the escape points with every keepout active as a hard obstacle, then
    stitch the stubs back onto the pins.

    ``occupied`` carries the wire geometry of *other* nets.  Those runs are not
    solid -- the router may cross one perpendicularly, and must, because a
    purely non-crossing router cannot connect a non-planar sheet.  What it will
    not do is run along one, turn on one, or land an endpoint on one, since each
    of those makes KiCad union two nets into a silent short.

    ``boundaries`` carries drawn rectangles that mean "a block of its own": a
    hierarchical sheet, or a bare rectangle around a circuit.  They are not
    solid either -- a wire has to cross one to reach a pin inside it -- but a run
    that travels alongside an edge is refused, because it stops reading as a
    connection and starts reading as the block's own border.

    When A* cannot find a route the direct run is returned together with an
    ``obstacle_bypass_failed`` warning.  That fallback may cross a keepout: it is
    a loud signal for the caller to resolve, not a usable route.  A route that
    would instead merge with another net reports ``net_isolation_failed``, and
    one whose remaining crossings were unavoidable reports
    ``net_crossing_unavoidable``.
    """
    direct = _deduplicate_segments(_manhattan_segments(start, end, snap_to_grid))

    grid = SCHEMATIC_GRID_MM
    boundary_edges = _module_boundary_edges(boundaries)

    start_owner = _owning_bbox(start, obstacles)
    end_owner = _owning_bbox(end, obstacles)
    owners = {id(box) for box in (start_owner, end_owner) if box is not None}

    if _is_direct_route_clean(
        direct,
        obstacles,
        owners,
        occupied,
        start_normal,
        end_normal,
        boundary_edges,
        SchematicRouter.BOUNDARY_CLEARANCE * grid,
    ):
        return direct, None

    start_landing, start_esc = _endpoint_escape_node(
        start, start_owner, obstacles, occupied, grid, snap_to_grid, start_normal
    )
    end_landing, end_esc = _endpoint_escape_node(
        end, end_owner, obstacles, occupied, grid, snap_to_grid, end_normal
    )

    router = SchematicRouter(
        grid_mm=grid,
        obstacles=[
            RouterBBox(obstacle.x_min, obstacle.y_min, obstacle.x_max, obstacle.y_max)
            for obstacle in obstacles
        ],
        occupied=list(occupied or []),
        boundaries=[
            RouterBBox(boundary.x_min, boundary.y_min, boundary.x_max, boundary.y_max)
            for boundary in boundaries or []
        ],
    )
    routed = router.route(
        start_esc,
        end_esc,
        max_bends=MAX_ROUTE_BENDS,
        orientation=PinOrientation(
            start=_grid_step(start_normal),
            goal=_opposite_step(_grid_step(end_normal)),
        ),
    )
    if routed is None:
        return _handle_unrouted_fallback(direct, obstacles, owners, occupied)

    return _stitch_and_isolate_route(
        start,
        start_esc,
        start_landing,
        end,
        end_esc,
        end_landing,
        routed,
        direct,
        occupied,
    )


def _resolve_symbol_pin(
    reference: str,
    pin: str,
    symbol_points: dict[str, dict[str, tuple[float, float]]],
    symbol_pin_aliases: dict[str, dict[str, tuple[float, float]]],
) -> tuple[tuple[float, float] | None, str | None, str]:
    if pin in symbol_points.get(reference, {}):
        return symbol_points[reference][pin], None, "pin_number"
    alias_positions = symbol_pin_aliases.get(reference, {})
    if pin in alias_positions:
        return alias_positions[pin], None, "pin_alias"
    normalized_pin = _normalize_pin_alias(pin)
    if normalized_pin and normalized_pin in alias_positions:
        return alias_positions[normalized_pin], None, "pin_alias"
    return (
        None,
        f"pin '{pin}' was not found on symbol '{reference}'",
        "missing_pin",
    )


def _resolve_reference_endpoint(
    reference: str,
    endpoint: dict[str, Any],
    symbol_points: dict[str, dict[str, tuple[float, float]]],
    symbol_pin_aliases: dict[str, dict[str, tuple[float, float]]],
    symbol_centers: dict[str, tuple[float, float]],
) -> tuple[tuple[float, float] | None, str | None, str]:
    if reference not in symbol_centers:
        return None, f"reference '{reference}' was not found", "missing_reference"
    pin = _endpoint_pin(endpoint)
    if pin is not None:
        return _resolve_symbol_pin(reference, pin, symbol_points, symbol_pin_aliases)
    point = symbol_centers.get(reference)
    if point is None:
        return None, f"reference '{reference}' has no resolved placement", "missing_reference"
    return point, None, "symbol_center"


def _resolve_net_endpoint(
    endpoint: dict[str, Any],
    net_name: str,
    symbol_points: dict[str, dict[str, tuple[float, float]]],
    symbol_pin_aliases: dict[str, dict[str, tuple[float, float]]],
    symbol_centers: dict[str, tuple[float, float]],
    power_points: dict[str, tuple[float, float]],
    label_points: dict[str, tuple[float, float]],
) -> tuple[tuple[float, float] | None, str | None, str]:
    reference = _endpoint_reference(endpoint)
    if reference is not None:
        return _resolve_reference_endpoint(
            reference,
            endpoint,
            symbol_points,
            symbol_pin_aliases,
            symbol_centers,
        )

    power = _endpoint_power(endpoint)
    if power is not None:
        point = power_points.get(power.upper())
        if point is None:
            return None, f"power symbol '{power}' is not placed", "missing_power"
        return point, None, "power"

    label = _endpoint_label(endpoint)
    if label is not None:
        point = label_points.get(label)
        if point is None:
            return None, f"label '{label}' is not placed", "missing_label"
        return point, None, "label"

    if _is_power_net(net_name):
        point = power_points.get(net_name.upper())
        if point is None:
            return (
                None,
                f"net '{net_name}' expected a power symbol but none is placed",
                "missing_power",
            )
        return point, None, "power"
    point = label_points.get(net_name)
    if point is None:
        return None, f"net '{net_name}' expected a label but none is placed", "missing_label"
    return point, None, "label"


def _endpoint_specs_for_routing(
    net: dict[str, Any],
    power_points: dict[str, tuple[float, float]],
    label_points: dict[str, tuple[float, float]],
) -> list[dict[str, Any]]:
    name = _net_name(net)
    endpoints = _net_endpoints(net)
    if (
        _is_power_net(name)
        and name.upper() in power_points
        and not any(_endpoint_power(endpoint) for endpoint in endpoints)
    ):
        endpoints.append({"power": name})
    elif name in label_points and not any(_endpoint_label(endpoint) for endpoint in endpoints):
        endpoints.append({"label": name})
    return endpoints


def _describe_net_endpoint(endpoint: dict[str, Any]) -> str:
    reference = _endpoint_reference(endpoint)
    if reference is not None:
        pin = _endpoint_pin(endpoint)
        return f"{reference}.{pin}" if pin else reference

    power = _endpoint_power(endpoint)
    if power is not None:
        return f"power:{power}"

    label = _endpoint_label(endpoint)
    if label is not None:
        return f"label:{label}"

    return "<unresolved-endpoint>"


def _terminal_stub_length(net_name: str) -> float:
    """Grid-snapped terminal-stub length that scales with the net-name width.

    A global label's text extends outward from the stub end, so a long net name
    on a fixed short stub renders its text on top of the symbol body / pin names.
    Pushing the label further out (by roughly half the rendered text width, on the
    2.54 mm grid) keeps it clear. Short names keep the historical 5.08 mm stub.
    """
    width_mm, _ = text_extent(net_name)
    needed = 5.08 + max(0.0, width_mm - 5.08) * 0.5
    grid = SCHEMATIC_GRID_MM
    return max(5.08, math.ceil(needed / grid) * grid)


def _terminal_rotation_from_vector(ux: float, uy: float) -> int:
    if ux > 0:
        return 0
    if ux < 0:
        return 180
    if uy < 0:
        return 90
    return 270


def _power_symbol_rotation_from_vector(ux: float, uy: float) -> int:
    """Orient a power symbol outward from the connected pin stub."""
    if uy > 0:
        return 0
    if uy < 0:
        return 180
    if ux > 0:
        return 270
    return 90


def _terminal_label_spec(
    net_name: str,
    x_mm: float,
    y_mm: float,
    rotation: int,
    label_kind: str | None,
    shape: str | None,
) -> dict[str, Any]:
    """Build a terminal-label spec, honoring an optional per-net label kind.

    With no explicit ``label_kind`` (net ``scope`` omitted) this preserves the
    historical default: a bidirectional global label.  ``local`` / ``global`` /
    ``hierarchical`` scopes select the matching label kind instead.
    """
    spec: dict[str, Any] = {
        "name": net_name,
        "x_mm": x_mm,
        "y_mm": y_mm,
        "rotation": rotation,
        "snap_to_grid": False,
    }
    if label_kind is None:
        spec["global_label"] = True
        spec["shape"] = "bidirectional"
        return spec
    spec["kind"] = label_kind
    if label_kind == "hierarchical_label":
        spec["shape"] = shape or "bidirectional"
    return spec


def _netlist_symbol_geometry(
    symbols: list[AddSymbolInput],
    snap_to_grid: bool,
) -> tuple[
    dict[str, dict[str, tuple[float, float]]],
    dict[str, dict[str, tuple[float, float]]],
    dict[str, tuple[float, float]],
    dict[
        tuple[str, tuple[float, float]], tuple[tuple[float, float], tuple[tuple[float, float], ...]]
    ],
]:
    """Combine pins from every placed unit sharing a reference.

    A multi-unit component has one reference but multiple symbol instances.
    Replacing the map per instance silently disconnects earlier units.
    """
    points: dict[str, dict[str, tuple[float, float]]] = {}
    aliases: dict[str, dict[str, tuple[float, float]]] = {}
    ambiguous_aliases: dict[str, set[str]] = {}
    centers: dict[str, tuple[float, float]] = {}
    geometry: dict[
        tuple[str, tuple[float, float]],
        tuple[tuple[float, float], tuple[tuple[float, float], ...]],
    ] = {}
    for symbol in symbols:
        center = _snap_point(symbol.x_mm, symbol.y_mm, snap_to_grid and symbol.snap_to_grid)
        ref = symbol.reference
        centers[ref] = center
        unit_points = get_pin_positions(
            symbol.library, symbol.symbol_name, *center, symbol.rotation, symbol.unit
        )
        reference_pins = points.setdefault(ref, {})
        for number, point in unit_points.items():
            previous = reference_pins.get(number)
            if previous is not None and _point_key(*previous) != _point_key(*point):
                raise ValueError(
                    f"Ambiguous pin {ref}.{number}: multiple units place it at "
                    "different coordinates"
                )
            reference_pins[number] = point
            geometry[(ref, _point_key(*point))] = (center, tuple(unit_points.values()))
        reference_aliases = aliases.setdefault(ref, {})
        conflicts = ambiguous_aliases.setdefault(ref, set())
        for name, point in get_pin_alias_positions(
            symbol.library, symbol.symbol_name, *center, symbol.rotation, symbol.unit
        ).items():
            # Reuse the existing conflict tracker; keep names shared at one
            # location, but fail closed on multi-unit name ambiguity.
            _merge_pin_alias(reference_aliases, conflicts, name, _point_key(*point))
    for ref, conflicts in ambiguous_aliases.items():
        for name in conflicts:
            aliases[ref].pop(name, None)
    return points, aliases, centers, geometry


class _NetlistTerminalPlanner:
    """Helper to plan collision-safe per-pin net terminals for netlist auto-layout."""

    def __init__(
        self,
        symbols: list[AddSymbolInput],
        powers: list[PowerSymbolInput],
        labels: list[AddLabelInput],
        nets: list[dict[str, Any]],
        snap_to_grid: bool,
    ) -> None:
        self.symbols = symbols
        self.powers = powers
        self.labels = labels
        self.nets = nets
        self.snap_to_grid = snap_to_grid
        self.symbol_points, self.symbol_pin_aliases, self.symbol_centers, self.pin_geometry = (
            _netlist_symbol_geometry(symbols, snap_to_grid)
        )
        self.pin_etypes = self._build_pin_etypes()
        self.power_points, self.label_points = _collect_power_and_label_points(
            powers, labels, snap_to_grid
        )
        self.terminal_wires: list[dict[str, float | bool]] = []
        self.terminal_labels: list[dict[str, Any]] = []
        self.terminal_powers: list[dict[str, Any]] = []
        self.unresolved_nets: list[dict[str, Any]] = []
        self.terminal_points: dict[tuple[float, float], str] = {}
        self.pin_points_seen: dict[tuple[float, float], str] = {}
        self.net_has_power_out: dict[str, bool] = {}
        self.net_needs_driver: dict[str, bool] = {}
        self.net_names_seen: set[str] = set()
        self.net_label_kinds: dict[str, str | None] = {}
        self.net_label_shapes: dict[str, str | None] = {}
        self.net_terminal_max_y = AUTO_LAYOUT_ORIGIN_Y_MM
        self.resolution_stats = {
            "resolved_endpoints": 0,
            "unresolved_endpoints": 0,
            "pin_alias_resolutions": 0,
            "symbol_center_resolutions": 0,
        }

    def _build_pin_etypes(self) -> dict[str, dict[str, str]]:
        pin_etypes: dict[str, dict[str, str]] = {}
        for symbol in self.symbols:
            emap: dict[str, str] = {}
            for number, info in get_pin_metadata(
                symbol.library, symbol.symbol_name, symbol.unit
            ).items():
                etype = str(info.get("etype", ""))
                name = str(info.get("name", ""))
                for key in (number, name, number.casefold(), name.casefold()):
                    if key:
                        emap.setdefault(key, etype)
            pin_etypes.setdefault(symbol.reference, {}).update(emap)
        return pin_etypes

    def _plan_symbol_endpoint(
        self,
        endpoint: dict[str, Any],
        net_name: str,
        reference: str,
        point: tuple[float, float],
        resolution_kind: str,
        endpoint_text: str,
        unresolved_endpoints: list[str],
        unresolved_details: list[str],
    ) -> bool:
        pin_key = _point_key(*point)
        existing_pin_net = self.pin_points_seen.get(pin_key)
        if existing_pin_net is not None and existing_pin_net != net_name:
            unresolved_endpoints.append(endpoint_text)
            unresolved_details.append(
                f"{endpoint_text}: pin point already assigned to net '{existing_pin_net}'"
            )
            self.resolution_stats["unresolved_endpoints"] += 1
            return False
        self.pin_points_seen[pin_key] = net_name

        pin_id = _endpoint_pin(endpoint)
        etype = self.pin_etypes.get(reference, {}).get(pin_id, "") if pin_id else ""
        if etype == "power_out":
            self.net_has_power_out[net_name] = True
        elif etype == "power_in":
            self.net_needs_driver.setdefault(net_name, True)

        center, unit_points = self.pin_geometry.get(
            (reference, _point_key(*point)),
            (self.symbol_centers[reference], tuple(self.symbol_points.get(reference, {}).values())),
        )
        ux, uy = _pin_label_stub_direction(point, center, unit_points)
        stub = _terminal_stub_length(net_name)
        ex = round(point[0] + ux * stub, 4)
        ey = round(point[1] + uy * stub, 4)
        self.net_terminal_max_y = max(self.net_terminal_max_y, ey)
        end_key = _point_key(ex, ey)
        existing_terminal_net = self.terminal_points.get(end_key)
        if existing_terminal_net is not None and existing_terminal_net != net_name:
            unresolved_endpoints.append(endpoint_text)
            unresolved_details.append(
                f"{endpoint_text}: terminal coordinate collides with net '{existing_terminal_net}'"
            )
            self.resolution_stats["unresolved_endpoints"] += 1
            return False
        self.terminal_points[end_key] = net_name

        self.terminal_wires.append(
            {
                "x1_mm": point[0],
                "y1_mm": point[1],
                "x2_mm": ex,
                "y2_mm": ey,
                "snap_to_grid": False,
            }
        )
        rotation = _terminal_rotation_from_vector(ux, uy)
        if _should_place_power_terminal_symbol(net_name):
            self.terminal_powers.append(
                {"name": net_name, "x_mm": ex, "y_mm": ey, "rotation": 0, "snap_to_grid": False}
            )
        else:
            self.terminal_labels.append(
                _terminal_label_spec(
                    net_name,
                    ex,
                    ey,
                    rotation,
                    self.net_label_kinds[net_name],
                    self.net_label_shapes[net_name],
                )
            )
        self.net_names_seen.add(net_name)
        self.resolution_stats["resolved_endpoints"] += 1
        if resolution_kind == "pin_alias":
            self.resolution_stats["pin_alias_resolutions"] += 1
        return True

    def _plan_endpoint(
        self,
        endpoint: dict[str, Any],
        net_name: str,
        unresolved_endpoints: list[str],
        unresolved_details: list[str],
    ) -> bool:
        reference = _endpoint_reference(endpoint)
        point, reason, resolution_kind = _resolve_net_endpoint(
            endpoint,
            net_name,
            self.symbol_points,
            self.symbol_pin_aliases,
            self.symbol_centers,
            self.power_points,
            self.label_points,
        )
        endpoint_text = _describe_net_endpoint(endpoint)
        if point is None:
            unresolved_endpoints.append(endpoint_text)
            unresolved_details.append(f"{endpoint_text}: {reason or 'unresolved endpoint'}")
            self.resolution_stats["unresolved_endpoints"] += 1
            return False

        if reference is None:
            self.resolution_stats["resolved_endpoints"] += 1
            if resolution_kind == "pin_alias":
                self.resolution_stats["pin_alias_resolutions"] += 1
            elif resolution_kind == "symbol_center":
                self.resolution_stats["symbol_center_resolutions"] += 1
            return False

        if resolution_kind == "symbol_center":
            unresolved_endpoints.append(endpoint_text)
            unresolved_details.append(
                f"{endpoint_text}: pin is required for collision-safe auto-layout terminals"
            )
            self.resolution_stats["unresolved_endpoints"] += 1
            return False

        return self._plan_symbol_endpoint(
            endpoint=endpoint,
            net_name=net_name,
            reference=reference,
            point=point,
            resolution_kind=resolution_kind,
            endpoint_text=endpoint_text,
            unresolved_endpoints=unresolved_endpoints,
            unresolved_details=unresolved_details,
        )

    def _plan_net(self, net: dict[str, Any]) -> None:
        net_name = _net_name(net)
        label_kind = _net_label_kind(net)
        self.net_label_kinds[net_name] = label_kind
        self.net_label_shapes[net_name] = (
            net.get("shape") if label_kind == "hierarchical_label" else None
        )
        endpoints = _net_endpoints(net)
        unresolved_endpoints: list[str] = []
        unresolved_details: list[str] = []
        generated_count = 0
        for endpoint in endpoints:
            if self._plan_endpoint(endpoint, net_name, unresolved_endpoints, unresolved_details):
                generated_count += 1
        if generated_count == 0 or unresolved_endpoints:
            self.unresolved_nets.append(
                {
                    "name": net_name or "<unnamed>",
                    "endpoint_count": len(endpoints),
                    "resolved_count": generated_count,
                    "unresolved_endpoints": unresolved_endpoints,
                    "unresolved_details": unresolved_details,
                }
            )

    def _append_pwr_flags(self) -> None:
        flag_nets = sorted(
            net_name
            for net_name in self.net_names_seen
            if (
                self.net_needs_driver.get(net_name) or _should_place_power_terminal_symbol(net_name)
            )
            and not self.net_has_power_out.get(net_name)
        )
        flag_x = AUTO_LAYOUT_ORIGIN_X_MM
        flag_y = round(self.net_terminal_max_y + NETLIST_LAYOUT_ROW_SPACING_MM, 4)
        for net_name in flag_nets:
            fx, fy = _snap_point(flag_x, flag_y, True)
            self.terminal_powers.append(
                {"name": "PWR_FLAG", "x_mm": fx, "y_mm": fy, "rotation": 0, "snap_to_grid": False}
            )
            self.terminal_labels.append(
                _terminal_label_spec(
                    net_name,
                    fx,
                    fy,
                    0,
                    self.net_label_kinds.get(net_name),
                    self.net_label_shapes.get(net_name),
                )
            )
            flag_x += NETLIST_LAYOUT_COLUMN_SPACING_MM

    def plan(
        self,
    ) -> tuple[
        list[dict[str, float | bool]],
        list[dict[str, Any]],
        list[dict[str, Any]],
        list[dict[str, Any]],
        dict[str, int],
    ]:
        for net in self.nets:
            self._plan_net(net)
        self._append_pwr_flags()
        return (
            self.terminal_wires,
            self.terminal_powers,
            self.terminal_labels,
            self.unresolved_nets,
            self.resolution_stats,
        )


def _plan_netlist_pin_terminals(
    symbols: list[AddSymbolInput],
    powers: list[PowerSymbolInput],
    labels: list[AddLabelInput],
    nets: list[dict[str, Any]],
    snap_to_grid: bool,
) -> tuple[
    list[dict[str, float | bool]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, int],
]:
    """Plan collision-safe per-pin net terminals for netlist auto-layout.

    Netlist-aware auto-layout must not draw long routed wires between arbitrary
    pins.  A routed Manhattan star can cross unrelated pins or labels and KiCad
    will merge by geometry.  Instead, each pin endpoint gets a short outward stub
    plus a same-named terminal.  Signal nets use global labels; power nets use
    conventional power symbols.  Same-named terminals connect by name rather than
    by accidental wire geometry.
    """
    return _NetlistTerminalPlanner(symbols, powers, labels, nets, snap_to_grid).plan()


def _collect_power_and_label_points(
    powers: Sequence[PowerSymbolInput],
    labels: Sequence[AddLabelInput],
    snap_to_grid: bool,
) -> tuple[dict[str, tuple[float, float]], dict[str, tuple[float, float]]]:
    power_points: dict[str, tuple[float, float]] = {}
    for power in powers:
        x, y = _snap_point(power.x_mm, power.y_mm, snap_to_grid and power.snap_to_grid)
        power_points.setdefault(power.name.upper(), (x, y))

    label_points: dict[str, tuple[float, float]] = {}
    for label in labels:
        x, y = _snap_point(label.x_mm, label.y_mm, snap_to_grid and label.snap_to_grid)
        label_points.setdefault(label.name, (x, y))
    return power_points, label_points


def _resolve_net_points(
    endpoints: Sequence[dict[str, Any]],
    net_name: str,
    symbol_points: dict[str, dict[str, tuple[float, float]]],
    symbol_pin_aliases: dict[str, dict[str, tuple[float, float]]],
    symbol_centers: dict[str, tuple[float, float]],
    power_points: dict[str, tuple[float, float]],
    label_points: dict[str, tuple[float, float]],
    resolution_stats: dict[str, int],
) -> tuple[list[tuple[float, float]], list[str], list[str]]:
    resolved_points: list[tuple[float, float]] = []
    unresolved_endpoints: list[str] = []
    unresolved_details: list[str] = []
    for endpoint in endpoints:
        point, reason, resolution_kind = _resolve_net_endpoint(
            endpoint,
            net_name,
            symbol_points,
            symbol_pin_aliases,
            symbol_centers,
            power_points,
            label_points,
        )
        if point is None:
            endpoint_text = _describe_net_endpoint(endpoint)
            unresolved_endpoints.append(endpoint_text)
            unresolved_details.append(f"{endpoint_text}: {reason or 'unresolved endpoint'}")
            resolution_stats["unresolved_endpoints"] += 1
            continue
        resolved_points.append(point)
        resolution_stats["resolved_endpoints"] += 1
        if resolution_kind == "pin_alias":
            resolution_stats["pin_alias_resolutions"] += 1
        elif resolution_kind == "symbol_center":
            resolution_stats["symbol_center_resolutions"] += 1
    return resolved_points, unresolved_endpoints, unresolved_details


def _route_net_star_topology(
    anchor: tuple[float, float],
    targets: Sequence[tuple[float, float]],
    snap_to_grid: bool,
    seen_segments: set[tuple[tuple[float, float], tuple[float, float]]],
    routed_segments: list[dict[str, float | bool]],
) -> None:
    for point in targets:
        for segment in _manhattan_segments(anchor, point, snap_to_grid):
            key = _segment_key(segment)
            if key in seen_segments:
                continue
            seen_segments.add(key)
            routed_segments.append(
                {
                    "x1_mm": segment[0],
                    "y1_mm": segment[1],
                    "x2_mm": segment[2],
                    "y2_mm": segment[3],
                    "snap_to_grid": False,
                }
            )


def _plan_netlist_wires(
    symbols: list[AddSymbolInput],
    powers: list[PowerSymbolInput],
    labels: list[AddLabelInput],
    nets: list[dict[str, Any]],
    snap_to_grid: bool,
) -> tuple[list[dict[str, float | bool]], list[dict[str, Any]], dict[str, int]]:
    symbol_points, symbol_pin_aliases, symbol_centers, _ = _netlist_symbol_geometry(
        symbols, snap_to_grid
    )
    power_points, label_points = _collect_power_and_label_points(powers, labels, snap_to_grid)

    routed_segments: list[dict[str, float | bool]] = []
    unresolved_nets: list[dict[str, Any]] = []
    seen_segments: set[tuple[tuple[float, float], tuple[float, float]]] = set()
    resolution_stats = {
        "resolved_endpoints": 0,
        "unresolved_endpoints": 0,
        "pin_alias_resolutions": 0,
        "symbol_center_resolutions": 0,
    }
    for net in nets:
        net_name = _net_name(net)
        endpoints = _endpoint_specs_for_routing(net, power_points, label_points)
        resolved_points, unresolved_endpoints, unresolved_details = _resolve_net_points(
            endpoints,
            net_name,
            symbol_points,
            symbol_pin_aliases,
            symbol_centers,
            power_points,
            label_points,
            resolution_stats,
        )
        if len(resolved_points) < 2:
            unresolved_nets.append(
                {
                    "name": net_name or "<unnamed>",
                    "endpoint_count": len(endpoints),
                    "resolved_count": len(resolved_points),
                    "unresolved_endpoints": unresolved_endpoints,
                    "unresolved_details": unresolved_details,
                }
            )
            continue

        _route_net_star_topology(
            resolved_points[0],
            resolved_points[1:],
            snap_to_grid,
            seen_segments,
            routed_segments,
        )
    return routed_segments, unresolved_nets, resolution_stats


def _validate_build_circuit_units(symbols: list[AddSymbolInput]) -> None:
    for symbol in symbols:
        _validate_symbol_resolves(symbol.library, symbol.symbol_name)
        available_units = get_symbol_available_units(symbol.library, symbol.symbol_name)
        if available_units and symbol.unit not in available_units:
            raise ValueError(
                f"Symbol '{symbol.library}:{symbol.symbol_name}' does not support unit "
                f"{symbol.unit}. Available units: {_format_available_units(available_units)}."
            )


def _plan_build_circuit_net_wiring(
    symbols: list[AddSymbolInput],
    powers: list[PowerSymbolInput],
    labels: list[AddLabelInput],
    raw_nets: list[dict[str, Any]],
    snap_to_grid: bool,
    unsafe_routed_wires: bool,
) -> tuple[list[dict[str, float | bool]], list[dict[str, Any]], dict[str, int]]:
    if not raw_nets:
        return (
            [],
            [],
            {
                "resolved_endpoints": 0,
                "unresolved_endpoints": 0,
                "pin_alias_resolutions": 0,
                "symbol_center_resolutions": 0,
            },
        )
    if unsafe_routed_wires:
        # Explicitly unsafe geometric routing remains opt-in.
        return _plan_netlist_wires(symbols, powers, labels, raw_nets, snap_to_grid)

    # Collision-safe default: short outward stubs connected by named terminals.
    generated_wires, generated_powers, generated_labels, unresolved_nets, stats = (
        _plan_netlist_pin_terminals(symbols, powers, labels, raw_nets, snap_to_grid)
    )
    powers.extend(PowerSymbolInput.model_validate(item) for item in generated_powers)
    labels.extend(AddLabelInput.model_validate(item) for item in generated_labels)
    return generated_wires, unresolved_nets, stats


def _prepare_build_circuit_inputs(
    *,
    symbols: list[dict[str, Any]] | None = None,
    wires: list[dict[str, Any]] | None = None,
    labels: list[dict[str, Any]] | None = None,
    power_symbols: list[dict[str, Any]] | None = None,
    nets: list[dict[str, Any]] | None = None,
    snap_to_grid: bool = True,
    auto_layout: bool = False,
    unsafe_routed_wires: bool = False,
    paper: str = "A4",
    max_paper: str = "A3",
) -> tuple[
    list[AddSymbolInput],
    list[PowerSymbolInput],
    list[AddLabelInput],
    list[AddWireInput],
    list[dict[str, Any]],
    list[dict[str, float | bool]],
    list[dict[str, Any]],
    dict[str, int],
    str,
]:
    if max_paper not in _PAPER_LADDER:
        raise ValueError(
            f"Invalid max_paper {max_paper!r}. Expected one of {', '.join(_PAPER_LADDER)}."
        )
    raw_symbols = [dict(item) for item in (symbols or [])]
    raw_powers = [dict(item) for item in (power_symbols or [])]
    raw_labels = [dict(item) for item in (labels or [])]
    raw_wires = [dict(item) for item in (wires or [])]
    raw_nets = [dict(item) for item in (nets or [])]
    chosen_paper = paper if paper in _PAPER_LADDER else "A4"
    if auto_layout:
        if raw_nets:
            raw_symbols, raw_powers, raw_labels, chosen_paper = _apply_netlist_auto_layout(
                raw_symbols,
                raw_powers,
                raw_labels,
                raw_nets,
                paper=chosen_paper,
                max_paper=max_paper,
            )
        else:
            raw_symbols, raw_powers, raw_labels, chosen_paper = _apply_basic_auto_layout(
                raw_symbols,
                raw_powers,
                raw_labels,
                paper=chosen_paper,
                max_paper=max_paper,
            )

    validated_symbols = [AddSymbolInput.model_validate(item) for item in raw_symbols]
    validated_powers = [PowerSymbolInput.model_validate(item) for item in raw_powers]
    validated_wires = [AddWireInput.model_validate(item) for item in raw_wires]
    validated_labels = [AddLabelInput.model_validate(item) for item in raw_labels]
    _validate_build_circuit_units(validated_symbols)
    generated_wires, unresolved_nets, resolution_stats = _plan_build_circuit_net_wiring(
        validated_symbols,
        validated_powers,
        validated_labels,
        raw_nets,
        snap_to_grid,
        unsafe_routed_wires,
    )
    if raw_nets:
        validated_wires.extend(AddWireInput.model_validate(item) for item in generated_wires)

    return (
        validated_symbols,
        validated_powers,
        validated_labels,
        validated_wires,
        raw_nets,
        generated_wires,
        unresolved_nets,
        resolution_stats,
        chosen_paper,
    )


def _render_net_compilation_report(
    *,
    symbols: list[AddSymbolInput],
    powers: list[PowerSymbolInput],
    labels: list[AddLabelInput],
    explicit_wires: int,
    nets: list[dict[str, Any]],
    generated_wires: list[dict[str, float | bool]],
    unresolved_nets: list[dict[str, Any]],
    resolution_stats: dict[str, int],
    auto_layout: bool,
    terminalized: bool = True,
) -> str:
    lines = ["Net compilation analysis:"]
    routing_mode = "terminal labels (collision-safe)" if terminalized else "routed wires (unsafe)"
    lines.extend(
        [
            f"- Symbols: {len(symbols)}",
            f"- Power symbols: {len(powers)}",
            f"- Labels: {len(labels)}",
            f"- Explicit wires supplied: {explicit_wires}",
            f"- Nets requested: {len(nets)}",
            f"- Routable nets: {len(nets) - len(unresolved_nets)}",
            f"- Unresolved nets: {len(unresolved_nets)}",
            (
                f"- Generated {'terminal stubs' if terminalized and nets else 'wire segments'}: "
                f"{len(generated_wires)}"
            ),
            f"- Net routing mode: {routing_mode}",
            f"- Resolved endpoints: {resolution_stats['resolved_endpoints']}",
            f"- Unresolved endpoints: {resolution_stats['unresolved_endpoints']}",
            f"- Pin alias matches: {resolution_stats['pin_alias_resolutions']}",
            f"- Symbol-center fallbacks: {resolution_stats['symbol_center_resolutions']}",
            f"- Auto-layout: {'enabled' if auto_layout else 'disabled'}",
        ]
    )
    if unresolved_nets:
        lines.append("Unresolved nets:")
        for item in unresolved_nets[:12]:
            missing = ", ".join(cast(list[str], item["unresolved_endpoints"])) or "all endpoints"
            lines.append(
                f"- {item['name']}: resolved {item['resolved_count']}/{item['endpoint_count']} "
                f"endpoint(s); missing {missing}"
            )
            for detail in cast(list[str], item.get("unresolved_details", []))[:3]:
                lines.append(f"  - {detail}")
    else:
        lines.append("- All requested nets resolved to routable endpoints.")
    return "\n".join(lines)


def _point_key(x: float, y: float) -> tuple[float, float]:
    return (round(float(x), 4), round(float(y), 4))


def _point_on_segment(point: tuple[float, float], wire: dict[str, float]) -> bool:
    px, py = point
    x1 = float(wire["x1"])
    y1 = float(wire["y1"])
    x2 = float(wire["x2"])
    y2 = float(wire["y2"])
    if abs(x1 - x2) <= SNAP_TOLERANCE_MM:
        return (
            abs(px - x1) <= SNAP_TOLERANCE_MM
            and min(y1, y2) - SNAP_TOLERANCE_MM <= py <= max(y1, y2) + SNAP_TOLERANCE_MM
        )
    if abs(y1 - y2) <= SNAP_TOLERANCE_MM:
        return (
            abs(py - y1) <= SNAP_TOLERANCE_MM
            and min(x1, x2) - SNAP_TOLERANCE_MM <= px <= max(x1, x2) + SNAP_TOLERANCE_MM
        )
    return False


def _split_lib_id(lib_id: str) -> tuple[str, str]:
    if ":" not in lib_id:
        raise ValueError(f"Library identifier '{lib_id}' is invalid.")
    library, symbol_name = lib_id.split(":", 1)
    return library, symbol_name


def _extract_no_connects(content: str) -> set[tuple[float, float]]:
    """Return schematic points carrying an explicit no-connect marker."""
    points: set[tuple[float, float]] = set()
    for match in re.finditer(
        r"\(no_connect\s+\(at\s+([-\d.]+)\s+([-\d.]+)",
        content,
    ):
        points.add(_point_key(float(match.group(1)), float(match.group(2))))
    return points


def _parse_no_connect_block(block: str) -> dict[str, Any] | None:
    """Parse a single ``(no_connect (at X Y) ...)`` block into its coordinate."""
    match = re.match(
        r"\(no_connect\s+\(at\s+([-\d.]+)\s+([-\d.]+)",
        block,
    )
    if match is None:
        return None
    return {"x": float(match.group(1)), "y": float(match.group(2))}


def _is_pwr_flag(power_symbol: dict[str, Any]) -> bool:
    """PWR_FLAG's only pin is power_out: KiCad uses it for ERC and it names no net."""
    symbol_name = str(power_symbol.get("lib_id", "")).rpartition(":")[2]
    return "PWR_FLAG" in (symbol_name, str(power_symbol.get("value", "")))


class _DisjointSet:
    """Disjoint-set (union-find) data structure for 2D schematic points."""

    def __init__(self) -> None:
        self.parent: dict[tuple[float, float], tuple[float, float]] = {}

    def find(self, point: tuple[float, float]) -> tuple[float, float]:
        root = self.parent.setdefault(point, point)
        if root != point:
            root = self.find(root)
            self.parent[point] = root
        return root

    def union(self, left: tuple[float, float], right: tuple[float, float]) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            self.parent[right_root] = left_root

    def attach(
        self, point: tuple[float, float], wires: list[dict[str, Any]]
    ) -> tuple[float, float]:
        key = _point_key(*point)
        if key in self.parent:
            return self.find(key)
        for wire in wires:
            if _point_on_segment(key, wire):
                anchor = _point_key(wire["x1"], wire["y1"])
                return self.find(anchor)
        return self.find(key)


def _union_wires(wires: list[dict[str, Any]], dset: _DisjointSet) -> None:
    for wire in wires:
        start = _point_key(wire["x1"], wire["y1"])
        end = _point_key(wire["x2"], wire["y2"])
        dset.union(start, end)

    # A wire endpoint landing on another wire's interior (a T-intersection)
    # is the same geometry KiCad auto-junctions into one net, but the pass
    # above only merges each wire's own two endpoints. Union those crossing
    # wires together too, or they stay as separate trees.
    for wire in wires:
        for endpoint in (
            _point_key(wire["x1"], wire["y1"]),
            _point_key(wire["x2"], wire["y2"]),
        ):
            for other in wires:
                if other is wire:
                    continue
                if _point_on_segment(endpoint, other):
                    anchor = _point_key(other["x1"], other["y1"])
                    dset.union(endpoint, anchor)


def _ensure_connectivity_group(
    point: tuple[float, float],
    wires: list[dict[str, Any]],
    dset: _DisjointSet,
    groups: dict[tuple[float, float], dict[str, Any]],
) -> dict[str, Any]:
    root = dset.attach(point, wires)
    return groups.setdefault(
        root,
        {
            "points": set(),
            "labels": set(),
            "power": set(),
            "pins": [],
            "no_connect": False,
        },
    )


def _populate_connectivity_elements(
    data: dict[str, Any],
    no_connect_points: set[tuple[float, float]],
    symbol_mirrors: dict[tuple[str, int, float, float], str],
    dset: _DisjointSet,
    groups: dict[tuple[float, float], dict[str, Any]],
) -> bool:
    wires = data["wires"]
    all_pins_resolved = True
    for wire in wires:
        group = _ensure_connectivity_group(_point_key(wire["x1"], wire["y1"]), wires, dset, groups)
        group["points"].add(_point_key(wire["x1"], wire["y1"]))
        group["points"].add(_point_key(wire["x2"], wire["y2"]))

    for point in no_connect_points:
        group = _ensure_connectivity_group(point, wires, dset, groups)
        group["points"].add(point)
        group["no_connect"] = True

    for label in data["labels"]:
        pt = (float(label["x"]), float(label["y"]))
        group = _ensure_connectivity_group(pt, wires, dset, groups)
        group["points"].add(_point_key(label["x"], label["y"]))
        group["labels"].add(str(label["name"]))

    for power_symbol in data["power_symbols"]:
        pt = (float(power_symbol["x"]), float(power_symbol["y"]))
        group = _ensure_connectivity_group(pt, wires, dset, groups)
        group["points"].add(_point_key(power_symbol["x"], power_symbol["y"]))
        if not _is_pwr_flag(power_symbol):
            group["power"].add(str(power_symbol["value"]))

    for symbol in data["symbols"]:
        library, symbol_name = _split_lib_id(str(symbol["lib_id"]))
        pin_positions = get_pin_positions(
            library,
            symbol_name,
            float(symbol["x"]),
            float(symbol["y"]),
            int(symbol["rotation"]),
            int(symbol["unit"]),
            mirror=symbol_mirrors.get(_placed_symbol_key(symbol), ""),
        )
        pin_meta = get_pin_metadata(library, symbol_name, int(symbol["unit"]))
        if not pin_positions or pin_positions.keys() != pin_meta.keys():
            all_pins_resolved = False
        for pin_number, point in pin_positions.items():
            group = _ensure_connectivity_group(point, wires, dset, groups)
            group["points"].add(_point_key(*point))
            meta = pin_meta.get(pin_number, {})
            group["pins"].append(
                {
                    "reference": symbol["reference"],
                    "pin": pin_number,
                    "value": symbol["value"],
                    "name": meta.get("name", ""),
                    "etype": meta.get("etype", "unspecified"),
                }
            )
    return all_pins_resolved


def _has_direct_label_connections(
    data: dict[str, Any],
    groups: dict[tuple[float, float], dict[str, Any]],
    all_pins_resolved: bool,
    content: str,
) -> bool:
    """Recognize a narrow, unambiguous zero-wire page before name merging.

    Merged groups alone cannot prove label attachment: an orphan label can
    share a net name with genuine connections. Require each physical point
    to contain exactly one resolved pin and one label, with distinct
    components on every net. More complex geometry retains the existing
    gate behavior.
    """
    if (
        not all_pins_resolved
        or data["wires"]
        or data["power_symbols"]
        or data.get("buses")
        or not groups
        or len(data["labels"]) != len(groups)
    ):
        return False
    # The normalized graph does not distinguish label scopes. Only the
    # directly tested global-label subset is eligible; keep other scopes
    # conservative and ensure the source labels agree with the parsed data.
    source_labels = parse_labels(content)
    if len(source_labels) != len(data["labels"]) or any(
        label.kind != "global" for label in source_labels
    ):
        return False
    if {(label.text, _point_key(label.x, label.y)) for label in source_labels} != {
        (str(label["name"]), _point_key(label["x"], label["y"])) for label in data["labels"]
    }:
        return False
    references = {str(symbol["reference"]) for symbol in data["symbols"]}
    if len(references) < 2 or len(references) != len(data["symbols"]):
        return False
    net_refs: dict[str, set[str]] = {}
    resolved_refs: set[str] = set()
    for group in groups.values():
        if len(group["pins"]) != 1 or len(group["labels"]) != 1 or group["no_connect"]:
            return False
        label = next(iter(group["labels"]))
        if not label or group["pins"][0]["etype"] == "no_connect":
            return False
        reference = str(group["pins"][0]["reference"])
        resolved_refs.add(reference)
        net_refs.setdefault(label, set()).add(reference)
    return resolved_refs == references and all(len(refs) >= 2 for refs in net_refs.values())


def _collapse_and_normalize_groups(
    groups: dict[tuple[float, float], dict[str, Any]],
    dset: _DisjointSet,
    no_connect_points: set[tuple[float, float]],
) -> list[dict[str, Any]]:
    # Merge groups that share net/power names
    name_roots: dict[str, tuple[float, float]] = {}
    for root, group in groups.items():
        for name in {*group["labels"], *group["power"]}:
            if name in name_roots:
                dset.union(name_roots[name], root)
            else:
                name_roots[name] = root

    collapsed: dict[tuple[float, float], dict[str, Any]] = {}
    for root, group in groups.items():
        collapsed_root = dset.find(root)
        merged = collapsed.setdefault(
            collapsed_root,
            {
                "points": set(),
                "labels": set(),
                "power": set(),
                "pins": [],
                "no_connect": False,
            },
        )
        merged["points"].update(group["points"])
        merged["labels"].update(group["labels"])
        merged["power"].update(group["power"])
        merged["pins"].extend(group["pins"])
        merged["no_connect"] = bool(merged["no_connect"] or group.get("no_connect"))

    normalized: list[dict[str, Any]] = []
    for group in collapsed.values():
        names = sorted({*group["labels"], *group["power"]})
        points = sorted(group["points"])
        normalized.append(
            {
                "names": names,
                "points": points,
                "pins": sorted(
                    group["pins"],
                    key=lambda item: (item["reference"], item["pin"]),
                ),
                "no_connect": bool(
                    group.get("no_connect") or any(point in no_connect_points for point in points)
                ),
            }
        )
    return sorted(
        normalized,
        key=lambda group: (
            group["names"][0] if group["names"] else "~unnamed",
            len(group["pins"]),
            len(group["points"]),
        ),
    )


def _build_connectivity_groups(sch_file: Path) -> list[dict[str, Any]]:
    data = parse_schematic_file(sch_file)
    try:
        content = sch_file.read_text(encoding="utf-8")
    except OSError:
        content = ""
    groups, _ = _connectivity_groups_from_data(data, content)
    return groups


def _connectivity_groups_from_data(
    data: dict[str, Any], content: str
) -> tuple[list[dict[str, Any]], bool]:
    no_connect_points = _extract_no_connects(content) if content else set()
    symbol_mirrors = _placed_symbol_mirrors(content)

    dset = _DisjointSet()
    _union_wires(data["wires"], dset)

    groups: dict[tuple[float, float], dict[str, Any]] = {}
    all_pins_resolved = _populate_connectivity_elements(
        data, no_connect_points, symbol_mirrors, dset, groups
    )
    direct_labels = _has_direct_label_connections(data, groups, all_pins_resolved, content)
    return _collapse_and_normalize_groups(groups, dset, no_connect_points), direct_labels


class SchematicChangedDuringAnalysisError(ValueError):
    """The schematic changed while its connectivity evidence was collected."""


def _schematic_file_identity(stat_result: os.stat_result) -> tuple[int, ...]:
    return (
        stat_result.st_dev,
        stat_result.st_ino,
        stat_result.st_size,
        stat_result.st_mtime_ns,
        stat_result.st_ctime_ns,
    )


@dataclass(frozen=True)
class SchematicFileRevision:
    """File content and identity scoped to one analysis, never cached."""

    path: Path
    identity: tuple[int, ...]
    content: bytes

    @classmethod
    def capture(cls, path: Path) -> SchematicFileRevision:
        return cls(path, _schematic_file_identity(path.stat()), path.read_bytes())

    def verify_unchanged(self) -> None:
        message = "Schematic changed during analysis; save edits and retry."
        try:
            unchanged = (
                self.path.read_bytes() == self.content
                and _schematic_file_identity(self.path.stat()) == self.identity
            )
        except OSError as exc:
            raise SchematicChangedDuringAnalysisError(message) from exc
        if not unchanged:
            raise SchematicChangedDuringAnalysisError(message)


@dataclass(slots=True)
class _ScopedSchematicParses:
    revisions: dict[Path, SchematicFileRevision]
    parsed: dict[Path, dict[str, Any]] = field(default_factory=dict)


_SCOPED_SCHEMATIC_PARSES: ContextVar[_ScopedSchematicParses | None] = ContextVar(
    "scoped_schematic_parses", default=None
)


@contextmanager
def reuse_checked_schematic_parses(revisions: Sequence[SchematicFileRevision]) -> Iterator[None]:
    """Reuse parsed data only inside a checked saved-source gate evaluation."""
    token = _SCOPED_SCHEMATIC_PARSES.set(
        _ScopedSchematicParses({revision.path: revision for revision in revisions})
    )
    try:
        yield
    finally:
        _SCOPED_SCHEMATIC_PARSES.reset(token)


def analyze_schematic_file(
    sch_file: Path,
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Reuse one parse within a checked, single-file connectivity analysis.

    Return parsed data, normalized groups, and a conservative direct-label
    structural evidence flag. Keep the backend's original path and library
    resolution. Verify bytes and file identity around analysis to detect
    external edits/replacements. This
    is not a persistent cache or an exclusive filesystem lock.
    """
    revision = SchematicFileRevision.capture(sch_file)
    data = parse_schematic_file(sch_file)
    content = revision.content.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    groups, direct_labels = _connectivity_groups_from_data(data, content)
    revision.verify_unchanged()
    return data, groups, direct_labels


def build_connectivity_groups(sch_file: Path) -> list[dict[str, Any]]:
    """Return the normalized electrical connectivity groups for a schematic."""
    return _build_connectivity_groups(sch_file)


def _project_name() -> str:
    cfg = get_config()
    if cfg.project_file is not None:
        return cfg.project_file.stem
    return "KiCadMCP"


def _iter_child_sheet_paths(sch_file: Path) -> list[tuple[str, Path]]:
    sch_file = sch_file.resolve()
    root_dir = sch_file.parent
    try:
        schematic = _load_kicad_schematic(sch_file)
    except Exception as exc:
        logger.debug(
            "schematic_sheet_discovery_failed",
            schematic_file=str(sch_file),
            error=str(exc),
        )
        return []

    discovered: list[tuple[str, Path]] = []

    def visit(
        current_name: str,
        current_path: Path,
        current_schematic: _LoadedSchematicLike,
        seen: frozenset[Path],
    ) -> None:
        hierarchy = current_schematic.sheets.get_sheet_hierarchy()
        children = hierarchy.get("root", {}).get("children", [])
        for child in children:
            child_name = str(child.get("name", "Sheet"))
            filename = child.get("filename")
            if not filename:
                continue
            try:
                child_file = resolve_child_sheet(root_dir, current_path, str(filename))
            except UnsafePathError:
                continue
            if child_file in seen:
                continue
            display_name = f"{current_name}/{child_name}" if current_name else child_name
            discovered.append((display_name, child_file))
            if child_file.exists():
                try:
                    visit(
                        display_name,
                        child_file,
                        _load_kicad_schematic(child_file),
                        seen | {child_file},
                    )
                except Exception as exc:
                    logger.debug(
                        "schematic_child_sheet_load_failed",
                        sheet=display_name,
                        schematic_file=str(child_file),
                        error=str(exc),
                    )

    visit("", sch_file, schematic, frozenset({sch_file}))
    return discovered


def wire_block(
    x1: float, y1: float, x2: float, y2: float, kind: str = "wire", uuid_str: str | None = None
) -> str:
    """Create a schematic wire or bus block."""
    uid = uuid_str if uuid_str is not None else new_uuid()
    return (
        f"\t({kind}\n"
        f"\t\t(pts (xy {_fmt_mm(x1)} {_fmt_mm(y1)}) (xy {_fmt_mm(x2)} {_fmt_mm(y2)}))\n"
        "\t\t(stroke (width 0) (type solid))\n"
        f'\t\t(uuid "{uid}")\n'
        "\t)"
    )


# KiCad label justification is relative to the text, not the sheet. Native
# KiCad 10 SVG confirms left/right keeps both cardinal vertical labels clear
# of the directional icon or frame; top/bottom centers text along the wire.
_LABEL_JUSTIFY_BY_ROTATION: dict[int, str] = {0: "left", 90: "left", 180: "right", 270: "right"}


def _normalize_label_justify(justify: str | None) -> str | None:
    """Turn a ``LabelJustify`` value into the raw S-expression token string.

    Returns ``None`` when unset (caller may apply a rotation-derived default),
    or ``""`` when the literal ``"none"`` explicitly requests KiCad's centered
    default with no override.
    """
    if justify is None:
        return None
    if justify == "none":
        return ""
    return justify


def label_block(
    name: str,
    x: float,
    y: float,
    rotation: int = 0,
    global_label: bool = False,
    shape: str | None = None,
    kind: str | None = None,
    justify: str | None = None,
) -> str:
    """Create a schematic label block."""
    effective_kind = kind or ("global_label" if global_label else "label")
    effective_shape = shape
    if effective_kind == "global_label" and effective_shape is None:
        effective_shape = "bidirectional"
    shape_line = f"\t\t(shape {effective_shape})\n" if effective_shape else ""
    resolved_justify = _normalize_label_justify(justify)
    if resolved_justify is None:
        resolved_justify = (
            _LABEL_JUSTIFY_BY_ROTATION.get(rotation, "")
            if effective_kind in ("global_label", "hierarchical_label")
            else ""
        )
    justify_part = f" (justify {resolved_justify})" if resolved_justify else ""
    return (
        f"\t({effective_kind} {_sexpr_string(name)}\n"
        f"{shape_line}"
        f"\t\t(at {_fmt_mm(x)} {_fmt_mm(y)} {rotation})\n"
        f"\t\t(effects (font (size 1.524 1.524)){justify_part})\n"
        f'\t\t(uuid "{new_uuid()}")\n'
        "\t)"
    )


def no_connect_block(x: float, y: float) -> str:
    """Create a no-connect marker."""
    return f'\t(no_connect (at {_fmt_mm(x)} {_fmt_mm(y)}) (uuid "{new_uuid()}"))'


def bus_entry_block(x: float, y: float, direction: str) -> str:
    """Create a bus wire entry block."""
    offset_map = {
        "up_right": (2.54, -2.54),
        "down_right": (2.54, 2.54),
        "up_left": (-2.54, -2.54),
        "down_left": (-2.54, 2.54),
    }
    dx, dy = offset_map[direction]
    return (
        "\t(bus_entry\n"
        f"\t\t(at {_fmt_mm(x)} {_fmt_mm(y)})\n"
        f"\t\t(size {_fmt_mm(dx)} {_fmt_mm(dy)})\n"
        "\t\t(stroke (width 0) (type solid))\n"
        f'\t\t(uuid "{new_uuid()}")\n'
        "\t)"
    )


def _project_root_schematic() -> Path | None:
    """Return the project's top-level schematic, even when a child sheet is active."""
    cfg = get_config()
    if cfg.project_file is not None:
        candidate = cfg.project_file.with_suffix(_SCHEMATIC_EXTENSION)
        if candidate.exists():
            return candidate
    if cfg.sch_file is not None and cfg.sch_file.exists():
        return cfg.sch_file
    return None


def _used_project_references(target: Path, include_target: bool) -> set[str]:
    """Return references used anywhere in the project hierarchy (see ``UsedReferences``)."""
    return project_references(_project_root_schematic(), target, include_target=include_target)


def place_symbol_block(
    lib_id: str,
    x: float,
    y: float,
    reference: str,
    value: str,
    footprint: str = "",
    rotation: int = 0,
    unit: int = 1,
    project_name: str = "KiCadMCP",
    root_uuid: str = "",
    properties: dict[str, str] | None = None,
    instance_path: str = "",
) -> str:
    """Build a schematic symbol instance block.

    ``instance_path`` is the full hierarchical sheet path (``/<root uuid>`` or
    ``/<root uuid>/<sheet uuid>...``). When empty, the path is ``/<root_uuid>``.

    ``properties`` are extra fields written verbatim as additional
    ``(property ...)`` entries. Keys colliding with the standard
    Reference/Value/Footprint/Datasheet fields are ignored so the dedicated
    ``reference``/``value``/``footprint`` inputs always take precedence.
    """
    symbol_uuid = new_uuid()
    root = root_uuid or new_uuid()
    path = instance_path or f"/{root}"
    is_power_symbol = lib_id.startswith(_POWER_LIB_PREFIX) or reference.startswith("#PWR")
    if is_power_symbol and value.upper().startswith("GND"):
        value_y = y + 5.08
        reference_y = y + 6.35
    elif is_power_symbol:
        value_y = y - 5.08
        reference_y = y - 6.35
    else:
        reference_y = y - 3.81
        value_y = y + 3.81
    reference_effects = (
        "\t\t\t(effects (font (size 1.27 1.27)) (hide yes))"
        if is_power_symbol
        else "\t\t\t(effects (font (size 1.27 1.27)))"
    )
    extra_property_blocks: list[str] = []
    for field_name, field_value in (properties or {}).items():
        if field_name in STANDARD_SYMBOL_FIELDS:
            continue
        extra_property_blocks.append(
            f"\t\t(property {_sexpr_string(field_name)} {_sexpr_string(field_value)}\n"
            f"\t\t\t(at {_fmt_mm(x)} {_fmt_mm(y)} 0)\n"
            "\t\t\t(effects (font (size 1.27 1.27)) (hide yes))\n"
            "\t\t)\n"
        )
    extra_properties = "".join(extra_property_blocks)
    return (
        "\t(symbol\n"
        f"\t\t(lib_id {_sexpr_string(lib_id)})\n"
        f"\t\t(at {_fmt_mm(x)} {_fmt_mm(y)} {rotation})\n"
        f"\t\t(unit {unit})\n"
        "\t\t(exclude_from_sim no)\n"
        "\t\t(in_bom yes)\n"
        "\t\t(on_board yes)\n"
        "\t\t(dnp no)\n"
        f'\t\t(uuid "{symbol_uuid}")\n'
        f'\t\t(property "Reference" {_sexpr_string(reference)}\n'
        f"\t\t\t(at {_fmt_mm(x)} {_fmt_mm(reference_y)} {rotation})\n"
        f"{reference_effects}\n"
        "\t\t)\n"
        f'\t\t(property "Value" {_sexpr_string(value)}\n'
        f"\t\t\t(at {_fmt_mm(x)} {_fmt_mm(value_y)} {rotation})\n"
        "\t\t\t(effects (font (size 1.27 1.27)))\n"
        "\t\t)\n"
        f'\t\t(property "Footprint" {_sexpr_string(footprint)}\n'
        f"\t\t\t(at {_fmt_mm(x)} {_fmt_mm(y)} {rotation})\n"
        "\t\t\t(effects (font (size 1.27 1.27)) (hide yes))\n"
        "\t\t)\n"
        '\t\t(property "Datasheet" "~"\n'
        f"\t\t\t(at {_fmt_mm(x)} {_fmt_mm(y)} 0)\n"
        "\t\t\t(effects (font (size 1.27 1.27)) (hide yes))\n"
        "\t\t)\n"
        f"{extra_properties}"
        "\t\t(instances\n"
        f"\t\t\t(project {_sexpr_string(project_name)}\n"
        f'\t\t\t\t(path "{path}"\n'
        f"\t\t\t\t\t(reference {_sexpr_string(reference)}) (unit {unit})\n"
        "\t\t\t\t)\n"
        "\t\t\t)\n"
        "\t\t)\n"
        "\t)"
    )


def _append_before_sheet_instances(content: str, block: str) -> str:
    marker = "\t(sheet_instances"
    if marker in content:
        return content.replace(marker, f"{block}\n{marker}", 1)
    return content.rstrip().rstrip(")") + f"\n{block}\n)\n"


def _duplicate_uuids(content: str) -> set[str]:
    """Return element UUIDs that appear more than once in a schematic.

    Every KiCad schematic element carries a unique UUID. A regex/string mutation
    that clones a block (instead of generating a fresh UUID) produces duplicates
    that parse fine but corrupt connectivity and instance paths in KiCad — exactly
    the silent-corruption class the transactional writer must refuse.
    """
    seen: set[str] = set()
    duplicates: set[str] = set()
    for match in re.finditer(r'\(uuid\s+"([0-9a-fA-F-]+)"', content):
        value = match.group(1)
        if value in seen:
            duplicates.add(value)
        else:
            seen.add(value)
    return duplicates


def _is_balanced_sexpr(content: str) -> bool:
    depth = 0
    in_string = False
    escaped = False
    for char in content:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0 and not in_string


def _validate_schematic_text(content: str) -> None:
    if not _is_balanced_sexpr(content):
        raise ValueError("Refusing to write an invalid schematic with unbalanced parentheses.")
    if re.search(r'\(paper\s+"User"\s*\)', content):
        raise ValueError(
            'Refusing to write an invalid schematic with incomplete (paper "User") dimensions.'
        )
    duplicate_uuids = _duplicate_uuids(content)
    if duplicate_uuids:
        sample = ", ".join(sorted(duplicate_uuids)[:5])
        raise ValueError(
            "Refusing to write a schematic with duplicate element UUIDs "
            f"(a string/regex mutation likely cloned a block): {sample}."
        )


def _guard_schematic_structural_loss(
    sch_file: Path,
    before: str,
    after: str,
    *,
    allow_node_loss: bool = False,
) -> None:
    """Refuse accidental structural loss before committing a schematic write.

    Most file-backed schematic tools still apply deterministic text mutations rather
    than a fully lossless kicad-sch-api serializer.  The same round-trip safety
    invariant still applies: a mutator may add or move structure, but it must not
    silently drop fragile constructs such as global labels, hierarchical labels,
    buses, sheets, power symbols, or wires.  Intentional delete/replace workflows
    must opt in with ``allow_node_loss=True`` so destructive behavior is explicit at
    the call site.
    """
    if allow_node_loss or before == after:
        return
    lost = dropped_nodes(before, after)
    if not lost:
        return
    detail = ", ".join(f"{kind} {b}->{a}" for kind, (b, a) in sorted(lost.items()))
    raise SchematicWriteUnsafeError(
        f"Refusing to write {sch_file.name}: the schematic mutation dropped structure "
        f"({detail}). The original file was preserved; use an explicit destructive "
        "path only for intentional delete/replace operations."
    )


def _find_placed_symbol_blocks(
    content: str,
    reference: str,
) -> list[tuple[str, int, int, dict[str, Any]]]:
    """Locate placed symbol instance blocks by reference designator."""
    matches: list[tuple[str, int, int, dict[str, Any]]] = []
    cursor = 0
    while cursor < len(content):
        if content.startswith(_SEXPR_SYMBOL_OPEN, cursor):
            block, length = _extract_block(content, cursor)
            if block:
                parsed = _parse_symbol_block(block)
                if parsed is not None and parsed["reference"] == reference:
                    matches.append((block, cursor, cursor + length, parsed))
                cursor += length
                continue
        cursor += 1
    return matches


def _find_placed_symbol_block(
    content: str,
    reference: str,
) -> tuple[str, int, int, dict[str, Any]] | None:
    """Locate the first placed symbol instance block by reference designator."""
    matches = _find_placed_symbol_blocks(content, reference)
    return matches[0] if matches else None


def _schematic_state_path(filename: str) -> Path:
    cfg = get_config()
    if cfg.project_dir is None:
        raise ValueError("No active project is configured.")
    target = cfg.project_dir / _SCHEMATIC_STATE_DIRNAME
    target.mkdir(parents=True, exist_ok=True)
    return target / filename


def _atomic_write_state(path: Path, content: str) -> None:
    """Replace a preview/visual-diff state file without exposing partial writes."""
    temporary: Path | None = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", delete=False, dir=path.parent) as handle:
            temporary = Path(handle.name)
            handle.write(content)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _load_schematic_state(filename: str, default: dict[str, Any]) -> dict[str, Any]:
    path = _schematic_state_path(filename)
    if not path.exists():
        _atomic_write_state(path, json.dumps(default, indent=2))
        return dict(default)
    try:
        return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return dict(default)


def _save_schematic_state(filename: str, payload: dict[str, Any]) -> Path:
    path = _schematic_state_path(filename)
    _atomic_write_state(path, json.dumps(payload, indent=2))
    return path


def _symbol_by_reference(reference: str) -> dict[str, Any]:
    symbols = parse_schematic_file(_get_schematic_file())["symbols"]
    match = next(
        (symbol for symbol in symbols if str(symbol.get("reference", "")) == reference),
        None,
    )
    if match is None:
        raise ValueError(f"Reference '{reference}' was not found in the schematic.")
    return cast(dict[str, Any], match)


def _next_reference(prefix: str) -> str:
    symbols = parse_schematic_file(_get_schematic_file())["symbols"]
    highest = 0
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)$")
    for symbol in symbols:
        reference = str(symbol.get("reference", ""))
        match = pattern.match(reference)
        if match is not None:
            highest = max(highest, int(match.group(1)))
    return f"{prefix}{highest + 1}"


def _read_schematic_snapshot(path: Path, *, normalize_wires: bool) -> str:
    if normalize_wires:
        return path.read_text(encoding="utf-8")
    return path.read_bytes().decode("utf-8")


def _replace_schematic_with_retry(
    temporary: Path, destination: Path, current: str, *, normalize_wires: bool
) -> None:
    # Windows readers can briefly deny rename/delete sharing. Retry only
    # atomic replacement, never the mutation itself.
    for attempt in range(6):
        try:
            temporary.replace(destination)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in {5, 32, 33} or attempt == 5:
                raise
            time.sleep(0.02 * (attempt + 1))
            if _read_schematic_snapshot(destination, normalize_wires=normalize_wires) != current:
                raise SchematicWriteUnsafeError(
                    "The schematic changed while awaiting atomic replacement. "
                    "Retry the edit against the current file."
                ) from exc


def _publish_schematic_update(
    destination: Path, current: str, updated: str, *, normalize_wires: bool
) -> None:
    temporary: Path | None = None
    try:
        with NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline=None if normalize_wires else "",
            delete=False,
            dir=destination.parent,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(updated)
        _replace_schematic_with_retry(
            temporary, destination, current, normalize_wires=normalize_wires
        )
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _transactional_write_to_schematic_file(
    sch_file: Path,
    mutator: Callable[[str], str],
    *,
    allow_node_loss: bool = False,
    normalize_wires: bool = True,
) -> str:
    """Read, mutate, validate, and atomically rewrite a schematic file.

    File-backed schematic tools are often invoked in batches.  Keep the full
    read-mutate-validate-replace critical section serialized so concurrent
    calls cannot read the same baseline and lose each other's edits.
    """
    with _SCHEMATIC_WRITE_LOCK:
        sch_file = sch_file.resolve()
        current = _read_schematic_snapshot(sch_file, normalize_wires=normalize_wires)
        mutated = mutator(current)
        if not normalize_wires and mutated == current:
            return str(sch_file)
        _guard_schematic_structural_loss(
            sch_file, current, mutated, allow_node_loss=allow_node_loss
        )
        updated = _normalize_schematic_wire_connectivity(mutated) if normalize_wires else mutated
        _validate_schematic_text(updated)
        _publish_schematic_update(sch_file, current, updated, normalize_wires=normalize_wires)
        if updated != current:
            try:
                _record_schematic_visual_diff(sch_file, current, updated)
            except (OSError, ValueError, AttributeError) as exc:
                logger.warning(
                    "schematic_visual_diff_record_failed",
                    path=str(sch_file),
                    error=str(exc),
                )
        clear_ttl_cache()
        return str(sch_file)


def _transactional_write_fields(sch_file: Path, mutator: Callable[[str], str]) -> str:
    """Field-only edits must not normalize wires or rewrite an unchanged file."""
    return _transactional_write_to_schematic_file(sch_file, mutator, normalize_wires=False)


def _transactional_write_to_schematic(
    mutator: Callable[[str], str],
    *,
    allow_node_loss: bool = False,
) -> str:
    """Read, mutate, validate, and atomically rewrite the active schematic."""
    return _transactional_write_to_schematic_file(
        _get_schematic_file(), mutator, allow_node_loss=allow_node_loss
    )


def transactional_write(
    mutator: Callable[[str], str],
    sch_file: Path | None = None,
    *,
    allow_node_loss: bool = False,
) -> str:
    """Read, mutate, validate, and atomically rewrite a schematic file."""
    if sch_file is not None:
        return _transactional_write_to_schematic_file(
            sch_file, mutator, allow_node_loss=allow_node_loss
        )
    if allow_node_loss:
        return _transactional_write_to_schematic(mutator, allow_node_loss=True)
    return get_schematic_backend().transactional_write(mutator)


def _update_symbol_property_block(
    block: str,
    parsed: dict[str, Any],
    field: str,
    value: str,
) -> str:
    """Set ``field`` to ``value`` on a single placed-symbol block.

    Updates the property in place when present, otherwise inserts a new hidden
    property entry so the value is recorded without disturbing the layout.
    """
    pattern = re.compile(
        rf'(\(property\s+{re.escape(_sexpr_string(field))}\s+)("(?:\\.|[^"\\])*")',
        re.DOTALL,
    )
    for name, start, end in _top_level_sexpr_blocks(block):
        if name != "property":
            continue
        match = pattern.match(block, start, end)
        if match is None:
            continue
        updated = block[: match.start(2)] + _sexpr_string(value) + block[match.end(2) :]
        if field == "Reference":
            return rewrite_symbol_instance_reference(
                updated, str(parsed.get("reference", "")), value, _project_name()
            )
        return updated

    insert_point = block.rfind("\t\t(instances")
    if insert_point == -1:
        insert_point = block.rfind("\n\t)")
    if insert_point == -1:
        reference = str(parsed.get("reference", "?"))
        raise ValueError(f"Could not update '{reference}' in the schematic.")
    x = parsed["x"]
    y = parsed["y"]
    rotation = parsed["rotation"]
    property_block = (
        f"\t\t(property {_sexpr_string(field)} {_sexpr_string(value)}\n"
        f"\t\t\t(at {_fmt_mm(x)} {_fmt_mm(y)} {rotation})\n"
        "\t\t\t(effects (font (size 1.27 1.27)) (hide yes))\n"
        "\t\t)\n"
    )
    return block[:insert_point] + property_block + block[insert_point:]


def _set_property_position(
    block: str,
    field: str,
    x: float,
    y: float,
    angle: float,
    *,
    justify: frozenset[str],
) -> str:
    """Apply the field placer's position and text anchor, preserving other effects."""
    marker = f'(property "{field}"'
    for name, start, end in _top_level_sexpr_blocks(block):
        if name != "property" or not block.startswith(marker, start):
            continue
        prop_block = block[start:end]
        children = {name: (a, b) for name, a, b in _top_level_sexpr_blocks(prop_block)}
        if "at" not in children or "effects" not in children:
            return block
        a, b = children["effects"]
        effects = prop_block[a:b]
        existing = _label_justify_from_block(effects).split()
        # Keep non-positional flags (e.g. mirror) and change only the text anchor.
        other = [token for token in existing if token not in {"left", "right", "top", "bottom"}]
        desired = sorted(justify) + other
        edits: list[tuple[int, int, str]] = []
        if set(existing) != set(desired):
            edits.append((a, b, _set_label_justify(effects, " ".join(desired))))
        a, b = children["at"]
        new_at = f"(at {_fmt_mm(x)} {_fmt_mm(y)} {int(round(angle))})"
        edits.append((a, b, new_at))
        for a, b, replacement in sorted(edits, reverse=True):
            prop_block = prop_block[:a] + replacement + prop_block[b:]
        return block[:start] + prop_block + block[end:]
    return block


def _symbol_body_and_pins(parsed: dict[str, Any]) -> tuple[GeoBox, list[tuple[float, float]]]:
    """Return the body box and absolute pin tips for a parsed placed symbol."""
    x = float(parsed.get("x", 0.0) or 0.0)
    y = float(parsed.get("y", 0.0) or 0.0)
    pin_points: list[tuple[float, float]] = []
    lib_id = str(parsed.get("lib_id", "") or "")
    if lib_id:
        try:
            library, symbol_name = _split_lib_id(lib_id)
            pins = get_pin_positions(
                library=library,
                symbol_name=symbol_name,
                sym_x=x,
                sym_y=y,
                rotation=int(parsed.get("rotation", 0) or 0),
                unit=int(parsed.get("unit", 1) or 1),
            )
            pin_points = list(pins.values())
        except (OSError, ValueError) as exc:
            logger.debug("autoplace_fields_pin_lookup_failed", lib_id=lib_id, error=str(exc))
    body = body_box_from_pins(pin_points, center=(x, y))
    return body, pin_points


def _movable_field_specs(block: str, parsed: dict[str, Any]) -> list[FieldSpec]:
    """Read visible, movable Reference/Value fields without changing their content."""
    props = _symbol_property_blocks(block)
    # Do not reposition a user-locked pair around an approximate obstacle.
    if any(
        _symbol_bool_flag(props.get(name, ""), "do_not_autoplace", default=False)
        for name in ("Reference", "Value")
    ):
        return []
    specs: list[FieldSpec] = []
    for name in ("Reference", "Value"):
        prop = props.get(name, "")
        if not prop or _symbol_bool_flag(prop, "hide", default=False):
            continue
        if re.search(r"\bhide\s*\)", prop) or _symbol_bool_flag(prop, "show_name", default=False):
            continue
        size = re.search(r"\(size\s+([\d.]+)", prop)
        font = float(size.group(1)) if size else 1.27
        specs.append(
            FieldSpec(
                name,
                str(parsed.get(name.lower(), "")),
                font or 1.27,
                bold=bool(re.search(r"\(bold\s+yes\)|\bbold\s*\)", prop)),
            )
        )
    return specs


def _field_placements_are_clear(
    specs: Sequence[FieldSpec],
    placements: Sequence[FieldPlacement],
    obstacles: Sequence[GeoBox],
    sheet: GeoBox | None,
) -> bool:
    # A least-bad side is not necessarily a readable one. Refuse to move
    # fields into known collisions or outside the page.
    for spec, placement in zip(specs, placements, strict=True):
        if not spec.text:
            continue
        box = placement.text_field(spec.text, spec.font_mm, bold=spec.bold).box()
        if any(box.overlaps(obstacle) for obstacle in obstacles):
            return False
        if sheet is not None and not box.inside(sheet):
            return False
    return True


def _apply_field_placements(
    block: str, rotation: float, specs: Sequence[FieldSpec], placements: Sequence[FieldPlacement]
) -> str:
    new_block = block
    for spec, placement in zip(specs, placements, strict=True):
        if not spec.text:
            continue
        new_block = _set_property_position(
            new_block,
            spec.name,
            placement.x,
            placement.y,
            (placement.angle + int(rotation)) % 180,
            justify=horizontal_symbol_field_justify(placement.justify, rotation),
        )
    return new_block


def _autoplace_visible_fields_for_ref(
    content: str,
    ref: str,
    bodies: dict[str, GeoBox],
    body_pins: dict[str, tuple[GeoBox, list[tuple[float, float]]]],
    *,
    extra_obstacles: Sequence[GeoBox] = (),
    sheet: GeoBox | None = None,
) -> tuple[str, bool]:
    matches = _find_placed_symbol_blocks(content, ref)
    # References with multiple units and mirrored symbols need instance-specific
    # geometry and anchors; leave those unchanged rather than guessing.
    if len(matches) != 1:
        return content, False
    block, start, end, parsed = matches[0]
    if re.search(r"\(mirror\s+[xy]\)", block):
        return content, False
    body, pins = body_pins[ref] if ref in body_pins else _symbol_body_and_pins(parsed)
    obstacles = [box for other, box in bodies.items() if other != ref]
    obstacles.extend(extra_obstacles)
    specs = _movable_field_specs(block, parsed)
    if not specs:
        return content, False
    placements = autoplace_fields(body, pins, obstacles, specs)
    if not _field_placements_are_clear(specs, placements, obstacles, sheet):
        return content, False
    new_block = _apply_field_placements(block, float(parsed.get("rotation", 0)), specs, placements)
    if new_block == block:
        return content, False
    return content[:start] + new_block + content[end:], True


def _merge_cached_field_geometry(
    content: str,
    bodies: dict[str, GeoBox],
    body_pins: dict[str, tuple[GeoBox, list[tuple[float, float]]]],
) -> dict[str, list[GeoBox]]:
    """Use cached symbol extents as well as library pin geometry."""
    placed = parse_placed_symbols(content)
    field_boxes = {symbol.reference: [field.box() for field in symbol.fields] for symbol in placed}
    for symbol in placed:
        if symbol.reference in body_pins:
            old_body, pins = body_pins[symbol.reference]
            merged = union([old_body, symbol.body])
            if merged is not None:
                body_pins[symbol.reference] = (merged, pins)
                bodies[symbol.reference] = merged
        else:
            bodies[symbol.reference] = symbol.body
    return field_boxes


def _fixed_field_obstacles(content: str) -> tuple[list[GeoBox], GeoBox]:
    """Collect sheet boundaries and fixed connection/label obstacles."""
    # The existing parsers distinguish root wire/bus nodes from quoted text.
    wire_boxes = [
        GeoBox(
            min(w["x1"], w["x2"]),
            min(w["y1"], w["y2"]),
            max(w["x1"], w["x2"]),
            max(w["y1"], w["y2"]),
        ).expanded(0.254)
        for w in [*_extract_wires(content), *_extract_buses(content)]
    ]
    fixed_obstacles = wire_boxes + [label.box().expanded(0.254) for label in parse_labels(content)]
    width, height = parse_paper_extent(content)
    sheet = GeoBox(0, 0, width, height)
    return fixed_obstacles, sheet


def _place_target_fields(
    content: str,
    targets: Sequence[str],
    bodies: dict[str, GeoBox],
    body_pins: dict[str, tuple[GeoBox, list[tuple[float, float]]]],
    updated: list[str],
) -> str:
    field_boxes = _merge_cached_field_geometry(content, bodies, body_pins)
    fixed_obstacles, sheet = _fixed_field_obstacles(content)
    new_content = content
    for ref in targets:
        obstacles = fixed_obstacles + [
            box for other, fields in field_boxes.items() if other != ref for box in fields
        ]
        new_content, changed = _autoplace_visible_fields_for_ref(
            new_content, ref, bodies, body_pins, extra_obstacles=obstacles, sheet=sheet
        )
        if changed:
            updated.append(ref)
            match = _find_placed_symbol_block(new_content, ref)
            if match is not None:
                field_boxes[ref] = [
                    field.box()
                    for symbol in parse_placed_symbols(match[0])
                    for field in symbol.fields
                ]
    return new_content


def _repair_compiled_field_intrusions(content: str) -> str:
    """Place overlapping generated fields before committing a wired sheet."""
    targets = list(
        dict.fromkeys(
            finding.ref
            for finding in detect_field_body_intrusion(parse_placed_symbols(content))
            if finding.ref
        )
    )
    if not targets:
        return content
    geometry = {
        str(parsed["reference"]): _symbol_body_and_pins(parsed)
        for _, _, _, parsed in _find_all_placed_symbol_blocks(content)
    }
    bodies = {ref: pair[0] for ref, pair in geometry.items()}
    return _place_target_fields(content, targets, bodies, geometry, [])


def _build_autoplace_fields_mutator(
    sch_file: Path,
    references: list[str] | None = None,
) -> tuple[Callable[[str], str], list[str], list[str]]:
    """Return ``(mutator, targets, updated)`` for Reference/Value field placement.

    ``mutator`` rewrites each target symbol's visible field positions; ``updated``
    is appended to as the mutator runs so callers can report what changed. Shared
    by the ``sch_autoplace_fields`` tool and the readability fix loop.
    """
    baseline = sch_file.read_bytes().decode("utf-8")
    symbols = parse_schematic_file(sch_file)["symbols"]
    wanted = set(references) if references else None

    bodies: dict[str, GeoBox] = {}
    body_pins: dict[str, tuple[GeoBox, list[tuple[float, float]]]] = {}
    for symbol in symbols:
        ref = str(symbol.get("reference", ""))
        if not ref:
            continue
        body, pins = _symbol_body_and_pins(symbol)
        bodies[ref] = body
        body_pins[ref] = (body, pins)

    targets = list(
        dict.fromkeys(
            str(s.get("reference", ""))
            for s in symbols
            if str(s.get("reference", ""))
            and (wanted is None or str(s.get("reference", "")) in wanted)
        )
    )
    updated: list[str] = []

    def mutator(content: str) -> str:
        if content != baseline:
            raise SchematicWriteUnsafeError(
                "The schematic changed while field placement was being prepared. "
                "Retry on the current sheet."
            )
        updated.clear()
        return _place_target_fields(content, targets, bodies, body_pins, updated)

    return mutator, targets, updated


def _autoplace_fields_apply(sch_file: Path, references: list[str] | None = None) -> list[str]:
    """Apply Reference/Value field auto-placement to ``sch_file`` and return moved refs."""
    mutator, targets, updated = _build_autoplace_fields_mutator(sch_file, references)
    if not targets:
        return []
    _transactional_write_fields(sch_file, mutator)
    return updated


def _resize_sheet_apply(sch_file: Path, paper: str) -> bool:
    """Set the sheet paper size on ``sch_file``; return whether it changed."""
    if paper not in PAPER_SIZES_MM:
        return False
    changed = False

    def mutator(current: str) -> str:
        nonlocal changed
        new_text = re.sub(
            r'\(paper\s+"[^"]+"(?:\s+[\d.]+\s+[\d.]+)?\)',
            f'(paper "{paper}")',
            current,
            count=1,
        )
        if new_text == current and "(paper" not in current:
            new_text = re.sub(
                r"(\(kicad_sch[^\n]*\n)",
                rf'\1\t(paper "{paper}")\n',
                current,
                count=1,
            )
        changed = new_text != current
        return new_text

    _transactional_write_to_schematic_file(sch_file, mutator)
    return changed


def _schematic_has_connections(content: str) -> bool:
    """Whether the sheet has any geometry/name connections symbols attach to.

    Wires, labels (local/global/hierarchical) and power symbols all pin a
    symbol's pins to a net by position; moving such a symbol would silently break
    those connections. When none are present the sheet is a bag of unconnected
    symbols that can be re-spaced freely.
    """
    if _extract_wires(content) or _extract_labels(content):
        return True
    if re.search(r"\(bus\b", content):
        return True
    # Power symbols (lib_id "power:...") connect pins by name at their position.
    return bool(re.search(r'\(lib_id\s+"power:', content))


def _shift_at_in_block(block: str, dx: float, dy: float) -> str:
    """Translate every ``(at x y r)`` in a symbol instance block by (dx, dy).

    A placed symbol's root and property positions are all absolute schematic
    coordinates, so shifting them together moves the symbol and its text as a
    unit. Pins carry no ``(at)`` in the instance (they live in lib_symbols), so
    this never disturbs electrical geometry.
    """

    def repl(match: re.Match[str]) -> str:
        x = float(match.group(1)) + dx
        y = float(match.group(2)) + dy
        rot = match.group(3)
        return f"(at {_fmt_mm(x)} {_fmt_mm(y)} {rot})"

    return re.sub(r"\(at\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\)", repl, block)


def _respace_symbol_positions(
    content: str,
    old_pos: dict[str, tuple[float, float]],
    new_pos: dict[str, tuple[float, float]],
    moved: list[str],
) -> str:
    """Relocate drafted symbol blocks, retaining the transaction caller's list."""
    new_content = content
    for ref in sorted(new_pos):
        match = _find_placed_symbol_block(new_content, ref)
        if match is None:
            continue
        block, start, end, _parsed = match
        ox, oy = old_pos[ref]
        nx, ny = new_pos[ref]
        dx, dy = nx - ox, ny - oy
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            continue
        new_block = _shift_at_in_block(block, dx, dy)
        new_content = new_content[:start] + new_block + new_content[end:]
        moved.append(ref)
    return new_content


def _respace_symbols_apply(sch_file: Path) -> list[str]:
    """Re-space all symbols onto a body-sized, page-bounded grid; return moved refs.

    Caller must ensure the sheet has no connections (see
    :func:`_schematic_has_connections`) — this moves symbols freely and is only
    safe when nothing attaches to their pins. Cell size is the largest symbol
    body plus clearance so even wide parts do not overlap after the move.
    """
    symbols = parse_schematic_file(sch_file)["symbols"]
    if len(symbols) < 2:
        return []

    max_w = 0.0
    max_h = 0.0
    old_pos: dict[str, tuple[float, float]] = {}
    for symbol in symbols:
        ref = str(symbol.get("reference", ""))
        if not ref:
            continue
        body, _pins = _symbol_body_and_pins(symbol)
        max_w = max(max_w, body.width)
        max_h = max(max_h, body.height)
        old_pos[ref] = (float(symbol.get("x", 0.0) or 0.0), float(symbol.get("y", 0.0) or 0.0))

    # Cell adds clearance plus room for the Reference/Value text band below a part.
    def _grid_ceil(value: float) -> float:
        return math.ceil(value / SCHEMATIC_GRID_MM) * SCHEMATIC_GRID_MM

    cell_w = max(AUTO_LAYOUT_COLUMN_SPACING_MM, _grid_ceil(max_w + 5.08))
    cell_h = max(AUTO_LAYOUT_ROW_SPACING_MM, _grid_ceil(max_h + 7.62))
    cols = max(1, math.ceil(math.sqrt(len(old_pos))))
    paper = select_paper_for_capacity(
        math.ceil(len(old_pos) / cols) + 1, cell_w=cell_w, cell_h=cell_h
    )
    max_cols = min(cols, _sheet_usable_cols(paper, cell_w))

    occupied: set[tuple[int, int]] = set()
    new_pos: dict[str, tuple[float, float]] = {}
    for ref in sorted(old_pos):
        new_pos[ref] = _next_free_cell(
            occupied, cell_w=cell_w, cell_h=cell_h, max_cols=max_cols, paper=paper
        )

    moved: list[str] = []

    def mutator(content: str) -> str:
        return _respace_symbol_positions(content, old_pos, new_pos, moved)

    if not new_pos:
        return []
    _transactional_write_to_schematic_file(sch_file, mutator)
    return moved


def _update_symbol_property_text_fallback(reference: str, field: str, value: str) -> str:
    """Update a symbol property in the active schematic."""
    payload = UpdatePropertiesInput(reference=reference, field=field, value=value)

    updated_count = 0

    def mutator(current: str) -> str:
        nonlocal updated_count
        matches = _find_placed_symbol_blocks(current, payload.reference)
        if not matches:
            raise ValueError(f"Reference '{payload.reference}' was not found in the schematic.")
        updated_count = len(matches)

        updated = current
        for block, start, end, parsed in reversed(matches):
            new_block = _update_symbol_property_block(block, parsed, payload.field, payload.value)
            updated = updated[:start] + new_block + updated[end:]
        return updated

    target = _resolve_symbol_schematic_file(payload.reference)
    if target == _get_schematic_file().resolve():
        _transactional_write_to_schematic(mutator)
    else:
        _transactional_write_to_schematic_file(target, mutator)
    return f"Updated {payload.reference}.{payload.field} on {updated_count} instance(s)."


def update_symbol_property(reference: str, field: str, value: str) -> str:
    """Update a symbol property through the active backend adapter."""
    return get_schematic_backend().update_symbol_property(reference, field, value)


def _set_native_dnp_flag(block: str, native_value: str, reference: str) -> str:
    dnp_pattern = re.compile(r"(\n\s*\(dnp\s+)(yes|no)(\)?)")
    if dnp_pattern.search(block):
        return dnp_pattern.sub(
            lambda match: f"{match.group(1)}{native_value}{match.group(3)}",
            block,
            count=1,
        )

    insert_match = re.search(r"\n\s*\(on_board\s+(?:yes|no)\)", block)
    if insert_match is not None:
        return (
            block[: insert_match.end()]
            + f"\n\t\t(dnp {native_value})"
            + block[insert_match.end() :]
        )

    insert_point = block.rfind("\t\t(instances")
    if insert_point == -1:
        insert_point = block.rfind("\n\t)")
    if insert_point == -1:
        raise ValueError(f"Could not update native DNP on '{reference}' in the schematic.")
    return block[:insert_point] + f"\t\t(dnp {native_value})\n" + block[insert_point:]


def _set_symbol_dnp_text_fallback(
    reference: str,
    enabled: bool,
    reason: str | None = None,
) -> str:
    """Set KiCad's native placed-symbol DNP flag in the active schematic.

    When ``reason`` is provided it is recorded in the ``DNP Reason`` property so
    later reads (``sch_get_population_status``) and variant BOMs can surface why
    a part is unpopulated.
    """
    native_value = "yes" if enabled else "no"
    updated_count = 0

    def mutator(current: str) -> str:
        nonlocal updated_count
        matches = _find_placed_symbol_blocks(current, reference)
        if not matches:
            raise ValueError(f"Reference '{reference}' was not found in the schematic.")
        updated_count = len(matches)
        updated = current
        for block, start, end, parsed in reversed(matches):
            new_block = _set_native_dnp_flag(block, native_value, reference)
            if reason is not None:
                new_block = _update_symbol_property_block(
                    new_block, parsed, DNP_REASON_PROPERTY, reason
                )
            updated = updated[:start] + new_block + updated[end:]
        return updated

    target = _resolve_symbol_schematic_file(reference)
    if target == _get_schematic_file().resolve():
        _transactional_write_to_schematic(mutator)
    else:
        _transactional_write_to_schematic_file(target, mutator)
    state = "DNP" if enabled else "Populate"
    return f"Set {reference} native population state to {state} on {updated_count} instance(s)."


def set_symbol_dnp(reference: str, enabled: bool, reason: str | None = None) -> str:
    """Set KiCad's native DNP flag on a placed schematic symbol."""
    return _set_symbol_dnp_text_fallback(reference, enabled, reason)


def set_native_variant_dnp(reference: str, variant: str, dnp: bool) -> str:
    """Write one named native DNP variant override on a single saved instance."""
    from .native_variant_authoring import set_native_dnp_override
    from .native_variant_sync import native_dnp_target, reject_sheet_variant_overrides
    from .schematic_transfer import (
        _capture_erc_sheet_revisions,
        _hierarchy_sync_evidence,
        _verify_erc_sheet_revisions,
    )

    root = (_hierarchy_root_file() or _get_schematic_file()).resolve()
    revisions = _capture_erc_sheet_revisions(root)
    for revision in revisions:
        reject_sheet_variant_overrides(revision.content.decode("utf-8"))
    evidence = _hierarchy_sync_evidence(revisions)
    target = (
        native_dnp_target(revisions, evidence.components, reference)
        if evidence is not None
        else root
    )
    project_name = root.stem

    def mutator(current: str) -> str:
        _verify_erc_sheet_revisions(revisions)
        return set_native_dnp_override(
            current, project_name=project_name, reference=reference, variant=variant, dnp=dnp
        )

    _transactional_write_to_schematic_file(target, mutator, normalize_wires=False)
    state = "DNP" if dnp else "populated"
    return f"Set {reference} native variant '{variant}' override to {state} in {target.name}."


def _find_all_placed_symbol_blocks(
    content: str,
) -> list[tuple[str, int, int, dict[str, Any]]]:
    """Return every placed ``(symbol ...)`` block with its parsed metadata."""
    matches: list[tuple[str, int, int, dict[str, Any]]] = []
    cursor = 0
    while cursor < len(content):
        if content.startswith(_SEXPR_SYMBOL_OPEN, cursor):
            block, length = _extract_block(content, cursor)
            if block:
                parsed = _parse_symbol_block(block)
                if parsed is not None:
                    matches.append((block, cursor, cursor + length, parsed))
                cursor += length
                continue
        cursor += 1
    return matches


def _sheet_name_matches(path: Path, sheet: str | None) -> bool:
    """True when ``sheet`` is unset or names this schematic file."""
    if sheet is None or not sheet.strip():
        return True
    requested = sheet.strip().casefold()
    return requested in {path.name.casefold(), path.stem.casefold(), str(path).casefold()}


def _population_record_from_symbol(
    *,
    sch_file: Path,
    block: str,
    parsed: dict[str, Any],
) -> dict[str, Any]:
    """Build a population-status record for one placed symbol."""
    properties = _symbol_property_values(block)
    dnp = _symbol_bool_flag(block, "dnp", default=bool(parsed.get("dnp", False)))
    in_bom = _symbol_bool_flag(block, "in_bom", default=bool(parsed.get("in_bom", True)))
    return {
        "reference": str(parsed.get("reference", "")),
        "value": str(parsed.get("value", "")),
        "footprint": str(parsed.get("footprint", "")),
        "sheet": sch_file.stem,
        "sheet_file": str(sch_file),
        "populated": not dnp,
        "dnp": dnp,
        "in_bom": in_bom,
        "reason": properties.get(DNP_REASON_PROPERTY, ""),
    }


def native_population_flags(sch_file: Path) -> dict[str, dict[str, bool]]:
    """Return ``{reference: {"dnp": ..., "in_bom": ...}}`` for one schematic file.

    Reads the native ``(dnp ...)`` / ``(in_bom ...)`` toggles straight from the
    file so callers get the authoritative state even when the active backend
    does not model the DNP flag.
    """
    flags: dict[str, dict[str, bool]] = {}
    try:
        content = sch_file.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return flags
    for block, _start, _end, parsed in _find_all_placed_symbol_blocks(content):
        reference = str(parsed.get("reference", ""))
        if not reference or reference.startswith("#"):
            continue
        flags[reference] = {
            "dnp": _symbol_bool_flag(block, "dnp", default=False),
            "in_bom": _symbol_bool_flag(block, "in_bom", default=True),
        }
    return flags


def _population_records(
    reference: str | None = None,
    sheet: str | None = None,
) -> list[dict[str, Any]]:
    """Collect native Populate/DNP records across the project's schematics."""
    target_ref = reference.strip() if reference else ""
    records: list[dict[str, Any]] = []
    for sch_file in project_schematic_files():
        if not _sheet_name_matches(sch_file, sheet):
            continue
        try:
            content = sch_file.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        matches = (
            _find_placed_symbol_blocks(content, target_ref)
            if target_ref
            else _find_all_placed_symbol_blocks(content)
        )
        for block, _start, _end, parsed in matches:
            reference_name = str(parsed.get("reference", ""))
            if reference_name.startswith("#"):
                # Skip power/hidden pseudo-symbols (e.g. #PWR, #FLG).
                continue
            records.append(
                _population_record_from_symbol(sch_file=sch_file, block=block, parsed=parsed)
            )
    return records


def _parse_wire_block(block: str) -> dict[str, Any] | None:
    pts_match = re.search(
        (r"\(pts\s+\(xy\s+([-\d.]+)\s+([-\d.]+)\)\s+\(xy\s+([-\d.]+)\s+([-\d.]+)\)\s*\)"),
        block,
    )
    if pts_match is None:
        return None
    parsed: dict[str, Any] = {
        "x1": float(pts_match.group(1)),
        "y1": float(pts_match.group(2)),
        "x2": float(pts_match.group(3)),
        "y2": float(pts_match.group(4)),
    }
    uuid_match = re.search(r'\(uuid\s+"([^"]+)"\)', block)
    if uuid_match is not None:
        parsed["uuid"] = uuid_match.group(1)
    return parsed


def _wire_id_matches(actual_id: str, requested_id: str) -> bool:
    normalized_actual = actual_id.casefold()
    normalized_requested = requested_id.casefold()
    return (
        normalized_actual == normalized_requested
        or normalized_actual.startswith(normalized_requested)
        or normalized_requested.startswith(normalized_actual)
    )


def _shift_symbol_block(block: str, dx_mm: float, dy_mm: float) -> str:
    at_pattern = re.compile(
        rf"(\(at\s+)({_FLOAT_PATTERN})\s+({_FLOAT_PATTERN})(\s+{_FLOAT_PATTERN}\))"
    )

    def repl(match: re.Match[str]) -> str:
        shifted_x = float(match.group(2)) + dx_mm
        shifted_y = float(match.group(3)) + dy_mm
        return f"{match.group(1)}{_fmt_mm(shifted_x)} {_fmt_mm(shifted_y)}{match.group(4)}"

    return at_pattern.sub(repl, block)


def _saved_pin_records(block: str) -> list[dict[str, Any]] | None:
    """Read every immediate electrical pin; do not accept a partial parse."""
    records: list[dict[str, Any]] = []
    for kind, child in iter_root_children(block):
        if kind != "pin":
            continue
        parsed = _extract_pin_records(child)
        if len(parsed) != 1:
            return None
        records.extend(parsed)
    return records


def _saved_symbol_pin_groups(
    definition: str, unit_number: int
) -> tuple[list[dict[str, Any]], dict[int, list[dict[str, Any]]]] | None:
    # Embedded symbol names are library-qualified but drawing-unit names
    # need not be. Resolve unit/body suffixes rather than a name prefix.
    common = _saved_pin_records(definition)
    if common is None or _find_symbol_extends(definition) is not None:
        return None
    bodies: dict[int, list[dict[str, Any]]] = {}
    for name, child in _extract_child_symbol_blocks(definition):
        unit_body = re.search(r"_(\d+)_(\d+)$", name)
        if unit_body is None:
            return None
        unit, body = (int(unit_body[1]), int(unit_body[2]))
        if unit not in (0, unit_number):
            continue
        records = _saved_pin_records(child)
        if records is None:
            return None
        if body == 0:
            common.extend(records)
        else:
            bodies.setdefault(body, []).extend(records)
    return common, bodies


def _saved_symbol_pin_points(
    block: str, placed: dict[str, Any], definition: str, *, deleting: bool
) -> set[tuple[float, float]] | None:
    groups = _saved_symbol_pin_groups(definition, placed["unit"])
    if groups is None:
        return None
    common, bodies = groups
    placement_nodes = dict(iter_root_children(block))
    if not re.fullmatch(r"\(at\s+[-\d.]+\s+[-\d.]+\s+[-\d.]+\)", placement_nodes.get("at", "")):
        return None
    if placed["rotation"] not in (0, 90, 180, 270):
        return None
    mirror_node = placement_nodes.get("mirror", "")
    mirror_match = re.fullmatch(r"\(mirror\s+([xy])\)", mirror_node)
    if mirror_node and mirror_match is None:
        return None
    mirror = mirror_match[1] if mirror_match else ""
    # A target with alternative body geometry is only prunable when all
    # alternatives agree on every physical pin. For surviving symbols the
    # union protects every possible connection point.
    variants = [
        {
            (
                pin["number"],
                _place_pin(
                    pin["x"], pin["y"], placed["x"], placed["y"], placed["rotation"], mirror
                ),
            )
            for pin in common + records
        }
        for records in (list(bodies.values()) or [[]])
    ]
    if not all(variants):
        return None
    if deleting and any(variant != variants[0] for variant in variants[1:]):
        return None
    return {point for variant in variants for _, point in variant}


_WIRE_PRUNING_INERT_NODES = frozenset(
    {
        "version",
        "generator",
        "generator_version",
        "uuid",
        "paper",
        "title_block",
        "lib_symbols",
        "sheet_instances",
        "symbol_instances",
        "embedded_fonts",
        "embedded_files",
        "text",
        "text_box",
        "polyline",
        "arc",
        "circle",
        "rectangle",
        "image",
    }
)


def _wire_pruning_anchor(kind: str, block: str) -> tuple[float, float] | None:
    if kind in {"label", "global_label", "hierarchical_label"}:
        label = _parse_label_block(block)
        return _coord_pair_key(label["x"], label["y"]) if label is not None else None
    at = re.search(r"\(at\s+([-\d.]+)\s+([-\d.]+)\)", block)
    return _coord_pair_key(float(at[1]), float(at[2])) if at else None


def _add_saved_symbol_wire_anchors(
    block: str,
    definitions: dict[str, str],
    reference: str,
    deleted: set[tuple[float, float]],
    protected: set[tuple[float, float]],
) -> bool:
    placed = _parse_symbol_block(block)
    if placed is None or placed["lib_id"] not in definitions:
        return False
    deleting = placed["reference"] == reference
    points = _saved_symbol_pin_points(
        block, placed, definitions[placed["lib_id"]], deleting=deleting
    )
    if points is None:
        return False
    (deleted if deleting else protected).update(points)
    return True


def _symbol_wire_anchors(
    content: str, reference: str
) -> tuple[set[tuple[float, float]], set[tuple[float, float]]] | None:
    """Collect conservative anchors from saved geometry, not live library drift.

    Unsupported bus/sheet geometry, missing symbol definitions or unparsed
    electrical elements disable automatic wire pruning. Symbol deletion
    itself can still proceed without deleting a possibly shared wire.
    """
    blocks = list(iter_root_children(content))
    libraries = next((block for kind, block in blocks if kind == "lib_symbols"), "")
    definitions = _library_symbol_blocks(libraries)
    deleted: set[tuple[float, float]] = set()
    protected: set[tuple[float, float]] = set()
    for kind, block in blocks:
        if kind in _WIRE_PRUNING_INERT_NODES:
            continue
        if kind == "symbol":
            if not _add_saved_symbol_wire_anchors(
                block, definitions, reference, deleted, protected
            ):
                return None
        elif kind in {"label", "global_label", "hierarchical_label", "junction", "no_connect"}:
            point = _wire_pruning_anchor(kind, block)
            if point is None:
                return None
            protected.add(point)
        elif kind != "wire" or _parse_wire_block(block) is None:
            return None
    return deleted, protected


def _reload_schematic_via_ipc() -> str:
    try:
        from kipy.proto.common.commands import editor_commands_pb2
        from kipy.proto.common.types.base_types_pb2 import DocumentType
    except Exception as exc:
        logger.debug("schematic_reload_import_unavailable", error=str(exc))
        return "The schematic was updated. Reload it manually in KiCad if needed."

    try:
        kicad = get_kicad()
    except KiCadConnectionError:
        return "The schematic was updated. KiCad is not connected, so reload it manually."

    try:
        documents = kicad.get_open_documents(DocumentType.DOCTYPE_SCHEMATIC)
        if not documents:
            return "The schematic was updated. No open KiCad schematic was found to reload."
        command = editor_commands_pb2.RevertDocument()
        command.document.CopyFrom(documents[0])
        kicad._client.send(command, type(None).__mro__[0])
        return (
            "The schematic was updated and a best-effort KiCad GUI reload request was sent. "
            "Schematic disk reload in the open GUI document is not confirmed."
        )
    except Exception as exc:
        logger.debug("schematic_reload_failed", error=str(exc))
        return "The schematic was updated. Reload it manually in KiCad if needed."


def _reload_schematic() -> str:
    """Reload the schematic through the active backend adapter."""
    return get_schematic_backend().reload_schematic()


def _template_yaml_loader_factory() -> Callable[[TextIO], Any]:
    """Return PyYAML's safe loader without importing it during server startup."""
    import yaml

    return yaml.safe_load


def _parse_semantic_ir(schematic_file: Path) -> CircuitLike:
    """Parse semantic IR lazily to avoid the existing compatibility import cycle."""
    from ..ir import parse_schematic_to_ir

    return cast(CircuitLike, parse_schematic_to_ir(schematic_file, load_pin_metadata=True))


def _lint_semantic_ir(circuit: CircuitLike) -> Iterable[FindingLike]:
    """Run semantic IR lint lazily to avoid importing IR during server startup."""
    from ..ir import IRCircuit, lint_circuit

    return cast(Iterable[FindingLike], lint_circuit(cast(IRCircuit, circuit)))


def _prepare_circuit_compilation_inputs(
    *,
    symbols: list[dict[str, Any]] | None = None,
    wires: list[dict[str, Any]] | None = None,
    labels: list[dict[str, Any]] | None = None,
    power_symbols: list[dict[str, Any]] | None = None,
    nets: list[dict[str, Any]] | None = None,
    snap_to_grid: bool = True,
    auto_layout: bool = False,
    unsafe_routed_wires: bool = False,
    paper: str = "A4",
    max_paper: str = "A3",
) -> PreparedCircuitInputs:
    prepared = _prepare_build_circuit_inputs(
        symbols=symbols,
        wires=wires,
        labels=labels,
        power_symbols=power_symbols,
        nets=nets,
        snap_to_grid=snap_to_grid,
        auto_layout=auto_layout,
        unsafe_routed_wires=unsafe_routed_wires,
        paper=paper,
        max_paper=max_paper,
    )
    return PreparedCircuitInputs(
        symbols=prepared[0],
        powers=prepared[1],
        labels=prepared[2],
        wires=prepared[3],
        nets=prepared[4],
        generated_wires=prepared[5],
        unresolved_nets=prepared[6],
        resolution_stats=prepared[7],
        chosen_paper=prepared[8],
    )


def _write_compiled_schematic(content: str, path: Path, allow_node_loss: bool) -> None:
    transactional_write(
        lambda _current: content,
        path,
        allow_node_loss=allow_node_loss,
    )


def _count_schematic_nodes(content: str) -> tuple[int, int]:
    """Return ``(symbol_count, label_count)`` for placed nodes in ``content``.

    Only top-level placed ``(symbol ...)`` instances are counted (library symbol
    definitions inside ``(lib_symbols ...)`` are ignored), alongside every
    ``label`` / ``global_label`` / ``hierarchical_label``.
    """
    symbol_count = len(_find_all_placed_symbol_blocks(content))
    label_count = len(re.findall(r"\((?:label|global_label|hierarchical_label)\b", content))
    return symbol_count, label_count


def _snapshot_sheet_before_replace(sch_file: Path) -> tuple[int, int, Path | None]:
    """Count existing nodes and back up ``sch_file`` before a destructive rebuild.

    Returns ``(symbol_count, label_count, backup_path)``. When the sheet is absent
    or empty (no placed symbols or labels) no backup is written and ``backup_path``
    is ``None``, so callers never claim a spurious backup for empty sheets.
    """
    resolved_file = sch_file.resolve()
    if not resolved_file.is_file():
        return 0, 0, None
    content = resolved_file.read_text(encoding="utf-8")
    symbol_count, label_count = _count_schematic_nodes(content)
    if symbol_count == 0 and label_count == 0:
        return symbol_count, label_count, None
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    nonce = time.time_ns()
    parent_dir = resolved_file.parent.resolve()
    backup_path = (parent_dir / f"{resolved_file.name}.{timestamp}.{nonce}.bak").resolve()
    if parent_dir not in backup_path.parents and backup_path.parent != parent_dir:
        raise ValueError(f"Unsafe backup path: {backup_path}")
    backup_path.write_text(content, encoding="utf-8")
    return symbol_count, label_count, backup_path


def _active_project_name() -> str:
    config = get_config()
    return config.project_file.stem if config.project_file is not None else "KiCadMCP"


def _load_layout_schematic(path: Path) -> SchematicLike:
    return cast(SchematicLike, _load_kicad_schematic(path))


def _load_layout_design_intent() -> FunctionalDesignIntentLike:
    from .project import load_design_intent

    return load_design_intent()


def _connectivity_module_boundaries(content: str) -> list[BoundingBoxLike]:
    return cast(list[BoundingBoxLike], _get_module_boundaries(content))


def _connectivity_symbol_bboxes(content: str) -> list[BoundingBoxLike]:
    return cast(list[BoundingBoxLike], _get_symbol_bboxes(content))


def _connectivity_foreign_wire_segments(
    content: str,
    anchors: list[tuple[float, float]],
) -> list[tuple[float, float, float, float]]:
    return _foreign_wire_segments(content, anchors)


def _connectivity_net_crossings(
    segments: list[tuple[float, float, float, float]],
    occupied: list[tuple[float, float, float, float]],
) -> int:
    return _net_crossings(segments, occupied)


def _connectivity_route_avoiding_obstacles(
    start: tuple[float, float],
    end: tuple[float, float],
    obstacles: list[BoundingBoxLike],
    snap_to_grid: bool,
    occupied: list[tuple[float, float, float, float]] | None = None,
    start_normal: tuple[float, float] | None = None,
    end_normal: tuple[float, float] | None = None,
    boundaries: list[BoundingBoxLike] | None = None,
) -> tuple[list[tuple[float, float, float, float]], str | None]:
    return _route_avoiding_obstacles(
        start,
        end,
        cast(list[BBox], obstacles),
        snap_to_grid,
        occupied,
        start_normal,
        end_normal,
        cast(list[BBox], boundaries) if boundaries else None,
    )


def _connectivity_target_detail(target: SchematicTargetLike) -> str:
    return _format_target_detail(cast(_SchematicTarget, target))


def _connectivity_transactional_write(
    mutator: Callable[[str], str],
    path: Path | None,
) -> str:
    return transactional_write(mutator, path)


def _register_inspection_and_analysis(
    mcp: FastMCP,
    *,
    native_power_erc: Callable[[], tuple[list[str] | None, str | None]] | None = None,
) -> None:
    """Register schematic inspection, compilation, rendering, and topology tools."""
    inspection_service = SchematicInspectionService(
        parse_schematic=parse_schematic_file,
        with_diagnostics=_with_schematic_diagnostics,
        population_records=_population_records,
        symbol_available_units=get_symbol_available_units,
        pin_positions_lookup=get_pin_positions,
        native_power_erc=native_power_erc,
    )
    schematic_inspection.register(
        mcp,
        schematic_inspection.SchematicInspectionDependencies(
            resolve_target=_resolve_schematic_target,
            active_schematic_file=_get_schematic_file,
            service=inspection_service,
        ),
    )

    layout_inspection_service = SchematicLayoutInspectionService(
        active_schematic_file=_get_schematic_file,
        parse_schematic=parse_schematic_file,
        with_diagnostics=_with_schematic_diagnostics,
        symbol_bbox_bounds=_symbol_bbox_bounds,
        estimate_occupied_cells=_estimate_occupied_cells,
        keepout_occupied_cells=_keepout_occupied_cells,
        next_free_cell=_next_free_cell,
    )
    schematic_layout_inspection.register(
        mcp,
        schematic_layout_inspection.SchematicLayoutInspectionDependencies(
            service=layout_inspection_service,
        ),
    )

    document_settings_service = SchematicDocumentSettingsService(
        active_schematic_file=_get_schematic_file,
        resolve_target=_resolve_schematic_target,
        parse_schematic=parse_schematic_file,
        apply_title_block_updates=_apply_title_block_updates,
        transactional_write=transactional_write,
        reload_schematic=_reload_schematic,
        format_target_detail=_format_target_detail,
        read_sheet_paper=_read_sheet_paper,
        sheet_usable_cols=_sheet_usable_cols,
        sheet_usable_rows=_sheet_usable_rows,
        paper_sizes_mm=PAPER_SIZES_MM,
        layout_origin_x_mm=AUTO_LAYOUT_ORIGIN_X_MM,
        sheet_margin_mm=_SHEET_MARGIN_MM,
        symbol_half_width_mm=_SYMBOL_HALF_W_MM,
        symbol_half_height_mm=_SYMBOL_HALF_H_MM,
    )
    schematic_document_settings.register(
        mcp,
        schematic_document_settings.SchematicDocumentSettingsDependencies(
            service=document_settings_service,
        ),
    )

    template_catalog_service = SchematicTemplateCatalogService(
        templates_dir=Path(__file__).parent.parent / "templates" / "subcircuits",
        yaml_loader_factory=_template_yaml_loader_factory,
    )
    schematic_template_catalog.register(
        mcp,
        schematic_template_catalog.SchematicTemplateCatalogDependencies(
            service=template_catalog_service,
        ),
    )

    template_instantiation_service = SchematicTemplateInstantiationService(
        templates_dir=Path(__file__).parent.parent / "templates" / "subcircuits",
        yaml_loader_factory=_template_yaml_loader_factory,
    )
    schematic_template_instantiation.register(
        mcp,
        schematic_template_instantiation.SchematicTemplateInstantiationDependencies(
            service=template_instantiation_service,
        ),
    )

    semantic_ir_service = SchematicSemanticIRService(
        active_schematic_file=_get_schematic_file,
        parse_circuit=_parse_semantic_ir,
        lint_circuit=_lint_semantic_ir,
        with_diagnostics=_with_schematic_diagnostics,
        warn_parse_failure=lambda exc: logger.warning(
            "sch_get_circuit_ir parse failed", error=str(exc)
        ),
    )
    schematic_semantic_ir.register(
        mcp,
        schematic_semantic_ir.SchematicSemanticIRDependencies(
            service=semantic_ir_service,
        ),
    )

    circuit_compilation_service = SchematicCircuitCompilationService(
        active_schematic_file=lambda: _get_schematic_file(),
        project_name=_active_project_name,
        snapshot_before_replace=_snapshot_sheet_before_replace,
        read_sheet_paper=lambda path: _read_sheet_paper(path),
        read_sheet_paper_declaration=lambda path: _read_sheet_paper_declaration(path),
        prepare_inputs=_prepare_circuit_compilation_inputs,
        render_report=lambda **kwargs: _render_net_compilation_report(**kwargs),
        paper_sizes=PAPER_SIZES_MM,
        new_uuid=lambda: new_uuid(),
        load_lib_symbol=lambda library, symbol_name: load_lib_symbol(library, symbol_name),
        snap_point=lambda x, y, enabled: _snap_point(x, y, enabled),
        place_symbol_block=lambda **kwargs: place_symbol_block(**kwargs),
        wire_block=lambda x1, y1, x2, y2: wire_block(x1, y1, x2, y2),
        snap_line=lambda x1, y1, x2, y2, enabled: _snap_line(x1, y1, x2, y2, enabled),
        label_block=lambda name, x, y, rotation, **kwargs: label_block(
            name, x, y, rotation, **kwargs
        ),
        normalize_connectivity=lambda content: _normalize_schematic_wire_connectivity(content),
        validate_schematic_text=lambda content: _validate_schematic_text(content),
        transactional_write=_write_compiled_schematic,
        place_visible_fields=_repair_compiled_field_intrusions,
        upgrade_schematic=lambda path: upgrade_generated_file(
            path, "sch", _run_cli, allowed_root=get_config().workspace
        ),
        reload_schematic=lambda: _reload_schematic(),
        warn_unresolved=lambda payload: logger.warning(
            "schematic_netlist_routing_incomplete",
            **payload,
        ),
        instance_path_for=_symbol_instance_path,
        used_references=_used_project_references,
    )
    schematic_circuit_compilation.register(
        mcp,
        schematic_circuit_compilation.SchematicCircuitCompilationDependencies(
            service=circuit_compilation_service,
        ),
    )

    rendering_service = SchematicRenderingService(
        resolve_target=lambda sheet, sheet_file: _resolve_schematic_target(
            sheet=sheet,
            sheet_file=sheet_file,
        ),
        parse_schematic=lambda path: parse_schematic_file(path),
        has_renderable_content=lambda data: _schematic_has_renderable_content(data),
        safe_output_path=lambda raw_name, default_name: _safe_render_output_path(
            raw_name,
            default_name=default_name,
        ),
        render_png_artifact=lambda schematic_file, output_path, dpi, crop, title: (
            _render_schematic_png_artifact(
                schematic_file,
                output_path,
                dpi=dpi,
                crop_to_content=crop,
                include_title_block=title,
            )
        ),
        load_visual_diff=lambda path: _load_schematic_visual_diff(path),
        render_png_visual_diff=lambda before, after, output: _render_png_visual_diff(
            before,
            after,
            output,
        ),
        preview_files=lambda root, include_children: _schematic_live_preview_files(
            root,
            include_children,
        ),
        preview_signature=lambda paths: _schematic_live_preview_signature(paths),
        preview_state_filename=lambda path, include_children: (
            _schematic_live_preview_state_filename(path, include_children)
        ),
        preview_state_read=lambda filename: _schematic_live_preview_state_read(filename),
        preview_state_write=lambda filename, state: _schematic_live_preview_state_write(
            filename,
            state,
        ),
        preview_changed_files=lambda before, after: _schematic_live_preview_changed_files(
            before,
            after,
        ),
        preview_render_path=lambda target_path, watched_files, changed_files: (
            _schematic_live_preview_render_path(
                target_path=target_path,
                watched_files=watched_files,
                changed_files=changed_files,
            )
        ),
        preview_payload=lambda **kwargs: _schematic_live_preview_payload(**kwargs),
        reload_schematic=lambda: _reload_schematic(),
        now_ns=lambda: time.time_ns(),
    )
    schematic_rendering.register(
        mcp,
        schematic_rendering.SchematicRenderingDependencies(
            service=rendering_service,
        ),
    )

    topology_service = SchematicTopologyService(
        load_schematic=_load_kicad_schematic,
        with_diagnostics=_with_schematic_diagnostics,
        build_connectivity_groups=_build_connectivity_groups,
        iter_child_sheet_paths=_iter_child_sheet_paths,
        parse_schematic=parse_schematic_file,
        warn=logger.warning,
        read_text=lambda path: path.read_text(encoding="utf-8"),
    )
    schematic_topology.register(
        mcp,
        schematic_topology.SchematicTopologyDependencies(
            active_schematic_file=_get_schematic_file,
            service=topology_service,
        ),
    )


def _register_authoring(mcp: FastMCP) -> None:
    """Register schematic mutation and authoring tools."""
    symbol_mutation_service = SchematicSymbolMutationService(
        update_symbol_property=update_symbol_property,
        set_symbol_dnp=set_symbol_dnp,
        reload_schematic=_reload_schematic,
        snap_point=_snap_point,
        snap_notice=_snap_notice,
        transactional_write=transactional_write,
        find_placed_symbol_block=_find_placed_symbol_block,
        shift_symbol_block=_shift_symbol_block,
        transactional_write_for_reference=_transactional_write_for_symbol,
    )
    schematic_symbol_mutation.register(
        mcp,
        schematic_symbol_mutation.SchematicSymbolMutationDependencies(
            service=symbol_mutation_service,
        ),
    )

    destructive_edit_service = SchematicDestructiveEditService(
        active_schematic_file=_get_schematic_file,
        read_schematic_text=lambda path: path.read_text(encoding="utf-8", errors="ignore"),
        extract_wires=_extract_wires,
        wire_id_matches=_wire_id_matches,
        wire_signature=_wire_signature,
        extract_block=_extract_block,
        parse_wire_block=_parse_wire_block,
        format_mm=_fmt_mm,
        transactional_write=transactional_write,
        reload_schematic=_reload_schematic,
        find_placed_symbol_blocks=_find_placed_symbol_blocks,
        symbol_wire_anchors=_symbol_wire_anchors,
        parse_symbol_block=_parse_symbol_block,
        coordinate_key=_coord_pair_key,
        parse_label_block=_parse_label_block,
        parse_no_connect_block=_parse_no_connect_block,
        snap_point=_snap_point,
        snap_notice=_snap_notice,
        normalize_label_justify=_normalize_label_justify,
        set_label_justify=_set_label_justify,
        transactional_write_for_reference=_transactional_write_for_symbol,
    )
    schematic_destructive_edit.register(
        mcp,
        schematic_destructive_edit.SchematicDestructiveEditDependencies(
            service=destructive_edit_service,
        ),
    )

    basic_authoring_service = SchematicBasicAuthoringService(
        resolve_target=_resolve_schematic_target,
        parse_schematic=parse_schematic_file,
        project_name=_project_name,
        load_lib_symbol=load_lib_symbol,
        suggest_symbol_names=suggest_symbol_names,
        symbol_available_units=get_symbol_available_units,
        format_available_units=_format_available_units,
        snap_point=_snap_point,
        snap_line=_snap_line,
        snap_notice=_snap_notice,
        point_near_existing=_point_near_existing,
        validate_footprint=_validate_footprint,
        place_symbol_block=place_symbol_block,
        wire_block=wire_block,
        bus_entry_block=bus_entry_block,
        no_connect_block=no_connect_block,
        label_block=label_block,
        append_before_sheet_instances=_append_before_sheet_instances,
        transactional_write=transactional_write,
        reload_schematic=_reload_schematic,
        new_uuid=new_uuid,
        format_mm=_fmt_mm,
        instance_path_for=_symbol_instance_path,
        used_references=_used_project_references,
    )
    schematic_basic_authoring.register(
        mcp,
        schematic_basic_authoring.SchematicBasicAuthoringDependencies(
            service=basic_authoring_service,
        ),
    )

    back_annotation_service = SchematicBackAnnotationService(
        project_file=lambda: get_config().project_file,
        symbol_by_reference=_symbol_by_reference,
        split_lib_id=_split_lib_id,
        pin_alias_positions=get_pin_alias_positions,
        symbol_library_file=_symbol_library_file,
        collect_symbol_blocks=_collect_symbol_blocks,
        available_units_from_blocks=_available_units_from_blocks,
        load_state=_load_schematic_state,
        save_state=_save_schematic_state,
    )
    schematic_back_annotation.register(
        mcp,
        schematic_back_annotation.SchematicBackAnnotationDependencies(
            service=back_annotation_service,
        ),
    )

    hierarchy_authoring_service = SchematicHierarchyAuthoringService(
        active_schematic_file=_get_schematic_file,
        resolve_target=_resolve_schematic_target,
        resolve_create_schematic=_resolve_create_schematic,
        load_schematic=_load_hierarchy_schematic,
        snap_point=_snap_point,
        snap_notice=_snap_notice,
        project_name=_project_name,
        default_sheet_size=(DEFAULT_SHEET_WIDTH_MM, DEFAULT_SHEET_HEIGHT_MM),
        label_block=label_block,
        append_before_sheet_instances=_append_before_sheet_instances,
        transactional_write=transactional_write,
        reload_schematic=_reload_schematic,
        warn=logger.warning,
        read_text=lambda path: path.read_text(encoding="utf-8"),
        grid_mm=lambda: SCHEMATIC_GRID_MM,
        new_uuid=new_uuid,
        wire_block=wire_block,
        parse_wire_endpoints=_wire_endpoints,
    )
    schematic_hierarchy_authoring.register(
        mcp,
        schematic_hierarchy_authoring.SchematicHierarchyAuthoringDependencies(
            service=hierarchy_authoring_service,
        ),
    )

    connectivity_authoring_service = SchematicConnectivityAuthoringService(
        resolve_target=lambda sheet, sheet_file: _resolve_schematic_target(
            sheet=sheet,
            sheet_file=sheet_file,
        ),
        parse_schematic=parse_schematic_file,
        project_name=_project_name,
        new_uuid=new_uuid,
        get_pin_positions=get_pin_positions,
        get_pin_alias_positions=get_pin_alias_positions,
        pin_label_stub_direction=_pin_label_stub_direction,
        is_origin_pin_power_symbol=_is_origin_pin_power_symbol,
        is_power_net=_is_power_net,
        load_lib_symbol=load_lib_symbol,
        wire_block=wire_block,
        power_symbol_rotation_from_vector=_power_symbol_rotation_from_vector,
        place_symbol_block=place_symbol_block,
        terminal_rotation_from_vector=_terminal_rotation_from_vector,
        label_block=label_block,
        append_before_sheet_instances=_append_before_sheet_instances,
        transactional_write=_connectivity_transactional_write,
        reload_schematic=_reload_schematic,
        format_target_detail=_connectivity_target_detail,
        active_schematic_file=_get_schematic_file,
        split_lib_id=_split_lib_id,
        get_symbol_bboxes=_connectivity_symbol_bboxes,
        get_module_boundaries=_connectivity_module_boundaries,
        foreign_wire_segments=_connectivity_foreign_wire_segments,
        count_net_crossings=_connectivity_net_crossings,
        get_pin_outward_normals=get_pin_outward_normals,
        route_avoiding_obstacles=_connectivity_route_avoiding_obstacles,
        run_auto_add_missing_junctions=run_auto_add_missing_junctions,
        snap_tolerance_mm=SNAP_TOLERANCE_MM,
        instance_path_for=_symbol_instance_path,
        used_references=_used_project_references,
    )
    schematic_connectivity_authoring.register(
        mcp,
        schematic_connectivity_authoring.SchematicConnectivityAuthoringDependencies(
            service=connectivity_authoring_service,
        ),
    )

    lifecycle_authoring_service = SchematicLifecycleAuthoringService(
        snap_point=_snap_point,
        snap_notice=_snap_notice,
        next_reference=_next_reference,
        place_symbol_block=place_symbol_block,
        append_before_sheet_instances=_append_before_sheet_instances,
        transactional_write=transactional_write,
        reload_schematic=_reload_schematic,
        active_schematic_file=_get_schematic_file,
        parse_schematic=parse_schematic_file,
        sort_symbols_for_annotation=_sort_symbols_for_annotation,
        instance_path_for=_symbol_instance_path,
        project_name=_project_name,
        project_schematic_files=_hierarchy_annotation_files,
        write_project_annotation=_commit_project_annotation,
    )
    schematic_lifecycle_authoring.register(
        mcp,
        schematic_lifecycle_authoring.SchematicLifecycleAuthoringDependencies(
            service=lifecycle_authoring_service,
        ),
    )

    layout_automation_service = SchematicLayoutAutomationService(
        active_schematic_file=_get_schematic_file,
        load_schematic=_load_layout_schematic,
        parse_schematic=parse_schematic_file,
        with_diagnostics=_with_schematic_diagnostics,
        estimate_occupied_cells=_estimate_occupied_cells,
        next_free_cell=_next_free_cell,
        snap_point=_snap_point,
        reload_schematic=_reload_schematic,
        build_autoplace_fields_mutator=_build_autoplace_fields_mutator,
        transactional_write_to_schematic_file=_transactional_write_fields,
        run_visual_qa=_run_visual_qa,
        read_sheet_paper=_read_sheet_paper,
        paper_ladder=_PAPER_LADDER,
        resize_sheet_apply=_resize_sheet_apply,
        schematic_has_connections=_schematic_has_connections,
        respace_symbols_apply=_respace_symbols_apply,
        autoplace_fields_apply=_autoplace_fields_apply,
        load_design_intent=_load_layout_design_intent,
        normalize_anchor_refs=_normalize_anchor_refs,
        sheet_usable_cols=_sheet_usable_cols,
        sheet_usable_rows=_sheet_usable_rows,
        paper_sizes_mm=PAPER_SIZES_MM,
        classify_symbol=_classify_symbol,
        functional_zone_origin=_functional_zone_origin,
        functional_zones=tuple(_FUNCTIONAL_ZONES),
        zone_max_cols=_ZONE_MAX_COLS,
        auto_layout_origin_x_mm=AUTO_LAYOUT_ORIGIN_X_MM,
        auto_layout_origin_y_mm=AUTO_LAYOUT_ORIGIN_Y_MM,
        auto_layout_column_spacing_mm=AUTO_LAYOUT_COLUMN_SPACING_MM,
        auto_layout_row_spacing_mm=AUTO_LAYOUT_ROW_SPACING_MM,
        warn=logger.warning,
    )
    schematic_layout_automation.register(
        mcp,
        schematic_layout_automation.SchematicLayoutAutomationDependencies(
            service=layout_automation_service,
        ),
    )


def register(
    mcp: FastMCP,
    *,
    native_power_erc: Callable[[], tuple[list[str] | None, str | None]] | None = None,
) -> None:
    """Register schematic tools."""
    _register_inspection_and_analysis(mcp, native_power_erc=native_power_erc)
    _register_authoring(mcp)
