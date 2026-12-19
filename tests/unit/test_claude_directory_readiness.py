"""Claude-facing local packages: confined workspace and consistent listing facts."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _manifest() -> dict[str, object]:
    return json.loads((ROOT / "packaging" / "mcpb" / "manifest.json").read_text(encoding="utf-8"))


def test_mcpb_requires_a_user_chosen_workspace_root() -> None:
    manifest = _manifest()
    option = manifest["user_config"]["workspace_root"]  # type: ignore[index]
    env = manifest["server"]["mcp_config"]["env"]  # type: ignore[index]

    assert option["type"] == "directory"
    assert option["required"] is True
    assert not option.get("multiple", False)
    assert "default" not in option
    assert env["KICAD_MCP_WORKSPACE_ROOT"] == "${user_config.workspace_root}"


def test_mcpb_defaults_to_readonly_and_exposes_the_mode_choice() -> None:
    manifest = _manifest()
    option = manifest["user_config"]["operating_mode"]  # type: ignore[index]
    env = manifest["server"]["mcp_config"]["env"]  # type: ignore[index]

    assert option["type"] == "string"
    assert option["default"] == "readonly"
    assert not option.get("required", False)
    assert "readonly" in option["description"] and "write" in option["description"]
    assert env["KICAD_MCP_OPERATING_MODE"] == "${user_config.operating_mode}"


def test_mcpb_declares_only_known_user_config_keys_in_env() -> None:
    manifest = _manifest()
    env = manifest["server"]["mcp_config"]["env"]  # type: ignore[index]
    declared = set(manifest["user_config"])  # type: ignore[arg-type]

    for value in env.values():
        if value.startswith("${user_config."):
            assert value[len("${user_config.") : -1] in declared


def test_anthropic_directory_form_states_the_package_license() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    license_id = project["license"]["text"]
    text = (ROOT / "docs" / "submission" / "anthropic-directory.md").read_text(encoding="utf-8")

    assert f"License: `{license_id}`" in text
    assert "License: `MIT`" not in text
