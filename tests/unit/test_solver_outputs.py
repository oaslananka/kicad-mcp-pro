"""Native reference artifacts and hostile/truncated result rejection."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from kicad_mcp.analysis import solver_outputs as output
from kicad_mcp.analysis.solver_provider import DividerProblem, SolverRequest, ThermalPlateProblem

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "solver_provider"


def _native_fixture(name: str) -> tuple[bytes, bytes]:
    fixture = json.loads((FIXTURES / f"{name}.json").read_text())
    artifact = fixture["artifact"].encode("ascii")
    assert hashlib.sha256(artifact).hexdigest() == fixture["artifact_sha256"]
    return artifact, fixture["log"].encode("ascii")


def test_native_divider_measurement_is_bound_to_input_voltage() -> None:
    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )
    raw, log = _native_fixture("ngspice")
    measured = output.parse_measurement(request, raw, log)
    assert measured.voltage_v == 8
    assert measured.unit == "V"
    for artifact, console in (
        (raw.replace(b"1.20000000e+01", b"1.10000000e+01"), log),
        (raw.replace(b"8.00000000e+00", b"nan"), log),
        (raw + b"1 2\n", log),
        (raw, log.replace(b"No. of Data Rows : 1", b"No. of Data Rows : 0")),
        (raw, log + b"\nError: analysis failed\n"),
        (raw, log.replace(b"ngspice-42 done", b"ngspice-42 aborted")),
        (b"", log),
        (raw + b"\x00", log),
        (raw, b"x" * (1024 * 1024 + 1)),
    ):
        with pytest.raises(ValueError):
            output.parse_measurement(request, artifact, console)


def test_native_thermal_measurement_requires_matching_mesh_and_final_convergence() -> None:
    request = SolverRequest(
        problem=ThermalPlateProblem(
            width_m=2,
            height_m=4,
            conductivity_w_m_k=3,
            left_temperature_k=310,
            right_temperature_k=370,
            grid_nodes_per_side=3,
        )
    )
    raw, log = _native_fixture("elmer")
    measured = output.parse_measurement(request, raw, log)
    assert measured.temperatures_k == (310.0, 340.0, 370.0) * 3
    assert measured.iterations == 2
    assert measured.relative_change == 0
    for artifact, console in (
        (
            raw.replace(b"1.00000000E+000  2.00000000E+000", b"0.00000000E+000  2.00000000E+000"),
            log,
        ),
        (raw.rsplit(b"\n", 2)[0] + b"\n", log),
        (
            raw.replace(
                b"body1   303       0       1       4", b"body1   303       0       1       8"
            ),
            log,
        ),
        (raw.replace(b"#time       2      2", b"#time       3      2"), log),
        (
            raw.replace(
                b"2.00000000E+000\n  3.10000000E+002", b"3.00000000E+000\n  3.10000000E+002"
            ),
            log,
        ),
        (raw.replace(b"3.40000000E+002", b"nan"), log),
        (raw, log.replace(b"ComputeChange: SS (ITER=1)", b"ComputeChange: SS (ITER=3)")),
        (raw, log.replace(b"ComputeChange: SS (ITER=1)", b"ignored")),
        (b"9 16 1 5 scalar: Temperature\n", log),
        (raw.replace(b"scalar: Temperature", b"scalar: Pressure"), log),
        (raw.replace(b"#File started at:", b"#invalid:"), log),
        (raw.replace(b"#endgroup all", b"#badgroup"), log),
        (raw, log.replace(b"ALL DONE", b"ABORTED")),
        (
            raw,
            log.replace(b"0.0000000     ) :: heat equation", b"0.1000000     ) :: heat equation"),
        ),
    ):
        with pytest.raises(ValueError):
            output.parse_measurement(request, artifact, console)
