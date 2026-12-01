"""Integrate exact archive output pins, signed subjects and the server inventory."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import pytest

from scripts import prepare_owner_server_assets as owner
from tests.unit.test_assemble_mcp_server_draft_assets import SOURCE, TAG, _fixture
from tests.unit.test_producer_output_receipts import REPO, REPO_ID, RUN, SERVER, Artifacts


class SignedSubjects:
    def __init__(self, *, wrong_attempt: bool = False) -> None:
        self.wrong_attempt = wrong_attempt
        self.calls: list[str] = []

    def verify(self, *, path: Path, repo: str, sha: str, signer: str, source_ref: str) -> list:
        assert repo == REPO and sha == SOURCE and source_ref == "refs/heads/main"
        assert signer.startswith(".github/workflows/prepare-")
        self.calls.append(path.name)
        invocation = f"https://github.com/{REPO}/actions/runs/{RUN}/attempts/1"
        if self.wrong_attempt:
            invocation += "0"
        return [
            {
                "verificationResult": {
                    "statement": {
                        "predicateType": "https://slsa.dev/provenance/v1",
                        "subject": [
                            {
                                "name": path.name,
                                "digest": {"sha256": hashlib.sha256(path.read_bytes()).hexdigest()},
                            }
                        ],
                        "predicate": {"runDetails": {"metadata": {"invocationId": invocation}}},
                    },
                    "signature": {"certificate": {"runInvocationURI": invocation}},
                }
            }
        ]


def fixture(tmp_path: Path) -> tuple[Artifacts, Path]:
    values = _fixture(tmp_path)
    archives = tmp_path / "archives"
    archives.mkdir()
    client = Artifacts(SERVER)
    roles = {
        "python-dist": "python_dist",
        "python-release-evidence": "python_evidence",
        "mcpb-release-evidence": "mcpb",
        "kicad-pcm-release-evidence": "pcm",
    }
    for identifier, record in client.artifacts.items():
        source = values[roles[record["name"]]]
        path = archives / f"{identifier}.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for member in source.iterdir():
                archive.write(member, member.name)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        record["digest"] = "sha256:" + digest
        record["size_in_bytes"] = path.stat().st_size
        for job in client.needs.values():
            for key, value in list(job["outputs"].items()):
                if key.endswith("-id") and value == str(identifier):
                    job["outputs"][key[:-3] + "-digest"] = digest
    return client, archives


def prepare(tmp_path: Path, client: Artifacts, archives: Path, verifier: SignedSubjects) -> dict:
    return owner.prepare_server_assets(
        client,
        verifier,
        needs=client.needs,
        selected=SERVER,
        repo_id=REPO_ID,
        run_id=RUN,
        run_attempt=1,
        source_sha=SOURCE,
        tag=TAG,
        archive_dir=archives,
        output=tmp_path / "approved",
    )


def test_complete_family_is_assembled_and_signed(tmp_path: Path) -> None:
    client, archives = fixture(tmp_path)
    verifier = SignedSubjects()
    result = prepare(tmp_path, client, archives, verifier)
    assert result["assetCount"] == 11
    assert result["signedPackageCount"] == len(verifier.calls) == 4
    assert result["signedPackageInvocationVerified"] is True
    assert result["publicationAuthorized"] is False
    assert result["exclusiveWriterVerified"] is False
    manifest = tmp_path / "approved" / "manifest.json"
    assert hashlib.sha256(manifest.read_bytes()).hexdigest() == result["manifestSha256"]


def test_wrong_signed_invocation_leaves_no_approved_bundle(tmp_path: Path) -> None:
    client, archives = fixture(tmp_path)
    with pytest.raises(ValueError, match="invocation"):
        prepare(tmp_path, client, archives, SignedSubjects(wrong_attempt=True))
    assert not (tmp_path / "approved").exists()


def test_changed_archive_leaves_no_approved_bundle(tmp_path: Path) -> None:
    client, archives = fixture(tmp_path)
    (archives / "1000.zip").write_bytes(b"wrong")
    verifier = SignedSubjects()
    with pytest.raises(ValueError, match="archive SHA256"):
        prepare(tmp_path, client, archives, verifier)
    assert not verifier.calls
    assert not (tmp_path / "approved").exists()


def test_invalid_attempt_and_existing_output_fail_before_api(tmp_path: Path) -> None:
    client, archives = fixture(tmp_path)
    kwargs = {
        "needs": client.needs,
        "selected": SERVER,
        "repo_id": REPO_ID,
        "run_id": RUN,
        "run_attempt": 0,
        "source_sha": SOURCE,
        "tag": TAG,
        "archive_dir": archives,
        "output": tmp_path / "approved",
    }
    with pytest.raises(ValueError, match="positive run attempt"):
        owner.prepare_server_assets(client, SignedSubjects(), **kwargs)
    kwargs["run_attempt"] = 1
    (tmp_path / "approved").mkdir()
    with pytest.raises(ValueError, match="output must not exist"):
        owner.prepare_server_assets(client, SignedSubjects(), **kwargs)
    assert not client.calls


def test_signed_subject_digest_must_match_manifest(tmp_path: Path, monkeypatch) -> None:
    client, archives = fixture(tmp_path)
    original = owner._sign_staged

    def inconsistent(
        verifier: owner.AttestationVerifier,
        *,
        staged: Path,
        tag: str,
        source_sha: str,
        run_id: int,
        run_attempt: int,
    ) -> list[dict[str, object]]:
        signatures = original(
            verifier,
            staged=staged,
            tag=tag,
            source_sha=source_sha,
            run_id=run_id,
            run_attempt=run_attempt,
        )
        signatures[0]["sha256"] = "0" * 64
        return signatures

    monkeypatch.setattr(owner, "_sign_staged", inconsistent)
    with pytest.raises(ValueError, match="signed package digest"):
        prepare(tmp_path, client, archives, SignedSubjects())
    assert not (tmp_path / "approved").exists()


def test_cli_exact_source_and_run_context(tmp_path: Path, monkeypatch, capsys) -> None:
    import json
    import sys

    client, archives = fixture(tmp_path)
    args = [
        "prepare_owner_server_assets",
        "--archive-dir",
        str(archives),
        "--output",
        str(tmp_path / "approved"),
    ]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(owner, "GitHubArtifactClient", lambda: client)
    monkeypatch.setattr(owner, "GitHubAttestationCLI", SignedSubjects)
    for key, value in {
        "REPOSITORY_NAME": REPO,
        "REPOSITORY_ID": str(REPO_ID),
        "RUN_ID": str(RUN),
        "RUN_ATTEMPT": "1",
        "SOURCE_SHA": SOURCE,
        "SERVER_TAG": TAG,
        "SERVER_SELECTED": "true",
        "SCHEMAS_SELECTED": "false",
        "NPM_SELECTED": "false",
        "CONTAINER_SELECTED": "false",
        "REGISTRY_SELECTED": "false",
        "PRODUCER_NEEDS": json.dumps(client.needs),
    }.items():
        monkeypatch.setenv(key, value)
    assert owner.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["assetCount"] == 11 and len(report["producerArtifacts"]) == 4
    assert report["publicationAuthorized"] is False
    monkeypatch.setenv("REPOSITORY_NAME", "other/repository")
    assert owner.main() == 1
