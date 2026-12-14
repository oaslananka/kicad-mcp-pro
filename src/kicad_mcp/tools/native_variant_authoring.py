"""Opt-in native DNP variant authoring for one saved schematic instance.

KiCad stores a per-variant DNP override on the symbol's own instance path
(``instances/project/path``), which is the only place native ``kicad-cli
--variant`` reads it from. Only that named DNP flag is qualified; everything
else (values, footprints, exclusions) is refused instead of translated.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from ..utils.sexpr import _sexpr_string, iter_root_child_spans
from .native_variant_sync import (
    _dnp_overrides,
    _instance_records,
    _quoted_head,
    _single_field,
    _source_path_overrides,
)

# Same character set the native reader accepts; "default" is the synthetic baseline.
_VARIANT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,127}")


def _rewrite_children(node: str, tag: str, rewrite: Callable[[str], str]) -> str:
    parts: list[str] = []
    last = 0
    for kind, start, end in iter_root_child_spans(node):
        if kind == tag:
            parts.append(node[last:start])
            parts.append(rewrite(node[start:end]))
            last = end
    parts.append(node[last:])
    return "".join(parts)


def _with_override(path: str, variant: str, dnp: bool) -> str:
    # Validate every existing override first so unsupported state is never overwritten.
    existing = _dnp_overrides(path)
    identity = variant.casefold()
    flag = "yes" if dnp else "no"
    addition = f"(variant (name {_sexpr_string(variant)}) (dnp {flag}))"
    for kind, start, end in iter_root_child_spans(path):
        if kind != "variant":
            continue
        name = re.match(r'\(variant\s+\(name\s+"([^"]*)"', path[start:end])
        if name is not None and name.group(1).casefold() == identity:
            # Preserve formatting and order on a semantic no-op. For a real
            # change replace only the selected node, not its siblings.
            if name.group(1) == variant and existing[variant] == dnp:
                return path
            return path[:start] + addition + path[end:]
    # Keep the closing indentation KiCad wrote, so only the new node is added.
    body = path[:-1].rstrip()
    return f"{body} {addition}{path[len(body) : -1]})"


def set_native_dnp_override(
    content: str, *, project_name: str, reference: str, variant: str, dnp: bool
) -> str:
    """Return ``content`` with one named DNP override on exactly one instance path."""
    if _VARIANT_NAME.fullmatch(variant) is None or variant.casefold() == "default":
        raise ValueError(
            "Unsupported native variant name: use 1-128 letters, digits, space, '.', '_' or '-' "
            "starting with a letter or digit; 'default' is the baseline, not a variant."
        )
    matched = 0

    def on_path(path: str) -> str:
        nonlocal matched
        if _single_field(path, "reference") != reference:
            return path
        matched += 1
        return _with_override(path, variant, dnp)

    def on_project(project: str) -> str:
        if _quoted_head(project, "project") != project_name:
            return project
        return _rewrite_children(project, "path", on_path)

    def on_symbol(symbol: str) -> str:
        return _rewrite_children(
            symbol, "instances", lambda node: _rewrite_children(node, "project", on_project)
        )

    updated = _rewrite_children(content, "symbol", on_symbol)
    if matched != 1:
        raise ValueError(
            f"Native variant authoring needs exactly one saved instance of '{reference}' "
            f"in project '{project_name}' (found {matched})."
        )
    # Re-read the whole result with the reader the PCB synchronizer uses, so an
    # ambiguous or unsupported record cannot be published as success.
    for kind, start, end in iter_root_child_spans(updated):
        if kind == "symbol":
            symbol = updated[start:end]
            _instance_records(symbol)
            _source_path_overrides(symbol, project_name)
    return updated
