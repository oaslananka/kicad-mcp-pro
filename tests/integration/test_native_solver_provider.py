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
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep

import pytest

from kicad_mcp.analysis.solver_launcher import _environment, _exclusive, _unit_state
from kicad_mcp.analysis.solver_provider import DividerProblem, SolverRequest, ThermalPlateProblem
from kicad_mcp.analysis.solver_runtime import ApprovedRuntime, EngineName
from kicad_mcp.analysis.solver_service import SolveOutcome, solve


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
