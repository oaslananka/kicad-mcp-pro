"""Non-publishing server asset assembly from exact same-run producer receipts.

Combines raw byte pins, safe member extraction, complete family inventory and
signed package invocation checks. No draft upload, registry or writer authority.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from scripts.assemble_mcp_server_draft_assets import assemble
from scripts.check_draft_producer_archive import (
    REPOSITORY,
    GitHubArtifactClient,
    ReadOnlyArtifactClient,
)
from scripts.check_draft_release_inventory import digest, manifest_for
from scripts.check_producer_output_receipts import _flag, _positive_id, verify_receipts
from scripts.check_signed_draft_asset import (
    AttestationVerifier,
    GitHubAttestationCLI,
    verify_signed_asset,
)
from scripts.extract_draft_producer_zip import extract_pinned_archive
from scripts.runtime_path_safety import approved_runtime_path

_GROUPS = {
    "python-dist": "python_dist",
    "python-release-evidence": "python_evidence",
    "mcpb-release-evidence": "mcpb",
    "kicad-pcm-release-evidence": "pcm",
}
_SERVER = {"python", "mcpb", "pcm"}


def _package_kind(path: Path) -> str | None:
    if path.name.endswith((".whl", ".tar.gz")):
        return "python"
    if path.name.endswith(".mcpb"):
        return "mcpb"
    if path.name.endswith(".zip"):
        return "pcm"
    return None


def _sign_staged(
    verifier: AttestationVerifier,
    *,
    staged: Path,
    tag: str,
    source_sha: str,
    run_id: int,
    run_attempt: int,
) -> list[dict[str, object]]:
    signatures: list[dict[str, object]] = []
    for path in sorted((staged / "assets").iterdir()):
        kind = _package_kind(path)
        if kind is None:
            continue
        signed = verify_signed_asset(
            verifier,
            package=path,
            tag=tag,
            source_commit=source_sha,
            kind=kind,
            producer_run_id=run_id,
            producer_run_attempt=run_attempt,
            signer_profile="reusable",
        )
        signatures.append(
            {
                "package": path.name,
                "sha256": signed["sha256"],
                "signerWorkflow": signed["signerWorkflow"],
            }
        )
    if len(signatures) != 4:
        raise ValueError("missing signed server package")
    return signatures


def prepare_server_assets(
    client: ReadOnlyArtifactClient,
    verifier: AttestationVerifier,
    *,
    needs: dict[str, Any],
    selected: set[str],
    repo_id: int,
    run_id: int,
    run_attempt: int,
    source_sha: str,
    tag: str,
    archive_dir: Path,
    output: Path,
) -> dict[str, Any]:
    if not _SERVER <= selected or type(run_attempt) is not int or run_attempt <= 0:
        raise ValueError("complete server family and positive run attempt required")
    if output.is_symlink() or output.exists():
        raise ValueError("owner bundle output must not exist")
    output = approved_runtime_path(output)
    archive_dir = approved_runtime_path(archive_dir)
    parent = output.parent
    parent.mkdir(parents=True, exist_ok=True)
    report = verify_receipts(
        client,
        needs=needs,
        selected=selected,
        repo=REPOSITORY,
        repo_id=repo_id,
        run_id=run_id,
        source_sha=source_sha,
        archive_dir=archive_dir,
    )
    with tempfile.TemporaryDirectory(prefix=".kicad-owner-server-", dir=parent) as temporary:
        root = Path(temporary)
        for item in report["artifacts"]:
            role = item["role"]
            if role not in _GROUPS:
                continue
            extract_pinned_archive(
                downloaded_zip=archive_dir / f"{item['artifactId']}.zip",
                archive_sha256=item["archiveSha256"],
                tag=tag,
                role=role,
                output=root / _GROUPS[role],
                producer_profile="reusable",
            )
        staged = root / "bundle"
        inventory = assemble(
            tag=tag,
            source_commit=source_sha,
            python_dist=root / "python_dist",
            python_evidence=root / "python_evidence",
            mcpb=root / "mcpb",
            pcm=root / "pcm",
            output=staged,
        )
        signatures = _sign_staged(
            verifier,
            staged=staged,
            tag=tag,
            source_sha=source_sha,
            run_id=run_id,
            run_attempt=run_attempt,
        )
        manifest = staged / "manifest.json"
        if digest(manifest) != inventory["manifestSha256"] or manifest_for(
            staged / "assets", tag, source_sha
        ) != json.loads(manifest.read_bytes()):
            raise ValueError("assembled inventory changed during signature verification")
        pinned = {
            item["name"]: item["sha256"] for item in json.loads(manifest.read_bytes())["assets"]
        }
        if any(pinned.get(item["package"]) != item["sha256"] for item in signatures):
            raise ValueError("signed package digest differs from assembled inventory")
        result = {
            **inventory,
            "producerArtifacts": report["artifacts"],
            "runId": run_id,
            "runAttempt": run_attempt,
            "artifactOutputMetadataVerified": True,
            "artifactArchiveDigestVerified": True,
            "signedPackageCount": len(signatures),
            "signedPackages": signatures,
            "signedPackageInvocationVerified": True,
            "producerJobIdentityVerified": False,
            "publicationAuthorized": False,
        }
        os.rename(staged, output)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        if os.environ["REPOSITORY_NAME"] != REPOSITORY or not _flag("SERVER_SELECTED"):
            raise ValueError("unapproved server preflight context")
        selected = set(_SERVER)
        for job in ("schemas", "npm", "container", "registry"):
            if _flag(job.upper() + "_SELECTED"):
                selected.add(job)
        needs = json.loads(os.environ["PRODUCER_NEEDS"])
        if not isinstance(needs, dict):
            raise ValueError("invalid producer needs")
        result = prepare_server_assets(
            GitHubArtifactClient(),
            GitHubAttestationCLI(),
            needs=needs,
            selected=selected,
            repo_id=_positive_id(os.environ["REPOSITORY_ID"]),
            run_id=_positive_id(os.environ["RUN_ID"]),
            run_attempt=_positive_id(os.environ["RUN_ATTEMPT"]),
            source_sha=os.environ["SOURCE_SHA"],
            tag=os.environ["SERVER_TAG"],
            archive_dir=args.archive_dir,
            output=args.output,
        )
    except (KeyError, ValueError, OSError) as exc:
        print(f"Owner server preparation denied: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
