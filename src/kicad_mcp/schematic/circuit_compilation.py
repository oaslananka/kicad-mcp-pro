"""FastMCP-independent schematic circuit compilation services."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from ..errors import ToolValidationError
from ..file_formats import GENERATED_SEXPR_DIALECT_VERSION, GeneratedFormatUpgradeResult
from ..models.schematic import AddLabelInput, AddSymbolInput, AddWireInput, PowerSymbolInput
from .instance_paths import InstancePathFor, instance_path_kwargs, no_instance_path
from .references import PowerReferenceAllocator, UsedReferences


@dataclass(frozen=True)
class PreparedCircuitInputs:
    """Validated and generated inputs produced by the legacy compilation planner."""

    symbols: list[AddSymbolInput]
    powers: list[PowerSymbolInput]
    labels: list[AddLabelInput]
    wires: list[AddWireInput]
    nets: list[dict[str, Any]]
    generated_wires: list[dict[str, float | bool]]
    unresolved_nets: list[dict[str, Any]]
    resolution_stats: dict[str, int]
    chosen_paper: str


class PrepareInputs(Protocol):
    def __call__(
        self,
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
    ) -> PreparedCircuitInputs: ...


class RenderReport(Protocol):
    def __call__(
        self,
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
    ) -> str: ...


class PlaceSymbolBlock(Protocol):
    def __call__(
        self,
        *,
        lib_id: str,
        x: float,
        y: float,
        reference: str,
        value: str,
        footprint: str = "",
        rotation: int = 0,
        unit: int = 1,
        project_name: str,
        root_uuid: str,
        properties: dict[str, str] | None = None,
        instance_path: str = "",
    ) -> str: ...


class LabelBlock(Protocol):
    def __call__(
        self,
        name: str,
        x: float,
        y: float,
        rotation: int,
        *,
        global_label: bool,
        shape: str | None,
        kind: str | None,
        justify: str | None = None,
    ) -> str: ...


def _connector_value_review(symbols: list[AddSymbolInput]) -> list[str]:
    """Flag possible function-only Values without judging or changing part identity."""
    candidates = [
        symbol
        for symbol in symbols
        if symbol.library == "Connector_Generic" and symbol.value != symbol.symbol_name
    ]
    if not candidates:
        return []
    references = ", ".join(
        f"{symbol.reference!r} (library Value {symbol.symbol_name!r})" for symbol in candidates[:8]
    )
    if len(candidates) > 8:
        references += f", and {len(candidates) - 8} more"
    return [
        f"Value review (advisory): {references}. "
        "For generic connectors, keep the library Value or an intentional part number. "
        "Put interface roles in net labels or a separate explanatory field. "
        "Review the supplied Values; no automatic replacement is performed."
    ]


@dataclass(frozen=True)
class SchematicCircuitCompilationService:
    """Analyze net compilation and generate complete schematic documents."""

    active_schematic_file: Callable[[], Path]
    project_name: Callable[[], str]
    snapshot_before_replace: Callable[[Path], tuple[int, int, Path | None]]
    read_sheet_paper: Callable[[Path], str]
    read_sheet_paper_declaration: Callable[[Path], str]
    prepare_inputs: PrepareInputs
    render_report: RenderReport
    paper_sizes: Mapping[str, object]
    new_uuid: Callable[[], str]
    load_lib_symbol: Callable[[str, str], str | None]
    snap_point: Callable[[float, float, bool], tuple[float, float]]
    place_symbol_block: PlaceSymbolBlock
    wire_block: Callable[[float, float, float, float], str]
    snap_line: Callable[[float, float, float, float, bool], tuple[float, float, float, float]]
    label_block: LabelBlock
    normalize_connectivity: Callable[[str], str]
    validate_schematic_text: Callable[[str], None]
    transactional_write: Callable[[str, Path, bool], None]
    upgrade_schematic: Callable[[Path], GeneratedFormatUpgradeResult]
    reload_schematic: Callable[[], str]
    warn_unresolved: Callable[[dict[str, Any]], None]
    instance_path_for: InstancePathFor = no_instance_path
    #: References already used in the project; ``None`` numbers each build from 1.
    used_references: UsedReferences | None = None
    place_visible_fields: Callable[[str], str] | None = None

    def analyze(
        self,
        symbols: list[dict[str, Any]] | None = None,
        wires: list[dict[str, Any]] | None = None,
        labels: list[dict[str, Any]] | None = None,
        power_symbols: list[dict[str, Any]] | None = None,
        nets: list[dict[str, Any]] | None = None,
        snap_to_grid: bool = True,
        auto_layout: bool = False,
        unsafe_routed_wires: bool = False,
    ) -> str:
        """Preview how structured inputs resolve to terminals or routed wires."""
        prepared = self.prepare_inputs(
            symbols=symbols,
            wires=wires,
            labels=labels,
            power_symbols=power_symbols,
            nets=nets,
            snap_to_grid=snap_to_grid,
            auto_layout=auto_layout,
            unsafe_routed_wires=unsafe_routed_wires,
        )
        report = self.render_report(
            symbols=prepared.symbols,
            powers=prepared.powers,
            labels=prepared.labels,
            explicit_wires=len(prepared.wires) - len(prepared.generated_wires),
            nets=prepared.nets,
            generated_wires=prepared.generated_wires,
            unresolved_nets=prepared.unresolved_nets,
            resolution_stats=prepared.resolution_stats,
            auto_layout=auto_layout,
            terminalized=not unsafe_routed_wires,
        )
        return "\n".join([report, *_connector_value_review(prepared.symbols)])

    def _check_unresolved_nets(self, prepared: PreparedCircuitInputs) -> None:
        if prepared.unresolved_nets:
            self.warn_unresolved(
                {
                    "generated_wire_count": len(prepared.generated_wires),
                    "unresolved_net_count": len(prepared.unresolved_nets),
                    "unresolved_nets": prepared.unresolved_nets[:10],
                }
            )
        if prepared.nets and not prepared.generated_wires and not prepared.wires:
            examples = "; ".join(
                (
                    f"{item['name']} "
                    f"(resolved {item['resolved_count']}/{item['endpoint_count']}, "
                    f"missing: {', '.join(item['unresolved_endpoints']) or 'all'})"
                )
                for item in prepared.unresolved_nets[:5]
            )
            raise ValueError(
                "Netlist-aware auto-layout could not generate any safe terminal stubs. "
                "The provided nets did not resolve to collision-safe pin endpoints. "
                "Use `sch_analyze_net_compilation()` to inspect unresolved nets, or "
                "provide explicit reference+pin endpoints / explicit wires. "
                f"Examples: {examples or 'no endpoints were routable'}. "
                f"Alias matches: {prepared.resolution_stats['pin_alias_resolutions']}."
            )

    def _collect_lib_symbols_section(self, prepared: PreparedCircuitInputs) -> str:
        library_definitions: set[str] = set()
        library_content: list[str] = []
        requested = [(symbol.library, symbol.symbol_name) for symbol in prepared.symbols]
        requested.extend(("power", power.name) for power in prepared.powers)
        for library, name in requested:
            key = f"{library}:{name}"
            if key in library_definitions:
                continue
            lib_def = self.load_lib_symbol(library, name)
            if not lib_def:
                raise ToolValidationError(
                    f"Cannot embed symbol '{key}': library definition unavailable. "
                    "Verify the configured symbol library before replacing the schematic."
                )
            library_content.append(lib_def)
            library_definitions.add(key)
        library_section = "\t(lib_symbols\n"
        for lib_def in library_content:
            library_section += "\n".join("\t" + line for line in lib_def.splitlines()) + "\n"
        library_section += "\t)"
        return library_section

    def _collect_schematic_elements(
        self,
        prepared: PreparedCircuitInputs,
        snap_to_grid: bool,
        project_name: str,
        root_uuid: str,
        instance_path: str = "",
        allocate_power_reference: Callable[[str], str] | None = None,
    ) -> list[str]:
        elements: list[str] = []
        for symbol in prepared.symbols:
            sx, sy = self.snap_point(symbol.x_mm, symbol.y_mm, snap_to_grid and symbol.snap_to_grid)
            elements.append(
                self.place_symbol_block(
                    lib_id=f"{symbol.library}:{symbol.symbol_name}",
                    x=sx,
                    y=sy,
                    reference=symbol.reference,
                    value=symbol.value,
                    footprint=symbol.footprint,
                    rotation=symbol.rotation,
                    unit=symbol.unit,
                    project_name=project_name,
                    root_uuid=root_uuid,
                    properties=symbol.properties,
                    **instance_path_kwargs(instance_path),
                )
            )
        for index, power in enumerate(prepared.powers, start=1):
            px, py = self.snap_point(power.x_mm, power.y_mm, snap_to_grid and power.snap_to_grid)
            elements.append(
                self.place_symbol_block(
                    lib_id=f"power:{power.name}",
                    x=px,
                    y=py,
                    reference=(
                        allocate_power_reference(power.name)
                        if allocate_power_reference is not None
                        else f"#PWR{index:03d}"
                    ),
                    value=power.name,
                    rotation=power.rotation,
                    project_name=project_name,
                    root_uuid=root_uuid,
                    **instance_path_kwargs(instance_path),
                )
            )
        for wire in prepared.wires:
            elements.append(
                self.wire_block(
                    *self.snap_line(
                        wire.x1_mm,
                        wire.y1_mm,
                        wire.x2_mm,
                        wire.y2_mm,
                        snap_to_grid and wire.snap_to_grid,
                    )
                )
            )
        for label in prepared.labels:
            lx, ly = self.snap_point(label.x_mm, label.y_mm, snap_to_grid and label.snap_to_grid)
            if label.justify is None:
                # No request: keep the builder's default (and older injected emitters).
                block = self.label_block(
                    label.name,
                    lx,
                    ly,
                    label.rotation,
                    global_label=label.global_label,
                    shape=label.shape,
                    kind=label.kind,
                )
            else:
                block = self.label_block(
                    label.name,
                    lx,
                    ly,
                    label.rotation,
                    global_label=label.global_label,
                    shape=label.shape,
                    kind=label.kind,
                    justify=label.justify,
                )
            elements.append(block)
        return elements

    def _compile_build_notes(
        self,
        *,
        prepared: PreparedCircuitInputs,
        removed_symbols: int,
        removed_labels: int,
        backup_path: Path | None,
        format_upgrade: GeneratedFormatUpgradeResult,
        auto_layout: bool,
        unsafe_routed_wires: bool,
    ) -> list[str]:
        written_symbols = len(prepared.symbols) + len(prepared.powers)
        written_labels = len(prepared.labels)
        summary = (
            f"Sheet replaced: removed {removed_symbols} symbol(s) and "
            f"{removed_labels} label(s), wrote {written_symbols} symbol(s) and "
            f"{written_labels} label(s)."
        )
        if backup_path is not None:
            summary += f" Backup of the previous sheet: {backup_path}."
        notes: list[str] = [summary]
        notes.extend(_connector_value_review(prepared.symbols))
        if not format_upgrade.upgraded:
            notes.append(
                "Format note: kept repository writer dialect; "
                f"KiCad migration was unavailable ({format_upgrade.detail})."
            )
        if auto_layout:
            notes.append("Applied auto-layout to schematic symbols.")
        if prepared.nets:
            if unsafe_routed_wires:
                notes.append(
                    f"Generated {len(prepared.generated_wires)} routed wire segment(s) in "
                    "unsafe routed mode — these can short by crossing geometry; "
                    "prefer the default terminal strategy."
                )
            else:
                notes.append(
                    f"Generated {len(prepared.generated_wires)} collision-safe terminal "
                    "stub(s); nets connect by name."
                )
            if prepared.unresolved_nets:
                names = ", ".join(str(item["name"]) for item in prepared.unresolved_nets[:8])
                more = " …" if len(prepared.unresolved_nets) > 8 else ""
                notes.append(
                    f"WARNING: {len(prepared.unresolved_nets)} net(s) could not be "
                    f"terminalized safely and were left unconnected: {names}{more}. "
                    "Use sch_analyze_net_compilation() for per-endpoint details."
                )
        return notes

    def build(
        self,
        symbols: list[dict[str, Any]] | None = None,
        wires: list[dict[str, Any]] | None = None,
        labels: list[dict[str, Any]] | None = None,
        power_symbols: list[dict[str, Any]] | None = None,
        nets: list[dict[str, Any]] | None = None,
        snap_to_grid: bool = True,
        auto_layout: bool = False,
        unsafe_routed_wires: bool = False,
        max_paper: str = "A3",
    ) -> str:
        """Build and replace the active schematic from structured circuit inputs."""
        schematic_file = self.active_schematic_file()
        removed_symbols, removed_labels, backup_path = self.snapshot_before_replace(schematic_file)
        start_paper = self.read_sheet_paper(schematic_file)
        prepared = self.prepare_inputs(
            symbols=symbols,
            wires=wires,
            labels=labels,
            power_symbols=power_symbols,
            nets=nets,
            snap_to_grid=snap_to_grid,
            auto_layout=auto_layout,
            unsafe_routed_wires=unsafe_routed_wires,
            paper=start_paper,
            max_paper=max_paper,
        )
        self._check_unresolved_nets(prepared)

        paper_declaration = self.read_sheet_paper_declaration(schematic_file)
        if (
            auto_layout
            and prepared.chosen_paper != start_paper
            and prepared.chosen_paper in self.paper_sizes
        ):
            paper_declaration = f'(paper "{prepared.chosen_paper}")'
        root_uuid = self.new_uuid()
        project_name = self.project_name()
        library_section = self._collect_lib_symbols_section(prepared)
        # Preserve the root-to-child instance path and project-wide power references.
        hierarchical_path = self.instance_path_for(schematic_file) or ""
        instance_path = hierarchical_path if hierarchical_path.count("/") > 1 else ""
        allocator = (
            PowerReferenceAllocator(self.used_references(schematic_file, False))
            if self.used_references is not None
            else None
        )
        elements = self._collect_schematic_elements(
            prepared,
            snap_to_grid,
            project_name,
            root_uuid,
            instance_path,
            allocator.allocate if allocator is not None else None,
        )

        content = (
            "(kicad_sch\n"
            f"\t(version {GENERATED_SEXPR_DIALECT_VERSION})\n"
            '\t(generator "kicad-mcp-pro")\n'
            f'\t(uuid "{root_uuid}")\n'
            f"\t{paper_declaration}\n"
            f"{library_section}\n"
            + "\n".join(elements)
            + (
                "\n\t(sheet_instances\n"
                '\t\t(path "/"\n'
                '\t\t\t(page "1")\n'
                "\t\t)\n"
                "\t)\n"
                "\t(embedded_fonts no)\n"
                ")\n"
            )
        )
        if wires and self.place_visible_fields is not None:
            content = self.place_visible_fields(content)
        content = self.normalize_connectivity(content)
        self.validate_schematic_text(content)
        self.transactional_write(content, schematic_file, True)
        format_upgrade = self.upgrade_schematic(schematic_file)
        result = self.reload_schematic()
        notes = self._compile_build_notes(
            prepared=prepared,
            removed_symbols=removed_symbols,
            removed_labels=removed_labels,
            backup_path=backup_path,
            format_upgrade=format_upgrade,
            auto_layout=auto_layout,
            unsafe_routed_wires=unsafe_routed_wires,
        )
        if notes:
            return result + "\n" + "\n".join(notes)
        return result
