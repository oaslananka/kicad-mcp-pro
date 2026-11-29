"""Reference-only public workflow, independent of MCP and active KiCad boards."""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from typing import Any

from ..ir.engineering_graph import EngineeringGraph
from .solver_evidence import attach_solver_evidence
from .solver_manifest import load_runtime
from .solver_provider import DividerProblem, SolverRequest, SolverResult
from .solver_runtime import EngineName
from .solver_service import SolveOutcome, solve


def run_reference(
    request: SolverRequest,
    manifest: Path | None,
    *,
    include_artifacts: bool = False,
    cancel: Event | None = None,
) -> dict[str, Any]:
    """Return normalized native evidence without reading or writing project files."""
    request = SolverRequest.model_validate(request)
    engine: EngineName = "ngspice" if isinstance(request.problem, DividerProblem) else "elmer"
    try:
        runtime = load_runtime(manifest, engine)
    except (OSError, ValueError, RuntimeError):
        outcome = SolveOutcome(
            SolverResult(
                request=request,
                status="unavailable",
                detail="Invalid or inaccessible operator runtime manifest",
            )
        )
    else:
        outcome = solve(request, runtime, cancel=cancel)
    result = outcome.result
    payload: dict[str, Any] = {
        "scope": "reference_model_only",
        "result": result.model_dump(mode="json"),
        "input_sha256": request.input_sha256,
        "execution_sha256": request.execution_sha256,
        "evidence_sha256": result.evidence_sha256,
        "evidence_graph": None,
        "artifacts": None,
    }
    if result.status != "succeeded":
        return payload
    graph = EngineeringGraph("solver-reference:" + request.input_sha256)
    record = attach_solver_evidence(
        graph,
        outcome,
        case_id=engine,
        source_revision="reference-v1",
        source_sha256=request.input_sha256,
        project_inputs={},
        captured_at=datetime.now(UTC),
        dependency_manifest_complete=True,
    )
    payload["evidence_graph"] = graph.to_document()
    payload["evidence_record"] = record.model_dump(mode="json")
    if include_artifacts and outcome.artifact is not None and outcome.log is not None:
        payload["artifacts"] = {
            "encoding": "base64",
            "measurement": base64.b64encode(outcome.artifact).decode("ascii"),
            "diagnostics": base64.b64encode(outcome.log).decode("ascii"),
        }
    return payload
