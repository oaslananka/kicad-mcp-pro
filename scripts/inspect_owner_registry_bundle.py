"""Read-only acceptance of exact signed MCP discovery preparation and live readback."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import urllib3

from scripts.assemble_mcp_server_draft_assets import _VERSION
from scripts.check_draft_producer_archive import REPOSITORY
from scripts.check_draft_producer_job import JobGitHubCLI, verify_producer_job
from scripts.check_draft_release_inventory import _draft_release, digest
from scripts.check_mcp_registry_readback import (
    _canonical,
    _reject_constant,
    _release_version,
    _unique_object,
    fetch_release,
    verify_installation_contract,
)
from scripts.check_signed_draft_asset import (
    AttestationVerifier,
    GitHubAttestationCLI,
    verify_signed_asset,
)
from scripts.check_signed_draft_producer_bundle import ProducerClient
from scripts.extract_draft_producer_zip import verify_and_extract
from scripts.inspect_owner_server_bundle import BundlePins
from scripts.stage_draft_release_assets import DraftClient, GitHubCLI

_ROLE = "mcp-registry-draft-evidence"
_SERVER_MANIFEST = "server.json"
_NAMES = (_SERVER_MANIFEST, "registry-dry-run.json")


def _load(path: Path) -> dict[str, Any]:
    with path.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("registry evidence exceeds size limit")
    value = json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    if not isinstance(value, dict):
        raise ValueError("registry evidence must be an object")
    return value


def _check_preparation(root: Path, pins: BundlePins) -> dict[str, Any]:
    expected = "".join(f"{digest(root / name)}  {name}\n" for name in _NAMES)
    sums = root / "SHA256SUMS.txt"
    if sums.stat().st_size != len(expected) or sums.read_bytes() != expected.encode():
        raise ValueError("registry preparation checksum inventory mismatch")
    if digest(root / _SERVER_MANIFEST) != pins.manifest_sha256:
        raise ValueError("registry manifest differs from independent pin")
    manifest = _load(root / _SERVER_MANIFEST)
    if pins.tag != f"mcp-server-v{_release_version(manifest)}":
        raise ValueError("registry manifest version differs from exact tag")
    if _canonical(_load(root / "registry-dry-run.json")) != _canonical(
        {"dry_run": True, "target": "official", "manifest": manifest}
    ):
        raise ValueError("registry preparation payload is not the exact official dry run")
    return manifest


def inspect_registry(
    client: ProducerClient,
    draft: DraftClient,
    verifier: AttestationVerifier,
    *,
    pins: BundlePins,
    job_id: int,
) -> dict[str, Any]:
    """Check both signed JSON subjects, live discovery and draft identity; never write."""
    if (
        not _VERSION.fullmatch(pins.tag)
        or re.fullmatch(r"[0-9a-f]{64}", pins.manifest_sha256) is None
        or type(pins.release_id) is not int
        or pins.release_id <= 0
    ):
        raise ValueError("invalid registry inspection identity")
    job = verify_producer_job(
        client,
        repo=REPOSITORY,
        role=_ROLE,
        run_id=pins.run_id,
        run_attempt=pins.run_attempt,
        job_id=job_id,
        source_commit=pins.source_sha,
        producer_profile="reusable",
    )
    with TemporaryDirectory(prefix="kicad-owner-registry-") as temporary:
        root = Path(temporary) / "evidence"
        archive = verify_and_extract(
            client,
            repo=REPOSITORY,
            role=_ROLE,
            tag=pins.tag,
            run_id=pins.run_id,
            run_attempt=pins.run_attempt,
            artifact_id=pins.artifact_id,
            head_sha=pins.source_sha,
            downloaded_zip=pins.downloaded_zip,
            output=root,
            producer_profile="reusable",
        )
        if archive["archiveSha256"] != pins.archive_sha256:
            raise ValueError("registry preparation archive differs from independent pin")
        manifest = _check_preparation(root, pins)
        signed = [
            verify_signed_asset(
                verifier,
                package=root / name,
                tag=pins.tag,
                source_commit=pins.source_sha,
                kind="registry",
                producer_run_id=pins.run_id,
                producer_run_attempt=pins.run_attempt,
                signer_profile="reusable",
            )
            for name in _NAMES
        ]
        if _check_preparation(root, pins) != manifest or any(
            item["sha256"] != digest(root / str(item["package"])) for item in signed
        ):
            raise ValueError("registry preparation changed during signature verification")
        readback = verify_installation_contract(manifest, fetch_release(manifest["version"]))
    release = _draft_release(
        draft.release(REPOSITORY, pins.release_id),
        REPOSITORY,
        pins.tag,
        pins.source_sha,
        draft.tag_commit(REPOSITORY, pins.tag),
    )
    if release["id"] != pins.release_id:
        raise ValueError("registry inspection release ID mismatch")
    return {
        **readback,
        "mode": "read-only",
        "tag": pins.tag,
        "sourceCommit": pins.source_sha,
        "releaseId": pins.release_id,
        "producerJobMetadataVerified": job["approvedJobCompleted"],
        "artifactArchiveDigestVerified": archive["artifactArchiveDigestVerified"],
        "archiveSha256": pins.archive_sha256,
        "manifestSha256": pins.manifest_sha256,
        "signedPreparation": signed,
        "registryPreparationVerified": True,
        "artifactRegistriesVerified": False,
        "exclusiveWriterVerified": False,
        "publicationAuthorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("tag", "source-sha", "archive-sha256", "manifest-sha256"):
        parser.add_argument(f"--{key}", required=True)
    for key in ("run-id", "run-attempt", "artifact-id", "release-id", "job-id"):
        parser.add_argument(f"--{key}", required=True, type=int)
    parser.add_argument("--downloaded-zip", required=True, type=Path)
    args = vars(parser.parse_args())
    job_id = args.pop("job_id")
    try:
        report = inspect_registry(
            JobGitHubCLI(),
            GitHubCLI(),
            GitHubAttestationCLI(),
            pins=BundlePins(**args),
            job_id=job_id,
        )
    except (OSError, ValueError, RecursionError, urllib3.exceptions.HTTPError) as exc:
        print(f"Owner registry inspection denied: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
