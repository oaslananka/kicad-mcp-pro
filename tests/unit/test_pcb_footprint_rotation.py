"""Footprint rotation persistence regressions for issue #499."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from kipy.board_types import BoardPolygon, Footprint3DModel, FootprintInstance
from kipy.geometry import Angle, PolygonWithHoles, Vector2
from kipy.proto.board.board_commands_pb2 import BoardFlipDirection
from kipy.proto.board.board_types_pb2 import BoardLayer

from kicad_mcp.pcb.footprint_transform import (
    FootprintRotationError,
    apply_footprint_rotation,
    footprint_pose_matches,
    get_current_footprint_rotation,
    reject_lossy_polygon_resubmission,
    verify_footprint_rotation,
)
from kicad_mcp.server import build_server
from kicad_mcp.tools.pcb import (
    _footprint_flip_layer_map,
    _footprint_item_key,
    _mutate_footprint_side,
    _verify_footprint_flip,
)
from tests.conftest import call_tool_text


def test_footprint_flip_layer_map_rejects_non_copper_targets() -> None:
    assert _footprint_flip_layer_map(BoardLayer.BL_In1_Cu) == {}


def test_footprint_item_key_uses_stable_text_and_value_fallbacks() -> None:
    assert (
        _footprint_item_key(SimpleNamespace(text=SimpleNamespace(value="silk")))
        == "SimpleNamespace:silk"
    )
    assert _footprint_item_key(SimpleNamespace(value="fab")) == "SimpleNamespace:fab"
    assert _footprint_item_key(SimpleNamespace()) == "SimpleNamespace"


def test_footprint_flip_verifier_rejects_unknown_target_layer() -> None:
    footprint = SimpleNamespace(
        reference_field=SimpleNamespace(text=SimpleNamespace(value="X2")),
        layer=BoardLayer.BL_F_Cu,
    )
    board = SimpleNamespace(get_footprints=lambda: [footprint])

    assert not _verify_footprint_flip(
        board,
        [footprint],
        reference="X2",
        expected_layer=BoardLayer.BL_In1_Cu,
        before_snapshot=((), (), ()),
    )


class _StrictRotationSurface:
    def __init__(
        self,
        attribute: str,
        *,
        reject: bool = False,
        initial_degrees: float = 0.0,
    ) -> None:
        self.attribute = attribute
        self.reject = reject
        self.assigned_values: list[object] = []
        self._value = Angle.from_degrees(initial_degrees)

    def __getattr__(self, name: str) -> object:
        if name == self.attribute:
            return self._value
        raise AttributeError(name)

    def __setattr__(self, name: str, value: object) -> None:
        if name.startswith("_") or name in {"attribute", "reject", "assigned_values"}:
            object.__setattr__(self, name, value)
            return
        if name == self.attribute:
            self.assigned_values.append(value)
            if self.reject:
                raise TypeError(f"{name} is not writable")
            if not isinstance(value, Angle):
                raise TypeError(f"{name} requires Angle")
            object.__setattr__(self, "_value", value)
            return
        object.__setattr__(self, name, value)


class _LiveFootprint(_StrictRotationSurface):
    def __init__(
        self,
        attribute: str = "orientation",
        *,
        reject: bool = False,
        initial_degrees: float = 0.0,
        native_id: str = "11111111-1111-4111-8111-111111111111",
    ) -> None:
        super().__init__(attribute, reject=reject, initial_degrees=initial_degrees)
        self.id = SimpleNamespace(value=native_id)
        self.reference_field = SimpleNamespace(text=SimpleNamespace(value="X2"))
        self.position = None


@pytest.mark.parametrize("attribute", ["angle", "orientation"])
def test_apply_footprint_rotation_assigns_an_angle(attribute: str) -> None:
    footprint = _StrictRotationSurface(attribute)

    selected = apply_footprint_rotation(footprint, 180.0)

    assert selected == attribute
    assert len(footprint.assigned_values) == 1
    assert isinstance(footprint.assigned_values[0], Angle)
    assert footprint.assigned_values[0].degrees == pytest.approx(180.0)


@pytest.mark.parametrize("degrees", [0.0, 90.0, 180.0])
def test_kipy_orientation_preserves_stock_footprint_3d_models(degrees: float) -> None:
    # A real kicad-python 0.7/0.8 FootprintInstance loses models even on a
    # same-angle assignment; using its actual setter catches the regression.
    footprint = FootprintInstance()
    model = Footprint3DModel()
    model.filename = "Resistor_SMD.3dshapes/R_0603_1608Metric.step"
    footprint.definition.items = [model]
    assert len(footprint.definition.models) == 1

    chosen = apply_footprint_rotation(footprint, degrees)

    assert chosen == "orientation"
    assert footprint.orientation.degrees == pytest.approx(degrees)
    assert [item.filename for item in footprint.definition.models] == [model.filename]
    # Regression must survive the proto conversion used by board.update_items.
    round_trip = FootprintInstance(proto=footprint.proto)
    assert [item.filename for item in round_trip.definition.models] == [model.filename]
    assert (
        round_trip.definition.models[0].proto.SerializeToString() == model.proto.SerializeToString()
    )


def test_unchanged_rotation_does_not_call_orientation_setter() -> None:
    footprint = _StrictRotationSurface("orientation", initial_degrees=0.0)
    assert apply_footprint_rotation(footprint, 360.0) == "orientation"
    assert footprint.assigned_values == []


def test_apply_footprint_rotation_fails_when_no_supported_surface_exists() -> None:
    with pytest.raises(FootprintRotationError, match="angle or orientation"):
        apply_footprint_rotation(object(), 90.0)


def test_apply_footprint_rotation_fails_when_setter_rejects_angle() -> None:
    footprint = _StrictRotationSurface("orientation", reject=True)

    with pytest.raises(FootprintRotationError, match="could not be applied"):
        apply_footprint_rotation(footprint, 90.0)


def test_verify_footprint_rotation_accepts_equivalent_wrapped_degrees() -> None:
    footprint = _StrictRotationSurface("orientation", initial_degrees=-180.0)

    assert verify_footprint_rotation(footprint, "orientation", 180.0) == pytest.approx(-180.0)


def test_verify_footprint_rotation_rejects_mismatch() -> None:
    footprint = _StrictRotationSurface("orientation", initial_degrees=90.0)

    with pytest.raises(FootprintRotationError, match="verification failed"):
        verify_footprint_rotation(footprint, "orientation", 180.0)


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), -float("inf")])
@pytest.mark.parametrize("invalid_current", [True, False])
def test_same_pose_rejects_nonfinite_rotation(invalid: float, invalid_current: bool) -> None:
    footprint = SimpleNamespace(
        position=Vector2.from_xy_mm(10.0, 20.0),
        orientation=invalid if invalid_current else 0.0,
    )
    requested = 0.0 if invalid_current else invalid
    surface = "Current" if invalid_current else "Requested"
    with pytest.raises(
        FootprintRotationError, match=f"{surface} footprint rotation must be finite"
    ):
        footprint_pose_matches(footprint, 10.0, 20.0, requested)


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize("active", [False, True])
async def test_move_missing_footprint_never_writes(
    mock_board: object, monkeypatch: pytest.MonkeyPatch, active: bool
) -> None:
    mock_board.get_footprints.return_value = []
    monkeypatch.setattr("kicad_mcp.tools.pcb._native_live_transaction_active", lambda: active)
    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": "missing", "x_mm": 10.0, "y_mm": 20.0},
    )
    assert "Footprint 'missing' was not found on the active board." in result
    assert result.startswith("NOT_FOUND:")
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize("rotation", [None, 0.0, 360.0, -360.0])
async def test_move_same_pose_preserves_native_geometry(
    mock_board: object, rotation: float | None
) -> None:
    footprint = _LiveFootprint()
    footprint.position = Vector2.from_xy_mm(10.0, 20.0)
    original = footprint.position
    mock_board.get_footprints.return_value = [footprint]

    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0, "rotation_deg": rotation},
    )

    assert "already" in result.lower() and "no changes" in result.lower()
    assert footprint.position is original
    assert footprint.assigned_values == []
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_same_pose_in_active_transaction_refuses_unverified_staged_state(
    mock_board: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    footprint = _LiveFootprint()
    footprint.position = Vector2.from_xy_mm(10.0, 20.0)
    mock_board.get_footprints.return_value = [footprint]
    monkeypatch.setattr("kicad_mcp.tools.pcb._native_live_transaction_active", lambda: True)

    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0},
    )

    assert "staged pose" in result.lower()
    assert "staged in the active native-live transaction" not in result
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize("requested_x", [10.000001, 10.0000006])
async def test_move_one_nanometer_is_not_a_noop(mock_board: object, requested_x: float) -> None:
    footprint = _LiveFootprint()
    footprint.position = Vector2.from_xy_mm(10.0, 20.0)
    mock_board.get_footprints.return_value = [footprint]

    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": requested_x, "y_mm": 20.0},
    )

    assert "Moved footprint" in result
    assert footprint.position.x == 10000001
    mock_board.update_items.assert_called_once()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_footprint_applies_and_reports_verified_rotation(mock_board: object) -> None:
    footprint = _LiveFootprint()
    mock_board.get_footprints.return_value = [footprint]
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0, "rotation_deg": 180.0},
    )

    assert len(footprint.assigned_values) == 1
    assert isinstance(footprint.assigned_values[0], Angle)
    assert footprint.assigned_values[0].degrees == pytest.approx(180.0)
    assert "verified rotation 180.000 degrees" in result
    mock_board.update_items.assert_called_once()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_footprint_without_rotation_preserves_existing_angle(mock_board: object) -> None:
    footprint = _LiveFootprint(initial_degrees=90.0)
    mock_board.get_footprints.return_value = [footprint]
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0},
    )

    assert footprint.assigned_values == []
    assert footprint.orientation.degrees == pytest.approx(90.0)
    assert "verified rotation 90.000 degrees" in result
    mock_board.update_items.assert_called_once()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_footprint_explicit_zero_resets_existing_angle(mock_board: object) -> None:
    footprint = _LiveFootprint(initial_degrees=90.0)
    mock_board.get_footprints.return_value = [footprint]
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0, "rotation_deg": 0.0},
    )

    assert len(footprint.assigned_values) == 1
    assert footprint.orientation.degrees == pytest.approx(0.0)
    assert "verified rotation 0.000 degrees" in result
    mock_board.update_items.assert_called_once()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_component_without_rotation_preserves_existing_angle(mock_board: object) -> None:
    footprint = _LiveFootprint(initial_degrees=90.0)
    mock_board.get_footprints.return_value = [footprint]
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_move_component",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0},
    )

    assert footprint.assigned_values == []
    assert footprint.orientation.degrees == pytest.approx(90.0)
    assert "verified rotation 90.000 degrees" in result
    mock_board.update_items.assert_called_once()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_footprint_fails_when_rotation_setter_rejects_angle(mock_board: object) -> None:
    footprint = _LiveFootprint(reject=True)
    mock_board.get_footprints.return_value = [footprint]
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0, "rotation_deg": 180.0},
    )

    assert "TOOL_EXECUTION_FAILED" in result
    assert "could not be applied" in result
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_footprint_fails_when_post_update_rotation_mismatches(
    mock_board: object,
) -> None:
    initial = _LiveFootprint()
    refreshed = _LiveFootprint(initial_degrees=90.0)
    mock_board.get_footprints.side_effect = [[initial], [refreshed]]
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0, "rotation_deg": 180.0},
    )

    assert "TOOL_EXECUTION_FAILED" in result
    assert "verification failed" in result
    mock_board.update_items.assert_called_once()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize("tool_name", ["pcb_place_component", "pcb_move_component"])
async def test_component_move_aliases_use_verified_rotation_path(
    mock_board: object,
    tool_name: str,
) -> None:
    footprint = _LiveFootprint()
    mock_board.get_footprints.return_value = [footprint]
    server = build_server("full")

    result = await call_tool_text(
        server,
        tool_name,
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0, "rotation_deg": 180.0},
    )

    assert "verified rotation 180.000 degrees" in result
    assert isinstance(footprint.assigned_values[0], Angle)


class _DualRotationSurface:
    def __init__(self) -> None:
        self._angle = Angle.from_degrees(0.0)
        self._orientation = Angle.from_degrees(0.0)
        self.orientation_assignments: list[object] = []

    @property
    def angle(self) -> Angle:
        return self._angle

    @angle.setter
    def angle(self, _value: object) -> None:
        raise TypeError("angle is read-only")

    @property
    def orientation(self) -> Angle:
        return self._orientation

    @orientation.setter
    def orientation(self, value: object) -> None:
        self.orientation_assignments.append(value)
        if not isinstance(value, Angle):
            raise TypeError("orientation requires Angle")
        self._orientation = value


def test_apply_footprint_rotation_falls_back_to_writable_orientation() -> None:
    footprint = _DualRotationSurface()

    selected = apply_footprint_rotation(footprint, 45.0)

    assert selected == "orientation"
    assert len(footprint.orientation_assignments) == 1
    assert isinstance(footprint.orientation_assignments[0], Angle)
    assert footprint.orientation.degrees == pytest.approx(45.0)


def test_apply_footprint_rotation_rejects_non_finite_degrees() -> None:
    surface = _StrictRotationSurface("orientation")
    degrees = float("inf")
    with pytest.raises(FootprintRotationError, match="must be finite"):
        apply_footprint_rotation(surface, degrees)


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_footprint_fails_when_updated_reference_cannot_be_reloaded(
    mock_board: object,
) -> None:
    initial = _LiveFootprint()
    mock_board.get_footprints.side_effect = [[initial], []]
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0, "rotation_deg": 180.0},
    )

    assert "TOOL_EXECUTION_FAILED" in result
    assert "could not be reloaded" in result
    mock_board.update_items.assert_called_once()


def test_verify_footprint_rotation_allows_ipc_round_trip_tolerance() -> None:
    footprint = _StrictRotationSurface("orientation", initial_degrees=180.0005)

    assert verify_footprint_rotation(footprint, "orientation", 180.0) == pytest.approx(180.0005)


@pytest.mark.parametrize("attribute", ["angle", "orientation"])
def test_get_current_footprint_rotation_reads_without_assigning(attribute: str) -> None:
    footprint = _StrictRotationSurface(attribute, initial_degrees=90.0)
    selected, degrees = get_current_footprint_rotation(footprint)
    assert selected == attribute
    assert degrees == pytest.approx(90.0)
    assert footprint.assigned_values == []


def test_get_current_footprint_rotation_rejects_missing_surfaces() -> None:
    with pytest.raises(FootprintRotationError, match="does not expose"):
        get_current_footprint_rotation(object())


def test_get_current_footprint_rotation_rejects_unreadable_surfaces() -> None:
    footprint = SimpleNamespace(angle=object(), orientation=object())

    with pytest.raises(FootprintRotationError, match="could not be read"):
        get_current_footprint_rotation(footprint)


def test_kicad_10_0_8_symbol_units_unknown_field_survives_rotation_round_trip() -> None:
    # KiCad 10.0.8 adds FootprintInstance.symbol_units as protobuf field 21.
    # kicad-python 0.8.0 does not expose it as a typed attribute, so inject the
    # wire payload and assert it survives wrapper conversion and rotation.
    unit_info = bytes([0x0A, 0x01, ord("A"), 0x12, 0x01, ord("1")])
    symbol_units_field = bytes([0xAA, 0x01, len(unit_info)]) + unit_info

    original = FootprintInstance()
    proto_with_unit_metadata = type(original.proto)()
    proto_with_unit_metadata.ParseFromString(
        original.proto.SerializeToString() + symbol_units_field
    )
    footprint = FootprintInstance(proto=proto_with_unit_metadata)

    assert symbol_units_field in footprint.proto.SerializeToString()
    assert apply_footprint_rotation(footprint, 90.0) == "orientation"

    round_trip = FootprintInstance(proto=footprint.proto)
    assert round_trip.orientation.degrees == pytest.approx(90.0)
    assert symbol_units_field in round_trip.proto.SerializeToString()


def _make_flippable_footprint(source_layer: int) -> _LiveFootprint:
    footprint = _LiveFootprint()
    footprint.layer = source_layer
    front = int(source_layer) == int(BoardLayer.BL_F_Cu)
    copper = BoardLayer.BL_F_Cu if front else BoardLayer.BL_B_Cu
    mask = BoardLayer.BL_F_Mask if front else BoardLayer.BL_B_Mask
    paste = BoardLayer.BL_F_Paste if front else BoardLayer.BL_B_Paste
    silk = BoardLayer.BL_F_SilkS if front else BoardLayer.BL_B_SilkS
    fab = BoardLayer.BL_F_Fab if front else BoardLayer.BL_B_Fab
    courtyard = BoardLayer.BL_F_CrtYd if front else BoardLayer.BL_B_CrtYd
    reference_field = SimpleNamespace(
        name="Reference",
        text=SimpleNamespace(value="X2"),
        layer=silk,
    )
    footprint.reference_field = reference_field
    footprint.texts_and_fields = [
        SimpleNamespace(id=SimpleNamespace(value="silk-text"), layer=silk),
        SimpleNamespace(id=SimpleNamespace(value="fab-text"), layer=fab),
        reference_field,
        SimpleNamespace(name="Value", layer=fab),
    ]
    footprint.definition = SimpleNamespace(
        shapes=[
            SimpleNamespace(id=SimpleNamespace(value="silk-shape"), layer=silk),
            SimpleNamespace(id=SimpleNamespace(value="fab-shape"), layer=fab),
            SimpleNamespace(id=SimpleNamespace(value="courtyard-shape"), layer=courtyard),
        ],
        pads=[
            SimpleNamespace(
                id=SimpleNamespace(value=f"pad-{number}"),
                number=str(number),
                padstack=SimpleNamespace(layers=[copper, mask, paste]),
            )
            for number in (1, 2)
        ],
    )
    return footprint


def _mock_flip_footprint(footprint: _LiveFootprint, target_layer: int) -> list[object]:
    front_to_back = {
        int(BoardLayer.BL_F_Cu): int(BoardLayer.BL_B_Cu),
        int(BoardLayer.BL_F_Adhes): int(BoardLayer.BL_B_Adhes),
        int(BoardLayer.BL_F_Paste): int(BoardLayer.BL_B_Paste),
        int(BoardLayer.BL_F_SilkS): int(BoardLayer.BL_B_SilkS),
        int(BoardLayer.BL_F_Mask): int(BoardLayer.BL_B_Mask),
        int(BoardLayer.BL_F_CrtYd): int(BoardLayer.BL_B_CrtYd),
        int(BoardLayer.BL_F_Fab): int(BoardLayer.BL_B_Fab),
    }
    layer_map = (
        front_to_back
        if int(target_layer) == int(BoardLayer.BL_B_Cu)
        else {back: front for front, back in front_to_back.items()}
    )
    footprint.layer = target_layer
    for item in footprint.texts_and_fields:
        item.layer = layer_map.get(int(item.layer), int(item.layer))
    for shape in footprint.definition.shapes:
        shape.layer = layer_map.get(int(shape.layer), int(shape.layer))
    for pad in footprint.definition.pads:
        pad.padstack.layers = [
            layer_map.get(int(layer), int(layer)) for layer in pad.padstack.layers
        ]
    return [footprint]


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize(
    ("source_layer", "target_layer", "target_name"),
    [
        (BoardLayer.BL_F_Cu, BoardLayer.BL_B_Cu, "B_Cu"),
        (BoardLayer.BL_B_Cu, BoardLayer.BL_F_Cu, "F_Cu"),
    ],
)
async def test_set_footprint_layer_uses_native_flip_in_both_directions(
    mock_board: object,
    monkeypatch: pytest.MonkeyPatch,
    source_layer: int,
    target_layer: int,
    target_name: str,
) -> None:
    footprint = _make_flippable_footprint(source_layer)
    mock_board.get_footprints.return_value = [footprint]
    mock_board.flip_items.side_effect = lambda item, direction: _mock_flip_footprint(
        item, target_layer
    )
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.get_kicad",
        lambda: SimpleNamespace(get_version=lambda: SimpleNamespace(major=10, minor=0, patch=7)),
        raising=False,
    )
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": target_name},
    )

    assert "Flipped footprint 'X2'" in result
    assert footprint.layer == target_layer
    mock_board.flip_items.assert_called_once_with(
        footprint, direction=BoardFlipDirection.BFD_LEFT_RIGHT
    )
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize(
    ("pad_side", "corrupted_layer", "target_layer", "target_name"),
    [
        (BoardLayer.BL_F_Cu, BoardLayer.BL_B_Cu, BoardLayer.BL_B_Cu, "B_Cu"),
        (BoardLayer.BL_B_Cu, BoardLayer.BL_F_Cu, BoardLayer.BL_F_Cu, "F_Cu"),
    ],
)
async def test_set_footprint_layer_repairs_legacy_layer_only_mutation(
    mock_board: object,
    monkeypatch: pytest.MonkeyPatch,
    pad_side: int,
    corrupted_layer: int,
    target_layer: int,
    target_name: str,
) -> None:
    footprint = _make_flippable_footprint(pad_side)
    footprint.layer = corrupted_layer
    mock_board.get_footprints.return_value = [footprint]

    def flip_legacy_footprint(item: _LiveFootprint, direction: object) -> list[object]:
        flipped = _mock_flip_footprint(item, target_layer)
        item.layer = pad_side
        return flipped

    mock_board.flip_items.side_effect = flip_legacy_footprint
    mock_board.update_items.side_effect = lambda items: items
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.get_kicad",
        lambda: SimpleNamespace(get_version=lambda: SimpleNamespace(major=10, minor=0, patch=7)),
        raising=False,
    )
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": target_name},
    )

    target_side = "F" if int(target_layer) == int(BoardLayer.BL_F_Cu) else "B"
    assert f"Repaired footprint 'X2' on {target_side}.Cu" in result
    assert footprint.layer == target_layer
    assert footprint.reference_field.layer == (
        BoardLayer.BL_F_SilkS if target_side == "F" else BoardLayer.BL_B_SilkS
    )
    assert all(
        {
            BoardLayer.BL_F_Cu if target_side == "F" else BoardLayer.BL_B_Cu,
            BoardLayer.BL_F_Mask if target_side == "F" else BoardLayer.BL_B_Mask,
            BoardLayer.BL_F_Paste if target_side == "F" else BoardLayer.BL_B_Paste,
        }
        <= set(pad.padstack.layers)
        for pad in footprint.definition.pads
    )
    mock_board.flip_items.assert_called_once_with(
        footprint, direction=BoardFlipDirection.BFD_LEFT_RIGHT
    )
    mock_board.update_items.assert_called_once_with([footprint])


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_set_footprint_layer_rejects_layer_only_flip_for_dual_sided_footprint(
    mock_board: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    footprint = _make_flippable_footprint(BoardLayer.BL_F_Cu)
    footprint.texts_and_fields.append(
        SimpleNamespace(
            id=SimpleNamespace(value="back-silk-text"),
            layer=BoardLayer.BL_B_SilkS,
        )
    )
    footprint.definition.shapes.append(
        SimpleNamespace(
            id=SimpleNamespace(value="back-fab-shape"),
            layer=BoardLayer.BL_B_Fab,
        )
    )
    footprint.definition.pads.append(
        SimpleNamespace(
            id=SimpleNamespace(value="pad-3"),
            number="3",
            padstack=SimpleNamespace(
                layers=[BoardLayer.BL_B_Cu, BoardLayer.BL_B_Mask, BoardLayer.BL_B_Paste]
            ),
        )
    )
    mock_board.get_footprints.return_value = [footprint]
    mock_board.flip_items.side_effect = lambda item, direction: (
        setattr(item, "layer", BoardLayer.BL_B_Cu) or [item]
    )
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.get_kicad",
        lambda: SimpleNamespace(get_version=lambda: SimpleNamespace(major=10, minor=0, patch=7)),
        raising=False,
    )
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": "B_Cu"},
    )

    assert "TOOL_EXECUTION_FAILED" in result
    assert "verification failed" in result
    assert footprint.layer == BoardLayer.BL_B_Cu
    assert footprint.reference_field.layer == BoardLayer.BL_F_SilkS
    mock_board.flip_items.assert_called_once()
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize(
    ("pad_side", "stale_layer", "target_layer", "target_name"),
    [
        (BoardLayer.BL_F_Cu, BoardLayer.BL_B_Cu, BoardLayer.BL_F_Cu, "F_Cu"),
        (BoardLayer.BL_B_Cu, BoardLayer.BL_F_Cu, BoardLayer.BL_B_Cu, "B_Cu"),
    ],
)
async def test_set_footprint_layer_reconciles_stale_tag_when_children_are_already_correct(
    mock_board: object,
    monkeypatch: pytest.MonkeyPatch,
    pad_side: int,
    stale_layer: int,
    target_layer: int,
    target_name: str,
) -> None:
    footprint = _make_flippable_footprint(pad_side)
    footprint.layer = stale_layer
    mock_board.get_footprints.return_value = [footprint]
    mock_board.update_items.side_effect = lambda items: items
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.get_kicad",
        lambda: pytest.fail("tag-only reconciliation does not require native flip support"),
        raising=False,
    )
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": target_name},
    )

    target_side = "F" if int(target_layer) == int(BoardLayer.BL_F_Cu) else "B"
    assert f"Reconciled footprint 'X2' to {target_side}.Cu" in result
    assert footprint.layer == target_layer
    assert all(
        {
            BoardLayer.BL_F_Cu if target_side == "F" else BoardLayer.BL_B_Cu,
            BoardLayer.BL_F_Mask if target_side == "F" else BoardLayer.BL_B_Mask,
            BoardLayer.BL_F_Paste if target_side == "F" else BoardLayer.BL_B_Paste,
        }
        <= set(pad.padstack.layers)
        for pad in footprint.definition.pads
    )
    mock_board.update_items.assert_called_once_with([footprint])
    mock_board.flip_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_set_footprint_layer_rejects_unavailable_tag_update_api(
    mock_board: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    footprint = _make_flippable_footprint(BoardLayer.BL_F_Cu)
    footprint.layer = BoardLayer.BL_B_Cu
    mock_board.get_footprints.return_value = [footprint]
    mock_board.update_items = None
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.get_kicad",
        lambda: pytest.fail("tag reconciliation must not require native KiCad flip"),
        raising=False,
    )
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": "F_Cu"},
    )

    assert "SDK does not expose Board.update_items" in result
    assert "no changes were made" in result
    assert footprint.layer == BoardLayer.BL_B_Cu
    mock_board.flip_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_set_footprint_layer_rejects_unverifiable_kicad_version(
    mock_board: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    footprint = _make_flippable_footprint(BoardLayer.BL_F_Cu)
    mock_board.get_footprints.return_value = [footprint]
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.get_kicad",
        lambda: SimpleNamespace(
            get_version=lambda: SimpleNamespace(major="unknown", minor=0, patch=7)
        ),
        raising=False,
    )
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": "B_Cu"},
    )

    assert "Could not verify the KiCad IPC version" in result
    assert "no changes were made" in result
    mock_board.flip_items.assert_not_called()
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_set_footprint_layer_reports_staged_native_live_transaction(
    mock_board: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    footprint = _make_flippable_footprint(BoardLayer.BL_F_Cu)
    mock_board.get_footprints.return_value = [footprint]
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.get_kicad",
        lambda: SimpleNamespace(get_version=lambda: SimpleNamespace(major=10, minor=0, patch=7)),
        raising=False,
    )
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb._native_live_transaction_active",
        lambda: True,
    )
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.execute_live_board_mutation",
        lambda *args, **kwargs: [footprint],
    )
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": "B_Cu"},
    )

    assert "staged in the active native-live transaction" in result
    mock_board.flip_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_set_footprint_layer_refuses_non_copper_source_side(
    mock_board: object,
) -> None:
    footprint = _LiveFootprint()
    footprint.layer = BoardLayer.BL_In1_Cu
    mock_board.get_footprints.return_value = [footprint]
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": "B_Cu"},
    )

    assert "not currently on F.Cu or B.Cu" in result
    assert "without changes" in result
    mock_board.flip_items.assert_not_called()
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_set_footprint_layer_same_side_is_a_noop(
    mock_board: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    footprint = _make_flippable_footprint(BoardLayer.BL_B_Cu)
    mock_board.get_footprints.return_value = [footprint]
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.get_kicad",
        lambda: pytest.fail("same-side request must not require a native flip"),
        raising=False,
    )
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": "B.Cu"},
    )

    assert "already on" in result
    mock_board.flip_items.assert_not_called()
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_set_footprint_layer_rejects_non_copper_side_layers(
    mock_board: object,
) -> None:
    footprint = _LiveFootprint()
    footprint.layer = BoardLayer.BL_F_Cu
    mock_board.get_footprints.return_value = [footprint]
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": "In1.Cu"},
    )

    assert "Only F.Cu and B.Cu" in result
    mock_board.flip_items.assert_not_called()
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_set_footprint_layer_refuses_unsupported_kicad_version(
    mock_board: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    footprint = _make_flippable_footprint(BoardLayer.BL_F_Cu)
    mock_board.get_footprints.return_value = [footprint]
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.get_kicad",
        lambda: SimpleNamespace(get_version=lambda: SimpleNamespace(major=10, minor=0, patch=5)),
        raising=False,
    )
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": "B_Cu"},
    )

    assert "KiCad 10.0.6 or newer" in result
    assert "no changes were made" in result.casefold()
    mock_board.flip_items.assert_not_called()
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_set_footprint_layer_fails_when_native_flip_is_not_confirmed(
    mock_board: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    footprint = _make_flippable_footprint(BoardLayer.BL_F_Cu)
    mock_board.get_footprints.return_value = [footprint]
    mock_board.flip_items.return_value = []
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.get_kicad",
        lambda: SimpleNamespace(get_version=lambda: SimpleNamespace(major=10, minor=0, patch=7)),
        raising=False,
    )
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": "B_Cu"},
    )

    assert "TOOL_EXECUTION_FAILED" in result
    assert "verification failed" in result
    assert footprint.layer == BoardLayer.BL_F_Cu
    mock_board.flip_items.assert_called_once()
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_set_footprint_layer_refuses_when_sdk_has_no_native_flip_api(
    mock_board: object,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    footprint = _make_flippable_footprint(BoardLayer.BL_F_Cu)
    mock_board.get_footprints.return_value = [footprint]
    mock_board.flip_items = None
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.get_kicad",
        lambda: SimpleNamespace(get_version=lambda: SimpleNamespace(major=10, minor=0, patch=7)),
        raising=False,
    )
    server = build_server("full")

    result = await call_tool_text(
        server,
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": "B_Cu"},
    )

    assert "SDK does not expose Board.flip_items" in result
    assert "no changes were made" in result
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_rejects_ambiguous_reference_without_mutation(mock_board: object) -> None:
    first = _LiveFootprint()
    second = _LiveFootprint(native_id="22222222-2222-4222-8222-222222222222")
    mock_board.get_footprints.return_value = [first, second]
    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0},
    )
    assert "ambiguous" in result.lower()
    assert "UUID" in result
    assert first.position is None
    assert second.position is None
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_selects_exact_live_uuid_with_duplicate_references(mock_board: object) -> None:
    first = _LiveFootprint()
    second = _LiveFootprint(native_id="22222222-2222-4222-8222-222222222222")
    mock_board.get_footprints.return_value = [first, second]
    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": second.id.value, "x_mm": 10.0, "y_mm": 20.0},
    )
    assert "verified rotation" in result
    assert first.position is None
    assert second.position.x == 10_000_000
    mock_board.update_items.assert_called_once_with([second])


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_rejects_file_inspection_identity(mock_board: object) -> None:
    footprint = _LiveFootprint()
    mock_board.get_footprints.return_value = [footprint]
    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": f"file:footprint:{footprint.id.value}", "x_mm": 10.0, "y_mm": 20.0},
    )
    assert "inspection" in result.lower()
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_readback_rejects_replacement_with_same_reference(mock_board: object) -> None:
    initial = _LiveFootprint()
    replacement = _LiveFootprint(native_id="22222222-2222-4222-8222-222222222222")
    replacement.position = Vector2.from_xy_mm(10.0, 20.0)
    mock_board.get_footprints.side_effect = [[initial], [replacement]]
    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0},
    )
    assert "could not be reloaded" in result
    assert "Moved footprint" not in result
    mock_board.update_items.assert_called_once()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_readback_rejects_wrong_position_even_if_rotation_matches(
    mock_board: object,
) -> None:
    initial = _LiveFootprint()
    refreshed = _LiveFootprint()
    refreshed.position = Vector2.from_xy_mm(11.0, 20.0)
    mock_board.get_footprints.side_effect = [[initial], [refreshed]]
    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0},
    )
    assert "position verification failed" in result.lower()
    assert "Moved footprint" not in result
    mock_board.update_items.assert_called_once()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_rejects_duplicate_native_id_before_mutation(mock_board: object) -> None:
    first = _LiveFootprint()
    second = _LiveFootprint()
    second.reference_field.text.value = "X3"
    mock_board.get_footprints.return_value = [first, second]
    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0},
    )
    assert "ambiguous" in result.lower()
    assert first.position is None
    assert second.position is None
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize("native_id", ["", "not-a-uuid", "00000000-0000-0000-0000-000000000000"])
async def test_move_rejects_unverifiable_native_id(mock_board: object, native_id: str) -> None:
    footprint = _LiveFootprint(native_id=native_id)
    mock_board.get_footprints.return_value = [footprint]
    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0},
    )
    assert "no verifiable native UUID" in result
    assert footprint.position is None
    mock_board.update_items.assert_not_called()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_move_transaction_verifier_uses_exact_uuid_and_position(
    mock_board: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    initial = _LiveFootprint()
    other = _LiveFootprint(native_id="22222222-2222-4222-8222-222222222222")
    mock_board.get_footprints.return_value = [initial]
    monkeypatch.setattr("kicad_mcp.tools.pcb._native_live_transaction_active", lambda: True)

    def stage(operation, command, *, verifier):
        assert operation == "pcb_move_footprint"
        updated = command(mock_board)
        assert verifier(mock_board, updated)
        assert not verifier(mock_board, None)
        other.position = initial.position
        mock_board.get_footprints.return_value = [other]
        assert not verifier(mock_board, updated)
        mock_board.get_footprints.return_value = [initial]
        initial.position = Vector2.from_xy_mm(11.0, 20.0)
        assert not verifier(mock_board, updated)
        return updated

    monkeypatch.setattr("kicad_mcp.tools.pcb.execute_live_board_mutation", stage)
    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": 10.0, "y_mm": 20.0},
    )
    assert "staged in the active native-live transaction" in result
    mock_board.update_items.assert_called_once()


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
async def test_native_flip_preserves_dual_side_pad_layer_set(
    mock_board: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    footprint = _make_flippable_footprint(BoardLayer.BL_F_Cu)
    layers = [BoardLayer.BL_F_Cu, BoardLayer.BL_B_Cu, BoardLayer.BL_F_Mask, BoardLayer.BL_B_Mask]
    pad = SimpleNamespace(
        id=SimpleNamespace(value="through-hole"),
        number="3",
        padstack=SimpleNamespace(layers=layers.copy()),
    )
    footprint.definition.pads.append(pad)
    mock_board.get_footprints.return_value = [footprint]

    def native_flip(item: _LiveFootprint, direction: object) -> list[object]:
        result = _mock_flip_footprint(item, BoardLayer.BL_B_Cu)
        # Native through-hole layers remain a symmetric set.
        pad.padstack.layers = layers.copy()
        return result

    mock_board.flip_items.side_effect = native_flip
    monkeypatch.setattr(
        "kicad_mcp.tools.pcb.get_kicad",
        lambda: SimpleNamespace(get_version=lambda: SimpleNamespace(major=10, minor=0, patch=8)),
    )
    result = await call_tool_text(
        build_server("full"),
        "pcb_set_footprint_layer",
        {"reference": "X2", "layer": "B.Cu"},
    )
    assert "Flipped footprint 'X2'" in result
    assert set(pad.padstack.layers) == set(layers)
    mock_board.flip_items.assert_called_once()


@pytest.mark.parametrize(
    ("angle", "expected"),
    [
        (90, (60744000, 48730000)),
        (-90, (59256000, 51270000)),
        (180, (58730000, 49256000)),
    ],
)
def test_native_cardinal_rotation_preserves_integer_world_geometry(
    angle: int, expected: tuple[int, int]
) -> None:
    from kipy.board_types import BoardPolygon, Pad, Zone
    from kipy.geometry import PolygonWithHoles

    footprint = FootprintInstance()
    footprint.position = Vector2.from_xy_mm(60, 50)
    # The point (61.27, 50.744) is deliberately not at the origin.
    position = Vector2.from_xy_mm(61.27, 50.744)
    footprint.reference_field.text.position = position
    pad = Pad()
    pad.position = position
    polygon = BoardPolygon()
    polygon.polygons.append(PolygonWithHoles())
    zone = Zone()
    outlines = [
        polygon.polygons[0].proto.outline,
        zone.proto.outline.polygons.add().outline,
    ]
    for outline in outlines:
        outline.closed = True
        for x, y in [(61.27, 50.744), (62, 51), (62, 50), (61.27, 50.744)]:
            outline.nodes.add().point.CopyFrom(Vector2.from_xy_mm(x, y).proto)
    footprint.definition.items = [pad, polygon, zone]

    apply_footprint_rotation(footprint, angle)
    refreshed = FootprintInstance(proto=footprint.proto)
    assert expected == (
        refreshed.reference_field.text.position.x,
        refreshed.reference_field.text.position.y,
    )
    items = refreshed.definition.items
    assert isinstance(items[0], Pad)
    assert expected == (items[0].position.x, items[0].position.y)
    for outline in (
        items[1].proto.shape.polygon.polygons[0].outline,
        items[2].proto.outline.polygons[0].outline,
    ):
        assert outline.closed
        assert len(outline.nodes) == 4
        assert expected == (outline.nodes[0].point.x_nm, outline.nodes[0].point.y_nm)
        assert outline.nodes[0] == outline.nodes[-1]


def test_cardinal_rotation_preserves_text_segment_and_filled_zone() -> None:
    from kipy.board_types import BoardSegment, BoardText, Field, Zone

    footprint = FootprintInstance()
    footprint.position = Vector2.from_xy_mm(60, 50)
    position = Vector2.from_xy_mm(61.27, 50.744)
    text = BoardText()
    text.position = position
    field = Field()
    field.text.position = position
    segment = BoardSegment()
    segment.start = position
    segment.end = Vector2.from_xy_mm(62, 50)
    zone = Zone()
    outlines = [
        zone.proto.outline.polygons.add().outline,
        zone.proto.filled_polygons.add().shapes.polygons.add().outline,
    ]
    for outline in outlines:
        outline.closed = True
        for x, y in [(61.27, 50.744), (62, 51), (62, 50)]:
            outline.nodes.add().point.CopyFrom(Vector2.from_xy_mm(x, y).proto)
    footprint.definition.items = [text, field, segment, zone]
    apply_footprint_rotation(footprint, -90)
    items = FootprintInstance(proto=footprint.proto).definition.items
    expected = (59256000, 51270000)
    for vector in (
        items[0].proto.text.position,
        items[1].proto.text.text.position,
        items[2].proto.shape.segment.start,
        items[3].proto.filled_polygons[0].shapes.polygons[0].outline.nodes[0].point,
    ):
        assert expected == (vector.x_nm, vector.y_nm)


def test_cardinal_rotation_refuses_changed_geometry_structure() -> None:
    from kicad_mcp.pcb.footprint_transform import _restore_cardinal_world_positions

    with pytest.raises(FootprintRotationError, match="geometry changed structure"):
        _restore_cardinal_world_positions(FootprintInstance(), [])


@pytest.mark.parametrize(
    ("delta", "upright", "expected_angle", "expected_h", "expected_v"),
    [
        (90, True, 0, 3, 3),
        (89, True, 179, 1, 1),
        (-90, True, 0, 1, 1),
        (90, False, 180, 1, 1),
        (0, True, 90, 1, 1),
    ],
)
def test_sdk_rotation_matches_native_keep_upright(
    delta: int, upright: bool, expected_angle: int, expected_h: int, expected_v: int
) -> None:
    from kipy.board_types import BoardText, Field

    footprint = FootprintInstance()
    text = BoardText()
    field = Field()
    for item in (footprint.reference_field.text, footprint.value_field.text, field.text, text):
        attrs = item.attributes
        attrs.angle = 90
        attrs.keep_upright = upright
        attrs.horizontal_alignment = 1
        attrs.vertical_alignment = 1
        attrs.mirrored = True
    footprint.definition.items = [field, text]
    apply_footprint_rotation(footprint, delta)
    refreshed = FootprintInstance(proto=footprint.proto)
    for item in (
        refreshed.reference_field.text,
        refreshed.value_field.text,
        refreshed.definition.items[0].text,
        refreshed.definition.items[1],
    ):
        attrs = item.attributes
        assert expected_angle == attrs.angle
        assert expected_h == attrs.horizontal_alignment
        assert expected_v == attrs.vertical_alignment
        assert upright == attrs.keep_upright
        assert attrs.mirrored


@pytest.mark.parametrize(
    ("degrees", "expected"),
    [(37.25, (60001123, 50000129)), (-37.25, (60000176, 50001116))],
)
def test_noncardinal_rotation_rounds_world_positions_like_native(
    degrees: float, expected: tuple[int, int]
) -> None:
    from kipy.board_types import BoardSegment, Pad

    footprint = FootprintInstance()
    footprint.position = Vector2.from_xy_mm(60, 50)
    pad = Pad()
    segment = BoardSegment()
    segment.end = Vector2.from_xy_mm(62, 51)
    footprint.definition.items = [pad, segment]
    # Expected values measured with KiCad 10.0.8 native FOOTPRINT.Rotate.
    position = Vector2()
    position.x, position.y = 60000816, 50000782
    footprint.reference_field.text.position = position
    pad.position = position
    segment.start = position

    apply_footprint_rotation(footprint, degrees)

    refreshed = FootprintInstance(proto=footprint.proto)
    items = refreshed.definition.items
    for v in (
        refreshed.reference_field.text.position.proto,
        items[0].proto.position,
        items[1].proto.shape.segment.start,
    ):
        actual_position = (v.x_nm, v.y_nm)
        assert actual_position == expected


def test_noncardinal_rectangle_preserves_uuid_and_rounded_corner_geometry() -> None:
    from kipy.board_types import BoardRectangle

    footprint = FootprintInstance()
    footprint.position = Vector2.from_xy_mm(60, 50)
    rect = BoardRectangle()
    rect.proto.id.value = "a1111111-1111-4111-8111-111111111111"
    rect.top_left = Vector2.from_xy_mm(59.2, 49.5875)
    rect.bottom_right = Vector2.from_xy_mm(60.8, 50.4125)
    footprint.definition.items = [rect]

    apply_footprint_rotation(footprint, 37.25)

    polygon = FootprintInstance(proto=footprint.proto).definition.items[0]
    assert polygon.proto.shape.WhichOneof("geometry") == "polygon"
    assert polygon.proto.id.value == "a1111111-1111-4111-8111-111111111111"
    outline = polygon.proto.shape.polygon.polygons[0].outline
    assert outline.closed
    assert len(outline.nodes) == 4
    assert [(n.point.x_nm, n.point.y_nm) for n in outline.nodes] == [
        (59113515, 50155884),
        (59612882, 50812586),
        (60886485, 49844116),
        (60387118, 49187414),
    ]


def test_noncardinal_rotation_rejects_reordered_child_identities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kipy.board_types import Pad

    footprint = FootprintInstance()
    first, second = Pad(), Pad()
    first.proto.id.value = "11111111-1111-4111-8111-111111111111"
    second.proto.id.value = "22222222-2222-4222-8222-222222222222"
    first.position = Vector2.from_xy_mm(1, 2)
    second.position = Vector2.from_xy_mm(3, 4)
    footprint.definition.items = [first, second]
    original = FootprintInstance.orientation
    assert original.fset is not None

    def reorder(instance: FootprintInstance, angle: Angle) -> None:
        original.fset(instance, angle)
        instance.definition.items = list(reversed(instance.definition.items))

    monkeypatch.setattr(FootprintInstance, "orientation", property(original.fget, reorder))
    with pytest.raises(FootprintRotationError, match="geometry changed structure"):
        apply_footprint_rotation(footprint, 37.25)


def test_noncardinal_rotation_rejects_changed_polygon_topology(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kipy.board_types import BoardPolygon
    from kipy.geometry import PolygonWithHoles

    footprint = FootprintInstance()
    polygon = BoardPolygon()
    polygon.polygons.append(PolygonWithHoles())
    outline = polygon.polygons[0].proto.outline
    outline.closed = True
    for x, y in [(1, 2), (2, 3), (3, 2)]:
        outline.nodes.add().point.CopyFrom(Vector2.from_xy_mm(x, y).proto)
    footprint.definition.items = [polygon]
    original = FootprintInstance.orientation
    assert original.fset is not None

    def change_topology(instance: FootprintInstance, angle: Angle) -> None:
        original.fset(instance, angle)
        instance.definition.items[0].polygons[0].proto.outline.closed = False

    monkeypatch.setattr(FootprintInstance, "orientation", property(original.fget, change_topology))
    with pytest.raises(FootprintRotationError, match="geometry changed structure"):
        apply_footprint_rotation(footprint, 37.25)


def test_noncardinal_rotation_preserves_local_pad_geometry_and_zone_topology() -> None:
    from kipy.board_types import BoardText, Pad, Zone

    footprint = FootprintInstance()
    footprint.position = Vector2.from_xy_mm(60, 50)
    position = Vector2()
    position.x, position.y = 60000816, 50000782
    pad = Pad()
    pad.proto.id.value = "11111111-1111-4111-8111-111111111111"
    pad.position = position
    layer = pad.proto.pad_stack.copper_layers[0]
    layer.offset.x_nm, layer.offset.y_nm = 123, -456
    layer.size.x_nm, layer.size.y_nm = 2000000, 1000000
    local_shape = layer.custom_shapes.add().shape.segment
    local_shape.start.x_nm, local_shape.start.y_nm = 321, -654
    local_shape.end.x_nm, local_shape.end.y_nm = 789, 987
    local_before = layer.SerializeToString()
    zone = Zone()
    zone.proto.id.value = "22222222-2222-4222-8222-222222222222"
    for outline in (
        zone.proto.outline.polygons.add().outline,
        zone.proto.filled_polygons.add().shapes.polygons.add().outline,
    ):
        outline.closed = True
        for point in (position, Vector2.from_xy_mm(61, 52), Vector2.from_xy_mm(63, 51)):
            outline.nodes.add().point.CopyFrom(point.proto)
    text = BoardText()
    text.position = position
    text.attributes.angle = 12
    text.attributes.keep_upright = True
    text.value = "custom"
    model = Footprint3DModel()
    model.filename = "custom.step"
    model.proto.offset.x_nm = 1500000
    model_before = model.proto.SerializeToString()
    footprint.definition.items = [pad, zone, text, model]

    apply_footprint_rotation(footprint, 37.25)

    actual = FootprintInstance(proto=footprint.proto)
    p, z, t, m = actual.definition.items
    assert p.proto.id.value == pad.proto.id.value
    assert z.proto.id.value == zone.proto.id.value
    assert p.proto.pad_stack.copper_layers[0].SerializeToString() == local_before
    assert (p.proto.position.x_nm, p.proto.position.y_nm) == (60001123, 50000129)
    for outline in (
        z.proto.outline.polygons[0].outline,
        z.proto.filled_polygons[0].shapes.polygons[0].outline,
    ):
        assert outline.closed
        assert len(outline.nodes) == 3
        assert (outline.nodes[0].point.x_nm, outline.nodes[0].point.y_nm) == (
            60001123,
            50000129,
        )
    assert t.value == "custom"
    assert t.attributes.angle == pytest.approx(49.25)
    assert m.proto.SerializeToString() == model_before


def test_noncardinal_rotation_rejects_unsupported_child_before_mutation() -> None:
    footprint = FootprintInstance()
    footprint.definition.items = [object()]
    with pytest.raises(FootprintRotationError, match="Unsupported footprint child"):
        apply_footprint_rotation(footprint, 37.25)
    assert footprint.orientation.degrees == 0


def test_noncardinal_rotation_rejects_dropped_child(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kipy.board_types import Pad

    footprint = FootprintInstance()
    footprint.definition.items = [Pad()]
    original = FootprintInstance.orientation
    assert original.fset is not None

    def drop(instance: FootprintInstance, angle: Angle) -> None:
        original.fset(instance, angle)
        instance.definition.items = []

    monkeypatch.setattr(FootprintInstance, "orientation", property(original.fget, drop))
    with pytest.raises(FootprintRotationError, match="geometry changed structure"):
        apply_footprint_rotation(footprint, 37.25)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.49999999999999994, 0),
        (-0.49999999999999994, 0),
        (0.5, 1),
        (-0.5, -1),
        (1.5, 2),
        (-1.5, -2),
    ],
)
def test_native_rounding_handles_half_boundaries(value: float, expected: int) -> None:
    from kicad_mcp.pcb.footprint_transform import _native_round

    assert _native_round(value) == expected


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), -float("inf")])
@pytest.mark.parametrize("field", ["observed", "requested", "tolerance"])
def test_rotation_readback_requires_finite_values(invalid: float, field: str) -> None:
    footprint = SimpleNamespace(orientation=invalid if field == "observed" else 0.0)
    with pytest.raises(FootprintRotationError, match="finite"):
        verify_footprint_rotation(
            footprint,
            "orientation",
            invalid if field == "requested" else 0.0,
            tolerance_deg=invalid if field == "tolerance" else 0.001,
        )


def _stock_polygon_footprint(*, repeat: bool, closed: bool = True) -> FootprintInstance:
    footprint = FootprintInstance()
    footprint.id.value = "11111111-1111-4111-8111-111111111111"
    footprint.reference_field.text.value = "X2"
    footprint.position = Vector2.from_xy_mm(10, 20)
    shape = BoardPolygon()
    shape.polygons.append(PolygonWithHoles())
    outline = shape.polygons[0].proto.outline
    outline.closed = closed
    points = [(10, 20), (11, 20), (11, 21)]
    if repeat:
        points.append(points[0])
    for x, y in points:
        outline.nodes.add().point.CopyFrom(Vector2.from_xy_mm(x, y).proto)
    footprint.definition.items = [shape]
    return footprint


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize(
    "tool", ["pcb_move_footprint", "pcb_move_component", "pcb_place_component"]
)
async def test_changed_pose_refuses_known_lossy_closed_polygon(
    mock_board: object, tool: str
) -> None:
    footprint = _stock_polygon_footprint(repeat=True)
    before = footprint.proto.SerializeToString(deterministic=True)
    mock_board.get_footprints.return_value = [footprint]
    result = await call_tool_text(
        build_server("full"),
        tool,
        {"reference": "X2", "x_mm": 12.0, "y_mm": 20.0, "rotation_deg": 90.0},
    )
    assert "repeated closing vertex" in result
    assert "no changes" in result.lower()
    mock_board.update_items.assert_not_called()
    assert footprint.proto.SerializeToString(deterministic=True) == before


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize(
    ("repeat", "closed", "x_mm"), [(True, True, 10.0), (False, True, 12.0), (True, False, 12.0)]
)
async def test_polygon_guard_does_not_block_unaffected_poses(
    mock_board: object, repeat: bool, closed: bool, x_mm: float
) -> None:
    footprint = _stock_polygon_footprint(repeat=repeat, closed=closed)
    mock_board.get_footprints.return_value = [footprint]
    result = await call_tool_text(
        build_server("full"),
        "pcb_move_footprint",
        {"reference": "X2", "x_mm": x_mm, "y_mm": 20.0},
    )
    if x_mm == 10.0:
        assert "no changes" in result.lower()
        mock_board.update_items.assert_not_called()
    else:
        assert "Moved footprint" in result
        mock_board.update_items.assert_called_once()


@pytest.mark.parametrize("action", ["restore_tag", "restore_children"])
def test_layer_repair_refuses_lossy_polygon_before_any_native_change(
    mock_board: object, action: str
) -> None:
    from typing import cast

    from kicad_mcp.tools.pcb import _FootprintSideAction

    footprint = _stock_polygon_footprint(repeat=True)
    before = footprint.proto.SerializeToString(deterministic=True)
    with pytest.raises(FootprintRotationError, match="repeated closing vertex"):
        _mutate_footprint_side(
            mock_board, footprint, int(BoardLayer.BL_B_Cu), cast(_FootprintSideAction, action)
        )
    mock_board.flip_items.assert_not_called()
    mock_board.update_items.assert_not_called()
    assert footprint.proto.SerializeToString(deterministic=True) == before


def test_polygon_guard_also_checks_closed_holes() -> None:
    footprint = _stock_polygon_footprint(repeat=False)
    shape = footprint.definition.items[0]
    assert isinstance(shape, BoardPolygon)
    hole = shape.polygons[0].proto.holes.add()
    hole.closed = True
    for x, y in [(10, 20), (11, 20), (11, 21), (10, 20)]:
        hole.nodes.add().point.CopyFrom(Vector2.from_xy_mm(x, y).proto)
    with pytest.raises(FootprintRotationError, match="repeated closing vertex"):
        reject_lossy_polygon_resubmission(footprint)


def test_rotation_readback_rejects_negative_tolerance() -> None:
    with pytest.raises(FootprintRotationError, match="nonnegative tolerance"):
        verify_footprint_rotation(
            SimpleNamespace(orientation=0.0), "orientation", 0.0, tolerance_deg=-0.001
        )
