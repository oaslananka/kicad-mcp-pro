"""Outside-in contract tests for the two supported native solver families (#947)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kicad_mcp.analysis import solver_provider as api
from kicad_mcp.analysis.solver_provider import SolverRequest


def divider(**changes: object) -> SolverRequest:
    return api.SolverRequest.model_validate(
        {
            "problem": {
                "analysis": "dc_divider",
                "voltage_v": 10.0,
                "series_resistance_ohm": 1000.0,
                "load_resistance_ohm": 2000.0,
                **changes,
            }
        }
    )


def thermal(**changes: object) -> SolverRequest:
    return api.SolverRequest.model_validate(
        {
            "problem": {
                "analysis": "steady_thermal_plate",
                "width_m": 1.0,
                "height_m": 1.0,
                "conductivity_w_m_k": 2.0,
                "left_temperature_k": 300.0,
                "right_temperature_k": 400.0,
                "grid_nodes_per_side": 5,
                **changes,
            }
        }
    )


def test_capability_and_digest_are_bound_to_normalized_physical_inputs() -> None:
    request = divider()
    assert request.problem.analysis == "dc_divider"
    assert len(request.input_sha256) == 64
    assert request.input_sha256 == divider(voltage_v=10).input_sha256
    assert request.input_sha256 != divider(load_resistance_ohm=3000).input_sha256
    assert request.input_sha256 != thermal().input_sha256
    assert (
        request.input_sha256
        == api.SolverRequest.model_validate_json(request.model_dump_json()).input_sha256
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("voltage_v", float("nan")),
        ("voltage_v", float("inf")),
        ("voltage_v", True),
        ("series_resistance_ohm", 0),
        ("load_resistance_ohm", -1),
        ("load_resistance_ohm", "2000"),
        ("command", "arbitrary"),
        ("path", "/etc/passwd"),
    ],
)
def test_invalid_electrical_requests_cannot_enter_provider(field, value) -> None:
    with pytest.raises(ValidationError):
        divider(**{field: value})


@pytest.mark.parametrize(
    "field,value",
    [
        ("width_m", 0),
        ("height_m", float("inf")),
        ("conductivity_w_m_k", -1),
        ("left_temperature_k", -0.1),
        ("right_temperature_k", float("nan")),
        ("grid_nodes_per_side", 2),
        ("grid_nodes_per_side", 1000000),
        ("grid_nodes_per_side", True),
        ("sif", "untrusted deck"),
    ],
)
def test_invalid_thermal_requests_cannot_enter_provider(field, value) -> None:
    with pytest.raises(ValidationError):
        thermal(**{field: value})


def test_request_limits_are_bounded_and_part_of_execution_identity() -> None:
    original = divider()
    small = api.SolverRequest.model_validate(
        {"problem": original.problem.model_dump(), "limits": {"wall_seconds": 5}}
    )
    assert small.input_sha256 == original.input_sha256
    assert small.execution_sha256 != original.execution_sha256
    for limits in (
        {"wall_seconds": 0},
        {"wall_seconds": 301},
        {"memory_mib": 100000},
        {"scratch_mib": 0},
        {"tasks": True},
    ):
        payload = {"problem": original.problem.model_dump(), "limits": limits}
        with pytest.raises(ValidationError):
            api.SolverRequest.model_validate(payload)


def test_constructed_invalid_request_is_revalidated() -> None:
    valid = divider()
    invalid = valid.model_copy(
        update={"problem": valid.problem.model_copy(update={"load_resistance_ohm": -1.0})}
    )
    with pytest.raises(ValidationError):
        api.SolverRequest.model_validate(invalid)


def success_payload() -> dict[str, object]:
    return {
        "request": divider(),
        "status": "succeeded",
        "engine": {
            "name": "ngspice",
            "version": "42",
            "binary_sha256": "a" * 64,
            "runtime_sha256": "b" * 64,
            "host_sha256": "c" * 64,
        },
        "generated_input_sha256": "c" * 64,
        "diagnostics_sha256": "e" * 64,
        "artifact": {"name": "divider.data", "sha256": "d" * 64, "size_bytes": 64},
        "measurement": {"analysis": "dc_divider", "voltage_v": 6.66666667},
    }


def test_result_records_reference_measurement_and_engine_identity() -> None:
    payload = success_payload()
    result = api.SolverResult.model_validate(payload)
    assert result.status == "succeeded"
    assert result.release_grade is False
    assert result.measurement.voltage_v == pytest.approx(20 / 3)
    assert result.measurement.unit == "V"
    assert result.request.input_sha256 == divider().input_sha256
    assert len(result.evidence_sha256) == 64
    payload["engine"] = {
        "name": "ngspice",
        "version": "43",
        "binary_sha256": "e" * 64,
        "runtime_sha256": "b" * 64,
        "host_sha256": "c" * 64,
    }
    assert api.SolverResult.model_validate(payload).evidence_sha256 != result.evidence_sha256


@pytest.mark.parametrize(
    "changes",
    [
        {"measurement": {"analysis": "dc_divider", "voltage_v": 3.0}},
        {"measurement": {"analysis": "dc_divider", "voltage_v": float("nan")}},
        {"measurement": {"analysis": "dc_divider", "voltage_v": 6.66666667, "unit": "K"}},
        {"engine": None},
        {"artifact": None},
        {"generated_input_sha256": None},
        {"diagnostics_sha256": None},
        {
            "engine": {
                "name": "elmer",
                "version": "26.2",
                "binary_sha256": "a" * 64,
                "runtime_sha256": "b" * 64,
                "host_sha256": "c" * 64,
            }
        },
        {"release_grade": True},
        {"status": "non_converged"},
    ],
)
def test_invalid_or_mismatched_success_cannot_become_evidence(changes) -> None:
    payload = {**success_payload(), **changes}
    with pytest.raises(ValidationError):
        api.SolverResult.model_validate(payload)


@pytest.mark.parametrize(
    "status",
    ["unavailable", "timeout", "cancelled", "busy", "resource_limit", "non_converged", "failed"],
)
def test_failure_never_carries_measurement_or_success_artifact(status) -> None:
    result = api.SolverResult.model_validate(
        {"request": divider(), "status": status, "detail": "No verified result"}
    )
    assert result.measurement is None
    assert result.artifact is None
    assert result.release_grade is False
    assert result.evidence_sha256 is None


def thermal_payload() -> dict[str, object]:
    return {
        "request": thermal(grid_nodes_per_side=3),
        "status": "succeeded",
        "engine": {
            "name": "elmer",
            "version": "26.2",
            "binary_sha256": "a" * 64,
            "runtime_sha256": "b" * 64,
            "host_sha256": "c" * 64,
        },
        "generated_input_sha256": "c" * 64,
        "diagnostics_sha256": "e" * 64,
        "artifact": {"name": "thermal.ep", "sha256": "d" * 64, "size_bytes": 500},
        "measurement": {
            "analysis": "steady_thermal_plate",
            "temperatures_k": (300.0, 350.0, 400.0) * 3,
            "iterations": 2,
            "relative_change": 0.0,
        },
    }


def test_thermal_success_requires_all_nodes_and_convergence() -> None:
    payload = thermal_payload()
    result = api.SolverResult.model_validate(payload)
    assert result.measurement.unit == "K"
    assert result.measurement.temperatures_k[4] == 350.0
    for changes in (
        {"temperatures_k": (300.0, 350.0, 400.0)},
        {"relative_change": 0.01},
        {"temperatures_k": (300.0, 350.0, 400.0, 300.0, 300.0, 400.0, 300.0, 350.0, 400.0)},
    ):
        measurement = result.measurement.model_dump()
        with pytest.raises(ValidationError):
            api.SolverResult.model_validate({**payload, "measurement": {**measurement, **changes}})


def test_result_rejects_measurement_from_other_capability() -> None:
    electrical = {**success_payload(), "measurement": thermal_payload()["measurement"]}
    thermal_result = {**thermal_payload(), "measurement": success_payload()["measurement"]}
    with pytest.raises(ValidationError, match="Electrical measurement capability mismatch"):
        api.SolverResult.model_validate(electrical)
    with pytest.raises(ValidationError, match="Thermal measurement capability mismatch"):
        api.SolverResult.model_validate(thermal_result)


def test_result_rejects_wrong_grid_size_and_engine() -> None:
    wrong_grid = {**thermal_payload(), "request": thermal(grid_nodes_per_side=5)}
    wrong_engine = {**thermal_payload(), "engine": success_payload()["engine"]}
    with pytest.raises(ValidationError, match="requires every grid node"):
        api.SolverResult.model_validate(wrong_grid)
    with pytest.raises(ValidationError, match="Thermal engine or artifact mismatch"):
        api.SolverResult.model_validate(wrong_engine)
