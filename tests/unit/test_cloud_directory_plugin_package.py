"""Verify the public plugin package without contacting a provider."""

from __future__ import annotations

import json
import re
import runpy
import zipfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "integrations/cloud-directory-plugin"
URL = "https://kicad-mcp-pro.oaslananka.dev/mcp"
SKILL = "skills/kicad-projects/SKILL.md"
ARCHIVES = runpy.run_path(str(ROOT / "scripts/build_cloud_plugin_archives.py"))
_DIRECT = runpy.run_path(str(ROOT / "scripts/build_cloud_direct_tools.py"))
PUBLISHED = {"list_projects", *_DIRECT["READ_TOOLS"], *_DIRECT["WRITE_TOOLS"]}


def _json(name: str) -> dict:
    return json.loads((PACKAGE / name).read_text(encoding="utf-8"))


def test_portable_openai_package_is_remote_and_separate_from_local_stdio() -> None:
    plugin = _json("plugin.json")
    remote = _json("mcp.json")
    local = json.loads((ROOT / "mcp.json").read_text())
    assert plugin["$schema"] == "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
    assert plugin["name"] == "design-tools-for-kicad"
    assert plugin["license"] == "AGPL-3.0-only"
    assert remote["$schema"] == "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
    assert remote["mcpServers"]["kicad-cloud"]["type"] == "streamable-http"
    assert remote["mcpServers"]["kicad-cloud"]["url"] == URL
    assert local["mcpServers"]["kicad"]["type"] == "stdio"


def test_listing_follows_the_directory_rules_and_has_no_hooks_or_app_references() -> None:
    extension = _json("plugin.json")["extensions"]["com.openai"]
    assert ARCHIVES["package_problems"]() == []
    assert (PACKAGE / extension["onboardingSkill"]).is_file()
    assert "apps" not in extension
    assert "hooks" not in extension
    assert not (PACKAGE / ".app.json").exists()
    assert not (PACKAGE / "hooks").exists()
    # Reviewer access belongs in the review form, never in the package.
    assert not {"test_credentials", "reviewer_instructions"} & set(extension["review"])


@pytest.mark.parametrize(
    ("field", "value", "problem"),
    [
        ("displayName", "KiCad MCP Pro", "displayName must not contain MCP or Plugin"),
        ("shortDescription", "x" * 31, "shortDescription must have 1 to 30 characters"),
        ("supportURL", "http://example.com", "supportURL must be a public HTTPS address"),
        ("defaultPrompt", ["same", "same"], "defaultPrompt allows 3 different prompts"),
        ("defaultPrompt", ["x" * 129], "a default prompt has more than 128 characters"),
    ],
)
def test_broken_listing_values_are_reported(field: str, value: object, problem: str) -> None:
    listing = _json("plugin.json")["extensions"]["com.openai"]["interface"]
    assert ARCHIVES["_listing_problems"]({**listing, field: value}) == [problem]


def test_review_cases_name_only_published_tools() -> None:
    cases = _json("plugin.json")["extensions"]["com.openai"]["review"]["test_cases"]
    named = {
        tool.strip() for case in cases["positive"] for tool in case["tools_triggered"].split(",")
    }
    assert named <= PUBLISHED
    assert all(set(case) == {"description", "prompt"} for case in cases["negative"])


def test_archives_hold_exactly_the_files_of_each_host(tmp_path: Path) -> None:
    chatgpt, claude = ARCHIVES["write_archives"](tmp_path)
    with zipfile.ZipFile(chatgpt) as archive:
        assert set(archive.namelist()) == {"plugin.json", "mcp.json", "assets/logo.png", SKILL}
    with zipfile.ZipFile(claude) as archive:
        assert set(archive.namelist()) == {".claude-plugin/plugin.json", ".mcp.json", SKILL}


def test_openai_oauth_uses_the_service_endpoints_and_no_embedded_secrets() -> None:
    server = _json("mcp.json")["mcpServers"]["kicad-cloud"]
    issuer = URL.removesuffix("/mcp") + "/api/auth/oauth2/"
    assert server["extensions"]["com.openai"]["auth"] == {
        "type": "oauth",
        "authorizationUrl": issuer + "authorize",
        "tokenUrl": issuer + "token",
        "client": {"mode": "cimd"},
        "resource": URL,
        "baseScopes": ["projects:read", "projects:write", "offline_access"],
    }
    assert "headers" not in server
    assert not re.search(
        r'"(clientSecret|apiKey)"', (PACKAGE / "mcp.json").read_text(encoding="utf-8")
    )


def test_claude_plugin_points_to_the_same_public_https_service() -> None:
    claude = _json(".claude-plugin/plugin.json")
    assert claude["name"] == "design-tools-for-kicad"
    assert claude["version"] == _json("plugin.json")["version"]
    assert claude["mcpServers"] == "./.mcp.json"
    assert claude["skills"] == ["./skills/kicad-projects"]
    assert _json(".mcp.json") == {"mcpServers": {"kicad-cloud": {"type": "http", "url": URL}}}


def test_skill_names_only_published_tools() -> None:
    text = (PACKAGE / SKILL).read_text(encoding="utf-8")
    fields = yaml.safe_load(text.split("---", 2)[1])
    assert fields["name"] == "kicad-projects"
    named = set(re.findall(r"`((?:[a-z]+_)+[a-z]+)`", text)) - {"project_id"}
    assert "list_projects" in named
    assert 'mcp.registerTool("list_projects"' in (ROOT / "apps/cloud/src/mcp.ts").read_text(
        encoding="utf-8"
    )
    assert named <= PUBLISHED
    assert "Edit only when the user asked for that change." in text
    assert "never infer" in text.lower()
