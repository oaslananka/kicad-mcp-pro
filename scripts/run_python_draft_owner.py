"""Execute one phase of the serialized draft owner's Python handoff.

The workflow, not this program, dispatches and signs. Each fresh runner
independently verifies the producer. Current published-first mode denies
before any API access.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

from scripts.check_draft_producer_archive import REPOSITORY
from scripts.check_draft_release_inventory import digest
from scripts.check_draft_release_owner import _OWNER_PATH
from scripts.check_owner_python_receipt_delivery import reconcile_receipt
from scripts.check_python_handoff_owner_binding import (
    _owner,
    prepare_owner_dispatch,
    prepare_owner_manifest,
    verify_owner_binding,
)
from scripts.check_python_registry_receipt import PyPIReadClient, verify_registry_provenance
from scripts.check_python_worker_request_delivery import (
    DeliveryGitHubCLI,
    _producer_metadata,
    _request_metadata,
    discover_producer_job,
    download_producer_archive,
)
from scripts.check_release_draft_cutover import require_draft_first
from scripts.check_signed_draft_asset import GitHubAttestationCLI
from scripts.check_signed_python_dispatch_binding import DispatchIdentity
from scripts.check_signed_python_handoff import HandoffIdentity
from scripts.extract_draft_producer_zip import verify_and_extract
from scripts.python_worker_dispatch_inputs import dispatch_payload, positive_id
from scripts.runtime_path_safety import REPO_ROOT, approved_runtime_path

_MANIFEST = "python-worker-manifest.json"
_BINDING = "python-worker-dispatch.json"


def _runtime_identity() -> HandoffIdentity:
    sha = os.environ["GITHUB_SHA"]
    if (
        os.environ["GITHUB_REPOSITORY"] != REPOSITORY
        or os.environ["GITHUB_EVENT_NAME"] != "workflow_dispatch"
        or os.environ["GITHUB_REF"] != "refs/heads/main"
        or os.environ["GITHUB_WORKFLOW_REF"] != f"{REPOSITORY}/{_OWNER_PATH}@refs/heads/main"
        or os.environ["GITHUB_WORKFLOW_SHA"] != sha
        or os.environ["GITHUB_RUN_ATTEMPT"] != "1"
    ):
        raise ValueError("unexpected draft owner runtime identity")
    return HandoffIdentity(
        os.environ["SERVER_TAG"],
        sha,
        positive_id(os.environ["RELEASE_ID"]),
        positive_id(os.environ["GITHUB_RUN_ID"]),
        1,
        positive_id(os.environ["PRODUCER_RUN_ID"]),
        positive_id(os.environ["PRODUCER_ATTEMPT"]),
        positive_id(os.environ["PRODUCER_ARTIFACT_ID"]),
    )


def _prepare_context(
    client: DeliveryGitHubCLI,
    verifier: GitHubAttestationCLI,
    *,
    identity: HandoffIdentity,
    archive_pin: str,
    root: Path,
) -> tuple[dict[str, Any], Path, str]:
    _owner(client, identity)
    metadata, pin = _producer_metadata(client, identity)
    if pin != archive_pin:
        raise ValueError("producer archive differs from independent preparation pin")
    job_id = discover_producer_job(client, identity)
    archive = root / "producer.zip"
    directory = root / "dist"
    download_producer_archive(
        REPOSITORY, identity.producer_artifact_id, archive, max_bytes=metadata["size_in_bytes"]
    )
    if digest(archive) != archive_pin:
        raise ValueError("downloaded producer differs from independent preparation pin")
    verify_and_extract(
        client,
        repo=REPOSITORY,
        role="python-dist",
        tag=identity.tag,
        run_id=identity.producer_run_id,
        run_attempt=identity.producer_attempt,
        artifact_id=identity.producer_artifact_id,
        head_sha=identity.source_commit,
        downloaded_zip=archive,
        output=directory,
        producer_profile="reusable",
    )
    options: dict[str, Any] = {
        "producer_job_id": job_id,
        "downloaded_zip": archive,
        "directory": directory,
    }
    data = prepare_owner_manifest(client, verifier, identity=identity, **options)
    if _producer_metadata(client, identity) != (metadata, pin) or digest(archive) != archive_pin:
        raise ValueError("producer metadata changed during owner preparation")
    request = root / "request"
    request.mkdir(mode=0o700)
    manifest = request / _MANIFEST
    manifest.write_bytes(data)
    return options, manifest, hashlib.sha256(data).hexdigest()


def _receipt(
    client: DeliveryGitHubCLI,
    verifier: GitHubAttestationCLI,
    *,
    identity: DispatchIdentity,
    options: dict[str, Any],
    root: Path,
    request_id: int,
    request_pin: str,
) -> dict[str, Any]:
    metadata = _request_metadata(client, identity)
    if metadata["id"] != request_id or metadata["digest"] != f"sha256:{request_pin}":
        raise ValueError("owner request differs from signing job upload pins")
    archive = root / "request.zip"
    download_producer_archive(REPOSITORY, request_id, archive, max_bytes=metadata["size_in_bytes"])
    report = reconcile_receipt(
        client,
        verifier,
        PyPIReadClient(),
        verify_registry_provenance,
        identity=identity,
        artifact_id=request_id,
        archive=archive,
        downloader=download_producer_archive,
        **options,
    )
    if report["ownerRequestArchiveSha256"] != request_pin:
        raise ValueError("owner request changed during receipt acceptance")
    return report


def run_phase(operation: str, root: Path) -> dict[str, Any]:
    if operation not in ("manifest", "dispatch", "request", "receipt"):
        raise ValueError("unsupported owner phase")
    require_draft_first(REPO_ROOT)
    identity = _runtime_identity()
    if root.is_symlink() or root.exists():
        raise ValueError("owner staging directory must not exist")
    root = approved_runtime_path(root.parent) / root.name
    root.mkdir(mode=0o700)
    client = DeliveryGitHubCLI()
    verifier = GitHubAttestationCLI()
    options, manifest, pin = _prepare_context(
        client,
        verifier,
        identity=identity,
        archive_pin=os.environ["PRODUCER_ARCHIVE_PIN"],
        root=root,
    )
    if operation == "manifest":
        return {"manifestSha256": pin, "publicationAuthorized": False}
    if pin != os.environ["OWNER_MANIFEST_PIN"]:
        raise ValueError("regenerated manifest differs from signing job pin")
    if operation == "dispatch":
        verify_owner_binding(
            client,
            verifier,
            identity=identity,
            manifest=manifest,
            manifest_sha256=pin,
            **options,
        )
        return dispatch_payload(identity, pin)
    dispatch = DispatchIdentity(identity, pin, positive_id(os.environ["WORKER_RUN_ID"]), 1)
    if operation == "request":
        data = prepare_owner_dispatch(
            client,
            verifier,
            identity=dispatch,
            manifest=manifest,
            **options,
        )
        (manifest.parent / _BINDING).write_bytes(data)
        return {"workerRunId": dispatch.worker_run_id, "publicationAuthorized": False}
    return _receipt(
        client,
        verifier,
        identity=dispatch,
        options=options,
        root=root,
        request_id=positive_id(os.environ["REQUEST_ARTIFACT_ID"]),
        request_pin=os.environ["REQUEST_ARCHIVE_PIN"],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("manifest", "dispatch", "request", "receipt"))
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = run_phase(args.operation, args.directory)
    except (ValueError, OSError, KeyError) as exc:
        print(f"Draft owner handoff denied: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
