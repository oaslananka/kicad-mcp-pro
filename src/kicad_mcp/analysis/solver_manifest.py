"""Load only an explicitly configured, bounded operator-owned runtime manifest."""

from __future__ import annotations

import json
import os
import stat
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import Any

from pydantic import Field

from .solver_provider import Digest, SolverContract
from .solver_runtime import ApprovedRuntime, EngineName

_MAX_MANIFEST_BYTES = 65536


class RuntimeEntry(SolverContract):
    root: str = Field(min_length=1, max_length=4096)
    version: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9.+_-]+$")
    binary_sha256: Digest
    runtime_sha256: Digest
    host_sha256: Digest


class RuntimeManifest(SolverContract):
    ngspice: RuntimeEntry | None = None
    elmer: RuntimeEntry | None = None


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate runtime manifest key")
        result[key] = value
    return result


def load_runtime(path: Path | None, engine: EngineName) -> ApprovedRuntime | None:
    """Configuration is trusted server input, never a tool argument or project file."""
    if sys.platform != "linux" or path is None:
        return None
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("Runtime manifest must be a canonical absolute file")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid not in {0, os.getuid()}
            or info.st_mode & 0o022
            or not 0 < info.st_size <= _MAX_MANIFEST_BYTES
        ):
            raise ValueError("Unsafe runtime manifest file")
        data = stream.read(_MAX_MANIFEST_BYTES + 1)
        if len(data) != info.st_size:
            raise ValueError("Runtime manifest changed while reading")
    manifest = RuntimeManifest.model_validate(json.loads(data, object_pairs_hook=_unique_keys))
    for entry in (manifest.ngspice, manifest.elmer):
        if entry is not None and not Path(entry.root).is_absolute():
            raise ValueError("Runtime root must be absolute")
    entry = manifest.ngspice if engine == "ngspice" else manifest.elmer
    if entry is None:
        return None
    return ApprovedRuntime(
        engine,
        Path(entry.root),
        entry.version,
        entry.binary_sha256,
        entry.runtime_sha256,
        entry.host_sha256,
    )


def physics_preflight(path: Path | None) -> bool:
    """Check at least one configured runtime and local service prerequisites.

    Actual cgroup and scratch enforcement is checked independently by each run.
    """
    if path is None:
        return False
    from .solver_launcher import NativeExecutionError, _environment, _unit_state
    from .solver_runtime import identify_runtime

    try:
        _, env = _environment()
        _unit_state(env)
        for name in ("ngspice", "elmer"):
            runtime = load_runtime(path, name)
            if runtime is not None:
                identify_runtime(runtime)
                return True
    except (OSError, ValueError, RuntimeError, NativeExecutionError, subprocess.SubprocessError):
        return False
    return False
