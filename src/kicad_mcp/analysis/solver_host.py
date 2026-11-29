"""Bounded Linux x86-64 host baseline, not a complete loaded-library attestation."""

from __future__ import annotations

import hashlib
import json
import platform
import stat
from pathlib import Path
from typing import Literal

EngineName = Literal["ngspice", "elmer"]
_MAX_FILE = 64 * 1024 * 1024
_MAX_TOTAL = 128 * 1024 * 1024


def _host_paths(name: EngineName) -> tuple[Path, ...]:
    lib = Path("/usr/lib/x86_64-linux-gnu")
    paths = tuple(
        Path(path)
        for path in (
            "/usr/lib/os-release",
            "/var/lib/dpkg/status",
            "/usr/bin/python3",
            "/usr/bin/bwrap",
            "/usr/bin/systemctl",
            "/usr/bin/systemd-run",
            "/usr/bin/prlimit",
        )
    ) + tuple(
        lib / filename
        for filename in (
            "ld-linux-x86-64.so.2",
            "libc.so.6",
            "libm.so.6",
            "libgcc_s.so.1",
            "libstdc++.so.6",
        )
    )
    if name == "elmer":
        paths += (lib / "libgfortran.so.5", lib / "libquadmath.so.0")
        paths += tuple(
            Path("/etc/alternatives") / filename
            for filename in (
                "libblas.so.3-x86_64-linux-gnu",
                "liblapack.so.3-x86_64-linux-gnu",
            )
        )
    return paths


def host_digest(name: EngineName) -> str:
    """Bind selected exact host files, package inventory, kernel and architecture.

    This conservative baseline targets the Debian/Ubuntu x86-64 layout used by
    the worker. It does not enumerate all dlopen dependencies or attest the OS.
    Operator must keep the host unchanged during execution.
    """
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("Host baseline requires Linux x86-64")
    digest = hashlib.sha256()
    digest.update(
        json.dumps(
            ["host-baseline-v1", name, platform.release(), platform.machine()],
            separators=(",", ":"),
        ).encode()
        + b"\n"
    )
    total = 0
    for path in _host_paths(name):
        resolved = path.resolve(strict=True)
        info = resolved.stat()
        total += info.st_size
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_mode & 0o022
            or not 0 < info.st_size <= _MAX_FILE
            or total > _MAX_TOTAL
        ):
            raise ValueError("Unsafe or oversized host baseline file")
        with resolved.open("rb") as stream:
            content = stream.read(_MAX_FILE + 1)
        if len(content) != info.st_size:
            raise ValueError("Host baseline changed while reading")
        entry = (str(path), str(resolved), info.st_mode, hashlib.sha256(content).hexdigest())
        digest.update(json.dumps(entry, separators=(",", ":")).encode() + b"\n")
    return digest.hexdigest()
