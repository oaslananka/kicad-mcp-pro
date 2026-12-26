"""Read-only Windows Cloud recovery guidance: portable no-credential regression."""

from __future__ import annotations

import pytest
import typer

from kicad_mcp import cloud_windows_user_cli


@pytest.mark.parametrize("error", [OSError("private folder path"), ValueError("secret record")])
def test_status_failure_explains_owner_safe_recovery_without_new_pairing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], error: Exception
) -> None:
    monkeypatch.setattr(cloud_windows_user_cli, "scheduler_state", lambda: "Off")

    def fail_selected() -> None:
        raise error

    def forbidden(*_args: object, **_kwargs: object) -> None:
        pytest.fail("A read-only status failure cannot contact Cloud, pair or register a project")

    monkeypatch.setattr(cloud_windows_user_cli, "selected_project", fail_selected)
    monkeypatch.setattr(cloud_windows_user_cli, "enroll_windows_device", forbidden)
    monkeypatch.setattr(cloud_windows_user_cli, "register_windows_project", forbidden)
    monkeypatch.setattr(cloud_windows_user_cli, "_cloud_project_state", forbidden)

    with pytest.raises(typer.Exit) as raised:
        cloud_windows_user_cli.show_status()
    output = capsys.readouterr().out
    assert raised.value.exit_code == 1
    assert "needs repair" in output
    assert "Restore the original owner-selected KiCad folder" in output
    assert "Cloud Projects page" in output and "Add project" in output
    assert "Do not re-pair" in output
    assert "private folder path" not in output
    assert "secret record" not in output
    assert "Cloud access not verified" in output
