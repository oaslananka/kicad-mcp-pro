"""Opt-in native acceptance for two approved offline runtimes on Linux (#947).

Set KICAD_MCP_TEST_NATIVE_SOLVER_CONFIG to an operator-owned JSON manifest with
ngspice and elmer entries containing root, version, binary_sha256 and runtime_sha256.
Never auto-discover, download or install a solver during tests.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep

import pytest

from kicad_mcp.analysis.solver_evidence import attach_solver_evidence, solver_input_hashes
from kicad_mcp.analysis.solver_launcher import _environment, _exclusive, _unit_state
from kicad_mcp.analysis.solver_provider import DividerProblem, SolverRequest, ThermalPlateProblem
from kicad_mcp.analysis.solver_runtime import ApprovedRuntime, EngineName, identify_runtime
from kicad_mcp.analysis.solver_service import SolveOutcome, solve
from kicad_mcp.ir.engineering_graph import (
    EngineeringGraph,
    GraphEntity,
    GraphEntityKind,
    canonical_entity_id,
)
from kicad_mcp.project.evidence_freshness import EvidenceFreshnessState, assess_evidence_freshness


@pytest.fixture
def runtimes() -> dict[EngineName, ApprovedRuntime]:
    manifest = os.environ.get("KICAD_MCP_TEST_NATIVE_SOLVER_CONFIG")
    if not manifest or platform.system() != "Linux":
        pytest.skip("Native solver runtime manifest and Linux isolation are required")
    data = json.loads(Path(manifest).read_text())
    return {
        name: ApprovedRuntime(
            name,
            Path(data[name]["root"]),
            data[name]["version"],
            data[name]["binary_sha256"],
            data[name]["runtime_sha256"],
        )
        for name in ("ngspice", "elmer")
    }


def _thermal(n: int) -> SolverRequest:
    return SolverRequest(
        problem=ThermalPlateProblem(
            width_m=2,
            height_m=4,
            conductivity_w_m_k=3,
            left_temperature_k=310,
            right_temperature_k=370,
            grid_nodes_per_side=n,
        )
    )


def _assert_success(outcome: SolveOutcome) -> None:
    result = outcome.result
    assert result.status == "succeeded", result.detail
    assert result.release_grade is False
    assert result.artifact and outcome.artifact and outcome.log
    assert result.artifact.sha256 == hashlib.sha256(outcome.artifact).hexdigest()
    assert result.diagnostics_sha256 == hashlib.sha256(outcome.log).hexdigest()
    _, env = _environment()
    assert _unit_state(env)["ActiveState"] == "inactive"


def test_native_divider(runtimes: dict[EngineName, ApprovedRuntime]) -> None:
    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )
    outcome = solve(request, runtimes["ngspice"])
    _assert_success(outcome)
    assert outcome.result.measurement and outcome.result.measurement.analysis == "dc_divider"
    assert outcome.result.measurement.voltage_v == pytest.approx(8)


@pytest.mark.parametrize("n", [3, 5])
def test_native_thermal(runtimes: dict[EngineName, ApprovedRuntime], n: int) -> None:
    outcome = solve(_thermal(n), runtimes["elmer"])
    _assert_success(outcome)
    measurement = outcome.result.measurement
    assert measurement and measurement.analysis == "steady_thermal_plate"
    expected = tuple(310 + 60 * x / (n - 1) for _ in range(n) for x in range(n))
    assert measurement.temperatures_k == pytest.approx(expected, abs=1e-5)
    assert measurement.relative_change <= 1e-10


def test_native_busy(runtimes: dict[EngineName, ApprovedRuntime]) -> None:
    directory, _ = _environment()
    with _exclusive(directory):
        outcome = solve(_thermal(3), runtimes["elmer"])
    assert outcome.result.status == "busy"
    assert outcome.artifact is None and outcome.result.evidence_sha256 is None


def test_native_active_cancellation(runtimes: dict[EngineName, ApprovedRuntime]) -> None:
    cancel = Event()
    outcomes: list[SolveOutcome] = []
    thread = Thread(
        target=lambda: outcomes.append(solve(_thermal(41), runtimes["elmer"], cancel=cancel))
    )
    _, env = _environment()
    thread.start()
    deadline = monotonic() + 8
    observed = False
    try:
        while thread.is_alive() and monotonic() < deadline:
            state = _unit_state(env)
            if state["ActiveState"] == "active" and state["Description"].startswith(
                "kicad-mcp-physics-"
            ):
                observed = True
                break
            sleep(0.025)
    finally:
        cancel.set()
        thread.join(timeout=35)
    assert observed and not thread.is_alive() and outcomes
    assert outcomes[0].result.status == "cancelled"
    assert outcomes[0].artifact is None and outcomes[0].result.evidence_sha256 is None
    assert _unit_state(env)["ActiveState"] == "inactive"


@pytest.mark.parametrize("engine", ["ngspice", "elmer"])
def test_native_evidence_freshness(
    runtimes: dict[EngineName, ApprovedRuntime], engine: EngineName
) -> None:
    request = (
        _thermal(3)
        if engine == "elmer"
        else SolverRequest(
            problem=DividerProblem(
                voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000
            )
        )
    )
    outcome = solve(request, runtimes[engine])
    _assert_success(outcome)
    graph = EngineeringGraph("native-reference-fixture")
    dependency = canonical_entity_id(
        graph.project_key, GraphEntityKind.CONSTRAINT, "fixture-geometry"
    )
    graph.add_entity(GraphEntity(dependency, GraphEntityKind.CONSTRAINT, "fixture-geometry"))
    record = attach_solver_evidence(
        graph,
        outcome,
        case_id=engine,
        source_revision="fixture-v1",
        source_sha256=request.input_sha256,
        project_inputs={dependency: "a" * 64},
        captured_at=datetime.now(UTC),
        dependency_manifest_complete=True,
    )
    before = EngineeringGraph.from_document(graph.to_document())
    hashes = {
        dependency: "a" * 64,
        **solver_input_hashes(
            graph.project_key, engine, request, identify_runtime(runtimes[engine])
        ),
    }
    assert (
        assess_evidence_freshness(
            record, before=before, after=graph, current_hashes=hashes, mutation_scope_known=True
        ).state
        == EvidenceFreshnessState.STILL_VALID
    )
    hashes[dependency] = "b" * 64
    assert (
        assess_evidence_freshness(
            record, before=before, after=graph, current_hashes=hashes, mutation_scope_known=True
        ).state
        == EvidenceFreshnessState.INVALIDATED
    )


@pytest.mark.parametrize("engine", ["ngspice", "elmer"])
def test_native_public_reference_evidence(
    runtimes: dict[EngineName, ApprovedRuntime], engine: EngineName
) -> None:
    import base64

    from kicad_mcp.analysis.solver_manifest import physics_preflight
    from kicad_mcp.analysis.solver_public import run_reference

    manifest = Path(os.environ["KICAD_MCP_TEST_NATIVE_SOLVER_CONFIG"])
    assert manifest.is_file() and physics_preflight(manifest)
    request = (
        _thermal(3)
        if engine == "elmer"
        else SolverRequest(
            problem=DividerProblem(
                voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000
            )
        )
    )
    payload = run_reference(request, manifest, include_artifacts=True)
    result = payload["result"]
    assert result["status"] == "succeeded", result
    assert result["release_grade"] is False
    assert payload["scope"] == "reference_model_only"
    assert payload["evidence_record"]["dependency_manifest_complete"] is True
    graph = EngineeringGraph.from_document(payload["evidence_graph"])
    assert graph.project_key.startswith("solver-reference:")
    raw = payload["artifacts"]
    assert (
        hashlib.sha256(base64.b64decode(raw["measurement"], validate=True)).hexdigest()
        == result["artifact"]["sha256"]
    )
    assert (
        hashlib.sha256(base64.b64decode(raw["diagnostics"], validate=True)).hexdigest()
        == result["diagnostics_sha256"]
    )


def _resource_fixture(tmp_path: Path, scenario: str) -> ApprovedRuntime:
    """Compile only fixed, test-owned native programs; never exposed by the tool."""
    import subprocess

    from kicad_mcp.analysis.solver_runtime import runtime_digest

    root = tmp_path / "approved-test-runtime"
    binary = root / "usr/bin/ngspice"
    binary.parent.mkdir(parents=True)
    for directory in (root, root / "usr", binary.parent):
        directory.chmod(0o700)
    source = tmp_path / "fixture.c"
    body = (
        "sleep(4);"
        if scenario == "timeout"
        else """
        size_t n = 160u * 1024u * 1024u;
        volatile unsigned char *p = malloc(n);
        if (!p) return 2;
        for (size_t i = 0; i < n; i += 4096) p[i] = 1;
        sleep(2);
    """
    )
    source.write_text(
        "#include <stdlib.h>\n#include <unistd.h>\nint main(void) {\n" + body + "\nreturn 0;\n}\n"
    )
    subprocess.run(
        ["/usr/bin/cc", "-O0", str(source), "-o", str(binary)],
        check=True,
        timeout=15,
        capture_output=True,
    )
    return ApprovedRuntime(
        "ngspice",
        root,
        "fixture",
        hashlib.sha256(binary.read_bytes()).hexdigest(),
        runtime_digest(root),
    )


@pytest.mark.parametrize(
    ("scenario", "expected"), [("timeout", "timeout"), ("oom", "resource_limit")]
)
def test_native_service_resource_failure(
    runtimes: dict[EngineName, ApprovedRuntime], tmp_path: Path, scenario: str, expected: str
) -> None:
    from kicad_mcp.analysis.solver_provider import SolverLimits

    runtime = _resource_fixture(tmp_path, scenario)
    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000),
        limits=SolverLimits(wall_seconds=1 if scenario == "timeout" else 10, memory_mib=128),
    )
    outcome = solve(request, runtime)
    assert outcome.result.status == expected, outcome.result
    assert (
        outcome.artifact is None and outcome.log is None and outcome.result.evidence_sha256 is None
    )
    _, env = _environment()
    assert _unit_state(env)["ActiveState"] == "inactive"
    recovered = solve(SolverRequest(problem=request.problem), runtimes["ngspice"])
    _assert_success(recovered)


def test_native_caller_crash_recovers_private_stage(
    runtimes: dict[EngineName, ApprovedRuntime], tmp_path: Path
) -> None:
    import multiprocessing

    from kicad_mcp.analysis.solver_provider import SolverLimits

    runtime = _resource_fixture(tmp_path, "timeout")
    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000),
        limits=SolverLimits(wall_seconds=5),
    )
    directory, env = _environment()
    child = multiprocessing.get_context("spawn").Process(target=solve, args=(request, runtime))
    child.start()
    try:
        deadline = monotonic() + 8
        stage = None
        while child.is_alive() and monotonic() < deadline:
            for path in directory.glob(f"kicad-physics-{child.pid}-*"):
                marker = path / "authorization"
                if marker.is_file():
                    token = marker.read_text().splitlines()[0]
                    state = _unit_state(env)
                    if state["Description"] == token and state["ActiveState"] == "active":
                        stage = path
                        break
            if stage is not None:
                break
            sleep(0.025)
        assert stage is not None, "Did not observe owned active service before crash"
        child.kill()
        child.join(timeout=5)
        assert not child.is_alive() and stage.is_dir()
        deadline = monotonic() + 10
        while monotonic() < deadline and _unit_state(env)["LoadState"] != "not-found":
            sleep(0.05)
        assert _unit_state(env)["LoadState"] == "not-found"
        recovered = solve(SolverRequest(problem=request.problem), runtimes["ngspice"])
        _assert_success(recovered)
        assert not stage.exists()
    finally:
        if child.is_alive():
            child.kill()
            child.join(timeout=5)
        child.close()
