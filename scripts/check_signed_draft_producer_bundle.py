"""Read-only, exact-run acceptance of a completed draft producer's signed package.

This combines *separate* job, archive, extraction and cryptographic signature
checks under one caller-supplied run identity. It does not verify an exclusive
publisher, the exact artifact-producing job, or authorize any Release writes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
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
class TarballStageRequest:
    """Paired local destination and independent archive pin."""

    output: Path | None
    archive_sha256: str | None
    kind: str = "schemas"


def _tarball_stage_destination(
    *, role: str, profile: str, request: TarballStageRequest, archive: Path
) -> Path:
    output, pin = request.output, request.archive_sha256
    if (
        {"schemas": "protocol-schemas-release-evidence", "npm": "npm-draft-release-evidence"}.get(
            request.kind
        )
        != role
        or profile != "reusable"
        or output is None
        or not isinstance(pin, str)
        or re.fullmatch(r"[0-9a-f]{64}", pin) is None
    ):
        raise ValueError(
            "tarball staging requires matching reusable family and independent archive pin"
        )
    output = output.expanduser()
    if output.exists() or output.is_symlink():
        raise ValueError("tarball bundle output must not exist")
    parent = approved_runtime_path(output.parent)
    if not parent.is_dir():
        raise ValueError("tarball bundle output parent must exist")
    if archive.is_symlink() or _archive_digest(approved_runtime_path(archive)) != pin:
        raise ValueError("tarball archive differs from independent pin")
    return parent / output.name


def _read_npm_receipt(extracted: Path, *, tag: str, signature: dict[str, object]) -> bytes:
    """Re-read the official registry using the reviewed bounded Node verifier."""
    match = _NPM_VERSION.fullmatch(tag)
    node = shutil.which("node")
    if match is None or node is None:
        raise ValueError("npm registry verifier requires exact launcher tag and Node")
    version = match.group(1)
    package = f"kicad-mcp-pro-{version}.tgz"
    expected = signature["sha256"]
    if signature["package"] != package or digest(extracted / package) != expected:
        raise ValueError("npm registry input differs from signed tarball")
    readback = extracted.parent / "registry-readback"
    if readback.exists() or readback.is_symlink():
        raise ValueError("npm registry readback output must not exist")
    try:
        subprocess.run(
            [
                node,
                str(Path(__file__).resolve().with_name("verify-npm-release.mjs")),
                "--package",
                "kicad-mcp-pro",
                "--version",
                version,
                "--checksums",
                str(extracted / "mcp-npm-SHA256SUMS.txt"),
                "--output-dir",
                str(readback),
                "--retries",
                "1",
                "--retry-delay-ms",
                "0",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=90,
        )
    except subprocess.SubprocessError as exc:
        raise ValueError("independent npm registry readback failed") from exc
    return _validated_npm_receipt(readback, package=package, version=version, expected=expected)


def _validated_npm_receipt(
    readback: Path, *, package: str, version: str, expected: object
) -> bytes:
    receipt = readback / "npm-published-digest.json"
    tarball = readback / package
    if (
        readback.is_symlink()
        or not readback.is_dir()
        or {p.name for p in readback.iterdir()} != {package, receipt.name}
    ):
        raise ValueError("unexpected npm registry readback inventory")
    if any(p.is_symlink() or not p.is_file() for p in (tarball, receipt)):
        raise ValueError("invalid npm registry readback files")
    if (
        tarball.stat().st_size > 32 * 1024 * 1024
        or receipt.stat().st_size > 1024
        or digest(tarball) != expected
    ):
        raise ValueError("npm registry readback digest or size mismatch")
    raw = receipt.read_bytes()
    expected_receipt = {
        "package": "kicad-mcp-pro",
        "version": version,
        "tarball": f"https://registry.npmjs.org/kicad-mcp-pro/-/{package}",
        "sha256": expected,
    }
    # Require the exact canonical bytes emitted by the reviewed Node verifier.
    if raw != (json.dumps(expected_receipt, indent=2) + "\n").encode():
        raise ValueError("npm registry receipt differs from exact signed release identity")
    return raw


def _stage_tarball_bundle(
    *,
    extracted: Path,
    destination: Path,
    initial: dict[str, Any],
    signature: dict[str, object],
    tag: str,
    source_commit: str,
    kind: str,
) -> dict[str, object]:
    receipt = _read_npm_receipt(extracted, tag=tag, signature=signature) if kind == "npm" else None
    if manifest_for(extracted, tag, source_commit) != initial:
        raise ValueError("tarball producer inventory changed during verification")
    rename = (
        {
            "SHA256SUMS.txt": "protocol-schemas-SHA256SUMS.txt",
            "sbom.cdx.json": "protocol-schemas-sbom.cdx.json",
        }
        if kind == "schemas"
        else {}
    )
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
    package = signature["package"]
    if not isinstance(package, str) or expected[package]["sha256"] != signature["sha256"]:
        raise ValueError("tarball package differs from verified signature")
    if receipt is not None:
        name = "npm-published-digest.json"
        (assets / name).write_bytes(receipt)
        expected[name] = {
            "name": name,
            "size": len(receipt),
            "sha256": hashlib.sha256(receipt).hexdigest(),
        }
    inventory = manifest_for(assets, tag, source_commit)
    if {item["name"]: item for item in inventory["assets"]} != expected:
        raise ValueError("tarball bundle bytes differ from verified producer inventory")
    manifest = bundle / "manifest.json"
    manifest.write_text(json.dumps(inventory, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    pin = digest(manifest)
    family = verify_family(manifest, pin, tag, source_commit)
    if destination.exists() or destination.is_symlink():
        raise ValueError("tarball bundle output must not exist")
    os.rename(bundle, destination)
    return {
        "manifestSha256": pin,
        "assetCount": len(family["assetNames"]),
        "familyAssetNamesVerified": True,
        **(
            {"schemaSbomAttestationVerified": True}
            if kind == "schemas"
            else {"registryReceiptVerified": True}
        ),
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


def _verify_staged_schema_sbom(
    verifier: AttestationVerifier,
    *,
    extracted: Path,
    signature: dict[str, object],
    tag: str,
    source_commit: str,
    run_id: int,
    run_attempt: int,
) -> None:
    if not isinstance(verifier, SbomAttestationVerifier):
        raise ValueError("schema SBOM attestation verifier required")
    verify_reusable_tarball_sbom(
        verifier,
        package=extracted / str(signature["package"]),
        sbom=extracted / "sbom.cdx.json",
        tag=tag,
        source_commit=source_commit,
        run_id=run_id,
        run_attempt=run_attempt,
        package_sha256=str(signature["sha256"]),
    )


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
    tarball_stage: TarballStageRequest | None = None,
) -> dict[str, object]:
    """Verify every signed package against one immutable caller-run identity."""
    if repo != REPOSITORY:
        raise ValueError("unapproved repository or signed-package role")
    kind, expected_packages = _signable_packages(role=role, tag=tag, profile=producer_profile)
    archive_sha256 = tarball_stage.archive_sha256 if tarball_stage is not None else None
    destination = None
    if tarball_stage is not None:
        destination = _tarball_stage_destination(
            role=role,
            profile=producer_profile,
            request=tarball_stage,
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
                raise ValueError("verified tarball archive differs from independent pin")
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
            if kind == "schemas":
                _verify_staged_schema_sbom(
                    verifier,
                    extracted=extracted,
                    signature=signatures[0],
                    tag=tag,
                    source_commit=source_commit,
                    run_id=run_id,
                    run_attempt=run_attempt,
                )
            staged = _stage_tarball_bundle(
                extracted=extracted,
                destination=destination,
                initial=initial,
                signature=signatures[0],
                tag=tag,
                source_commit=source_commit,
                kind=kind,
            )
    return {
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
        **staged,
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
    outputs = parser.add_mutually_exclusive_group()
    outputs.add_argument("--schema-output", type=Path)
    outputs.add_argument("--npm-output", type=Path)
    parser.add_argument("--archive-sha256")
    args = parser.parse_args()
    output = args.npm_output or args.schema_output
    kind = "npm" if args.npm_output is not None else "schemas"
    stage = None
    if output is not None or args.archive_sha256 is not None:
        stage = TarballStageRequest(output, args.archive_sha256, kind=kind)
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
            tarball_stage=stage,
        )
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"signed producer bundle: FAIL: {exc}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
