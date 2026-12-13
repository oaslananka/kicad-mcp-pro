"""Headless Specctra SES -> .kicad_pcb applier (work order P4-T1)."""

from __future__ import annotations

import pytest

from kicad_mcp.utils.router_core import (
    apply_ses_to_pcb,
    parse_net_numbers,
    parse_ses,
    render_pcb_items,
)

# Synthetic base-micrometre SES with a resolution factor of 1. Board Y is negated.
# Actual SES with factor 10 is covered separately below.
_SES = """(session test.dsn
  (routes
    (resolution um 1)
    (network_out
      (net "GND"
        (wire (path F.Cu 250 2500 -5000 11000 -5000) (type protect))
        (wire (path B.Cu 250 11000 -5000 11000 -6000))
        (via "Via[0-1]_600:300_um" 11000 -5000)
      )
      (net "VCC"
        (wire (path "F.Cu" 200 20000 -20000 25000 -20000))
      )
    )
  )
)"""

_PCB = '(kicad_pcb\n\t(version 20250216)\n\t(net 0 "")\n\t(net 1 "GND")\n\t(net 2 "VCC")\n)\n'


def test_parse_ses_scales_and_unflips_coordinates() -> None:
    route = parse_ses(_SES)
    assert route.units_per_mm == 1000.0  # (resolution um 1) -> coords are micrometres
    assert len(route.segments) == 3
    assert len(route.vias) == 1

    gnd_f = next(s for s in route.segments if s.net_name == "GND" and s.layer == "F.Cu")
    # 2500 units / 1000 = 2.5 mm; session Y is negated, so -5000 -> +5.0 mm board Y.
    assert gnd_f.start == (2.5, 5.0)
    assert gnd_f.end == (11.0, 5.0)
    assert gnd_f.width_mm == 0.25  # 250 units / 1000

    via = route.vias[0]
    assert via.at == (11.0, 5.0)
    # Padstack Via[0-1]_600:300_um -> 0.6 mm size, 0.3 mm drill.
    assert via.size_mm == 0.6
    assert via.drill_mm == 0.3
    assert via.layers == ("F.Cu", "B.Cu")


def test_parse_net_numbers_reads_the_pcb_net_table() -> None:
    assert parse_net_numbers(_PCB) == {"": 0, "GND": 1, "VCC": 2}


def test_apply_ses_is_deterministic_and_round_trip_safe() -> None:
    out_a, route = apply_ses_to_pcb(_PCB, _SES)
    out_b, _ = apply_ses_to_pcb(_PCB, _SES)

    # Byte-identical on re-apply (deterministic UUIDs, sorted, fixed formatting).
    assert out_a == out_b

    # The original document is preserved verbatim; routing is appended inside the block.
    assert "(version 20250216)" in out_a
    assert '(net 1 "GND")' in out_a
    assert out_a.rstrip().endswith(")")

    # Net names are mapped to numbers; GND -> 1, VCC -> 2.
    assert '(layer "F.Cu") (net 1)' in out_a  # GND segment
    assert '(layer "F.Cu") (net 2)' in out_a  # VCC segment
    assert '(via (at 11 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net 1)' in out_a
    # Three segments + one via were added.
    assert out_a.count("(segment ") == 3
    assert out_a.count("(via ") == 1


def test_apply_ses_is_idempotent_on_re_application() -> None:
    # Applying the SES to an already-routed board replaces (not duplicates) our items.
    once, _ = apply_ses_to_pcb(_PCB, _SES)
    twice, _ = apply_ses_to_pcb(once, _SES)
    assert once == twice
    assert twice.count("(segment ") == 3
    assert twice.count("(via ") == 1


def test_missing_ses_net_refuses_entire_import_instead_of_partial_routing() -> None:
    # The SES contains both GND and VCC. Previously the importer silently
    # wrote GND tracks while dropping every VCC track and reporting success.
    pcb_gnd_only = '(kicad_pcb\n\t(version 20250216)\n\t(net 1 "GND")\n)\n'
    with pytest.raises(ValueError, match="missing from the PCB net table: 'VCC'"):
        apply_ses_to_pcb(pcb_gnd_only, _SES)


def test_missing_via_only_net_refuses_import_without_inventing_copper() -> None:
    via_only = (
        "(session t.dsn (routes (resolution um 1) (network_out "
        '(net "GHOST" (via "Via[0-1]_600:300_um" 11000 -5000)))))'
    )
    with pytest.raises(ValueError, match="GHOST"):
        apply_ses_to_pcb(_PCB, via_only)


def test_unnamed_net_zero_refuses_import_even_if_table_declares_net_zero() -> None:
    unassigned = (
        "(session t.dsn (routes (resolution um 1) (network_out "
        '(net "" (wire (path F.Cu 250 2500 -5000 11000 -5000))))))'
    )
    with pytest.raises(ValueError, match="missing from the PCB net table"):
        apply_ses_to_pcb(_PCB, unassigned)


def test_render_helper_cannot_silently_drop_unknown_net() -> None:
    route = parse_ses(_SES)
    with pytest.raises(ValueError, match="missing from the PCB net table: 'VCC'"):
        render_pcb_items(route, {"GND": 1})


def test_modern_kicad_named_only_nets_emit_named_copper() -> None:
    modern = (
        "(kicad_pcb (version 20250216)"
        '(footprint "Example" (pad "1" smd rect (at 0 0) (size 1 1) '
        '(layers "F.Cu") (net "GND"))) '
        '(footprint "Other" (pad "1" smd rect (at 1 0) (size 1 1) '
        '(layers "F.Cu") (net "VCC"))) )'
    )
    updated, route = apply_ses_to_pcb(modern, _SES)
    assert len(route.segments) == 3
    assert '(layer "F.Cu") (net "GND")' in updated
    assert '(layer "F.Cu") (net "VCC")' in updated
    assert '(via (at 11 5) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND")' in updated
    assert "(net 1)" not in updated
    again, _ = apply_ses_to_pcb(updated, _SES)
    assert again == updated


def test_named_only_import_rejects_missing_net_without_changes() -> None:
    modern = '(kicad_pcb (version 20250216) (pad "1" smd rect (net "GND")))'
    with pytest.raises(ValueError, match="missing from the PCB net table.*VCC"):
        apply_ses_to_pcb(modern, _SES)


def test_empty_route_leaves_the_board_unchanged() -> None:
    empty_ses = "(session x.dsn (routes (resolution um 1) (network_out)))"
    out, route = apply_ses_to_pcb(_PCB, empty_ses)
    assert out == _PCB
    assert route.segments == []


def test_render_pcb_items_orders_segments_before_vias_deterministically() -> None:
    route = parse_ses(_SES)
    rendered = render_pcb_items(route, {"GND": 1, "VCC": 2})
    assert rendered.index("(segment ") < rendered.index("(via ")
    # Stable order: same input -> same string.
    assert rendered == render_pcb_items(parse_ses(_SES), {"GND": 1, "VCC": 2})


def test_real_ses_resolution_applies_factor_to_routes_not_placement() -> None:
    # Minimal reproduction of the measured FreeRouting 2.6.0 coordinate convention.
    ses = (
        "(session input (placement (resolution mm 1)) "
        "(routes (resolution um 10) (network_out "
        "(net GND (wire (path F.Cu 2000 1590000 -850000 1598017 -850000)) "
        '(via "Via[0-3]_600:300_um" 1598017 -850000)))))'
    )
    route = parse_ses(ses)
    assert route.units_per_mm == 10000.0
    assert route.segments[0].start == (159.0, 85.0)
    assert route.segments[0].end == (159.8017, 85.0)
    assert route.segments[0].width_mm == 0.2
    assert route.vias[0].at == (159.8017, 85.0)
    assert route.vias[0].size_mm == 0.6
    assert route.vias[0].drill_mm == 0.3


@pytest.mark.parametrize(
    "resolution",
    [
        "",
        "(resolution um 0)",
        "(resolution bogus 10)",
        "(resolution um 1.5)",
        "(resolution um ١٠)",
        "(resolution um 10) (resolution um 1)",
    ],
)
def test_invalid_routes_resolution_refused_before_render(resolution: str) -> None:
    ses = (
        f"(session t (placement (resolution um 10)) (routes {resolution} "
        "(network_out (net GND (wire (path F.Cu 2000 1000 2000 3000 4000))))))"
    )
    with pytest.raises(ValueError, match="resolution"):
        apply_ses_to_pcb(_PCB, ses)


@pytest.mark.parametrize(
    ("unit", "factor", "coordinate"),
    [("um", 10, 254000), ("mm", 100, 2540), ("mil", 10, 10000), ("inch", 1000, 1000)],
)
def test_ses_uses_declared_routes_unit_and_factor(unit: str, factor: int, coordinate: int) -> None:
    ses = (
        f"(session t (routes (resolution {unit} {factor}) (network_out "
        f"(net GND (wire (path F.Cu 1 {coordinate} 0 {coordinate} {coordinate}))))))"
    )
    segment = parse_ses(ses).segments[0]
    assert segment.start == (25.4, 0.0)
    assert segment.end == (25.4, -25.4)


def test_reapply_preserves_native_multiline_copper_and_extra_via_properties() -> None:
    from kicad_mcp.utils.sexpr import iter_root_children

    first, _ = apply_ses_to_pcb(_PCB, _SES)
    native = (
        first.replace("(segment (start", "(segment\n\t\t(start")
        .replace("(via (at", "(via\n\t\t(at")
        .replace("(uuid ", "\n\t\t(uuid ")
    )
    native = native.replace("(drill 0.3)", "(drill 0.3) (capping no)")
    repeated, _ = apply_ses_to_pcb(native, _SES)
    assert repeated == native
    assert sum(kind == "segment" for kind, _ in iter_root_children(repeated)) == 3
    assert sum(kind == "via" for kind, _ in iter_root_children(repeated)) == 1


@pytest.mark.parametrize("case", ["duplicate", "conflict"])
def test_reapply_refuses_conflicting_or_duplicate_copper_uuid(case: str) -> None:
    from kicad_mcp.utils.sexpr import iter_root_children

    first, _ = apply_ses_to_pcb(_PCB, _SES)
    segment = next(block for kind, block in iter_root_children(first) if kind == "segment")
    if case == "duplicate":
        modified = first.rstrip()[:-1] + segment + ")"
    else:
        modified = first.replace(segment, segment.replace("(width 0.25)", "(width 0.35)"))
    assert modified != first
    with pytest.raises(ValueError, match="duplicated or has conflicting geometry"):
        apply_ses_to_pcb(modified, _SES)


def test_reapply_adds_only_missing_copper() -> None:
    from kicad_mcp.utils.sexpr import iter_root_children

    first, _ = apply_ses_to_pcb(_PCB, _SES)
    segment = next(block for kind, block in iter_root_children(first) if kind == "segment")
    partial = first.replace(segment, "", 1)
    updated, _ = apply_ses_to_pcb(partial, _SES)
    assert updated.count(segment) == 1
    assert sum(kind == "segment" for kind, _ in iter_root_children(updated)) == 3
    assert apply_ses_to_pcb(updated, _SES)[0] == updated
