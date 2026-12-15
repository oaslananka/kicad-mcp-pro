"""Native DNP variant authoring against real KiCad 10 exports."""

from __future__ import annotations

import csv
import json
import re
import shutil
from pathlib import Path

import pytest

from kicad_mcp.config import reset_config
from kicad_mcp.models.contract_verifier import extract_balanced_block
from kicad_mcp.server import build_server
from kicad_mcp.tools.schematic import _symbol_library_file
from tests.conftest import call_tool_text
from tests.integration.test_kicad_cli_smoke import _run_kicad_cli
from tests.integration.test_native_voltage_sense_decoupling import _embedded_symbol

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "native_hierarchy"
FOOTPRINT = "Resistor_SMD:R_0805_2012Metric"


def _bom_refs(executable: Path, root: Path, variant: str | None) -> set[str]:
    report = root.parent / "variant-bom.csv"
    selection = ["--variant", variant] if variant else []
    result = _run_kicad_cli(
        executable,
        "sch",
        "export",
        "bom",
        "--format-preset",
        "CSV",
        "--ref-range-delimiter",
        "",
        "--ref-delimiter",
        ",",
        *selection,
        "--exclude-dnp",
        "--output",
        str(report),
        str(root),
    )
    assert result.returncode == 0, result.stderr
    with report.open(newline="", encoding="utf-8-sig") as stream:
        return {ref.strip() for row in csv.DictReader(stream) for ref in row["Refs"].split(",")}


@pytest.mark.anyio
@pytest.mark.slow
@pytest.mark.mcp_mode("write")
async def test_native_dnp_authoring_changes_only_the_selected_variant(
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

    server = build_server("full")
    assert "Created project" in await call_tool_text(
        server,
        "kicad_create_new_project",
        {"path": str(tmp_path), "name": "main", "confirm_overwrite": False},
    )
    project = tmp_path / "main"
    root, child = project / "main.kicad_sch", project / "child.kicad_sch"
    (project / "sym-lib-table").write_text(
        '(sym_lib_table (version 7) (lib (name "Device")(type "KiCad")'
        f'(uri "{symbol.as_posix()}")(options "")(descr "")))',
        encoding="utf-8",
    )
    root.write_bytes((FIXTURE / root.name).read_bytes())
    text = (FIXTURE / child.name).read_text(encoding="utf-8")
    start = text.index('(symbol "Device:R"')
    old = extract_balanced_block(text, start)
    text = text[:start] + _embedded_symbol(symbol, "R", "Device:R") + text[start + len(old) :]
    child.write_text(
        text.replace(
            '(property "Footprint" "" (at 50.8 50.8 0)',
            f'(property "Footprint" "{FOOTPRINT}" (at 50.8 50.8 0)',
        ),
        encoding="utf-8",
    )
    assert _run_kicad_cli(executable, "sch", "upgrade", "--force", str(root)).returncode == 0
    assert _bom_refs(executable, root, None) == {"R1", "R2"}

    await call_tool_text(server, "variant_create", {"name": "lite"})
    before = (root.read_bytes(), child.read_bytes())
    base = {"variant": "lite", "reference": "R1", "enabled": False}

    # Refusals leave every source byte untouched.
    for arguments, message in (
        ({**base, "native_kicad": True, "value": "1k"}, "population flag"),
        ({**base, "native_kicad": True, "variant": "default"}, "default"),
        ({**base, "native_kicad": True, "reference": "R99"}, "R99"),
    ):
        refused = await call_tool_text(server, "variant_set_component_override", arguments)
        assert message in refused, refused
        assert (root.read_bytes(), child.read_bytes()) == before

    result = await call_tool_text(
        server, "variant_set_component_override", {**base, "native_kicad": True}
    )
    assert "native variant 'lite'" in result, result
    assert root.read_bytes() == before[0]
    assert child.read_bytes() != before[1]
    assert _bom_refs(executable, root, "lite") == {"R2"}
    assert _bom_refs(executable, root, None) == {"R1", "R2"}

    # Verified readback identifies the saved repeated-sheet instance, not the
    # display reference in the physical child file. Compare real CLI output.
    snapshot = (root.read_bytes(), child.read_bytes(), (project / "main.kicad_pro").read_bytes())
    for variant, selected in (("lite", "lite"), ("default", None)):
        populated = _bom_refs(executable, root, selected)
        for ref in ("R1", "R2"):
            status = json.loads(
                await call_tool_text(
                    server,
                    "variant_get_component_status",
                    {"variant": variant, "reference": ref, "native_kicad": True},
                )
            )
            assert status["populated"] is (ref in populated)
            assert status["dnp"] is (ref not in populated)
            assert status["status_scope"] == "saved_native_schematic_population"
            assert status["native_kicad_effective"] is True
            assert status["pcb_population_verified"] is False
    assert (
        root.read_bytes(),
        child.read_bytes(),
        (project / "main.kicad_pro").read_bytes(),
    ) == snapshot
    assert "Created" in await call_tool_text(server, "variant_create", {"name": "unseen"})
    refused = await call_tool_text(
        server,
        "variant_get_component_status",
        {
            "variant": "unseen",
            "reference": "R1",
            "native_kicad": True,
        },
    )
    assert "Missing or ambiguous saved native variant name" in refused, refused

    # A second variant on the same saved instance must not reorder the first
    # or change its native population on retry.
    assert "Created" in await call_tool_text(server, "variant_create", {"name": "full"})
    result = await call_tool_text(
        server,
        "variant_set_component_override",
        {**base, "variant": "full", "enabled": True, "native_kicad": True},
    )
    assert "native variant 'full'" in result, result
    assert _bom_refs(executable, root, "lite") == {"R2"}
    assert _bom_refs(executable, root, "full") == {"R1", "R2"}

    # Re-authoring is idempotent; explicit populate wins over the earlier DNP.
    after_dnp = child.read_bytes()
    await call_tool_text(server, "variant_set_component_override", {**base, "native_kicad": True})
    assert child.read_bytes() == after_dnp
    await call_tool_text(
        server,
        "variant_set_component_override",
        {**base, "enabled": True, "native_kicad": True},
    )
    assert _bom_refs(executable, root, "lite") == {"R1", "R2"}
    assert _bom_refs(executable, root, None) == {"R1", "R2"}
    assert _bom_refs(executable, root, "full") == {"R1", "R2"}
    populated_status = json.loads(
        await call_tool_text(
            server,
            "variant_get_component_status",
            {
                "variant": "lite",
                "reference": "R1",
                "native_kicad": True,
            },
        )
    )
    assert populated_status["populated"] is True
    assert populated_status["override_source"] == "native_schematic_instance"

    # R2 is a second logical instance of the physical child symbol displaying R1.
    # Use the verified saved identity rather than the visible reference.
    second = {**base, "reference": "R2", "native_kicad": True}
    root_before = root.read_bytes()
    result = await call_tool_text(server, "variant_set_component_override", second)
    assert "Set R2 native variant" in result, result
    assert _bom_refs(executable, root, "lite") == {"R1"}
    assert _bom_refs(executable, root, None) == {"R1", "R2"}
    assert root.read_bytes() == root_before
    result = await call_tool_text(
        server, "variant_set_component_override", {**second, "enabled": True}
    )
    assert "Set R2 native variant" in result, result
    assert _bom_refs(executable, root, "lite") == {"R1", "R2"}

    # A legacy metadata name alias must never rewrite the existing native flag.
    assert "Created" in await call_tool_text(server, "variant_create", {"name": "LITE"})
    snapshot = (root.read_bytes(), child.read_bytes(), (project / "main.kicad_pro").read_bytes())
    for name in ("lite", "LITE"):
        refused = await call_tool_text(
            server,
            "variant_set_component_override",
            {**base, "variant": name, "native_kicad": True},
        )
        assert "ambiguous" in refused.lower(), refused
        assert (
            root.read_bytes(),
            child.read_bytes(),
            (project / "main.kicad_pro").read_bytes(),
        ) == snapshot
    assert _bom_refs(executable, root, "lite") == {"R1", "R2"}

    # A native project definition with no symbol differential is a real
    # variant, independent of the custom MCP metadata registry.
    pro = project / "main.kicad_pro"
    payload = json.loads(pro.read_text(encoding="utf-8"))
    payload.setdefault("schematic", {})["variants"] = [
        {"name": "NativeFull", "description": "No differential"}
    ]
    pro.write_text(json.dumps(payload), encoding="utf-8")
    snapshot = (root.read_bytes(), child.read_bytes(), pro.read_bytes())
    assert _bom_refs(executable, root, "NativeFull") == {"R1", "R2"}
    for ref in ("R1", "R2"):
        status = json.loads(
            await call_tool_text(
                server,
                "variant_get_component_status",
                {"variant": "NativeFull", "reference": ref, "native_kicad": True},
            )
        )
        assert status["populated"] is True and status["native_kicad_effective"] is True
    assert (root.read_bytes(), child.read_bytes(), pro.read_bytes()) == snapshot

    # KiCad's native sheet-level population override applies to the second
    # instance even though the physical child file displays R1.
    changed, count = re.subn(
        r'(\(page\s+"3"\s*\))',
        r'\1 (variant (name "lite") (dnp yes))',
        root.read_text(encoding="utf-8"),
        count=1,
    )
    assert count == 1
    root.write_text(changed, encoding="utf-8")
    assert _bom_refs(executable, root, "lite") == {"R1"}
    assert _bom_refs(executable, root, None) == {"R1", "R2"}
    # Remove only the metadata alias to reach the actual native boundary.
    await call_tool_text(server, "variant_delete", {"name": "LITE"})
    snapshot = (root.read_bytes(), child.read_bytes(), (project / "main.kicad_pro").read_bytes())
    for tool, args in (
        ("variant_get_component_status", {"variant": "lite", "reference": "R2"}),
        ("variant_set_component_override", base),
    ):
        refused = await call_tool_text(server, tool, {**args, "native_kicad": True})
        assert "sheet-instance variant" in refused, refused
        assert (
            root.read_bytes(),
            child.read_bytes(),
            (project / "main.kicad_pro").read_bytes(),
        ) == snapshot
