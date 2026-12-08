"""Native netlist regression for multi-unit pin identity (#2071)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from defusedxml import ElementTree as SafeET

from kicad_mcp.server import build_server
from kicad_mcp.tools.schematic import _symbol_library_file
from tests.conftest import call_tool_text
from tests.integration.test_kicad_cli_smoke import _run_kicad_cli


def _native_named_graph(cli: Path, schematic: Path) -> dict[str, set[tuple[str, str]]]:
    output = schematic.with_suffix(".xml")
    result = _run_kicad_cli(
        cli,
        "sch",
        "export",
        "netlist",
        "--format",
        "kicadxml",
        "--output",
        str(output),
        str(schematic),
    )
    assert result.returncode == 0, result.stderr
    root = SafeET.parse(output, forbid_dtd=True).getroot()
    return {
        net.attrib["name"]: {
            (node.attrib["ref"], node.attrib["pin"]) for node in net.findall("node")
        }
        for net in root.findall("./nets/net")
        if net.attrib["name"].startswith("TEST_PIN_")
    }


@pytest.mark.anyio
@pytest.mark.slow
async def test_native_multiunit_pin_graph_survives_unrelated_symbol_deletion(
    tmp_path: Path,
) -> None:
    cli = shutil.which("kicad-cli")
    if cli is None or _symbol_library_file("74xx") is None:
        pytest.skip("Native KiCad CLI and official 74xx library required")
    version = _run_kicad_cli(Path(cli), "version")
    assert version.returncode == 0, version.stderr
    if not version.stdout.strip().startswith("10."):
        pytest.skip("Native acceptance uses KiCad 10")
    server = build_server("full")
    result = await call_tool_text(
        server,
        "kicad_create_new_project",
        {"path": str(tmp_path), "name": "Multiunit", "confirm_overwrite": True},
    )
    assert "Created project" in result
    schematic = tmp_path / "Multiunit" / "Multiunit.kicad_sch"
    symbols = [
        {
            "library": "74xx",
            "symbol_name": "74HC00",
            "reference": "U1",
            "unit": unit,
            "value": "74HC00",
        }
        for unit in range(1, 6)
    ]
    symbols.extend(
        {"library": "Device", "symbol_name": "R", "reference": f"R{pin}", "value": "10k"}
        for pin in range(1, 15)
    )
    nets = [
        {"name": f"TEST_PIN_{pin}", "endpoints": [f"U1.{pin}", f"R{pin}.1"]} for pin in range(1, 15)
    ]
    expected = {f"TEST_PIN_{pin}": {("U1", str(pin)), (f"R{pin}", "1")} for pin in range(1, 15)}
    result = await call_tool_text(
        server,
        "sch_build_circuit",
        {"symbols": symbols, "nets": nets, "auto_layout": True},
    )
    assert "collision-safe" in result
    assert _native_named_graph(Path(cli), schematic) == expected
    result = await call_tool_text(server, "sch_delete_symbol", {"reference": "R1"})
    assert "Deleted 1 symbol block(s)" in result
    expected["TEST_PIN_1"] = {("U1", "1")}
    assert _native_named_graph(Path(cli), schematic) == expected


@pytest.mark.anyio
@pytest.mark.slow
@pytest.mark.parametrize("label_x", [50.8, 55.88], ids=["deleted-pin", "wire-interior"])
async def test_native_delete_symbol_preserves_surviving_shared_label(
    tmp_path: Path, label_x: float
) -> None:
    """A wire ending at the deleted pin can carry another component's named net."""
    cli = shutil.which("kicad-cli")
    if cli is None or _symbol_library_file("Device") is None:
        pytest.skip("Native KiCad CLI and official Device library required")
    version = _run_kicad_cli(Path(cli), "version")
    assert version.returncode == 0, version.stderr
    if not version.stdout.strip().startswith("10."):
        pytest.skip("Native acceptance uses KiCad 10")
    server = build_server("full")
    result = await call_tool_text(
        server,
        "kicad_create_new_project",
        {"path": str(tmp_path), "name": "Shared", "confirm_overwrite": True},
    )
    assert "Created project" in result
    schematic = tmp_path / "Shared" / "Shared.kicad_sch"
    symbols = [
        {
            "library": "Device",
            "symbol_name": "R",
            "reference": f"R{i}",
            "value": "10k",
            "x_mm": x,
            "y_mm": 50.8,
        }
        for i, x in enumerate((50.8, 60.96, 81.28), 1)
    ]
    await call_tool_text(
        server,
        "sch_build_circuit",
        {
            "symbols": symbols,
            "auto_layout": False,
            "wires": [{"x1_mm": 50.8, "y1_mm": 46.99, "x2_mm": 60.96, "y2_mm": 46.99}],
            "labels": [
                {"name": "TEST_PIN_SHARED", "x_mm": x, "y_mm": 46.99, "global_label": True}
                for x in (label_x, 81.28)
            ],
        },
    )
    assert _native_named_graph(Path(cli), schematic) == {
        "TEST_PIN_SHARED": {("R1", "1"), ("R2", "1"), ("R3", "1")}
    }
    result = await call_tool_text(server, "sch_delete_symbol", {"reference": "R1"})
    assert "Deleted 1 symbol block(s)" in result
    assert _native_named_graph(Path(cli), schematic) == {
        "TEST_PIN_SHARED": {("R2", "1"), ("R3", "1")}
    }
