"""Saved electrical anchors must not depend on current installed libraries."""

from __future__ import annotations

import pytest

from kicad_mcp.tools.schematic import _symbol_wire_anchors

_PIN = '(pin passive line (at 0 2 90) (length 2) (name "~") (number "1"))'
_DEFINITION = f'(symbol "Local:R" (symbol "R_1_1" {_PIN}))'


def _placed(ref: str, *, extra: str = "", lib_id: str = "Local:R") -> str:
    x = 10 if ref == "R1" else 20
    return (
        f'(symbol (lib_id "{lib_id}") (at {x} 10 0) (unit 1) '
        f'(property "Reference" "{ref}") {extra})'
    )


def _sheet(*, definition: str = _DEFINITION, extra: str = "", r2: str = "") -> str:
    return (
        f"(kicad_sch (lib_symbols {definition}) {_placed('R1')} {_placed('R2', extra=r2)} {extra})"
    )


def test_saved_pin_anchors_include_mirror_and_labels() -> None:
    assert _symbol_wire_anchors(
        _sheet(r2="(mirror x)", extra='(global_label "SIG" (shape input) (at 10 8 0))'),
        "R1",
    ) == ({(10, 8)}, {(20, 12), (10, 8)})


@pytest.mark.parametrize(
    "extra",
    [
        "(sheet (at 10 10))",
        "(bus (pts (xy 10 8) (xy 20 8)))",
        "(bus_entry (at 10 8))",
        '(label "SIG")',
        "(junction)",
        "(no_connect)",
        "(wire (pts (xy 10 8)))",
        "(future_electrical_node (at 10 8))",
        '(symbol (lib_id "Missing:Symbol") (at 30 10 0) (unit 1) (property "Reference" "R3"))',
    ],
)
def test_unsupported_electrical_geometry_disables_pruning(extra: str) -> None:
    assert _symbol_wire_anchors(_sheet(extra=extra), "R1") is None


@pytest.mark.parametrize(
    "definition",
    [
        '(symbol "Local:R")',
        '(symbol "Local:R" (extends "Base"))',
        '(symbol "Local:R" (symbol "unknown_unit" (pin passive line)))',
        '(symbol "Local:R" (symbol "R_1_1" (pin passive line (number "1"))))',
    ],
)
def test_incomplete_embedded_pin_definition_disables_pruning(definition: str) -> None:
    assert _symbol_wire_anchors(_sheet(definition=definition), "R1") is None


def test_alternative_target_bodies_disagree_disable_pruning() -> None:
    different = _PIN.replace("(at 0 2 90)", "(at 0 4 90)")
    definition = f'(symbol "Local:R" (symbol "R_1_1" {_PIN}) (symbol "R_1_2" {different}))'
    assert _symbol_wire_anchors(_sheet(definition=definition), "R1") is None


def test_protected_alternative_body_geometry_is_union() -> None:
    different = _PIN.replace("(at 0 2 90)", "(at 0 4 90)")
    definition = (
        f'{_DEFINITION} (symbol "Local:Alt" (symbol "Alt_1_1" {_PIN}) '
        f'(symbol "Alt_1_2" {different}))'
    )
    text = (
        f"(kicad_sch (lib_symbols {definition}) {_placed('R1')} "
        f"{_placed('R2', lib_id='Local:Alt')})"
    )
    assert _symbol_wire_anchors(text, "R1") == ({(10, 8)}, {(20, 8), (20, 6)})


def test_junction_and_no_connect_anchors_preserved() -> None:
    assert _symbol_wire_anchors(
        _sheet(extra="(junction (at 10 8)) (no_connect (at 15 8))"),
        "R1",
    ) == ({(10, 8)}, {(20, 8), (10, 8), (15, 8)})


@pytest.mark.parametrize("r2", ["(mirror z)", "(mirror)", "(mirror xy)"])
def test_unsupported_mirror_disables_pruning(r2: str) -> None:
    assert _symbol_wire_anchors(_sheet(r2=r2), "R1") is None


def test_missing_placement_does_not_use_property_coordinates() -> None:
    malformed = _sheet().replace("(at 20 10 0)", "")
    assert _symbol_wire_anchors(malformed, "R1") is None


def test_nonorthogonal_symbol_placement_disables_pruning() -> None:
    diagonal = _sheet().replace("(at 20 10 0)", "(at 20 10 45)")
    assert _symbol_wire_anchors(diagonal, "R1") is None
