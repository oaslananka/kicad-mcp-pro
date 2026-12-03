"""Export safety contracts: reject unsafe destinations before side effects."""

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp.export.board_stats import ExportBoardStatsService
from kicad_mcp.export.bom import ExportBomService
from kicad_mcp.export.drill import ExportDrillService
from kicad_mcp.export.gerber import ExportGerberService
from kicad_mcp.export.netlist import ExportNetlistService
from kicad_mcp.export.pcb_3d_pdf import ExportPcb3dPdfService
from kicad_mcp.export.pcb_file_formats import ExportPcbFileFormatsService
from kicad_mcp.export.pcb_manufacturing_outputs import ExportPcbManufacturingOutputsService
from kicad_mcp.export.pcb_pdf import ExportPcbPdfService
from kicad_mcp.export.pcb_vector import ExportPcbVectorService
from kicad_mcp.export.sch_pdf import ExportSchPdfService
from kicad_mcp.export.sch_python_bom import ExportSchPythonBomService
from kicad_mcp.export.sch_vector import ExportSchVectorService


@pytest.fixture
def exports(tmp_path: Path) -> tuple[Path, list[tuple[object, ...]], dict[str, Callable[[], str]]]:
    """Use actual services with a side-effect-free CLI seam."""
    root = tmp_path / "output"
    root.mkdir()
    calls: list[tuple[object, ...]] = []

    def cli(*args: object) -> tuple[int, str, str]:
        calls.append(args)
        return 0, "", ""

    def directory(subdir=None):
        path = root / subdir if subdir else root
        path.mkdir(exist_ok=True, parents=True)
        return path

    def resolve(subdir, raw_name, *, default_name):
        return directory(subdir) / (raw_name or default_name)

    pcb = lambda: tmp_path / "demo.kicad_pcb"  # noqa: E731
    sch = lambda: tmp_path / "demo.kicad_sch"  # noqa: E731
    variant = lambda *args: []  # noqa: E731
    preview = lambda path: "preview"  # noqa: E731
    formatter = lambda paths, heading: heading  # noqa: E731
    caps = lambda: SimpleNamespace(  # noqa: E731
        position_command="pos",
        supports_ipc2581=True,
        supports_odb_export=True,
        supports_svg=True,
        supports_dxf=True,
    )
    stats = ExportBoardStatsService(pcb, directory, cli, preview)
    bom = ExportBomService(sch, directory, variant, cli, preview, lambda: [sch()], list)
    manufacturing = ExportPcbManufacturingOutputsService(
        pcb, caps, directory, resolve, variant, cli, formatter
    )
    vector = ExportPcbVectorService(pcb, caps, directory, variant, cli, formatter)
    sch_vector = ExportSchVectorService(sch, directory, resolve, cli, formatter)
    return (
        root,
        calls,
        {
            "stats": stats.get_board_stats,
            "json": stats.export_board_stats,
            "bom": bom.export,
            "netlist": ExportNetlistService(sch, directory, variant, cli).export,
            "3d-pdf": ExportPcb3dPdfService(
                pcb,
                lambda: True,
                lambda _: resolve("pdf", "", default_name="board-3d.pdf"),
                variant,
                cli,
            ).export,
            "step": lambda: ExportPcbFileFormatsService(
                pcb, lambda _: True, resolve, variant, cli
            ).export("step"),
            "pick-place": manufacturing.export_pick_and_place,
            "ipc2581": manufacturing.export_ipc2581,
            "odb": manufacturing.export_odb,
            "pcb-pdf": ExportPcbPdfService(pcb, directory, variant, cli, ("F.Cu",)).export,
            "sch-pdf": ExportSchPdfService(sch, directory, variant, cli).export,
            "python-bom": ExportSchPythonBomService(sch, resolve, cli).export,
            "drill": ExportDrillService(
                pcb, directory, lambda: "drill", variant, cli, formatter
            ).export,
            "gerber": ExportGerberService(
                pcb, directory, lambda: "gerbers", variant, cli, formatter
            ).export,
            "pcb-svg": vector.export_svg,
            "pcb-dxf": vector.export_dxf,
            "sch-svg": sch_vector.export_svg,
            "sch-dxf": sch_vector.export_dxf,
        },
    )


@pytest.mark.parametrize(
    ("name", "relative"),
    [
        ("stats", "board_stats.txt"),
        ("json", "stats/board_stats.json"),
        ("bom", "bom.csv"),
        ("netlist", "netlist.net"),
        ("3d-pdf", "pdf/board-3d.pdf"),
        ("step", "3d/board.step"),
        ("pick-place", "pos/board-pos.csv"),
        ("ipc2581", "ipc2581/board.ipc2581"),
        ("odb", "odb/board.odb"),
        ("pcb-pdf", "board.pdf"),
        ("sch-pdf", "schematic.pdf"),
        ("python-bom", "bom/bom.xml"),
        ("drill", "gerber/generated.drl"),
        ("gerber", "gerber/generated.gbr"),
        ("pcb-svg", "svg/generated.svg"),
        ("pcb-dxf", "dxf/generated.dxf"),
        ("sch-svg", "svg/generated.svg"),
        ("sch-dxf", "dxf/generated.dxf"),
    ],
)
def test_exports_reject_redirected_destination_before_cli(
    exports, name: str, relative: str
) -> None:
    root, calls, operations = exports
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    # Both paths are contained in the test sandbox. No real user files are used.
    benign = root / "benign.txt"
    benign.write_text("preserve", encoding="utf-8")
    try:
        target.symlink_to(benign)
    except (NotImplementedError, OSError):
        pytest.skip("Symlinks are unavailable")
    result = operations[name]()
    assert "failed" in result.lower() or "invalid output path" in result.lower()
    assert calls == []
    assert benign.read_text(encoding="utf-8") == "preserve"
