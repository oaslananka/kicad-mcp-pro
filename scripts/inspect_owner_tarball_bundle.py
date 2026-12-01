"""Read-only draft inspection using exact signed reusable tarball evidence."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from scripts.check_draft_producer_archive import REPOSITORY
from scripts.check_draft_producer_job import JobGitHubCLI
from scripts.check_npm_registry_receipt import read_npm_receipt
from scripts.check_signed_draft_asset import (
    _NPM_VERSION,
    _SCHEMA_VERSION,
    AttestationVerifier,
    GitHubAttestationCLI,
)
from scripts.check_signed_draft_producer_bundle import (
    ProducerClient,
    TarballStageRequest,
    verify_producer_bundle,
)
from scripts.inspect_owner_server_bundle import BundlePins, OwnerDraftClient, owner_recheck
from scripts.stage_draft_release_assets import DraftClient, GitHubCLI, stage


def _verify_schema_registry(tag: str, report: dict[str, object]) -> None:
    match = _SCHEMA_VERSION.fullmatch(tag)
    packages = report.get("signedPackages")
    if match is None or not isinstance(packages, list) or len(packages) != 1:
        raise ValueError("missing verified schema tarball identity")
    version = match.group(1)
    signed = packages[0]
    if (
        not isinstance(signed, dict)
        or signed.get("package") != f"oaslananka-kicad-protocol-schemas-{version}.tgz"
        or not isinstance(signed.get("sha256"), str)
    ):
        raise ValueError("invalid verified schema tarball identity")
    read_npm_receipt(version, signed["sha256"], kind="schemas")


def _consume_tarball(
    client: ProducerClient,
    draft: DraftClient,
    verifier: AttestationVerifier,
    *,
    pins: BundlePins,
    job_id: int,
    recheck_owner: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Rebuild the pinned family before reconciling exact draft bytes."""
    if _NPM_VERSION.fullmatch(pins.tag):
        kind, role = "npm", "npm-draft-release-evidence"
    elif _SCHEMA_VERSION.fullmatch(pins.tag):
        kind, role = "schemas", "protocol-schemas-release-evidence"
    else:
        raise ValueError("unsupported tarball inspection family")
    if (
        re.fullmatch(r"[0-9a-f]{64}", pins.manifest_sha256) is None
        or type(pins.release_id) is not int
        or pins.release_id <= 0
    ):
        raise ValueError("invalid independently pinned manifest or release ID")
    with TemporaryDirectory(prefix="kicad-owner-tarball-") as temporary:
        bundle = Path(temporary) / "bundle"
        report = verify_producer_bundle(
            client,
            verifier,
            repo=REPOSITORY,
            role=role,
            tag=pins.tag,
            source_commit=pins.source_sha,
            run_id=pins.run_id,
            run_attempt=pins.run_attempt,
            job_id=job_id,
            artifact_id=pins.artifact_id,
            downloaded_zip=pins.downloaded_zip,
            producer_profile="reusable",
            tarball_stage=TarballStageRequest(bundle, pins.archive_sha256, kind=kind),
        )
        if report.get("manifestSha256") != pins.manifest_sha256:
            raise ValueError("regenerated inventory differs from independent manifest pin")
        if kind == "schemas":
            _verify_schema_registry(pins.tag, report)
            report["registryReceiptVerified"] = True
        plan = stage(
            draft,
            repo=REPOSITORY,
            release_id=pins.release_id,
            tag=pins.tag,
            source_commit=pins.source_sha,
            approved_dir=bundle / "assets",
            manifest_path=bundle / "manifest.json",
            manifest_sha256=pins.manifest_sha256,
            execute_uploads=recheck_owner is not None,
            recheck_owner=recheck_owner,
        )
    return {**report, **plan, "exclusiveWriterVerified": False, "publicationAuthorized": False}


def inspect_tarball(
    client: ProducerClient,
    draft: DraftClient,
    verifier: AttestationVerifier,
    *,
    pins: BundlePins,
    job_id: int,
) -> dict[str, Any]:
    """Public inspection remains read-only."""
    return _consume_tarball(client, draft, verifier, pins=pins, job_id=job_id)


def stage_verified_tarball(
    client: ProducerClient,
    draft: OwnerDraftClient,
    verifier: AttestationVerifier,
    *,
    pins: BundlePins,
    job_id: int,
    owner_run_id: int,
    owner_run_attempt: int,
) -> dict[str, Any]:
    """Internal owner staging; caller must independently establish exclusive ownership.

    No CLI or production workflow exposes this path before the complete cutover.
    """
    check_owner = owner_recheck(draft, pins, owner_run_id, owner_run_attempt)
    check_owner()
    result = _consume_tarball(
        client, draft, verifier, pins=pins, job_id=job_id, recheck_owner=check_owner
    )
    check_owner()
    return result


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
        report = inspect_tarball(
            JobGitHubCLI(),
            GitHubCLI(),
            GitHubAttestationCLI(),
            pins=BundlePins(**args),
            job_id=job_id,
        )
    except (OSError, ValueError) as exc:
        print(f"Owner tarball inspection denied: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
