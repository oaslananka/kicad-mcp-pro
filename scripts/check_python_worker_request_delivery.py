"""Discover and verify an exact-run owner request artifact, without publishing."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess  # nosec B404
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import IO, Any, Protocol, TypedDict

from scripts.check_draft_producer_archive import REPOSITORY, _verify_artifact
from scripts.check_draft_producer_job import _REUSABLE_JOB_NAMES, verify_producer_job
from scripts.check_draft_release_inventory import digest
from scripts.check_draft_release_owner import (
    _REPOSITORY_ID,
    OwnerGitHubCLI,
    _exact_id,
)
from scripts.check_python_handoff_owner_binding import _producer_pin, _verify_producer_inputs
from scripts.check_signed_draft_asset import AttestationVerifier, GitHubAttestationCLI
from scripts.check_signed_draft_producer_bundle import ProducerClient
from scripts.check_signed_python_dispatch_binding import (
    DispatchClient,
    DispatchIdentity,
    _check_live,
    dispatch_bytes,
    verify_dispatch_binding,
    verify_worker_request,
)
from scripts.check_signed_python_handoff import (
    HandoffIdentity,
    _read_manifest,
    manifest_bytes,
    verify_manifest_record,
)
from scripts.extract_draft_producer_zip import _MAX_TOTAL_BYTES, _members, verify_and_extract
from scripts.python_worker_dispatch_inputs import dispatch_payload, positive_id, read_event_inputs
from scripts.runtime_path_safety import approved_runtime_path

_DOWNLOAD_TIMEOUT = 120
_MAX_ARCHIVE = 65536
_MAX_MEMBER = 16384
_MAX_POLLS = 42
_REQUEST_WAIT_SECONDS = 600
_POLL_INTERVAL = 5
_FILES = {"python-worker-dispatch.json", "python-worker-manifest.json"}


class _WorkerRuntime(TypedDict):
    runtime_ref: str
    runtime_sha: str
    runtime_run_id: int
    runtime_attempt: int


class DeliveryClient(DispatchClient, Protocol):
    def workflow_artifacts(self, repo: str, run_id: int) -> dict[str, Any]: ...

    def artifact(self, repo: str, artifact_id: int) -> dict[str, Any]: ...


class WorkerProducerClient(DeliveryClient, ProducerClient, Protocol):
    """Read-only worker evidence; no draft or ruleset permission needed."""


class RequestNotReadyError(ValueError):
    """Only an absent matching artifact may be retried."""


def discover_request(client: DeliveryClient, identity: DispatchIdentity) -> dict[str, Any]:
    """One bounded listing; missing, ambiguous or truncated metadata fails closed."""
    dispatch_bytes(identity)
    _check_live(client, identity)
    return _request_metadata(client, identity)


def _request_metadata(client: DeliveryClient, identity: DispatchIdentity) -> dict[str, Any]:
    """Read exact owner artifact metadata; caller must check lifecycle separately."""
    handoff = identity.handoff
    name = f"python-worker-request-{handoff.owner_attempt}-{identity.worker_run_id}"
    collection = client.workflow_artifacts(REPOSITORY, handoff.owner_run_id)
    if not isinstance(collection, dict):
        raise ValueError("invalid owner artifact listing")
    artifacts = collection.get("artifacts")
    if (
        not isinstance(artifacts, list)
        or len(artifacts) > 100
        or not _exact_id(collection.get("total_count"), len(artifacts))
        or any(not isinstance(item, dict) for item in artifacts)
    ):
        raise ValueError("incomplete owner artifact listing")
    candidates = [item for item in artifacts if item.get("name") == name]
    if not candidates:
        raise RequestNotReadyError("owner request artifact not yet present")
    if len(candidates) != 1:
        raise ValueError("expected exactly one owner request artifact")
    item: dict[str, Any] = candidates[0]
    artifact_id = item.get("id")
    if type(artifact_id) is not int or artifact_id <= 0:
        raise ValueError("invalid request artifact ID")
    _verify_artifact(
        item,
        repo=REPOSITORY,
        repo_id=_REPOSITORY_ID,
        run_id=handoff.owner_run_id,
        head_sha=handoff.source_commit,
        artifact_id=artifact_id,
        role=name,
    )
    if item["size_in_bytes"] > _MAX_ARCHIVE:
        raise ValueError("owner request artifact exceeds size limit")
    if client.artifact(REPOSITORY, artifact_id) != item:
        raise ValueError("owner request artifact metadata changed")
    return item


def _check_request_pin(metadata: dict[str, Any], report: dict[str, Any]) -> None:
    """Require both the exact artifact identity and the verified archive digest."""
    if (
        not _exact_id(metadata["id"], report["ownerRequestArtifactId"])
        or metadata["digest"][7:] != report["ownerRequestArchiveSha256"]
    ):
        raise ValueError("owner request artifact ID or digest changed")


def _pause_before_poll(deadline: float, attempt: int, steady_interval: int) -> None:
    """Keep initial handoffs responsive and bound later API traffic."""
    remaining = deadline - time.monotonic()
    if remaining > 0:
        delay = _POLL_INTERVAL if attempt < 3 else steady_interval
        time.sleep(min(delay, remaining))


def wait_for_request(client: DeliveryClient, identity: DispatchIdentity) -> dict[str, Any]:
    """Bound elapsed wait and discovery attempts; retry absence only.

    The enclosing job imposes an additional hard deadline on API calls.
    """
    dispatch_bytes(identity)
    deadline = time.monotonic() + _REQUEST_WAIT_SECONDS
    for attempt in range(_MAX_POLLS):
        if time.monotonic() >= deadline:
            break
        try:
            metadata = discover_request(client, identity)
        except RequestNotReadyError:
            if attempt + 1 < _MAX_POLLS:
                _pause_before_poll(deadline, attempt, 15)
            continue
        _check_live(client, identity)
        if time.monotonic() < deadline:
            return metadata
        break
    raise ValueError("owner request artifact delivery timed out")


def _read_archive(archive: Path, metadata: dict[str, Any]) -> bytes:
    if archive.is_symlink():
        raise ValueError("linked owner request archive")
    path = approved_runtime_path(archive)
    if not path.is_file():
        raise ValueError("missing owner request archive")
    with path.open("rb") as stream:
        data = stream.read(_MAX_ARCHIVE + 1)
    if (
        len(data) > _MAX_ARCHIVE
        or len(data) != metadata["size_in_bytes"]
        or "sha256:" + hashlib.sha256(data).hexdigest() != metadata["digest"]
    ):
        raise ValueError("owner request archive size or digest mismatch")
    return data


def _extract_request(data: bytes, output: Path) -> None:
    """Read only the two bounded, exact JSON members into a private temp directory."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = _members(archive, _FILES)
            for info in entries:
                if info.file_size > _MAX_MEMBER:
                    raise ValueError("owner request member exceeds size limit")
                with archive.open(info) as member:
                    raw = member.read(_MAX_MEMBER + 1)
                if len(raw) != info.file_size or len(raw) > _MAX_MEMBER:
                    raise ValueError("owner request member size mismatch")
                (output / info.filename).write_bytes(raw)
    except (zipfile.BadZipFile, RuntimeError) as exc:
        raise ValueError("unreadable owner request archive") from exc


def verify_request_delivery(
    client: DeliveryClient,
    verifier: AttestationVerifier,
    *,
    identity: DispatchIdentity,
    artifact_id: int,
    archive: Path,
    runtime_ref: str,
    runtime_sha: str,
    runtime_run_id: int,
    runtime_attempt: int,
) -> dict[str, Any]:
    """Verify the exact signed request before downloading any producer packages."""
    return _verify_delivery(
        client,
        verifier,
        identity=identity,
        artifact_id=artifact_id,
        archive=archive,
        directory=None,
        runtime_ref=runtime_ref,
        runtime_sha=runtime_sha,
        runtime_run_id=runtime_run_id,
        runtime_attempt=runtime_attempt,
    )


def verify_delivery(
    client: DeliveryClient,
    verifier: AttestationVerifier,
    *,
    identity: DispatchIdentity,
    artifact_id: int,
    archive: Path,
    directory: Path,
    runtime_ref: str,
    runtime_sha: str,
    runtime_run_id: int,
    runtime_attempt: int,
) -> dict[str, Any]:
    """Verify the exact signed request and independently downloaded packages."""
    if directory is None:
        raise ValueError("package directory is required for full verification")
    return _verify_delivery(
        client,
        verifier,
        identity=identity,
        artifact_id=artifact_id,
        archive=archive,
        directory=directory,
        runtime_ref=runtime_ref,
        runtime_sha=runtime_sha,
        runtime_run_id=runtime_run_id,
        runtime_attempt=runtime_attempt,
    )


def _verify_request_records(
    client: DeliveryClient,
    verifier: AttestationVerifier,
    *,
    identity: DispatchIdentity,
    binding: Path,
    manifest: Path,
    runtime_ref: str,
    runtime_sha: str,
    runtime_run_id: int,
    runtime_attempt: int,
) -> dict[str, Any]:
    dispatch = verify_dispatch_binding(
        client,
        verifier,
        identity=identity,
        binding=binding,
        runtime_ref=runtime_ref,
        runtime_sha=runtime_sha,
        runtime_run_id=runtime_run_id,
        runtime_attempt=runtime_attempt,
    )
    request = verify_manifest_record(
        verifier,
        identity=identity.handoff,
        manifest=manifest,
        manifest_sha256=identity.manifest_sha256,
    )
    _check_live(client, identity)
    if (
        binding.is_symlink()
        or manifest.is_symlink()
        or _read_manifest(binding) != dispatch_bytes(identity)
        or hashlib.sha256(_read_manifest(manifest)).hexdigest() != identity.manifest_sha256
    ):
        raise ValueError("worker request changed during preflight")
    return {**request, **dispatch, "signedOwnerManifestVerified": True}


def _verify_delivery(
    client: DeliveryClient,
    verifier: AttestationVerifier,
    *,
    identity: DispatchIdentity,
    artifact_id: int,
    archive: Path,
    directory: Path | None,
    runtime_ref: str,
    runtime_sha: str,
    runtime_run_id: int,
    runtime_attempt: int,
) -> dict[str, Any]:
    """Validate exact artifact bytes and both signatures; never grant publish authority."""
    metadata = discover_request(client, identity)
    if not _exact_id(artifact_id, metadata["id"]):
        raise ValueError("owner request artifact ID mismatch")
    data = _read_archive(archive, metadata)
    with tempfile.TemporaryDirectory(prefix="kicad-worker-request-") as temporary:
        root = Path(temporary)
        _extract_request(data, root)
        binding = root / "python-worker-dispatch.json"
        manifest = root / "python-worker-manifest.json"
        runtime: _WorkerRuntime = {
            "runtime_ref": runtime_ref,
            "runtime_sha": runtime_sha,
            "runtime_run_id": runtime_run_id,
            "runtime_attempt": runtime_attempt,
        }
        if directory is None:
            report = _verify_request_records(
                client,
                verifier,
                identity=identity,
                binding=binding,
                manifest=manifest,
                **runtime,
            )
        else:
            report = verify_worker_request(
                client,
                verifier,
                identity=identity,
                binding=binding,
                manifest=manifest,
                directory=directory,
                **runtime,
            )
    if discover_request(client, identity) != metadata or _read_archive(archive, metadata) != data:
        raise ValueError("owner request archive changed during verification")
    _check_live(client, identity)
    if (
        directory is not None
        and hashlib.sha256(manifest_bytes(identity.handoff, directory)).hexdigest()
        != identity.manifest_sha256
    ):
        raise ValueError("worker package bytes changed during delivery verification")
    return {
        **report,
        "ownerRequestArtifactId": artifact_id,
        "ownerRequestArchiveSha256": metadata["digest"][7:],
        "ownerRequestArtifactVerified": True,
        "artifactProducedByOwnerJobVerified": False,
    }


def _producer_metadata(
    client: ProducerClient, handoff: HandoffIdentity
) -> tuple[dict[str, Any], str]:
    pin = _producer_pin(client, handoff)
    metadata = client.artifact(REPOSITORY, handoff.producer_artifact_id)
    checked_pin = _verify_artifact(
        metadata,
        repo=REPOSITORY,
        repo_id=_REPOSITORY_ID,
        run_id=handoff.producer_run_id,
        head_sha=handoff.source_commit,
        artifact_id=handoff.producer_artifact_id,
        role="python-dist",
    )
    if checked_pin != pin or metadata["size_in_bytes"] > _MAX_TOTAL_BYTES:
        raise ValueError("producer archive identity changed or exceeds limit")
    return metadata, pin


def _producer_snapshot(
    client: ProducerClient, handoff: HandoffIdentity, downloaded_zip: Path
) -> tuple[dict[str, Any], str]:
    metadata, pin = _producer_metadata(client, handoff)
    if downloaded_zip.is_symlink():
        raise ValueError("linked producer archive")
    path = approved_runtime_path(downloaded_zip)
    if not path.is_file() or path.stat().st_size != metadata["size_in_bytes"]:
        raise ValueError("producer archive size mismatch or exceeds limit")
    return metadata, pin


def _recheck_producer_job(client: ProducerClient, handoff: HandoffIdentity, job_id: int) -> None:
    verify_producer_job(
        client,
        repo=REPOSITORY,
        role="python-dist",
        run_id=handoff.producer_run_id,
        run_attempt=handoff.producer_attempt,
        job_id=job_id,
        source_commit=handoff.source_commit,
        producer_profile="reusable",
    )


def verify_producer_delivery(
    client: WorkerProducerClient,
    verifier: AttestationVerifier,
    *,
    identity: DispatchIdentity,
    artifact_id: int,
    archive: Path,
    directory: Path,
    producer_job_id: int,
    downloaded_zip: Path,
    runtime_ref: str,
    runtime_sha: str,
    runtime_run_id: int,
    runtime_attempt: int,
) -> dict[str, Any]:
    """Compose signed request, local packages and exact reusable producer evidence."""
    if type(producer_job_id) is not int or producer_job_id <= 0:
        raise ValueError("invalid producer job ID")
    handoff = identity.handoff
    if handoff.owner_run_id == handoff.producer_run_id:
        raise ValueError("owner and completed producer must be distinct")
    request_metadata = discover_request(client, identity)
    request = verify_delivery(
        client,
        verifier,
        identity=identity,
        artifact_id=artifact_id,
        archive=archive,
        directory=directory,
        runtime_ref=runtime_ref,
        runtime_sha=runtime_sha,
        runtime_run_id=runtime_run_id,
        runtime_attempt=runtime_attempt,
    )
    _check_request_pin(request_metadata, request)
    expected = manifest_bytes(handoff, directory)
    if hashlib.sha256(expected).hexdigest() != identity.manifest_sha256:
        raise ValueError("worker package bytes changed before producer verification")
    metadata, pin = _producer_snapshot(client, handoff, downloaded_zip)
    _verify_producer_inputs(
        client,
        verifier,
        identity=handoff,
        producer_job_id=producer_job_id,
        downloaded_zip=downloaded_zip,
        expected=expected,
        archive_pin=pin,
    )
    _recheck_producer_job(client, handoff, producer_job_id)
    if _producer_snapshot(client, handoff, downloaded_zip) != (metadata, pin):
        raise ValueError("producer archive metadata changed during verification")
    if discover_request(client, identity) != request_metadata:
        raise ValueError("owner request metadata changed during producer verification")
    _check_live(client, identity)
    _read_archive(archive, request_metadata)
    path = approved_runtime_path(downloaded_zip)
    if (
        downloaded_zip.is_symlink()
        or not path.is_file()
        or path.stat().st_size != metadata["size_in_bytes"]
        or digest(path) != pin
    ):
        raise ValueError("producer ZIP changed during worker verification")
    if manifest_bytes(handoff, directory) != expected:
        raise ValueError("worker package bytes changed during producer verification")
    return {
        **request,
        "producerArtifactVerified": True,
        "producerJobId": producer_job_id,
        "producerArchiveSha256": pin,
        "producerJobMetadataVerified": True,
        "producerPackageSignaturesVerified": True,
        "manifestProducerBytesMatch": True,
        "artifactProducedByThisJobVerified": False,
    }


class ArtifactDownloader(Protocol):
    def __call__(self, repo: str, artifact_id: int, output: Path, *, max_bytes: int) -> None: ...


def discover_producer_job(client: ProducerClient, handoff: HandoffIdentity) -> int:
    """Select one exact reusable job from the complete attempt listing."""
    collection = client.workflow_jobs(REPOSITORY, handoff.producer_run_id, handoff.producer_attempt)
    jobs = collection.get("jobs") if isinstance(collection, dict) else None
    if (
        not isinstance(jobs, list)
        or len(jobs) > 100
        or not _exact_id(collection.get("total_count"), len(jobs))
        or any(not isinstance(job, dict) for job in jobs)
    ):
        raise ValueError("incomplete producer job listing")
    name = _REUSABLE_JOB_NAMES["python-dist"][1]
    matches = [job for job in jobs if job.get("name") == name]
    if len(matches) != 1:
        raise ValueError("expected exactly one reusable Python producer job")
    job_id = matches[0].get("id")
    if type(job_id) is not int or job_id <= 0:
        raise ValueError("invalid producer job ID")
    _recheck_producer_job(client, handoff, job_id)
    return job_id


def _copy_bounded(source: IO[bytes], destination: IO[bytes], limit: int) -> None:
    remaining = limit
    while remaining:
        block = source.read(min(1024 * 1024, remaining))
        if not block:
            raise ValueError("incomplete producer download")
        destination.write(block)
        remaining -= len(block)
    if source.read(1):
        raise ValueError("producer download exceeds expected size")


def download_producer_archive(repo: str, artifact_id: int, output: Path, *, max_bytes: int) -> None:
    """Stream only the exact API archive into a private file with byte/time bounds."""
    if (
        repo != REPOSITORY
        or type(artifact_id) is not int
        or artifact_id <= 0
        or type(max_bytes) is not int
        or not 0 < max_bytes <= _MAX_TOTAL_BYTES
    ):
        raise ValueError("invalid producer download identity or bound")
    gh = shutil.which("gh")
    if gh is None:
        raise ValueError("GitHub CLI not available")
    path = approved_runtime_path(output.parent) / output.name
    with (
        path.open("xb") as destination,
        # Fixed GitHub host and repository; artifact ID validated above; no shell.
        subprocess.Popen(  # nosec B603  # nosemgrep
            [
                gh,
                "api",
                "--hostname",
                "github.com",
                f"repos/{repo}/actions/artifacts/{artifact_id}/zip",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as process,
    ):
        if process.stdout is None:
            raise ValueError("producer download stream unavailable")
        timer = threading.Timer(_DOWNLOAD_TIMEOUT, process.kill)
        timer.daemon = True
        timer.start()
        try:
            _copy_bounded(process.stdout, destination, max_bytes)
            if process.wait() != 0:
                raise ValueError("producer download failed")
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()


def fetch_producer_delivery(
    client: WorkerProducerClient,
    verifier: AttestationVerifier,
    *,
    identity: DispatchIdentity,
    artifact_id: int,
    archive: Path,
    output: Path,
    downloader: ArtifactDownloader,
    runtime_ref: str,
    runtime_sha: str,
    runtime_run_id: int,
    runtime_attempt: int,
) -> dict[str, Any]:
    """Preflight before download; expose only fully verified package bytes."""
    if output.is_symlink() or output.exists():
        raise ValueError("producer output must not already exist")
    parent = approved_runtime_path(output.parent)
    if not parent.is_dir():
        raise ValueError("producer output parent must exist")
    output = parent / output.name
    runtime: _WorkerRuntime = {
        "runtime_ref": runtime_ref,
        "runtime_sha": runtime_sha,
        "runtime_run_id": runtime_run_id,
        "runtime_attempt": runtime_attempt,
    }
    request = verify_request_delivery(
        client,
        verifier,
        identity=identity,
        artifact_id=artifact_id,
        archive=archive,
        **runtime,
    )
    handoff = identity.handoff
    metadata, pin = _producer_metadata(client, handoff)
    job_id = discover_producer_job(client, handoff)
    _check_live(client, identity)
    with tempfile.TemporaryDirectory(prefix=".kicad-worker-fetch-", dir=parent) as temporary:
        root = Path(temporary)
        downloaded = root / "producer.zip"
        directory = root / "verified"
        downloader(
            REPOSITORY,
            handoff.producer_artifact_id,
            downloaded,
            max_bytes=metadata["size_in_bytes"],
        )
        if _producer_snapshot(client, handoff, downloaded) != (metadata, pin):
            raise ValueError("producer metadata changed during download")
        verify_and_extract(
            client,
            repo=REPOSITORY,
            role="python-dist",
            tag=handoff.tag,
            run_id=handoff.producer_run_id,
            run_attempt=handoff.producer_attempt,
            artifact_id=handoff.producer_artifact_id,
            head_sha=handoff.source_commit,
            downloaded_zip=downloaded,
            output=directory,
            producer_profile="reusable",
        )
        report = verify_producer_delivery(
            client,
            verifier,
            identity=identity,
            artifact_id=artifact_id,
            archive=archive,
            directory=directory,
            producer_job_id=job_id,
            downloaded_zip=downloaded,
            **runtime,
        )
        if (
            report["ownerRequestArchiveSha256"] != request["ownerRequestArchiveSha256"]
            or report["producerArchiveSha256"] != pin
            or discover_producer_job(client, handoff) != job_id
            or _producer_snapshot(client, handoff, downloaded) != (metadata, pin)
        ):
            raise ValueError("producer delivery evidence changed")
        _check_live(client, identity)
        current_request = discover_request(client, identity)
        _check_request_pin(current_request, request)
        _read_archive(archive, current_request)
        if (
            hashlib.sha256(manifest_bytes(handoff, directory)).hexdigest()
            != identity.manifest_sha256
        ):
            raise ValueError("producer package bytes changed before output")
        if output.is_symlink() or output.exists():
            raise ValueError("producer output appeared during verification")
        os.rename(directory, output)
    return report


class DeliveryGitHubCLI(OwnerGitHubCLI):
    """Reuse the existing GitHub CLI read-side adapter."""

    def workflow_artifacts(self, repo: str, run_id: int) -> dict[str, Any]:
        return self._json(f"repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100")

    def artifact(self, repo: str, artifact_id: int) -> dict[str, Any]:
        return self._json(f"repos/{repo}/actions/artifacts/{artifact_id}")

    def workflow_jobs(self, repo: str, run_id: int, attempt: int) -> dict[str, Any]:
        return self._json(
            f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100"
        )


def _runtime(handoff: HandoffIdentity, pin: str) -> DispatchIdentity:
    if (
        os.environ.get("GITHUB_REPOSITORY") != REPOSITORY
        or os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
        or os.environ.get("GITHUB_REF") != f"refs/tags/{handoff.tag}"
        or os.environ.get("GITHUB_SHA") != handoff.source_commit
    ):
        raise ValueError("unexpected worker runtime repository, event, ref or commit")
    identity = DispatchIdentity(
        handoff,
        pin,
        positive_id(os.environ.get("GITHUB_RUN_ID", "")),
        positive_id(os.environ.get("GITHUB_RUN_ATTEMPT", "")),
    )
    dispatch_bytes(identity)
    return identity


def _caller_inputs(args: argparse.Namespace) -> tuple[HandoffIdentity, str]:
    values = (
        args.tag,
        args.source_commit,
        args.release_id,
        args.owner_run_id,
        args.owner_attempt,
        args.producer_run_id,
        args.producer_attempt,
        args.producer_artifact_id,
        args.manifest_sha256,
    )
    if args.from_event:
        if any(value is not None for value in values):
            raise ValueError("cannot mix dispatch event and manual identity inputs")
        event = os.environ.get("GITHUB_EVENT_PATH")
        if not event:
            raise ValueError("missing Actions dispatch event path")
        runner_temp = os.environ.get("RUNNER_TEMP")
        return read_event_inputs(
            Path(event),
            runner_temp=Path(runner_temp) if runner_temp else None,
        )
    if any(value is None for value in values):
        raise ValueError("all manual identity inputs are required")
    identity = HandoffIdentity(*values[:-1])
    dispatch_payload(identity, values[-1])
    return identity, values[-1]


def _validate_producer_options(args: argparse.Namespace) -> None:
    producer_args = (args.producer_job_id, args.producer_archive)
    if args.operation == "verify-producer":
        if any(value is None for value in producer_args):
            raise ValueError("producer verification requires job ID and archive")
    elif any(value is not None for value in producer_args):
        raise ValueError("producer inputs require verify-producer")


def _verification_report(
    client: WorkerProducerClient, identity: DispatchIdentity, args: argparse.Namespace
) -> dict[str, Any]:
    if args.artifact_id is None or args.archive is None:
        raise ValueError("verification requires artifact ID and downloaded archive")
    if (args.operation != "verify-request") != (args.directory is not None):
        raise ValueError("full verification requires a package directory; preflight does not")
    options = {
        "identity": identity,
        "artifact_id": args.artifact_id,
        "archive": args.archive,
        "runtime_ref": os.environ["GITHUB_REF"],
        "runtime_sha": os.environ["GITHUB_SHA"],
        "runtime_run_id": identity.worker_run_id,
        "runtime_attempt": identity.worker_attempt,
    }
    verifier = GitHubAttestationCLI()
    if args.operation == "fetch-producer":
        return fetch_producer_delivery(
            client, verifier, output=args.directory, downloader=download_producer_archive, **options
        )
    if args.operation == "verify-producer":
        return verify_producer_delivery(
            client,
            verifier,
            directory=args.directory,
            producer_job_id=args.producer_job_id,
            downloaded_zip=args.producer_archive,
            **options,
        )
    return _verify_delivery(client, verifier, directory=args.directory, **options)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "operation",
        choices=(
            "discover",
            "wait",
            "verify-request",
            "verify",
            "verify-producer",
            "fetch-producer",
        ),
    )
    parser.add_argument(
        "--from-event",
        action="store_true",
        help="read independent dispatch selectors from the Actions event",
    )
    parser.add_argument("--tag")
    parser.add_argument("--source-commit")
    parser.add_argument("--release-id", type=positive_id)
    parser.add_argument("--owner-run-id", type=positive_id)
    parser.add_argument("--owner-attempt", type=positive_id)
    parser.add_argument("--producer-run-id", type=positive_id)
    parser.add_argument("--producer-attempt", type=positive_id)
    parser.add_argument("--producer-artifact-id", type=positive_id)
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--artifact-id", type=positive_id)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--producer-job-id", type=positive_id)
    parser.add_argument("--producer-archive", type=Path)
    args = parser.parse_args(argv)
    try:
        handoff, pin = _caller_inputs(args)
        identity = _runtime(handoff, pin)
        client = DeliveryGitHubCLI()
        _validate_producer_options(args)
        if args.operation in ("discover", "wait"):
            if any(value is not None for value in (args.artifact_id, args.archive, args.directory)):
                raise ValueError("discover and wait accept identity arguments only")
            if args.operation == "wait":
                metadata = wait_for_request(client, identity)
            else:
                metadata = discover_request(client, identity)
            result = {
                "ownerRequestArtifactId": metadata["id"],
                "ownerRequestArchiveSha256": metadata["digest"][7:],
                "ownerRequestArtifactVerified": False,
                "publicationAuthorized": False,
            }
        else:
            result = _verification_report(client, identity, args)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Python worker request delivery: FAIL: {exc}\n")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
