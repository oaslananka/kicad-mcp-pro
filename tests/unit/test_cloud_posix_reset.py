"""Linux and macOS owner reset: move the saved pairing aside, never delete it."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from click import unstyle
from typer.testing import CliRunner

from kicad_mcp import cloud_local_registry, cloud_managed_connector, cloud_posix_reset
from kicad_mcp import cloud_user_cli as cli

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file locks and modes")


def saved_pairing(root: Path) -> None:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in ("projects", "keys", "archived-project-registrations"):
        (root / name).mkdir(mode=0o700)
        (root / name / "entry").write_text(name, encoding="utf-8")
    (root / "connector-foreground.json").write_text("{}", encoding="utf-8")


@posix_only
def test_reset_moves_the_selection_and_keys_aside(tmp_path: Path) -> None:
    root = tmp_path / "cloud"
    saved_pairing(root)
    moved = cloud_posix_reset.forget_posix_pairing(root, stamp="20260101T000000Z")
    backup = root / "pairing-backups" / "20260101T000000Z"
    assert moved == ["projects", "keys", "connector-foreground.json"]
    assert (backup / "keys" / "entry").read_text(encoding="utf-8") == "keys"
    assert not (root / "projects").exists()
    assert not (root / "keys").exists()
    assert (root / "archived-project-registrations" / "entry").exists()
    assert backup.stat().st_mode & 0o077 == 0
    assert cloud_posix_reset.forget_posix_pairing(root, stamp="20260101T000001Z") == []


@posix_only
def test_reset_refuses_while_a_connector_holds_the_session(tmp_path: Path) -> None:
    root = tmp_path / "cloud"
    saved_pairing(root)
    with cloud_managed_connector._connector_session_lock(root):
        with pytest.raises(cloud_managed_connector.ConnectorAlreadyRunningError):
            cloud_posix_reset.forget_posix_pairing(root, stamp="20260101T000000Z")
    assert (root / "projects" / "entry").exists()


def test_reset_on_a_computer_with_nothing_saved_creates_nothing(tmp_path: Path) -> None:
    root = tmp_path / "never-paired"
    assert cloud_posix_reset.forget_posix_pairing(root, stamp="20260101T000000Z") == []
    assert not root.exists()


@pytest.fixture
def linux_owner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[Path]:
    calls: list[Path] = []

    def forget(root: Path, *, stamp: str) -> list[str]:
        calls.append(root)
        return ["projects", "keys"]

    monkeypatch.setattr(cli, "_owner_terminal", lambda: True)
    monkeypatch.setattr(cli, "_is_windows", lambda: False)
    monkeypatch.setattr(cloud_local_registry, "default_registry_root", lambda: tmp_path)
    monkeypatch.setattr(cloud_posix_reset, "forget_posix_pairing", forget)
    return calls


def test_linux_owner_can_reset_after_confirming(linux_owner: list[Path], tmp_path: Path) -> None:
    result = CliRunner().invoke(cli.cloud_app, ["reset-pairing"], input="y\n")
    assert result.exit_code == 0, result.output
    assert linux_owner == [tmp_path]
    assert "Removed: projects, keys" in unstyle(result.output)


def test_linux_reset_declined_changes_nothing(linux_owner: list[Path]) -> None:
    result = CliRunner().invoke(cli.cloud_app, ["reset-pairing"], input="n\n")
    assert result.exit_code != 0
    assert linux_owner == []


def test_linux_reset_explains_a_running_connector(
    linux_owner: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    def busy(root: Path, *, stamp: str) -> list[str]:
        raise cloud_managed_connector.ConnectorAlreadyRunningError("busy")

    monkeypatch.setattr(cloud_posix_reset, "forget_posix_pairing", busy)
    result = CliRunner().invoke(cli.cloud_app, ["reset-pairing"], input="y\n")
    assert result.exit_code != 0
    assert "Stop the running Cloud Connector" in unstyle(result.output)
