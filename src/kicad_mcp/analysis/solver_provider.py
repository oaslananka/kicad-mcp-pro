"""SolverProvider v1: explicit SI inputs for a finite, local physics capability set.

No caller-supplied decks, executable paths or network permissions are accepted.
The contract describes requested bounds, not proof of runtime enforcement.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Annotated, Literal, Self

from pydantic import ConfigDict, Field, FiniteFloat, field_validator, model_validator

from kicad_mcp.project.hardware_intent_contract import StrictContractModel


class SolverContract(StrictContractModel):
    """Revalidate even model instances copied across a provider boundary."""

    model_config = ConfigDict(strict=True, revalidate_instances="always")


class DividerProblem(SolverContract):
    """Ideal resistive DC voltage divider, using volts and ohms."""

    analysis: Literal["dc_divider"] = "dc_divider"
    voltage_v: FiniteFloat = Field(ge=-1e6, le=1e6)
    series_resistance_ohm: FiniteFloat = Field(ge=1e-6, le=1e9)
    load_resistance_ohm: FiniteFloat = Field(ge=1e-6, le=1e9)

    @field_validator("voltage_v")
    @classmethod
    def normalize_zero(cls, value: float) -> float:
        return 0.0 if value == 0 else value


class ThermalPlateProblem(SolverContract):
    """Uniform rectangular 2-D plate; fixed left/right K, insulated other edges."""

    analysis: Literal["steady_thermal_plate"] = "steady_thermal_plate"
    width_m: FiniteFloat = Field(ge=1e-6, le=100)
    height_m: FiniteFloat = Field(ge=1e-6, le=100)
    conductivity_w_m_k: FiniteFloat = Field(ge=1e-6, le=1e5)
    left_temperature_k: FiniteFloat = Field(gt=0, le=5000)
    right_temperature_k: FiniteFloat = Field(gt=0, le=5000)
    grid_nodes_per_side: int = Field(default=5, ge=3, le=41)


SolverProblem = Annotated[DividerProblem | ThermalPlateProblem, Field(discriminator="analysis")]


class SolverLimits(SolverContract):
    """Maximum requested local execution resources; CPU quota is a rate."""

    wall_seconds: int = Field(default=20, ge=1, le=120)
    memory_mib: int = Field(default=768, ge=128, le=1024)
    scratch_mib: int = Field(default=16, ge=1, le=64)
    tasks: int = Field(default=32, ge=1, le=64)
    cpu_quota_percent: Literal[100] = 100


def _digest(model: SolverContract) -> str:
    canonical = json.dumps(
        model.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class SolverRequest(SolverContract):
    """Versioned problem and execution bounds, independently fingerprinted."""

    schema_version: Literal[1] = 1
    problem: SolverProblem
    limits: SolverLimits = Field(default_factory=SolverLimits)

    @property
    def input_sha256(self) -> str:
        request = SolverRequest.model_validate(self)
        return _digest(request.problem)

    @property
    def execution_sha256(self) -> str:
        return _digest(SolverRequest.model_validate(self))


Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class SolverIdentity(SolverContract):
    """Host-observed native engine and runtime identity, never a provider name alone."""

    name: Literal["ngspice", "elmer"]
    version: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9.+_-]+$")
    binary_sha256: Digest
    runtime_sha256: Digest
    host_sha256: Digest


class SolverArtifact(SolverContract):
    """Digest of the expected bounded regular output captured by the host."""

    name: Literal["divider.data", "thermal.ep"]
    sha256: Digest
    size_bytes: int = Field(ge=1, le=1048576)


class DividerMeasurement(SolverContract):
    """Native operating-point voltage in volts."""

    analysis: Literal["dc_divider"] = "dc_divider"
    unit: Literal["V"] = "V"
    voltage_v: FiniteFloat


class ThermalMeasurement(SolverContract):
    """Native nodal temperatures in row-major grid order, plus convergence."""

    analysis: Literal["steady_thermal_plate"] = "steady_thermal_plate"
    unit: Literal["K"] = "K"
    temperatures_k: tuple[FiniteFloat, ...] = Field(min_length=9, max_length=1681)
    iterations: int = Field(ge=2, le=5)
    relative_change: FiniteFloat = Field(ge=0, le=1e-10)


SolverMeasurement = Annotated[
    DividerMeasurement | ThermalMeasurement, Field(discriminator="analysis")
]
SolverStatus = Literal[
    "succeeded",
    "unavailable",
    "unsupported",
    "invalid_input",
    "timeout",
    "cancelled",
    "busy",
    "resource_limit",
    "non_converged",
    "failed",
]


def _validate_divider_reference(problem: DividerProblem, measured: SolverMeasurement) -> None:
    if not isinstance(measured, DividerMeasurement):
        raise ValueError("Electrical measurement capability mismatch")
    expected = problem.voltage_v * (
        problem.load_resistance_ohm / (problem.series_resistance_ohm + problem.load_resistance_ohm)
    )
    if not math.isclose(measured.voltage_v, expected, rel_tol=1e-7, abs_tol=1e-9):
        raise ValueError("Electrical measurement disagrees with analytical reference")


def _validate_thermal_reference(problem: ThermalPlateProblem, measured: SolverMeasurement) -> None:
    if not isinstance(measured, ThermalMeasurement):
        raise ValueError("Thermal measurement capability mismatch")
    n = problem.grid_nodes_per_side
    if len(measured.temperatures_k) != n * n:
        raise ValueError("Thermal measurement requires every grid node")
    delta = problem.right_temperature_k - problem.left_temperature_k
    for i, value in enumerate(measured.temperatures_k):
        expected = problem.left_temperature_k + delta * ((i % n) / (n - 1))
        if not math.isclose(value, expected, rel_tol=1e-8, abs_tol=1e-5):
            raise ValueError("Thermal measurement disagrees with analytical reference")


class SolverResult(SolverContract):
    """Structured terminal result for the two reference problem families.

    Schema validation alone does not authenticate external measurements. Only the
    host-controlled execution and capture boundary may produce native evidence.
    These restricted reference models are never manufacturing sign-off.
    """

    schema_version: Literal[1] = 1
    request: SolverRequest
    status: SolverStatus
    engine: SolverIdentity | None = None
    generated_input_sha256: Digest | None = None
    artifact: SolverArtifact | None = None
    diagnostics_sha256: Digest | None = None
    measurement: SolverMeasurement | None = None
    detail: str | None = Field(default=None, min_length=1, max_length=512)
    release_grade: Literal[False] = False

    @model_validator(mode="after")
    def validate_outcome(self) -> Self:
        if self.status == "succeeded":
            self._validate_success()
        elif (
            self.measurement is not None
            or self.artifact is not None
            or self.diagnostics_sha256 is not None
            or not self.detail
        ):
            raise ValueError(
                "A failed solve requires a reason and no successful measurement/artifact"
            )
        return self

    def _validate_success(self) -> None:
        if (
            self.engine is None
            or self.generated_input_sha256 is None
            or self.diagnostics_sha256 is None
        ):
            raise ValueError("Successful solve requires engine, input and diagnostics identity")
        if self.artifact is None or self.measurement is None or self.detail is not None:
            raise ValueError(
                "Successful solve requires measurement and artifact, not failure detail"
            )
        problem = self.request.problem
        if isinstance(problem, DividerProblem):
            if self.engine.name != "ngspice" or self.artifact.name != "divider.data":
                raise ValueError("Electrical engine or artifact mismatch")
            _validate_divider_reference(problem, self.measurement)
        else:
            if self.engine.name != "elmer" or self.artifact.name != "thermal.ep":
                raise ValueError("Thermal engine or artifact mismatch")
            _validate_thermal_reference(problem, self.measurement)

    @property
    def evidence_sha256(self) -> str | None:
        """Digest binds successful measurements to inputs, engine and exact artifact."""
        result = SolverResult.model_validate(self)
        return _digest(result) if result.status == "succeeded" else None
