"""FastMCP-free BOM export behavior."""

from __future__ import annotations

import csv
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..models.export import ExportBOMInput
from .output_safety import safe_export_file

type GetSchFile = Callable[[], Path]
type EnsureOutputDir = Callable[[], Path]
type ActiveVariantArgs = Callable[[str | None], list[str]]
type RunCliVariants = Callable[[list[list[str]]], tuple[int, str, str]]
type ReadPreview = Callable[[Path], str]
type ProjectSchematicFiles = Callable[[], list[Path]]
type SchematicComponentRows = Callable[[], list[dict[str, str]]]

ASSEMBLY_BOM_COLUMNS = (
    "Refs",
    "Value",
    "Footprint",
    "Qty",
    "DNP",
    "LCSC",
    "LCSC Part",
    "MPN",
    "Manufacturer Part Number",
    "Manufacturer",
    "MFR",
)
_ASSEMBLY_BOM_FIELDS = (
    "Reference",
    "Value",
    "Footprint",
    "QUANTITY",
    "DNP",
    *ASSEMBLY_BOM_COLUMNS[5:],
)

BOM_FIELDNAMES = [
    "reference",
    "value",
    "footprint",
    "lib_id",
    "lcsc",
    "mpn",
    "manufacturer",
    "populate",
]


@dataclass(frozen=True)
class ExportBomService:
    """Export BOM data through injected project and CLI seams."""

    get_sch_file: GetSchFile
    ensure_output_dir: EnsureOutputDir
    active_variant_args: ActiveVariantArgs
    run_cli_variants: RunCliVariants
    read_preview: ReadPreview
    project_schematic_files: ProjectSchematicFiles
    schematic_component_rows: SchematicComponentRows

    def _consolidated_bom(self, out_file: Path) -> str | None:
        try:
            schematic_files = self.project_schematic_files()
            if len(schematic_files) <= 1:
                return None
            rows = self.schematic_component_rows()
            with out_file.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=BOM_FIELDNAMES)
                writer.writeheader()
                writer.writerows(rows)
            return (
                f"BOM exported to {out_file}\n"
                f"Consolidated {len(rows)} reference(s) from "
                f"{len(schematic_files)} schematic files.\n\n"
                f"{self.read_preview(out_file)}"
            )
        except (OSError, ValueError, RuntimeError) as exc:
            return f"BOM export failed: {exc}"

    def export(
        self, format_name: str = "csv", variant_name: str | None = None, *, assembly: bool = False
    ) -> str:
        """Export a BOM while preserving consolidation and CLI fallback behavior."""
        payload = ExportBOMInput(format=format_name)
        if assembly and payload.format != "csv":
            raise ValueError("Manufacturing assembly requires CSV BOM output.")
        sch_file = self.get_sch_file()
        out_dir = self.ensure_output_dir()
        suffix = "csv" if payload.format == "csv" else "xml"
        out_file = out_dir / f"bom.{suffix}"
        if not safe_export_file(out_file):
            return "BOM export failed: unsafe output destination."

        variant_args = self.active_variant_args(variant_name)
        if payload.format == "csv" and not variant_args and not assembly:
            consolidated = self._consolidated_bom(out_file)
            if consolidated is not None:
                return consolidated

        assembly_args = (
            [
                "--exclude-dnp",
                "--fields",
                ",".join(_ASSEMBLY_BOM_FIELDS),
                "--labels",
                ",".join(ASSEMBLY_BOM_COLUMNS),
                "--group-by",
                "",
                "--ref-delimiter",
                ",",
                "--ref-range-delimiter",
                "",
            ]
            if assembly
            else []
        )
        commands = [
            [
                "sch",
                "export",
                "bom",
                *variant_args,
                *assembly_args,
                "--output",
                str(out_file),
                "--format-preset",
                "CSV",
                str(sch_file),
            ],
            [
                "sch",
                "export",
                "bom",
                *variant_args,
                *assembly_args,
                "--input",
                str(sch_file),
                "--output",
                str(out_file),
                "--format-preset",
                "CSV",
            ],
        ]
        if not variant_args and not assembly:
            commands.append(
                ["sch", "export", "python-bom", "--output", str(out_file), str(sch_file)]
            )
        code, _stdout, stderr = self.run_cli_variants(commands)
        if code != 0:
            return f"BOM export failed: {stderr or 'unknown error'}"
        if not safe_export_file(out_file):
            return "BOM export failed: unsafe output artifact."
        return f"BOM exported to {out_file}\n\n{self.read_preview(out_file)}"
