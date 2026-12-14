"""Native KiCad checks for directory symbols and missing-definition refusal."""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

import pytest
from defusedxml import ElementTree

from kicad_mcp.config import reset_config
from kicad_mcp.server import build_server
from kicad_mcp.tools.schematic import _library_symbols_from_file
from tests.conftest import call_tool_text
from tests.integration.test_kicad_cli_smoke import _run_kicad_cli


def _copy_resistor(destination: Path) -> None:
    explicit = os.environ.get("KICAD_NATIVE_SYMDIR_ROOT")
    if explicit:
        source = Path(explicit) / "Device.kicad_symdir" / "R.kicad_sym"
        shutil.copyfile(source, destination)
        return
    roots = (
        os.environ.get("KICAD_MCP_SYMBOL_LIBRARY_DIR"),
        os.environ.get("KICAD_SYMBOL_DIR"),
        "/usr/share/kicad/symbols",
    )
    for root in filter(None, roots):
        library = Path(str(root))
        unpacked = library / "Device.kicad_symdir" / "R.kicad_sym"
        packed = library / "Device.kicad_sym"
        if unpacked.is_file():
            shutil.copyfile(unpacked, destination)
            return
        if packed.is_file():
            block = _library_symbols_from_file(packed).get("R")
            if block:
                destination.write_text(
                    '(kicad_symbol_lib (version 20251024) (generator "pytest")\n' + block + "\n)\n",
                    encoding="utf-8",
                )
                return
    pytest.skip("Native KiCad Device resistor library unavailable")


@pytest.mark.anyio
@pytest.mark.slow
@pytest.mark.mcp_mode("write")
async def test_native_unpacked_symbol_build_and_missing_definition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = shutil.which("kicad-cli")
    if cli is None or not _run_kicad_cli(Path(cli), "version").stdout.strip().startswith("10."):
        pytest.skip("Native KiCad 10 required")
    library_root = tmp_path / "symbols"
    directory = library_root / "Device.kicad_symdir"
    directory.mkdir(parents=True)
    resistor = directory / "R.kicad_sym"
    _copy_resistor(resistor)
    original = hashlib.sha256(resistor.read_bytes()).hexdigest()
    for key, value in {
        "KICAD_CONFIG_HOME": str(tmp_path / "config"),
        "KICAD_DOCUMENTS_HOME": str(tmp_path / "documents"),
        "KICAD_MCP_WORKSPACE_ROOT": str(tmp_path),
        "KICAD_MCP_SYMBOL_LIBRARY_DIR": str(library_root),
        "KICAD_MCP_KICAD_CLI": cli,
        "KICAD_MCP_KICAD_SOCKET_PATH": str(tmp_path / "unbound.sock"),
        "KICAD_MCP_TELEMETRY_ENABLED": "false",
    }.items():
        monkeypatch.setenv(key, value)
    reset_config()
    server = build_server("full")
    assert "Created project" in await call_tool_text(
        server,
        "kicad_create_new_project",
        {"path": str(tmp_path), "name": "unpacked", "confirm_overwrite": False},
    )
    project = tmp_path / "unpacked"
    sch = project / "unpacked.kicad_sch"
    (project / "sym-lib-table").write_text(
        f'(sym_lib_table (lib (name "Device") (type "KiCad") '
        f'(uri "{directory.as_posix()}") (options "") (descr "")))\n',
        encoding="utf-8",
    )
    symbols = [
        {
            "library": "Device",
            "symbol_name": "R",
            "reference": f"R{i}",
            "value": "10k",
            "x_mm": 50.8 + 20.32 * i,
            "y_mm": 50.8,
        }
        for i in (1, 2)
    ]
    assert "Device:R" in await call_tool_text(
        server, "lib_search_symbols", {"query": "R", "library_filter": "Device"}
    )
    result = await call_tool_text(
        server,
        "sch_build_circuit",
        {
            "symbols": symbols,
            "auto_layout": False,
            "nets": [
                {"name": name, "endpoints": [f"R1.{pin}", f"R2.{pin}"]}
                for name, pin in (("TEST_A", 1), ("TEST_B", 2))
            ],
        },
    )
    assert "Sheet replaced" in result, result
    assert "WARNING" not in result, result
    before = sch.read_bytes()
    assert b'(symbol "Device:R"' in before
    xml = project / "native.xml"
    completed = _run_kicad_cli(
        Path(cli), "sch", "export", "netlist", "--format", "kicadxml", "-o", str(xml), str(sch)
    )
    assert completed.returncode == 0, completed.stderr
    root = ElementTree.parse(xml).getroot()
    actual = {
        net.attrib["name"].lstrip("/"): {
            (node.attrib["ref"], node.attrib["pin"]) for node in net.findall("node")
        }
        for net in root.findall("./nets/net")
    }
    assert actual == {"TEST_A": {("R1", "1"), ("R2", "1")}, "TEST_B": {("R1", "2"), ("R2", "2")}}
    # Unknown library previously produced a successful sheet with no embedded symbol.
    failed = await call_tool_text(
        server,
        "sch_build_circuit",
        {"symbols": [{**symbols[0], "library": "UnavailableLibrary"}], "auto_layout": False},
    )
    assert "Cannot embed" in failed, failed
    assert sch.read_bytes() == before
    assert hashlib.sha256(resistor.read_bytes()).hexdigest() == original
