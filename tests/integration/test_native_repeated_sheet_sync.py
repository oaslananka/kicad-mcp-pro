"""Native repeated-sheet PCB sync regression (#2071)."""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

import pytest
from defusedxml import ElementTree as SafeET

from kicad_mcp.config import reset_config
from kicad_mcp.models.contract_verifier import extract_balanced_block
from kicad_mcp.server import build_server
from kicad_mcp.tools import pcb, schematic_transfer
from kicad_mcp.tools.schematic import _symbol_library_file
from tests.conftest import call_tool_text
from tests.integration.test_kicad_cli_smoke import _run_kicad_cli
from tests.integration.test_native_voltage_sense_decoupling import _embedded_symbol

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "native_hierarchy"
FOOTPRINT = "Resistor_SMD:R_0805_2012Metric"


@pytest.mark.anyio
@pytest.mark.slow
@pytest.mark.mcp_mode("write")
async def test_native_repeated_sheet_sync_transfers_every_instance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = shutil.which("kicad-cli")
    if cli is None:
        pytest.skip("Native CLI required")
    executable = Path(cli)
    if not _run_kicad_cli(executable, "version").stdout.strip().startswith("10."):
        pytest.skip("Native acceptance uses KiCad 10")
    for key, value in {
        "KICAD_CONFIG_HOME": str(tmp_path / "config"),
        "KICAD_DOCUMENTS_HOME": str(tmp_path / "documents"),
        "KICAD_MCP_KICAD_CLI": str(executable),
        "KICAD_MCP_KICAD_SOCKET_PATH": str(tmp_path / "unbound.sock"),
        "KICAD_MCP_WORKSPACE_ROOT": str(tmp_path),
        "KICAD_MCP_TELEMETRY_ENABLED": "false",
    }.items():
        monkeypatch.setenv(key, value)
    reset_config()
    symbol = _symbol_library_file("Device")
    if symbol is None:
        pytest.skip("Stock Device library required")
    try:
        footprint = pcb._footprint_file("Resistor_SMD", "R_0805_2012Metric")
    except FileNotFoundError:
        pytest.skip("Stock Resistor_SMD footprint required")
    if not footprint.is_file():
        pytest.skip("Stock Resistor_SMD footprint required")
    server = build_server("full")
    assert "Created project" in await call_tool_text(
        server,
        "kicad_create_new_project",
        {"path": str(tmp_path), "name": "main", "confirm_overwrite": False},
    )
    project = tmp_path / "main"
    root, child = project / "main.kicad_sch", project / "child.kicad_sch"
    board = project / "main.kicad_pcb"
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
    root.write_bytes((FIXTURE / root.name).read_bytes())
    text = (FIXTURE / child.name).read_text(encoding="utf-8")
    start = text.index('(symbol "Device:R"')
    old = extract_balanced_block(text, start)
    stock = _embedded_symbol(symbol, "R", "Device:R")
    text = text[:start] + stock + text[start + len(old) :]
    child.write_text(
        text.replace(
            '(property "Footprint" "" (at 50.8 50.8 0)',
            f'(property "Footprint" "{FOOTPRINT}" (at 50.8 50.8 0)',
        )
        .replace("VCC", "TEST_A")
        .replace("GND", "TEST_B"),
        encoding="utf-8",
    )
    assert _run_kicad_cli(executable, "sch", "upgrade", "--force", str(root)).returncode == 0
    xml = project / "graph.xml"
    result = _run_kicad_cli(
        executable,
        "sch",
        "export",
        "netlist",
        "--format",
        "kicadxml",
        "--output",
        str(xml),
        str(root),
    )
    assert result.returncode == 0, result.stderr
    native_document = SafeET.parse(xml, forbid_dtd=True)
    netlist = native_document.getroot()
    assert {
        c.attrib["ref"]: c.findtext("footprint") for c in netlist.findall("./components/comp")
    } == {"R1": FOOTPRINT, "R2": FOOTPRINT}
    assert {
        n.attrib["name"]: {(p.attrib["ref"], p.attrib["pin"]) for p in n.findall("node")}
        for n in netlist.findall("./nets/net")
    } == {
        "TEST_A": {("R1", "1"), ("R2", "1")},
        "TEST_B": {("R1", "2"), ("R2", "2")},
    }
    erc = project / "erc.json"
    result = _run_kicad_cli(
        executable, "sch", "erc", "--format", "json", "--output", str(erc), str(root)
    )
    assert result.returncode == 0, result.stderr
    assert not [
        v
        for sheet in json.loads(erc.read_text(encoding="utf-8"))["sheets"]
        for v in sheet["violations"]
    ]
    source = (root.read_bytes(), child.read_bytes())
    result = await call_tool_text(server, "pcb_sync_from_schematic", {"auto_place": False})
    assert "New footprints added: 2" in result, result
    assert "Total pads considered: 4" in result, result
    positions = project / "positions.csv"
    result = _run_kicad_cli(
        executable,
        "pcb",
        "export",
        "pos",
        "--format",
        "csv",
        "--units",
        "mm",
        "--side",
        "both",
        "--output",
        str(positions),
        str(board),
    )
    assert result.returncode == 0, result.stderr
    with positions.open(encoding="utf-8", newline="") as stream:
        assert {row["Ref"] for row in csv.DictReader(stream)} == {"R1", "R2"}
    entries = pcb._parse_board_footprint_blocks(board.read_text(encoding="utf-8"))
    assert {ref: (part["name"], part["pad_nets"]) for ref, part in entries.items()} == {
        ref: (FOOTPRINT, {"1": "TEST_A", "2": "TEST_B"}) for ref in ("R1", "R2")
    }
    before = board.read_bytes()
    again = await call_tool_text(server, "pcb_sync_from_schematic", {"auto_place": False})
    assert "already contains all schematic footprint assignments" in again, again
    assert board.read_bytes() == before
    assert (root.read_bytes(), child.read_bytes()) == source

    # A shared placed symbol controls both annotated instances in the default
    # population. Native BOM/CPL must omit both without dropping either footprint.
    child_text = source[1].decode("utf-8")
    assert child_text.count("(dnp no)") == 1
    child.write_text(child_text.replace("(dnp no)", "(dnp yes)", 1), encoding="utf-8")
    try:
        updated = await call_tool_text(server, "pcb_sync_from_schematic", {"auto_place": False})
        assert "Default DNP state updated on existing footprints: 2" in updated, updated
        for command, file, key in (
            (("sch", "export", "bom", "--format-preset", "CSV"), root, "Refs"),
            (("pcb", "export", "pos", "--format", "csv", "--units", "mm"), board, "Ref"),
        ):
            report = project / f"unpopulated-{key}.csv"
            native = _run_kicad_cli(
                executable, *command, "--exclude-dnp", "--output", str(report), str(file)
            )
            assert native.returncode == 0, native.stderr
            with report.open(newline="", encoding="utf-8-sig") as stream:
                assert not {row[key] for row in csv.DictReader(stream)}
        current = pcb._parse_board_footprint_blocks(board.read_text(encoding="utf-8"))
        assert {ref: (part["name"], part["pad_nets"]) for ref, part in current.items()} == {
            ref: (FOOTPRINT, {"1": "TEST_A", "2": "TEST_B"}) for ref in ("R1", "R2")
        }
        assert (root.read_bytes(), child.read_bytes()) == (
            source[0],
            child_text.replace("(dnp no)", "(dnp yes)", 1).encode("utf-8"),
        )
    finally:
        child.write_bytes(source[1])
        board.write_bytes(before)

    # The gate must use the same full hierarchy, including instances absent
    # from the board (not only those found by the physical-file collector).
    verdict = await call_tool_text(server, "pcb_transfer_quality_gate", {})
    assert "PCB transfer quality gate: PASS" in verdict, verdict
    assert "Expected named pad nets: 4" in verdict, verdict
    parity = await call_tool_text(server, "validate_footprints_vs_schematic", {})
    assert "Status: PASS" in parity, parity
    assert "Schematic refs with footprints: 2" in parity, parity
    board_text = before.decode("utf-8")
    r2 = entries["R2"]
    incomplete = board_text[: r2["start"]] + board_text[r2["end"] :]
    board.write_text(incomplete, encoding="utf-8")
    try:
        verdict = await call_tool_text(server, "pcb_transfer_quality_gate", {})
        assert "PCB transfer quality gate: FAIL" in verdict, verdict
        assert "Transfer coverage: 50.0%" in verdict, verdict
        assert "Missing footprint refs: R2" in verdict, verdict
        parity = await call_tool_text(server, "validate_footprints_vs_schematic", {})
        assert "Status: FAIL" in parity, parity
        assert "Missing on board refs: R2" in parity, parity
    finally:
        board.write_bytes(before)

    # Explicit board-only footprints are permitted only when they do not
    # substitute for or collide with a required schematic reference.
    hole = pcb._mounting_hole_block("H1", 80.0, 80.0, 3.2, 2.0)
    mechanical_r2 = pcb._mounting_hole_block("R2", 80.0, 80.0, 3.2, 2.0)

    def append_block(text: str, block: str) -> str:
        return text.rstrip()[:-1] + "\n" + block + "\n)\n"

    cases = [
        ("unique mechanical", append_block(board_text, hole), "PASS", "PASS"),
        (
            "unflagged extra",
            append_block(board_text, hole.replace("(attr board_only ", "(attr ")),
            "FAIL",
            "PASS",
        ),
        ("mechanical substitute", append_block(incomplete, mechanical_r2), "FAIL", "FAIL"),
        (
            "duplicate first",
            board_text[: r2["start"]] + mechanical_r2 + "\n" + board_text[r2["start"] :],
            "BLOCKED",
            "BLOCKED",
        ),
        ("duplicate last", append_block(board_text, mechanical_r2), "BLOCKED", "BLOCKED"),
    ]
    for name, content, parity_status, transfer_status in cases:
        board.write_text(content, encoding="utf-8")
        snapshot = board.read_bytes()
        try:
            parity = await call_tool_text(server, "validate_footprints_vs_schematic", {})
            assert f"Status: {parity_status}" in parity, (name, parity)
            verdict = await call_tool_text(server, "pcb_transfer_quality_gate", {})
            assert f"PCB transfer quality gate: {transfer_status}" in verdict, (name, verdict)
            if name != "unflagged extra":
                result = await call_tool_text(
                    server,
                    "pcb_sync_from_schematic",
                    {
                        "auto_place": False,
                        "force": True,
                        "replace_mismatched": True,
                        "update_pad_nets": True,
                    },
                )
                if name == "unique mechanical":
                    assert "already contains all schematic footprint assignments" in result, result
                else:
                    assert "PCB sync aborted" in result, result
            assert board.read_bytes() == snapshot, name
            assert (root.read_bytes(), child.read_bytes()) == source
        finally:
            board.write_bytes(before)

    # Simulate a syntactically valid but incomplete native export. All sheets
    # still exist in the XML; one instance and its nodes have been dropped.
    components = netlist.find("components")
    assert components is not None
    for component in components.findall("comp"):
        if component.attrib["ref"] == "R2":
            components.remove(component)
    for net in netlist.findall("./nets/net"):
        for node in net.findall("node"):
            if node.attrib["ref"] == "R2":
                net.remove(node)
    original_cli = schematic_transfer.export_support._run_cli

    def incomplete_cli(
        *args: str, timeout: float | None = None, retry: bool = True
    ) -> tuple[int, str, str]:
        if args[:3] != ("sch", "export", "netlist"):
            return original_cli(*args, timeout=timeout, retry=retry)
        native_document.write(args[args.index("--output") + 1], encoding="utf-8")
        return 0, "", ""

    monkeypatch.setattr(schematic_transfer.export_support, "_run_cli", incomplete_cli)
    result = await call_tool_text(
        server, "pcb_sync_from_schematic", {"auto_place": False, "force": True}
    )
    assert "PCB sync aborted" in result, result
    assert "missing" in result.lower(), result
    verdict = await call_tool_text(server, "pcb_transfer_quality_gate", {})
    assert "PCB transfer quality gate: BLOCKED" in verdict, verdict
    parity = await call_tool_text(server, "validate_footprints_vs_schematic", {})
    assert "Status: BLOCKED" in parity, parity
    assert board.read_bytes() == before
    assert (root.read_bytes(), child.read_bytes()) == source
