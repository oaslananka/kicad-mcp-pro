"""Compose the signed producer and exact draft inspection without write access."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest

from scripts import check_npm_registry_receipt as registry
from scripts.check_signed_draft_producer_bundle import TarballStageRequest, verify_producer_bundle
from scripts.inspect_owner_server_bundle import BundlePins
from scripts.inspect_owner_tarball_bundle import inspect_tarball, stage_verified_tarball
from tests.unit.test_draft_release_owner import FakeOwnerClient
from tests.unit.test_inspect_owner_server_bundle import _ready_configuration
from tests.unit.test_signed_draft_reusable_producer_bundle import _npm_case, _schema_stage_case
from tests.unit.test_stage_draft_release_assets import FakeGitHub


@pytest.mark.parametrize("kind", ["npm", "schemas"])
@pytest.mark.parametrize(
    "fault",
    [None, "manifest", "job", "corrupt", "published", "registry_missing", "registry_mismatch"],
)
def test_read_only_tarball_owner_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, fault: str | None
) -> None:
    client, verifier, args = (_npm_case if kind == "npm" else _schema_stage_case)(tmp_path)
    family = kind
    package = b"verified npm tarball" if family == "npm" else b"verified sample tarball"
    name = "kicad-mcp-pro" if family == "npm" else "@oaslananka/kicad-protocol-schemas"
    reject_registry = False

    def fetch(version: str, *, tarball: bool, kind: str) -> bytes:
        assert family == kind and version == ("4.5.0" if kind == "npm" else "2.0.0")
        if reject_registry and fault == "registry_missing":
            raise ValueError("npm registry HTTP 404")
        if tarball:
            return b"different" if reject_registry and fault == "registry_mismatch" else package
        basename = name.rsplit("/", 1)[-1]
        return json.dumps(
            {
                "name": name,
                "version": version,
                "dist": {
                    "tarball": f"https://registry.npmjs.org/{name}/-/{basename}-{version}.tgz",
                    "integrity": "sha512-"
                    + base64.b64encode(hashlib.sha512(package).digest()).decode(),
                },
            }
        ).encode()

    monkeypatch.setattr(registry, "_fetch", fetch)
    output = tmp_path / "approved"
    pin = hashlib.sha256(args["downloaded_zip"].read_bytes()).hexdigest()
    args["tarball_stage"] = TarballStageRequest(output, pin, kind=kind)
    report = verify_producer_bundle(client, verifier, **args)
    files = {p.name: p.read_bytes() for p in (output / "assets").iterdir()}
    first = sorted(files)[0]
    remote = FakeGitHub(files, tag=args["tag"], existing=(first,))
    remote.commit_sha = args["source_commit"]
    if fault == "corrupt":
        remote.remote[first] = b"corrupted"
    remote.published = fault == "published"
    pins = BundlePins(
        args["tag"],
        args["source_commit"],
        args["run_id"],
        args["run_attempt"],
        args["artifact_id"],
        pin,
        "0" * 64 if fault == "manifest" else str(report["manifestSha256"]),
        args["downloaded_zip"],
        remote.id,
    )
    before = remote.remote.copy()
    reject_registry = True
    if fault:
        with pytest.raises(ValueError):
            inspect_tarball(
                client,
                remote,
                verifier,
                pins=pins,
                job_id=args["job_id"] + (1 if fault == "job" else 0),
            )
    else:
        result = inspect_tarball(client, remote, verifier, pins=pins, job_id=args["job_id"])
        assert result["uploadMissingOnly"] == sorted(set(files) - {first})
        assert result["mode"] == "read-only"
        assert result["registryReceiptVerified"] is True
        assert result["publicationAuthorized"] is False
    assert remote.remote == before
    assert not remote.upload_calls
    if fault in {"manifest", "job", "registry_missing", "registry_mismatch"}:
        assert remote.release_calls == 0


@pytest.mark.parametrize("kind", ["npm", "schemas"])
@pytest.mark.parametrize("fault", [None, "owner_stops", "published_first", "registry_drift"])
def test_owner_stages_exact_signed_tarball_and_resumes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, fault: str | None
) -> None:
    client, verifier, args = (_npm_case if kind == "npm" else _schema_stage_case)(tmp_path)
    package = b"verified npm tarball" if kind == "npm" else b"verified sample tarball"
    name = "kicad-mcp-pro" if kind == "npm" else "@oaslananka/kicad-protocol-schemas"
    basename = name.rsplit("/", 1)[-1]
    registry_drift = False

    def fetch(version: str, *, tarball: bool, kind: str) -> bytes:
        assert version == ("4.5.0" if kind == "npm" else "2.0.0")
        if tarball:
            return b"changed registry bytes" if registry_drift else package
        return json.dumps(
            {
                "name": name,
                "version": version,
                "dist": {
                    "tarball": f"https://registry.npmjs.org/{name}/-/{basename}-{version}.tgz",
                    "integrity": "sha512-"
                    + base64.b64encode(hashlib.sha512(package).digest()).decode(),
                },
            }
        ).encode()

    monkeypatch.setattr(registry, "_fetch", fetch)
    output = tmp_path / "approved"
    archive_pin = hashlib.sha256(args["downloaded_zip"].read_bytes()).hexdigest()
    args["tarball_stage"] = TarballStageRequest(output, archive_pin, kind=kind)
    report = verify_producer_bundle(client, verifier, **args)
    files = {p.name: p.read_bytes() for p in (output / "assets").iterdir()}
    context = FakeOwnerClient()
    context.run_data["head_sha"] = args["source_commit"]
    context.tag_sha = args["source_commit"]
    context.release_data["tag_name"] = args["tag"]

    class Writer(FakeGitHub):
        def workflow_run(self, repo: str, run_id: int) -> dict:
            return context.workflow_run(repo, run_id)

        def tag_ruleset(self, repo: str) -> dict:
            return context.tag_ruleset(repo)

        def upload_asset(self, repo: str, release_id: int, path: Path) -> None:
            super().upload_asset(repo, release_id, path)
            if fault == "owner_stops" and len(self.upload_calls) == 1:
                context.run_data["status"] = "completed"

    remote = Writer(files, tag=args["tag"])
    remote.commit_sha = args["source_commit"]
    pins = BundlePins(
        args["tag"],
        args["source_commit"],
        args["run_id"],
        args["run_attempt"],
        args["artifact_id"],
        archive_pin,
        str(report["manifestSha256"]),
        args["downloaded_zip"],
        remote.id,
    )
    if fault != "published_first":
        _ready_configuration(tmp_path, monkeypatch)
    registry_drift = fault == "registry_drift"

    def reconcile() -> dict:
        return stage_verified_tarball(
            client,
            remote,
            verifier,
            pins=pins,
            job_id=args["job_id"],
            owner_run_id=98765,
            owner_run_attempt=2,
        )

    if fault in {"published_first", "registry_drift"}:
        with pytest.raises(ValueError):
            reconcile()
        assert not remote.upload_calls
        if fault == "published_first":
            assert not remote.release_calls
        return
    if fault == "owner_stops":
        with pytest.raises(ValueError, match="active main owner"):
            reconcile()
        assert remote.upload_calls == [sorted(files)[0]]
        assert remote.remote == {sorted(files)[0]: files[sorted(files)[0]]}
        context.run_data["status"] = "in_progress"
    result = reconcile()
    assert remote.remote == files
    assert remote.upload_calls == sorted(files)
    assert result["registryReceiptVerified"] is True
    assert result["readyForFinalInventoryCheck"] is True
    assert result["publicationAuthorized"] is False
    assert result["exclusiveWriterVerified"] is False
    assert not remote.published
    assert reconcile()["readyForFinalInventoryCheck"] is True
    assert remote.upload_calls == sorted(files)
