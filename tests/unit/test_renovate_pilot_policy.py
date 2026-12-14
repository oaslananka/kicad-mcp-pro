"""Keep one update producer per path and automatic merging behind protected CI."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CHECKS = {
    "mcp-server (ubuntu-24.04)",
    "mcp-server (windows-2025)",
    "mcp-server (macos-15)",
    "mcp-npm (ubuntu-24.04)",
    "mcp-npm (windows-2025)",
    "mcp-npm (macos-15)",
    "protocol-schemas",
    "scan",
    "analyze (python)",
    "analyze (javascript-typescript)",
    "Required PR Gate",
    "SonarCloud Scan",
    "dependency-review",
}


def _config() -> dict[str, object]:
    return json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))


def _mergify() -> dict[str, object]:
    return yaml.safe_load((ROOT / ".mergify.yml").read_text(encoding="utf-8"))


def test_pilot_has_single_nonoverlapping_update_producer() -> None:
    config = _config()
    assert config["enabled"] is True
    assert config["enabledManagers"] == ["npm"]
    assert config["includePaths"] == ["integrations/chatgpt-app/apps-sdk/**"]
    assert config["automerge"] is False
    assert config["platformAutomerge"] is False
    assert config["prConcurrentLimit"] == 1
    assert config["prHourlyLimit"] <= 1
    assert config["separateMinorPatch"] is True

    updates = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text(encoding="utf-8"))[
        "updates"
    ]
    security_only = next(
        entry
        for entry in updates
        if entry["package-ecosystem"] == "npm"
        and entry["directory"] == "/integrations/chatgpt-app/apps-sdk"
    )
    assert security_only["open-pull-requests-limit"] == 0
    security_group = security_only["groups"]["npm-chatgpt-app-security"]
    assert security_group["applies-to"] == "security-updates"
    assert security_group["patterns"] == ["*"]
    assert ("npm", "/") in {(entry["package-ecosystem"], entry["directory"]) for entry in updates}
    assert (ROOT / "integrations/chatgpt-app/apps-sdk/package-lock.json").is_file()


def test_security_major_lockfile_policy() -> None:
    config = _config()
    # GitHub Dependabot security updates / alerts remain the security producer.
    assert config["vulnerabilityAlerts"]["enabled"] is False
    assert config["vulnerabilityAlerts"]["minimumReleaseAge"] is None
    assert config["lockFileMaintenance"]["enabled"] is False
    assert config["lockFileMaintenance"]["automerge"] is False
    major = next(
        rule for rule in config["packageRules"] if "major" in rule.get("matchUpdateTypes", [])
    )
    assert major["dependencyDashboardApproval"] is False
    assert major["automerge"] is False


def test_renovate_queue_is_automatic_for_all_update_types() -> None:
    mergify = _mergify()
    queues = {rule["name"]: rule for rule in mergify["queue_rules"]}
    queue = queues["renovate-dependencies"]
    guards = {
        "author = renovate[bot]",
        "base = main",
        "-draft",
        "#review-threads-unresolved = 0",
    }
    for kind in ("merge_conditions", "queue_conditions"):
        assert set(queue[kind]) == guards | {f"check-success = {name}" for name in CHECKS}
    rule = next(
        rule
        for rule in mergify["pull_request_rules"]
        if rule["actions"]["queue"]["name"] == "renovate-dependencies"
    )
    assert set(rule["conditions"]) == guards
    assert all(rule["automerge"] is False for rule in _config()["packageRules"])


def test_maintainer_queue_excludes_bots_and_stays_manual() -> None:
    mergify = _mergify()
    maintainer = next(rule for rule in mergify["queue_rules"] if rule["name"] == "maintainer")
    for kind in ("merge_conditions", "queue_conditions"):
        assert "author != dependabot[bot]" in maintainer[kind]
        assert "author != renovate[bot]" in maintainer[kind]
    assert all(
        rule["actions"]["queue"]["name"] != "maintainer" for rule in mergify["pull_request_rules"]
    )


def test_hono_updates_respect_sdk_compatible_range() -> None:
    rules = [
        rule for rule in _config()["packageRules"] if rule.get("matchPackageNames") == ["hono"]
    ]
    assert len(rules) == 1
    assert rules[0]["allowedVersions"] == ">=4.13.16 <5"
    assert rules[0]["automerge"] is False
