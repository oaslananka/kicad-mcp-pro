"""Opt-in bounded Linux ngspice execution; no automatic unsandboxed fallback."""

from __future__ import annotations

import math
import os
import platform

# Fixed, validated sandbox launcher argv only.
import subprocess  # nosec B404
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

IsolationMode = Literal["trusted-local", "linux-isolated"]
_LIB64_PATH = "/lib64"
_PRLIMIT_PATH = "/usr/bin/prlimit"
_RUNTIME_PATHS = (
    "/usr",
    "/lib",
    _LIB64_PATH,
    "/opt",
    "/proc",
    "/dev",
    "/run",
    "/sys",
    "/etc",
    "/scratch",
)
_FILE_LIMIT = 16 * 1024 * 1024
_TMP_LIMIT = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class IsolatedSpiceResult:
    """Normalized exit status and bounded diagnostic text, not a process handle."""

    returncode: int
    stdout: str
    stderr: str


def _require_linux_tools() -> None:
    if platform.system() != "Linux":
        raise RuntimeError("Linux isolation requires Linux with bubblewrap, prlimit and timeout.")
    for name in ("/usr/bin/bwrap", _PRLIMIT_PATH, "/usr/bin/timeout"):
        if not Path(name).is_file() or not os.access(name, os.X_OK):
            raise RuntimeError(f"Linux isolation requires executable {name}.")


def _validate_paths(snapshot: Path, deck: Path, reports: tuple[Path, ...]) -> None:
    stage = deck.parent
    for path in (snapshot, stage):
        if not path.is_absolute() or path.resolve(strict=True) != path:
            raise ValueError("Linux isolation requires canonical private input and staging paths.")
        if any(path.is_relative_to(root) for root in _RUNTIME_PATHS):
            raise ValueError("Linux isolation staging overlaps a reserved runtime path.")
    if not snapshot.is_dir() or not deck.is_file() or deck.is_symlink():
        raise ValueError("Linux isolation requires a regular deck and private input directory.")
    if snapshot == stage or snapshot.is_relative_to(stage) or stage.is_relative_to(snapshot):
        raise ValueError("Linux isolation requires separate input and report directories.")
    if reports != tuple(deck.with_suffix(suffix) for suffix in (".log", ".raw", ".data")) or any(
        item.parent != stage or item.exists() or item.is_symlink() for item in reports
    ):
        raise ValueError("Linux isolation requires three new private report files.")


def _sandbox_command(
    cli: Path, snapshot: Path, deck: Path, reports: tuple[Path, ...], seconds: float
) -> list[str]:
    # libc tmpfile() uses the sandbox root temp path, not the host directory.
    sandbox_tmp = str(PurePosixPath("/") / "tmp")
    command = [
        "/usr/bin/timeout",
        "--kill-after=1s",
        f"{seconds:g}s",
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
        _LIB64_PATH,
        _LIB64_PATH,
        "--ro-bind",
        _PRLIMIT_PATH,
        _PRLIMIT_PATH,
        "--ro-bind",
        str(cli),
        "/opt/ngspice",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--size",
        str(_TMP_LIMIT),
        "--tmpfs",
        sandbox_tmp,
        "--dir",
        "/home",
        "--setenv",
        "HOME",
        "/home",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "TMPDIR",
        sandbox_tmp,
        "--ro-bind",
        str(snapshot),
        str(snapshot),
        "--ro-bind",
        str(deck),
        str(deck),
    ]
    for path in reports:
        command.extend(["--bind", str(path), str(path)])
    cpu_seconds = math.ceil(seconds)
    command.extend(
        [
            "--remount-ro",
            "/",
            "--chdir",
            str(deck.parent),
            "--",
            _PRLIMIT_PATH,
            f"--cpu={cpu_seconds}:{cpu_seconds}",
            "--as=536870912:536870912",
            f"--fsize={_FILE_LIMIT}:{_FILE_LIMIT}",
            "--nofile=64:64",
            "--",
            "/opt/ngspice",
            "-n",
            "-b",
            "-o",
            str(reports[0]),
            str(deck),
        ]
    )
    return command


def run_linux_isolated(
    cli: Path, snapshot: Path, deck: Path, reports: tuple[Path, ...], timeout: float
) -> IsolatedSpiceResult:
    """Run one approved native engine with read-only input and fixed writable reports."""
    _require_linux_tools()
    _validate_paths(snapshot, deck, reports)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Linux isolation requires a positive finite timeout.")
    seconds = min(timeout, 10.0)
    if not cli.is_absolute() or not cli.is_file() or cli.resolve(strict=True) != cli:
        raise ValueError("Linux isolation requires a canonical regular executable path.")
    with cli.open("rb") as executable:
        if executable.read(4) != b"\x7fELF":
            raise ValueError("Linux isolation requires a native ELF ngspice executable.")
    for path in reports:
        path.touch(exist_ok=False)
    command = _sandbox_command(cli, snapshot, deck, reports, seconds)
    console = deck.parent / "isolated-console.txt"
    with console.open("xb") as stream:
        # Fixed host timeout/bwrap launcher; validated canonical paths are data
        # arguments, and only private reports are writable. No user-supplied flags.
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit  # noqa: E501
        completed = subprocess.run(  # nosec B603
            command,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            cwd=deck.parent,
            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
            shell=False,
            check=False,
            timeout=seconds + 5,
        )
    with console.open("rb") as stream:
        detail = stream.read(4096).decode("utf-8", errors="replace")
    if completed.returncode:
        with reports[0].open("rb") as stream:
            log_detail = stream.read(4096).decode("utf-8", errors="replace").strip()
        detail = log_detail or detail
    for path in reports:
        if path.stat().st_size == 0:
            path.unlink()
    return IsolatedSpiceResult(completed.returncode, "", detail)
