"""Identity of operator-approved extracted runtime trees (not a package installer)."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .solver_host import host_digest
from .solver_provider import SolverIdentity

EngineName = Literal["ngspice", "elmer"]
_BINARY = {"ngspice": "usr/bin/ngspice", "elmer": "usr/bin/ElmerSolver_mpi"}
_MAX_RUNTIME_BYTES = 512 * 1024 * 1024
_MAX_ENTRIES = 8192


@dataclass(frozen=True, slots=True)
class ApprovedRuntime:
    """Trusted operator configuration, never populated from a solve request."""

    name: EngineName
    root: Path
    version: str
    binary_sha256: str
    runtime_sha256: str | None = None
    host_sha256: str | None = None


def _canonical_root(root: Path) -> Path:
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("Runtime must be a canonical absolute directory")
    if root.stat().st_mode & 0o022:
        raise ValueError("Runtime root is group/world-writable")
    return root


def _file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _raise_walk_error(error: OSError) -> None:
    raise error


def _entry_content(path: Path, root: Path, info: os.stat_result, size: int) -> tuple[str, int]:
    mode = info.st_mode
    if stat.S_ISLNK(mode):
        target = os.readlink(path)
        if Path(target).is_absolute() or not path.resolve().is_relative_to(root):
            raise ValueError("Runtime symlink escapes the approved tree")
        return target, size
    if stat.S_ISREG(mode):
        size += info.st_size
        if size > _MAX_RUNTIME_BYTES:
            raise ValueError("Runtime byte limit exceeded")
        content = _file_digest(path)
    elif stat.S_ISDIR(mode):
        content = ""
    else:
        raise ValueError("Runtime contains a special file")
    if mode & 0o022:
        raise ValueError("Runtime contains group/world-writable content")
    return content, size


def runtime_digest(root: Path) -> str:
    """Hash bounded tree contents, modes, relative paths and symlink targets.

    The operator owns the tree and must prevent concurrent edits. This is not
    a cryptographic attestation of host shared libraries or a same-UID adversary.
    """
    root = _canonical_root(root)
    digest = hashlib.sha256()
    size = count = 0
    for directory, dirs, files in root.walk(follow_symlinks=False, on_error=_raise_walk_error):
        dirs.sort()
        for name in sorted(dirs + files):
            path = directory / name
            info = path.lstat()
            count += 1
            if count > _MAX_ENTRIES:
                raise ValueError("Runtime entry limit exceeded")
            content, size = _entry_content(path, root, info, size)
            entry = (path.relative_to(root).as_posix(), info.st_mode, content)
            digest.update(json.dumps(entry, separators=(",", ":")).encode() + b"\n")
    return digest.hexdigest()


def identify_runtime(runtime: ApprovedRuntime) -> SolverIdentity:
    """Verify the approved binary and calculate its complete extracted-tree identity."""
    root = _canonical_root(runtime.root)
    binary = root / _BINARY[runtime.name]
    if (
        binary.resolve(strict=True) != binary
        or not binary.is_file()
        or not os.access(binary, os.X_OK)
    ):
        raise ValueError("Runtime executable must be a canonical executable file")
    with binary.open("rb") as stream:
        if stream.read(4) != b"\x7fELF":
            raise ValueError("Runtime executable must be native ELF")
    binary_digest = _file_digest(binary)
    if binary_digest != runtime.binary_sha256:
        raise ValueError("Runtime binary digest mismatch")
    tree_digest = runtime_digest(root)
    if runtime.runtime_sha256 is not None and tree_digest != runtime.runtime_sha256:
        raise ValueError("Runtime tree digest mismatch")
    host = host_digest(runtime.name)
    if runtime.host_sha256 is not None and host != runtime.host_sha256:
        raise ValueError("Host baseline digest mismatch")
    return SolverIdentity(
        name=runtime.name,
        version=runtime.version,
        binary_sha256=binary_digest,
        runtime_sha256=tree_digest,
        host_sha256=host,
    )
