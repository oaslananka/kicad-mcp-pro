"""The disposable native qualification must never claim a benchmark attempt."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import qualify_reference_native_gui as launcher


def test_command_has_only_reviewed_mounts(tmp_path: Path) -> None:
    root = tmp_path / "checkout"
    runtime = tmp_path / "runtime"
    scratch = tmp_path / "scratch"
    temp_root = tmp_path / "native-temp"
    command = launcher.sandbox_command(root, runtime, scratch, temp_root)
    assert command[:5] == [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--ro-bind",
    ]
    assert ["--bind", str(scratch), "/work"] == command[
        command.index("--bind") : command.index("--bind") + 3
    ]
    assert command.count("--bind") == 1
    assert ["--tmpfs", str(temp_root)] == command[
        command.index("--tmpfs") : command.index("--tmpfs") + 2
    ]
    assert "--clearenv" in command
    assert command[-3:] == ["/repo/.venv/bin/python", "-m", "scripts.qualify_reference_native_gui"]
    assert "--share-net" not in command


@pytest.mark.parametrize(
    "reason", ["native_launcher_timeout", "native_launcher_failed", "native_result_invalid"]
)
def test_failure_is_never_an_attempt(reason: str) -> None:
    result = launcher.blocked(reason)
    assert result["status"] == "blocked"
    assert result["blocking_reasons"] == [reason]
    assert not result["counts_as_task_success"]
    assert not result["attempt_reserved"]
    assert not result["approved_for_editing"]
    assert not result["executes_agent"]


def test_invalid_revision_never_starts_process(tmp_path: Path) -> None:
    with patch.object(launcher.subprocess, "run") as run:
        report = launcher.qualify(tmp_path, "bad")
    run.assert_not_called()
    assert report == launcher.blocked("reviewed_source_revision_required")


@pytest.mark.parametrize(
    "payload",
    ["{}", "not json", '{"status":"ready"}', '{"status":"qualified","approved_for_editing":true}'],
)
def test_untrusted_child_output_cannot_qualify(payload: str) -> None:
    assert launcher.parse_result(payload, 0) == launcher.blocked("native_result_invalid")


def test_nonzero_process_cannot_qualify() -> None:
    assert launcher.parse_result("{}", 1) == launcher.blocked("native_launcher_failed")


def test_timeout_maps_to_blocker(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def timeout(*args: object, **kwargs: object) -> launcher.subprocess.CompletedProcess[str]:
        raise launcher.subprocess.TimeoutExpired("private", 1)

    monkeypatch.setattr(launcher.subprocess, "run", timeout)
    assert launcher.run_sandbox(["/usr/bin/bwrap"], tmp_path) == launcher.blocked(
        "native_launcher_timeout"
    )


def test_exact_child_result_is_non_scored_and_does_not_grant_editing() -> None:
    result = launcher.qualified("10.0.8")
    assert launcher.parse_result(json.dumps(result), 0) == result
    assert result["approved_for_editing"] is False
    assert result["counts_as_task_success"] is False
    assert launcher.parse_result(json.dumps(result), 2) == launcher.blocked("native_result_invalid")
    result["attempt_reserved"] = True
    assert launcher.parse_result(json.dumps(result), 0) == launcher.blocked("native_result_invalid")


def test_known_child_failure_is_reported_but_unreviewed_reason_is_not() -> None:
    report = launcher.blocked("native_gui_not_ready")
    assert launcher.parse_result(json.dumps(report), 2) == report
    assert launcher.parse_result(
        json.dumps(launcher.blocked("private path")), 2
    ) == launcher.blocked("native_result_invalid")


def test_child_does_not_launch_outside_private_mounts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher, "_private_mounts", lambda: False)
    with patch.object(launcher.subprocess, "Popen") as popen:
        assert launcher._child() == launcher.blocked("native_mount_boundary_invalid")
    popen.assert_not_called()


def test_cleanup_escalates_only_own_child_on_timeout() -> None:
    with patch.object(launcher.subprocess, "Popen") as popen:
        process = popen.return_value
        process.poll.return_value = None
        process.wait.side_effect = [launcher.subprocess.TimeoutExpired("child", 3), 0]
        launcher._stop(process)
        process.terminate.assert_called_once_with()
        process.kill.assert_called_once_with()
        assert process.wait.call_count == 2


@pytest.mark.parametrize("version", ["9.0.8", "10.0.8 private path", "", 10])
def test_child_result_requires_supported_measured_version(version: object) -> None:
    report = launcher.qualified("10.0.8")
    report["kicad_cli_version"] = version
    assert launcher.parse_result(json.dumps(report), 0) == launcher.blocked("native_result_invalid")


def test_unreviewed_temp_root_is_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(launcher.tempfile, "gettempdir", lambda: str(tmp_path))
    with pytest.raises(ValueError, match="standard Linux temporary root"):
        launcher._system_temp_root()


def test_standard_temp_root_cannot_be_redirected_by_symlink(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "tmp"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation unavailable")
    monkeypatch.setattr(launcher.tempfile, "gettempdir", lambda: str(link))
    with pytest.raises(ValueError, match="standard Linux temporary root"):
        launcher._system_temp_root()


def test_write_result_requires_explicit_opt_in() -> None:
    result = launcher.write_qualified("10.0.8", "b" * 64)
    assert launcher.parse_result(json.dumps(result), 0) == launcher.blocked("native_result_invalid")
    assert launcher.parse_result(json.dumps(result), 0, verify_write=True) == result
    assert result["approved_for_editing"] is False
    assert result["counts_as_task_success"] is False
    assert result["native_saved_track_verified"] is True
    assert launcher.parse_result(
        json.dumps(launcher.qualified("10.0.8")), 0, verify_write=True
    ) == launcher.blocked("native_result_invalid")


def test_invalid_saved_digest_cannot_qualify() -> None:
    result = launcher.write_qualified("10.0.8", "bad")
    assert launcher.parse_result(json.dumps(result), 0, verify_write=True) == launcher.blocked(
        "native_result_invalid"
    )


def test_shared_sandbox_process_refuses_other_executable(tmp_path: Path) -> None:
    with patch.object(launcher.subprocess, "run") as run:
        with pytest.raises(ValueError, match="sandbox executable"):
            launcher.run_sandbox_process(["/usr/bin/other"], tmp_path, timeout=10)
    run.assert_not_called()


@pytest.mark.parametrize("capture", [False, True])
def test_shared_sandbox_process_preserves_stream_boundary(tmp_path: Path, capture: bool) -> None:
    command = ["/usr/bin/bwrap", "--unshare-all"]
    with patch.object(launcher.subprocess, "run") as run:
        launcher.run_sandbox_process(command, tmp_path, timeout=10, capture=capture)
    args, kwargs = run.call_args
    assert args == (command,)
    assert kwargs["cwd"] == tmp_path
    assert kwargs["env"] == {"PATH": launcher._SYSTEM_PATH, "LANG": launcher._SYSTEM_LANG}
    assert kwargs["timeout"] == 10 and kwargs["check"] is False
    assert kwargs["stdout"] == (launcher.subprocess.PIPE if capture else None)
    assert kwargs["stderr"] == (launcher.subprocess.DEVNULL if capture else None)
