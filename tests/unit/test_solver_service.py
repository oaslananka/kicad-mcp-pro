"""Provider boundary: native success only after host checks and artifact parsing."""

from __future__ import annotations

import hashlib
import json
import platform
from importlib import import_module
from pathlib import Path
from threading import Event

import pytest

from kicad_mcp.analysis.solver_provider import DividerProblem, SolverRequest
from kicad_mcp.analysis.solver_runtime import ApprovedRuntime, runtime_digest


@pytest.fixture(autouse=True)
def _approved_host_baseline(monkeypatch: pytest.MonkeyPatch) -> None:
    from kicad_mcp.analysis import solver_runtime

    monkeypatch.setattr(solver_runtime, "host_digest", lambda name: "c" * 64)


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "solver_provider"


def _request() -> SolverRequest:
    return SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )


def _runtime(tmp_path: Path) -> ApprovedRuntime:
    root = tmp_path / "runtime"
    binary = root / "usr/bin/ngspice"
    binary.parent.mkdir(parents=True)
    for path in (root, root / "usr", binary.parent):
        path.chmod(0o700)
    binary.write_bytes(b"\x7fELF fixture")
    binary.chmod(0o700)
    return ApprovedRuntime(
        "ngspice",
        root,
        "42",
        hashlib.sha256(binary.read_bytes()).hexdigest(),
        runtime_digest(root),
        "c" * 64,
    )


def test_missing_or_cancelled_provider_never_returns_measurement() -> None:
    service = import_module("kicad_mcp.analysis.solver_service")
    outcome = service.solve(_request(), None)
    assert outcome.result.status == "unavailable"
    assert outcome.artifact is None
    cancel = Event()
    cancel.set()
    outcome = service.solve(_request(), None, cancel=cancel)
    assert outcome.result.status == "cancelled"
    assert outcome.result.evidence_sha256 is None


@pytest.mark.skipif(platform.system() != "Linux", reason="Linux native runtime boundary")
def test_host_capture_binds_real_artifact_and_rejects_wrong_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = import_module("kicad_mcp.analysis.solver_service")
    runtime = _runtime(tmp_path)
    fixture = json.loads((FIXTURES / "ngspice.json").read_text())
    artifact = fixture["artifact"].encode()
    log = fixture["log"].encode()

    def execute(approved, request, bundle, cancel):
        assert approved == runtime
        assert request.input_sha256 == _request().input_sha256
        assert "divider.cir" in bundle.files
        return service.NativeCapture(artifact, log)

    monkeypatch.setattr(service, "execute_native", execute)
    outcome = service.solve(_request(), runtime)
    assert outcome.result.status == "succeeded"
    assert outcome.result.measurement.voltage_v == 8
    assert outcome.artifact == artifact
    assert outcome.result.artifact.sha256 == hashlib.sha256(artifact).hexdigest()
    assert outcome.result.engine.runtime_sha256 == runtime.runtime_sha256
    assert outcome.result.diagnostics_sha256 == hashlib.sha256(log).hexdigest()
    log = log.replace(b"ngspice-42", b"ngspice-43")
    outcome = service.solve(_request(), runtime)
    assert outcome.result.status == "failed"
    assert outcome.artifact is None
    log = fixture["log"].encode()
    artifact = b"in v(out)\n12 2\n"
    outcome = service.solve(_request(), runtime)
    assert outcome.result.status == "non_converged"
    assert outcome.artifact is None


@pytest.mark.skipif(platform.system() != "Linux", reason="Linux native runtime boundary")
def test_native_timeout_and_runtime_change_are_not_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = import_module("kicad_mcp.analysis.solver_service")
    runtime = _runtime(tmp_path)

    def timeout(*args: object) -> None:
        raise service.NativeExecutionError("timeout", "Native wall limit reached")

    monkeypatch.setattr(service, "execute_native", timeout)
    outcome = service.solve(_request(), runtime)
    assert outcome.result.status == "timeout"
    assert outcome.artifact is None
    fixture = json.loads((FIXTURES / "ngspice.json").read_text())

    def changed(*args: object):
        (runtime.root / "usr/bin/ngspice").write_bytes(b"\x7fELF changed")
        return service.NativeCapture(fixture["artifact"].encode(), fixture["log"].encode())

    monkeypatch.setattr(service, "execute_native", changed)
    outcome = service.solve(_request(), runtime)
    assert outcome.result.status == "failed"
    assert outcome.result.evidence_sha256 is None


@pytest.mark.skipif(platform.system() != "Linux", reason="Linux native runtime boundary")
def test_changed_host_baseline_cannot_produce_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.analysis import solver_runtime, solver_service

    runtime = _runtime(tmp_path)
    fixture = json.loads((FIXTURES / "ngspice.json").read_text())

    def changed(*args: object):
        monkeypatch.setattr(solver_runtime, "host_digest", lambda name: "d" * 64)
        return solver_service.NativeCapture(fixture["artifact"].encode(), fixture["log"].encode())

    monkeypatch.setattr(solver_service, "execute_native", changed)
    outcome = solver_service.solve(_request(), runtime)
    assert outcome.result.status == "failed"
    assert outcome.result.evidence_sha256 is None
    assert solver_service.solve(_request(), runtime).result.status == "unavailable"
