"""Native netlist regression for multi-unit pin identity (#2071)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from defusedxml import ElementTree as SafeET

from kicad_mcp.server import build_server
from kicad_mcp.tools.schematic import _symbol_library_file
from kicad_mcp.tools.validation import _evaluate_schematic_connectivity_gate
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


@pytest.mark.anyio
@pytest.mark.slow
@pytest.mark.parametrize("case", ["connected", "detached", "extra_detached", "singletons"])
async def test_native_direct_label_connectivity_gate(tmp_path: Path, case: str) -> None:
    """Direct labels are legitimate connections; dangling labels still fail."""
    cli = shutil.which("kicad-cli")
    library = _symbol_library_file("Device")
    if cli is None or library is None:
        pytest.skip("Native KiCad CLI and official Device library required")
    version = _run_kicad_cli(Path(cli), "version")
    assert version.returncode == 0, version.stderr
    if not version.stdout.strip().startswith("10."):
        pytest.skip("Native acceptance uses KiCad 10")
    server = build_server("full")
    created = await call_tool_text(
        server,
        "kicad_create_new_project",
        {"path": str(tmp_path), "name": "DirectLabels", "confirm_overwrite": True},
    )
    assert "Created project" in created
    schematic = tmp_path / "DirectLabels" / "DirectLabels.kicad_sch"
    schematic.with_name("sym-lib-table").write_text(
        f'(sym_lib_table (lib (name "Device")(type "KiCad")(uri "{library.as_posix()}")'
        '(options "")(descr "")))\n',
        encoding="utf-8",
    )
    symbols = [
        {
            "library": "Device",
            "symbol_name": "R",
            "reference": f"R{i}",
            "value": "10k",
            "footprint": "Resistor_SMD:R_0805_2012Metric",
            "x_mm": x,
            "y_mm": 50.8,
        }
        for i, x in enumerate((50.8, 81.28), 1)
    ]
    labels = [
        {"name": name, "x_mm": x, "y_mm": y, "global_label": True}
        for x in (50.8, 81.28)
        for name, y in (("TEST_PIN_A", 46.99), ("TEST_PIN_B", 54.61))
    ]
    if case == "detached":
        labels[-1]["y_mm"] = 65.0
    elif case == "extra_detached":
        labels.append({"name": "TEST_PIN_A", "x_mm": 100.0, "y_mm": 65.0, "global_label": True})
    elif case == "singletons":
        labels[2]["name"] = "TEST_PIN_C"
        labels[3]["name"] = "TEST_PIN_D"
    result = await call_tool_text(
        server,
        "sch_build_circuit",
        {"symbols": symbols, "labels": labels, "auto_layout": False},
    )
    assert "Sheet replaced" in result, result
    before = schematic.read_bytes()
    assert b"(wire " not in before
    expected = {
        "TEST_PIN_A": {("R1", "1"), ("R2", "1")},
        "TEST_PIN_B": {("R1", "2"), ("R2", "2")},
    }
    if case == "detached":
        expected["TEST_PIN_B"] = {("R1", "2")}
    elif case == "singletons":
        expected = {
            "TEST_PIN_A": {("R1", "1")},
            "TEST_PIN_B": {("R1", "2")},
            "TEST_PIN_C": {("R2", "1")},
            "TEST_PIN_D": {("R2", "2")},
        }
    assert _native_named_graph(Path(cli), schematic) == expected
    report = schematic.with_suffix(".erc.json")
    erc = _run_kicad_cli(
        Path(cli), "sch", "erc", "--format", "json", "-o", str(report), str(schematic)
    )
    assert erc.returncode == 0, erc.stderr
    errors = {
        violation["type"]
        for sheet in json.loads(report.read_text(encoding="utf-8"))["sheets"]
        for violation in sheet["violations"]
        if violation["severity"] == "error"
    }
    if case == "connected":
        assert errors == set()
    elif case == "detached":
        assert {"pin_not_connected", "label_dangling"} <= errors
    elif case == "extra_detached":
        assert "label_dangling" in errors
    gate = _evaluate_schematic_connectivity_gate()
    assert gate.status == ("PASS" if case == "connected" else "FAIL"), gate.details
    assert "Zero-wire pages: 1" in gate.details
    assert any(
        "direct global-label connectivity established" in detail for detail in gate.details
    ) == (case == "connected")
    assert schematic.read_bytes() == before
