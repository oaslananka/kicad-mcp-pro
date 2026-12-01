"""Prepare a tagged PyPI worker using signed owner and producer evidence.

Only stage missing distributions; the existing pinned publishing action
performs the registry write. No GitHub Release mutation is available here.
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
from scripts.check_python_worker_request_delivery import (
    DeliveryGitHubCLI,
    _runtime,
    download_producer_archive,
    fetch_producer_delivery,
    verify_delivery,
    verify_request_delivery,
    wait_for_request,
)
from scripts.check_release_draft_cutover import require_draft_first
from scripts.check_signed_draft_asset import GitHubAttestationCLI
from scripts.check_signed_python_handoff import _version, manifest_bytes
from scripts.generate_release_evidence import stage_pypi_upload
from scripts.python_worker_dispatch_inputs import read_event_inputs
from scripts.runtime_path_safety import REPO_ROOT, approved_runtime_path


def _checked_pending(pending: Path, assets: list[dict[str, Any]], count: int) -> None:
    expected = {item["name"]: item for item in assets}
    if type(count) is not int or count not in (0, 1, 2) or pending.is_symlink():
        raise ValueError("invalid registry upload plan")
    paths = list(pending.iterdir())
    if len(paths) != count:
        raise ValueError("pending distribution count mismatch")
    for path in paths:
        item = expected.get(path.name)
        if (
            item is None
            or path.is_symlink()
            or not path.is_file()
            or path.stat().st_size != item["size"]
            or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]
        ):
            raise ValueError("pending distribution differs from signed inventory")


def prepare(operation: str, root: Path) -> dict[str, Any]:
    if operation not in ("verify", "prepare"):
        raise ValueError("unsupported worker operation")
    # This gate must not accept the current published-first configuration.
    require_draft_first(REPO_ROOT)
    runner_temp = Path(os.environ["RUNNER_TEMP"])
    handoff, pin = read_event_inputs(Path(os.environ["GITHUB_EVENT_PATH"]), runner_temp=runner_temp)
    identity = _runtime(handoff, pin)
    if root.is_symlink() or root.exists():
        raise ValueError("worker staging directory must not exist")
    root = approved_runtime_path(root.parent) / root.name
    root.mkdir(mode=0o700)
    client = DeliveryGitHubCLI()
    verifier = GitHubAttestationCLI()
    metadata = wait_for_request(client, identity)
    archive = root / "request.zip"
    download_producer_archive(
        REPOSITORY, metadata["id"], archive, max_bytes=metadata["size_in_bytes"]
    )
    options = {
        "identity": identity,
        "artifact_id": metadata["id"],
        "archive": archive,
        "runtime_ref": os.environ["GITHUB_REF"],
        "runtime_sha": os.environ["GITHUB_SHA"],
        "runtime_run_id": identity.worker_run_id,
        "runtime_attempt": identity.worker_attempt,
    }
    if operation == "verify":
        verified = verify_request_delivery(client, verifier, **options)
        if verified["ownerRequestArchiveSha256"] != metadata["digest"][7:]:
            raise ValueError("owner request changed during preflight")
        return {"approved": True, "publicationAuthorized": False}
    directory = root / "dist"
    fetched = fetch_producer_delivery(
        client, verifier, output=directory, downloader=download_producer_archive, **options
    )
    if fetched["ownerRequestArchiveSha256"] != metadata["digest"][7:]:
        raise ValueError("owner request changed before package preparation")
    expected = manifest_bytes(handoff, directory)
    if hashlib.sha256(expected).hexdigest() != pin:
        raise ValueError("worker manifest pin mismatch")
    assets = json.loads(expected)["assets"]
    checksums = root / "SHA256SUMS.txt"
    checksums.write_text(
        "".join(f"{item['sha256']}  {item['name']}\n" for item in assets),
        encoding="utf-8",
    )
    pending = root / "pending"
    count = stage_pypi_upload("pypi", _version(handoff), checksums, directory, pending)
    # Existing PyPI digest/provenance reads may take time. Check live owner,
    # signed request and local bytes again before exposing the upload plan.
    fresh = verify_delivery(client, verifier, directory=directory, **options)
    if fresh["ownerRequestArchiveSha256"] != metadata["digest"][7:]:
        raise ValueError("owner request changed during registry staging")
    _checked_pending(pending, assets, count)
    return {"requestArtifactId": metadata["id"], "count": count, "publicationAuthorized": False}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("verify", "prepare"))
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = prepare(args.operation, args.directory)
    except (ValueError, OSError, KeyError) as exc:
        print(f"Tagged Python worker denied: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
