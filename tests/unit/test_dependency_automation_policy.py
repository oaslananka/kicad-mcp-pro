"""Renovate is the only update bot and GitHub native auto-merge is the merge path."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _config() -> dict[str, object]:
    return json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))


def _rule(**match: object) -> dict[str, object]:
    rules = [
        rule
        for rule in _config()["packageRules"]
        if all(rule.get(key) == value for key, value in match.items())
    ]
    assert len(rules) == 1, match
    return rules[0]


def test_renovate_is_the_only_dependency_update_bot() -> None:
    assert not (ROOT / ".mergify.yml").exists()
    assert not (ROOT / ".github" / "dependabot.yml").exists()
    assert not (ROOT / ".github" / "dependabot.yaml").exists()
    config = _config()
    assert config.get("enabled", True) is True
    # Every ecosystem (uv, npm/pnpm, package-lock, Actions, Docker, Compose) stays in scope.
    assert "enabledManagers" not in config
    assert "includePaths" not in config


def test_non_major_updates_are_grouped_weekly_and_auto_merged() -> None:
    config = _config()
    assert "group:allNonMajor" in config["extends"]
    assert config["schedule"] == ["* 3-6 * * 1"]
    assert config["timezone"] == "Europe/Istanbul"
    assert config["minimumReleaseAge"] == "7 days"
    assert config["internalChecksFilter"] == "strict"
    assert config["prConcurrentLimit"] <= 3
    assert config["prHourlyLimit"] <= 2
    assert config["automerge"] is True
    assert config["automergeType"] == "pr"
    assert config["platformAutomerge"] is True
    assert config["automergeStrategy"] == "squash"
    assert config["dependencyDashboard"] == {"enabled": True}
    assert config["lockFileMaintenance"]["enabled"] is True
    assert all(rule.get("automerge", True) is True for rule in config["packageRules"])


def test_major_updates_are_monthly_after_quarantine() -> None:
    majors = [
        rule
        for rule in _config()["packageRules"]
        if rule.get("matchUpdateTypes") == ["major"] and "matchPackageNames" not in rule
    ]
    assert len(majors) == 1
    major = majors[0]
    assert major["schedule"] == ["* 3-6 1 * *"]
    assert major["minimumReleaseAge"] == "14 days"
    assert "enabled" not in major


def test_security_updates_skip_schedule_and_release_age() -> None:
    alerts = _config()["vulnerabilityAlerts"]
    assert alerts["enabled"] is True
    assert alerts["schedule"] == []
    assert alerts["minimumReleaseAge"] is None


def test_runtime_lines_stay_deliberate_migrations() -> None:
    runtime = _rule(matchPackageNames=["node", "@types/node", "pnpm"])
    assert runtime["matchUpdateTypes"] == ["major"]
    assert runtime["enabled"] is False
    assert _rule(matchDepTypes=["requires-python"])["enabled"] is False

    python = _rule(matchDepNames=["python"])
    assert python["groupName"] == "Python runtime"
    allowed = re.compile(python["allowedVersions"].strip("/"))
    for version in ("3.13.17", "3.14.10-alpine3.23", "3.14.11-slim", "3.14"):
        assert allowed.search(version), version
    for version in ("3.15.0", "3.15.0-alpine3.23", "3.16.1-slim", "4.0.0"):
        assert not allowed.search(version), version


def test_overrides_respect_their_parents_supported_range() -> None:
    assert _rule(matchPackageNames=["hono"])["allowedVersions"] == ">=4.13.16 <5"
    assert _rule(matchPackageNames=["fast-uri"])["allowedVersions"] == "<4"


def test_updates_that_need_a_coordinated_change_do_not_open_failing_prs() -> None:
    assert _rule(matchDatasources=["github-runners"])["enabled"] is False
    assert _rule(matchDepNames=["node", "pnpm", "uv", "ghcr.io/astral-sh/uv"])["enabled"] is False
    assert _rule(matchFileNames=[".python-version"])["enabled"] is False


def test_auto_merge_waits_for_required_checks_without_approvals() -> None:
    ruleset = json.loads((ROOT / ".github" / "rulesets" / "main.json").read_text(encoding="utf-8"))
    rules = {rule["type"]: rule.get("parameters", {}) for rule in ruleset["rules"]}
    checks = rules["required_status_checks"]
    contexts = {check["context"] for check in checks["required_status_checks"]}
    assert "Required PR Gate" in contexts
    assert rules["pull_request"]["required_approving_review_count"] == 0
    assert rules["pull_request"]["allowed_merge_methods"] == ["squash"]


def test_dependency_policy_documents_lockfiles_and_merge_path() -> None:
    policy = (ROOT / "docs" / "development" / "dependency-management.md").read_text(
        encoding="utf-8"
    )
    for lockfile in ("uv.lock", "pnpm-lock.yaml", "package-lock.json"):
        assert lockfile in policy
    assert "renovate.json" in policy
    assert "auto-merge" in policy
    assert "Mergify" not in policy
