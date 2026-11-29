"""Local two-engine provider: no successful evidence without native execution."""

from __future__ import annotations

import hashlib
import re
import subprocess  # nosec B404
from dataclasses import dataclass
from threading import Event

from .solver_inputs import generate_inputs
from .solver_launcher import NativeCapture, NativeExecutionError, execute_native
from .solver_outputs import parse_measurement
from .solver_provider import (
    DividerProblem,
    SolverArtifact,
    SolverRequest,
    SolverResult,
    SolverStatus,
)
from .solver_runtime import ApprovedRuntime, identify_runtime


@dataclass(frozen=True, slots=True)
class SolveOutcome:
    result: SolverResult
    artifact: bytes | None = None
    log: bytes | None = None


def _failure(request: SolverRequest, status: SolverStatus, detail: str) -> SolveOutcome:
    return SolveOutcome(SolverResult(request=request, status=status, detail=detail))


def _observed_version(runtime: ApprovedRuntime, capture: NativeCapture) -> None:
    pattern = (
        rb"(?m)^ngspice-([\w.+-]+) done\s*$"
        if runtime.name == "ngspice"
        else rb"(?m)^ELMER SOLVER \(v ([\w.+-]+)\) STARTED AT:"
    )
    versions = re.findall(pattern, capture.log)
    if versions != [runtime.version.encode("ascii")]:
        raise ValueError("Native version does not match approved runtime")


def solve(
    request: SolverRequest, runtime: ApprovedRuntime | None, *, cancel: Event | None = None
) -> SolveOutcome:
    """Run an approved local solver or return a typed failure; no implicit fallback."""
    request = SolverRequest.model_validate(request)
    cancellation = cancel if cancel is not None else Event()
    if cancellation.is_set():
        return _failure(request, "cancelled", "Local solver cancelled before start")
    if runtime is None or runtime.runtime_sha256 is None or runtime.host_sha256 is None:
        return _failure(
            request, "unavailable", "An approved runtime and host baseline digest are required"
        )
    expected = "ngspice" if isinstance(request.problem, DividerProblem) else "elmer"
    if runtime.name != expected:
        return _failure(
            request, "unsupported", "Approved runtime does not support requested analysis"
        )
    try:
        identity = identify_runtime(runtime)
    except (ValueError, OSError, RuntimeError):
        return _failure(request, "unavailable", "Approved runtime identity could not be verified")
    bundle = generate_inputs(request)
    try:
        capture = execute_native(runtime, request, bundle, cancellation)
        if identify_runtime(runtime) != identity:
            return _failure(request, "failed", "Runtime changed during native execution")
        _observed_version(runtime, capture)
    except NativeExecutionError as exc:
        return _failure(request, exc.status, str(exc))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return _failure(request, "failed", "Native execution or provenance verification failed")
    if cancellation.is_set():
        return _failure(request, "cancelled", "Local solver cancelled")
    try:
        measurement = parse_measurement(request, capture.artifact, capture.log)
        result = SolverResult(
            request=request,
            status="succeeded",
            engine=identity,
            generated_input_sha256=bundle.sha256,
            diagnostics_sha256=hashlib.sha256(capture.log).hexdigest(),
            artifact=SolverArtifact(
                name="divider.data" if expected == "ngspice" else "thermal.ep",
                sha256=hashlib.sha256(capture.artifact).hexdigest(),
                size_bytes=len(capture.artifact),
            ),
            measurement=measurement,
        )
    except ValueError:
        return _failure(
            request, "non_converged", "Native output did not satisfy the reference contract"
        )
    return SolveOutcome(result, capture.artifact, capture.log)
