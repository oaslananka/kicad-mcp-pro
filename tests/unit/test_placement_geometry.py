"""File-backed placement geometry must preserve orthogonal courtyard contours."""

from __future__ import annotations

import pytest

from kicad_mcp.pcb.placement_geometry import (
    board_courtyard_rectangles,
    conservative_courtyard_overlap,
    courtyard_rectangles,
    placement_rule_rectangles,
    rectangular_board_frame,
)

_STROKE = '(stroke (width 0.05) (type solid)) (layer "F.CrtYd")'
_T = (
    "(-24.25 -28) (24.25 -28) (24.25 -6.31) (9.75 -6.31) "
    "(9.75 13.54) (-9.75 13.54) (-9.75 -6.31) (-24.25 -6.31)"
)


def _poly(points: str) -> str:
    return f"(fp_poly (pts {points.replace('(', '(xy ')}) {_STROKE} (fill no))"


def _footprint(*items: str, at: str = "76 55", layer: str = "F.Cu") -> str:
    return f'(footprint "test" (layer "{layer}") (at {at}) {" ".join(items)})'


def _line(a: str, b: str) -> str:
    return f"(fp_line (start {a}) (end {b}) {_STROKE})"


def test_t_shaped_courtyard_preserves_antenna_arm_and_empty_notches() -> None:
    rectangles = courtyard_rectangles(_footprint(_poly(_T)))
    assert rectangles is not None
    assert len(rectangles) == 2
    assert rectangles[0] == pytest.approx((-24.30, -28.05, 24.30, -6.26))
    assert rectangles[1] == pytest.approx((-9.80, -6.36, 9.80, 13.59))


@pytest.mark.parametrize(
    ("angle", "expected"),
    [
        (0, ((8, 17, 14, 25),)),
        (90, ((7, 16, 15, 22),)),
        (180, ((6, 15, 12, 23),)),
        (270, ((5, 18, 13, 24),)),
        (-90, ((5, 18, 13, 24),)),
    ],
)
def test_board_courtyard_slabs_preserve_quarter_turns(
    angle: int, expected: tuple[tuple[float, float, float, float], ...]
) -> None:
    item = f"(fp_rect (start -2 -3) (end 4 5) {_STROKE} (fill no))"
    assert board_courtyard_rectangles(_footprint(item, at=f"10 20 {angle}")) == expected


@pytest.mark.parametrize(
    ("at", "layer"),
    [("10 20 0.1", "F.Cu"), ("10 20 45", "F.Cu"), ("10 20 90", "B.Cu")],
)
def test_board_courtyard_slabs_refuse_unsupported_placement(at: str, layer: str) -> None:
    assert board_courtyard_rectangles(_footprint(_poly(_T), at=at, layer=layer)) is None


def test_board_courtyard_slabs_refuse_invalid_contour() -> None:
    assert board_courtyard_rectangles(_footprint(_poly("(0 0) (4 4) (4 0) (0 4)"))) is None
    assert board_courtyard_rectangles(_footprint()) is None


def test_offset_rectangle_is_not_centered_on_origin() -> None:
    item = f"(fp_rect (start -2 -3) (end 4 5) {_STROKE} (fill no))"
    rectangles = courtyard_rectangles(_footprint(item))
    assert rectangles is not None
    assert rectangles[0] == pytest.approx((-2.05, -3.05, 4.05, 5.05))


def test_unordered_reversed_lines_reconstruct_single_closed_outline() -> None:
    items = [
        _line("4 5", "4 -3"),
        _line("-2 -3", "-2 5"),
        _line("4 -3", "-2 -3"),
        _line("-2 5", "4 5"),
    ]
    rectangles = courtyard_rectangles(_footprint(*items))
    assert rectangles is not None
    assert len(rectangles) == 1
    assert rectangles[0] == pytest.approx((-2.05, -3.05, 4.05, 5.05))


@pytest.mark.parametrize(
    "items",
    [
        (),
        (_line("0 0", "4 0"), _line("4 0", "4 4")),
        (_poly("(0 0) (4 4) (4 0) (0 4)"),),
        (_poly("(0 0) (4 0) (4 4) (2 4) (2 -2) (0 -2)"),),
        (_poly("(0 0) (4 0) (4 4) (0 4) (4 0)"),),
        (_poly("(0 0) (4 0) (4 4) (0 4)"), _poly("(6 0) (8 0) (8 2) (6 2)")),
        (f"(fp_arc (start 0 0) (mid 2 1) (end 4 0) {_STROKE})",),
        (f"(fp_circle (center 0 0) (end 1 0) {_STROKE})",),
        (_poly("(0 0) (4 0) (4 4) (0 4)").replace("(width 0.05)", "(width -1)"),),
        (_poly("(0 0) (4 0) (4 4) (0 4)").replace("F.CrtYd", "B.CrtYd"),),
    ],
)
def test_unsupported_or_invalid_courtyard_is_not_silently_approximated(
    items: tuple[str, ...],
) -> None:
    assert courtyard_rectangles(_footprint(*items)) is None


@pytest.mark.parametrize(
    ("at", "layer"), [("76 55 90", "F.Cu"), ("76 55 0.1", "F.Cu"), ("76 55", "B.Cu")]
)
def test_unqualified_orientation_is_not_approximated(at: str, layer: str) -> None:
    assert courtyard_rectangles(_footprint(_poly(_T), at=at, layer=layer)) is None


def test_fixed_footprint_rule_area_uses_board_coordinates() -> None:
    zone = (
        '(zone (layers "F.Cu" "B.Cu") '
        "(keepout (footprints not_allowed) (pads not_allowed)) "
        "(polygon (pts (xy 52 27.25) (xy 100 27.25) (xy 100 48.44) (xy 52 48.44))))"
    )
    block = _footprint(zone)
    assert placement_rule_rectangles(block, fixed=True) == ((52, 27.25, 100, 48.44),)
    assert placement_rule_rectangles(block, fixed=False) is None
    assert (
        placement_rule_rectangles(_footprint(zone.replace("(keepout", "(other")), fixed=True)
        is None
    )


def test_unknown_rule_contour_is_not_ignored() -> None:
    zone = (
        "(zone (keepout (footprints not_allowed) (pads allowed)) "
        "(polygon (pts (xy 1 1) (xy 2 3) (xy 4 1))))"
    )
    assert placement_rule_rectangles(_footprint(zone), fixed=True) is None
    assert placement_rule_rectangles(_footprint(), fixed=False) == ()


def test_board_frame_requires_one_rectangular_unrouted_outline() -> None:
    rect = '(gr_rect (start 60 40) (end 92 100) (layer "Edge.Cuts"))'
    assert rectangular_board_frame(f"(kicad_pcb {rect})") == (60, 40, 92, 100)
    for extra in (
        rect,
        '(gr_line (start 1 1) (end 2 2) (layer "Edge.Cuts"))',
        '(gr_arc (start 1 1) (mid 2 3) (end 4 1) (layer "Edge.Cuts"))',
        "(segment (start 1 1) (end 2 2))",
        "(via (at 1 1))",
        "(zone (polygon))",
    ):
        assert rectangular_board_frame(f"(kicad_pcb {rect} {extra})") is None
    assert rectangular_board_frame("(kicad_pcb)") is None


def test_board_frame_refuses_footprint_cutouts_and_non_graphic_edge_items() -> None:
    outline = '(gr_rect (start 0 0) (end 20 20) (layer "Edge.Cuts"))'
    for cutout in (
        _footprint('(fp_line (start 1 1) (end 2 2) (layer "Edge.Cuts"))'),
        '(dimension (layer "Edge.Cuts"))',
        '(gr_line (start 1 1) (end 2 2) (layer "Edge.Cuts" ))',
    ):
        assert rectangular_board_frame(f"(kicad_pcb {outline} {cutout})") is None


@pytest.mark.parametrize(
    ("angle", "expected"),
    [(0, (7.95, 16.95, 14.05, 25.05)), (90, (6.95, 15.95, 15.05, 22.05))],
)
def test_board_courtyard_padding_preserves_quarter_turns(
    angle: int, expected: tuple[float, float, float, float]
) -> None:
    item = f"(fp_rect (start -2 -3) (end 4 5) {_STROKE} (fill no))"
    slabs = board_courtyard_rectangles(
        _footprint(item, at=f"10 20 {angle}"), conservative_padding=True
    )
    assert slabs is not None
    assert slabs[0] == pytest.approx(expected)


@pytest.mark.parametrize(
    ("left", "right", "legacy", "measured", "expected"),
    [
        (None, ((0, 0, 1, 1),), True, True, True),
        (((0, 0, 1, 1),), None, False, False, False),
        (((0, 0, 1, 1),), ((2, 2, 3, 3),), True, True, False),
        (((0, 0, 1, 1),), ((1, 1, 2, 2),), True, True, True),
        (((0, 0, 1, 1),), ((1, 1, 2, 2),), False, True, False),
        (((0, 0, 2, 2),), ((1, 1, 3, 3),), False, False, True),
    ],
)
def test_courtyard_overlap_retains_conservative_fallback(
    left: tuple[tuple[float, float, float, float], ...] | None,
    right: tuple[tuple[float, float, float, float], ...] | None,
    legacy: bool,
    measured: bool,
    expected: bool,
) -> None:
    assert (
        conservative_courtyard_overlap(
            left, right, legacy_overlap=legacy, both_bounds_measured=measured
        )
        is expected
    )
