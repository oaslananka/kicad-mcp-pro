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
from scripts.inspect_owner_tarball_bundle import inspect_tarball
from tests.unit.test_signed_draft_reusable_producer_bundle import _npm_case, _schema_stage_case
from tests.unit.test_stage_draft_release_assets import FakeGitHub


@pytest.mark.parametrize("kind", ["npm", "schemas"])
@pytest.mark.parametrize("fault", [None, "manifest", "job", "corrupt", "published"])
def test_read_only_tarball_owner_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, fault: str | None
) -> None:
    client, verifier, args = (_npm_case if kind == "npm" else _schema_stage_case)(tmp_path)
    package = b"verified npm tarball"

    def fetch(version: str, *, tarball: bool) -> bytes:
        assert kind == "npm" and version == "4.5.0"
        if tarball:
            return package
        return json.dumps(
            {
                "name": "kicad-mcp-pro",
                "version": version,
                "dist": {
                    "tarball": f"https://registry.npmjs.org/kicad-mcp-pro/-/kicad-mcp-pro-{version}.tgz",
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
        assert result["registryReceiptVerified"] is (kind == "npm")
        assert result["publicationAuthorized"] is False
    assert remote.remote == before
    assert not remote.upload_calls
    if fault in {"manifest", "job"}:
        assert remote.release_calls == 0
