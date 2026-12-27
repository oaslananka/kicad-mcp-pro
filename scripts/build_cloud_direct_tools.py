"""Generate independently reviewable Cloud MCP pilot tools from the local registry.

No tool is remotely authorized by generation: the private owner Connector
enforces project, client, local tool availability and signed write consent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import runpy
import sys
from pathlib import Path
from textwrap import indent

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "integrations/common/capability-catalog.json"
# What a person or an AI model reads about each tool and parameter. The local
# server's own texts also name tools and options that Cloud does not offer.
TEXTS = ROOT / "scripts/cloud_direct_tool_texts.json"
OUTPUT = ROOT / "apps/cloud/src/cloud-direct-tool-contracts.generated.ts"
PREVIEW_TEXTS = ROOT / "scripts/cloud_preview_tool_texts.json"
PREVIEW_OUTPUT = ROOT / "apps/cloud/src/cloud-preview-tool-contracts.generated.ts"
EXTRA_TEXTS = ROOT / "scripts/cloud_extra_tool_texts.json"
EXTRA_OUTPUT = ROOT / "apps/cloud/src/cloud-extra-tool-contracts.generated.ts"

# New local tools remain private until an explicit review adds them here, with
# the title agent settings and directory reviewers show.
READ_TOOLS = {
    "kicad_get_version": "Show server and KiCad versions",
    "kicad_get_project_info": "Show project information",
    "project_get_next_action": "Suggest the next design step",
    "project_quality_gate": "Check project quality",
    "validate_design": "Run all design checks",
    "run_drc": "Run board design rule check",
    "run_erc": "Run schematic electrical check",
    "sch_get_symbols": "List schematic symbols",
    "sch_get_wires": "List schematic wires",
    "sch_get_labels": "List schematic labels",
    "sch_get_net_names": "List schematic net names",
    "sch_list_sheets": "List schematic sheets",
    "sch_get_pin_positions": "Show symbol pin positions",
    "sch_trace_net": "Trace a schematic net",
    "sch_get_connectivity_graph": "Show schematic connections",
    "sch_get_bounding_boxes": "Show schematic item areas",
    "sch_visual_qa": "Check schematic readability",
    "pcb_get_board_summary": "Summarize the board",
    "pcb_get_footprints": "List board footprints",
    "pcb_get_nets": "List board nets",
    "pcb_get_tracks": "List board tracks",
    "pcb_get_vias": "List board vias",
    "pcb_get_layers": "List board layers",
    "pcb_get_stackup": "Show the board stackup",
    "pcb_get_design_rules": "Show board design rules",
    "lib_search_symbols": "Search symbol libraries",
    "lib_search_footprints": "Search footprint libraries",
    "lib_get_symbol_info": "Show symbol details",
    "lib_get_footprint_info": "Show footprint details",
}
# Every remote write is listed: each was reviewed for what it can touch.
WRITE_TOOLS = {
    "sch_add_symbol": "Add a schematic symbol",
    "sch_modify_property": "Change a symbol property",
    "sch_move_symbol": "Move a schematic symbol",
    "sch_delete_symbol": "Delete a schematic symbol",
    "sch_add_wire": "Add a schematic wire",
    "sch_delete_wire": "Delete a schematic wire",
    "sch_add_label": "Add a net label",
    "sch_delete_label": "Delete a net label",
    "sch_add_power_symbol": "Add a power symbol",
    "sch_add_no_connect": "Mark a pin as not connected",
    "sch_annotate": "Number the symbol references",
    "sch_set_title_block_info": "Edit the schematic title block",
    "lib_assign_footprint": "Assign a footprint to a symbol",
    "pcb_sync_from_schematic": "Update the board from the schematic",
    "pcb_save": "Save the board",
}
# Offered only where the operator turns the preview on. They stay in their own
# file so that the published list, and its revision, cannot change with them.
PREVIEW_READ_TOOLS = {
    "get_courtyard_violations": "Find overlapping footprints",
    "get_unconnected_nets": "List unrouted connections",
    "pcb_get_pads": "List board pads",
    "pcb_get_zones": "List board copper zones",
    "pcb_placement_quality_report": "Rate the component placement",
    "route_plan_between_pads": "Preview a route between two pads",
    "route_plan_coupled_differential_pair": "Preview a coupled differential pair",
    "route_plan_one_through_via": "Preview a route with one via",
    "route_plan_straight_differential_pair": "Preview a straight differential pair",
    "sch_check_power_flags": "Check schematic power flags",
    "sch_find_free_placement": "Find free space on the schematic",
    "validate_footprints_vs_schematic": "Compare the board with the schematic",
}
PREVIEW_WRITE_TOOLS = {
    "pcb_add_copper_file": "Add tracks and vias to the closed board",
    "pcb_add_copper_zone": "Add a copper zone",
    "pcb_add_fiducial_marks": "Add fiducial marks",
    "pcb_add_mounting_holes": "Add mounting holes",
    "pcb_add_teardrops": "Add teardrops to pads",
    "pcb_add_text": "Add text to the board",
    "pcb_add_track": "Add a board track",
    "pcb_add_tracks_bulk": "Add several board tracks",
    "pcb_add_via": "Add a via",
    "pcb_align_footprints": "Align footprints in a row or column",
    "pcb_apply_edit_group": "Apply several board edits as one step",
    "pcb_auto_place_by_schematic": "Place footprints like the schematic",
    "pcb_delete_items": "Delete board items",
    "pcb_group_by_function": "Place footprints in groups",
    "pcb_move_footprint": "Move a footprint",
    "pcb_place_decoupling_caps": "Place decoupling capacitors",
    "pcb_place_footprints_file": "Place footprints at exact positions",
    "pcb_refill_zones": "Refill all copper zones",
    "pcb_set_board_outline": "Draw the board outline",
    "pcb_set_board_outline_file": "Set the outline of the closed board",
    "pcb_set_footprint_layer": "Move a footprint to the other side",
    "pcb_set_keepout_zone": "Add a keep-out area",
    "pcb_set_stackup": "Set the board stackup",
    "route_apply_candidate": "Route between two pads",
    "route_apply_coupled_differential_pair_candidate": "Route a coupled differential pair",
    "route_apply_one_through_via_candidate": "Route with one via",
    "route_apply_straight_differential_pair_candidate": "Route a straight differential pair",
    "sch_add_bus": "Add a schematic bus",
    "sch_add_bus_wire_entry": "Add a bus entry",
    "sch_add_global_label": "Add a global label",
    "sch_add_hierarchical_label": "Add a hierarchical label",
    "sch_add_labels": "Add several net labels",
    "sch_add_missing_junctions": "Add missing wire junctions",
    "sch_add_sheet_pin": "Add a pin to a sheet",
    "sch_autoplace_fields": "Tidy symbol text positions",
    "sch_build_circuit": "Replace the schematic with a new circuit",
    "sch_create_sheet": "Add a child sheet",
    "sch_delete_no_connect": "Delete a no-connect mark",
    "sch_move_label": "Move a net label",
    "sch_route_wire_between_pins": "Wire two symbol pins",
    "sch_set_dnp": "Mark a symbol as not fitted",
    "sch_update_properties": "Set a symbol field",
}
TITLES = {**READ_TOOLS, **WRITE_TOOLS, **PREVIEW_READ_TOOLS, **PREVIEW_WRITE_TOOLS}
PILOT_NAMES = (*READ_TOOLS, *WRITE_TOOLS)
PREVIEW_NAMES = (*PREVIEW_READ_TOOLS, *PREVIEW_WRITE_TOOLS)
_EXTRA = runpy.run_path(str(ROOT / "scripts/cloud_extra_tools.py"))
EXTRA_READ_NAMES = tuple(n for names in _EXTRA["EXTRA_READ_TOOLS"].values() for n in names)
EXTRA_WRITE_NAMES = tuple(n for names in _EXTRA["EXTRA_WRITE_TOOLS"].values() for n in names)
REVIEWED_WRITES = frozenset(WRITE_TOOLS)
# Reads whose maturity is not yet "stable".
REVIEWED_EXPERIMENTAL_READS = frozenset({"pcb_get_tracks"})
REVIEWED_PREVIEW_WRITES = frozenset(PREVIEW_WRITE_TOOLS)
REVIEWED_PREVIEW_UNSTABLE_READS = frozenset(
    {
        "pcb_get_zones",
        "route_plan_between_pads",
        "route_plan_coupled_differential_pair",
        "route_plan_one_through_via",
        "route_plan_straight_differential_pair",
    }
)
PROJECT_ID_SCHEMA = {
    "type": "string",
    "format": "uuid",
    "description": "Granted Cloud project UUID; optional when exactly one is accessible",
}
DENIED_PARTS = ("manufactur", "mfg_", "jobset_", "signoff", "release_gate")
DENIED_NAMES = {
    "kicad_set_project",
    "kicad_create_new_project",
    "kicad_init",
    "project_set_project",
    "project_open",
}


def _is_reviewable_pilot_tool(
    name: str, item: dict[str, object], capability: dict[str, object], schema: dict[str, object]
) -> bool:
    tier = capability.get("tier")
    maturity = capability.get("maturity")
    reviewed = (
        REVIEWED_WRITES | REVIEWED_PREVIEW_WRITES
        if tier == "write"
        else REVIEWED_EXPERIMENTAL_READS | REVIEWED_PREVIEW_UNSTABLE_READS
    )
    if (
        tier not in {"read", "write"}
        or maturity not in {"stable", "beta", "experimental"}
        or ((tier == "write" or maturity != "stable") and name not in reviewed)
        or item.get("remoteCallable") is not False
        or name in DENIED_NAMES
        or name.startswith(("vcs_restore_", "project_import_", "pcb_import_"))
        or any(part in name for part in DENIED_PARTS)
    ):
        return False
    if (
        capability.get("human_gate_required") is not False
        or capability.get("requires_human_confirmation") is not False
    ):
        return False
    if tier == "read" and (
        capability.get("writes_files") is not False
        or capability.get("writes_kicad_gui_state") is not False
    ):
        return False
    properties = schema.get("properties", {})
    return (
        schema.get("type") == "object"
        and isinstance(properties, dict)
        and "project_id" not in properties
    )


def _index_catalog_tools(catalog: dict[str, object]) -> dict[str, dict[str, object]]:
    raw = catalog.get("tools")
    if not isinstance(raw, list):
        raise ValueError("Local capability catalog must contain a tools array")
    indexed = {item["name"]: item for item in raw if isinstance(item, dict) and "name" in item}
    if len(indexed) != len(raw):
        raise ValueError("Duplicate or malformed local tool records")
    return indexed


def _published_schema(
    name: str, schema: dict[str, object], text: dict[str, object], shared: dict[str, str]
) -> dict[str, object]:
    """Describe every parameter, and leave out those that cannot work over Cloud."""
    omitted = set(text.get("omit", []))
    required = text.get("required", schema.get("required", []))
    own = text.get("parameters", {})
    properties = {}
    for key, value in schema.get("properties", {}).items():
        if key in omitted:
            continue
        described = own.get(key) or shared.get(key)
        if not described:
            raise ValueError(f"Parameter has no reviewed text: {name}.{key}")
        properties[key] = {**value, "description": described}
        if key in required:
            properties[key].pop("default", None)
    if omitted & set(schema.get("required", [])):
        raise ValueError(f"A required parameter cannot be left out: {name}")
    published = {**schema, "properties": properties}
    return {**published, "required": required} if required else published


def _build_pilot_tool(
    name: str, indexed: dict[str, dict[str, object]], texts: dict[str, dict]
) -> dict[str, object]:
    item = indexed.get(name)
    if item is None:
        raise ValueError(f"Selected pilot tool is missing: {name}")
    capability = item.get("capability")
    schema = item.get("inputSchema")
    if not isinstance(capability, dict) or not isinstance(schema, dict):
        raise ValueError(f"Invalid registered tool contract: {name}")
    if not _is_reviewable_pilot_tool(name, item, capability, schema):
        raise ValueError(f"Tool requires a separate security review: {name}")

    text = texts["tools"].get(name)
    if text is None:
        raise ValueError(f"Tool has no reviewed text: {name}")
    return _contract(
        name,
        title=TITLES[name],
        text=text,
        shared=texts["shared_parameters"],
        capability=capability,
        schema=schema,
        is_read=capability["tier"] == "read",
    )


def _contract(
    name: str,
    *,
    title: str,
    text: dict[str, object],
    shared: dict[str, str],
    capability: dict[str, object],
    schema: dict[str, object],
    is_read: bool,
    asks_online: bool = False,
) -> dict[str, object]:
    return {
        "name": name,
        "title": title,
        "description": text["description"],
        "accessMode": "readonly" if is_read else "write",
        "maturity": capability["maturity"],
        "inputSchema": _published_schema(name, schema, text, shared),
        "annotations": {
            "title": title,
            "readOnlyHint": is_read,
            "destructiveHint": not is_read,
            "idempotentHint": is_read,
            "openWorldHint": asks_online,
        },
        "securitySchemes": [
            {
                "type": "oauth2",
                "scopes": ["projects:read"] if is_read else ["projects:read", "projects:write"],
            }
        ],
    }


def build(catalog: dict[str, object]) -> list[dict[str, object]]:
    indexed = _index_catalog_tools(catalog)
    texts = json.loads(TEXTS.read_text(encoding="utf-8"))
    tools = (_build_pilot_tool(name, indexed, texts) for name in PILOT_NAMES)
    return sorted(tools, key=lambda entry: entry["name"])


def build_preview(catalog: dict[str, object]) -> list[dict[str, object]]:
    indexed = _index_catalog_tools(catalog)
    texts = json.loads(PREVIEW_TEXTS.read_text(encoding="utf-8"))
    published = json.loads(TEXTS.read_text(encoding="utf-8"))
    texts["shared_parameters"] = {**published["shared_parameters"], **texts["shared_parameters"]}
    if set(texts["tools"]) != set(PREVIEW_NAMES):
        raise ValueError("Preview texts must match the reviewed preview tools")
    return [_build_pilot_tool(name, indexed, texts) for name in sorted(PREVIEW_NAMES)]


def _build_extra_tool(
    name: str, indexed: dict[str, dict[str, object]], texts: dict[str, dict]
) -> dict[str, object]:
    item = indexed.get(name)
    if item is None:
        raise ValueError(f"Selected extra tool is missing: {name}")
    capability = item.get("capability")
    schema = item.get("inputSchema")
    if not isinstance(capability, dict) or not isinstance(schema, dict):
        raise ValueError(f"Invalid registered tool contract: {name}")
    is_read = name in EXTRA_READ_NAMES
    # Exports are reads to the local server, but they leave a file in the project.
    tiers = {"read"} if is_read else {"read", "write", "export"}
    properties = schema.get("properties")
    if (
        capability.get("tier") not in tiers
        or item.get("remoteCallable") is not False
        or name in DENIED_NAMES
        or any(part in name for part in DENIED_PARTS)
        or capability.get("human_gate_required") is not False
        or capability.get("requires_human_confirmation") is not False
        or (is_read and capability.get("writes_files") is not False)
        or (is_read and capability.get("writes_kicad_gui_state") is not False)
        or schema.get("type") != "object"
        or not isinstance(properties, dict)
        or "project_id" in properties
    ):
        raise ValueError(f"Tool requires a separate security review: {name}")
    text = texts["tools"][name]
    tool = _contract(
        name,
        title=text["title"],
        text=text,
        shared=texts["shared_parameters"],
        capability=capability,
        schema=schema,
        is_read=is_read,
        asks_online=capability.get("runtime") == "network" or name in _EXTRA["ALSO_ASKS_ONLINE"],
    )
    if {"output_path", "output_file", "output_name"} & set(tool["inputSchema"]["properties"]):
        raise ValueError(f"A remote caller cannot choose the output file: {name}")
    return tool


def build_extra(catalog: dict[str, object]) -> list[dict[str, object]]:
    indexed = _index_catalog_tools(catalog)
    texts = json.loads(EXTRA_TEXTS.read_text(encoding="utf-8"))
    published = json.loads(TEXTS.read_text(encoding="utf-8"))
    texts["shared_parameters"] = {**published["shared_parameters"], **texts["shared_parameters"]}
    names = (*EXTRA_READ_NAMES, *EXTRA_WRITE_NAMES)
    if len({*names, *PILOT_NAMES, *PREVIEW_NAMES}) != len(names) + len(TITLES):
        raise ValueError("A tool may be in one reviewed list only")
    if set(texts["tools"]) != set(names):
        raise ValueError("Extra texts must match the reviewed extra tools")
    return [_build_extra_tool(name, indexed, texts) for name in sorted(names)]


def _render_tools(tools: list[dict[str, object]]) -> tuple[str, str]:
    """Share the exact validation-report properties without changing the JSON contract."""
    reports = [tool for tool in tools if tool["name"] in {"run_erc", "run_drc"}]
    schemas = [tool["inputSchema"] for tool in reports]
    properties = [schema.get("properties") for schema in schemas if isinstance(schema, dict)]
    if len(properties) != 2 or not properties[0] or properties[0] != properties[1]:
        return "", json.dumps(tools, ensure_ascii=False, indent=2, sort_keys=True)

    shared = json.dumps(properties[0], ensure_ascii=False, indent=2, sort_keys=True)
    declaration = f"const VALIDATION_REPORT_PROPERTIES = {shared} as const;\n"
    blocks = []
    for tool in tools:
        block = json.dumps(tool, ensure_ascii=False, indent=2, sort_keys=True)
        if tool in reports:
            # At this nesting level the JSON encoder indents properties by four spaces.
            literal = '"properties": ' + shared.replace("\n", "\n    ")
            if block.count(literal) != 1:
                raise ValueError("Validation report schema rendering is ambiguous")
            block = block.replace(literal, '"properties": VALIDATION_REPORT_PROPERTIES', 1)
        blocks.append(indent(block, "  "))
    return declaration, "[\n" + ",\n".join(blocks) + "\n]"


def render(
    tools: list[dict[str, object]],
    project_id_schema: dict[str, str] | None = None,
) -> str:
    project_schema = project_id_schema or PROJECT_ID_SCHEMA
    contract = {"projectIdSchema": project_schema, "tools": tools}
    encoded = json.dumps(contract, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    revision = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    project_schema_source = json.dumps(project_schema, ensure_ascii=False, indent=2, sort_keys=True)
    shared_declaration, readable = _render_tools(tools)
    return (
        "// Generated by scripts/build_cloud_direct_tools.py; do not hand-edit.\n"
        "// Reviewed pilot metadata only; execution needs signed local authorization.\n"
        f"export const CLOUD_PROJECT_ID_SCHEMA = {project_schema_source} as const;\n"
        f'export const CLOUD_DIRECT_TOOL_REVISION = "{revision}";\n'
        f"{shared_declaration}"
        f"export const CLOUD_DIRECT_TOOLS = {readable} as const;\n"
    )


def _render_switched(tools: list[dict[str, object]], *, switch: str, constant: str) -> str:
    encoded = json.dumps(tools, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    revision = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    readable = json.dumps(tools, ensure_ascii=False, indent=2, sort_keys=True)
    return (
        "// Generated by scripts/build_cloud_direct_tools.py; do not hand-edit.\n"
        f"// Offered only with {switch}; never part of the published list.\n"
        f'export const {constant}_REVISION = "{revision}";\n'
        f"export const {constant}S = {readable} as const;\n"
    )


def render_preview(tools: list[dict[str, object]]) -> str:
    return _render_switched(tools, switch="CLOUD_MCP_PREVIEW_TOOLS", constant="CLOUD_PREVIEW_TOOL")


def render_extra(tools: list[dict[str, object]]) -> str:
    return _render_switched(tools, switch="CLOUD_MCP_EXTRA_TOOLS", constant="CLOUD_EXTRA_TOOL")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    catalog = json.loads(LOCAL.read_text(encoding="utf-8"))
    outputs = {
        OUTPUT: render(build(catalog)),
        PREVIEW_OUTPUT: render_preview(build_preview(catalog)),
        EXTRA_OUTPUT: render_extra(build_extra(catalog)),
    }
    if args.check:
        for path, generated in outputs.items():
            if not path.exists() or path.read_text(encoding="utf-8") != generated:
                print(
                    f"Cloud direct tool contract drift: regenerate {path.name}",
                    file=sys.stderr,
                )
                return 1
        print("Cloud direct tool contract OK")
        return 0
    for path, generated in outputs.items():
        path.write_text(generated, encoding="utf-8", newline="\n")
    print("Generated independent Cloud MCP pilot tool metadata")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
