"""Release preparation stays separate; publishing requires verified CI + PR merge.

Production publication is never exercised by this test module.
"""

from __future__ import annotations

import json
import os
import shutil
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


def run_owner_shell(
    tmp_path: Path, job: str, step: int, variables: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """Exercise reviewed owner shell with fixture-only environment and no live gh."""
    allowed = {
        ("authorize", 0),
        ("authorize-prepare", 0),
        ("authorize-dependencies", 0),
        ("submit-dependencies", -1),
    }
    if (job, step) not in allowed:
        raise ValueError("unreviewed release shell fixture")
    shell = shutil.which("bash")
    if shell is None:
        pytest.skip("Bash is not installed on this platform")
    jq = shutil.which("jq")
    if jq is None:
        pytest.skip("jq is not installed on this platform")
    command = _workflow("publish-release.yml")["jobs"][job]["steps"][step]["run"]
    # Never inherit credential, startup-script or CLI configuration variables.
    # All network CLI calls must hit the test's own stub, including accidental
    # calls from the manual recovery gate.
    gh = tmp_path / "gh"
    if not gh.exists():
        gh.write_text("#!/bin/sh\\nexit 97\\n", encoding="utf-8")
        gh.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    environment = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    environment.update(variables)
    environment.update(
        {
            "HOME": str(home),
            "GH_CONFIG_DIR": str(home),
            "PATH": os.pathsep.join(
                (str(tmp_path), str(Path(shell).parent), str(Path(jq).parent), os.defpath)
            ),
            "LC_ALL": "C",
        }
    )
    if any(key in environment for key in ("GH_TOKEN", "GITHUB_TOKEN", "BASH_ENV", "ENV")):
        raise ValueError("credential or startup environment is not a test input")
    return subprocess.run(
        [shell, "-e", "-o", "pipefail", "-c", command],
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )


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
    assert events["workflow_dispatch"] is None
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
    assert caller["permissions"] == {"contents": "read", "pull-requests": "read"}


def test_publish_requires_exact_reviewed_release_merge_before_minting_token() -> None:
    workflow = _workflow("publish-release.yml")
    authorize = workflow["jobs"]["authorize"]
    gate = authorize["steps"][0]
    condition = authorize["if"]
    shell = gate["run"]
    assert "github.event_name == 'push'" in condition
    assert "github.event_name == 'workflow_dispatch'" in condition
    assert "github.ref == 'refs/heads/main'" in condition
    assert gate["env"]["CI_HEAD_SHA"] == "${{ github.sha }}"
    assert '[[ "$CI_HEAD_SHA" =~ ^[0-9a-f]{40}$ ]]' in shell
    assert '"release-please--branches--main"' in shell
    assert ".merge_commit_sha == $sha" in shell
    assert ".head.repo.full_name == $repo" in shell
    assert '.base.ref == "main" and .base.repo.full_name == $repo' in shell
    assert 'candidate="$(gh api ' in shell
    assert "jq -e 'type == \"array\"'" in shell
    assert "for attempt in 1 2 3" in shell
    assert "publication denied" in shell
    assert "if ! jq -e" in shell  # ordinary main merges must be a no-op, not red CI.
    assert "approved=false" in shell
    assert "approved=true" in shell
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


@pytest.mark.parametrize(
    ("first_response", "later_response", "expected_exit"),
    [
        ("invalid-json", "[]", 0),
        ("api-failure", "[]", 0),
        ("[]", "[]", 0),
        ("invalid-json", "invalid-json", 1),
        ("{}", "{}", 1),
    ],
)
def test_release_provenance_gate_retries_api_failures_but_never_authorizes_unverified_data(
    tmp_path: Path,
    first_response: str,
    later_response: str,
    expected_exit: int,
) -> None:
    """Execute the actual Actions gate shell; stub only the GitHub network CLI."""
    gh = tmp_path / "gh"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        '[[ "$1" == "api" ]]\n'
        'file="$MOCK_GH_COUNT"\n'
        'if [[ -f "$file" ]]; then count=$(cat "$file"); else count=0; fi\n'
        'count=$((count + 1)); echo "$count" > "$file"\n'
        'if [[ "$count" == 1 ]]; then data="$MOCK_FIRST"; else data="$MOCK_LATER"; fi\n'
        'if [[ "$data" == "api-failure" ]]; then exit 1; fi\n'
        'printf "%s\n" "$data"\n'
    )
    gh.chmod(0o755)
    output = tmp_path / "output"
    environment = {
        "GITHUB_OUTPUT": str(output),
        "EVENT_NAME": "push",
        "REPOSITORY_NAME": "oaslananka/kicad-mcp-pro",
        "CI_HEAD_SHA": "f" * 40,
        "MOCK_FIRST": first_response,
        "MOCK_LATER": later_response,
        "MOCK_GH_COUNT": str(tmp_path / "attempts"),
    }
    result = run_owner_shell(tmp_path, "authorize", 0, environment)
    assert (result.returncode == 0) is (expected_exit == 0)
    assert "approved=false" in output.read_text()
    assert "approved=true" not in output.read_text()
    assert int((tmp_path / "attempts").read_text()) <= 3
    if expected_exit != 0:
        assert "publication denied" in result.stdout


@pytest.mark.parametrize(
    ("branch", "expected_approval"),
    [
        ("release-please--branches--main", True),
        ("fix/ordinary-feature", False),
    ],
)
def test_release_gate_authorizes_only_exact_reviewed_release_merge(
    tmp_path: Path, branch: str, expected_approval: bool
) -> None:
    """Exercise the actual shell without minting credentials or publishing."""
    repo = "oaslananka/kicad-mcp-pro"
    sha = "a" * 40
    payload = json.dumps(
        [
            {
                "state": "closed",
                "merged_at": "2026-10-22T12:00:00Z",
                "merge_commit_sha": sha,
                "head": {"ref": branch, "repo": {"full_name": repo}},
                "base": {"ref": "main", "repo": {"full_name": repo}},
            }
        ]
    )
    # This stub echoes fixed public merge metadata; it cannot access the network.
    command = tmp_path / "gh"
    command.write_text('#!/bin/sh\nprintf "%s\n" "$MOCK_MERGED_PR_JSON"\n')
    command.chmod(0o755)
    output = tmp_path / "gate-output"
    environment = {
        "GITHUB_OUTPUT": str(output),
        "EVENT_NAME": "push",
        "REPOSITORY_NAME": repo,
        "CI_HEAD_SHA": sha,
        "MOCK_MERGED_PR_JSON": payload,
    }
    result = run_owner_shell(tmp_path, "authorize", 0, environment)
    assert result.returncode == 0, result.stderr
    assert ("approved=true" in output.read_text()) is expected_approval


@pytest.mark.parametrize(
    ("actor", "triggering_actor", "expected_approval"),
    [
        ("oaslananka", "oaslananka", True),
        ("other-writer", "oaslananka", False),
        ("oaslananka", "other-writer", False),
        ("oaslananka[bot]", "oaslananka", False),
        ("oaslananka", "oaslananka[bot]", False),
        ("", "oaslananka", False),
        ("oaslananka", "", False),
    ],
)
def test_manual_publish_recovery_requires_original_and_rerun_owner(
    tmp_path: Path, actor: str, triggering_actor: str, expected_approval: bool
) -> None:
    """Execute the actual authorization shell with no GitHub/network dependency."""
    output = tmp_path / "output"
    gate = _workflow("publish-release.yml")["jobs"]["authorize"]["steps"][0]
    assert gate["env"]["ACTOR"] == "${{ github.actor }}"
    assert gate["env"]["TRIGGERING_ACTOR"] == "${{ github.triggering_actor }}"
    result = run_owner_shell(
        tmp_path,
        "authorize",
        0,
        {
            "GITHUB_OUTPUT": str(output),
            "EVENT_NAME": "workflow_dispatch",
            "REPOSITORY_NAME": "oaslananka/kicad-mcp-pro",
            "CI_HEAD_SHA": "a" * 40,
            "ACTOR": actor,
            "TRIGGERING_ACTOR": triggering_actor,
        },
    )
    assert (result.returncode == 0) is expected_approval
    assert "approved=false" in output.read_text()
    assert ("approved=true" in output.read_text()) is expected_approval
    if not expected_approval:
        assert "manual release recovery requires the repository owner" in result.stdout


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
    assert prepare["permissions"] == {"contents": "read", "pull-requests": "read"}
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


@pytest.mark.parametrize(
    ("caller", "event", "source", "current", "expected"),
    [
        ("release-please.yml", "schedule", "a", "a", True),
        ("release-please.yml", "workflow_dispatch", "a", "a", True),
        ("ci.yml", "workflow_dispatch", "a", "a", False),
        ("publish-release.yml", "workflow_dispatch", "a", "a", False),
        ("release-please.yml", "push", "a", "a", False),
        ("release-please.yml", "schedule", "b", "a", False),
        ("release-please.yml", "schedule", "a", "b", False),
    ],
)
def test_prepare_gate_exact_caller_event_and_current_source(
    tmp_path: Path, caller: str, event: str, source: str, current: str, expected: bool
) -> None:
    repo = "oaslananka/kicad-mcp-pro"
    output = tmp_path / "output"
    gh = tmp_path / "gh"
    gh.write_text('#!/bin/sh\nprintf "%s\\n" "$MOCK_MAIN_SHA"\n')
    gh.chmod(0o755)
    result = run_owner_shell(
        tmp_path,
        "authorize-prepare",
        0,
        {
            "GITHUB_OUTPUT": str(output),
            "REPOSITORY_NAME": repo,
            "EVENT_NAME": event,
            "WORKFLOW_REF": f"{repo}/.github/workflows/{caller}@refs/heads/main",
            "WORKFLOW_SHA": source * 40,
            "SOURCE_SHA": "a" * 40,
            "SOURCE_REF": "refs/heads/main",
            "OPERATION": "prepare",
            "MOCK_MAIN_SHA": current * 40,
        },
    )
    assert ("approved=true" in output.read_text()) is expected
    assert (result.returncode == 0) is expected


def test_owner_shell_never_inherits_live_credentials_or_startup_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Check the test harness itself, not production authorization."""
    output = tmp_path / "output"
    gh = tmp_path / "gh"
    gh.write_text(
        '#!/bin/sh\n[ -z "${GH_TOKEN+x}" ] || exit 91\n'
        '[ -z "${GITHUB_TOKEN+x}" ] || exit 92\n'
        'printf "%s\\n" "[]"\n',
        encoding="utf-8",
    )
    gh.chmod(0o755)
    startup = tmp_path / "startup"
    startup.write_text("exit 93\n", encoding="utf-8")
    # Use synthetic values only; no real credentials are read or logged.
    sentinel = "fixture-environment-sentinel"
    monkeypatch.setenv("GH_TOKEN", sentinel)
    monkeypatch.setenv("GITHUB_TOKEN", sentinel)
    monkeypatch.setenv("BASH_ENV", str(startup))
    result = run_owner_shell(
        tmp_path,
        "authorize",
        0,
        {
            "GITHUB_OUTPUT": str(output),
            "EVENT_NAME": "push",
            "REPOSITORY_NAME": "oaslananka/kicad-mcp-pro",
            "CI_HEAD_SHA": "a" * 40,
        },
    )
    assert result.returncode == 0
    assert "approved=false" in output.read_text()
    assert "approved=true" not in output.read_text()


def test_owner_shell_denies_unreviewed_step_before_execution(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unreviewed release shell"):
        run_owner_shell(tmp_path, "publish", -1, {})
