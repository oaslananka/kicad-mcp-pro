from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from scripts.check_github_actions_policy import has_sha_pinned_action

ROOT = Path(__file__).resolve().parents[2]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _sonar_properties() -> dict[str, list[str]]:
    raw = (ROOT / "sonar-project.properties").read_text(encoding="utf-8")
    logical = raw.replace("\\\n", "")
    properties: dict[str, list[str]] = {}
    for line in logical.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        properties[key] = [item.strip() for item in value.split(",") if item.strip()]
    return properties


def test_retired_benchmark_service_has_no_ci_or_dependency_hooks() -> None:
    """Local performance benchmarks remain usable without a hosted service."""
    import json
    import tomllib

    config = json.loads((ROOT / ".github/actions-policy.json").read_text(encoding="utf-8"))
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert not (ROOT / ".github/workflows/codspeed.yml").exists()
    assert not any(
        "codspeed" in action.casefold() for action in config["allowed_action_repositories"]
    )
    assert "codspeed.yml" not in config["workflow_write_permissions"]
    assert not any(
        "codspeed" in dep.casefold() for dep in project["project"]["optional-dependencies"]["dev"]
    )
    assert "pytest-codspeed" not in lock
    assert "codspeed" not in readme.casefold()
    assert (ROOT / "benchmarks/conftest.py").is_file()
    assert any(
        "pytest-benchmark" in dep for dep in project["project"]["optional-dependencies"]["dev"]
    )


def test_actionlint_uses_pinned_upstream_go_module_without_binary_sdist() -> None:
    import tomllib

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    checker = (ROOT / "scripts" / "check_workflows.py").read_text(encoding="utf-8")
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    dev = project["project"]["optional-dependencies"]["dev"]
    assert not any(dep.startswith("actionlint-py") for dep in dev)
    assert "shellcheck-py==0.11.0.1" in dev
    steps = workflow["jobs"]["workflow-policy"]["steps"]
    toolchain = next(step for step in steps if step.get("uses", "").startswith("actions/setup-go@"))
    assert toolchain["with"]["go-version"] == "1.27"
    assert toolchain["with"]["cache"] is False
    install = next(
        step
        for step in steps
        if step.get("name") == "Install pinned actionlint from its upstream Go module"
    )
    assert install["env"]["GOTOOLCHAIN"] == "local"
    assert "go install github.com/rhysd/actionlint/cmd/actionlint@v1.7.12" in install["run"]
    assert any("scripts/check_workflows.py --actionlint" in step.get("run", "") for step in steps)
    assert 'ACTIONLINT_COMMAND = ["actionlint"]' in checker
    assert "kicadstudio" not in checker


def test_lefthook_is_pinned_and_lifecycle_is_explicitly_allowed() -> None:
    package = __import__("json").loads((ROOT / "package.json").read_text(encoding="utf-8"))
    workspace = yaml.safe_load((ROOT / "pnpm-workspace.yaml").read_text(encoding="utf-8"))

    lefthook_version = package["devDependencies"]["lefthook"]
    assert re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", lefthook_version)
    assert package["scripts"]["hooks:install"] == "python scripts/install_git_hooks.py"
    assert package["scripts"]["hooks:pre-commit"] == "lefthook run pre-commit"
    assert package["scripts"]["hooks:pre-push"] == "lefthook run pre-push"
    assert workspace["allowBuilds"] == {"lefthook": True}


def test_lefthook_owns_fast_pre_commit_and_targeted_pre_push() -> None:
    config = yaml.safe_load((ROOT / "lefthook.yml").read_text(encoding="utf-8"))

    assert config["lefthook"] == "node_modules/.bin/lefthook"
    assert set(config) >= {"lefthook", "pre-commit", "pre-push"}

    pre_commit = config["pre-commit"]["commands"]
    assert set(pre_commit) == {"fast", "sensitive-paths"}
    assert pre_commit["sensitive-paths"]["run"] == (
        "python3 scripts/check_staged_sensitive_paths.py {staged_files}"
    )
    assert pre_commit["fast"]["run"] == (
        "python3 scripts/run_uv.py tool run pre-commit run "
        "--hook-stage pre-commit --files {staged_files}"
    )

    pre_push = config["pre-push"]["commands"]
    assert set(pre_push) == {"targeted"}
    assert pre_push["targeted"]["run"] == (
        "python3 scripts/run_uv.py run --all-extras python "
        "scripts/hook_pre_push.py --base origin/main"
    )


def test_pre_commit_catalog_contains_fast_checks_only() -> None:
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))

    hook_ids = {hook["id"] for repo in config["repos"] for hook in repo["hooks"]}
    assert "gitleaks" in hook_ids
    assert "ruff-format" in hook_ids
    assert "ruff" in hook_ids
    assert "mixed-line-ending" in hook_ids

    for repo in config["repos"]:
        assert repo["repo"] != "local"
        for hook in repo["hooks"]:
            assert hook["stages"] == ["pre-commit"]


def test_mixed_line_endings_are_normalized() -> None:
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    standard = next(repo for repo in config["repos"] if repo["repo"].endswith("pre-commit-hooks"))
    hook = next(hook for hook in standard["hooks"] if hook["id"] == "mixed-line-ending")

    assert hook["args"] == ["--fix=lf"]


def test_workflow_policy_runs_actionlint_and_zizmor_in_required_gate() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert "scripts/check_workflows.py --actionlint" in workflow
    assert "scripts/workflow_security.py --min-severity high" in workflow
    assert (
        "needs: [changes, release-metadata, python-changed-quality, mcp-server, coverage, "
        "mcp-npm, chatgpt-app, protocol-schemas, mcp-2026-compat, workflow-policy, "
        "security, package-install, release-readiness]" in workflow
    )


def test_ci_reuses_pre_push_selector_for_changed_python_ruff_scope() -> None:
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )

    job = workflow["jobs"]["python-changed-quality"]
    assert job["runs-on"] == "ubuntu-24.04"
    checkout = next(
        step for step in job["steps"] if str(step.get("uses", "")).startswith("actions/checkout@")
    )
    assert checkout["with"]["fetch-depth"] == 0

    ruff_step = next(
        step for step in job["steps"] if step.get("name") == "Enforce changed Python Ruff scope"
    )
    assert 'base_sha="$(git rev-parse HEAD^1)"' in ruff_step["run"]
    assert 'scripts/hook_pre_push.py --base "$base_sha" --ruff-only' in ruff_step["run"]

    required_gate = workflow["jobs"]["required-pr-gate"]
    assert "python-changed-quality" in required_gate["needs"]
    gate_script = required_gate["steps"][0]["run"]
    assert '[python-changed-quality]="${{ needs.python-changed-quality.result }}"' in gate_script
    assert "for job in changes release-metadata python-changed-quality mcp-server" in gate_script


def test_direct_javascript_actions_use_node24_releases() -> None:
    workflows = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((ROOT / ".github" / "workflows").glob("*.yml"))
    )

    assert has_sha_pinned_action(workflows, "dorny/paths-filter")
    assert "dorny/paths-filter@de90cc6fb38fc0963ad72b210f1f284cd68cea36" not in workflows
    assert "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02" not in workflows


def test_sonar_source_and_test_scopes_are_disjoint() -> None:
    properties = _sonar_properties()

    test_roots = {
        "tests",
        "apps/cloud/test",
        "integrations/chatgpt-app/apps-sdk/test",
        "packages/protocol-schemas/test",
        "packages/kicad-fixtures/test",
    }
    assert properties["sonar.sources"] == ["."]
    assert set(properties["sonar.tests"]) == test_roots
    assert all((ROOT / root).is_dir() for root in test_roots)
    patterns = {f"{root}/**" for root in test_roots}
    assert set(properties["sonar.test.inclusions"]) == patterns
    assert patterns <= set(properties["sonar.exclusions"])
    assert "**/*.png" in properties["sonar.exclusions"]
    assert "sonar.test.exclusions" not in properties
    assert not any(
        item.startswith(("apps/", "integrations/"))
        for item in properties["sonar.coverage.exclusions"]
    )


def test_sonar_excludes_package_test_runners_from_coverage() -> None:
    properties = _sonar_properties()

    exclusions = properties["sonar.coverage.exclusions"]
    assert "packages/kicad-fixtures/scripts/run-tests.cjs" in exclusions
    assert "packages/protocol-schemas/scripts/run-tests.cjs" in exclusions


def test_sonar_s8541_exception_is_limited_to_github_workflows() -> None:
    raw = (ROOT / "sonar-project.properties").read_text(encoding="utf-8")

    assert "sonar.issue.ignore.multicriteria.e1.ruleKey=githubactions:S8541" in raw
    assert "sonar.issue.ignore.multicriteria.e1.resourceKey=.github/workflows/**" in raw
    assert "sonar.issue.ignore.multicriteria.e1.resourceKey=**\n" not in raw


def test_sonar_skips_fork_pull_requests_before_secret_bearing_steps() -> None:
    raw = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(raw)
    job = workflow["jobs"]["sonarcloud"]
    assert job["name"] == "SonarCloud Scan"
    assert "!cancelled()" in job["if"]
    assert {"coverage", "changes", "release-metadata"} <= set(job["needs"])
    assert job["permissions"] == {"contents": "read", "pull-requests": "read"}
    steps = {step["name"]: step for step in job["steps"] if "name" in step}
    mode_script = next(
        step["run"]
        for step in workflow["jobs"]["sonar-js-coverage"]["steps"]
        if step.get("id") == "sonar-mode"
    )
    assert "PR_HEAD_REPO" in mode_script
    assert "PR_AUTHOR" in mode_script
    assert "dependabot[bot]" in mode_script
    assert "run_analysis=false" in mode_script
    assert steps["Checkout code"]["if"] == "needs.sonar-js-coverage.outputs.run_coverage == 'true'"
    assert (
        steps["SonarCloud Scan"]["if"] == "needs.sonar-js-coverage.outputs.run_analysis == 'true'"
    )
    assert steps["Record intentional Sonar no-op"]["if"] == (
        "needs.sonar-js-coverage.outputs.run_analysis != 'true'"
    )


def test_sonar_skips_release_metadata_only_pull_requests() -> None:
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    changes = workflow["jobs"]["changes"]
    assert (
        "release-classifier.outputs.release_metadata_only"
        in changes["outputs"]["release_metadata_only"]
    )
    assert "sonar-docs.outputs.docs_only" in changes["outputs"]["sonar_docs_only"]
    mode = next(
        step
        for step in workflow["jobs"]["sonar-js-coverage"]["steps"]
        if step.get("id") == "sonar-mode"
    )
    assert mode["env"]["RELEASE_METADATA_ONLY"] == (
        "${{ needs.changes.outputs.release_metadata_only }}"
    )
    assert "release-metadata-only change set" in next(
        step["run"]
        for step in workflow["jobs"]["sonar-js-coverage"]["steps"]
        if step.get("id") == "sonar-mode"
    )


def test_full_python_suite_setup_reuses_coverage_within_one_workflow() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    action = (ROOT / ".github" / "actions" / "python-full-suite" / "action.yml").read_text(
        encoding="utf-8"
    )

    local_action = "uses: ./.github/actions/python-full-suite"
    _require(local_action in ci, "CI coverage must use the shared full-suite action")
    _require(
        re.search(r"astral-sh/setup-uv@[0-9a-f]{40}", action) is not None,
        "shared action must pin setup-uv",
    )
    _require("uv sync --all-extras --frozen" in action, "locked dependencies are mandatory")
    _require("uv run python scripts/run_pytest.py" in action, "full-suite command unchanged")
    _require("name: Upload same-run Sonar coverage report" in ci, "same-run report upload")
    _require("name: Verify exact-run and exact-SHA coverage report" in ci, "SHA check")
    _require("steps.patch-coverage.outcome != 'failure'" in ci, "patch gate enforced")


def test_gitleaks_binary_download_is_sha256_verified() -> None:
    workflow = (ROOT / ".github" / "workflows" / "gitleaks.yml").read_text(encoding="utf-8")

    _require("GITLEAKS_VERSION: v8.30.1" in workflow, "Gitleaks version must stay pinned")
    _require(
        (
            "GITLEAKS_LINUX_X64_SHA256: "
            "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
        )
        in workflow,
        "Gitleaks Linux x64 release checksum must be pinned",
    )
    _require(
        "sha256sum --check --strict" in workflow,
        "Gitleaks archive checksum must be verified before extraction",
    )
    _require(
        "gitleaks_${GITLEAKS_VERSION#v}_linux_x64.tar.gz" in workflow,
        "checksum must cover the downloaded Linux x64 archive",
    )


def test_live_model_workflows_install_opencode_from_lockfile() -> None:
    opencode_workflows = [
        ROOT / ".github" / "workflows" / "live-model-assurance.yml",
        ROOT / ".github" / "workflows" / "live-model-eval.yml",
    ]
    release_gate = ROOT / ".github" / "workflows" / "live-model-release-gate.yml"

    for path in opencode_workflows:
        raw = path.read_text(encoding="utf-8")
        assert "npm install --global" not in raw
        assert "npm ci --prefix evals/live --ignore-scripts --no-audit --no-fund" in raw
        assert "evals/live/node_modules/opencode-linux-x64/bin/opencode --version" in raw

    assert "npm install --global" not in release_gate.read_text(encoding="utf-8")
    assert "opencode-linux-x64" not in release_gate.read_text(encoding="utf-8")

    package = (ROOT / "evals" / "live" / "package.json").read_text(encoding="utf-8")
    lockfile = (ROOT / "evals" / "live" / "package-lock.json").read_text(encoding="utf-8")
    assert re.search(r'"opencode-linux-x64": "\d+\.\d+\.\d+"', package)
    assert '"opencode-ai"' not in package
    assert '"lockfileVersion": 3' in lockfile


def test_live_model_workflows_expose_locked_opencode_binary_on_path() -> None:
    live_workflows = [
        ROOT / ".github" / "workflows" / "live-model-assurance.yml",
        ROOT / ".github" / "workflows" / "live-model-eval.yml",
    ]
    expected = (
        'echo "$GITHUB_WORKSPACE/evals/live/node_modules/opencode-linux-x64/bin" >> "$GITHUB_PATH"'
    )

    for path in live_workflows:
        raw = path.read_text(encoding="utf-8")
        install_count = raw.count(
            "npm ci --prefix evals/live --ignore-scripts --no-audit --no-fund"
        )
        assert install_count > 0
        assert raw.count(expected) == install_count


def test_root_tooling_changes_trigger_repository_contract_suite() -> None:
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    changes = workflow["jobs"]["changes"]
    path_filter = next(step for step in changes["steps"] if step.get("id") == "filter")
    filters = yaml.safe_load(path_filter["with"]["filters"])

    expected_inputs = {
        "package.json",
        "pnpm-workspace.yaml",
        "Dockerfile",
        "docker-compose.yml",
        "lefthook.yml",
        ".pre-commit-config.yaml",
        "Taskfile.yml",
        "renovate.json",
        ".github/rulesets/**",
        "sonar-project.properties",
        "AGENTS.md",
        "**/AGENTS.md",
    }
    assert expected_inputs <= set(filters["repo_tooling"])
    assert changes["outputs"]["repo_tooling"] == "${{ steps.filter.outputs.repo_tooling }}"

    server_skip = next(
        step
        for step in workflow["jobs"]["mcp-server"]["steps"]
        if step.get("name") == "Skip mcp-server when unaffected or redundant"
    )
    coverage_skip = next(
        step
        for step in workflow["jobs"]["coverage"]["steps"]
        if step.get("name")
        == "Skip full coverage when Python is unaffected and main Sonar is not required"
    )
    for skip_step in (server_skip, coverage_skip):
        assert "needs.changes.outputs.repo_tooling != 'true'" in skip_step["if"]


def test_path_aware_skip_steps_use_bash_on_cross_platform_matrix_jobs() -> None:
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )

    for job_name in ("mcp-server", "mcp-npm"):
        steps = workflow["jobs"][job_name]["steps"]
        skip_step = next(
            step
            for step in steps
            if step.get("name")
            in {
                "Skip mcp-server when unaffected or redundant",
                "Skip mcp-npm when unaffected or redundant",
            }
        )
        assert skip_step["shell"] == "bash"


def test_ci_fails_fast_on_public_metadata_drift_before_heavy_jobs() -> None:
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    jobs = workflow["jobs"]

    metadata_gate = jobs["release-metadata"]
    metadata_commands = "\n".join(
        str(step.get("run", "")) for step in metadata_gate["steps"] if isinstance(step, dict)
    )
    assert "scripts/sync_mcp_metadata.py --check" in metadata_commands

    gated_jobs = {
        "mcp-server",
        "coverage",
        "mcp-2026-compat",
        "mcp-npm",
        "chatgpt-app",
        "protocol-schemas",
        "workflow-policy",
        "security",
        "package-install",
    }
    for job_name in gated_jobs:
        job = jobs[job_name]
        needs = job["needs"] if isinstance(job["needs"], list) else [job["needs"]]
        assert "release-metadata" in needs
        assert "needs.release-metadata.result == 'success'" in job["if"]

    required_gate_needs = jobs["required-pr-gate"]["needs"]
    assert "release-metadata" in required_gate_needs
    required_gate_script = jobs["required-pr-gate"]["steps"][0]["run"]
    assert '[release-metadata]="${{ needs.release-metadata.result }}"' in required_gate_script


def test_generated_package_test_output_is_not_repository_source() -> None:
    properties = _sonar_properties()
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")

    assert "**/dist-test/**" in properties["sonar.exclusions"]
    assert "packages/protocol-schemas/dist-test/" in gitignore


def test_main_sonar_coverage_uses_windows_native_evidence() -> None:
    """A metadata-only squash must not drop native Windows new-code coverage."""
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    jobs = workflow["jobs"]
    windows = {s["name"]: s for s in jobs["mcp-server"]["steps"] if "name" in s}
    linux = {s["name"]: s for s in jobs["coverage"]["steps"] if "name" in s}
    skipped_server = windows["Skip mcp-server when unaffected or redundant"]
    skipped_coverage = linux[
        "Skip full coverage when Python is unaffected and main Sonar is not required"
    ]
    collector = windows["Collect native Windows CLI coverage"]
    upload = windows["Upload exact-run native Windows coverage"]
    download = linux["Download native Windows coverage for this run"]
    merge = linux["Merge native Windows and Linux coverage"]
    for step in (skipped_server, skipped_coverage, collector, upload, download, merge):
        assert "github.event_name == 'push'" in step["if"]
        assert "github.ref == 'refs/heads/main'" in step["if"]
    for step in (collector, upload, download, merge):
        assert "github.event_name == 'workflow_dispatch'" in step["if"]
    for step in (collector, upload):
        assert "matrix.os == 'windows-2025'" in step["if"]
    for step in (download, merge):
        assert "steps.python-tests.outcome == 'success'" in step["if"]
    assert "mcp-server" not in jobs["coverage"]["needs"]
    assert "actions" in jobs["coverage"]["permissions"]
    assert "scripts/merge_platform_coverage.py stamp" in collector["run"]
    # Native vault and generation mutex tests must contribute actual Windows hits.
    for path in (
        "tests/unit/test_cloud_windows_single_instance.py",
        "tests/unit/test_cloud_windows_update_control.py",
        "tests/unit/test_cloud_windows_initial_enrollment.py",
        "tests/unit/test_cloud_windows_scoped_projects.py",
        "tests/cloud/test_cloud_windows_write_project_binding.py",
    ):
        assert path in collector["run"]
    assert "scripts/merge_platform_coverage.py merge" in merge["run"]
    assert "scripts/check_patch_coverage.py" in linux["Enforce Python patch coverage"]["run"]
    assert "--min-percent 90" in linux["Enforce Python patch coverage"]["run"]
    assert "steps.patch-coverage.outcome != 'failure'" in str(linux)
    assert "needs.coverage.outputs.sonar_coverage_artifact_id != ''" in str(
        jobs["sonarcloud"]["steps"]
    )


def test_actionlint_receives_all_explicit_workflows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Workflow lint must cover all files without relying on auto-discovery."""
    import sys

    from scripts import check_workflows as tooling

    commands: list[list[str]] = []
    monkeypatch.setattr(sys, "argv", ["check_workflows.py", "--actionlint"])
    monkeypatch.setattr(tooling, "_run", lambda command: commands.append(command))
    tooling.main()
    expected = sorted((ROOT / ".github/workflows").glob("*.yml")) + sorted(
        (ROOT / ".github/workflows").glob("*.yaml")
    )
    assert len(expected) > 40
    command = ["actionlint", "-ignore", tooling._LEGACY_QUEUE_WARNING]
    if tooling.sys.platform == "win32":
        command.append("-shellcheck=")
    assert commands == [[*command, path.relative_to(ROOT).as_posix()] for path in expected]


def test_ci_cancellation_guards_preserve_required_gate_and_publication() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf-8"))
    jobs = workflow["jobs"]
    validation_jobs = {
        "python-changed-quality",
        "mcp-server",
        "coverage",
        "sonarcloud",
        "mcp-2026-compat",
        "mcp-npm",
        "chatgpt-app",
        "protocol-schemas",
        "workflow-policy",
        "security",
    }
    for name in validation_jobs:
        condition = jobs[name]["if"]
        assert condition.startswith("$" + "{{ !cancelled() &&")
        assert "always()" not in condition
        assert "needs.release-metadata.result == 'success'" in condition
    gate = jobs["required-pr-gate"]
    assert gate["if"] == "always()"
    assert gate["timeout-minutes"] == 3
    step = gate["steps"][0]
    assert step["if"] == "$" + "{{ !cancelled() }}"
    reject = gate["steps"][1]
    assert reject["if"] == "cancelled()"
    assert "exit 1" in reject["run"]
    assert "failure|cancelled)" in step["run"]
    assert "unexpected skip" in step["run"]
    publish = jobs["auto-publish-reviewed-release"]
    assert publish["if"].startswith("$" + "{{ !cancelled() &&")
    assert "needs.required-pr-gate.result == 'success'" in publish["if"]
    assert "needs.sonarcloud.result == 'success'" in publish["if"]
    assert "needs.sonarcloud.outputs.main_quality_verified == 'true'" in publish["if"]
    assert (
        workflow["concurrency"]["cancel-in-progress"] == "$" + "{{ github.event_name != 'push' }}"
    )


def test_required_gate_outcomes_are_exercised_by_workflow_policy() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf-8"))
    step = next(
        step
        for step in workflow["jobs"]["workflow-policy"]["steps"]
        if step.get("name") == "Test required gate outcomes"
    )
    assert (
        step["run"]
        == "uv run --frozen --no-sync --all-extras bash scripts/ci/test_required_pr_gate.sh"
    )
    assert "if" not in step
    assert "continue-on-error" not in step
    assert "workflow-policy" in workflow["jobs"]["required-pr-gate"]["needs"]


def test_validation_is_not_bound_to_personal_account_names() -> None:
    workflows = ROOT / ".github/workflows"
    for path in workflows.glob("*.yml"):
        workflow = yaml.safe_load(path.read_text("utf-8"))
        for name, job in workflow["jobs"].items():
            assert "github.repository_owner" not in str(job.get("if", "")), (path.name, name)
    ci = yaml.safe_load((workflows / "ci.yml").read_text("utf-8"))
    for name in ("coverage", "sonarcloud", "mcp-server", "workflow-policy", "security"):
        assert "vars.RELEASE_AUTOMATION_REPOSITORY_ID" not in ci["jobs"][name]["if"]


def test_publication_requires_explicit_repository_configuration() -> None:
    workflows = ROOT / ".github/workflows"
    publishing_jobs = {
        "publish-python.yml": ("build", "publish-testpypi", "publish-pypi"),
        "publish-npm.yml": ("publish",),
        "publish-protocol-schemas.yml": ("publish",),
        "publish-kicad-pcm.yml": ("publish",),
        "publish-windows-installer.yml": ("installer", "publish"),
        "publish-mcpb.yml": ("publish",),
        "publish-mcp-container.yml": ("publish",),
        "publish-mcp-registry.yml": ("publish",),
        "release-please.yml": ("release",),
        "publish-release.yml": ("authorize",),
        "repository-settings-audit.yml": ("audit",),
        "docs.yml": ("deploy",),
    }
    for filename, names in publishing_jobs.items():
        jobs = yaml.safe_load((workflows / filename).read_text("utf-8"))["jobs"]
        for name in names:
            assert (
                "github.repository_id == vars.RELEASE_AUTOMATION_REPOSITORY_ID" in jobs[name]["if"]
            )
    docs = yaml.safe_load((workflows / "docs.yml").read_text("utf-8"))["jobs"]
    assert "if" not in docs["build"]
    for step in docs["build"]["steps"]:
        if step.get("name") in {"Configure Pages", "Upload Pages artifact"}:
            assert "vars.RELEASE_AUTOMATION_REPOSITORY_ID" in step["if"]
    for filename, name in (
        ("publish-mcp-registry.yml", "dry-run"),
        ("publish-mcp-container.yml", "build"),
    ):
        jobs = yaml.safe_load((workflows / filename).read_text("utf-8"))["jobs"]
        assert "vars.RELEASE_AUTOMATION_REPOSITORY_ID" not in jobs[name]["if"]
