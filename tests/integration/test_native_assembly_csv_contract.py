"""Native assembly CSV contract regression; no manufacturing approval or fabrication."""

from __future__ import annotations

import csv
import shutil
from pathlib import Path

import pytest

from kicad_mcp.config import reset_config
from kicad_mcp.discovery import get_cli_capabilities
from kicad_mcp.export.bom import ExportBomService
from kicad_mcp.export.manufacturing_package import _assembly_reference_count
from kicad_mcp.export.pcb_manufacturing_outputs import ExportPcbManufacturingOutputsService
from kicad_mcp.server import build_server
from kicad_mcp.tools import pcb
from kicad_mcp.tools.schematic import _symbol_library_file
from kicad_mcp.utils.sexpr import iter_root_child_spans
from tests.conftest import call_tool_text
from tests.integration.test_kicad_cli_smoke import _run_kicad_cli


def _position_rows(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return {row["Ref"]: row for row in csv.DictReader(stream)}


def _set_fixture_placement(board: Path) -> None:
    text = board.read_text(encoding="utf-8")
    edits = []
    for kind, start, end in iter_root_child_spans(text):
        if kind != "footprint":
            continue
        block = text[start:end]
        ref = next(r for r in ("R1", "R2", "R3") if f'(property "Reference" "{r}"' in block)
        for key, a, b in reversed(list(iter_root_child_spans(block))):
            if key == "at":
                placement = {"R1": "(at 10 20 45)", "R2": "(at 30 40 90)", "R3": "(at 50 60 0)"}
                block = block[:a] + placement[ref] + block[b:]
            elif key == "attr" and ref == "R3":
                block = block[:a] + "(attr smd dnp)" + block[b:]
        if ref == "R2":
            block = block.replace('"F.', '"B.')
        edits.append((start, end, block))
    assert len(edits) == 3
    for start, end, block in reversed(edits):
        text = text[:start] + block + text[end:]
    board.write_text(text, encoding="utf-8")


@pytest.mark.anyio
@pytest.mark.slow
@pytest.mark.mcp_mode("write")
async def test_native_assembly_csv_units_population_and_rotation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executable = shutil.which("kicad-cli")
    if executable is None:
        pytest.skip("Native KiCad CLI required")
    cli = Path(executable)
    if not _run_kicad_cli(cli, "version").stdout.strip().startswith("10."):
        pytest.skip("Native acceptance uses KiCad 10")
    home = tmp_path / "home"
    home.mkdir()
    for name, value in {
        "HOME": str(home),
        "USERPROFILE": str(home),
        "KICAD_CONFIG_HOME": str(tmp_path / "config"),
        "KICAD_DOCUMENTS_HOME": str(tmp_path / "documents"),
        "KICAD_MCP_KICAD_CLI": str(cli),
        "KICAD_MCP_KICAD_SOCKET_PATH": str(tmp_path / "unbound.sock"),
        "KICAD_MCP_WORKSPACE_ROOT": str(tmp_path),
        "KICAD_MCP_TELEMETRY_ENABLED": "false",
    }.items():
        monkeypatch.setenv(name, value)
    reset_config()
    symbol = _symbol_library_file("Device")
    if symbol is None:
        pytest.skip("Official Device library required")
    try:
        footprint = pcb._footprint_file("Resistor_SMD", "R_0805_2012Metric")
    except FileNotFoundError:
        pytest.skip("Official resistor footprint required")
    if not footprint.is_file():
        pytest.skip("Official resistor footprint required")
    server = build_server("full")
    result = await call_tool_text(
        server,
        "kicad_create_new_project",
        {"path": str(tmp_path), "name": "assembly", "confirm_overwrite": False},
    )
    assert "Created project" in result, result
    project = tmp_path / "assembly"
    (project / "sym-lib-table").write_text(
        '(sym_lib_table (version 7) (lib (name "Device")(type "KiCad")'
        f'(uri "{symbol.as_posix()}")(options "")(descr "")))',
        encoding="utf-8",
    )
    (project / "fp-lib-table").write_text(
        '(fp_lib_table (version 7) (lib (name "Resistor_SMD")(type "KiCad")'
        f'(uri "{footprint.parent.as_posix()}")(options "")(descr "")))',
        encoding="utf-8",
    )
    refs = ("R1", "R2", "R3")
    result = await call_tool_text(
        server,
        "sch_build_circuit",
        {
            "symbols": [
                {
                    "library": "Device",
                    "symbol_name": "R",
                    "reference": ref,
                    "value": "10k",
                    "footprint": "Resistor_SMD:R_0805_2012Metric",
                }
                for ref in refs
            ],
            "nets": [
                {"name": net, "endpoints": [f"{ref}.{pad}" for ref in refs]}
                for net, pad in (("TEST_A", 1), ("TEST_B", 2))
            ],
            "auto_layout": True,
        },
    )
    assert "collision-safe" in result, result
    result = await call_tool_text(server, "pcb_sync_from_schematic", {"auto_place": False})
    assert "New footprints added: 3" in result, result
    result = await call_tool_text(server, "sch_set_dnp", {"reference": "R3", "enabled": True})
    assert "native population state" in result, result
    board = project / "assembly.kicad_pcb"
    schematic = project / "assembly.kicad_sch"
    # Preserve both canonical and alias procurement fields on native export.
    fields = {"LCSC": "C12345", "MPN": "TEST-PART", "Manufacturer": "Fixture maker"}
    aliases = {
        "LCSC Part": "C54321",
        "Manufacturer Part Number": "ALIAS-PART",
        "MFR": "Alias maker",
    }
    for ref, values in (("R1", fields), ("R2", aliases)):
        for field, value in values.items():
            await call_tool_text(
                server,
                "sch_update_properties",
                {"reference": ref, "field": field, "value": value},
            )
    # Set this disposable fixture independently of pending #2087 sync behavior.
    _set_fixture_placement(board)
    snapshot = (schematic.read_bytes(), board.read_bytes())

    def ensure(subdir: str = "") -> Path:
        output = project / "output" / subdir
        output.mkdir(parents=True, exist_ok=True)
        return output

    def run(commands: list[list[str]]) -> tuple[int, str, str]:
        for command in commands:
            completed = _run_kicad_cli(cli, *command)
            if completed.returncode == 0:
                break
        return completed.returncode, completed.stdout, completed.stderr

    bom = ExportBomService(
        get_sch_file=lambda: schematic,
        ensure_output_dir=ensure,
        active_variant_args=lambda _: [],
        run_cli_variants=run,
        read_preview=lambda path: path.read_text(encoding="utf-8"),
        project_schematic_files=lambda: [schematic],
        schematic_component_rows=lambda: [],
    )
    positions = ExportPcbManufacturingOutputsService(
        get_pcb_file=lambda: board,
        get_capabilities=lambda: get_cli_capabilities(cli),
        ensure_output_dir=ensure,
        resolve_output_file=lambda sub, raw, default_name: ensure(sub) / default_name,
        active_variant_args=lambda _: [],
        run_cli_variants=run,
        format_file_list=lambda files, heading: heading,
    )
    assert bom.export(assembly=True).startswith("BOM exported to")
    assert "millimetres; DNP excluded" in positions.export_pick_and_place(assembly=True)
    bom_path = ensure() / "bom.csv"
    cpl_path = ensure("pos") / "board-pos.csv"
    assert _assembly_reference_count(bom_path, cpl_path) == 2
    with bom_path.open(newline="", encoding="utf-8-sig") as stream:
        bom_rows = {row["Refs"]: row for row in csv.DictReader(stream)}
    assert set(bom_rows) == {"R1", "R2"}
    for ref, values in (("R1", fields), ("R2", aliases)):
        for field, value in values.items():
            assert bom_rows[ref][field] == value

    rows = _position_rows(cpl_path)
    assert set(rows) == {"R1", "R2"}
    assert (
        float(rows["R1"]["PosX"]),
        float(rows["R1"]["PosY"]),
        float(rows["R1"]["Rot"]),
        rows["R1"]["Side"],
    ) == (10, -20, 45, "top")
    assert (float(rows["R2"]["PosX"]), float(rows["R2"]["PosY"]), rows["R2"]["Side"]) == (
        30,
        -40,
        "bottom",
    )
    assert float(rows["R2"]["Rot"]) != 0
    native = tmp_path / "control.csv"
    completed = _run_kicad_cli(
        cli,
        "pcb",
        "export",
        "pos",
        "--format",
        "csv",
        "--units",
        "mm",
        "--exclude-dnp",
        "--output",
        str(native),
        str(board),
    )
    assert completed.returncode == 0, completed.stderr
    assert rows == _position_rows(native)
    assert "inches; DNP not excluded" in positions.export_pick_and_place()
    debug = _position_rows(cpl_path)
    assert set(debug) == set(refs)
    assert float(debug["R1"]["PosX"]) == pytest.approx(10 / 25.4, abs=1e-6)
    completed = _run_kicad_cli(
        cli, "pcb", "export", "pos", "--format", "csv", "--output", str(native), str(board)
    )
    assert completed.returncode == 0, completed.stderr
    assert debug == _position_rows(native)
    assert (schematic.read_bytes(), board.read_bytes()) == snapshot
