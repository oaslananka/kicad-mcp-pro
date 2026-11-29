"""Host launcher refuses tampered input bundles and unsafe service ownership."""

from __future__ import annotations

import json
import os
import platform

# Test-only exception type and mocked calls.
import subprocess  # nosec B404
from pathlib import Path
from threading import Event
from types import SimpleNamespace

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


def test_service_uses_cgroup_exit_and_explicit_start_stop_bounds(tmp_path: Path) -> None:
    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )
    runtime = ApprovedRuntime("ngspice", tmp_path, "42", "a" * 64, "b" * 64)
    token = "kicad-mcp-physics-" + "a" * 32
    args = launcher._command(runtime, request, tmp_path / "input", token)
    assert "ExitType=cgroup" in args
    assert "TimeoutStartSec=5s" in args
    assert "Restart=no" in args and "SendSIGKILL=yes" in args
    assert "LimitCORE=0" in args
    assert args[-2:] == [str(tmp_path / "authorization"), token]
    assert args[0] == "/usr/bin/prlimit"
    assert args[args.index("/usr/bin/python3") - 1] == "--"
    with pytest.raises(launcher.NativeExecutionError):
        launcher._command(runtime, request, tmp_path / "input", "--unexpected")


@pytest.mark.skipif(platform.system() != "Linux", reason="Linux process identity")
def test_recovery_removes_only_private_dead_owner_staging(tmp_path: Path) -> None:
    from kicad_mcp.analysis import solver_worker

    identity = solver_worker.process_identity(os.getpid())
    live = tmp_path / f"kicad-physics-{os.getpid()}-{identity}-abcdefgh"
    dead = tmp_path / f"kicad-physics-{os.getpid()}-0-abcdefgh"
    unrelated = tmp_path / "kicad-physics-legacy"
    for path in (live, dead, unrelated):
        path.mkdir(mode=0o700)
        (path / "data").write_text("test")
    link = tmp_path / f"kicad-physics-{os.getpid()}-0-ijklmnop"
    link.symlink_to(unrelated, target_is_directory=True)
    launcher._reap_orphans(tmp_path)
    assert not dead.exists()
    assert live.is_dir() and unrelated.is_dir() and link.is_symlink()


def test_cleanup_attempted_even_when_launcher_reap_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.analysis import solver_worker

    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )
    runtime = ApprovedRuntime("ngspice", tmp_path, "42", "a" * 64, "b" * 64)

    class StuckLauncher:
        def poll(self):
            return None

        def kill(self):
            pass

        def wait(self, timeout):
            raise subprocess.TimeoutExpired("launcher", timeout)

    monkeypatch.setattr(solver_worker, "process_identity", lambda pid: "123")
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda *a, **k: StuckLauncher())

    def wait(*args: object) -> None:
        raise launcher.NativeExecutionError("timeout", "timeout")

    monkeypatch.setattr(launcher, "_wait", wait)
    cleaned = []

    def stop(env, token):
        assert not (tmp_path / "authorization").exists()
        cleaned.append(token)
        return True

    monkeypatch.setattr(launcher, "_stop_owned", stop)
    with pytest.raises(subprocess.TimeoutExpired):
        launcher._run_service(runtime, request, tmp_path, {}, Event())
    assert len(cleaned) == 1


def test_unit_state_missing_properties_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    for rc, output in ((1, b""), (0, b"LoadState=loaded\n")):
        monkeypatch.setattr(
            launcher.subprocess,
            "run",
            lambda *a, rc=rc, output=output, **k: SimpleNamespace(
                returncode=rc, stdout=output, stderr=b""
            ),
        )
        with pytest.raises(launcher.NativeExecutionError) as error:
            launcher._unit_state({})
        assert error.value.status == "unavailable"


@pytest.mark.skipif(platform.system() != "Linux", reason="Linux flock")
def test_exclusive_lock_is_released_after_exception(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError), launcher._exclusive(tmp_path):
        with pytest.raises(launcher.NativeExecutionError) as error, launcher._exclusive(tmp_path):
            pytest.fail("Concurrent lock acquired")
        assert error.value.status == "busy"
        raise RuntimeError("caller failure")
    with launcher._exclusive(tmp_path):
        assert (tmp_path / "kicad-mcp-physics.lock").is_file()
