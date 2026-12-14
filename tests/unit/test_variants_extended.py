"""Unit tests for variant extended tools (FAZ 10.2).
Tools: variant_clone, variant_delete, variant_get_component_status,
variant_export_manufacturing_package, variant_export_schematic.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kicad_mcp.server import create_server
from kicad_mcp.tools.variants import (
    _load_state,
    _save_state,
    _variant_names,
)
from tests.conftest import call_tool_text
from tests.unit.test_variant_diff import _write_variant_schematic

pytestmark = pytest.mark.mcp_mode("write")


@pytest.mark.anyio
async def test_variant_clone_creates_new(sample_project: Path) -> None:
    _save_state(_load_state())
    state = _load_state()
    assert "default" in state["variants"]

    state["variants"]["v1"] = {"overrides": {}}
    _save_state(state)

    server = create_server()
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    result = await call_tool_text(server, "variant_clone", {"name": "v1", "new_name": "v2"})
    assert "v2" in result

    state = _load_state()
    assert "v2" in state["variants"]


@pytest.mark.anyio
async def test_variant_clone_rejects_duplicate(sample_project: Path) -> None:
    state = _load_state()
    state["variants"]["dup"] = {"overrides": {}}
    _save_state(state)

    server = create_server()
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    result = await call_tool_text(server, "variant_clone", {"name": "default", "new_name": "dup"})
    assert "already exists" in result.lower()


@pytest.mark.anyio
async def test_variant_delete_removes(sample_project: Path) -> None:
    state = _load_state()
    state["variants"]["to_delete"] = {"overrides": {}}
    _save_state(state)

    assert "to_delete" in _variant_names(_load_state())
    server = create_server()
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    result = await call_tool_text(server, "variant_delete", {"name": "to_delete"})
    assert "Deleted" in result
    assert "to_delete" not in _variant_names(_load_state())


@pytest.mark.anyio
async def test_variant_delete_rejects_default(sample_project: Path) -> None:
    server = create_server()
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    result = await call_tool_text(server, "variant_delete", {"name": "default"})
    assert "default" in result.lower()


@pytest.mark.anyio
async def test_variant_get_component_status_missing(sample_project: Path) -> None:
    server = create_server()
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    result = await call_tool_text(
        server, "variant_get_component_status", {"variant": "default", "reference": "ZZ99"}
    )
    assert "not found" in result.lower()


@pytest.mark.anyio
async def test_variant_dnp_status(sample_project: Path) -> None:
    """Verify DNP (Do Not Populate) flag is reflected in component status."""
    state = _load_state()
    # Set up a variant with a DNP override for an existing component
    # The sample_project fixture has components; we set R1 as DNP
    if "variants" not in state:
        state["variants"] = {"default": {"overrides": {}}}
    state["variants"]["dnp_test"] = {
        "overrides": {
            "R1": {"fitted": False, "dnp": True, "exclude_from_bom": False},
        }
    }
    _save_state(state)

    server = create_server()
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    result = await call_tool_text(
        server, "variant_get_component_status", {"variant": "dnp_test", "reference": "R1"}
    )
    assert "false" in result.lower() or "dnp" in result.lower()


@pytest.mark.anyio
async def test_variant_override_reports_it_is_not_native_kicad_state(
    sample_project: Path,
) -> None:
    """MCP overrides are project metadata; native kicad-cli exports never see them."""
    _write_variant_schematic(sample_project)
    server = create_server()
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    await call_tool_text(server, "variant_create", {"name": "lite"})

    reply = await call_tool_text(
        server,
        "variant_set_component_override",
        {"variant": "lite", "reference": "R1", "enabled": False},
    )
    assert "MCP project metadata" in reply
    assert "native KiCad" in reply

    overridden = json.loads(
        await call_tool_text(
            server, "variant_get_component_status", {"variant": "lite", "reference": "R1"}
        )
    )
    assert overridden["override_source"] == "mcp_project_metadata"
    assert overridden["native_kicad_effective"] is False

    untouched = json.loads(
        await call_tool_text(
            server, "variant_get_component_status", {"variant": "lite", "reference": "R2"}
        )
    )
    assert untouched["override_source"] == "schematic"
    assert untouched["native_kicad_effective"] is False
    assert untouched["status_scope"] == "mcp_metadata_preview"


def _native_variant_project(sample_project: Path, project_name: str) -> Path:
    _write_variant_schematic(sample_project)
    schematic = sample_project / "demo.kicad_sch"
    schematic.write_text(
        schematic.read_text(encoding="utf-8").replace("KiCadMCP", project_name),
        encoding="utf-8",
    )
    return schematic


@pytest.mark.anyio
async def test_native_override_writes_only_the_selected_instance(sample_project: Path) -> None:
    schematic = _native_variant_project(sample_project, "demo")
    server = create_server()
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    await call_tool_text(server, "variant_create", {"name": "lite"})
    before = schematic.read_text(encoding="utf-8")

    reply = await call_tool_text(
        server,
        "variant_set_component_override",
        {"variant": "lite", "reference": "R2", "enabled": False, "native_kicad": True},
    )

    after = schematic.read_text(encoding="utf-8")
    assert "native variant 'lite' override to DNP" in reply
    assert after.count('(variant (name "lite") (dnp yes))') == 1
    assert after.replace(' (variant (name "lite") (dnp yes))', "", 1).split() == before.split()
    # Native writes never touch the MCP metadata the manufacturing gate inspects.
    assert not _load_state()["variants"]["lite"].get("overrides")
    preview = json.loads(
        await call_tool_text(
            server, "variant_get_component_status", {"variant": "lite", "reference": "R2"}
        )
    )
    assert preview["native_kicad_effective"] is False
    assert preview["status_scope"] == "mcp_metadata_preview"


@pytest.mark.anyio
async def test_native_override_refuses_unqualified_requests_without_writing(
    sample_project: Path,
) -> None:
    schematic = _native_variant_project(sample_project, "someone-else")
    server = create_server()
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    await call_tool_text(server, "variant_create", {"name": "lite"})
    before = schematic.read_bytes()
    base = {"variant": "lite", "reference": "R2", "enabled": False, "native_kicad": True}

    for arguments, message in (
        ({**base, "value": "1k"}, "population flag"),
        ({**base, "footprint": "Lib:X"}, "population flag"),
        ({**base, "variant": "default"}, "default"),
        # The instance belongs to a different project, so no saved path matches.
        (base, "exactly one saved instance"),
    ):
        assert message in await call_tool_text(server, "variant_set_component_override", arguments)
        assert schematic.read_bytes() == before


@pytest.mark.anyio
async def test_native_override_refuses_ambiguous_metadata_variant_names(
    sample_project: Path,
) -> None:
    schematic = _native_variant_project(sample_project, "demo")
    server = create_server()
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    for name in ("lite", "LITE"):
        assert "Created" in await call_tool_text(server, "variant_create", {"name": name})
    before = schematic.read_bytes()
    metadata = (sample_project / "demo.kicad_pro").read_bytes()
    for variant in ("lite", "LITE"):
        reply = await call_tool_text(
            server,
            "variant_set_component_override",
            {"variant": variant, "reference": "R2", "enabled": False, "native_kicad": True},
        )
        assert "ambiguous" in reply.lower(), reply
        assert schematic.read_bytes() == before
        assert (sample_project / "demo.kicad_pro").read_bytes() == metadata


@pytest.mark.parametrize("reason", ["flat", "metadata_override", "alias"])
def test_native_status_refuses_unqualified_metadata_or_hierarchy(monkeypatch, reason) -> None:
    from kicad_mcp.tools import schematic_transfer, variants

    state = {"default_variant": "default", "variants": {"lite": {"overrides": {}}}}
    if reason == "metadata_override":
        state["variants"]["lite"]["overrides"]["R1"] = {"dnp": True}
    elif reason == "alias":
        state["variants"]["LITE"] = {"overrides": {}}

    def hierarchy():
        assert reason == "flat", "Invalid metadata must be refused before native export"
        return None

    monkeypatch.setattr(variants, "_load_state", lambda: state)
    monkeypatch.setattr(schematic_transfer, "_hierarchy_sync_evidence", hierarchy)
    with pytest.raises(ValueError, match="hierarchy|not verified|Ambiguous"):
        variants.variant_get_component_status("lite", "R1", native_kicad=True)
