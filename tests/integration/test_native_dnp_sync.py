"""Native schematic-to-PCB population regression (#2087)."""

from __future__ import annotations

import csv
import shutil
from pathlib import Path

import pytest

from kicad_mcp.config import reset_config
from kicad_mcp.server import build_server
from kicad_mcp.tools import pcb
from kicad_mcp.tools.schematic import _symbol_library_file
from tests.conftest import call_tool_text
from tests.integration.test_kicad_cli_smoke import _run_kicad_cli


def _native_assembly_refs(cli: Path, project: Path, output: Path) -> tuple[set[str], set[str]]:
    schematic = project / "assembly.kicad_sch"
    board = project / "assembly.kicad_pcb"
    bom = output / "bom.csv"
    cpl = output / "cpl.csv"
    before = (schematic.read_bytes(), board.read_bytes())
    for args in (
        (
            "sch",
            "export",
            "bom",
            "--format-preset",
            "CSV",
            "--exclude-dnp",
            "--output",
            str(bom),
            str(schematic),
        ),
        (
            "pcb",
            "export",
            "pos",
            "--format",
            "csv",
            "--units",
            "mm",
            "--exclude-dnp",
            "--output",
            str(cpl),
            str(board),
        ),
    ):
        result = _run_kicad_cli(cli, *args)
        assert result.returncode == 0, result.stderr
    with bom.open(newline="", encoding="utf-8-sig") as stream:
        bom_refs = {ref.strip() for row in csv.DictReader(stream) for ref in row["Refs"].split(",")}
    with cpl.open(newline="", encoding="utf-8-sig") as stream:
        cpl_refs = {row["Ref"] for row in csv.DictReader(stream)}
    assert (schematic.read_bytes(), board.read_bytes()) == before
    return bom_refs, cpl_refs


@pytest.mark.anyio
@pytest.mark.slow
@pytest.mark.mcp_mode("write")
async def test_native_sync_preserves_dnp_population(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = shutil.which("kicad-cli")
    if cli is None:
        pytest.skip("Native KiCad CLI required")
    executable = Path(cli)
    if not _run_kicad_cli(executable, "version").stdout.strip().startswith("10."):
        pytest.skip("Native acceptance uses KiCad 10")
    home = tmp_path / "home"
    home.mkdir()
    for name, value in {
        "HOME": str(home),
        "USERPROFILE": str(home),
        "KICAD_CONFIG_HOME": str(tmp_path / "config"),
        "KICAD_DOCUMENTS_HOME": str(tmp_path / "documents"),
        "KICAD_MCP_KICAD_CLI": str(executable),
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
                for ref in ("R1", "R2")
            ],
            "nets": [
                {"name": "TEST_A", "endpoints": ["R1.1", "R2.1"]},
                {"name": "TEST_B", "endpoints": ["R1.2", "R2.2"]},
            ],
            "auto_layout": True,
        },
    )
    assert "collision-safe" in result, result
    board = project / "assembly.kicad_pcb"
    schematic = project / "assembly.kicad_sch"
    prior = None
    for enabled, expected in ((True, {"R1"}), (False, {"R1", "R2"}), (True, {"R1"})):
        result = await call_tool_text(
            server, "sch_set_dnp", {"reference": "R2", "enabled": enabled}
        )
        assert "native population state" in result, result
        before = schematic.read_bytes()
        result = await call_tool_text(server, "pcb_sync_from_schematic", {"auto_place": False})
        assert (
            "Transfer quality: CLEAN" in result
            or "already contains all schematic footprint assignments" in result
        ), result
        assert schematic.read_bytes() == before
        bom_refs, cpl_refs = _native_assembly_refs(executable, project, tmp_path)
        assert bom_refs == expected
        assert cpl_refs == expected, (
            f"Native CPL population disagrees with schematic BOM: {cpl_refs} != {bom_refs}"
        )
        # DNP changes assembly population, not physical footprint presence.
        entries = pcb._parse_board_footprint_blocks(board.read_text(encoding="utf-8"))
        assert set(entries) == {"R1", "R2"}
        state = {
            ref: (entry["x_mm"], entry["y_mm"], entry["rotation"], entry["pad_nets"])
            for ref, entry in entries.items()
        }
        assert state["R1"][3] == state["R2"][3] == {"1": "TEST_A", "2": "TEST_B"}
        if prior is not None:
            assert state == prior
        prior = state
        saved = board.read_bytes()
        repeated = await call_tool_text(server, "pcb_sync_from_schematic", {"auto_place": False})
        assert "already contains all schematic footprint assignments" in repeated, repeated
        assert board.read_bytes() == saved

    # Replacement with another real library footprint preserves both baseline
    # DNP population and the existing placement and electrical connections.
    replacement = "Resistor_SMD:R_0603_1608Metric"
    if not pcb._footprint_file("Resistor_SMD", "R_0603_1608Metric").is_file():
        pytest.fail("Official replacement resistor footprint unavailable")
    await call_tool_text(
        server,
        "sch_update_properties",
        {"reference": "R2", "field": "Footprint", "value": replacement},
    )
    await call_tool_text(server, "sch_set_dnp", {"reference": "R2", "enabled": True})
    before = schematic.read_bytes()
    result = await call_tool_text(
        server,
        "pcb_sync_from_schematic",
        {"auto_place": False, "replace_mismatched": True},
    )
    assert "Mismatched footprints replaced: 1" in result, result
    assert schematic.read_bytes() == before
    assert _native_assembly_refs(executable, project, tmp_path) == ({"R1"}, {"R1"})
    entries = pcb._parse_board_footprint_blocks(board.read_text(encoding="utf-8"))
    assert entries["R2"]["name"] == replacement
    assert prior is not None
    assert {
        ref: (entry["x_mm"], entry["y_mm"], entry["rotation"], entry["pad_nets"])
        for ref, entry in entries.items()
    } == prior
