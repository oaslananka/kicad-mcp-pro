"""Validate a generated release PR patch at the trusted writer boundary."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from scripts import check_release_sync_delta as delta


def _record(
    path: bytes, *, old_mode: bytes = b"100644", new_mode: bytes = b"100644", status: bytes = b"M"
) -> bytes:
    return (
        b":"
        + old_mode
        + b" "
        + new_mode
        + b" "
        + b"a" * 40
        + b" "
        + b"b" * 40
        + b" "
        + status
        + b"\0"
        + path
        + b"\0"
    )


def test_exact_generated_metadata_paths_are_accepted() -> None:
    assert delta.validate_delta(
        _record(b"server.json") + _record(b"integrations/common/capability-catalog.json")
    ) == ("server.json", "integrations/common/capability-catalog.json")


@pytest.mark.parametrize(
    "path",
    [
        b".github/workflows/publish-release.yml",
        b"scripts/sync_release_artifacts.py",
        b"pyproject.toml",
        b"../server.json",
        b"server.json\nextra",
        b"/server.json",
    ],
)
def test_arbitrary_paths_are_rejected(path: bytes) -> None:
    with pytest.raises(ValueError):
        delta.validate_delta(_record(path))


@pytest.mark.parametrize(
    ("old_mode", "new_mode", "status"),
    [
        (b"100644", b"100755", b"M"),
        (b"100644", b"120000", b"T"),
        (b"000000", b"100644", b"A"),
        (b"100644", b"000000", b"D"),
        (b"100644", b"100644", b"R100"),
    ],
)
def test_only_existing_non_executable_file_modifications_allowed(
    old_mode, new_mode, status
) -> None:
    with pytest.raises(ValueError):
        delta.validate_delta(
            _record(b"server.json", old_mode=old_mode, new_mode=new_mode, status=status)
        )


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"truncated",
        _record(b"server.json")[:-1],
        _record(b"server.json") * 2,
    ],
)
def test_empty_malformed_or_duplicate_delta_rejected(raw: bytes) -> None:
    with pytest.raises(ValueError):
        delta.validate_delta(raw)


_LOCK = b"""version = 1

[[package]]
name = "kicad-mcp-pro"
version = "4.26.0"
source = { editable = "." }
dependencies = [{ name = "anyio" }]

[[package]]
name = "anyio"
version = "4.0.0"
source = { registry = "https://pypi.org/simple" }
"""
_PROJECT = b'[project]\nname = "kicad-mcp-pro"\nversion = "4.26.1"\n'


def test_lock_delta_permits_only_root_version_refresh() -> None:
    assert delta.validate_delta(_record(b"uv.lock")) == ("uv.lock",)
    delta.validate_lock_update(_LOCK, _LOCK.replace(b'"4.26.0"', b'"4.26.1"'), _PROJECT)


@pytest.mark.parametrize(
    "replacement",
    [
        b'"4.26.2"',
        b'"4.26.1"\n# added',
        b'"4.26.1"\nsource = { editable = "/tmp" }',
    ],
)
def test_lock_refresh_must_match_exact_project_version(replacement: bytes) -> None:
    with pytest.raises(ValueError):
        delta.validate_lock_update(_LOCK, _LOCK.replace(b'"4.26.0"', replacement), _PROJECT)


def test_lock_dependency_drift_denied() -> None:
    after = _LOCK.replace(b'"4.26.0"', b'"4.26.1"').replace(b'"4.0.0"', b'"4.0.1"')
    with pytest.raises(ValueError):
        delta.validate_lock_update(_LOCK, after, _PROJECT)


def test_init_refresh_must_preserve_code() -> None:
    before = b'"""Package."""\n\n__version__ = "4.26.0"  # x-release-please-version\n'
    after = before.replace(b'"4.26.0"', b'"4.26.1"')
    delta.validate_init_update(before, after, _PROJECT)
    with pytest.raises(ValueError):
        delta.validate_init_update(before, after + b'print("unreviewed")\n', _PROJECT)


@pytest.mark.parametrize(
    "project",
    [
        b'[project]\nname = "other"\nversion = "4.26.1"\n',
        b'[project]\nname = "kicad-mcp-pro"\nversion = "latest"\n',
        b"invalid TOML",
    ],
)
def test_bad_project_metadata_rejected(project: bytes) -> None:
    with pytest.raises(ValueError):
        delta.validate_lock_update(_LOCK, _LOCK.replace(b'"4.26.0"', b'"4.26.1"'), project)


def test_raw_delta_size_and_record_count_bounded() -> None:
    for raw in (b"x" * 16385 + b"\0", b"header\0"):
        with pytest.raises(ValueError):
            delta.validate_delta(raw)


def _stdin(monkeypatch: pytest.MonkeyPatch, raw: bytes) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw)))


def test_cli_validates_actual_version_blobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    before = tmp_path / "before"
    after = tmp_path / "after"
    before.mkdir()
    after.mkdir()
    (before / "pyproject.toml").write_bytes(_PROJECT)
    (before / "uv.lock").write_bytes(_LOCK)
    (after / "uv.lock").write_bytes(_LOCK.replace(b'"4.26.0"', b'"4.26.1"'))
    _stdin(monkeypatch, _record(b"uv.lock"))
    assert delta.main(["--before", str(before), "--after", str(after)]) == 0
    assert "Validated 1" in capsys.readouterr().out


def test_cli_denies_missing_version_blobs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stdin(monkeypatch, _record(b"src/kicad_mcp/__init__.py"))
    assert delta.main([]) == 1
    assert "requires exact before and after blobs" in capsys.readouterr().err


def test_cli_rejects_oversized_input_blob(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(delta, "_MAX_FILE_BYTES", 16)
    (tmp_path / "uv.lock").write_bytes(b"x" * 17)
    _stdin(monkeypatch, _record(b"uv.lock"))
    assert delta.main(["--before", str(tmp_path), "--after", str(tmp_path)]) == 1
    assert "exceeds size limit" in capsys.readouterr().err


def test_refresh_lock_version_does_not_resolve_dependencies() -> None:
    project = b'[project]\nname = "kicad-mcp-pro"\nversion = "4.26.1"\n'
    refreshed = delta.refresh_lock_version(_LOCK, project)
    assert refreshed == _LOCK.replace(b'version = "4.26.0"', b'version = "4.26.1"')
    delta.validate_lock_update(_LOCK, refreshed, project)
    assert delta.refresh_lock_version(refreshed, project) == refreshed


def test_refresh_lock_version_rejects_ambiguous_editable_package() -> None:
    project = b'[project]\nname = "kicad-mcp-pro"\nversion = "4.26.1"\n'
    with pytest.raises(ValueError, match="exact"):
        delta.refresh_lock_version(_LOCK + _LOCK, project)
