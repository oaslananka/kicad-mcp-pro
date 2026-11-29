"""Connect bounded reference solver results to existing Engineering Graph evidence.

Project dependencies are authoritative inputs supplied by a trusted project
integration, not inferred from synthetic reference problems. Freshness is not
an electrical or manufacturing approval.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime

from ..ir.engineering_graph import (
    EngineeringGraph,
    GraphEdge,
    GraphEdgeKind,
    GraphEntity,
    GraphEntityKind,
    GraphProvenance,
    GraphProvenanceKind,
    canonical_entity_id,
)
from ..project.evidence_current_state import canonical_graph_entity_sha256
from ..project.evidence_freshness import (
    EvidenceInputDigest,
    EvidenceRecord,
    attach_evidence_record,
    evidence_graph_id,
)
from .solver_inputs import generate_inputs
from .solver_outputs import parse_measurement
from .solver_provider import SolverIdentity, SolverRequest, SolverResult
from .solver_service import SolveOutcome


def _digest(data: object) -> str:
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _solver_inputs(
    project_key: str, case_id: str, request: SolverRequest, engine: SolverIdentity
) -> tuple[GraphEntity, ...]:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", case_id):
        raise ValueError("Invalid solver case identity")
    request = SolverRequest.model_validate(request)
    engine = SolverIdentity.model_validate(engine)
    values = {
        "problem": request.input_sha256,
        "execution": request.execution_sha256,
        "generated_input": generate_inputs(request).sha256,
        "engine": _digest(engine.model_dump(mode="json")),
    }
    return tuple(
        GraphEntity(
            canonical_entity_id(
                project_key, GraphEntityKind.CONSTRAINT, f"solver.v1:{case_id}:{role}"
            ),
            GraphEntityKind.CONSTRAINT,
            f"solver.v1:{case_id}:{role}",
            attributes={"sha256": digest, "role": role, "scope": "reference_solver"},
            provenance=GraphProvenance(GraphProvenanceKind.TOOL_GENERATED, "solver.v1"),
        )
        for role, digest in sorted(values.items())
    )


def solver_input_hashes(
    project_key: str, case_id: str, request: SolverRequest, engine: SolverIdentity
) -> dict[str, str]:
    """Recompute stable solver dependency hashes from current verified inputs."""
    return {
        entity.entity_id: canonical_graph_entity_sha256(entity)
        for entity in _solver_inputs(project_key, case_id, request, engine)
    }


def _verified_result(outcome: SolveOutcome) -> SolverResult:
    result = SolverResult.model_validate(outcome.result)
    if result.status != "succeeded" or result.artifact is None or result.engine is None:
        raise ValueError("Only successful native reference results can be attached")
    if outcome.artifact is None or outcome.log is None:
        raise ValueError("Missing native evidence bytes")
    if (
        len(outcome.artifact) != result.artifact.size_bytes
        or hashlib.sha256(outcome.artifact).hexdigest() != result.artifact.sha256
        or hashlib.sha256(outcome.log).hexdigest() != result.diagnostics_sha256
        or generate_inputs(result.request).sha256 != result.generated_input_sha256
    ):
        raise ValueError("Native evidence digest mismatch")
    if parse_measurement(result.request, outcome.artifact, outcome.log) != result.measurement:
        raise ValueError("Native measurement does not match captured bytes")
    return result


def attach_solver_evidence(
    graph: EngineeringGraph,
    outcome: SolveOutcome,
    *,
    case_id: str,
    source_revision: str,
    source_sha256: str,
    project_inputs: Mapping[str, str],
    captured_at: datetime,
    dependency_manifest_complete: bool = False,
) -> EvidenceRecord:
    """Attach native reference evidence atomically to an authoritative graph snapshot.

    Call only with an outcome from the trusted local solver service. The caller
    must establish exact project input hashes and completeness independently.
    The graph contains metadata and content digests, not raw artifact bytes.
    """
    result = _verified_result(outcome)
    engine = result.engine
    if engine is None or result.artifact is None or result.diagnostics_sha256 is None:
        raise ValueError("Missing solver provenance")
    evidence_digest = result.evidence_sha256
    if evidence_digest is None:
        raise ValueError("Missing successful solver evidence identity")
    nodes = _solver_inputs(graph.project_key, case_id, result.request, engine)
    hashes = {node.entity_id: canonical_graph_entity_sha256(node) for node in nodes}
    if hashes.keys() & project_inputs.keys():
        raise ValueError("Project input overlaps reserved solver dependency")
    if not project_inputs.keys() <= graph.entities.keys():
        raise ValueError("Missing authoritative project input")
    capture_id = _digest(
        {
            "result": evidence_digest,
            "case": case_id,
            "project": graph.project_key,
            "source_revision": source_revision,
            "source_sha256": source_sha256,
            "captured_at": captured_at.isoformat(),
            "inputs": dict(project_inputs),
            "complete": dependency_manifest_complete,
        }
    )
    record = EvidenceRecord(
        schema_version=1,
        evidence_id=f"solver-{capture_id}",
        kind="verification_run",
        project_key=graph.project_key,
        source_revision=source_revision,
        source_sha256=source_sha256,
        producer=engine.name,
        producer_version=engine.version,
        captured_at=captured_at,
        dependency_manifest_complete=dependency_manifest_complete,
        inputs=tuple(
            EvidenceInputDigest(entity_id=key, sha256=value)
            for key, value in sorted({**project_inputs, **hashes}.items())
        ),
        provenance_source=f"solver.v1:{case_id}:{evidence_digest}",
    )
    staged = EngineeringGraph.from_document(graph.to_document())
    for node in nodes:
        staged.add_entity(node)
    provenance = GraphProvenance(
        GraphProvenanceKind.TOOL_GENERATED, "solver.v1", "reference_only; not signoff"
    )
    run_id = evidence_graph_id(record)
    existing = staged.entities.pop(run_id, None)
    attach_evidence_record(staged, record, provenance=provenance)
    run = staged.entities[run_id]
    run = replace(
        run, attributes={**run.attributes, "solver_result": result.model_dump(mode="json")}
    )
    if existing is not None and existing != run:
        raise ValueError("Conflicting solver evidence record")
    staged.entities[run_id] = run
    for role, digest, size in (
        ("measurement", result.artifact.sha256, result.artifact.size_bytes),
        ("diagnostics", result.diagnostics_sha256, len(outcome.log or b"")),
    ):
        stable_key = f"solver.v1:{evidence_digest}:{role}"
        artifact_id = canonical_entity_id(
            graph.project_key, GraphEntityKind.EVIDENCE_ARTIFACT, stable_key
        )
        staged.add_entity(
            GraphEntity(
                artifact_id,
                GraphEntityKind.EVIDENCE_ARTIFACT,
                stable_key,
                attributes={
                    "sha256": digest,
                    "size_bytes": size,
                    "role": role,
                    "release_grade": False,
                },
                provenance=provenance,
            )
        )
        staged.add_edge(GraphEdge(run_id, artifact_id, GraphEdgeKind.PRODUCES))
    graph.entities.update(staged.entities)
    graph.edges.update(staged.edges)
    return record
