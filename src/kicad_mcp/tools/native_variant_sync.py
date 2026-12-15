"""Bounded native DNP override reconciliation for existing linked footprints."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from ..ir.circuit_ir import NativeSymbolInstance
from ..utils.sexpr import _sexpr_string, iter_root_child_spans, iter_root_children
from .board_file import STRING_PATTERN

if TYPE_CHECKING:
    from .schematic import SchematicFileRevision


def _quoted_head(block: str, tag: str) -> str:
    match = re.match(rf"\({tag}\s+{STRING_PATTERN}(?=\s|\))", block)
    if match is None:
        raise ValueError(f"Invalid native variant {tag} identity.")
    return match.group(1)


def _children(node: str, tag: str) -> list[str]:
    return [child for kind, child in iter_root_children(node) if kind == tag]


def _single_field(node: str, tag: str) -> str:
    fields = _children(node, tag)
    if len(fields) != 1:
        raise ValueError(f"Missing or ambiguous native variant {tag} identity.")
    match = re.fullmatch(rf"\({tag}\s+{STRING_PATTERN}\s*\)", fields[0])
    if match is None:
        raise ValueError(f"Malformed native variant {tag} identity.")
    return match.group(1)


def _dnp_overrides(node: str) -> dict[str, bool]:
    variants: dict[str, bool] = {}
    seen_names: set[str] = set()
    for kind, block in iter_root_children(node):
        if kind != "variant":
            continue
        match = re.fullmatch(
            r'\(variant\s+\(name\s+"([A-Za-z0-9][A-Za-z0-9_. -]{0,127})"\s*\)'
            r"\s+\(dnp\s+(yes|no)\s*\)\s*\)",
            block,
        )
        if match is None:
            raise ValueError("Unsupported native variant override; only named DNP is qualified.")
        name, flag = match.groups()
        # KiCad's native variant names are case-insensitive. Do not let a
        # case alias silently select a different DNP flag on native reload.
        identity = name.casefold()
        if identity in seen_names:
            raise ValueError("Duplicate native variant override.")
        seen_names.add(identity)
        variants[name] = flag == "yes"
    return variants


def _instance_records(symbol: str) -> list[tuple[str, str]]:
    records: list[tuple[str, str]] = []
    if _dnp_overrides(symbol):
        raise ValueError("Native variant override lacks an instance path.")
    for instances in _children(symbol, "instances"):
        if _dnp_overrides(instances):
            raise ValueError("Native variant override lacks a project path.")
        for project in _children(instances, "project"):
            if _dnp_overrides(project):
                raise ValueError("Native variant override lacks an instance path.")
            records.extend((project, path) for path in _children(project, "path"))
    return records


def _source_path_overrides(
    symbol: str, project_name: str
) -> list[tuple[str, str, dict[str, bool]]]:
    records = [(project, path, _dnp_overrides(path)) for project, path in _instance_records(symbol)]
    if not any(overrides for _, _, overrides in records):
        return []
    # Include empty records in uniqueness checks: a duplicate path without
    # overrides is still ambiguous to the native reader.
    seen: set[tuple[str, str]] = set()
    result = []
    for project, path, overrides in records:
        owner = _quoted_head(project, "project")
        identity = _quoted_head(path, "path")
        key = (owner, identity)
        if key in seen:
            raise ValueError("Ambiguous native variant instance path.")
        seen.add(key)
        if overrides:
            if owner != project_name:
                raise ValueError("Native variant belongs to a different project.")
            result.append((identity, _single_field(path, "reference"), overrides))
    return result


def reject_sheet_variant_overrides(content: str) -> None:
    """Sheet-instance variants can change descendant population and are not qualified."""
    for kind, sheet in iter_root_children(content):
        if kind != "sheet":
            continue
        # Inspect the same structural positions used by native instance records.
        # Refuse unknown override forms too; do not interpret them as DNP.
        nodes = [sheet]
        for tag in ("instances", "project", "path"):
            nodes.extend(child for node in nodes.copy() for child in _children(node, tag))
        if any(_children(node, "variant") for node in nodes):
            raise ValueError("Native sheet-instance variant overrides are not qualified.")


def _source_overrides(
    revisions: list[SchematicFileRevision],
) -> dict[tuple[str, str, str], dict[str, bool]]:
    result: dict[tuple[str, str, str], dict[str, bool]] = {}
    if not revisions:
        return result
    project_name = revisions[0].path.stem
    for revision in revisions:
        content = revision.content.decode("utf-8")
        reject_sheet_variant_overrides(content)
        for kind, symbol in iter_root_children(content):
            if kind != "symbol":
                continue
            for path, ref, overrides in _source_path_overrides(symbol, project_name):
                key = (_single_field(symbol, "uuid"), path, ref)
                if key in result:
                    raise ValueError("Ambiguous native variant instance.")
                result[key] = overrides
    return result


def _desired_overrides(
    components: list[dict[str, Any]], source: dict[tuple[str, str, str], dict[str, bool]]
) -> dict[str, dict[str, bool]]:
    desired: dict[str, dict[str, bool]] = {}
    remaining = dict(source)
    for component in components:
        instance = component.get("native_instance")
        if not isinstance(instance, NativeSymbolInstance):
            continue
        ref = str(component["reference"])
        for stamp in instance.symbol_uuids:
            overrides = remaining.pop((stamp, instance.sheet_path, ref), None)
            if overrides is None:
                continue
            if len(instance.symbol_uuids) != 1:
                raise ValueError("Native multiunit variant synchronization is not qualified.")
            desired[ref] = overrides
    if remaining:
        raise ValueError("Native variant instance lacks verified schematic identity.")
    return desired


def _require_source_links(
    revisions: list[SchematicFileRevision],
    components: dict[str, dict[str, Any]],
    affected: set[str],
) -> dict[str, NativeSymbolInstance]:
    """An absent override is removal evidence only on a unique saved instance."""
    expected: dict[tuple[str, str], str] = {}
    instances: dict[str, NativeSymbolInstance] = {}
    for ref in affected:
        instance = components.get(ref, {}).get("native_instance")
        if not isinstance(instance, NativeSymbolInstance) or len(instance.symbol_uuids) != 1:
            raise ValueError("Native variant requires a verified single-unit schematic instance.")
        key = (instance.symbol_uuids[0], instance.sheet_path)
        if key in expected:
            raise ValueError("Ambiguous native variant schematic identity.")
        expected[key] = ref
        instances[ref] = instance
    if not revisions:
        raise ValueError("Missing saved native variant source.")
    project_name = revisions[0].path.stem
    stamps = {key[0] for key in expected}
    seen: Counter[tuple[str, str]] = Counter()
    for revision in revisions:
        for kind, symbol in iter_root_children(revision.content.decode("utf-8")):
            if kind != "symbol":
                continue
            _count_source_links(symbol, project_name, stamps, expected, seen)
    if any(seen[key] != 1 for key in expected):
        raise ValueError("Missing or ambiguous saved native variant instance.")
    return instances


def _count_source_links(
    symbol: str,
    project_name: str,
    stamps: set[str],
    expected: dict[tuple[str, str], str],
    seen: Counter[tuple[str, str]],
) -> None:
    records = _instance_records(symbol)
    if not records:
        return
    stamp = _single_field(symbol, "uuid")
    if stamp not in stamps:
        return
    for project, path in records:
        if _quoted_head(project, "project") != project_name:
            continue
        key = (stamp, _quoted_head(path, "path"))
        if key in expected:
            if _single_field(path, "reference") != expected[key]:
                raise ValueError("Native variant source reference does not match its identity.")
            seen[key] += 1


def native_dnp_target(
    revisions: list[SchematicFileRevision],
    components: list[dict[str, Any]],
    reference: str,
) -> Path:
    """Locate the unique physical source of a verified logical instance."""
    by_ref = {str(component["reference"]): component for component in components}
    if len(by_ref) != len(components) or reference not in by_ref:
        raise ValueError(f"Missing or ambiguous native variant reference '{reference}'.")
    instance = _require_source_links(revisions, by_ref, {reference})[reference]
    stamp = instance.symbol_uuids[0]
    matching = [
        revision.path
        for revision in revisions
        if any(
            kind == "symbol" and _single_field(symbol, "uuid") == stamp
            for kind, symbol in iter_root_children(revision.content.decode("utf-8"))
        )
    ]
    if len(matching) != 1:
        raise ValueError("Missing or ambiguous native variant source file.")
    return matching[0]


def _board_identity_counts(
    existing: dict[str, dict[str, Any]],
) -> tuple[Counter[str], Counter[str]]:
    paths: Counter[str] = Counter()
    stamps: Counter[str] = Counter()
    for entry in existing.values():
        for tag, child in iter_root_children(str(entry["block"])):
            if tag == "path":
                paths[_quoted_head(child, tag)] += 1
            elif tag == "uuid":
                stamps[_quoted_head(child, tag)] += 1
    return paths, stamps


def _verify_link(
    instance: NativeSymbolInstance,
    component: dict[str, Any],
    entry: dict[str, Any],
    paths: Counter[str],
    stamps: Counter[str],
) -> None:
    # Native PCB paths omit the schematic root UUID (verified with native XML/save/reopen).
    expected = "/" + "/".join(instance.sheet_path.split("/")[2:] + list(instance.symbol_uuids))
    block = str(entry["block"])
    if _single_field(block, "path") != expected or entry["name"] != component["footprint"]:
        raise ValueError("Native variant footprint path or package does not match the schematic.")
    stamp = _single_field(block, "uuid")
    try:
        canonical = str(UUID(stamp))
    except ValueError as exc:
        raise ValueError("Invalid native variant footprint UUID.") from exc
    if canonical != stamp:
        raise ValueError("Noncanonical native variant footprint UUID.")
    if paths[expected] != 1 or stamps[stamp] != 1:
        raise ValueError("Ambiguous native variant footprint identity.")


def native_variant_names(payload: dict[str, Any]) -> set[str]:
    """Read the native KiCad project registry, not MCP's custom metadata."""
    schematic = payload.get("schematic", {})
    if not isinstance(schematic, dict):
        raise ValueError("Malformed native variant project settings.")
    entries = schematic.get("variants", [])
    if not isinstance(entries, list):
        raise ValueError("Malformed native variant registry.")
    names: set[str] = set()
    identities: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Malformed native variant definition.")
        name = entry.get("name")
        if (
            not isinstance(name, str)
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,127}", name) is None
            or name.casefold() == "default"
            or not isinstance(entry.get("description", ""), str)
        ):
            raise ValueError("Malformed or unsupported native variant definition.")
        identity = name.casefold()
        if identity in identities:
            raise ValueError("Ambiguous native variant definitions.")
        identities.add(identity)
        names.add(name)
    return names


def read_native_dnp_status(
    revisions: list[SchematicFileRevision],
    components: list[dict[str, Any]],
    reference: str,
    variant: str,
    *,
    declared_names: set[str] | None = None,
) -> tuple[bool, bool]:
    """Resolve saved single-unit schematic population, never PCB/assembly approval.

    A selected name must be declared in native project settings or occur in a
    verified saved instance override; CLI fallback alone is not evidence.
    """
    desired = _desired_overrides(components, _source_overrides(revisions))
    by_ref = {str(component["reference"]): component for component in components}
    if len(by_ref) != len(components) or reference not in by_ref:
        raise ValueError("Missing or ambiguous native variant reference.")
    names = {name for overrides in desired.values() for name in overrides}
    names.update(declared_names or ())
    if any(name.casefold() == "default" for name in names):
        raise ValueError("Native variant conflicts with the reserved default baseline.")
    identity = variant.casefold()
    matching = {name for name in names if name.casefold() == identity}
    if variant != "default" and len(matching) != 1:
        raise ValueError("Missing or ambiguous saved native variant name.")
    _require_source_links(revisions, by_ref, set(desired) | {reference})
    base_dnp = by_ref[reference].get("dnp")
    if not isinstance(base_dnp, bool):
        raise ValueError("Missing verified native variant baseline population.")
    overrides = desired.get(reference, {})
    selected = next(iter(matching), None)
    if selected is not None and selected in overrides:
        return overrides[selected], True
    return base_dnp, False


def plan_native_dnp_updates(
    revisions: list[SchematicFileRevision],
    components: list[dict[str, Any]],
    existing: dict[str, dict[str, Any]],
) -> dict[str, dict[str, bool]]:
    """Refuse unsupported state before any board write, including replacements."""
    desired = _desired_overrides(components, _source_overrides(revisions))
    current = {
        ref: overrides
        for ref, entry in existing.items()
        if (overrides := _dnp_overrides(str(entry["block"])))
    }
    by_ref = {str(component["reference"]): component for component in components}
    affected = desired.keys() | current.keys()
    if not affected:
        return {}
    instances = _require_source_links(revisions, by_ref, set(affected))
    paths, stamps = _board_identity_counts(existing)
    changes = {}
    for ref in sorted(affected):
        if ref not in by_ref or ref not in existing or existing[ref]["board_only"]:
            raise ValueError("Native variant requires an existing linked electrical footprint.")
        _verify_link(instances[ref], by_ref[ref], existing[ref], paths, stamps)
        wanted = desired.get(ref, {})
        if wanted != current.get(ref, {}):
            changes[ref] = wanted
    return changes


def apply_native_dnp_updates(block: str, wanted: dict[str, bool]) -> str:
    """Rewrite only qualified native root override nodes in a prepared board block."""
    spans = [(a, b) for tag, a, b in iter_root_child_spans(block) if tag == "variant"]
    for a, b in reversed(spans):
        block = block[:a] + block[b:]
    # Append to the same footprint; do not alter path, UUID, geometry or default attr.
    if wanted:
        additions = "\n".join(
            f"(variant (name {_sexpr_string(name)}) (dnp {'yes' if flag else 'no'}))"
            for name, flag in sorted(wanted.items())
        )
        block = block[:-1] + "\n" + additions + "\n)"
    return block
