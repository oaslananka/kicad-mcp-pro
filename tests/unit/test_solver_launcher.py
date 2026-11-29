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
    assert "Restart=no" in args
    assert "SendSIGKILL=yes" in args
    assert "LimitCORE=0" in args
    assert args[-1] == token
    assert str(tmp_path / "authorization") not in args
    assert str(tmp_path / "input") not in args
    assert f"WorkingDirectory={tmp_path}" in args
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
    assert live.is_dir()
    assert unrelated.is_dir()
    assert link.is_symlink()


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
    def fail_while_locked() -> None:
        with launcher._exclusive(tmp_path):
            with (
                pytest.raises(launcher.NativeExecutionError) as error,
                launcher._exclusive(tmp_path),
            ):
                pytest.fail("Concurrent lock acquired")
            assert error.value.status == "busy"
            raise RuntimeError("caller failure")

    with pytest.raises(RuntimeError, match="caller failure"):
        fail_while_locked()
    with launcher._exclusive(tmp_path):
        assert (tmp_path / "kicad-mcp-physics.lock").is_file()


@pytest.mark.skipif(platform.system() != "Linux", reason="Linux service prerequisites")
def test_environment_requires_private_bus_and_fixed_tools(tmp_path, monkeypatch) -> None:
    import socket

    directory = tmp_path / str(os.getuid())
    directory.mkdir(mode=0o700)
    controllers = tmp_path / "controllers"
    controllers.touch()
    executable = tmp_path / "tool"
    executable.touch(mode=0o700)
    paths = {"/run/user": tmp_path, "/sys/fs/cgroup/cgroup.controllers": controllers}
    monkeypatch.setattr(launcher, "Path", lambda name: paths.get(name, executable))

    # The fixture is never executed; runner temporary mounts may be noexec.
    # Model the executable-permission check independently of that mount policy.
    def access(name, mode):
        assert name in (
            launcher._SYSTEMCTL,
            launcher._SYSTEMD_RUN,
            launcher._PRLIMIT,
            "/usr/bin/bwrap",
            "/usr/bin/python3",
        )
        assert mode == os.X_OK
        return bool(executable.stat().st_mode & 0o100)

    monkeypatch.setattr(launcher.os, "access", access)
    with socket.socket(socket.AF_UNIX) as bus:
        bus.bind(str(directory / "bus"))
        actual, env = launcher._environment()
        assert actual == directory
        assert env["DBUS_SESSION_BUS_ADDRESS"] == f"unix:path={directory}/bus"
        assert set(env) == {"PATH", "LANG", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"}
        directory.chmod(0o755)
        with pytest.raises(launcher.NativeExecutionError, match="Private user"):
            launcher._environment()
        directory.chmod(0o700)
        executable.chmod(0o600)
        with pytest.raises(launcher.NativeExecutionError, match="isolation tools"):
            launcher._environment()
        executable.unlink()
        with pytest.raises(launcher.NativeExecutionError, match="isolation tools"):
            launcher._environment()
        executable.touch(mode=0o700)
        controllers.unlink()
        with pytest.raises(launcher.NativeExecutionError, match="cgroup v2"):
            launcher._environment()
        controllers.touch()
    (directory / "bus").unlink()
    (directory / "bus").touch()
    with pytest.raises(launcher.NativeExecutionError, match="service manager"):
        launcher._environment()


def test_unit_state_and_owned_stop_verify_terminal_state(monkeypatch) -> None:
    inactive = b"LoadState=not-found\nActiveState=inactive\nDescription=\n"
    active = b"LoadState=loaded\nActiveState=active\nDescription=ours\n"
    calls = []
    replies = iter((inactive, active, b"", inactive, active, b"", active))

    def run(args, **kwargs: object):
        calls.append(args)
        assert args[:2] == ["/usr/bin/systemctl", "--user"]
        assert kwargs["shell"] is False
        assert kwargs["timeout"] <= 5
        return SimpleNamespace(returncode=0, stdout=next(replies))

    monkeypatch.setattr(launcher.subprocess, "run", run)
    assert launcher._stop_owned({}, "ours")
    assert len(calls) == 1
    assert launcher._stop_owned({}, "ours")
    assert calls[2] == ["/usr/bin/systemctl", "--user", "stop", launcher._UNIT]
    assert not launcher._stop_owned({}, "ours")
    monkeypatch.setattr(
        launcher.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1, stdout=b"")
    )
    monkeypatch.setattr(
        launcher,
        "_unit_state",
        lambda env: {"LoadState": "loaded", "ActiveState": "active", "Description": "ours"},
    )
    assert not launcher._stop_owned({}, "ours")


@pytest.mark.parametrize("mode, status", [("cancel", "cancelled"), ("deadline", "timeout")])
def test_wait_rejects_active_process_after_cancel_or_deadline(mode, status, monkeypatch) -> None:
    cancel = Event()
    if mode == "cancel":
        cancel.set()
    monkeypatch.setattr(launcher.time, "monotonic", lambda: 100.0)
    process = SimpleNamespace(poll=lambda: None)
    with pytest.raises(launcher.NativeExecutionError) as error:
        launcher._wait(process, 99.0, cancel)
    assert error.value.status == status


@pytest.mark.parametrize(
    "diagnostic,status",
    [
        (b"Finished with result: timeout", "timeout"),
        (b"Finished with result: oom-kill", "resource_limit"),
        (b"unexpected failure", "failed"),
        (b"", "succeeded"),
    ],
)
def test_run_service_classifies_exit_and_revokes_authorization(
    tmp_path, monkeypatch, diagnostic, status
) -> None:
    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )
    runtime = ApprovedRuntime("ngspice", tmp_path, "42", "a" * 64, "b" * 64)
    monkeypatch.setattr(launcher.solver_worker, "process_identity", lambda pid: "123")
    stopped = []

    def spawn(args, **kwargs: object):
        assert kwargs["executable"] == "/usr/bin/prlimit"
        assert kwargs["shell"] is False
        assert (tmp_path / "authorization").exists()
        kwargs["stdout"].write(b'{"artifact":"YQ==","log":"Yg=="}')
        kwargs["stderr"].write(diagnostic)
        return SimpleNamespace(poll=lambda: int(bool(diagnostic)), returncode=int(bool(diagnostic)))

    def stop(env, token):
        assert not (tmp_path / "authorization").exists()
        stopped.append(token)
        return True

    monkeypatch.setattr(launcher.subprocess, "Popen", spawn)
    monkeypatch.setattr(launcher, "_stop_owned", stop)
    if status == "succeeded":
        assert launcher._run_service(
            runtime, request, tmp_path, {}, Event()
        ) == launcher.NativeCapture(b"a", b"b")
    else:
        with pytest.raises(launcher.NativeExecutionError) as error:
            launcher._run_service(runtime, request, tmp_path, {}, Event())
        assert error.value.status == status
    assert len(stopped) == 1


@pytest.mark.skipif(platform.system() != "Linux", reason="Linux staging and flock")
@pytest.mark.parametrize("mode", ["busy", "cancelled", "succeeded"])
def test_execute_native_stages_only_generated_inputs_and_removes_private_stage(
    tmp_path, monkeypatch, mode
) -> None:
    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )
    runtime = ApprovedRuntime("ngspice", tmp_path, "42", "a" * 64, "b" * 64)
    bundle = generate_inputs(request)
    cancel = Event()
    if mode == "cancelled":
        cancel.set()
    monkeypatch.setattr(launcher, "_environment", lambda: (tmp_path, {}))
    monkeypatch.setattr(
        launcher,
        "_unit_state",
        lambda env: {
            "LoadState": "loaded" if mode == "busy" else "not-found",
            "ActiveState": "active" if mode == "busy" else "inactive",
        },
    )
    stages = []

    def run(approved, actual, stage, env, event):
        assert approved == runtime
        assert actual == request
        assert event is cancel
        assert stage.stat().st_mode & 0o077 == 0
        assert {
            str(path.relative_to(stage / "input")): path.read_bytes()
            for path in (stage / "input").rglob("*")
            if path.is_file()
        } == bundle.files
        stages.append(stage)
        return launcher.NativeCapture(b"a", b"b")

    monkeypatch.setattr(launcher, "_run_service", run)
    if mode == "succeeded":
        assert launcher.execute_native(runtime, request, bundle, cancel) == launcher.NativeCapture(
            b"a", b"b"
        )
        assert len(stages) == 1
        assert not stages[0].exists()
    else:
        with pytest.raises(launcher.NativeExecutionError) as error:
            launcher.execute_native(runtime, request, bundle, cancel)
        assert error.value.status == mode
        assert not stages


@pytest.mark.skipif(platform.system() != "Linux", reason="Linux file ownership")
def test_lock_rejects_group_writable_file(tmp_path) -> None:
    lock = tmp_path / "kicad-mcp-physics.lock"
    lock.touch()
    lock.chmod(0o660)
    with (
        pytest.raises(launcher.NativeExecutionError, match="Unsafe provider lock"),
        launcher._exclusive(tmp_path),
    ):
        pytest.fail("Unsafe lock accepted")
