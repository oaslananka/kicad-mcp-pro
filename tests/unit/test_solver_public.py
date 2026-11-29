"""Operator configuration and the reference-only public solver workflow."""

from __future__ import annotations

import json
import sys
from importlib import import_module
from pathlib import Path

import pytest

from kicad_mcp.analysis.solver_provider import DividerProblem, SolverRequest


@pytest.mark.skipif(sys.platform != "linux", reason="Linux runtime manifest")
def test_manifest_pins_exact_runtime_and_rejects_unsafe_inputs(tmp_path: Path) -> None:
    api = import_module("kicad_mcp.analysis.solver_manifest")
    root = tmp_path / "runtime"
    root.mkdir()
    path = tmp_path / "approved.json"
    entry = {
        "root": str(root),
        "version": "42",
        "binary_sha256": "a" * 64,
        "runtime_sha256": "b" * 64,
        "host_sha256": "c" * 64,
    }
    path.write_text(json.dumps({"ngspice": entry}))
    path.chmod(0o600)
    runtime = api.load_runtime(path, "ngspice")
    assert runtime.root == root
    assert runtime.runtime_sha256 == "b" * 64
    assert api.load_runtime(path, "elmer") is None
    assert api.load_runtime(None, "ngspice") is None
    with pytest.raises(ValueError):
        api.load_runtime(Path("approved.json"), "ngspice")
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(ValueError):
        api.load_runtime(link, "ngspice")
    for bad in (
        {"ngspice": {**entry, "root": "relative"}},
        {"ngspice": {**entry, "runtime_sha256": "bad"}},
        {"ngspice": {**entry, "command": "shell"}},
        {"unknown": entry},
    ):
        path.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            api.load_runtime(path, "ngspice")
    path.write_text(" " * 65537)
    with pytest.raises(ValueError):
        api.load_runtime(path, "ngspice")


def test_missing_configuration_is_structured_unavailable() -> None:
    api = import_module("kicad_mcp.analysis.solver_public")
    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )
    result = api.run_reference(request, None)
    assert result["result"]["status"] == "unavailable"
    assert result["scope"] == "reference_model_only"
    assert result["result"]["release_grade"] is False
    assert result["evidence_graph"] is None


def test_public_tool_registry_and_experimental_mode() -> None:
    from kicad_mcp.capabilities import AccessTier, get
    from kicad_mcp.operating_modes import OperatingMode, tool_required_mode
    from kicad_mcp.tools.router import TOOL_CATEGORIES, tools_for_profile

    name = "sim_run_physics_reference"
    assert name in TOOL_CATEGORIES["simulation"]["tools"]
    for profile in ("default", "review", "build", "release"):
        assert name not in tools_for_profile(profile)
    assert tool_required_mode(name) == OperatingMode.EXPERIMENTAL
    record = get(name)
    assert record is not None
    assert record.tier == AccessTier.READ
    assert not record.writes_files
    assert record.runtime.value == "local_physics"


def test_adapter_does_not_treat_ngspice_installation_as_bounded_physics() -> None:
    from kicad_mcp.adapter_matrix import AdapterRuntimeContext, decision_for_tool

    name = "sim_run_physics_reference"
    blocked = decision_for_tool(name, AdapterRuntimeContext(ngspice_available=True))
    assert not blocked.available
    available = decision_for_tool(name, AdapterRuntimeContext(local_physics_available=True))
    assert available.available
    assert available.backend.value == "local-physics"


@pytest.mark.asyncio
async def test_registered_mcp_tool_returns_unavailable_without_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from mcp.server.mcpserver import MCPServer

    from kicad_mcp.tools import simulation

    monkeypatch.setattr(
        simulation, "get_config", lambda: SimpleNamespace(physics_solver_manifest=None)
    )
    server = MCPServer("reference-test")
    simulation.register(server)
    tool = next(
        t for t in server._tool_manager.list_tools() if t.name == "sim_run_physics_reference"
    )
    result = json.loads(
        await tool.fn(
            SolverRequest(
                problem=DividerProblem(
                    voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000
                )
            )
        )
    )
    assert result["result"]["status"] == "unavailable"
    assert result["artifacts"] is None
    assert set(tool.parameters["properties"]) == {"request", "include_artifacts"}


def test_runtime_preflight_without_manifest_is_unavailable() -> None:
    api = import_module("kicad_mcp.analysis.solver_manifest")
    assert api.physics_preflight(None) is False


def test_preflight_only_advertises_verified_runtime(tmp_path, monkeypatch) -> None:
    from kicad_mcp.analysis import solver_launcher, solver_manifest, solver_runtime

    monkeypatch.setattr(solver_launcher, "_environment", lambda: (tmp_path, {}))
    monkeypatch.setattr(solver_launcher, "_unit_state", lambda env: {})
    monkeypatch.setattr(solver_manifest, "load_runtime", lambda path, name: None)
    assert not solver_manifest.physics_preflight(tmp_path / "manifest")
    approved = solver_runtime.ApprovedRuntime(
        "elmer", tmp_path, "26.2", "a" * 64, "b" * 64, "c" * 64
    )
    monkeypatch.setattr(
        solver_manifest, "load_runtime", lambda path, name: approved if name == "elmer" else None
    )
    seen = []
    monkeypatch.setattr(solver_runtime, "identify_runtime", lambda runtime: seen.append(runtime))
    assert solver_manifest.physics_preflight(tmp_path / "manifest")
    assert seen == [approved]

    def invalid(runtime):
        raise ValueError("changed host")

    monkeypatch.setattr(solver_runtime, "identify_runtime", invalid)
    assert not solver_manifest.physics_preflight(tmp_path / "manifest")


def test_preflight_service_timeout_is_unavailable(tmp_path, monkeypatch) -> None:
    from kicad_mcp.analysis import solver_launcher, solver_manifest

    monkeypatch.setattr(solver_launcher, "_environment", lambda: (tmp_path, {}))

    def timed_out(env):
        raise solver_launcher.subprocess.TimeoutExpired("systemctl", 4)

    monkeypatch.setattr(solver_launcher, "_unit_state", timed_out)
    assert not solver_manifest.physics_preflight(tmp_path / "manifest")


@pytest.mark.skipif(sys.platform != "linux", reason="Linux manifest boundary")
def test_duplicate_manifest_keys_rejected(tmp_path) -> None:
    from kicad_mcp.analysis import solver_manifest

    manifest = tmp_path / "manifest.json"
    manifest.write_text('{"ngspice":null,"ngspice":null}')
    manifest.chmod(0o600)
    with pytest.raises(ValueError, match="Duplicate"):
        solver_manifest.load_runtime(manifest, "ngspice")


def test_public_invalid_manifest_returns_unavailable(monkeypatch) -> None:
    from kicad_mcp.analysis import solver_public

    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )

    def invalid(path, engine):
        raise ValueError("invalid manifest")

    monkeypatch.setattr(solver_public, "load_runtime", invalid)
    result = solver_public.run_reference(request, Path("invalid"), include_artifacts=True)
    assert result["result"]["status"] == "unavailable"
    assert result["evidence_graph"] is None
    assert result["artifacts"] is None
