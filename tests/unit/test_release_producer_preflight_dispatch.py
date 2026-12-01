"""The opt-in family draft producer caller never publishes a Release (#1179)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/draft-producer-preflight.yml"
SOURCE = "a" * 40


def _config() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_only_manual_nonpublishing_dispatch_and_minimal_permissions() -> None:
    config = _config()
    assert set(config[True]) == {"workflow_dispatch"}
    inputs = config[True]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {
        "server_tag",
        "schemas_tag",
        "source_commit",
        "npm_tag",
        "include_npm",
        "include_container",
        "include_registry",
    }
    for name in ("source_commit",):
        assert inputs[name]["required"] is True
        assert inputs[name]["type"] == "string"
    for name in ("server_tag", "schemas_tag", "npm_tag"):
        assert inputs[name]["required"] is False
        assert inputs[name]["type"] == "string"
    for name in ("include_npm", "include_container", "include_registry"):
        assert inputs[name]["type"] == "boolean"
        assert inputs[name]["required"] is False
        assert inputs[name]["default"] is False
    assert config["permissions"] == {"contents": "read"}
    assert config["concurrency"]["cancel-in-progress"] is False
    assert "source_commit" in config["concurrency"]["group"]
    source = config["jobs"]["source"]
    assert "github.ref == 'refs/heads/main'" in source["if"]
    assert "github.repository == 'oaslananka/kicad-mcp-pro'" in source["if"]
    assert source["permissions"] == {"contents": "read"}
    text = WORKFLOW.read_text(encoding="utf-8").lower()
    for forbidden in ("gh release", "npm publish", "uv publish", "gh api -x", "create-release"):
        assert forbidden not in text


@pytest.mark.parametrize(
    ("name", "workflow", "tag_input"),
    [
        ("python", "prepare-python.yml", "server_tag"),
        ("mcpb", "prepare-mcpb.yml", "server_tag"),
        ("pcm", "prepare-kicad-pcm.yml", "server_tag"),
        ("schemas", "prepare-protocol-schemas.yml", "schemas_tag"),
    ],
)
def test_reusable_producers_share_same_verified_source(
    name: str, workflow: str, tag_input: str
) -> None:
    job = _config()["jobs"][name]
    assert job["needs"] == "source"
    assert job["if"] == f"inputs.{tag_input} != ''"
    assert job["uses"] == f"./.github/workflows/{workflow}"
    assert job["permissions"] == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
        "artifact-metadata": "write",
    }
    assert job["with"]["tag"] == "$" + "{{ inputs." + tag_input + " }}"
    assert job["with"]["source_commit"] == "$" + "{{ inputs.source_commit }}"


@pytest.mark.parametrize(
    ("name", "workflow", "tag_input", "flag"),
    [
        ("npm", "prepare-npm.yml", "npm_tag", "include_npm"),
        ("container", "prepare-mcp-container.yml", "server_tag", "include_container"),
        ("registry", "prepare-mcp-registry.yml", "server_tag", "include_registry"),
    ],
)
def test_new_producers_are_opt_in_and_bound_to_same_source(
    name: str, workflow: str, tag_input: str, flag: str
) -> None:
    job = _config()["jobs"][name]
    assert job["needs"] == "source"
    assert job["uses"] == f"./.github/workflows/{workflow}"
    assert job["if"] == f"inputs.{flag} == true"
    assert job["with"] == {
        "tag": "$" + "{{ inputs." + tag_input + " }}",
        "source_commit": "$" + "{{ inputs.source_commit }}",
    }
    assert job["permissions"] == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
        "artifact-metadata": "write",
    }
    assert "secrets" not in job


def test_optional_sources_checked_before_any_optional_build() -> None:
    source = _config()["jobs"]["source"]
    script = source["steps"][1]["run"]
    environment = source["steps"][1]["env"]
    for flag in ("NPM", "CONTAINER", "REGISTRY"):
        assert environment[f"INCLUDE_{flag}"] == "$" + "{{ inputs.include_" + flag.lower() + " }}"
        assert f"$INCLUDE_{flag}" in script
    for key in ("NPM_TAG",):
        assert environment[key] == "$" + "{{ inputs." + key.lower() + " }}"
        assert ("refs/tags/$" + key + "^{commit}") in script
    assert "packages/mcp-npm/package.json" in script


def _source_script() -> str:
    steps = _config()["jobs"]["source"]["steps"]
    checkout = steps[0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["persist-credentials"] is False
    return steps[1]["run"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX Bash fixture; job runs on Ubuntu")
@pytest.mark.parametrize(
    ("sha_ok", "server_tag", "schemas_tag", "server_exists", "schemas_exists", "succeeds"),
    [
        (True, "mcp-server-v4.5.0", "protocol-schemas-v2.0.0", True, True, True),
        (False, "mcp-server-v4.5.0", "protocol-schemas-v2.0.0", True, True, False),
        (True, "mcp-server-v../4.5.0", "protocol-schemas-v2.0.0", True, True, False),
        (True, "mcp-server-v4.5.0", "protocol-schemas-vX.Y.Z", True, True, False),
        (True, "mcp-server-v4.5.0", "protocol-schemas-v2.0.0", False, True, False),
        (True, "mcp-server-v4.5.0", "protocol-schemas-v2.0.0", True, False, False),
    ],
)
def test_no_missing_tag_can_be_substituted_by_a_same_named_branch(
    tmp_path: Path,
    sha_ok: bool,
    server_tag: str,
    schemas_tag: str,
    server_exists: bool,
    schemas_exists: bool,
    succeeds: bool,
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    git = fake_bin / "git"
    git.write_text(
        '#!/bin/sh\ncase "$*" in\n'
        ' "rev-parse HEAD") echo ' + SOURCE + ";;\n"
        ' "rev-list -n 1 refs/tags/mcp-server-v4.5.0^{commit}") '
        '[ "$SERVER_EXISTS" = yes ] || exit 91; echo ' + SOURCE + ";;\n"
        ' "rev-list -n 1 refs/tags/protocol-schemas-v2.0.0^{commit}") '
        '[ "$SCHEMAS_EXISTS" = yes ] || exit 91; echo ' + SOURCE + ";;\n"
        " *) exit 91;;\nesac\n",
        encoding="utf-8",
    )
    python = fake_bin / "python3"
    python.write_text(
        '#!/bin/sh\ncase "$*" in\n'
        " *pyproject.toml*) echo 4.5.0;;\n"
        " *protocol-schemas/package.json*) echo 2.0.0;;\n"
        " *) exit 91;;\nesac\n",
        encoding="utf-8",
    )
    git.chmod(0o755)
    python.chmod(0o755)
    env = {
        **os.environ,
        "PATH": str(fake_bin) + os.pathsep + os.environ["PATH"],
        "EXPECTED_SHA": SOURCE if sha_ok else "b" * 40,
        "SERVER_TAG": server_tag,
        "SCHEMAS_TAG": schemas_tag,
        "CALLER_SHA": SOURCE,
        "CALLER_REF": "refs/heads/main",
        "SERVER_EXISTS": "yes" if server_exists else "no",
        "SCHEMAS_EXISTS": "yes" if schemas_exists else "no",
        "INCLUDE_NPM": "false",
        "INCLUDE_CONTAINER": "false",
        "INCLUDE_REGISTRY": "false",
        "NPM_TAG": "",
    }
    proc = subprocess.run(
        ["/bin/bash", "-euo", "pipefail", "-c", _source_script()],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (proc.returncode == 0) is succeeds, proc.stderr


def test_source_fails_closed_without_producer_or_release_mutations() -> None:
    script = _source_script()
    assert "refs/tags/$SERVER_TAG^{commit}" in script
    assert "refs/tags/$SCHEMAS_TAG^{commit}" in script
    assert '[[ "$CALLER_SHA" == "$EXPECTED_SHA" ]] || exit 1' in script
    assert '[[ "$(git rev-parse HEAD)" == "$EXPECTED_SHA" ]] || exit 1' in script
    assert '[[ "$schemas_sha" == "$EXPECTED_SHA" ]] || exit 1' in script


@pytest.mark.skipif(os.name == "nt", reason="POSIX Bash fixture; source job runs on Ubuntu")
@pytest.mark.parametrize(
    ("overrides", "succeeds"),
    [
        ({}, True),
        ({"SCHEMAS_TAG": ""}, True),
        ({"SERVER_TAG": ""}, True),
        ({"SERVER_TAG": "", "SCHEMAS_TAG": ""}, False),
        ({"SERVER_TAG": "", "INCLUDE_CONTAINER": "true"}, False),
        ({"SERVER_TAG": "", "INCLUDE_REGISTRY": "true"}, False),
        ({"SERVER_TAG": "", "INCLUDE_NPM": "true", "NPM_TAG": "mcp-npm-v4.5.0"}, False),
        ({"SCHEMAS_TAG": "", "INCLUDE_NPM": "true", "NPM_TAG": "mcp-npm-v4.5.0"}, True),
        ({"SCHEMAS_TAG": "protocol-schemas-v2.0.1"}, False),
        ({"INCLUDE_NPM": "true", "NPM_TAG": "mcp-npm-v4.5.0"}, True),
        ({"INCLUDE_CONTAINER": "TRUE"}, False),
        ({"INCLUDE_REGISTRY": "yes"}, False),
    ],
)
def test_optional_family_tag_identity_and_cost_flags_fail_closed(
    tmp_path: Path, overrides: dict[str, str], succeeds: bool
) -> None:
    mock_bin = tmp_path / "bin"
    mock_bin.mkdir()
    git = mock_bin / "git"
    git.write_text(
        '#!/bin/sh\ncase "$*" in\n'
        ' "rev-parse HEAD") echo ' + SOURCE + ";;\n"
        ' "rev-list -n 1 refs/tags/mcp-server-v4.5.0^{commit}") echo ' + SOURCE + ";;\n"
        ' "rev-list -n 1 refs/tags/protocol-schemas-v2.0.0^{commit}") echo ' + SOURCE + ";;\n"
        ' "rev-list -n 1 refs/tags/mcp-npm-v4.5.0^{commit}") echo "$NPM_SOURCE";;\n'
        " *) exit 91;;\nesac\n",
        encoding="utf-8",
    )
    python = mock_bin / "python3"
    python.write_text(
        '#!/bin/sh\ncase "$*" in\n'
        " *mcp-npm/package.json*) echo 4.5.0;;\n"
        " *pyproject.toml*) echo 4.5.0;;\n"
        " *protocol-schemas/package.json*) echo 2.0.0;;\n"
        " *) exit 91;;\nesac\n",
        encoding="utf-8",
    )
    git.chmod(0o755)
    python.chmod(0o755)
    env = {
        **os.environ,
        "PATH": str(mock_bin) + os.pathsep + os.environ["PATH"],
        "EXPECTED_SHA": SOURCE,
        "SERVER_TAG": "mcp-server-v4.5.0",
        "SCHEMAS_TAG": "protocol-schemas-v2.0.0",
        "CALLER_REF": "refs/heads/main",
        "CALLER_SHA": SOURCE,
        "INCLUDE_NPM": "false",
        "INCLUDE_CONTAINER": "false",
        "INCLUDE_REGISTRY": "false",
        "NPM_TAG": "",
        "NPM_SOURCE": SOURCE,
        **overrides,
    }
    proc = subprocess.run(
        ["/bin/bash", "-euo", "pipefail", "-c", _source_script()],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (proc.returncode == 0) is succeeds, proc.stderr


@pytest.mark.parametrize(
    ("filename", "job", "roles"),
    [
        ("prepare-python.yml", "build", ("python-dist", "python-release-evidence")),
        ("prepare-mcpb.yml", "prepare", ("mcpb-release-evidence",)),
        ("prepare-kicad-pcm.yml", "prepare", ("kicad-pcm-release-evidence",)),
        ("prepare-protocol-schemas.yml", "prepare", ("protocol-schemas-release-evidence",)),
        ("prepare-npm.yml", "prepare", ("npm-draft-release-evidence",)),
        ("prepare-mcp-container.yml", "prepare", ("container-build-source-evidence",)),
        ("prepare-mcp-registry.yml", "prepare", ("mcp-registry-draft-evidence",)),
    ],
)
def test_producer_exports_exact_upload_id_and_digest(filename, job, roles) -> None:
    document = yaml.safe_load((ROOT / ".github/workflows" / filename).read_text())
    outputs = document[True]["workflow_call"]["outputs"]
    producer = document["jobs"][job]
    expected = {}
    for role in roles:
        upload = next(
            step for step in producer["steps"] if step.get("with", {}).get("name") == role
        )
        assert upload["uses"].startswith("actions/upload-artifact@")
        assert upload["with"]["if-no-files-found"] == "error"
        for field in ("id", "digest"):
            key = f"{role}-{field}"
            expected[key] = f"${{{{ steps.{upload['id']}.outputs.artifact-{field} }}}}"
            assert outputs[key]["value"] == f"${{{{ jobs.{job}.outputs.{key} }}}}"
    assert producer["outputs"] == expected
    assert set(outputs) == set(expected)
    assert producer["permissions"]["contents"] == "read"


def test_readonly_receipt_collector_consumes_all_selected_producers() -> None:
    job = _config()["jobs"]["bind-producers"]
    assert set(job["needs"]) == {
        "source",
        "python",
        "mcpb",
        "pcm",
        "schemas",
        "npm",
        "container",
        "registry",
    }
    assert job["if"] == "always() && needs.source.result == 'success'"
    assert job["permissions"] == {"contents": "read", "actions": "read", "attestations": "read"}
    assert job["steps"][0]["with"]["persist-credentials"] is False
    bind = next(step for step in job["steps"] if step.get("id") == "bind")
    assert "scripts.check_producer_output_receipts" in bind["run"]
    assert bind["env"]["PRODUCER_NEEDS"] == "$" + "{{ toJSON(needs) }}"
    assert "scripts.prepare_owner_server_assets" in bind["run"]
    assert bind["env"]["RUN_ATTEMPT"] == "$" + "{{ github.run_attempt }}"
    assert bind["env"]["SERVER_TAG"] == "$" + "{{ inputs.server_tag }}"
    store = next(step for step in job["steps"] if step.get("id") == "store-server")
    assert store["id"] == "store-server"
    summary = job["steps"][-1]
    assert summary["if"] == "inputs.server_tag != ''"
    assert "GITHUB_STEP_SUMMARY" in summary["run"]
    assert "producer_artifact_id" in summary["run"]
    assert "producer_archive_sha256" in summary["run"]
    assert "select(length == 1)" in summary["run"]
    assert "not activated" in summary["run"]
    assert "inspect-server" in summary["run"]
    assert "steps.store-server.outputs.artifact-id" in summary["env"]["ARTIFACT_ID"]
    assert store["if"] == "inputs.server_tag != ''"
    assert store["with"]["name"] == "owner-server-preparation"
    assert store["with"]["if-no-files-found"] == "error"
    assert job["outputs"] == {
        "server-manifest-sha256": "$" + "{{ steps.bind.outputs.server-manifest-sha256 }}",
        "server-bundle-id": "$" + "{{ steps.store-server.outputs.artifact-id }}",
        "server-bundle-digest": "$" + "{{ steps.store-server.outputs.artifact-digest }}",
    }
