"""Compose exact reusable run/job/ZIP/SLSA gates without granting publishing rights."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from scripts.check_draft_producer_job import _REUSABLE_JOB_NAMES
from scripts.check_signed_draft_producer_bundle import TarballStageRequest, verify_producer_bundle
from tests.unit.test_extract_draft_producer_zip import _zip
from tests.unit.test_signed_draft_producer_bundle import CompleteClient, _case

SCHEMAS_ROLE = "protocol-schemas-release-evidence"
SCHEMAS_PACKAGE = "oaslananka-kicad-protocol-schemas-2.0.0.tgz"
REUSABLE_CALLER = ".github/workflows/draft-producer-preflight.yml"
ROLES = (
    "python-dist",
    "mcpb-release-evidence",
    "kicad-pcm-release-evidence",
    SCHEMAS_ROLE,
)
SIGNERS = {
    "python-dist": ".github/workflows/prepare-python.yml",
    "mcpb-release-evidence": ".github/workflows/prepare-mcpb.yml",
    "kicad-pcm-release-evidence": ".github/workflows/prepare-kicad-pcm.yml",
    SCHEMAS_ROLE: ".github/workflows/prepare-protocol-schemas.yml",
}


def _fixture(tmp_path: Path, role: str) -> tuple[Any, Any, dict[str, Any]]:
    base_role = "mcpb-release-evidence" if role == SCHEMAS_ROLE else role
    client, verifier, args = _case(tmp_path, base_role)
    args.update(role=role, producer_profile="reusable")
    client.run["path"] = REUSABLE_CALLER
    client.art["name"] = role
    job = client.jobs["jobs"][0]
    display, job_name, attest, upload = _REUSABLE_JOB_NAMES[role]
    job["workflow_name"] = display
    job["name"] = job_name
    steps = [
        dict(name=attest, status="completed", conclusion="success", number=7),
        dict(name=upload, status="completed", conclusion="success", number=8),
    ]
    if role == SCHEMAS_ROLE:
        args["tag"] = "protocol-schemas-v2.0.0"
        package = b"verified sample tarball"
        checksums = f"{hashlib.sha256(package).hexdigest()}  {SCHEMAS_PACKAGE}\n".encode()
        data = _zip(
            [
                (SCHEMAS_PACKAGE, package),
                ("SHA256SUMS.txt", checksums),
                ("sbom.cdx.json", b'{"bomFormat":"CycloneDX"}'),
            ]
        )
        args["downloaded_zip"].write_bytes(data)
        client.art["digest"] = "sha256:" + hashlib.sha256(data).hexdigest()
        client.art["size_in_bytes"] = len(data)
        steps.insert(
            0,
            dict(
                name="Attest Protocol Schemas SLSA build provenance",
                status="completed",
                conclusion="success",
                number=6,
            ),
        )
    if role == "python-dist":
        steps.insert(
            0,
            dict(
                name="Attest Python SLSA build provenance",
                status="completed",
                conclusion="success",
                number=6,
            ),
        )
        steps.append(
            dict(name=upload + "again", status="completed", conclusion="success", number=9)
        )
    job["steps"] = steps
    return client, verifier, args


@pytest.mark.parametrize(
    ("role", "package_count"),
    [
        ("python-dist", 2),
        ("mcpb-release-evidence", 1),
        ("kicad-pcm-release-evidence", 1),
        (SCHEMAS_ROLE, 1),
    ],
)
def test_reusable_signature_and_zip_share_exact_invocation(
    tmp_path: Path, role: str, package_count: int
) -> None:
    client, verifier, args = _fixture(tmp_path, role)
    report = verify_producer_bundle(client, verifier, **args)
    assert report["producerProfile"] == "reusable"
    assert report["producerJobMetadataVerified"] is True
    assert report["artifactArchiveDigestVerified"] is True
    assert report["zipMemberSafetyVerified"] is True
    assert report["signedRunInvocationVerified"] is True
    assert len(report["signedPackages"]) == package_count
    assert {signed["signerWorkflow"] for signed in report["signedPackages"]} == {SIGNERS[role]}
    assert {x["signer"] for x in verifier.calls} == {SIGNERS[role]}
    assert {x["source_ref"] for x in verifier.calls} == {"refs/heads/main"}
    assert report["artifactProducedByThisJobVerified"] is False
    assert report["registryReceiptVerified"] is False
    assert report["exclusiveWriterVerified"] is False
    assert report["publicationAuthorized"] is False
    assert list(tmp_path.iterdir()) == [args["downloaded_zip"]]


@pytest.mark.parametrize("role", ROLES)
def test_reusable_run_must_not_pass_legacy_default(tmp_path: Path, role: str) -> None:
    client, verifier, args = _fixture(tmp_path, role)
    args.pop("producer_profile")
    with pytest.raises(ValueError, match="approved completed main producer|signed-package role"):
        verify_producer_bundle(client, verifier, **args)
    assert verifier.calls == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("wrong_run", "signed SLSA invocation"),
        ("wrong_digest", "signatures do not cover"),
        ("no_signature", "no cryptographically verified"),
        ("wrong_caller", "approved completed main producer"),
        ("wrong_job", "producer job ID"),
        ("wrong_attempt", "producer job ID|approved completed main producer"),
        ("bad_zip_digest", "ZIP differs"),
        ("bad_schema_checksum", "tarball checksum"),
        ("bad_schema_source_tag", "invalid protocol-schemas release tag"),
    ],
)
def test_mismatched_reusable_evidence_fails_closed(
    tmp_path: Path, change: str, expected: str
) -> None:
    client, verifier, args = _fixture(tmp_path, SCHEMAS_ROLE)
    if change in {"wrong_run", "wrong_digest", "no_signature"}:
        verifier.tamper = change
    elif change == "wrong_caller":
        client.run["path"] = ".github/workflows/publish-mcpb.yml"
    elif change == "wrong_job":
        client.jobs["jobs"][0]["name"] = "foreign / prepare"
    elif change == "wrong_attempt":
        client.jobs["jobs"][0]["run_attempt"] = 2
    elif change == "bad_zip_digest":
        client.art["digest"] = "sha256:" + "0" * 64
    elif change == "bad_schema_checksum":
        names = [
            (SCHEMAS_PACKAGE, b"verified sample tarball"),
            ("SHA256SUMS.txt", b"0" * 64 + b"  " + SCHEMAS_PACKAGE.encode() + b"\n"),
            ("sbom.cdx.json", b'{"bomFormat":"CycloneDX"}'),
        ]
        archive = _zip(names)
        args["downloaded_zip"].write_bytes(archive)
        client.art["digest"] = "sha256:" + hashlib.sha256(archive).hexdigest()
        client.art["size_in_bytes"] = len(archive)
    elif change == "bad_schema_source_tag":
        args["tag"] = "mcp-server-v2.0.0"
    with pytest.raises(ValueError, match=expected):
        verify_producer_bundle(client, verifier, **args)
    assert not (tmp_path / "verified").exists()


@pytest.mark.parametrize("profile", ["", "all", "legacy,reusable", False, None])
def test_unknown_profile_refused_without_any_remote_or_signature_call(
    tmp_path: Path, profile: object
) -> None:
    client, verifier, args = _fixture(tmp_path, "mcpb-release-evidence")
    args["producer_profile"] = profile
    with pytest.raises(ValueError, match="unapproved signed producer profile"):
        verify_producer_bundle(client, verifier, **args)
    assert client.jobs["total_count"] == 1
    assert verifier.calls == []


def test_wrong_schema_role_on_mcp_package_is_refused(tmp_path: Path) -> None:
    client, verifier, args = _fixture(tmp_path, "mcpb-release-evidence")
    args["role"] = SCHEMAS_ROLE
    with pytest.raises(ValueError, match="invalid protocol-schemas release tag"):
        verify_producer_bundle(client, verifier, **args)
    assert verifier.calls == []


def _schema_stage_case(tmp_path: Path) -> tuple[Any, Any, dict[str, Any]]:
    client, verifier, args = _fixture(tmp_path, SCHEMAS_ROLE)
    original_verify = verifier.verify

    def verify_sbom(
        *, path: Path, repo: str, sha: str, signer: str, source_ref: str
    ) -> list[dict[str, Any]]:
        signed = original_verify(
            path=path, repo=repo, sha=sha, signer=signer, source_ref=source_ref
        )
        for entry in signed:
            statement = entry["verificationResult"]["statement"]
            statement["predicateType"] = "https://cyclonedx.org/bom"
            statement["predicate"] = {"bomFormat": "CycloneDX"}
        return signed

    verifier.verify_sbom = verify_sbom
    args["tarball_stage"] = TarballStageRequest(
        tmp_path / "bundle", hashlib.sha256(args["downloaded_zip"].read_bytes()).hexdigest()
    )
    return client, verifier, args


def test_schema_bundle_stages_exact_signed_package_and_family_manifest(tmp_path: Path) -> None:
    from scripts.check_release_family_inventory import verify_family

    client, verifier, args = _schema_stage_case(tmp_path)
    result = verify_producer_bundle(client, verifier, **args)
    output = args["tarball_stage"].output
    manifest = output / "manifest.json"
    pin = hashlib.sha256(manifest.read_bytes()).hexdigest()
    assert result["manifestSha256"] == pin
    assert result["schemaSbomAttestationVerified"] is True
    assert result["familyAssetNamesVerified"] is True
    assert result["publicationAuthorized"] is False
    assert result["registryReceiptVerified"] is False
    assert result["exclusiveWriterVerified"] is False
    family = verify_family(manifest, pin, args["tag"], args["source_commit"])
    names = {SCHEMAS_PACKAGE, "protocol-schemas-SHA256SUMS.txt", "protocol-schemas-sbom.cdx.json"}
    assert set(family["assetNames"]) == names
    assert {p.name for p in (output / "assets").iterdir()} == names
    assets = {item["name"]: item for item in json.loads(manifest.read_bytes())["assets"]}
    for name in names:
        assert (
            assets[name]["sha256"]
            == hashlib.sha256((output / "assets" / name).read_bytes()).hexdigest()
        )
    assert assets[SCHEMAS_PACKAGE]["sha256"] == result["signedPackages"][0]["sha256"]


@pytest.mark.parametrize(
    "fault",
    [
        "wrong_pin",
        "missing_pin",
        "wrong_signature",
        "existing_output",
        "wrong_role",
        "sidecar_change",
    ],
)
def test_schema_stage_refuses_unreviewed_or_changed_evidence(tmp_path: Path, fault: str) -> None:
    client, verifier, args = _schema_stage_case(tmp_path)
    output = args["tarball_stage"].output
    if fault == "wrong_pin":
        args["tarball_stage"] = replace(args["tarball_stage"], archive_sha256="0" * 64)
    elif fault == "missing_pin":
        args["tarball_stage"] = replace(args["tarball_stage"], archive_sha256=None)
    elif fault == "wrong_signature":
        verifier.tamper = "wrong_run"
    elif fault == "existing_output":
        output.mkdir()
        (output / "sentinel").write_text("keep")
    elif fault == "wrong_role":
        args["role"] = "mcpb-release-evidence"
    elif fault == "sidecar_change":
        original = verifier.verify

        def mutate(
            *, path: Path, repo: str, sha: str, signer: str, source_ref: str
        ) -> list[dict[str, Any]]:
            signed = original(path=path, repo=repo, sha=sha, signer=signer, source_ref=source_ref)
            (path.parent / "sbom.cdx.json").write_text("changed")
            return signed

        verifier.verify = mutate
    with pytest.raises(ValueError):
        verify_producer_bundle(client, verifier, **args)
    if fault == "existing_output":
        assert list(output.iterdir()) == [output / "sentinel"]
        assert (output / "sentinel").read_text() == "keep"
    else:
        assert not output.exists()


def test_schema_stage_refuses_missing_destination_parent(tmp_path: Path) -> None:
    client, verifier, args = _schema_stage_case(tmp_path)
    args["tarball_stage"] = replace(args["tarball_stage"], output=tmp_path / "missing" / "bundle")
    with pytest.raises(ValueError, match="parent must exist"):
        verify_producer_bundle(client, verifier, **args)
    assert not (tmp_path / "missing").exists()
    assert verifier.calls == []


def test_schema_stage_rejects_archive_replaced_after_independent_pin_check(tmp_path: Path) -> None:
    client, verifier, args = _schema_stage_case(tmp_path)
    original = client.workflow_jobs

    def substitute(repo: str, run_id: int, attempt: int) -> dict[str, Any]:
        package = b"substituted package"
        changed = _zip(
            [
                (SCHEMAS_PACKAGE, package),
                (
                    "SHA256SUMS.txt",
                    f"{hashlib.sha256(package).hexdigest()}  {SCHEMAS_PACKAGE}\n".encode(),
                ),
                ("sbom.cdx.json", b'{"bomFormat":"CycloneDX"}'),
            ]
        )
        args["downloaded_zip"].write_bytes(changed)
        client.art["digest"] = "sha256:" + hashlib.sha256(changed).hexdigest()
        client.art["size_in_bytes"] = len(changed)
        return original(repo, run_id, attempt)

    client.workflow_jobs = substitute
    with pytest.raises(ValueError, match="verified tarball archive differs from independent pin"):
        verify_producer_bundle(client, verifier, **args)
    assert not args["tarball_stage"].output.exists()
    assert verifier.calls == []


def test_schema_stage_preserves_destination_created_during_verification(tmp_path: Path) -> None:
    client, verifier, args = _schema_stage_case(tmp_path)
    output = args["tarball_stage"].output
    original = verifier.verify

    def create_destination(
        *, path: Path, repo: str, sha: str, signer: str, source_ref: str
    ) -> list[dict[str, Any]]:
        result = original(path=path, repo=repo, sha=sha, signer=signer, source_ref=source_ref)
        output.mkdir()
        (output / "sentinel").write_text("keep")
        return result

    verifier.verify = create_destination
    with pytest.raises(ValueError, match="output must not exist"):
        verify_producer_bundle(client, verifier, **args)
    assert list(output.iterdir()) == [output / "sentinel"]
    assert (output / "sentinel").read_text() == "keep"


@pytest.mark.parametrize("invalid_pin", [False, True])
def test_schema_stage_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    invalid_pin: bool,
) -> None:
    import sys

    from scripts import check_signed_draft_producer_bundle as module

    client, verifier, args = _schema_stage_case(tmp_path)
    if invalid_pin:
        args["tarball_stage"] = replace(args["tarball_stage"], archive_sha256="0" * 64)
    command = ["check_signed_draft_producer_bundle"]
    for name, value in args.items():
        if name == "tarball_stage":
            command.extend(
                (
                    "--schema-output",
                    str(value.output),
                    "--archive-sha256",
                    str(value.archive_sha256),
                )
            )
        else:
            command.extend(("--" + name.replace("_", "-"), str(value)))
    monkeypatch.setattr(sys, "argv", command)
    monkeypatch.setattr(module, "JobGitHubCLI", lambda: client)
    monkeypatch.setattr(module, "GitHubAttestationCLI", lambda: verifier)
    if invalid_pin:
        with pytest.raises(SystemExit) as error:
            module.main()
        assert error.value.code == 2
        assert not args["tarball_stage"].output.exists()
    else:
        assert module.main() == 0
        report = json.loads(capsys.readouterr().out)
        assert report["assetCount"] == 3
        assert report["publicationAuthorized"] is False


@pytest.mark.parametrize(
    "fault",
    ["missing", "wrong_run", "wrong_subject", "wrong_predicate", "changed_bom", "no_verifier"],
)
def test_schema_stage_requires_matching_signed_sbom(tmp_path: Path, fault: str) -> None:
    client, verifier, args = _schema_stage_case(tmp_path)
    original = verifier.verify_sbom

    def tamper(
        *, path: Path, repo: str, sha: str, signer: str, source_ref: str
    ) -> list[dict[str, Any]]:
        records = original(path=path, repo=repo, sha=sha, signer=signer, source_ref=source_ref)
        if fault == "missing":
            return []
        result = records[0]["verificationResult"]
        if fault == "wrong_run":
            result["signature"]["certificate"]["runInvocationURI"] += "-wrong"
        elif fault == "wrong_subject":
            result["statement"]["subject"][0]["digest"]["sha256"] = "0" * 64
        elif fault == "wrong_predicate":
            result["statement"]["predicateType"] = "https://slsa.dev/provenance/v1"
        elif fault == "changed_bom":
            result["statement"]["predicate"]["components"] = []
        return records

    if fault == "no_verifier":
        del verifier.verify_sbom
    else:
        verifier.verify_sbom = tamper
    with pytest.raises(ValueError, match="SBOM|sbom"):
        verify_producer_bundle(client, verifier, **args)
    assert not args["tarball_stage"].output.exists()


@pytest.mark.parametrize(
    "raw",
    [
        b'{"bomFormat":"CycloneDX","bomFormat":"CycloneDX"}',
        b'{"bomFormat":"other"}',
        b'{"bomFormat":"CycloneDX","version":NaN}',
    ],
)
def test_schema_sbom_rejects_ambiguous_json(tmp_path: Path, raw: bytes) -> None:
    from scripts.check_signed_draft_asset import verify_reusable_tarball_sbom

    _, verifier, args = _schema_stage_case(tmp_path)
    package = tmp_path / SCHEMAS_PACKAGE
    package.write_bytes(b"signed package")
    sbom = tmp_path / "sbom.cdx.json"
    sbom.write_bytes(raw)
    with pytest.raises(ValueError):
        verify_reusable_tarball_sbom(
            verifier,
            package=package,
            sbom=sbom,
            tag=args["tag"],
            source_commit=args["source_commit"],
            run_id=args["run_id"],
            run_attempt=args["run_attempt"],
            package_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
        )
    assert verifier.calls == []


@pytest.mark.parametrize("pin", [None, "0" * 64])
def test_explicit_schema_stage_without_output_is_rejected(tmp_path: Path, pin: str | None) -> None:
    client, verifier, args = _schema_stage_case(tmp_path)
    args["tarball_stage"] = TarballStageRequest(None, pin)
    with pytest.raises(ValueError, match="tarball staging requires"):
        verify_producer_bundle(client, verifier, **args)
    assert verifier.calls == []
    assert not (tmp_path / "bundle").exists()


NPM_ROLE = "npm-draft-release-evidence"
NPM_PACKAGE = "kicad-mcp-pro-4.5.0.tgz"


def _npm_case(tmp_path: Path) -> tuple[Any, Any, dict[str, Any]]:
    client, verifier, args = _schema_stage_case(tmp_path)
    args.pop("tarball_stage")
    args.update(role=NPM_ROLE, tag="mcp-npm-v4.5.0")
    client.art["name"] = NPM_ROLE
    display, name, attest, upload = _REUSABLE_JOB_NAMES[NPM_ROLE]
    job = client.jobs["jobs"][0]
    job.update(
        workflow_name=display,
        name=name,
        steps=[
            dict(
                name="Attest npm SLSA build provenance",
                status="completed",
                conclusion="success",
                number=6,
            ),
            dict(name=attest, status="completed", conclusion="success", number=7),
            dict(name=upload, status="completed", conclusion="success", number=8),
        ],
    )
    _replace_npm_archive(client, args, b"verified npm tarball")
    return client, verifier, args


def _replace_npm_archive(
    client: CompleteClient,
    args: dict[str, Any],
    package: bytes,
    *,
    checksum: str | None = None,
    extra: bool = False,
) -> None:
    checksum = checksum if checksum is not None else hashlib.sha256(package).hexdigest()
    members = [
        (NPM_PACKAGE, package),
        ("mcp-npm-SHA256SUMS.txt", f"{checksum}  {NPM_PACKAGE}\n".encode()),
        ("mcp-npm-sbom.cdx.json", b'{"bomFormat":"CycloneDX"}'),
    ]
    if extra:
        members.append(("npm-published-digest.json", b"{}"))
    data = _zip(members)
    args["downloaded_zip"].write_bytes(data)
    client.art.update(digest="sha256:" + hashlib.sha256(data).hexdigest(), size_in_bytes=len(data))


def test_npm_prepared_bundle_requires_both_signed_predicates(tmp_path: Path) -> None:
    client, verifier, args = _npm_case(tmp_path)
    result = verify_producer_bundle(client, verifier, **args)
    assert len(verifier.calls) == 2
    assert {call["signer"] for call in verifier.calls} == {".github/workflows/prepare-npm.yml"}
    assert result["signedPackages"][0]["sbomAttestationVerified"] is True
    assert result["registryReceiptVerified"] is False
    assert result["publicationAuthorized"] is False
    assert list(tmp_path.iterdir()) == [args["downloaded_zip"]]


@pytest.mark.parametrize(
    "fault",
    ["legacy", "tag", "checksum", "extra_receipt", "missing_sbom_signature", "wrong_sbom_content"],
)
def test_npm_preparation_rejects_untrusted_evidence(tmp_path: Path, fault: str) -> None:
    client, verifier, args = _npm_case(tmp_path)
    if fault == "legacy":
        args["producer_profile"] = "legacy"
    elif fault == "tag":
        args["tag"] = "mcp-server-v4.5.0"
    elif fault == "checksum":
        _replace_npm_archive(client, args, b"verified npm tarball", checksum="0" * 64)
    elif fault == "extra_receipt":
        _replace_npm_archive(client, args, b"verified npm tarball", extra=True)
    elif fault == "missing_sbom_signature":
        verifier.verify_sbom = lambda **kwargs: []
    else:
        original = verifier.verify_sbom

        def wrong_bom(
            *, path: Path, repo: str, sha: str, signer: str, source_ref: str
        ) -> list[dict[str, Any]]:
            records = original(path=path, repo=repo, sha=sha, signer=signer, source_ref=source_ref)
            records[0]["verificationResult"]["statement"]["predicate"]["components"] = []
            return records

        verifier.verify_sbom = wrong_bom
    with pytest.raises(ValueError):
        verify_producer_bundle(client, verifier, **args)
    if fault in {"legacy", "tag", "checksum", "extra_receipt"}:
        assert verifier.calls == []
    assert list(tmp_path.iterdir()) == [args["downloaded_zip"]]


@pytest.mark.parametrize(
    "fault", [None, "wrong_digest", "wrong_version", "wrong_bytes", "missing", "changed_sidecar"]
)
def test_npm_stage_requires_independent_registry_readback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fault: str | None,
) -> None:
    import subprocess
    import sys

    from scripts import check_signed_draft_producer_bundle as module
    from scripts.check_release_family_inventory import verify_family

    client, verifier, args = _npm_case(tmp_path)
    output = tmp_path / "bundle"
    args["tarball_stage"] = TarballStageRequest(
        output, hashlib.sha256(args["downloaded_zip"].read_bytes()).hexdigest(), kind="npm"
    )
    calls = []

    def registry(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        assert command[1].endswith("/scripts/verify-npm-release.mjs")
        assert command[command.index("--package") + 1] == "kicad-mcp-pro"
        assert command[command.index("--version") + 1] == "4.5.0"
        checksums = Path(command[command.index("--checksums") + 1])
        readback = Path(command[command.index("--output-dir") + 1])
        assert not readback.exists()
        if fault == "missing":
            raise subprocess.CalledProcessError(1, command)
        package = (checksums.parent / NPM_PACKAGE).read_bytes()
        readback.mkdir()
        (readback / NPM_PACKAGE).write_bytes(b"wrong" if fault == "wrong_bytes" else package)
        receipt = {
            "package": "kicad-mcp-pro",
            "version": "4.5.0",
            "tarball": "https://registry.npmjs.org/kicad-mcp-pro/-/kicad-mcp-pro-4.5.0.tgz",
            "sha256": hashlib.sha256(package).hexdigest(),
        }
        if fault == "wrong_digest":
            receipt["sha256"] = "0" * 64
        elif fault == "wrong_version":
            receipt["version"] = "9.9.9"
        elif fault == "changed_sidecar":
            (checksums.parent / "mcp-npm-sbom.cdx.json").write_text("changed")
        (readback / "npm-published-digest.json").write_text(json.dumps(receipt, indent=2) + "\n")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(module.subprocess, "run", registry)
    monkeypatch.setattr(module.shutil, "which", lambda name: "/usr/bin/node")
    if fault is not None:
        with pytest.raises(ValueError):
            verify_producer_bundle(client, verifier, **args)
        assert not output.exists()
    else:
        command = ["check_signed_draft_producer_bundle"]
        for name, value in args.items():
            if name == "tarball_stage":
                command.extend(
                    (
                        "--npm-output",
                        str(value.output),
                        "--archive-sha256",
                        str(value.archive_sha256),
                    )
                )
            else:
                command.extend(("--" + name.replace("_", "-"), str(value)))
        monkeypatch.setattr(sys, "argv", command)
        monkeypatch.setattr(module, "JobGitHubCLI", lambda: client)
        monkeypatch.setattr(module, "GitHubAttestationCLI", lambda: verifier)
        assert module.main() == 0
        report = json.loads(capsys.readouterr().out)
        assert report["registryReceiptVerified"] is True
        assert report["publicationAuthorized"] is False
        assert report["assetCount"] == 4
        family = verify_family(
            output / "manifest.json",
            str(report["manifestSha256"]),
            args["tag"],
            args["source_commit"],
        )
        assert set(family["assetNames"]) == {
            NPM_PACKAGE,
            "mcp-npm-SHA256SUMS.txt",
            "mcp-npm-sbom.cdx.json",
            "npm-published-digest.json",
        }
        assert (output / "assets" / NPM_PACKAGE).read_bytes() == b"verified npm tarball"
    assert len(calls) == 1
