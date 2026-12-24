"""The public `cloud` command surface after the write issuer was removed."""

from __future__ import annotations

import re

import pytest
from typer.testing import CliRunner

from kicad_mcp import cloud_user_cli


def help_text(*arguments: str) -> str:
    result = CliRunner().invoke(
        cloud_user_cli.cloud_app, [*arguments, "--help"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    return re.sub(r"\x1b\[[0-9;]*m", "", result.output)


def test_current_commands_and_the_read_only_switch_are_listed() -> None:
    text = help_text()
    for expected in ("undo", "reset-pairing", "--read-only"):
        assert expected in text


@pytest.mark.parametrize("removed", ["trust-write-issuer", "forget-native-write", "--managed-edit"])
def test_removed_write_issuer_surface_is_gone(removed: str) -> None:
    assert removed not in help_text()
