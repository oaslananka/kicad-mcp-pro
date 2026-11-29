"""Host-owned Linux user-service lifecycle for bounded native solvers.

One fixed transient service name plus a per-UID private lock prevent overlapping
provider jobs, including while a crashed caller's service is still active.
No trusted-local fallback. A missing or indeterminate service state fails closed.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import stat
import subprocess  # nosec B404
import sys
import tempfile
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Event

from . import solver_worker
from .solver_inputs import InputBundle, generate_inputs
from .solver_provider import SolverRequest, SolverStatus
from .solver_runtime import ApprovedRuntime

_UNIT = "kicad-mcp-physics.service"
_SYSTEMCTL = "/usr/bin/systemctl"
_SYSTEMD_RUN = "/usr/bin/systemd-run"
_PRLIMIT = "/usr/bin/prlimit"
_EXPORT_LIMIT = 4 * 1024 * 1024
_ARTIFACT_LIMIT = 1024 * 1024


class NativeExecutionError(Exception):
    """Stable bounded execution failure, with no successful artifact."""

    def __init__(self, status: SolverStatus, detail: str) -> None:
        super().__init__(detail)
        self.status = status


@dataclass(frozen=True, slots=True)
class NativeCapture:
    artifact: bytes
    log: bytes


def _environment() -> tuple[Path, dict[str, str]]:
    if sys.platform != "linux" or not Path("/sys/fs/cgroup/cgroup.controllers").is_file():
        raise NativeExecutionError("unavailable", "Linux cgroup v2 is required")
    for name in (_SYSTEMCTL, _SYSTEMD_RUN, _PRLIMIT, "/usr/bin/bwrap", "/usr/bin/python3"):
        if not Path(name).is_file() or not os.access(name, os.X_OK):
            raise NativeExecutionError("unavailable", "Required Linux isolation tools are missing")
    directory = Path("/run/user") / str(os.getuid())
    info = directory.stat()
    if (
        directory.resolve(strict=True) != directory
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise NativeExecutionError("unavailable", "Private user runtime directory is required")
    if not stat.S_ISSOCK((directory / "bus").stat().st_mode):
        raise NativeExecutionError("unavailable", "Local user service manager is required")
    return directory, {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "XDG_RUNTIME_DIR": str(directory),
        "DBUS_SESSION_BUS_ADDRESS": f"unix:path={directory}/bus",
    }


@contextmanager
def _exclusive(directory: Path) -> Iterator[None]:
    if sys.platform != "linux":
        raise NativeExecutionError("unavailable", "Linux provider lock is required")
    # POSIX-only import stays behind the Linux capability check.
    import fcntl

    fd = os.open(
        directory / "kicad-mcp-physics.lock",
        os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC,
        0o600,
    )
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or info.st_mode & 0o077
        ):
            raise NativeExecutionError("unavailable", "Unsafe provider lock")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise NativeExecutionError("busy", "Another local physics solve is active") from exc
        yield
    finally:
        os.close(fd)


def _unit_state(env: dict[str, str]) -> dict[str, str]:
    # Only fixed systemctl properties for our single service are requested.
    # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit  # noqa: E501
    result = subprocess.run(  # nosec B603
        [
            _SYSTEMCTL,
            "--user",
            "show",
            _UNIT,
            "-p",
            "LoadState",
            "-p",
            "ActiveState",
            "-p",
            "Description",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env=env,
        timeout=4,
        check=False,
        shell=False,
    )
    if result.returncode:
        raise NativeExecutionError("unavailable", "Cannot inspect local solver service")
    values = {
        key: value
        for line in result.stdout.decode("utf-8").splitlines()
        if "=" in line
        for key, value in [line.split("=", 1)]
    }
    if not {"LoadState", "ActiveState", "Description"} <= values.keys():
        raise NativeExecutionError("unavailable", "Incomplete local solver service state")
    return values


def _inactive(state: dict[str, str]) -> bool:
    return state["LoadState"] == "not-found" and state["ActiveState"] == "inactive"


def _stop_owned(env: dict[str, str], token: str) -> bool:
    state = _unit_state(env)
    if _inactive(state):
        return True
    if state["Description"] != token:
        return False
    # The fixed service may be stopped only after verifying this invocation's token.
    # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit  # noqa: E501
    result = subprocess.run(  # nosec B603
        [_SYSTEMCTL, "--user", "stop", _UNIT],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        timeout=5,
        check=False,
        shell=False,
    )
    if result.returncode:
        return False
    state = _unit_state(env)
    return _inactive(state) or (
        state["Description"] == token and state["ActiveState"] == "inactive"
    )


def _command(
    runtime: ApprovedRuntime, request: SolverRequest, inputs: Path, token: str
) -> list[str]:
    limits = SolverRequest.model_validate(request).limits
    if runtime.name not in {"ngspice", "elmer"}:
        raise NativeExecutionError("invalid_input", "Unsupported native engine")
    if not runtime.root.is_absolute() or not inputs.is_absolute():
        raise NativeExecutionError(
            "invalid_input", "Native runtime and staging paths must be absolute"
        )
    if re.fullmatch(r"kicad-mcp-physics-[0-9a-f]{32}", token) is None:
        raise NativeExecutionError("invalid_input", "Invalid service ownership token")
    return [
        _PRLIMIT,
        f"--fsize={_EXPORT_LIMIT}:{_EXPORT_LIMIT}",
        "--",
        _SYSTEMD_RUN,
        "--user",
        f"--unit={_UNIT}",
        f"--description={token}",
        "--wait",
        "--pipe",
        "--collect",
        "-p",
        "Type=exec",
        "-p",
        "ExitType=cgroup",
        "-p",
        "TimeoutStartSec=5s",
        "-p",
        "Restart=no",
        "-p",
        "SendSIGKILL=yes",
        "-p",
        "LimitCORE=0",
        "-p",
        f"MemoryMax={limits.memory_mib}M",
        "-p",
        "MemorySwapMax=0",
        "-p",
        "OOMPolicy=kill",
        "-p",
        "CPUQuota=100%",
        "-p",
        f"TasksMax={limits.tasks}",
        "-p",
        f"RuntimeMaxSec={limits.wall_seconds}s",
        "-p",
        "TimeoutStopSec=2s",
        "-p",
        "KillMode=control-group",
        "-p",
        f"WorkingDirectory={inputs.parent}",
        "-p",
        "UnsetEnvironment=LD_PRELOAD LD_LIBRARY_PATH PYTHONPATH PYTHONHOME",
        "--",
        "/usr/bin/python3",
        "-I",
        "-B",
        str(Path(solver_worker.__file__).resolve()),
        "launch",
        runtime.name,
        str(runtime.root),
        str(limits.memory_mib),
        str(limits.tasks),
        str(limits.scratch_mib),
        token,
    ]


def _wait(
    process: subprocess.Popen[bytes],
    deadline: float,
    cancel: Event,
) -> None:
    while process.poll() is None:
        if cancel.is_set():
            # Revocation in finally prevents even a not-yet-registered worker starting.
            raise NativeExecutionError("cancelled", "Local solver cancelled")
        if time.monotonic() >= deadline:
            raise NativeExecutionError(
                "timeout", "Native execution did not return within its bound"
            )
        time.sleep(0.05)


def _decode_capture(path: Path) -> NativeCapture:
    with path.open("rb") as stream:
        payload = stream.read(_EXPORT_LIMIT + 1)
    if not payload or len(payload) > _EXPORT_LIMIT:
        raise NativeExecutionError("failed", "Invalid native export size")
    value = json.loads(payload)
    if not isinstance(value, dict) or set(value) != {"artifact", "log"}:
        raise NativeExecutionError("failed", "Malformed native export")
    if not all(isinstance(value[key], str) for key in ("artifact", "log")):
        raise NativeExecutionError("failed", "Malformed native export fields")
    artifact, log = (base64.b64decode(value[key], validate=True) for key in ("artifact", "log"))
    if not all(0 < len(data) <= _ARTIFACT_LIMIT for data in (artifact, log)):
        raise NativeExecutionError("failed", "Native export exceeded artifact bound")
    return NativeCapture(artifact, log)


def _run_service(
    runtime: ApprovedRuntime,
    request: SolverRequest,
    stage: Path,
    env: dict[str, str],
    cancel: Event,
) -> NativeCapture:
    token = "kicad-mcp-physics-" + uuid.uuid4().hex
    command = _command(runtime, request, stage / "input", token)
    authorization = stage / "authorization"
    with authorization.open("x", encoding="ascii") as stream:
        stream.write(f"{token}\n{os.getpid()}\n{solver_worker.process_identity(os.getpid())}\n")
    output, errors = stage / "output.json", stage / "launcher.log"
    with output.open("xb") as stdout, errors.open("xb") as stderr:
        # _command revalidates finite numeric limits, engine allowlist, absolute
        # operator/staging paths and generated ownership token. No caller executable,
        # shell or flags; prlimit executable is fixed independently of argv.
        # nosemgrep: dangerous-subprocess-use-audit, subprocess-injection
        process = subprocess.Popen(  # nosec B603
            command,
            executable=_PRLIMIT,
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=stderr,
            env=env,
            cwd=stage,
            shell=False,
        )
        try:
            _wait(process, time.monotonic() + request.limits.wall_seconds + 10, cancel)
        finally:
            authorization.unlink(missing_ok=True)
            try:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
            finally:
                if not _stop_owned(env, token):
                    raise NativeExecutionError(
                        "failed", "Native service cleanup could not be confirmed"
                    )
    if cancel.is_set():
        raise NativeExecutionError("cancelled", "Local solver cancelled")
    if process.returncode:
        with errors.open("rb") as stream:
            diagnostic = stream.read(_EXPORT_LIMIT)
        if b"Finished with result: timeout" in diagnostic:
            raise NativeExecutionError("timeout", "Native service reached its wall limit")
        if b"Finished with result: oom-kill" in diagnostic:
            raise NativeExecutionError("resource_limit", "Native service exceeded memory limit")
        raise NativeExecutionError(
            "failed", "Native isolated service did not complete successfully"
        )
    return _decode_capture(output)


_STAGE_NAME = re.compile(r"kicad-physics-([1-9]\d{0,9})-(\d{1,20})-[a-z0-9_]{8}", re.ASCII)


def _reap_orphans(directory: Path) -> None:
    """Remove only our private staging directories belonging to departed owners.

    Called under the exclusive lock, only after the fixed unit is absent.
    Unknown ownership or an inaccessible process is never treated as dead.
    """
    if sys.platform != "linux":
        raise NativeExecutionError("unavailable", "Linux staging recovery is required")
    for path in directory.iterdir():
        match = _STAGE_NAME.fullmatch(path.name)
        if match is None:
            continue
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            continue
        pid, started = match.groups()
        try:
            alive = solver_worker.process_identity(int(pid)) == started
        except (FileNotFoundError, ValueError):
            alive = False
        if not alive:
            shutil.rmtree(path)


def execute_native(
    runtime: ApprovedRuntime, request: SolverRequest, bundle: InputBundle, cancel: Event
) -> NativeCapture:
    """Run one host-generated bundle; never use caller-provided paths or commands."""
    expected = generate_inputs(request)
    if bundle.sha256 != expected.sha256 or bundle.files != expected.files:
        raise NativeExecutionError("invalid_input", "Generated native input bundle mismatch")
    bundle = expected
    directory, env = _environment()
    with _exclusive(directory):
        if not _inactive(_unit_state(env)):
            raise NativeExecutionError("busy", "A local solver service already exists")
        if cancel.is_set():
            raise NativeExecutionError("cancelled", "Local solver cancelled before start")
        _reap_orphans(directory)
        prefix = f"kicad-physics-{os.getpid()}-{solver_worker.process_identity(os.getpid())}-"
        with tempfile.TemporaryDirectory(prefix=prefix, dir=directory) as temp:
            stage = Path(temp)
            inputs = stage / "input"
            inputs.mkdir(mode=0o700)
            for name, data in bundle.files.items():
                target = inputs / name
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(data)
            return _run_service(runtime, request, stage, env, cancel)
