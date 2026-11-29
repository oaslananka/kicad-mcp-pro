"""Solver evidence attaches exact dependencies through #942, never board signoff."""

from __future__ import annotations

import hashlib
import json
import platform
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kicad_mcp.analysis import solver_evidence as api
from kicad_mcp.analysis import solver_service
from kicad_mcp.analysis.solver_provider import DividerProblem, SolverIdentity, SolverRequest
from kicad_mcp.analysis.solver_runtime import ApprovedRuntime, runtime_digest
from kicad_mcp.ir.engineering_graph import (
    EngineeringGraph,
    GraphEntity,
    GraphEntityKind,
    canonical_entity_id,
)
from kicad_mcp.project.evidence_current_state import assess_evidence_current_state
from kicad_mcp.project.evidence_freshness import (
    EvidenceFreshnessState,
    assess_evidence_freshness,
    evidence_graph_id,
)


@pytest.fixture(autouse=True)
def _approved_host_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    from kicad_mcp.analysis import solver_runtime

    monkeypatch.setattr(solver_runtime, "host_digest", lambda name: "c" * 64)


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/solver_provider/ngspice.json"
NOW = datetime(2026, 11, 29, tzinfo=UTC)
pytestmark = pytest.mark.skipif(platform.system() != "Linux", reason="Linux runtime fixture")


@pytest.fixture
def outcome(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> solver_service.SolveOutcome:
    root = tmp_path / "runtime"
    binary = root / "usr/bin/ngspice"
    binary.parent.mkdir(parents=True)
    for path in (root, root / "usr", binary.parent):
        path.chmod(0o700)
    binary.write_bytes(b"\x7fELF fixture")
    binary.chmod(0o700)
    runtime = ApprovedRuntime(
        "ngspice",
        root,
        "42",
        hashlib.sha256(binary.read_bytes()).hexdigest(),
        runtime_digest(root),
        "c" * 64,
    )
    fixture = json.loads(FIXTURE.read_text())
    monkeypatch.setattr(
        solver_service,
        "execute_native",
        lambda *args: solver_service.NativeCapture(
            fixture["artifact"].encode(), fixture["log"].encode()
        ),
    )
    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )
    result = solver_service.solve(request, runtime)
    assert result.result.status == "succeeded"
    return result


def _graph() -> tuple[EngineeringGraph, dict[str, str]]:
    graph = EngineeringGraph("reference-project")
    hashes = {}
    for key, digest in (("geometry", "a"), ("material", "b"), ("stackup", "c")):
        entity_id = canonical_entity_id(graph.project_key, GraphEntityKind.CONSTRAINT, key)
        graph.add_entity(GraphEntity(entity_id, GraphEntityKind.CONSTRAINT, key))
        hashes[entity_id] = digest * 64
    return graph, hashes


def test_exact_solver_and_project_dependencies_drive_freshness(outcome) -> None:
    graph, project_hashes = _graph()
    record = api.attach_solver_evidence(
        graph,
        outcome,
        case_id="divider",
        source_revision="r1",
        source_sha256="d" * 64,
        project_inputs=project_hashes,
        dependency_manifest_complete=True,
        captured_at=NOW,
    )
    assert record.producer == "ngspice"
    assert record.producer_version == "42"
    assert record.kind.value == "verification_run"
    result = outcome.result
    assert result.engine is not None
    hashes = {
        **project_hashes,
        **api.solver_input_hashes(graph.project_key, "divider", result.request, result.engine),
    }
    assert set(hashes) == {item.entity_id for item in record.inputs}
    before = EngineeringGraph.from_document(graph.to_document())
    assert (
        assess_evidence_current_state(
            record, graph=graph, current_source_sha256="d" * 64, current_hashes=hashes
        ).state
        == EvidenceFreshnessState.STILL_VALID
    )
    assert (
        assess_evidence_current_state(
            record, graph=graph, current_source_sha256="f" * 64, current_hashes=hashes
        ).state
        == EvidenceFreshnessState.INVALIDATED
    )
    assert (
        assess_evidence_freshness(
            record, before=before, after=graph, current_hashes=hashes, mutation_scope_known=True
        ).state
        == EvidenceFreshnessState.STILL_VALID
    )
    for key in project_hashes:
        altered = {**hashes, key: "e" * 64}
        assert (
            assess_evidence_freshness(
                record,
                before=before,
                after=graph,
                current_hashes=altered,
                mutation_scope_known=True,
            ).state
            == EvidenceFreshnessState.INVALIDATED
        )
    changed = SolverIdentity.model_validate(
        {**result.engine.model_dump(), "version": "43", "binary_sha256": "f" * 64}
    )
    current = {
        **project_hashes,
        **api.solver_input_hashes(graph.project_key, "divider", result.request, changed),
    }
    assert (
        assess_evidence_freshness(
            record, before=before, after=graph, current_hashes=current, mutation_scope_known=True
        ).state
        == EvidenceFreshnessState.INVALIDATED
    )
    changed_host = SolverIdentity.model_validate(
        {**result.engine.model_dump(), "host_sha256": "f" * 64}
    )
    current = {
        **project_hashes,
        **api.solver_input_hashes(graph.project_key, "divider", result.request, changed_host),
    }
    assert (
        assess_evidence_freshness(
            record, before=before, after=graph, current_hashes=current, mutation_scope_known=True
        ).state
        == EvidenceFreshnessState.INVALIDATED
    )
    changed_request = SolverRequest(
        problem=DividerProblem(voltage_v=10, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )
    current = {
        **project_hashes,
        **api.solver_input_hashes(graph.project_key, "divider", changed_request, result.engine),
    }
    assert (
        assess_evidence_freshness(
            record, before=before, after=graph, current_hashes=current, mutation_scope_known=True
        ).state
        == EvidenceFreshnessState.INVALIDATED
    )
    hashes.pop(next(iter(project_hashes)))
    assert (
        assess_evidence_freshness(
            record, before=before, after=graph, current_hashes=hashes, mutation_scope_known=True
        ).state
        == EvidenceFreshnessState.REQUIRES_RECHECK
    )


def test_tampered_capture_and_missing_graph_dependency_do_not_mutate_graph(outcome) -> None:
    graph, hashes = _graph()
    original = graph.to_document()
    kwargs = dict(
        case_id="divider",
        source_revision="r1",
        source_sha256="d" * 64,
        project_inputs=hashes,
        captured_at=NOW,
    )
    for bad in (
        solver_service.SolveOutcome(outcome.result, b"fake", outcome.log),
        solver_service.SolveOutcome(outcome.result, outcome.artifact, b"fake"),
        solver_service.solve(outcome.result.request, None),
    ):
        with pytest.raises(ValueError):
            api.attach_solver_evidence(graph, bad, **kwargs)
        assert graph.to_document() == original
    with pytest.raises(ValueError):
        api.attach_solver_evidence(
            graph, outcome, **{**kwargs, "project_inputs": {**hashes, "missing": "e" * 64}}
        )
    assert graph.to_document() == original
    record = api.attach_solver_evidence(graph, outcome, **kwargs)
    assert not record.dependency_manifest_complete
    current = {item.entity_id: item.sha256 for item in record.inputs}
    assert (
        assess_evidence_freshness(
            record, before=graph, after=graph, current_hashes=current, mutation_scope_known=True
        ).state
        == EvidenceFreshnessState.REQUIRES_RECHECK
    )


def test_repeated_capture_and_measurement_integrity(outcome) -> None:
    graph, hashes = _graph()
    kwargs = dict(
        case_id="divider", source_revision="r1", source_sha256="d" * 64, project_inputs=hashes
    )
    first = api.attach_solver_evidence(graph, outcome, captured_at=NOW, **kwargs)
    second = api.attach_solver_evidence(
        graph, outcome, captured_at=NOW + timedelta(seconds=1), **kwargs
    )
    assert first.evidence_id != second.evidence_id
    stored = graph.entity(evidence_graph_id(first))
    assert stored is not None and stored.attributes["solver_result"] == outcome.result.model_dump(
        mode="json"
    )
    assert (
        len(
            [
                edge
                for edge in graph.edges
                if edge.source_id == stored.entity_id and edge.kind.value == "produces"
            ]
        )
        == 2
    )
    assert api.attach_solver_evidence(graph, outcome, captured_at=NOW, **kwargs) == first
    original = graph.to_document()
    measurement = outcome.result.measurement.model_copy(update={"voltage_v": 8.0000001})
    tampered = outcome.result.model_copy(update={"measurement": measurement})
    with pytest.raises(ValueError, match="measurement"):
        api.attach_solver_evidence(
            graph,
            solver_service.SolveOutcome(tampered, outcome.artifact, outcome.log),
            captured_at=NOW,
            **kwargs,
        )
    assert graph.to_document() == original


def test_public_reference_graph_and_artifact_opt_in(outcome, monkeypatch) -> None:
    import base64

    from kicad_mcp.analysis import solver_public

    monkeypatch.setattr(solver_public, "solve", lambda *args, **kwargs: outcome)
    request = outcome.result.request
    without = solver_public.run_reference(request, None)
    assert without["result"]["status"] == "succeeded"
    assert without["result"]["release_grade"] is False
    assert without["artifacts"] is None
    assert without["evidence_record"]["dependency_manifest_complete"] is True
    graph = EngineeringGraph.from_document(without["evidence_graph"])
    assert graph.project_key == "solver-reference:" + request.input_sha256
    with_artifacts = solver_public.run_reference(request, None, include_artifacts=True)
    assert (
        base64.b64decode(with_artifacts["artifacts"]["measurement"], validate=True)
        == outcome.artifact
    )
    assert (
        base64.b64decode(with_artifacts["artifacts"]["diagnostics"], validate=True) == outcome.log
    )
    assert with_artifacts["evidence_sha256"] == outcome.result.evidence_sha256


def test_missing_bytes_and_reserved_solver_dependency_rejected(outcome) -> None:
    graph, hashes = _graph()
    original = graph.to_document()
    kwargs = dict(
        case_id="divider",
        source_revision="r1",
        source_sha256="d" * 64,
        project_inputs=hashes,
        captured_at=NOW,
    )
    with pytest.raises(ValueError, match="Missing native evidence bytes"):
        api.attach_solver_evidence(graph, solver_service.SolveOutcome(outcome.result), **kwargs)
    with pytest.raises(ValueError, match="case identity"):
        api.attach_solver_evidence(graph, outcome, **{**kwargs, "case_id": "../invalid"})
    reserved = api.solver_input_hashes(
        graph.project_key, "divider", outcome.result.request, outcome.result.engine
    )
    with pytest.raises(ValueError, match="overlaps reserved"):
        api.attach_solver_evidence(graph, outcome, **{**kwargs, "project_inputs": reserved})
    assert graph.to_document() == original
