"""Offline exact registry producer-to-owner discovery readback composition."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from scripts import inspect_owner_registry_bundle as module
from scripts.check_draft_producer_job import _REUSABLE_JOB_NAMES
from scripts.inspect_owner_server_bundle import BundlePins
from tests.unit.test_extract_draft_producer_zip import _zip
from tests.unit.test_signed_draft_reusable_producer_bundle import _fixture
from tests.unit.test_stage_draft_release_assets import FakeGitHub


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "pin",
        "archive",
        "job",
        "signature",
        "checksum",
        "payload",
        "duplicate",
        "registry",
        "published",
    ],
)
def test_registry_owner_inspection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str | None
) -> None:
    client, verifier, args = _fixture(tmp_path, "mcpb-release-evidence")
    role = "mcp-registry-draft-evidence"
    manifest = json.loads((Path(__file__).resolve().parents[2] / "server.json").read_bytes())
    version = manifest["version"]
    tag = f"mcp-server-v{version}"
    raw = json.dumps(manifest).encode()
    if fault == "duplicate":
        raw = b'{"name":"other",' + raw[1:]
    payload = json.dumps(
        {"dry_run": fault != "payload", "target": "official", "manifest": manifest}
    ).encode()
    files = {"server.json": raw, "registry-dry-run.json": payload}
    checksums = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in files.items()
    )
    if fault == "checksum":
        checksums = "0" * 64 + checksums[64:]
    files["SHA256SUMS.txt"] = checksums.encode()
    archive = _zip(list(files.items()))
    args["downloaded_zip"].write_bytes(archive)
    pin = hashlib.sha256(archive).hexdigest()
    client.art.update(name=role, digest="sha256:" + pin, size_in_bytes=len(archive))
    display, job, attest, store = _REUSABLE_JOB_NAMES[role]
    client.jobs["jobs"][0].update(
        workflow_name=display,
        name=job,
        steps=[
            {"name": name, "number": i, "status": "completed", "conclusion": "success"}
            for i, name in enumerate((attest, store), 1)
        ],
    )
    if fault == "signature":
        verifier.tamper = "wrong_run"
    remote = FakeGitHub({}, tag=tag)
    remote.commit_sha = args["source_commit"]
    remote.published = fault == "published"
    calls = []

    def fetch(v: str) -> dict:
        assert v == version
        calls.append(v)
        return {
            "server": manifest,
            "_meta": {
                "io.modelcontextprotocol.registry/official": {
                    "status": "deleted" if fault == "registry" else "active"
                }
            },
        }

    monkeypatch.setattr(module, "fetch_release", fetch)
    pins = BundlePins(
        tag,
        args["source_commit"],
        args["run_id"],
        args["run_attempt"],
        args["artifact_id"],
        "0" * 64 if fault == "archive" else pin,
        "0" * 64 if fault == "pin" else hashlib.sha256(raw).hexdigest(),
        args["downloaded_zip"],
        remote.id,
    )
    if fault:
        with pytest.raises(ValueError):
            module.inspect_registry(
                client,
                remote,
                verifier,
                pins=pins,
                job_id=args["job_id"] + (1 if fault == "job" else 0),
            )
    else:
        result = module.inspect_registry(client, remote, verifier, pins=pins, job_id=args["job_id"])
        assert result["packageReadbackVerified"] is True
        assert result["packageCount"] == 3
        assert result["publicationAuthorized"] is False
        assert result["exclusiveWriterVerified"] is False
        assert {str(c["path"]) for c in verifier.calls} == {"server.json", "registry-dry-run.json"}
    assert not remote.upload_calls
    if fault not in {None, "registry", "published"}:
        assert not calls
        assert remote.release_calls == 0
