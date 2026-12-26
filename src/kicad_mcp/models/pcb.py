"""Pydantic models for PCB operations."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

LayerName = Literal[
    "F_Cu",
    "B_Cu",
    "In1_Cu",
    "In2_Cu",
    "In3_Cu",
    "In4_Cu",
    "In5_Cu",
    "In6_Cu",
    "In7_Cu",
    "In8_Cu",
    "F_SilkS",
    "B_SilkS",
    "F_Mask",
    "B_Mask",
    "F_Fab",
    "B_Fab",
    "F_CrtYd",
    "B_CrtYd",
    "Edge_Cuts",
    "Dwgs_User",
    "Cmts_User",
    "Eco1_User",
    "Eco2_User",
]
PlacementStrategy = Literal["cluster", "linear", "star"]
PlacementSide = Literal["same", "opposite"]
AlignAxis = Literal["x", "y"]
KeepoutRule = Literal[
    "no_tracks",
    "no_vias",
    "no_copper",
    "no_pads",
    "no_footprints",
]
MountingHolePattern = Literal["corners", "top_bottom", "left_right"]
CoordMM = Annotated[
    float,
    Field(ge=-2000.0, le=2000.0, description="Coordinate in millimeters."),
]


def _default_keepout_rules() -> list[KeepoutRule]:
    return ["no_tracks", "no_vias", "no_copper"]


WidthMM = Annotated[
    float,
    Field(gt=0.0, le=10.0, description="Width in millimeters."),
]


class PhysicalPadSelector(BaseModel):
    """One native pad identity, qualified by its user-visible pad number."""

    model_config = ConfigDict(extra="forbid")
    number: str = Field(min_length=1, max_length=128)
    uuid: str = Field(min_length=1, max_length=128)


class AddTrackInput(BaseModel):
    """Track insertion parameters."""

    x1_mm: CoordMM = Field(description="Start X coordinate in mm.")
    y1_mm: CoordMM = Field(description="Start Y coordinate in mm.")
    x2_mm: CoordMM = Field(description="End X coordinate in mm.")
    y2_mm: CoordMM = Field(description="End Y coordinate in mm.")
    layer: LayerName = Field(default="F_Cu", description="Target PCB layer.")
    width_mm: WidthMM = Field(default=0.25, description="Track width in mm.")
    net_name: str = Field(default="", description="Optional net name.")


class BulkTrackItem(BaseModel):
    """Single item for bulk track insertion."""

    x1: CoordMM
    y1: CoordMM
    x2: CoordMM
    y2: CoordMM
    layer: LayerName = "F_Cu"
    width: WidthMM = 0.25
    net: str = ""


class AddViaInput(BaseModel):
    """Via insertion parameters."""

    x_mm: CoordMM
    y_mm: CoordMM
    diameter_mm: WidthMM = Field(default=0.8)
    drill_mm: WidthMM = Field(default=0.4)
    net_name: str = Field(default="")
    via_type: Literal["through", "blind", "micro"] = Field(default="through")


class AddSegmentInput(BaseModel):
    """Segment graphic insertion parameters."""

    x1_mm: CoordMM
    y1_mm: CoordMM
    x2_mm: CoordMM
    y2_mm: CoordMM
    layer: LayerName = Field(default="Edge_Cuts")
    width_mm: WidthMM = Field(default=0.05)


class AddCircleInput(BaseModel):
    """Circle graphic insertion parameters."""

    cx_mm: CoordMM = Field(description="Center X in mm.")
    cy_mm: CoordMM = Field(description="Center Y in mm.")
    radius_mm: float = Field(gt=0.0, le=500.0, description="Radius in mm.")
    layer: LayerName = Field(default="Edge_Cuts")
    width_mm: WidthMM = Field(default=0.05)


class AddRectangleInput(BaseModel):
    """Rectangle graphic insertion parameters."""

    x1_mm: CoordMM
    y1_mm: CoordMM
    x2_mm: CoordMM
    y2_mm: CoordMM
    layer: LayerName = Field(default="Edge_Cuts")
    width_mm: WidthMM = Field(default=0.05)


class ZoneCornerInput(BaseModel):
    """Single polygon corner for copper zone placement."""

    x_mm: CoordMM
    y_mm: CoordMM


ZoneCorners = Annotated[list[ZoneCornerInput], Field(min_length=3, max_length=128)]


class AddZoneInput(BaseModel):
    """Copper zone placement parameters."""

    net_name: str = Field(min_length=1, max_length=240)
    layer: LayerName = Field(default="F_Cu")
    corners: ZoneCorners
    clearance_mm: WidthMM = Field(default=0.3)
    min_width_mm: WidthMM = Field(default=0.25)
    thermal_relief: bool = Field(default=True)
    thermal_gap_mm: WidthMM = Field(default=0.5)
    thermal_bridge_width_mm: WidthMM = Field(default=0.5)
    priority: int = Field(default=0, ge=0, le=255)
    name: str = Field(default="", max_length=120)


class AddTextInput(BaseModel):
    """Board text insertion parameters."""

    text: str = Field(min_length=1, max_length=1000)
    x_mm: CoordMM
    y_mm: CoordMM
    layer: LayerName = Field(default="F_SilkS")
    size_mm: float = Field(default=1.0, gt=0.0, le=50.0)
    rotation_deg: float = Field(default=0.0, ge=-360.0, le=360.0)
    bold: bool = Field(default=False)
    italic: bool = Field(default=False)


class SetBoardOutlineInput(BaseModel):
    """Board outline parameters."""

    width_mm: float = Field(gt=0.0, le=2000.0)
    height_mm: float = Field(gt=0.0, le=2000.0)
    origin_x_mm: CoordMM = 0.0
    origin_y_mm: CoordMM = 0.0
    corner_radius_mm: float = Field(default=0.0, ge=0.0, le=1000.0)

    @model_validator(mode="after")
    def _corner_radius_fits(self) -> SetBoardOutlineInput:
        limit = min(self.width_mm, self.height_mm) / 2
        if self.corner_radius_mm > limit:
            raise ValueError(
                f"corner_radius_mm ({self.corner_radius_mm:g}) must not exceed half the "
                f"shorter side ({limit:g} mm)."
            )
        return self


class SyncPcbFromSchematicInput(BaseModel):
    """File-based PCB footprint sync parameters."""

    origin_x_mm: CoordMM = Field(default=20.0)
    origin_y_mm: CoordMM = Field(default=20.0)
    scale_x: float = Field(default=1.0, gt=0.1, le=20.0)
    scale_y: float = Field(default=1.0, gt=0.1, le=20.0)
    grid_mm: float = Field(default=2.54, gt=0.01, le=50.0)
    allow_open_board: bool = Field(default=False)
    use_net_names: bool = Field(default=True)
    replace_mismatched: bool = Field(default=False)
    force: bool = Field(default=False)
    auto_place: bool = Field(default=True)
    update_pad_nets: bool = Field(default=False)


class AutoPlaceBySchematicInput(BaseModel):
    """Auto-placement parameters derived from schematic references."""

    strategy: PlacementStrategy = Field(default="cluster")
    origin_x_mm: CoordMM = Field(default=20.0)
    origin_y_mm: CoordMM = Field(default=20.0)
    scale_x: float = Field(default=1.0, gt=0.1, le=20.0)
    scale_y: float = Field(default=1.0, gt=0.1, le=20.0)
    grid_mm: float = Field(default=2.54, gt=0.01, le=50.0)
    allow_open_board: bool = Field(default=False)
    sync_missing: bool = Field(default=True)


class PlaceDecouplingCapsInput(BaseModel):
    """Decoupling capacitor placement parameters."""

    ic_ref: str = Field(min_length=1)
    cap_refs: list[str] = Field(min_length=1)
    side: PlacementSide = Field(default="same")
    max_distance_mm: float = Field(default=2.0, gt=0.0, le=25.0)
    grid_mm: float = Field(default=1.27, gt=0.01, le=25.0)
    allow_open_board: bool = Field(default=False)


class GroupFootprintsInput(BaseModel):
    """Functional grouping layout parameters."""

    groups: dict[str, list[str]] = Field(min_length=1)
    origin_x_mm: CoordMM = Field(default=20.0)
    origin_y_mm: CoordMM = Field(default=20.0)
    group_spacing_mm: float = Field(default=20.0, gt=0.1, le=200.0)
    item_spacing_mm: float = Field(default=5.08, gt=0.1, le=100.0)
    grid_mm: float = Field(default=1.27, gt=0.01, le=25.0)
    allow_open_board: bool = Field(default=False)


class AlignFootprintsInput(BaseModel):
    """Axis alignment parameters."""

    refs: list[str] = Field(min_length=2)
    axis: AlignAxis = Field(default="x")
    spacing_mm: float = Field(default=2.54, ge=0.0, le=100.0)
    allow_open_board: bool = Field(default=False)


class FootprintPlacementInput(BaseModel):
    """Exact board position of one footprint; omit the rotation to keep it."""

    model_config = ConfigDict(extra="forbid")

    reference: str = Field(min_length=1, max_length=80)
    x_mm: CoordMM
    y_mm: CoordMM
    rotation_deg: int | None = Field(default=None, ge=-360, le=360)


class PlaceFootprintsInput(BaseModel):
    """Exact placement parameters for one or more footprints."""

    placements: list[FootprintPlacementInput] = Field(min_length=1, max_length=200)
    allow_open_board: bool = Field(default=False)


class KeepoutZoneInput(BaseModel):
    """Keepout zone placement parameters."""

    x_mm: CoordMM
    y_mm: CoordMM
    w_mm: float = Field(gt=0.1, le=2000.0)
    h_mm: float = Field(gt=0.1, le=2000.0)
    rules: list[KeepoutRule] = Field(default_factory=_default_keepout_rules)
    name: str = Field(default="MCP_Keepout", min_length=1, max_length=100)


class SetDesignRulesInput(BaseModel):
    """Board-level design rule defaults."""

    min_trace_width_mm: WidthMM = Field(default=0.15)
    min_clearance_mm: WidthMM = Field(default=0.15)
    min_via_drill_mm: WidthMM = Field(default=0.3)
    min_via_diameter_mm: WidthMM = Field(default=0.6)
    min_annular_ring_mm: WidthMM = Field(default=0.13)
    min_hole_to_hole_mm: WidthMM = Field(default=0.25)


class AddMountingHolesInput(BaseModel):
    """Mounting-hole placement parameters."""

    diameter_mm: float = Field(default=3.2, gt=0.1, le=20.0)
    clearance_mm: float = Field(default=6.35, gt=0.0, le=50.0)
    pattern: MountingHolePattern = Field(default="corners")
    margin_mm: float = Field(default=3.0, ge=0.0, le=100.0)
    allow_open_board: bool = Field(default=False)
    keepout: bool = Field(default=False)
    keepout_allow_pours: bool = Field(default=True)
    hole_clearance_mm: float | None = Field(default=None, ge=0.0, le=10.0)


class AddFiducialMarksInput(BaseModel):
    """Fiducial placement parameters."""

    count: int = Field(default=3, ge=1, le=6)
    diameter_mm: float = Field(default=1.0, gt=0.1, le=10.0)
    margin_mm: float = Field(default=2.0, ge=0.0, le=50.0)
    allow_open_board: bool = Field(default=False)


class AddTeardropsInput(BaseModel):
    """Teardrop generation parameters."""

    net_classes: list[str] | None = Field(default=None)
    length_ratio: float = Field(default=1.4, ge=0.5, le=4.0)
    width_ratio: float = Field(default=1.2, ge=0.5, le=4.0)
    max_count: int = Field(default=100, ge=1, le=500)


class StackupLayerSpec(BaseModel):
    """Single layer description for file-backed stackup editing."""

    name: str = Field(min_length=1, max_length=50)
    type: str = Field(default="signal", min_length=1, max_length=50)
    thickness_mm: float = Field(gt=0.0, le=10.0)
    material: str = Field(default="Copper", min_length=1, max_length=50)
    epsilon_r: float | None = Field(default=None, gt=1.0, le=20.0)
    loss_tangent: float | None = Field(default=None, ge=0.0, le=1.0)


KeepoutLayerIntent = Literal["all_copper", "fixed_layers"]
KeepoutLayerIntents = dict[str, KeepoutLayerIntent]


class SetStackupInput(BaseModel):
    """Stackup programming parameters."""

    layers: list[StackupLayerSpec] = Field(min_length=2, max_length=64)
    keepout_layer_intents: KeepoutLayerIntents = Field(default_factory=dict, max_length=256)


class LayerViaInput(BaseModel):
    """Blind or microvia creation parameters."""

    x_mm: CoordMM
    y_mm: CoordMM
    from_layer: LayerName
    to_layer: LayerName
    drill_mm: WidthMM = Field(default=0.2)
    diameter_mm: WidthMM = Field(default=0.45)
    net_name: str = Field(default="")


class ImpedanceForTraceInput(BaseModel):
    """Single-ended impedance lookup parameters for an existing stackup."""

    width_mm: WidthMM
    layer_name: LayerName


class CreepageCheckInput(BaseModel):
    """Creepage review parameters."""

    voltage_v: float = Field(gt=0.0, le=5000.0)
    pollution_degree: int = Field(default=2, ge=1, le=4)
    material_group: int = Field(default=3, ge=1, le=4)
