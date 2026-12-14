"""Qualification cannot succeed with missing or merely truthy checks."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import kicad_expanded_ipc_native_probe as probe


@pytest.mark.parametrize("bad", [{}, {"fixture_unchanged": True}, {"error": "RuntimeError"}])
def test_incomplete_report_cannot_qualify(bad: dict) -> None:
    assert not probe._qualified({"checks": bad})


def test_every_required_check_must_be_boolean_true() -> None:
    checks = dict.fromkeys(probe.REQUIRED_CHECKS, True)
    assert probe._qualified({"checks": checks})
    for name in checks:
        assert not probe._qualified({"checks": {**checks, name: False}})
        assert not probe._qualified({"checks": {**checks, name: 1}})
        assert not probe._qualified({"checks": {k: v for k, v in checks.items() if k != name}})
    assert not probe._qualified({"checks": checks, "error": "RuntimeError"})


@pytest.mark.parametrize(
    ("returned_value", "observed_value", "expected"),
    [(16, 16, True), (15, 15, False), (16, 15, False), (15, 16, False)],
)
def test_update_matches_requires_both_returned_and_observed_values(
    returned_value: int, observed_value: int, expected: bool
) -> None:
    requested = {"id": "point-1", "position_nm": [16_000_000, 16_000_000]}
    returned = {"id": "point-1", "position_nm": [returned_value * 1_000_000] * 2}
    observed = {"id": "point-1", "position_nm": [observed_value * 1_000_000] * 2}
    assert probe._update_matches(requested, returned, observed) is expected


def test_update_matches_rejects_changed_identity_or_stale_table() -> None:
    requested = {"id": "table-1", "text": "SDK090 updated"}
    assert probe._update_matches(requested, dict(requested), dict(requested))
    assert not probe._update_matches(requested, requested, {**requested, "id": "table-2"})
    assert not probe._update_matches(requested, {**requested, "text": "SDK090"}, requested)


def test_linux_preparation_keeps_socket_and_profile_private(tmp_path, monkeypatch) -> None:
    bin_dir = tmp_path / "install/bin"
    template = bin_dir.parent / "share/kicad/template"
    template.mkdir(parents=True)
    for name in ("sym-lib-table", "fp-lib-table"):
        (template / name).write_text("fixture", encoding="utf-8")
    monkeypatch.setenv("KICAD_API_TOKEN", "unrelated-token")
    monkeypatch.setenv("TMPDIR", "/outside")
    monkeypatch.setenv("XDG_CONFIG_HOME", "/outside")
    root = tmp_path / "private"
    board, env, endpoint = probe._prepare(root, bin_dir, linux=True)
    assert board.parent == root / "project"
    assert env["TMPDIR"] == str(root / "tmp")
    assert env["XDG_CONFIG_HOME"] == str(root / "config")
    assert env["XDG_CACHE_HOME"] == str(root / "cache")
    assert "KICAD_API_TOKEN" not in env
    assert endpoint == "ipc://" + str(root / "tmp/kicad/api.sock")


def test_missing_persisted_deletion_cannot_qualify() -> None:
    checks = dict.fromkeys(probe.REQUIRED_CHECKS, True)
    assert "persisted_delete_clear" in checks
    del checks["persisted_delete_clear"]
    assert not probe._qualified({"checks": checks})


def test_archived_native_linux_report_remains_blocked() -> None:
    root = Path(__file__).resolve().parents[2]
    raw = (
        root / "docs/evidence/kicad-10-0-7/2026-12-14-expanded-ipc-native-linux.json"
    ).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == (
        "35b15cbc3981a842ed3f56e4d225632f37679280bfe31a85da8b93ed7610fa3e"
    )
    report = json.loads(raw)
    assert report["schema"] == "expanded-ipc-native-probe.v2"
    assert report["fixture_sha256"] == report["deleted_sha256"] == probe.FIXTURE_SHA256
    assert report["checks"].keys() == probe.REQUIRED_CHECKS
    assert report["checks"]["persisted_delete_clear"] is True
    assert report["status"] == "blocked"
    assert not probe._qualified(report)


@pytest.mark.parametrize("linux", [True, False])
def test_installed_editor_requires_absolute_nonredirected_file(tmp_path: Path, linux: bool) -> None:
    import argparse

    parser = argparse.ArgumentParser()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    editor = bin_dir / ("pcbnew" if linux else "pcbnew.exe")
    with pytest.raises(SystemExit):
        probe._installed_editor(parser, Path("relative/bin"), linux=linux)
    with pytest.raises(SystemExit):
        probe._installed_editor(parser, bin_dir, linux=linux)
    editor.write_text("fixture", encoding="utf-8")
    assert probe._installed_editor(parser, bin_dir, linux=linux) == (
        bin_dir.resolve(),
        editor.resolve(),
    )
    other = bin_dir / "other"
    editor.rename(other)
    try:
        editor.symlink_to(other)
    except OSError:
        pytest.skip("symlink creation unavailable")
    with pytest.raises(SystemExit):
        probe._installed_editor(parser, bin_dir, linux=linux)
