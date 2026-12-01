"""Release preparation stays separate; publishing requires verified CI + PR merge.

Production publication is never exercised by this test module.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _workflow(name: str) -> dict:
    # PyYAML 1.1 treats the Actions `on` keyword as boolean True.
    workflow = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
    workflow["on"] = workflow.pop(True)
    return workflow


def test_daily_prepare_never_creates_releases() -> None:
    workflow = _workflow("release-please.yml")
    events = workflow["on"]
    assert set(events) == {"schedule", "workflow_dispatch"}
    assert events["schedule"] == [{"cron": "37 3 * * *"}]
    assert events["workflow_dispatch"] is None
    job = workflow["jobs"]["prepare"]
    assert "github.ref == 'refs/heads/main'" in job["if"]
    owner = _workflow("publish-release.yml")
    steps = owner["jobs"]["release"]["steps"]
    action = next(
        step for step in steps if "googleapis/release-please-action@" in step.get("uses", "")
    )
    assert action["with"]["skip-github-release"] is True
    assert "skip-github-pull-request" not in action["with"]
    assert any(step.get("id") == "release-pr-branch" for step in steps)
    assert any(
        "scripts/sync_release_artifacts.py --write" in str(step)
        for step in owner["jobs"]["generate"]["steps"]
    )


def test_publish_is_called_only_by_trusted_ci_or_manual_recovery() -> None:
    workflow = _workflow("publish-release.yml")
    events = workflow["on"]
    assert set(events) == {"workflow_dispatch", "workflow_call"}
    assert events["workflow_dispatch"]["inputs"]["operation"]["default"] == "publish"
    assert events["workflow_call"]["secrets"] == {
        "OASLANANKA_OPS_APP_PRIVATE_KEY": {"required": True}
    }
    assert events["workflow_call"]["inputs"]["operation"]["default"] == "publish"
    assert workflow["concurrency"]["cancel-in-progress"] is False
    assert workflow["concurrency"]["group"] == "publish-release-${{ github.repository }}"
    # Keep older pending releases instead of silently replacing them.
    assert workflow["concurrency"]["queue"] == "max"
    assert "workflow_run" not in events
    assert "push" not in events
    assert "schedule" not in events

    ci = _workflow("ci.yml")
    caller = ci["jobs"]["auto-publish-reviewed-release"]
    assert caller["needs"] == ["required-pr-gate", "sonarcloud"]
    # On main, release-readiness is intentionally skipped. Without an
    # explicit always(), GitHub's implicit success() prevents invocation
    # despite the direct Required PR Gate and SonarCloud jobs succeeding.
    assert caller["if"].lstrip().startswith("always() &&")
    assert "github.event_name == 'push'" in caller["if"]
    assert "github.ref == 'refs/heads/main'" in caller["if"]
    assert "needs.required-pr-gate.result == 'success'" in caller["if"]
    assert "needs.sonarcloud.result == 'success'" in caller["if"]
    assert caller["uses"] == "./.github/workflows/publish-release.yml"
    assert caller["with"] == {"operation": "publish"}
    assert caller["secrets"] == {
        "OASLANANKA_OPS_APP_PRIVATE_KEY": "${{ secrets.OASLANANKA_OPS_APP_PRIVATE_KEY }}"
    }
    assert caller["permissions"] == {
        "contents": "read",
        "pull-requests": "read",
        "actions": "read",
        "attestations": "read",
    }


def test_publish_requires_exact_reviewed_release_merge_before_minting_token() -> None:
    workflow = _workflow("publish-release.yml")
    authorize = workflow["jobs"]["authorize"]
    checkout, gate = authorize["steps"]
    condition = authorize["if"]
    assert "github.event_name == 'push'" in condition
    assert "github.event_name == 'workflow_dispatch'" in condition
    assert "github.ref == 'refs/heads/main'" in condition
    assert checkout["with"] == {"ref": "$" + "{{ github.sha }}", "persist-credentials": False}
    assert gate["env"]["SOURCE_SHA"] == "$" + "{{ github.sha }}"
    assert gate["env"]["ACTOR"] == "$" + "{{ github.actor }}"
    assert gate["env"]["TRIGGERING_ACTOR"] == "$" + "{{ github.triggering_actor }}"
    assert gate["run"] == "python3 -I scripts/release_operation_gate.py publish"
    assert authorize["permissions"] == {"contents": "read", "pull-requests": "read"}
    assert not any("create-github-app-token" in str(step) for step in authorize["steps"])

    publish = workflow["jobs"]["publish"]
    assert publish["needs"] == "authorize"
    assert publish["if"] == "needs.authorize.outputs.approved == 'true'"
    assert authorize["outputs"]["approved"] == "${{ steps.gate.outputs.approved }}"
    assert any(
        "actions/create-github-app-token@" in step.get("uses", "") for step in publish["steps"]
    )
    assert not any("actions/checkout@" in str(step) for step in publish["steps"])


def test_publish_action_does_not_create_release_pr_or_sync_artifacts() -> None:
    job = _workflow("publish-release.yml")["jobs"]["publish"]
    action = next(
        step for step in job["steps"] if "googleapis/release-please-action@" in step.get("uses", "")
    )
    assert action["with"]["skip-github-pull-request"] is True
    assert action["with"]["skip-github-release"] is False
    assert not any("sync_release_artifacts.py" in str(step) for step in job["steps"])


def test_publish_and_prepare_use_short_lived_pinned_github_app_actions() -> None:
    for filename, jobname in (
        ("publish-release.yml", "release"),
        ("publish-release.yml", "publish"),
    ):
        steps = _workflow(filename)["jobs"][jobname]["steps"]
        token = next(step for step in steps if step.get("id") == "release-app-token")
        assert token["uses"].startswith("actions/create-github-app-token@")
        assert len(token["uses"].split("@", 1)[1]) == 40
        release = next(
            step for step in steps if "googleapis/release-please-action@" in step.get("uses", "")
        )
        assert len(release["uses"].split("@", 1)[1]) == 40
        assert "steps.release-app-token.outputs.token" in release["with"]["token"]
        assert release["with"]["config-file"] == "release-please-config.json"
        assert release["with"]["manifest-file"] == ".release-please-manifest.json"


def test_release_attestation_documentation_distinguishes_publisher_and_sbom() -> None:
    documentation = (ROOT.parents[1] / "docs" / "security" / "release-integrity.md").read_text(
        encoding="utf-8"
    )
    assert "--predicate-type https://cyclonedx.org/bom" in documentation
    assert "verify-pypi-provenance" in documentation
    assert "--publisher-environment pypi" in documentation
    assert "**not** SLSA build" in documentation
    assert "python -m sigstore verify identity " + chr(92) not in documentation


def test_release_pr_generation_and_writer_use_separate_jobs() -> None:
    jobs = _workflow("publish-release.yml")["jobs"]
    producer = jobs["generate"]
    writer = jobs["sync"]
    assert producer["needs"] == "release"
    assert producer["permissions"] == {"contents": "read"}
    assert not producer.get("environment")
    assert "secrets." not in str(producer)
    assert "create-github-app-token" not in str(producer)
    assert "scripts/sync_release_artifacts.py --write" in str(producer)
    assert writer["needs"] == ["authorize-prepare", "release", "generate"]
    assert "scripts/sync_release_artifacts.py --write" not in str(writer)
    assert "git apply --cached" in str(writer)
    assert "check_release_sync_delta.py" in str(writer)
    assert "git commit-tree" in str(writer)
    assert "git push" in str(writer)
    assert writer["steps"][0]["with"]["ref"] == "${{ github.sha }}"


def test_release_preparation_routes_through_existing_serialized_owner() -> None:
    caller = _workflow("release-please.yml")
    assert set(caller["jobs"]) == {"prepare"}
    prepare = caller["jobs"]["prepare"]
    assert prepare["uses"] == "./.github/workflows/publish-release.yml"
    assert prepare["with"] == {"operation": "prepare"}
    assert prepare["permissions"] == {
        "contents": "read",
        "pull-requests": "read",
        "actions": "read",
        "attestations": "read",
    }
    assert prepare["secrets"] == {
        "OASLANANKA_OPS_APP_PRIVATE_KEY": "${{ secrets.OASLANANKA_OPS_APP_PRIVATE_KEY }}"
    }
    owner = _workflow("publish-release.yml")
    assert owner["concurrency"]["queue"] == "max"
    assert owner["concurrency"]["cancel-in-progress"] is False
    jobs = owner["jobs"]
    assert "inputs.operation == 'prepare'" in jobs["authorize-prepare"]["if"]
    assert "inputs.operation == 'prepare'" not in jobs["authorize"]["if"]
    assert jobs["release"]["needs"] == "authorize-prepare"
    assert jobs["release"]["if"] == "needs.authorize-prepare.outputs.approved == 'true'"
    assert jobs["sync"]["needs"] == ["authorize-prepare", "release", "generate"]
    assert jobs["sync"]["if"] == (
        "needs.authorize-prepare.outputs.approved == 'true' "
        "&& needs.generate.outputs.changed == 'true'"
    )


def test_prepare_uses_reviewed_gate_on_exact_source() -> None:
    checkout, gate = _workflow("publish-release.yml")["jobs"]["authorize-prepare"]["steps"]
    assert checkout["with"] == {"ref": "$" + "{{ github.sha }}", "persist-credentials": False}
    assert gate["env"]["SOURCE_SHA"] == "$" + "{{ github.sha }}"
    assert gate["env"]["WORKFLOW_REF"] == "$" + "{{ github.workflow_ref }}"
    assert gate["run"] == "python3 -I scripts/release_operation_gate.py prepare"


def test_owner_server_inspection_cannot_authorize_publication() -> None:
    owner = _workflow("publish-release.yml")
    inputs = owner["on"]["workflow_dispatch"]["inputs"]
    assert inputs["operation"]["options"] == [
        "publish",
        "inspect-server",
        "inspect-tarball",
        "inspect-registry",
    ]
    assert inputs["operation"]["default"] == "publish"
    fields = {
        "server_tag",
        "preparation_run_id",
        "preparation_run_attempt",
        "bundle_artifact_id",
        "bundle_archive_sha256",
        "bundle_manifest_sha256",
        "producer_job_id",
        "draft_release_id",
    }
    assert set(inputs) == {"operation", *fields}
    for field in fields:
        assert inputs[field]["required"] is False
        assert inputs[field]["type"] == "string"
        assert f"(inputs.{field} == '')" in owner["jobs"]["authorize"]["if"]
    job = owner["jobs"]["inspect-server"]
    condition = job["if"]
    for check in (
        "inputs.operation == 'inspect-server'",
        "github.event_name == 'workflow_dispatch'",
        "github.repository == 'oaslananka/kicad-mcp-pro'",
        "github.ref == 'refs/heads/main'",
        "github.workflow_sha == github.sha",
        "github.actor == 'oaslananka'",
        "github.triggering_actor == 'oaslananka'",
        "github.workflow_ref == format(",
    ):
        assert check in condition
    assert job["permissions"] == {"contents": "read", "actions": "read", "attestations": "read"}
    assert job["steps"][0]["with"]["persist-credentials"] is False
    assert "scripts.inspect_owner_server_bundle" in job["steps"][-1]["run"]
    assert "create-github-app-token" not in str(job)
    assert "execute-uploads" not in str(job)
    assert owner["jobs"]["publish"]["needs"] == "authorize"
    assert "inspect-server" not in owner["jobs"]["publish"]["if"]
    assert "inputs.operation == 'inspect-tarball'" in condition
    assert "scripts.inspect_owner_tarball_bundle" in job["steps"][-1]["run"]
    assert "inspect-tarball" not in owner["jobs"]["publish"]["if"]
    assert "inputs.operation == 'inspect-registry'" in condition
    assert "scripts.inspect_owner_registry_bundle" in job["steps"][-1]["run"]
    assert "inspect-registry" not in owner["jobs"]["publish"]["if"]
    assert "id-token" not in job["permissions"]
    assert "--job-id" in job["steps"][-1]["run"]


def test_all_owner_callers_supply_exact_reusable_read_permissions() -> None:
    owner = _workflow("publish-release.yml")
    permissions = dict(owner["permissions"])
    for job in owner["jobs"].values():
        for scope, access in job.get("permissions", {}).items():
            assert access == "read"
            permissions[scope] = access
    assert permissions == {
        "contents": "read",
        "pull-requests": "read",
        "actions": "read",
        "attestations": "read",
    }
    callers = []
    for path in ROOT.glob("*.yml"):
        workflow = _workflow(path.name)
        for name, job in workflow["jobs"].items():
            if job.get("uses") == "./.github/workflows/publish-release.yml":
                callers.append((path.name, name))
                assert job["permissions"] == permissions
    assert set(callers) == {
        ("ci.yml", "auto-publish-reviewed-release"),
        ("release-please.yml", "prepare"),
        ("uv-dependency-submission.yml", "submit-uv-lock"),
    }


@pytest.mark.skipif(os.name == "nt", reason="Ubuntu shell-only release freshness gate")
@pytest.mark.parametrize("conditional", [False, True])
@pytest.mark.parametrize(
    ("response", "expected", "accepted"),
    [
        ("a" * 40, "a" * 40, True),
        ("b" * 40, "a" * 40, False),
        ("denied", "a" * 40, False),
        ("", "a" * 40, False),
        ("a" * 40, "invalid", False),
    ],
)
def test_publication_rechecks_main_after_token_mint_before_release_action(
    tmp_path: Path, response: str, expected: str, accepted: bool, conditional: bool
) -> None:
    steps = _workflow("publish-release.yml")["jobs"]["publish"]["steps"]
    guard = next(
        step
        for step in steps
        if step.get("name") == "Recheck current main before release publication"
    )
    mint = next(step for step in steps if step.get("id") == "release-app-token")
    publish = next(
        step for step in steps if step.get("name") == "Publish merged Release Please versions"
    )
    assert steps.index(mint) < steps.index(guard) < steps.index(publish)
    authorize = _workflow("publish-release.yml")["jobs"]["authorize"]["steps"][-1]
    assert guard["env"]["GH_TOKEN"] == authorize["env"]["GH_TOKEN"]
    mock = tmp_path / "gh"
    mock.write_text(
        "#!/bin/sh\n"
        '[ "$*" = "api repos/oaslananka/kicad-mcp-pro/git/ref/heads/main '
        '--jq .object.sha" ] || exit 77\n'
        '[ "$MOCK_RESPONSE" != denied ] || exit 1\n'
        'printf "%s\\n" "$MOCK_RESPONSE"\n',
        encoding="utf-8",
    )
    mock.chmod(0o755)
    script = guard["run"]
    if conditional:
        script = "verify() {\n" + script + "\n}\nif verify; then exit 0; else exit 1; fi"
    result = subprocess.run(
        ["/bin/bash", "-euo", "pipefail", "-c", script],
        env={
            **os.environ,
            "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
            "REPOSITORY_NAME": "oaslananka/kicad-mcp-pro",
            "APPROVED_SOURCE": expected,
            "MOCK_RESPONSE": response,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert (result.returncode == 0) is accepted, result.stderr
