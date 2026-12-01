"""The upload pins bind exact Actions artifact metadata, not publication authority."""

from __future__ import annotations

from typing import Any

import pytest

from scripts import check_producer_output_receipts as receipts
from tests.unit.test_draft_producer_archive import FakeClient

REPO = receipts.REPOSITORY
SHA = "a" * 40
RUN = 991122
REPO_ID = 12345
SERVER = {"python", "mcpb", "pcm"}
ALL = set(receipts._ROLES)


class Artifacts:
    def __init__(self, selected: set[str]) -> None:
        self.calls: list[int] = []
        self.needs: dict[str, Any] = {"source": {"result": "success", "outputs": {}}}
        self.artifacts: dict[int, dict[str, Any]] = {}
        for job, roles in receipts._ROLES.items():
            outputs = {}
            self.needs[job] = {
                "result": "success" if job in selected else "skipped",
                "outputs": outputs,
            }
            if job not in selected:
                continue
            for role in roles:
                identifier = 1000 + len(self.artifacts)
                artifact = FakeClient().art
                artifact.update(
                    {
                        "id": identifier,
                        "name": role,
                        "url": f"https://api.github.com/repos/{REPO}/actions/artifacts/{identifier}",
                        "archive_download_url": (
                            f"https://api.github.com/repos/{REPO}/actions/artifacts/{identifier}/zip"
                        ),
                    }
                )
                self.artifacts[identifier] = artifact
                outputs[f"{role}-id"] = str(identifier)
                outputs[f"{role}-digest"] = artifact["digest"][7:]

    def artifact(self, repo: str, artifact_id: int) -> dict[str, Any]:
        assert repo == REPO
        self.calls.append(artifact_id)
        return self.artifacts[artifact_id]

    def workflow_run(self, repo: str, run_id: int) -> dict[str, Any]:
        pytest.fail("active-run pin check must not pretend to verify a completed run")

    def verify(self, selected: set[str]) -> dict[str, Any]:
        parameters = {
            "needs": self.needs,
            "selected": selected,
            "repo": REPO,
            "repo_id": REPO_ID,
            "run_id": RUN,
            "source_sha": SHA,
        }
        return receipts.verify_receipts(self, **parameters)


@pytest.mark.parametrize(("selected", "count"), [(SERVER, 4), ({"schemas"}, 1), (ALL, 8)])
def test_selected_artifact_pins_match_exact_api_metadata(selected: set[str], count: int) -> None:
    client = Artifacts(selected)
    result = client.verify(selected)
    assert len(result["artifacts"]) == len(client.calls) == count
    assert result["artifactOutputMetadataVerified"] is True
    for field in (
        "artifactArchiveDigestVerified",
        "producerJobIdentityVerified",
        "runAttemptVerified",
        "signedAttestationVerified",
        "publicationAuthorized",
    ):
        assert result[field] is False


@pytest.mark.parametrize("status", ["failure", "skipped", "cancelled", None])
def test_incomplete_selected_job_is_rejected_before_api(status: object) -> None:
    client = Artifacts(SERVER)
    client.needs["python"]["result"] = status
    with pytest.raises(ValueError, match="complete successful"):
        client.verify(SERVER)
    assert client.calls == []


@pytest.mark.parametrize("identifier", ["", "0", "-1", "abc", "1/zip", 1000])
def test_malformed_output_id_is_rejected_before_api(identifier: object) -> None:
    client = Artifacts(SERVER)
    client.needs["python"]["outputs"]["python-dist-id"] = identifier
    with pytest.raises(ValueError, match="identifier"):
        client.verify(SERVER)
    assert client.calls == []


def test_duplicate_ids_and_missing_pins_are_rejected_before_api() -> None:
    client = Artifacts(SERVER)
    outputs = client.needs["python"]["outputs"]
    outputs["python-release-evidence-id"] = outputs["python-dist-id"]
    with pytest.raises(ValueError, match="duplicate artifact"):
        client.verify(SERVER)
    del outputs["python-dist-digest"]
    with pytest.raises(ValueError, match="complete successful"):
        client.verify(SERVER)
    assert client.calls == []


@pytest.mark.parametrize("field", ["name", "digest", "expired", "size_in_bytes", "id"])
def test_wrong_artifact_metadata_rejected(field: str) -> None:
    client = Artifacts(SERVER)
    client.artifacts[1000][field] = {
        "name": "wrong",
        "digest": "sha256:" + "0" * 64,
        "expired": True,
        "size_in_bytes": 0,
        "id": 999,
    }[field]
    with pytest.raises(ValueError):
        client.verify(SERVER)


@pytest.mark.parametrize(
    ("field", "value"),
    [("id", 44), ("repository_id", 44), ("head_repository_id", 44), ("head_sha", "b" * 40)],
)
def test_wrong_source_or_run_rejected(field: str, value: object) -> None:
    client = Artifacts(SERVER)
    client.artifacts[1000]["workflow_run"][field] = value
    with pytest.raises(ValueError, match="different workflow"):
        client.verify(SERVER)


def test_unselected_outputs_and_wrong_source_gate_fail_closed() -> None:
    client = Artifacts(SERVER)
    client.needs["npm"]["outputs"] = {"unexpected": "something"}
    with pytest.raises(ValueError, match="unselected"):
        client.verify(SERVER)
    client.needs["source"]["result"] = "failure"
    with pytest.raises(ValueError, match="source gate"):
        client.verify(SERVER)
    assert client.calls == []


def test_cli_requires_valid_context(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setenv("SERVER_SELECTED", "invalid")
    assert receipts.main() == 1
    assert "denied" in capsys.readouterr().err


def test_cli_accepts_complete_selected_metadata(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    import json

    client = Artifacts(ALL)
    monkeypatch.setattr(receipts, "GitHubArtifactClient", lambda: client)
    for key, value in {
        "SERVER_SELECTED": "true",
        "SCHEMAS_SELECTED": "true",
        "NPM_SELECTED": "true",
        "CONTAINER_SELECTED": "true",
        "REGISTRY_SELECTED": "true",
        "PRODUCER_NEEDS": json.dumps(client.needs),
        "REPOSITORY_NAME": REPO,
        "REPOSITORY_ID": str(REPO_ID),
        "RUN_ID": str(RUN),
        "SOURCE_SHA": SHA,
    }.items():
        monkeypatch.setenv(key, value)
    assert receipts.main() == 0
    assert len(json.loads(capsys.readouterr().out)["artifacts"]) == 8


@pytest.mark.parametrize("selected", [{"npm"}, {"python"}, {"schemas", "registry"}, set()])
def test_inconsistent_family_selection_rejected_before_api(selected: set[str]) -> None:
    client = Artifacts(selected)
    with pytest.raises(ValueError, match="selection"):
        client.verify(selected)
    assert client.calls == []
