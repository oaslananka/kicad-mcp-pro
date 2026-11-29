"""Host launcher refuses tampered input bundles and unsafe service ownership."""

from __future__ import annotations

import json
from pathlib import Path
from threading import Event

import pytest

from kicad_mcp.analysis import solver_launcher as launcher
from kicad_mcp.analysis.solver_inputs import InputBundle, generate_inputs
from kicad_mcp.analysis.solver_provider import DividerProblem, SolverRequest
from kicad_mcp.analysis.solver_runtime import ApprovedRuntime


def test_untrusted_bundle_is_rejected_before_host_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )
    runtime = ApprovedRuntime("ngspice", tmp_path, "42", "a" * 64, "b" * 64)
    bundle = generate_inputs(request)
    bad = InputBundle({**bundle.files, "../escape": b"data"}, bundle.sha256)
    monkeypatch.setattr(
        launcher, "_environment", lambda: pytest.fail("Touched host before bundle validation")
    )
    with pytest.raises(launcher.NativeExecutionError) as error:
        launcher.execute_native(runtime, request, bad, Event())
    assert error.value.status == "invalid_input"


def test_fixed_unit_owned_by_other_invocation_is_never_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        launcher,
        "_unit_state",
        lambda _: {"LoadState": "loaded", "ActiveState": "active", "Description": "foreign"},
    )
    monkeypatch.setattr(
        launcher.subprocess, "run", lambda *a, **k: pytest.fail("Stopped foreign service")
    )
    assert launcher._stop_owned({}, "ours") is False


def test_invalid_native_export_is_rejected(tmp_path: Path) -> None:
    file = tmp_path / "export.json"
    for value in (
        {"artifact": "YQ==", "log": "Yg==", "extra": True},
        {"artifact": [], "log": "Yg=="},
        {"artifact": "", "log": "Yg=="},
        {"artifact": "YQ==", "log": "!!!"},
    ):
        file.write_text(json.dumps(value))
        with pytest.raises((launcher.NativeExecutionError, ValueError)):
            launcher._decode_capture(file)
    file.write_text(json.dumps({"artifact": "YQ==", "log": "Yg=="}))
    assert launcher._decode_capture(file) == launcher.NativeCapture(b"a", b"b")
