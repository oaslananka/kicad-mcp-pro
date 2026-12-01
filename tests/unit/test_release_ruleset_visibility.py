"""Diagnose the exact tag ruleset with the ordinary read-only runner token."""

from pathlib import Path

import pytest
import yaml

from scripts.check_draft_release_owner import verify_tag_protection
from scripts.check_tagged_python_cutover import require_runtime_environment
from scripts.probe_release_ruleset_visibility import probe
from tests.unit.test_draft_release_owner import REPO, TAG, FakeOwnerClient

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("visibility", ["absent", "empty", "nonempty", "invalid"])
def test_probe_distinguishes_hidden_and_empty_bypass_list(visibility: str) -> None:
    client = FakeOwnerClient()
    if visibility == "absent":
        del client.ruleset["bypass_actors"]
    elif visibility == "nonempty":
        client.ruleset["bypass_actors"] = [{"actor_id": 123}]
    elif visibility == "invalid":
        client.ruleset["bypass_actors"] = None
    result = probe(client)
    assert result["bypassVisibility"] == visibility
    assert result["tagProtectionVerified"] is (visibility == "empty")
    assert result["publicationAuthorized"] is False
    assert result["exclusiveWriterVerified"] is False
    assert client.calls == []
    assert "bypass_actors" not in result
    if visibility != "empty":
        with pytest.raises(ValueError, match="tag protection"):
            verify_tag_protection(client, REPO, TAG)


def test_probe_distinguishes_invalid_policy_from_hidden_bypass() -> None:
    client = FakeOwnerClient()
    client.ruleset["enforcement"] = "evaluate"
    result = probe(client)
    assert result["bypassVisibility"] == "empty"
    assert result["tagProtectionVerified"] is False


def test_probe_api_failure_not_reported_as_empty_bypass() -> None:
    class Unavailable(FakeOwnerClient):
        def tag_ruleset(self, repo: str) -> dict:
            raise ValueError("unavailable")

    assert probe(Unavailable()) == {
        "bypassVisibility": "unavailable",
        "tagProtectionVerified": False,
        "exclusiveWriterVerified": False,
        "publicationAuthorized": False,
    }


def test_release_validation_probe_uses_only_read_only_pr_token() -> None:
    doc = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())
    job = doc["jobs"]["ruleset-visibility"]
    assert job["permissions"] == {"contents": "read", "actions": "read", "attestations": "read"}
    assert job["if"] == (
        "github.repository == 'oaslananka/kicad-mcp-pro' && "
        "github.event_name == 'pull_request' && "
        "github.event.pull_request.head.repo.full_name == github.repository"
    )
    assert "environment" not in job
    checkout, probe_step = job["steps"]
    assert checkout["with"] == {"persist-credentials": False}
    require_runtime_environment(probe_step["env"], {})
    assert "python3 -m scripts.probe_release_ruleset_visibility" in probe_step["run"]
    assert "GITHUB_STEP_SUMMARY" in probe_step["run"]
    assert "secrets." not in str(job)


def test_probe_malformed_response_and_cli_output(monkeypatch, capsys) -> None:
    import json

    from scripts import probe_release_ruleset_visibility as diagnostic

    class Malformed(FakeOwnerClient):
        def tag_ruleset(self, repo: str) -> dict:
            return None  # type: ignore[return-value]

    result = probe(Malformed())
    assert result["bypassVisibility"] == "unavailable"
    assert result["tagProtectionVerified"] is False
    monkeypatch.setattr(diagnostic, "OwnerGitHubCLI", Malformed)
    assert diagnostic.main() == 0
    assert json.loads(capsys.readouterr().out) == result
