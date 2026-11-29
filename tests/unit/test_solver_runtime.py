"""Operator-approved native runtime and host-controlled artifact capture."""

from __future__ import annotations

import hashlib
import platform
from importlib import import_module
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    platform.system() != "Linux", reason="Linux native runtime boundary"
)


def test_runtime_identity_includes_support_files_and_rejects_changed_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = import_module("kicad_mcp.analysis.solver_runtime")
    monkeypatch.setattr(runtime, "host_digest", lambda name: "c" * 64)
    root = tmp_path / "runtime"
    binary = root / "usr/bin/ngspice"
    binary.parent.mkdir(parents=True)
    for path in (root, root / "usr", binary.parent):
        path.chmod(0o700)
    binary.write_bytes(b"\x7fELF fixture")
    binary.chmod(0o700)
    support = root / "usr/bin/support"
    support.write_bytes(b"first")
    support.chmod(0o600)
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    approved = runtime.ApprovedRuntime("ngspice", root, "42", digest)
    first = runtime.identify_runtime(approved)
    assert first.binary_sha256 == digest
    assert first.version == "42"
    support.write_bytes(b"second")
    assert runtime.identify_runtime(approved).runtime_sha256 != first.runtime_sha256
    binary.write_bytes(b"\x7fELF changed")
    with pytest.raises(ValueError, match="digest"):
        runtime.identify_runtime(approved)


def test_runtime_rejects_symlink_escape_and_unapproved_binary(tmp_path: Path) -> None:
    runtime = import_module("kicad_mcp.analysis.solver_runtime")
    root = tmp_path / "runtime"
    root.mkdir(mode=0o700)
    outside = tmp_path / "outside"
    outside.write_bytes(b"outside")
    (root / "escape").symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        runtime.runtime_digest(root)
    (root / "escape").unlink()
    (root / "broken").symlink_to("missing-in-runtime")
    assert len(runtime.runtime_digest(root)) == 64
    (root / "broken").unlink()
    (root / "usr/bin").mkdir(parents=True)
    (root / "usr/bin/ngspice").write_bytes(b"not ELF")
    (root / "usr/bin/ngspice").chmod(0o700)
    approved = runtime.ApprovedRuntime(
        "ngspice", root, "42", hashlib.sha256(b"not ELF").hexdigest()
    )
    with pytest.raises(ValueError, match="ELF"):
        runtime.identify_runtime(approved)


def test_host_identity_binds_shared_library_bytes_and_requires_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = import_module("kicad_mcp.analysis.solver_runtime")
    host = import_module("kicad_mcp.analysis.solver_host")
    library = tmp_path / "libc.so.6"
    library.write_bytes(b"first library")
    library.chmod(0o600)
    monkeypatch.setattr(host, "_host_paths", lambda name: (library,))
    first = host.host_digest("ngspice")
    assert len(first) == 64
    library.write_bytes(b"updated library")
    assert host.host_digest("ngspice") != first
    root = tmp_path / "runtime"
    binary = root / "usr/bin/ngspice"
    binary.parent.mkdir(parents=True)
    for directory in (root, root / "usr", binary.parent):
        directory.chmod(0o700)
    binary.write_bytes(b"\x7fELF fixture")
    binary.chmod(0o700)
    approved = runtime.ApprovedRuntime(
        "ngspice",
        root,
        "42",
        hashlib.sha256(binary.read_bytes()).hexdigest(),
        runtime.runtime_digest(root),
        first,
    )
    with pytest.raises(ValueError, match="Host"):
        runtime.identify_runtime(approved)
    library.write_bytes(b"first library")
    assert runtime.identify_runtime(approved).host_sha256 == first


def test_host_baseline_engine_specific_dependencies_and_bounds(tmp_path, monkeypatch) -> None:
    host = import_module("kicad_mcp.analysis.solver_host")
    common = set(host._host_paths("ngspice"))
    thermal = set(host._host_paths("elmer"))
    assert common < thermal
    assert {p.name for p in thermal - common} == {
        "libgfortran.so.5",
        "libquadmath.so.0",
        "libblas.so.3-x86_64-linux-gnu",
        "liblapack.so.3-x86_64-linux-gnu",
    }
    monkeypatch.setattr(host.platform, "machine", lambda: "aarch64")
    with pytest.raises(ValueError, match="Linux x86-64"):
        host.host_digest("ngspice")
    monkeypatch.setattr(host.platform, "machine", lambda: "x86_64")
    path = tmp_path / "lib"
    path.write_bytes(b"data")
    path.chmod(0o600)
    monkeypatch.setattr(host, "_host_paths", lambda name: (path,))
    assert host.host_digest("ngspice") != host.host_digest("elmer")
    path.chmod(0o666)
    with pytest.raises(ValueError, match="Unsafe or oversized"):
        host.host_digest("ngspice")
    path.chmod(0o600)
    monkeypatch.setattr(host, "_MAX_FILE", 3)
    with pytest.raises(ValueError, match="Unsafe or oversized"):
        host.host_digest("ngspice")


def test_runtime_refuses_writable_special_or_oversized_content(tmp_path, monkeypatch) -> None:
    import os

    runtime = import_module("kicad_mcp.analysis.solver_runtime")
    root = tmp_path / "runtime"
    root.mkdir(mode=0o700)
    root.chmod(0o777)
    with pytest.raises(ValueError, match="group/world-writable"):
        runtime.runtime_digest(root)
    root.chmod(0o700)
    with pytest.raises(ValueError, match="canonical absolute"):
        runtime.runtime_digest(Path("runtime"))
    item = root / "data"
    item.write_bytes(b"content")
    item.chmod(0o666)
    with pytest.raises(ValueError, match="group/world-writable"):
        runtime.runtime_digest(root)
    item.chmod(0o600)
    with monkeypatch.context() as patch:
        patch.setattr(runtime, "_MAX_RUNTIME_BYTES", 3)
        with pytest.raises(ValueError, match="byte limit"):
            runtime.runtime_digest(root)
    with monkeypatch.context() as patch:
        patch.setattr(runtime, "_MAX_ENTRIES", 0)
        with pytest.raises(ValueError, match="entry limit"):
            runtime.runtime_digest(root)
    os.mkfifo(root / "fifo")
    with pytest.raises(ValueError, match="special file"):
        runtime.runtime_digest(root)
