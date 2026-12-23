"""Symbol and footprint library tools."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from mcp.server.mcpserver import MCPServer as FastMCP

from ..config import get_config
from ..errors import UnsafePathError
from ..file_formats import upgrade_generated_file
from ..library.catalog import (
    LibraryCatalogService,
    get_symbol_index,
    read_symbol_file,
    rebuild_symbol_index,
    symbol_library_dir,
)
from ..library.component_contract import LibraryComponentContractService
from ..library.footprint_engineering import LibraryFootprintEngineeringService
from ..library.local_authoring import LibraryLocalAuthoringService
from ..library.sourcing import LibrarySourcingService
from ..library_resolution import (
    footprint_file as _footprint_file,
)
from ..library_resolution import (
    footprint_library_dirs as _footprint_library_dirs,
)
from ..path_safety import resolve_child_sheet
from ..schematic.sheet_pins import (
    SheetBlock,
    parse_sheet_blocks,
    parse_skipped_sheet_blocks,
    schematic_uuid,
)
from ..utils.component_search import (
    ComponentRecord,
    ComponentSearchClient,
    DigiKeyClient,
    JLCSearchClient,
    MouserClient,
    NexarClient,
    format_price,
    normalize_lcsc_code,
)
from ..utils.library_tables import parse_lib_table as _shared_parse_lib_table
from ..utils.library_tables import resolve_kicad_env
from ..utils.sexpr import _extract_block
from . import (
    library_catalog,
    library_component_contract,
    library_datasheet,
    library_footprint_engineering,
    library_local_authoring,
    library_sourcing,
)
from .export_support import _run_cli
from .schematic import get_schematic_backend, project_schematic_files, update_symbol_property

# Compatibility alias retained for downstream/tests that historically imported it here.
_parse_lib_table = _shared_parse_lib_table


def _footprint_library_dir() -> Path:
    cfg = get_config()
    if cfg.footprint_library_dir is None or not cfg.footprint_library_dir.exists():
        raise FileNotFoundError("No KiCad footprint library directory is configured.")
    return cfg.footprint_library_dir


def _resolve_kicad_env(uri: str, project_dir: Path | None) -> str:
    """Compatibility wrapper around shared KiCad environment substitution."""
    return resolve_kicad_env(uri, project_dir)


def _component_search_client(source: str) -> ComponentSearchClient:
    normalized = source.strip().casefold()
    if normalized == "jlcsearch":
        return JLCSearchClient()
    if normalized == "nexar":
        return NexarClient()
    if normalized == "digikey":
        return DigiKeyClient()
    if normalized == "mouser":
        return MouserClient()
    raise ValueError("Unknown component source. Use 'jlcsearch', 'nexar', 'digikey', or 'mouser'.")


_PASSIVE_PACKAGES = {"0201", "0402", "0603", "0805", "1206", "1210", "2512"}


@dataclass(frozen=True)
class PassiveParametricQuery:
    kind: str
    value: str
    variants: tuple[str, ...]
    package: str | None = None
    tolerance: str | None = None
    voltage: str | None = None

    def catalog_keyword(self, original_keyword: str) -> str:
        parts = [self.value, self.kind]
        if self.package:
            parts.append(self.package)
        if self.tolerance:
            parts.append(self.tolerance)
        if self.voltage:
            parts.append(self.voltage)
        keyword = " ".join(part for part in parts if part).strip()
        return keyword or original_keyword


def _compact_component_text(item: ComponentRecord) -> str:
    return (
        " ".join(
            part for part in (item.lcsc_code, item.mpn, item.description, item.package) if part
        )
        .casefold()
        .replace("µ", "u")
        .replace("ω", "ohm")
    )


def _resistor_value_variants(normalized: str) -> set[str]:
    variants = {normalized}
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(r|k|m|ohm)?", normalized)
    if not match:
        return variants
    number = float(match.group(1))
    suffix = match.group(2) or "ohm"
    multiplier = {"r": 1.0, "ohm": 1.0, "k": 1_000.0, "m": 1_000_000.0}[suffix]
    ohms = number * multiplier
    if suffix == "k":
        variants.add(f"{number:g}k")
        variants.add(f"{number:g}kohm")
    elif suffix == "m":
        variants.add(f"{number:g}m")
        variants.add(f"{number:g}mohm")
    else:
        variants.add(f"{number:g}r")
        variants.add(f"{number:g}ohm")
    variants.add(f"{ohms:g}")
    variants.add(f"{ohms:g}ohm")
    return variants


def _capacitor_value_variants(normalized: str) -> set[str]:
    variants = {normalized}
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([pnuµm])?f", normalized)
    if not match:
        return variants
    number = float(match.group(1))
    suffix = (match.group(2) or "").replace("µ", "u")
    variants.add(f"{number:g}{suffix}f")
    if suffix == "n":
        variants.add(f"{number / 1000:g}uf")
    elif suffix == "u":
        variants.add(f"{number * 1000:g}nf")
    return variants


def _passive_value_variants(value: str, kind: str) -> tuple[str, ...]:
    normalized = value.strip().casefold().replace(" ", "").replace("µ", "u").replace("ω", "ohm")
    if kind == "resistor":
        variants = _resistor_value_variants(normalized)
    else:
        variants = _capacitor_value_variants(normalized)
    return tuple(sorted(variants, key=len, reverse=True))


def _match_voltage_token(text: str, start: int, end: int, decimal: re.Pattern[str]) -> str | None:
    fraction = decimal.match(text, end)
    if fraction is not None:
        end = fraction.end()
    cursor = end
    while cursor < len(text) and text[cursor].isspace():
        cursor += 1
    if cursor >= len(text) or text[cursor] != "v":
        return None
    if cursor + 1 < len(text) and (text[cursor + 1].isalnum() or text[cursor + 1] == "_"):
        return None
    return text[start : cursor + 1].replace(" ", "")


def _find_passive_voltage(text: str) -> str | None:
    """Read a numeric voltage token without regex suffix backtracking."""
    decimal = re.compile(r"\.\d++")
    for number in re.finditer(r"\d+", text):
        start, end = number.span()
        if start and (text[start - 1].isalnum() or text[start - 1] == "_"):
            continue
        token = _match_voltage_token(text, start, end, decimal)
        if token is not None:
            return token
    return None


def _parse_passive_parametric_query(
    keyword: str, package: str = ""
) -> PassiveParametricQuery | None:
    text = keyword.casefold().replace("µ", "u").replace("ω", "ohm")
    explicit_package = package.strip() or ""
    package_match = re.search(r"\b(0201|0402|0603|0805|1206|1210|2512)\b", text)
    parsed_package = explicit_package or (package_match.group(1) if package_match else "")

    tolerance_match = re.search(r"(?<!\w)(0\.1%|0\.5%|1%|2%|5%|10%)(?!\w)", text)
    voltage_value = _find_passive_voltage(text)

    resistor_match = re.search(
        r"\b(\d+(?:\.\d+)?\s*(?:r|k|m|ohm|kohm|mohm|Ω|kΩ|mΩ))\b",
        text,
    )
    capacitor_match = re.search(r"\b(\d+(?:\.\d+)?\s*(?:pf|nf|uf|µf|mf))\b", text)

    kind = ""
    value = ""
    if "resistor" in text or "resistance" in text or resistor_match:
        kind = "resistor"
        value = resistor_match.group(1) if resistor_match else ""
    if ("capacitor" in text or "capacitance" in text or capacitor_match) and capacitor_match:
        kind = "capacitor"
        value = capacitor_match.group(1)
    if not kind or not value:
        return None

    normalized_value = value.replace(" ", "").replace("Ω", "ohm").replace("µ", "u")
    return PassiveParametricQuery(
        kind=kind,
        value=normalized_value,
        variants=_passive_value_variants(normalized_value, kind),
        package=parsed_package or None,
        tolerance=tolerance_match.group(1) if tolerance_match else None,
        voltage=voltage_value,
    )


def _score_passive_candidate(
    item: ComponentRecord,
    query: PassiveParametricQuery,
) -> tuple[tuple[int, float, int, str], list[str]]:
    text = _compact_component_text(item)
    points = 0
    reasons: list[str] = []
    if any(variant in text for variant in query.variants):
        points += 80
        reasons.append(f"value≈{query.value}")
    if query.package and query.package.casefold() in item.package.casefold():
        points += 30
        reasons.append(f"package={query.package}")
    if query.tolerance and query.tolerance.casefold() in text:
        points += 10
        reasons.append(f"tolerance={query.tolerance}")
    if query.voltage and query.voltage.casefold() in text:
        points += 10
        reasons.append(f"voltage={query.voltage}")
    if item.is_basic:
        points += 3
        reasons.append("basic")
    if item.is_preferred:
        points += 2
        reasons.append("preferred")
    key = (
        -points,
        item.price if item.price is not None else float("inf"),
        -item.stock,
        item.mpn,
    )
    return key, reasons or ["catalog fallback"]


def _rank_passive_parametric_results(
    results: list[ComponentRecord],
    query: PassiveParametricQuery | None,
) -> tuple[list[ComponentRecord], dict[str, list[str]]]:
    if query is None:
        return results, {}

    evidence: dict[str, list[str]] = {}

    def score(item: ComponentRecord) -> tuple[int, float, int, str]:
        key, reasons = _score_passive_candidate(item, query)
        evidence[item.lcsc_code or item.mpn] = reasons
        return key

    return sorted(results, key=score), evidence


def _format_passive_parametric_lines(
    heading: str,
    results: list[ComponentRecord],
    evidence: dict[str, list[str]],
    *,
    max_items: int | None = None,
) -> str:
    text = _format_component_lines(heading, results, max_items=max_items)
    if not results or not evidence:
        return text
    lines = text.splitlines()
    annotated: list[str] = []
    for line in lines:
        if line.startswith("- "):
            code = line.split(" | ", 1)[0][2:]
            reasons = evidence.get(code)
            if reasons:
                line = f"{line} | match: {', '.join(reasons)}"
        annotated.append(line)
    return "\n".join(annotated)


def _sort_component_results(
    results: list[ComponentRecord],
    *,
    sort_by: str,
) -> list[ComponentRecord]:
    if sort_by == "stock":
        return sorted(results, key=lambda item: (-item.stock, item.price or float("inf"), item.mpn))
    if sort_by == "mpn":
        return sorted(results, key=lambda item: (item.mpn.casefold(), item.price or float("inf")))
    return sorted(
        results,
        key=lambda item: (
            item.price is None,
            item.price if item.price is not None else float("inf"),
            -item.stock,
            item.mpn.casefold(),
        ),
    )


def _format_component_lines(
    heading: str,
    results: list[ComponentRecord],
    *,
    max_items: int | None = None,
) -> str:
    if not results:
        return f"{heading}\nNo live component matches were found."
    limit = max_items or get_config().max_items_per_response
    lines = [heading]
    for item in results[:limit]:
        stock = f"{item.stock:,}"
        price = format_price(item.price, item.currency)
        basic = "basic" if item.is_basic else "extended"
        preferred = " preferred" if item.is_preferred else ""
        description = f" - {item.description}" if item.description else ""
        sourcing = ""
        if item.lifecycle:
            sourcing += f" | lifecycle {item.lifecycle}"
        if item.rohs:
            sourcing += f" | RoHS {item.rohs}"
        lines.append(
            f"- {item.lcsc_code} | {item.mpn} | {item.package or '(no package)'} | "
            f"stock {stock} | {price} | {basic}{preferred}{sourcing}{description}"
        )
    if len(results) > limit:
        lines.append(f"... and {len(results) - limit} more matches")
    return "\n".join(lines)


def _active_schematic_file() -> Path:
    cfg = get_config()
    if cfg.sch_file is None or not cfg.sch_file.exists():
        raise FileNotFoundError(
            "No schematic file is configured. Call kicad_set_project() before requesting BOM data."
        )
    return cfg.sch_file


def _symbol_property(block: str, name: str) -> str:
    match = re.search(
        rf'\(property\s+"{re.escape(name)}"\s+"((?:\\.|[^"\\])*)"',
        block,
    )
    if match is None:
        return ""
    return match.group(1).replace("\\n", "\n").replace('\\"', '"').replace("\\\\", "\\")


_PROJECT_BLOCK_PREFIX = "(project "


def _project_path_references(project: str, valid_paths: set[str] | None) -> list[str]:
    """Read references only from valid instance paths within one project block."""
    refs: list[str] = []
    cursor = 0
    while (path_start := project.find("(path ", cursor)) >= 0:
        path_block, path_length = _extract_block(project, path_start)
        cursor = path_start + max(path_length, 1)
        path_match = re.match(r'\(path\s+"([^"]+)"', path_block)
        ref_match = re.search(r'\(reference\s+"([^"]+)"', path_block)
        if (
            path_match is not None
            and ref_match is not None
            and (valid_paths is None or path_match.group(1) in valid_paths)
            and ref_match.group(1) not in refs
        ):
            refs.append(ref_match.group(1))
    return refs


def _project_instance_references(
    project: str,
    project_name: str,
    valid_paths: set[str] | None,
    accepted_projects: set[str] | None,
) -> list[str]:
    """Read references from one project block belonging to this project."""
    match = re.match(r'\(project\s+"([^"]*)"', project)
    if match is None:
        return []
    project_label = match.group(1)
    if (
        project_label
        and project_label != project_name
        and project_label not in (accepted_projects or set())
    ):
        return []
    return _project_path_references(project, valid_paths)


def _symbol_instance_references(
    block: str,
    fallback_reference: str,
    *,
    project_name: str | None = None,
    valid_paths: set[str] | None = None,
    accepted_projects: set[str] | None = None,
) -> list[str]:
    """Only expand instance references belonging to this project and sheet hierarchy."""
    instance_start = block.find("(instances")
    if instance_start < 0:
        return [fallback_reference]
    instances, _ = _extract_block(block, instance_start)
    if not instances or project_name is None or _PROJECT_BLOCK_PREFIX not in instances:
        references = re.findall(r'\(reference\s+"([^"]+)"', instances or block)
        return references or [fallback_reference]

    refs: list[str] = []
    cursor = 0
    while (project_start := instances.find(_PROJECT_BLOCK_PREFIX, cursor)) >= 0:
        project, length = _extract_block(instances, project_start)
        cursor = project_start + max(length, 1)
        for reference in _project_instance_references(
            project, project_name, valid_paths, accepted_projects
        ):
            if reference not in refs:
                refs.append(reference)
    return refs


def _resolve_populate_property(block: str, existing_populate: str = "") -> str:
    """Determine the populate status for a symbol block."""
    populate_value = _symbol_property(block, "Populate")
    if populate_value:
        return populate_value
    native_dnp = re.search(r"\(dnp\s+yes\)", block) is not None
    dnp = _symbol_property(block, "DNP") or _symbol_property(block, "Do Not Populate")
    if native_dnp or dnp.lower() in {"1", "true", "yes", "y", "dnp"}:
        return "DNP"
    exclude_from_bom = _symbol_property(block, "Exclude from BOM")
    if exclude_from_bom.lower() in {"1", "true", "yes", "y"}:
        return "DNP"
    return existing_populate or "Populate"


def _update_component_row_properties(
    row: dict[str, str],
    block: str,
    lcsc_code: str,
    mpn: str,
    manufacturer: str,
) -> None:
    if lcsc_code:
        row["lcsc"] = normalize_lcsc_code(lcsc_code)
    if mpn:
        row["mpn"] = mpn
    if manufacturer:
        row["manufacturer"] = manufacturer
    row["populate"] = _resolve_populate_property(block, row.get("populate", ""))


def _apply_symbol_block(
    block: str,
    rows_by_reference: dict[str, dict[str, str]],
    *,
    project_name: str | None = None,
    valid_paths: set[str] | None = None,
    accepted_projects: set[str] | None = None,
    power_lib_ids: set[str] | None = None,
) -> None:
    """Build rows for one placed symbol block from its own properties and instances."""
    if '(lib_id "' not in block:
        return
    reference = _symbol_property(block, "Reference")
    if not reference or reference.startswith("#"):
        return
    lib_id_match = re.search(r'\(lib_id\s+"([^"]*)"', block)
    lib_id = lib_id_match.group(1) if lib_id_match is not None else ""
    if (
        lib_id.startswith("power:")
        or (power_lib_ids is not None and lib_id in power_lib_ids)
        or re.search(r"\(in_bom\s+no\)", block)
    ):
        return

    instance_references = _symbol_instance_references(
        block,
        reference,
        project_name=project_name,
        valid_paths=valid_paths,
        accepted_projects=accepted_projects,
    )
    lcsc_code = _symbol_property(block, "LCSC") or _symbol_property(block, "LCSC Part")
    mpn = _symbol_property(block, "MPN") or _symbol_property(block, "Manufacturer Part Number")
    manufacturer = _symbol_property(block, "Manufacturer") or _symbol_property(block, "MFR")

    for inst_ref in instance_references:
        if inst_ref.startswith("#"):
            continue
        row = rows_by_reference.setdefault(
            inst_ref,
            {
                "reference": inst_ref,
                "value": _symbol_property(block, "Value"),
                "footprint": _symbol_property(block, "Footprint"),
                "lib_id": lib_id,
                "lcsc": "",
                "mpn": "",
                "manufacturer": "",
                "populate": "",
            },
        )
        _update_component_row_properties(row, block, lcsc_code, mpn, manufacturer)


def _parse_schematic_symbols_and_blocks(
    sch_file: Path,
    rows_by_reference: dict[str, dict[str, str]],
    *,
    project_name: str | None = None,
    valid_paths: set[str] | None = None,
    accepted_projects: set[str] | None = None,
) -> None:
    """Parse placed symbol S-expression blocks for a single schematic file."""
    parsed = get_schematic_backend().parse_schematic_file(sch_file)
    power_lib_ids = {str(symbol.get("lib_id", "")) for symbol in parsed.get("power_symbols", [])}
    raw_content = sch_file.read_text(encoding="utf-8", errors="ignore")

    search_start = 0
    while True:
        block_start = raw_content.find("(symbol", search_start)
        if block_start < 0:
            break
        block, consumed = _extract_block(raw_content, block_start)
        search_start = block_start + max(consumed, 1)
        _apply_symbol_block(
            block,
            rows_by_reference,
            project_name=project_name,
            valid_paths=valid_paths,
            accepted_projects=accepted_projects,
            power_lib_ids=power_lib_ids,
        )


@dataclass(frozen=True)
class _SheetOccurrence:
    """One reached schematic sheet instance and its hierarchical instance path."""

    path: Path
    instance_path: str | None
    label: str
    text: str = ""


class _SchematicComponentRows(list[dict[str, str]]):
    """Component rows with any hierarchy sheet-read issues carried alongside."""

    def __init__(self, rows: list[dict[str, str]], issues: list[str]) -> None:
        super().__init__(rows)
        self.issues = list(issues)


def _sheet_display(root: Path, path: Path, label: str) -> str:
    try:
        relative = path.relative_to(root.parent).as_posix()
    except ValueError:
        relative = str(path)
    return f"'{label}' ({relative})"


def _resolve_sheet_occurrence(
    root: Path,
    current_file: Path,
    sheet: SheetBlock,
    prefix: str | None,
    ancestry: frozenset[Path],
) -> _SheetOccurrence | str:
    """Resolve one child sheet block to an occurrence or a readable issue."""
    name = sheet.name or sheet.filename or "<unnamed>"
    if not sheet.filename:
        return f"Sheet '{name}' has no Sheetfile property."
    try:
        child = resolve_child_sheet(root.parent, current_file, sheet.filename)
    except UnsafePathError:
        return (
            f"Sheet '{name}' ({sheet.filename}) has a path that is invalid or outside the project."
        )
    display = _sheet_display(root, child, sheet.name or sheet.filename)
    if child in ancestry:
        return f"Sheet {display} creates a cyclic sheet reference."
    if not child.is_file():
        return f"Sheet {display} is missing and could not be read."
    try:
        child_text = child.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return f"Sheet {display} could not be read: {exc}"
    child_prefix = f"{prefix}/{sheet.uuid}" if prefix is not None and sheet.uuid else None
    return _SheetOccurrence(child, child_prefix, sheet.name or sheet.filename, child_text)


def _visit_sheet_hierarchy(
    root: Path,
    current_file: Path,
    text: str,
    prefix: str | None,
    ancestry: frozenset[Path],
    occurrences: list[_SheetOccurrence],
    issues: list[str],
) -> None:
    for skipped in parse_skipped_sheet_blocks(text):
        label = skipped.name or "<unnamed>"
        issues.append(f"Sheet '{label}' could not be read because {skipped.reason}.")
    for sheet in parse_sheet_blocks(text):
        resolved = _resolve_sheet_occurrence(root, current_file, sheet, prefix, ancestry)
        if isinstance(resolved, str):
            issues.append(resolved)
            continue
        occurrences.append(resolved)
        _visit_sheet_hierarchy(
            root,
            resolved.path,
            resolved.text,
            resolved.instance_path,
            ancestry | {resolved.path},
            occurrences,
            issues,
        )


def _hierarchy_sheet_occurrences(
    root: Path,
) -> tuple[list[_SheetOccurrence], list[str]]:
    """Walk the schematic hierarchy from root, preserving reused-sheet instances."""
    root = root.resolve()
    occurrences: list[_SheetOccurrence] = []
    issues: list[str] = []
    try:
        root_text = root.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        issues.append(f"Sheet 'Top level' ({root.name}) could not be read: {exc}")
        return occurrences, issues

    root_uuid = schematic_uuid(root_text)
    root_path = f"/{root_uuid}" if root_uuid else None
    occurrences.append(_SheetOccurrence(root, root_path, "Top level", root_text))
    _visit_sheet_hierarchy(root, root, root_text, root_path, frozenset({root}), occurrences, issues)
    return occurrences, issues


def _inventory_root() -> Path:
    active = _active_schematic_file()
    cfg = get_config()
    root = active
    if cfg.project_file is not None:
        candidate = cfg.project_file.with_suffix(".kicad_sch")
        if candidate.exists():
            root = candidate
    return root


def _accepted_project_names(root: Path, project_name: str) -> set[str]:
    names = {project_name}
    try:
        names.update(
            re.findall(
                r'\(project\s+"([^"]*)"',
                root.read_text(encoding="utf-8", errors="ignore"),
            )
        )
    except OSError:
        pass
    return names


def _collect_sheet_rows(
    root: Path,
    path: Path,
    label: str,
    *,
    project_name: str,
    valid_paths: set[str] | None,
    accepted_projects: set[str],
    rows_by_reference: dict[str, dict[str, str]],
) -> str | None:
    local_rows: dict[str, dict[str, str]] = {}
    try:
        _parse_schematic_symbols_and_blocks(
            path,
            local_rows,
            project_name=project_name,
            valid_paths=valid_paths,
            accepted_projects=accepted_projects,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        display = _sheet_display(root, path, label)
        return f"Sheet {display} could not be read: {exc}"
    for reference, row in local_rows.items():
        rows_by_reference.setdefault(reference, row)
    return None


def _collect_schematic_component_inventory() -> tuple[list[dict[str, str]], list[str]]:
    """Collect component rows from every reached sheet instance plus read issues."""
    root = _inventory_root()
    project_name = root.stem
    occurrences, issues = _hierarchy_sheet_occurrences(root)
    accepted_projects = _accepted_project_names(root, project_name)
    rows_by_reference: dict[str, dict[str, str]] = {}
    for occurrence in occurrences:
        valid_paths = {occurrence.instance_path} if occurrence.instance_path else None
        issue = _collect_sheet_rows(
            root,
            occurrence.path,
            occurrence.label,
            project_name=project_name,
            valid_paths=valid_paths,
            accepted_projects=accepted_projects,
            rows_by_reference=rows_by_reference,
        )
        if issue is not None:
            issues.append(issue)
    reached = {occurrence.path.resolve() for occurrence in occurrences}
    for sibling in project_schematic_files():
        path = sibling.resolve()
        if path in reached:
            continue
        issue = _collect_sheet_rows(
            root,
            path,
            path.name,
            project_name=project_name,
            valid_paths=set(),
            accepted_projects=accepted_projects,
            rows_by_reference=rows_by_reference,
        )
        if issue is not None:
            issues.append(issue)
    return list(rows_by_reference.values()), list(dict.fromkeys(issues))


def _schematic_component_rows() -> list[dict[str, str]]:
    rows, issues = _collect_schematic_component_inventory()
    return _SchematicComponentRows(rows, issues)


def _lookup_component(
    client: ComponentSearchClient,
    *,
    lcsc_code: str,
    value: str,
) -> ComponentRecord | None:
    _ = value
    if not lcsc_code:
        return None
    return client.get_part(lcsc_code)


def _group_bom_rows(symbol_rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str, str, str, str, str], dict[str, Any]] = {}
    for row in symbol_rows:
        key = (
            row.get("lcsc", ""),
            row.get("mpn", ""),
            row.get("manufacturer", ""),
            row.get("populate", ""),
            row["value"],
            row["footprint"],
        )
        entry = grouped.setdefault(
            key,
            {
                "lcsc": row.get("lcsc", ""),
                "mpn": row.get("mpn", ""),
                "manufacturer": row.get("manufacturer", ""),
                "populate": row.get("populate", ""),
                "value": row["value"],
                "footprint": row["footprint"],
                "references": [],
            },
        )
        cast(list[str], entry["references"]).append(row["reference"])
    return list(grouped.values())


def register(mcp: FastMCP) -> None:
    """Register library tools."""
    catalog_service = LibraryCatalogService(
        symbol_library_dir=symbol_library_dir,
        footprint_library_dirs=_footprint_library_dirs,
        get_symbol_index=get_symbol_index,
        read_symbol_file=read_symbol_file,
        rebuild_symbol_index=rebuild_symbol_index,
        footprint_file=_footprint_file,
        max_items_per_response=lambda: get_config().max_items_per_response,
    )
    library_catalog.register(
        mcp,
        library_catalog.LibraryCatalogDependencies(service=catalog_service),
    )

    component_contract_service = LibraryComponentContractService(
        project_schematic_files=project_schematic_files,
        footprint_file=_footprint_file,
    )
    library_component_contract.register(
        mcp,
        library_component_contract.LibraryComponentContractDependencies(
            service=component_contract_service
        ),
    )

    local_authoring_service = LibraryLocalAuthoringService(
        footprint_file=lambda library, footprint: _footprint_file(library, footprint),
        update_symbol_property=lambda reference, field, value: update_symbol_property(
            reference, field, value
        ),
        project_dir=lambda: get_config().project_dir,
        resolve_within_project=lambda path: get_config().resolve_within_project(path),
        default_output_dir=lambda: get_config().ensure_output_dir(),
        upgrade_symbol_library=lambda path: upgrade_generated_file(
            path, "sym", _run_cli, allowed_root=get_config().workspace
        ),
    )
    local_authoring_deps = library_local_authoring.LibraryLocalAuthoringDependencies(
        service=local_authoring_service
    )
    library_local_authoring.register(mcp, local_authoring_deps)

    library_datasheet.register(
        mcp,
        library_datasheet.LibraryDatasheetDependencies(service=catalog_service),
    )

    sourcing_service = LibrarySourcingService(
        component_search_client=lambda source: _component_search_client(source),
        parse_passive_parametric_query=lambda keyword, package="": _parse_passive_parametric_query(
            keyword, package
        ),
        rank_passive_parametric_results=lambda results, query: _rank_passive_parametric_results(
            results, query
        ),
        format_passive_parametric_lines=lambda heading, results, evidence, *, max_items=None: (
            _format_passive_parametric_lines(heading, results, evidence, max_items=max_items)
        ),
        sort_component_results=lambda results, *, sort_by: _sort_component_results(
            results, sort_by=sort_by
        ),
        format_component_lines=lambda heading, results, *, max_items=None: _format_component_lines(
            heading, results, max_items=max_items
        ),
        max_items_per_response=lambda: get_config().max_items_per_response,
        schematic_component_rows=lambda: _schematic_component_rows(),
        group_bom_rows=lambda rows: _group_bom_rows(rows),
        lookup_component=lambda client, *, lcsc_code, value: _lookup_component(
            client, lcsc_code=lcsc_code, value=value
        ),
        update_symbol_property=lambda reference, field, value: update_symbol_property(
            reference, field, value
        ),
    )
    sourcing_deps = library_sourcing.LibrarySourcingDependencies(service=sourcing_service)
    library_sourcing.register(mcp, sourcing_deps)

    footprint_engineering_service = LibraryFootprintEngineeringService(
        resolve_within_project=lambda path: get_config().resolve_within_project(path),
        default_output_dir=lambda: get_config().ensure_output_dir(),
        upgrade_generated_footprint=lambda path: upgrade_generated_file(
            path, "fp", _run_cli, allowed_root=get_config().workspace
        ),
    )
    library_footprint_engineering.register(
        mcp,
        library_footprint_engineering.LibraryFootprintEngineeringDependencies(
            service=footprint_engineering_service
        ),
    )

    library_sourcing.register_compliance(mcp, sourcing_deps)

    library_local_authoring.register_pin_table_generator(mcp, local_authoring_deps)

    library_sourcing.register_part_selection(mcp, sourcing_deps)
