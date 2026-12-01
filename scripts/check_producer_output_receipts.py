"""Match same-run reusable producer upload pins to read-only API metadata.

Optional raw archive binding verifies bytes without extraction. This does not
verify producing job identity, run attempt, signed provenance, registry
receipts or publication authorization.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from scripts.check_draft_producer_archive import (
    REPOSITORY,
    GitHubArtifactClient,
    ReadOnlyArtifactClient,
    _verify_artifact,
)

_ROLES = {
    "python": ("python-dist", "python-release-evidence"),
    "mcpb": ("mcpb-release-evidence",),
    "pcm": ("kicad-pcm-release-evidence",),
    "schemas": ("protocol-schemas-release-evidence",),
    "npm": ("npm-draft-release-evidence",),
    "container": ("container-build-source-evidence",),
    "registry": ("mcp-registry-draft-evidence",),
}
_SHA = re.compile(r"[0-9a-f]{40}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_MAX_ARCHIVE_BYTES = 512 * 1024 * 1024


def _positive_id(value: object) -> int:
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", value):
        raise ValueError("invalid positive artifact or run identifier")
    return int(value)


def _output_pins(needs: dict[str, Any], selected: set[str]) -> list[tuple[str, int, str]]:
    server_jobs = {"python", "mcpb", "pcm"}
    server_selected = server_jobs <= selected
    if (
        (selected & server_jobs and not server_selected)
        or (selected & {"npm", "container", "registry"} and not server_selected)
        or set(needs) != {"source", *_ROLES}
        or not selected
        or not selected <= _ROLES.keys()
        or not isinstance(needs["source"], dict)
        or needs["source"].get("result") != "success"
    ):
        raise ValueError("invalid producer selection or source gate")
    pins: list[tuple[str, int, str]] = []
    ids: set[int] = set()
    for job, roles in _ROLES.items():
        result = needs[job]
        if not isinstance(result, dict):
            raise ValueError("invalid producer job result")
        outputs = result.get("outputs")
        if job not in selected:
            if result.get("result") != "skipped" or outputs not in ({}, None):
                # GitHub can represent skipped declared outputs as empty strings.
                if (
                    result.get("result") != "skipped"
                    or not isinstance(outputs, dict)
                    or any(value != "" for value in outputs.values())
                ):
                    raise ValueError("unselected producer returned unexpected outputs")
            continue
        expected = {f"{role}-{field}" for role in roles for field in ("id", "digest")}
        if (
            result.get("result") != "success"
            or not isinstance(outputs, dict)
            or set(outputs) != expected
        ):
            raise ValueError("selected producer did not return complete successful outputs")
        for role in roles:
            identifier = _positive_id(outputs[f"{role}-id"])
            digest = outputs[f"{role}-digest"]
            if identifier in ids or not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
                raise ValueError("duplicate artifact ID or malformed output digest")
            ids.add(identifier)
            pins.append((role, identifier, digest))
    return pins


def _verify_raw_archive(directory: Path, identifier: int, digest: str) -> None:
    path = directory / f"{identifier}.zip"
    if directory.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("missing or unsafe raw archive")
    hasher = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(block)
            if size > _MAX_ARCHIVE_BYTES:
                raise ValueError("raw archive exceeds size limit")
            hasher.update(block)
    if not size or hasher.hexdigest() != digest:
        raise ValueError("raw archive SHA256 differs from the upload output")


def verify_receipts(
    client: ReadOnlyArtifactClient,
    *,
    needs: dict[str, Any],
    selected: set[str],
    repo: str,
    repo_id: int,
    run_id: int,
    source_sha: str,
    archive_dir: Path | None = None,
) -> dict[str, Any]:
    if (
        repo != REPOSITORY
        or type(repo_id) is not int
        or repo_id <= 0
        or type(run_id) is not int
        or run_id <= 0
        or not _SHA.fullmatch(source_sha)
    ):
        raise ValueError("unapproved producer receipt context")
    pins = _output_pins(needs, selected)
    receipts = []
    for role, identifier, digest in pins:
        artifact = client.artifact(repo, identifier)
        actual = _verify_artifact(
            artifact,
            repo=repo,
            repo_id=repo_id,
            run_id=run_id,
            head_sha=source_sha,
            artifact_id=identifier,
            role=role,
        )
        if actual != digest:
            raise ValueError("artifact API digest differs from the upload output")
        if artifact["size_in_bytes"] > _MAX_ARCHIVE_BYTES:
            raise ValueError("artifact metadata exceeds archive size limit")
        if archive_dir is not None:
            _verify_raw_archive(archive_dir, identifier, digest)
            if client.artifact(repo, identifier) != artifact:
                raise ValueError("artifact metadata changed during archive verification")
        receipts.append({"role": role, "artifactId": identifier, "archiveSha256": digest})
    return {
        "runId": run_id,
        "sourceSha": source_sha,
        "artifacts": receipts,
        "artifactOutputMetadataVerified": True,
        "artifactArchiveDigestVerified": archive_dir is not None,
        "producerJobIdentityVerified": False,
        "runAttemptVerified": False,
        "signedAttestationVerified": False,
        "publicationAuthorized": False,
    }


def _flag(name: str) -> bool:
    value = os.environ[name]
    if value not in ("true", "false"):
        raise ValueError("invalid producer selection flag")
    return value == "true"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        selected = {"python", "mcpb", "pcm"} if _flag("SERVER_SELECTED") else set()
        for job in ("schemas", "npm", "container", "registry"):
            if _flag(job.upper() + "_SELECTED"):
                selected.add(job)
        needs = json.loads(os.environ["PRODUCER_NEEDS"])
        if not isinstance(needs, dict):
            raise ValueError("invalid producer needs")
        result = verify_receipts(
            GitHubArtifactClient(),
            needs=needs,
            selected=selected,
            repo=os.environ["REPOSITORY_NAME"],
            repo_id=_positive_id(os.environ["REPOSITORY_ID"]),
            run_id=_positive_id(os.environ["RUN_ID"]),
            source_sha=os.environ["SOURCE_SHA"],
            archive_dir=args.archive_dir,
        )
    except (KeyError, ValueError, OSError) as exc:
        print(f"Producer output receipt denied: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
