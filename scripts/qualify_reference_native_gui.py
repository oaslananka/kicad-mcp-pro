#!/usr/bin/env python3
"""Opt-in Linux disposable native GUI qualification; never grants general edit authority."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil

# Fixed reviewed binaries, no shell.
import subprocess  # nosec B404
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

from scripts.check_reference_live_gui_readiness import probe_live_gui

_SCHEMA = "reference-native-gui-qualification.v1"
_FIXTURE = Path(
    "packages/kicad-fixtures/fixtures/empty-project-kicad10/empty-project-kicad10.kicad_pcb"
)
# Keep the sandbox mount destination and its environment consistent.
_REPO_MOUNT = "/repo"
_SYSTEM_PATH = "/usr/bin:/bin"
_SYSTEM_LANG = "C.UTF-8"
_CHILD_BLOCKERS = frozenset(
    {
        "native_mount_boundary_invalid",
        "native_wrong_board_not_rejected",
        "native_fixture_or_source_changed",
        "native_gui_not_ready",
        "native_launcher_failed",
        "native_kicad_version_unsupported",
        "native_write_verification_failed",
    }
)
_TIMEOUT = 75
_REQUIRED = (
    "/usr/bin/bwrap",
    "/usr/bin/Xvfb",
    "/usr/bin/pcbnew",
    "/usr/bin/kicad-cli",
    "/usr/bin/git",
)


def blocked(reason: str) -> dict[str, object]:
    return {
        "schema_version": _SCHEMA,
        "status": "blocked",
        "blocking_reasons": [reason],
        "approved_for_editing": False,
        "attempt_reserved": False,
        "executes_agent": False,
        "counts_as_task_success": False,
    }


def qualified(version: str) -> dict[str, object]:
    return {
        **blocked(""),
        "status": "qualified",
        "blocking_reasons": [],
        "gui_ready": True,
        "wrong_board_rejected": True,
        "private_mounts_verified": True,
        "fixture_unchanged": True,
        "kicad_cli_version": version,
    }


def write_qualified(version: str, digest: str) -> dict[str, object]:
    return {
        **qualified(version),
        "fixture_unchanged": False,
        "native_saved_track_verified": True,
        "private_peer_verified": True,
        "saved_board_sha256": digest,
    }


def _system_temp_root() -> Path:
    """Resolve the platform temp root, refusing redirects from KiCad's Linux IPC convention."""
    candidate = Path(tempfile.gettempdir())
    root = candidate.resolve(strict=True)
    if candidate != root or root.parent != Path("/") or root.name != "tmp":
        raise ValueError("native qualification requires the standard Linux temporary root")
    return root


def sandbox_command(
    root: Path, runtime: Path, scratch: Path, temp_root: Path, *, verify_write: bool = False
) -> list[str]:
    return [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--ro-bind",
        "/etc/fonts",
        "/etc/fonts",
        "--ro-bind",
        "/etc/ld.so.cache",
        "/etc/ld.so.cache",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        str(temp_root),
        "--ro-bind",
        str(root),
        _REPO_MOUNT,
        "--ro-bind",
        str(runtime),
        str(runtime),
        "--bind",
        str(scratch),
        "/work",
        "--chdir",
        _REPO_MOUNT,
        "--clearenv",
        "--setenv",
        "PATH",
        _SYSTEM_PATH,
        "--setenv",
        "LANG",
        _SYSTEM_LANG,
        "--setenv",
        "HOME",
        "/work/home",
        "--setenv",
        "XDG_CONFIG_HOME",
        "/work/config",
        "--setenv",
        "XDG_CACHE_HOME",
        "/work/home/cache",
        "--setenv",
        "XDG_RUNTIME_DIR",
        "/work/runtime",
        "--setenv",
        "KICAD_CONFIG_HOME",
        "/work/config",
        "--setenv",
        "KICAD_DOCUMENTS_HOME",
        "/work/docs",
        "--setenv",
        "PYTHONPATH",
        "/repo/src:/repo",
        "--setenv",
        "PYTHONDONTWRITEBYTECODE",
        "1",
        "--setenv",
        "KICAD_REFERENCE_NATIVE_CHILD",
        "1",
        "--setenv",
        "KICAD_REFERENCE_NATIVE_WRITE_PROOF",
        "1" if verify_write else "0",
        "/repo/.venv/bin/python",
        "-m",
        "scripts.qualify_reference_native_gui",
    ]


def parse_result(payload: str, code: int, *, verify_write: bool = False) -> dict[str, object]:
    if code not in (0, 2):
        return blocked("native_launcher_failed")
    try:
        value = json.loads(payload)
    except ValueError:
        return blocked("native_result_invalid")
    if code == 2:
        return _parse_blocked_result(value)
    return _parse_qualified_result(value, verify_write=verify_write)


def _parse_blocked_result(value: object) -> dict[str, object]:
    for reason in _CHILD_BLOCKERS:
        if json.dumps(value, sort_keys=True) == json.dumps(blocked(reason), sort_keys=True):
            return blocked(reason)
    return blocked("native_result_invalid")


def _parse_qualified_result(value: object, *, verify_write: bool) -> dict[str, object]:
    # Exact closed schema, including false booleans (not numeric substitutes).
    if not isinstance(value, dict):
        return blocked("native_result_invalid")
    version = value.get("kicad_cli_version")
    if not isinstance(version, str) or not re.fullmatch(r"10\.\d+\.\d+", version):
        return blocked("native_result_invalid")
    expected = qualified(version)
    if verify_write:
        digest = value.get("saved_board_sha256")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            return blocked("native_result_invalid")
        expected = write_qualified(version, digest)
    if json.dumps(value, sort_keys=True) != json.dumps(expected, sort_keys=True):
        return blocked("native_result_invalid")
    return expected


def run_sandbox_process(
    command: list[str], scratch: Path, *, timeout: int, capture: bool = False
) -> subprocess.CompletedProcess[str]:
    """Run the internally assembled sandbox argv with no inherited credentials."""
    if not command or command[0] != "/usr/bin/bwrap":
        raise ValueError("unexpected sandbox executable")
    # Only fixed argv assembled from verified local paths; no shell or inherited credentials.
    return subprocess.run(  # nosec B603  # nosemgrep
        command,
        cwd=scratch,
        env={"PATH": _SYSTEM_PATH, "LANG": _SYSTEM_LANG},
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.DEVNULL if capture else None,
        text=True,
        timeout=timeout,
        check=False,
    )


def run_sandbox(
    command: list[str], scratch: Path, *, verify_write: bool = False
) -> dict[str, object]:
    try:
        result = run_sandbox_process(command, scratch, timeout=_TIMEOUT, capture=True)
    except subprocess.TimeoutExpired:
        return blocked("native_launcher_timeout")
    except OSError:
        return blocked("native_launcher_failed")
    return parse_result(result.stdout, result.returncode, verify_write=verify_write)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source_clean(root: Path, revision: str) -> bool:
    def git(*args: str) -> str:
        return subprocess.run(  # nosec B603  # nosemgrep
            ["/usr/bin/git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
            env={"PATH": _SYSTEM_PATH, "LANG": _SYSTEM_LANG, "GIT_OPTIONAL_LOCKS": "0"},
        ).stdout.strip()

    return git("rev-parse", "HEAD") == revision and not git(
        "status", "--porcelain", "--untracked-files=all"
    )


def _prepare(root: Path, scratch: Path, *, prepare_fixture: bool = True) -> None:
    for name in ("config/10.0", "home", "runtime", "docs", "project"):
        (scratch / name).mkdir(parents=True, mode=0o700)
    profile = scratch / "config/10.0"
    (profile / "kicad_common.json").write_text(
        json.dumps(
            {
                "api": {"enable_server": True},
                "graphics": {"canvas_type": 2},
                "do_not_show_again": {"update_check_prompt": True, "data_collection_prompt": True},
            }
        ),
        encoding="utf-8",
    )
    for name in ("sym-lib-table", "fp-lib-table"):
        shutil.copyfile(Path("/usr/share/kicad/template") / name, profile / name)
    (profile / "design-block-lib-table").write_text(
        "(design_block_lib_table (version 7))\n", encoding="utf-8"
    )
    if prepare_fixture:
        shutil.copyfile(root / _FIXTURE, scratch / "project/fixture.kicad_pcb")
        (scratch / "project/fixture.kicad_pro").write_text("{}\n", encoding="utf-8")


class NativePreflightError(ValueError):
    """Stable, path-free rejection from the shared disposable launcher."""


def _reviewed_inputs(root: Path, revision: str) -> tuple[Path, Path, Path]:
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise NativePreflightError("reviewed_source_revision_required")
    if sys.platform != "linux" or any(not Path(name).is_file() for name in _REQUIRED):
        raise NativePreflightError("native_linux_tooling_unavailable")
    root = root.resolve(strict=True)
    runtime = Path(sys.base_prefix).resolve(strict=True)
    # Mount only the Python runtime subtree, not an arbitrary home or system root.
    if (
        Path(sys.executable).absolute() != root / ".venv/bin/python"
        or (root / ".venv").is_symlink()
        or runtime.parent != Path.home() / ".local/share/uv/python"
        or not re.fullmatch(r"cpython-3\.\d+\.\d+-linux-[a-z0-9_]+-gnu", runtime.name)
        or (root / ".dev-tools/reference-agent-runs").exists()
        or root.is_relative_to(runtime)
        or not _source_clean(root, revision)
    ):
        raise NativePreflightError("reviewed_source_or_runtime_mismatch")
    fixture = root / _FIXTURE
    if fixture.resolve(strict=True) != fixture or not fixture.is_file():
        raise NativePreflightError("reviewed_fixture_unavailable")
    return root, runtime, fixture


def qualify(root: Path, revision: str, *, verify_write: bool = False) -> dict[str, object]:
    try:
        root, runtime, fixture = _reviewed_inputs(root, revision)
        expected = _digest(fixture)
        temp_root = _system_temp_root()
        with tempfile.TemporaryDirectory(prefix="kicad-reference-native-", dir=temp_root) as folder:
            scratch = Path(folder)
            _prepare(root, scratch)
            result = run_sandbox(
                sandbox_command(root, runtime, scratch, temp_root, verify_write=verify_write),
                scratch,
                verify_write=verify_write,
            )
            saved_digest = _digest(scratch / "project/fixture.kicad_pcb")
            if _digest(fixture) != expected or not _source_clean(root, revision):
                return blocked("native_fixture_or_source_changed")
            return _validate_saved_result(
                result, expected, saved_digest, revision, verify_write=verify_write
            )
    except NativePreflightError as exc:
        return blocked(str(exc))
    except (OSError, subprocess.SubprocessError, ValueError):
        return blocked("native_preflight_unavailable")


def _validate_saved_result(
    result: dict[str, object], original: str, saved: str, revision: str, *, verify_write: bool
) -> dict[str, object]:
    if not verify_write and saved != original:
        return blocked("native_fixture_or_source_changed")
    if result["status"] != "qualified":
        return result
    if verify_write and (saved == original or saved != result.get("saved_board_sha256")):
        return blocked("native_write_verification_failed")
    return {**result, "source_revision": revision, "fixture_sha256": original}


def _private_mounts(*, require_empty_socket: bool = True) -> bool:
    # This child is never a general editor launcher. Check the actual mount and
    # network boundaries before starting either native process.
    temp_root = _system_temp_root()
    mounts = Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines()
    private_tmp = any(
        row.split(" - ", 1)[0].split()[4] == str(temp_root)
        and row.split(" - ", 1)[1].startswith("tmpfs ")
        for row in mounts
    )
    interfaces = Path("/proc/net/dev").read_text(encoding="utf-8").splitlines()[2:]
    endpoint = temp_root / "kicad/api.sock"
    return (
        private_tmp
        and bool(os.statvfs(_REPO_MOUNT).f_flag & os.ST_RDONLY)
        and not os.statvfs("/work").f_flag & os.ST_RDONLY
        and os.getpid() > 1
        and os.environ.get("HOME") == "/work/home"
        and {row.split(":", 1)[0].strip() for row in interfaces} <= {"lo"}
        and not endpoint.is_symlink()
        and (not require_empty_socket or not endpoint.exists())
    )


def _stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)


@contextlib.contextmanager
def _private_editor(board: Path) -> Iterator[subprocess.Popen[bytes]]:
    """Own the two fixed native processes only inside the private boundary."""
    if not _private_mounts():
        raise NativePreflightError("native_mount_boundary_invalid")
    display = subprocess.Popen(  # nosec B603
        ["/usr/bin/Xvfb", ":1", "-screen", "0", "1280x800x24", "-nolisten", "tcp"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(1)
        editor = subprocess.Popen(  # nosec B603
            ["/usr/bin/pcbnew", str(board)],
            env={**os.environ, "DISPLAY": ":1"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            yield editor
        finally:
            _stop(editor)
    finally:
        _stop(display)


def _child(*, verify_write: bool = False) -> dict[str, object]:
    try:
        if not _private_mounts():
            return blocked("native_mount_boundary_invalid")
        endpoint = "ipc://" + str(_system_temp_root() / "kicad/api.sock")
        version = subprocess.run(  # nosec B603
            ["/usr/bin/kicad-cli", "version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout.strip()
        if not re.fullmatch(r"10\.\d+\.\d+", version):
            return blocked("native_kicad_version_unsupported")
        board = Path("/work/project/fixture.kicad_pcb")
        before = _digest(board)
        with _private_editor(board) as editor:
            return _wait_for_editor(
                editor, endpoint, board, before, version, verify_write=verify_write
            )
    except NativePreflightError as exc:
        return blocked(str(exc))
    except (OSError, subprocess.SubprocessError, ValueError):
        return blocked("native_launcher_failed")


def _wait_for_editor(
    editor: subprocess.Popen[bytes],
    endpoint: str,
    board: Path,
    before: str,
    version: str,
    *,
    verify_write: bool,
) -> dict[str, object]:
    for _ in range(10):
        if editor.poll() is not None:
            break
        result = probe_live_gui(ipc_socket=endpoint, expected_board_name=board.name)
        if result["gui_ready"] is True:
            return _check_ready_editor(
                editor, endpoint, board, before, version, verify_write=verify_write
            )
        time.sleep(1)
    return blocked("native_gui_not_ready")


def _check_ready_editor(
    editor: subprocess.Popen[bytes],
    endpoint: str,
    board: Path,
    before: str,
    version: str,
    *,
    verify_write: bool,
) -> dict[str, object]:
    wrong = probe_live_gui(ipc_socket=endpoint, expected_board_name="wrong.kicad_pcb")
    if wrong["blocking_reasons"] != ["live_board_identity_mismatch"]:
        return blocked("native_wrong_board_not_rejected")
    if _digest(board) != before:
        return blocked("native_fixture_or_source_changed")
    if not verify_write:
        return qualified(version)
    from scripts.reference_native_pcb_write import verify_write as prove_write

    try:
        digest = prove_write(Path(endpoint.removeprefix("ipc://")), editor.pid, board)
    except Exception:  # noqa: BLE001 -- private errors are never published.
        return blocked("native_write_verification_failed")
    return write_qualified(version, digest)


def main() -> int:
    if os.environ.get("KICAD_REFERENCE_NATIVE_CHILD") == "1":
        result = _child(verify_write=os.environ.get("KICAD_REFERENCE_NATIVE_WRITE_PROOF") == "1")
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--approved-source-revision", required=True)
        parser.add_argument(
            "--verify-write",
            action="store_true",
            help="Test a fixed track/save on the disposable fixture only",
        )
        args = parser.parse_args()
        result = qualify(
            Path(__file__).resolve().parents[1],
            args.approved_source_revision,
            verify_write=args.verify_write,
        )
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "qualified" else 2


if __name__ == "__main__":
    raise SystemExit(main())
