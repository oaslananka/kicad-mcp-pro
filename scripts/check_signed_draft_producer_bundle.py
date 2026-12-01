"""Read-only, exact-run acceptance of a completed draft producer's signed package.

This combines *separate* job, archive, extraction and cryptographic signature
checks under one caller-supplied run identity. It does not verify an exclusive
publisher, the exact artifact-producing job, or authorize any Release writes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from scripts.assemble_mcp_server_draft_assets import _VERSION, _expected
from scripts.check_draft_producer_archive import REPOSITORY
from scripts.check_draft_producer_job import JobGitHubCLI, verify_producer_job
from scripts.check_draft_release_inventory import digest, manifest_for
from scripts.check_release_family_inventory import verify_family
from scripts.check_signed_draft_asset import (
    _NPM_VERSION,
    _SCHEMA_VERSION,
    AttestationVerifier,
    GitHubAttestationCLI,
    SbomAttestationVerifier,
    verify_reusable_tarball_sbom,
    verify_signed_asset,
)
from scripts.extract_draft_producer_zip import _archive_digest, verify_and_extract
from scripts.runtime_path_safety import approved_runtime_path


class ProducerClient(Protocol):
    def workflow_run(self, repo: str, run_id: int) -> dict[str, Any]: ...

    def workflow_jobs(self, repo: str, run_id: int, attempt: int) -> dict[str, Any]: ...

    def artifact(self, repo: str, artifact_id: int) -> dict[str, Any]: ...


_PACKAGE_ROLES = {
    "python-dist": ("python_dist", "python"),
    "mcpb-release-evidence": ("mcpb", "mcpb"),
    "kicad-pcm-release-evidence": ("pcm", "pcm"),
}

_REUSABLE_PACKAGE_ROLES = {
    **_PACKAGE_ROLES,
    "protocol-schemas-release-evidence": ("schemas", "schemas"),
    "npm-draft-release-evidence": ("npm", "npm"),
}


def _signable_packages(*, role: str, tag: str, profile: str) -> tuple[str, list[str]]:
    """Select one exact namespace: a legacy published or reusable prepared artifact."""
    if profile == "legacy":
        roles = _PACKAGE_ROLES
    elif profile == "reusable":
        roles = _REUSABLE_PACKAGE_ROLES
    else:
        raise ValueError("unapproved signed producer profile")
    if role not in roles:
        raise ValueError("unapproved repository or signed-package role")
    group, kind = roles[role]
    if kind == "schemas":
        match = _SCHEMA_VERSION.fullmatch(tag)
        if match is None:
            raise ValueError("invalid protocol-schemas release tag")
        return kind, [f"oaslananka-kicad-protocol-schemas-{match.group(1)}.tgz"]
    if kind == "npm":
        match = _NPM_VERSION.fullmatch(tag)
        if match is None:
            raise ValueError("invalid mcp-npm release tag")
        return kind, [f"kicad-mcp-pro-{match.group(1)}.tgz"]
    match = _VERSION.fullmatch(tag)
    if match is None:
        raise ValueError("invalid mcp-server release tag")
    packages = sorted(
        n
        for n in _expected(match.group(1))[group]
        if n.endswith((".whl", ".tar.gz", ".mcpb", ".zip"))
    )
    if not packages:
        raise ValueError("producer does not provide signable release packages")
    return kind, packages


@dataclass(frozen=True, slots=True)
class SchemaStageRequest:
    """Paired local destination and independent archive pin."""

    output: Path | None
    archive_sha256: str | None


def _schema_stage_destination(
    *, role: str, profile: str, output: Path | None, pin: str | None, archive: Path
) -> Path:
    if (
        role != "protocol-schemas-release-evidence"
        or profile != "reusable"
        or output is None
        or not isinstance(pin, str)
        or re.fullmatch(r"[0-9a-f]{64}", pin) is None
    ):
        raise ValueError("schema staging requires reusable schemas and independent archive pin")
    output = output.expanduser()
    if output.exists() or output.is_symlink():
        raise ValueError("schema bundle output must not exist")
    parent = approved_runtime_path(output.parent)
    if not parent.is_dir():
        raise ValueError("schema bundle output parent must exist")
    if archive.is_symlink() or _archive_digest(approved_runtime_path(archive)) != pin:
        raise ValueError("schema archive differs from independent pin")
    return parent / output.name


def _stage_schema_bundle(
    *,
    extracted: Path,
    destination: Path,
    initial: dict[str, Any],
    signature: dict[str, object],
    tag: str,
    source_commit: str,
) -> dict[str, object]:
    if manifest_for(extracted, tag, source_commit) != initial:
        raise ValueError("schema producer inventory changed during verification")
    rename = {
        "SHA256SUMS.txt": "protocol-schemas-SHA256SUMS.txt",
        "sbom.cdx.json": "protocol-schemas-sbom.cdx.json",
    }
    bundle = extracted.parent / "bundle"
    bundle.mkdir()
    assets = bundle / "assets"
    os.rename(extracted, assets)
    for source, target in rename.items():
        (assets / source).rename(assets / target)
    expected = {item["name"]: item for item in initial["assets"]}
    expected = {
        rename.get(name, name): {**item, "name": rename.get(name, name)}
        for name, item in expected.items()
    }
    inventory = manifest_for(assets, tag, source_commit)
    if {item["name"]: item for item in inventory["assets"]} != expected:
        raise ValueError("schema bundle bytes differ from verified producer inventory")
    package = signature["package"]
    if not isinstance(package, str) or expected[package]["sha256"] != signature["sha256"]:
        raise ValueError("schema package differs from verified signature")
    manifest = bundle / "manifest.json"
    manifest.write_text(json.dumps(inventory, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    pin = digest(manifest)
    family = verify_family(manifest, pin, tag, source_commit)
    if destination.exists() or destination.is_symlink():
        raise ValueError("schema bundle output must not exist")
    os.rename(bundle, destination)
    return {
        "manifestSha256": pin,
        "assetCount": len(family["assetNames"]),
        "familyAssetNamesVerified": True,
        "schemaSbomAttestationVerified": True,
        "draftAssetsVerified": False,
    }


def _verify_package_signatures(
    verifier: AttestationVerifier,
    *,
    extracted: Path,
    expected_packages: list[str],
    tag: str,
    source_commit: str,
    kind: str,
    run_id: int,
    run_attempt: int,
    producer_profile: str,
) -> list[dict[str, object]]:
    """Verify each package and retain only its exact invocation-bound receipt."""
    signatures: list[dict[str, object]] = []
    for package in expected_packages:
        signed = verify_signed_asset(
            verifier,
            package=extracted / package,
            tag=tag,
            source_commit=source_commit,
            kind=kind,
            source_ref="refs/heads/main",
            producer_run_id=run_id,
            producer_run_attempt=run_attempt,
            signer_profile=producer_profile,
        )
        if (
            signed.get("signerProfile") != producer_profile
            or signed.get("signedAttestationVerified") is not True
            or signed.get("producerRunInvocationVerified") is not True
            or signed.get("publicationAuthorized") is not False
        ):
            raise ValueError("signed package was not bound to exact producer invocation")
        if kind == "npm":
            if not isinstance(verifier, SbomAttestationVerifier):
                raise ValueError("npm SBOM attestation verifier required")
            verify_reusable_tarball_sbom(
                verifier,
                package=extracted / package,
                sbom=extracted / "mcp-npm-sbom.cdx.json",
                tag=tag,
                source_commit=source_commit,
                run_id=run_id,
                run_attempt=run_attempt,
                package_sha256=str(signed["sha256"]),
                kind=kind,
            )
        signatures.append(
            {
                "package": package,
                "sha256": signed["sha256"],
                "signerWorkflow": signed["signerWorkflow"],
                "signedRunInvocationVerified": True,
                **({"sbomAttestationVerified": True} if kind == "npm" else {}),
            }
        )
    return signatures


def verify_producer_bundle(
    client: ProducerClient,
    verifier: AttestationVerifier,
    *,
    repo: str,
    role: str,
    tag: str,
    source_commit: str,
    run_id: int,
    run_attempt: int,
    job_id: int,
    artifact_id: int,
    downloaded_zip: Path,
    producer_profile: str = "legacy",
    schema_stage: SchemaStageRequest | None = None,
) -> dict[str, object]:
    """Verify every signed package against one immutable caller-run identity."""
    if repo != REPOSITORY:
        raise ValueError("unapproved repository or signed-package role")
    kind, expected_packages = _signable_packages(role=role, tag=tag, profile=producer_profile)
    archive_sha256 = schema_stage.archive_sha256 if schema_stage is not None else None
    destination = None
    if schema_stage is not None:
        destination = _schema_stage_destination(
            role=role,
            profile=producer_profile,
            output=schema_stage.output,
            pin=archive_sha256,
            archive=downloaded_zip,
        )
    staged: dict[str, object] = {}

    # The same caller-owned run identity is passed unchanged to each gate.
    job = verify_producer_job(
        client,
        repo=repo,
        role=role,
        run_id=run_id,
        run_attempt=run_attempt,
        job_id=job_id,
        source_commit=source_commit,
        producer_profile=producer_profile,
    )
    if job.get("producerProfile") != producer_profile:
        raise ValueError("inconsistent producer job trust profile")
    with tempfile.TemporaryDirectory(
        prefix="kicad-producer-bundle-1179-", dir=destination.parent if destination else None
    ) as temporary:
        extracted = Path(temporary) / "verified"
        archive = verify_and_extract(
            client,
            repo=repo,
            role=role,
            tag=tag,
            run_id=run_id,
            run_attempt=run_attempt,
            artifact_id=artifact_id,
            head_sha=source_commit,
            downloaded_zip=downloaded_zip,
            output=extracted,
            producer_profile=producer_profile,
        )
        if archive.get("producerProfile") != producer_profile:
            raise ValueError("inconsistent producer archive trust profile")
        initial = None
        if destination is not None:
            if archive["archiveSha256"] != archive_sha256:
                raise ValueError("verified schema archive differs from independent pin")
            initial = manifest_for(extracted, tag, source_commit)
        signatures = _verify_package_signatures(
            verifier,
            extracted=extracted,
            expected_packages=expected_packages,
            tag=tag,
            source_commit=source_commit,
            kind=kind,
            run_id=run_id,
            run_attempt=run_attempt,
            producer_profile=producer_profile,
        )
        if destination is not None and initial is not None:
            if not isinstance(verifier, SbomAttestationVerifier):
                raise ValueError("schema SBOM attestation verifier required")
            verify_reusable_tarball_sbom(
                verifier,
                package=extracted / expected_packages[0],
                sbom=extracted / "sbom.cdx.json",
                tag=tag,
                source_commit=source_commit,
                run_id=run_id,
                run_attempt=run_attempt,
                package_sha256=str(signatures[0]["sha256"]),
            )
            staged = _stage_schema_bundle(
                extracted=extracted,
                destination=destination,
                initial=initial,
                signature=signatures[0],
                tag=tag,
                source_commit=source_commit,
            )
    return {
        **staged,
        "repository": repo,
        "role": role,
        "producerProfile": producer_profile,
        "tag": tag,
        "sourceCommit": source_commit,
        "runId": run_id,
        "runAttempt": run_attempt,
        "jobId": job_id,
        "artifactId": artifact_id,
        "archiveSha256": archive["archiveSha256"],
        "producerJobMetadataVerified": job["approvedJobCompleted"],
        "artifactArchiveDigestVerified": archive["artifactArchiveDigestVerified"],
        "zipMemberSafetyVerified": archive["zipMemberSafetyVerified"],
        "signedPackages": signatures,
        "signedRunInvocationVerified": True,
        "artifactProducedByThisJobVerified": False,
        "registryReceiptVerified": False,
        "exclusiveWriterVerified": False,
        "publicationAuthorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--role", choices=sorted(_REUSABLE_PACKAGE_ROLES), required=True)
    parser.add_argument(
        "--producer-profile",
        choices=("legacy", "reusable"),
        default="legacy",
    )
    parser.add_argument("--tag", required=True)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--run-attempt", type=int, required=True)
    parser.add_argument("--job-id", type=int, required=True)
    parser.add_argument("--artifact-id", type=int, required=True)
    parser.add_argument("--downloaded-zip", type=Path, required=True)
    parser.add_argument("--schema-output", type=Path)
    parser.add_argument("--archive-sha256")
    args = parser.parse_args()
    try:
        report = verify_producer_bundle(
            JobGitHubCLI(),
            GitHubAttestationCLI(),
            repo=args.repo,
            role=args.role,
            tag=args.tag,
            source_commit=args.source_commit,
            run_id=args.run_id,
            run_attempt=args.run_attempt,
            job_id=args.job_id,
            artifact_id=args.artifact_id,
            downloaded_zip=args.downloaded_zip,
            producer_profile=args.producer_profile,
            schema_stage=SchemaStageRequest(args.schema_output, args.archive_sha256)
            if args.schema_output is not None or args.archive_sha256 is not None
            else None,
        )
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"signed producer bundle: FAIL: {exc}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
