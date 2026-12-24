"""Owner reset of a stale device pairing: back up, then remove selection records only."""

from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner, Result

from kicad_mcp import cloud_local_registry, cloud_windows_task_scheduler
from kicad_mcp import cloud_user_cli as cli
from kicad_mcp import cloud_windows_connector as connector
from kicad_mcp import cloud_windows_credentials as credentials
from kicad_mcp import cloud_windows_device_bootstrap as bootstrap
from kicad_mcp.cloud_pair_keys import LocalApprovalDeniedError
from kicad_mcp.cloud_windows_single_instance import CloudConnectorAlreadyRunningError

DEVICE = (bootstrap._DEVICE_SELECTION_SLOT, "selected")
PROJECT = (connector._SELECTED_RECORD_ID, "selected")
ACTIVE = (connector._ACTIVE_RECORD_ID, "active")
SWITCH = (bootstrap._DEVICE_SELECTION_SLOT, "recovery_switch")
PENDING = (bootstrap._DEVICE_SELECTION_SLOT, "initial_pending")
KEY = ("a" * 32, "key")

Vault = dict[tuple[str, str], bytes]


@pytest.fixture
def vault(monkeypatch: pytest.MonkeyPatch) -> Vault:
    saved: Vault = {
        # Unreadable on purpose: a reset must not depend on the records being valid.
        DEVICE: b"stale device marker",
        PROJECT: b"stale project marker",
        ACTIVE: b"stale active marker",
        KEY: b"private device key",
    }
    monkeypatch.setattr(
        bootstrap, "read_credential", lambda record, part: saved.get((record, part))
    )
    monkeypatch.setattr(
        credentials,
        "delete_credential",
        lambda record, part: saved.pop((record, part), None) is not None,
    )
    return saved


def backup_records(folder: Path) -> dict[tuple[str, str], bytes]:
    (backup,) = folder.glob("forgotten-pairing-*.json")
    document = json.loads(backup.read_text(encoding="utf-8"))
    return {
        (item["slot"], item["part"]): base64.b64decode(item["data"]) for item in document["records"]
    }


def test_declined_reset_changes_nothing(vault: Vault, tmp_path: Path) -> None:
    before = dict(vault)
    removed = bootstrap.forget_saved_pairing(backup_dir=tmp_path / "backups", confirm=lambda: False)
    assert removed == []
    assert vault == before
    assert not (tmp_path / "backups").exists()


def test_reset_backs_up_then_removes_the_selection_and_keeps_keys(
    vault: Vault, tmp_path: Path
) -> None:
    before = dict(vault)
    removed = bootstrap.forget_saved_pairing(backup_dir=tmp_path / "backups", confirm=lambda: True)
    assert removed == ["selected device", "selected project", "active connection"]
    assert vault == {KEY: b"private device key"}
    assert backup_records(tmp_path / "backups") == {
        record: before[record] for record in (DEVICE, PROJECT, ACTIVE)
    }


def test_reset_also_clears_interrupted_recovery_and_first_pairing(
    vault: Vault, tmp_path: Path
) -> None:
    vault[SWITCH] = b"half finished switch"
    vault[PENDING] = b"half finished first pairing"
    removed = bootstrap.forget_saved_pairing(backup_dir=tmp_path, confirm=lambda: True)
    assert removed[-2:] == ["interrupted recovery", "unfinished first pairing"]
    assert vault == {KEY: b"private device key"}
    assert set(backup_records(tmp_path)) == {DEVICE, PROJECT, ACTIVE, SWITCH, PENDING}


def test_nothing_saved_asks_nothing(vault: Vault, tmp_path: Path) -> None:
    for record in (DEVICE, PROJECT, ACTIVE):
        del vault[record]
    removed = bootstrap.forget_saved_pairing(
        backup_dir=tmp_path / "backups", confirm=lambda: pytest.fail("nothing to confirm")
    )
    assert removed == []
    assert not (tmp_path / "backups").exists()


def test_without_a_backup_nothing_is_removed(vault: Vault, tmp_path: Path) -> None:
    before = dict(vault)
    blocked = tmp_path / "backups"
    blocked.write_text("a file where the folder should be", encoding="utf-8")
    with pytest.raises(LocalApprovalDeniedError):
        bootstrap.forget_saved_pairing(backup_dir=blocked, confirm=lambda: True)
    assert vault == before


@pytest.fixture
def owner_cli(vault: Vault, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    calls: list[str] = []
    monkeypatch.setattr(cli, "_owner_terminal", lambda: True)
    monkeypatch.setattr(cli, "_is_windows", lambda: True)
    monkeypatch.setattr(cli, "owner_connector_instance", lambda **_options: nullcontext())
    monkeypatch.setattr(cloud_local_registry, "default_registry_root", lambda: tmp_path)

    def stop_task() -> bool:
        calls.append("task_removed")
        return True

    monkeypatch.setattr(cloud_windows_task_scheduler, "stop_and_remove_owner_task", stop_task)
    return calls


def reset(answer: str) -> Result:
    return CliRunner().invoke(cli.cloud_app, ["reset-pairing"], input=answer)


def test_cli_reset_stops_the_background_connector_and_reports(
    vault: Vault, owner_cli: list[str], tmp_path: Path
) -> None:
    result = reset("y\n")
    assert result.exit_code == 0, result.output
    assert owner_cli == ["task_removed"]
    assert vault == {KEY: b"private device key"}
    assert "selected device" in result.output
    assert str(tmp_path / "pairing-backups") in result.output


def test_cli_declined_reset_leaves_everything(vault: Vault, owner_cli: list[str]) -> None:
    before = dict(vault)
    result = reset("n\n")
    assert result.exit_code != 0
    assert owner_cli == []
    assert vault == before


def test_cli_reports_when_there_is_nothing_to_reset(vault: Vault, owner_cli: list[str]) -> None:
    for record in (DEVICE, PROJECT, ACTIVE):
        del vault[record]
    result = reset("")
    assert result.exit_code == 0, result.output
    assert "no saved pairing" in result.output
    assert owner_cli == []


def test_cli_keeps_the_pairing_when_the_background_connector_will_not_stop(
    vault: Vault, owner_cli: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    before = dict(vault)
    monkeypatch.setattr(cloud_windows_task_scheduler, "stop_and_remove_owner_task", lambda: False)
    result = reset("y\n")
    assert result.exit_code != 0
    assert "could not be stopped" in result.output
    assert vault == before


def test_cli_refuses_while_a_connector_is_running(
    vault: Vault, owner_cli: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    before = dict(vault)

    @contextmanager
    def already_running(**_options: object) -> Iterator[None]:
        raise CloudConnectorAlreadyRunningError("running")
        yield

    monkeypatch.setattr(cli, "owner_connector_instance", already_running)
    result = reset("y\n")
    assert result.exit_code != 0
    assert "Ctrl+C" in result.output
    assert vault == before


@pytest.mark.parametrize("missing", ["_owner_terminal", "_is_windows"])
def test_cli_needs_an_interactive_windows_owner(
    vault: Vault, owner_cli: list[str], monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    before = dict(vault)
    monkeypatch.setattr(cli, missing, lambda: False)
    result = reset("y\n")
    assert result.exit_code != 0
    assert vault == before


def test_policy_rejection_messages_point_to_the_reset(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    statuses: list[str] = []
    project = SimpleNamespace(origin=cli.DEFAULT_CLOUD_ORIGIN)
    connector._notify_owner_reapproval(statuses.append, project)  # type: ignore[arg-type]
    assert "cloud reset-pairing" in statuses[0]

    async def refused(**_options: object) -> None:
        raise connector.CloudOwnerReapprovalRequiredError("private server reason")

    monkeypatch.setattr(connector, "_active", lambda: object())
    monkeypatch.setattr(connector, "run_connector", refused)
    assert connector.main(["run"]) == 3
    assert "cloud reset-pairing" in capsys.readouterr().err


def test_failed_repair_points_to_the_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(**_options: object) -> None:
        raise LocalApprovalDeniedError("private reason")

    monkeypatch.setattr(bootstrap, "repair_device_only", refused)
    with pytest.raises(Exception, match="cloud reset-pairing"):
        cli._repair_remote_device(cli.DEFAULT_CLOUD_ORIGIN, "Lab", True)


def test_device_only_rejection_points_to_the_reset(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def refused(*_args: object, **_options: object) -> bool:
        raise connector.CloudOwnerReapprovalRequiredError("private server reason")

    monkeypatch.setattr(cli, "_owner_terminal", lambda: True)
    monkeypatch.setattr(
        bootstrap,
        "selected_device",
        lambda: SimpleNamespace(origin="https://cloud.example.test"),
    )
    monkeypatch.setattr(cli, "_windows_update_session", refused)
    with pytest.raises(cli.typer.Exit):
        cli._connect_unbound_windows_device("https://cloud.example.test", "Lab")
    assert "cloud reset-pairing" in capsys.readouterr().err
