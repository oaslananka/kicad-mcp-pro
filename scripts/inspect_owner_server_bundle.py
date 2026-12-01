"""Read-only owner inspection of a completed, pinned server preparation bundle.

The archive and manifest pins must come independently from the reviewed
preparation run. Reverify package signatures and plan the exact draft
inventory. The public CLI never grants upload or publication authority.
The dormant staging integration is for future exclusive-owner orchestration only.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from scripts.assemble_mcp_server_draft_assets import _VERSION, _expected
from scripts.check_draft_producer_archive import (
    REPOSITORY,
    GitHubArtifactClient,
    ReadOnlyArtifactClient,
    _verify_artifact,
    _verify_run,
)
from scripts.check_draft_release_owner import OwnerClient, verify_owner
from scripts.check_release_family_inventory import verify_family
from scripts.check_signed_draft_asset import AttestationVerifier, GitHubAttestationCLI
from scripts.extract_draft_producer_zip import _archive_digest, _members
from scripts.plan_draft_release_retry import _approved_manifest
from scripts.prepare_owner_server_assets import _sign_staged
from scripts.runtime_path_safety import REPO_ROOT, approved_runtime_path
from scripts.stage_draft_release_assets import DraftClient, GitHubCLI, stage

_DIGEST = re.compile(r"[0-9a-f]{64}")
_SHA = re.compile(r"[0-9a-f]{40}")
_ROLE = "owner-server-preparation"
_MANIFEST_NAME = "manifest.json"


def _bundle_members(tag: str) -> set[str]:
    match = _VERSION.fullmatch(tag)
    if match is None:
        raise ValueError("invalid server release tag")
    names = _expected(match.group(1))
    assets = (
        names["python_dist"]
        | names["mcpb"]
        | names["pcm"]
        | {
            "kicad-mcp-pro-python-SHA256SUMS.txt",
            "kicad-mcp-pro-python-sbom.cdx.json",
            "kicad-mcp-pro-python-release-evidence.json",
        }
    )
    return {_MANIFEST_NAME, "preparation-report.json", *(f"assets/{name}" for name in assets)}


def _extract_bundle(source: Path, root: Path, *, tag: str, archive_sha256: str) -> None:
    if source.is_symlink():
        raise ValueError("bundle archive must not be a symlink")
    source = approved_runtime_path(source)
    if _archive_digest(source) != archive_sha256:
        raise ValueError("bundle archive SHA256 mismatch")
    (root / "assets").mkdir()
    try:
        with zipfile.ZipFile(source) as archive:
            for member in _members(archive, _bundle_members(tag), allow_asset_paths=True):
                with archive.open(member) as inp, (root / member.filename).open("xb") as out:
                    shutil.copyfileobj(inp, out, length=1024 * 1024)
                if (root / member.filename).stat().st_size != member.file_size:
                    raise ValueError("incomplete bundle member")
    except (zipfile.BadZipFile, RuntimeError) as exc:
        raise ValueError("invalid preparation ZIP") from exc
    if _archive_digest(source) != archive_sha256:
        raise ValueError("bundle archive changed during extraction")


def _check_signatures(
    verifier: AttestationVerifier,
    root: Path,
    *,
    tag: str,
    source_sha: str,
    run_id: int,
    run_attempt: int,
    manifest_sha256: str,
) -> list[dict[str, object]]:
    manifest = root / _MANIFEST_NAME
    family = verify_family(manifest, manifest_sha256, tag, source_sha)
    if family["family"] != "mcp-server":
        raise ValueError("unapproved server inventory family")
    approved = _approved_manifest(manifest, manifest_sha256, root / "assets", tag, source_sha)
    signed = _sign_staged(
        verifier,
        staged=root,
        tag=tag,
        source_sha=source_sha,
        run_id=run_id,
        run_attempt=run_attempt,
    )
    # The preparation report is not an authority. Reverify actual subjects
    # and every staged byte against the separately supplied manifest pin.
    pinned = {item["name"]: item["sha256"] for item in approved["assets"]}
    if any(pinned.get(item["package"]) != item["sha256"] for item in signed):
        raise ValueError("signed package differs from pinned manifest")
    _approved_manifest(manifest, manifest_sha256, root / "assets", tag, source_sha)
    return signed


@dataclass(frozen=True)
class BundlePins:
    tag: str
    source_sha: str
    run_id: int
    run_attempt: int
    artifact_id: int
    archive_sha256: str
    manifest_sha256: str
    downloaded_zip: Path
    release_id: int


class OwnerDraftClient(OwnerClient, DraftClient, Protocol):
    """Owner identity and exact draft reconciliation API."""


def _consume_bundle(
    client: ReadOnlyArtifactClient,
    draft: DraftClient,
    verifier: AttestationVerifier,
    *,
    tag: str,
    source_sha: str,
    run_id: int,
    run_attempt: int,
    artifact_id: int,
    archive_sha256: str,
    manifest_sha256: str,
    downloaded_zip: Path,
    release_id: int,
    recheck_owner: Callable[[], None] | None = None,
) -> dict[str, Any]:
    if (
        not _VERSION.fullmatch(tag)
        or not _SHA.fullmatch(source_sha)
        or not _DIGEST.fullmatch(archive_sha256)
        or not _DIGEST.fullmatch(manifest_sha256)
        or any(type(n) is not int or n <= 0 for n in (run_id, run_attempt, artifact_id, release_id))
    ):
        raise ValueError("invalid owner inspection identity or pins")
    run = client.workflow_run(REPOSITORY, run_id)
    # The bundle is emitted by the final job of the existing reusable
    # preflight caller, not by a new independently trusted workflow.
    repo_id = _verify_run(
        run,
        repo=REPOSITORY,
        run_id=run_id,
        attempt=run_attempt,
        head_sha=source_sha,
        role="python-dist",
        producer_profile="reusable",
    )
    record = client.artifact(REPOSITORY, artifact_id)
    expected = _verify_artifact(
        record,
        repo=REPOSITORY,
        repo_id=repo_id,
        run_id=run_id,
        head_sha=source_sha,
        artifact_id=artifact_id,
        role=_ROLE,
    )
    if expected != archive_sha256:
        raise ValueError("bundle artifact digest differs from independent pin")
    with tempfile.TemporaryDirectory(prefix="kicad-owner-inspection-") as temporary:
        root = Path(temporary)
        _extract_bundle(downloaded_zip, root, tag=tag, archive_sha256=archive_sha256)
        signed = _check_signatures(
            verifier,
            root,
            tag=tag,
            source_sha=source_sha,
            run_id=run_id,
            run_attempt=run_attempt,
            manifest_sha256=manifest_sha256,
        )
        if client.artifact(REPOSITORY, artifact_id) != record:
            raise ValueError("bundle artifact metadata changed during inspection")
        if client.workflow_run(REPOSITORY, run_id) != run:
            raise ValueError("preparation run changed during inspection")
        plan = stage(
            draft,
            repo=REPOSITORY,
            release_id=release_id,
            tag=tag,
            source_commit=source_sha,
            approved_dir=root / "assets",
            manifest_path=root / _MANIFEST_NAME,
            manifest_sha256=manifest_sha256,
            execute_uploads=recheck_owner is not None,
            recheck_owner=recheck_owner,
        )
    return {
        **plan,
        "preparationRunId": run_id,
        "preparationRunAttempt": run_attempt,
        "bundleArtifactId": artifact_id,
        "bundleArchiveSha256": archive_sha256,
        "manifestSha256": manifest_sha256,
        "signedPackages": signed,
        "signedPackageInvocationVerified": True,
        "producerJobIdentityVerified": False,
        "registriesVerified": False,
        "exclusiveWriterVerified": False,
        "publicationAuthorized": False,
    }


def inspect_bundle(
    client: ReadOnlyArtifactClient,
    draft: DraftClient,
    verifier: AttestationVerifier,
    *,
    tag: str,
    source_sha: str,
    run_id: int,
    run_attempt: int,
    artifact_id: int,
    archive_sha256: str,
    manifest_sha256: str,
    downloaded_zip: Path,
    release_id: int,
) -> dict[str, Any]:
    """Always read-only, including the public CLI."""
    return _consume_bundle(
        client,
        draft,
        verifier,
        tag=tag,
        source_sha=source_sha,
        run_id=run_id,
        run_attempt=run_attempt,
        artifact_id=artifact_id,
        archive_sha256=archive_sha256,
        manifest_sha256=manifest_sha256,
        downloaded_zip=downloaded_zip,
        release_id=release_id,
    )


def owner_recheck(
    draft: OwnerDraftClient, pins: BundlePins, owner_run_id: int, owner_run_attempt: int
) -> Callable[[], None]:
    """Construct a live identity/cutover guard, not an exclusive writer lock."""
    # Lazy import keeps the read-only CLI standard-library-only.
    from scripts.check_release_draft_cutover import require_draft_first

    def check_owner() -> None:
        require_draft_first(REPO_ROOT)
        verify_owner(
            draft,
            repo=REPOSITORY,
            release_id=pins.release_id,
            tag=pins.tag,
            source_commit=pins.source_sha,
            owner_run_id=owner_run_id,
            owner_run_attempt=owner_run_attempt,
            owner_head_sha=pins.source_sha,
        )

    return check_owner


def stage_verified_bundle(
    client: ReadOnlyArtifactClient,
    draft: OwnerDraftClient,
    verifier: AttestationVerifier,
    *,
    pins: BundlePins,
    owner_run_id: int,
    owner_run_attempt: int,
) -> dict[str, Any]:
    """Future owner-only staging integration; deliberately no CLI/workflow writer.

    The caller must independently establish live exclusive writer ownership.
    The positive static cutover gate and active-run checks cannot prove it.
    This is exercised with injected clients, not exposed to production yet.
    """
    check_owner = owner_recheck(draft, pins, owner_run_id, owner_run_attempt)
    check_owner()
    result = _consume_bundle(
        client,
        draft,
        verifier,
        tag=pins.tag,
        source_sha=pins.source_sha,
        run_id=pins.run_id,
        run_attempt=pins.run_attempt,
        artifact_id=pins.artifact_id,
        archive_sha256=pins.archive_sha256,
        manifest_sha256=pins.manifest_sha256,
        downloaded_zip=pins.downloaded_zip,
        release_id=pins.release_id,
        recheck_owner=check_owner,
    )
    check_owner()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--source-sha", required=True)
    for key in ("run-id", "run-attempt", "artifact-id", "release-id"):
        parser.add_argument(f"--{key}", required=True, type=int)
    for key in ("archive-sha256", "manifest-sha256"):
        parser.add_argument(f"--{key}", required=True)
    parser.add_argument("--downloaded-zip", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = inspect_bundle(
            GitHubArtifactClient(), GitHubCLI(), GitHubAttestationCLI(), **vars(args)
        )
    except (OSError, ValueError) as exc:
        print(f"Owner inspection denied: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
