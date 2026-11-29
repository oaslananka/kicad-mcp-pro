"""Private stdlib-only worker executed inside the bounded Linux service.

The outer worker verifies actual cgroup controls before entering bubblewrap.
The inner worker exports only fixed regular artifacts and bounded diagnostics.
Not an MCP entrypoint; arguments are generated exclusively by the host launcher.
"""

from __future__ import annotations

import base64
import json
import os
import re
import stat

# Fixed engine argv only.
import subprocess  # nosec B404
import sys
from pathlib import Path

_MAX_BYTES = 1024 * 1024
_UNIT = "kicad-mcp-physics.service"
_PYTHON = "/usr/bin/python3"
_PROC = "/proc"
_ENGINES = {
    "ngspice": (
        ["/runtime/usr/bin/ngspice", "-n", "-b", "-o", "/scratch/native.log", "/input/divider.cir"],
        "/output/divider.data",
    ),
    "elmer": (["/runtime/usr/bin/ElmerSolver_mpi"], "/output/thermal.ep"),
}


def verify_cgroup(root: Path, memory_mib: int, tasks: int) -> None:
    """Require effective service-local aggregate limits, not just requested properties."""
    expected = {
        "memory.max": str(memory_mib * 1048576),
        "memory.swap.max": "0",
        "pids.max": str(tasks),
    }
    if any((root / name).read_text().strip() != value for name, value in expected.items()):
        raise ValueError("Effective cgroup memory, swap or task limit mismatch")
    quota, period = (root / "cpu.max").read_text().split()
    if (
        not quota.isdecimal()
        or not period.isdecimal()
        or int(quota) != int(period)
        or int(period) <= 0
    ):
        raise ValueError("Effective cgroup CPU quota mismatch")


def read_artifact(path: Path) -> bytes:
    """Read one bounded, nonempty regular file without following symlinks or FIFOs."""
    if sys.platform != "linux":
        raise ValueError("Linux native artifact boundary is required")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or not 0 < info.st_size <= _MAX_BYTES
        ):
            raise ValueError("Invalid native artifact type or size")
        data = stream.read(_MAX_BYTES + 1)
        if len(data) != info.st_size:
            raise ValueError("Native artifact changed or exceeded export limit")
        return data


def sandbox_command(
    kind: str, root: Path, inputs: Path, worker: Path, scratch_mib: int
) -> list[str]:
    """Fixed native sandbox; all writable regular files share one scratch tmpfs."""
    if kind not in _ENGINES or not 1 <= scratch_mib <= 64:
        raise ValueError("Unsupported engine or scratch limit")
    # /tmp exists only as a link into the private quota-controlled sandbox.
    sandbox_tmp = str(Path("/") / "tmp")
    command = [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--ro-bind",
        "/usr/lib",
        "/usr/lib",
        "--ro-bind",
        "/lib",
        "/lib",
        "--ro-bind-try",
        "/lib64",
        "/lib64",
        "--ro-bind",
        str(Path(_PYTHON).resolve(strict=True)),
        _PYTHON,
        "--ro-bind",
        "/sys/devices/system/cpu",
        "/sys/devices/system/cpu",
    ]
    if kind == "elmer":
        for name in ("liblapack.so.3-x86_64-linux-gnu", "libblas.so.3-x86_64-linux-gnu"):
            alias = Path("/etc/alternatives") / name
            command.extend(["--ro-bind", str(alias.resolve(strict=True)), str(alias)])
    command.extend(
        [
            "--ro-bind",
            str(root),
            "/runtime",
            "--ro-bind",
            str(inputs),
            "/input",
            "--ro-bind",
            str(worker),
            "/worker.py",
            "--proc",
            _PROC,
            "--dev",
            "/dev",
            "--size",
            str(scratch_mib * 1048576),
            "--tmpfs",
            "/scratch",
            "--dir",
            "/scratch/tmp",
            "--dir",
            "/scratch/output",
            "--symlink",
            "/scratch/tmp",
            sandbox_tmp,
            "--symlink",
            "/scratch/output",
            "/output",
            "--dir",
            "/home",
        ]
    )
    env = {
        "HOME": "/home",
        "TMPDIR": sandbox_tmp,
        "LANG": "C.UTF-8",
        "PATH": "/runtime/usr/bin",
        "LD_LIBRARY_PATH": "/runtime/usr/lib/x86_64-linux-gnu:/runtime/usr/share/elmersolver/lib",
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
    }
    if kind == "elmer":
        env.update(
            {
                "ELMER_HOME": "/runtime/usr",
                "ELMER_LIB": "/runtime/usr/share/elmersolver/lib",
                "OPAL_PREFIX": "/runtime/usr",
                "OMPI_MCA_mca_base_component_path": (
                    "/runtime/usr/lib/x86_64-linux-gnu/openmpi/lib/openmpi3"
                ),
                "PMIX_INSTALL_PREFIX": "/runtime/usr/lib/x86_64-linux-gnu/pmix2",
                "OMPI_MCA_plm": "isolated",
                "OMPI_MCA_btl": "self,vader",
            }
        )
    for key, value in env.items():
        command.extend(["--setenv", key, value])
    command.extend(
        [
            "--remount-ro",
            "/dev/pts",
            "--remount-ro",
            "/dev",
            "--remount-ro",
            _PROC,
            "--remount-ro",
            "/",
            "--chdir",
            "/input",
            "--",
            _PYTHON,
            "-I",
            "-B",
            "/worker.py",
            "capture",
            kind,
            str(scratch_mib),
        ]
    )
    return command


def process_identity(pid: int) -> str:
    """Linux process start time; reject dead or zombie owners and PID reuse."""
    if pid <= 0:
        raise ValueError("Invalid launcher PID")
    fields = (Path(_PROC) / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
    if len(fields) < 20 or fields[0] in {"Z", "X", "x"} or not fields[19].isdecimal():
        raise ValueError("Launcher process is not alive")
    return fields[19]


def verify_authorization(marker: Path, token: str) -> None:
    """Reject late service registration after caller death or gate revocation."""
    content = read_artifact(marker)
    if len(content) > 256:
        raise ValueError("Invalid launcher authorization")
    recorded, pid, started = content.decode("ascii").splitlines()
    if recorded != token or not pid.isdecimal() or process_identity(int(pid)) != started:
        raise ValueError("Launcher authorization is no longer valid")


def _stage_directory() -> Path:
    """Use the service-owned working directory, never an argv-supplied marker path."""
    if sys.platform != "linux":
        raise ValueError("Linux private staging directory is required")
    stage = Path.cwd()
    if stage.parent != Path("/run/user") / str(os.getuid()) or not re.fullmatch(
        r"kicad-physics-[1-9]\d{0,9}-\d{1,20}-[a-z0-9_]{8}", stage.name, flags=re.ASCII
    ):
        raise ValueError("Expected private solver staging directory")
    info = stage.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Unsafe solver staging directory")
    return stage


def _launch(
    kind: str,
    runtime: str,
    memory: str,
    tasks: str,
    scratch: str,
    token: str,
) -> None:
    stage = _stage_directory()
    marker = stage / "authorization"
    verify_authorization(marker, token)
    line = Path("/proc/self/cgroup").read_text().strip()
    prefix = "0::/"
    if not line.startswith(prefix) or not line.endswith("/" + _UNIT):
        raise ValueError("Expected dedicated cgroup v2 service")
    root = Path("/sys/fs/cgroup") / line[len(prefix) :]
    verify_cgroup(root, int(memory), int(tasks))
    command = sandbox_command(
        kind, Path(runtime), stage / "input", Path(__file__).resolve(), int(scratch)
    )
    verify_authorization(marker, token)
    # Fixed bubblewrap executable; sandbox_command supplies only fixed options,
    # operator-approved paths and bounded numeric limits, never caller commands.
    # nosemgrep: dangerous-os-exec-audit, dangerous-spawn-process-audit
    os.execv("/usr/bin/bwrap", command)  # noqa: S606  # nosec B606


def _capture(kind: str, scratch: str) -> None:
    if sys.platform != "linux":
        raise ValueError("Linux scratch quota is required")
    quota = os.statvfs("/scratch")
    if quota.f_frsize * quota.f_blocks != int(scratch) * 1048576:
        raise ValueError("Effective scratch capacity mismatch")
    argv, artifact = _ENGINES[kind]
    console = Path("/scratch/console.log")
    with console.open("xb") as stream:
        # Fixed native engine argv; no caller-controlled command or flags.
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit  # noqa: E501
        completed = subprocess.run(  # nosec B603
            argv,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            shell=False,
            check=False,
        )
    if completed.returncode:
        raise ValueError("Native solver exited unsuccessfully")
    raw = read_artifact(Path(artifact))
    log = read_artifact(console)
    if kind == "ngspice":
        log += b"\n" + read_artifact(Path("/scratch/native.log"))
    if len(log) > _MAX_BYTES:
        raise ValueError("Native diagnostics exceeded export limit")
    print(
        json.dumps(
            {
                "artifact": base64.b64encode(raw).decode("ascii"),
                "log": base64.b64encode(log).decode("ascii"),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    if sys.argv[1] == "launch":
        _launch(*sys.argv[2:])
    elif sys.argv[1] == "capture":
        _capture(*sys.argv[2:])
    else:
        raise ValueError("Unsupported private worker operation")
