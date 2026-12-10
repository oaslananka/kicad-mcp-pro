from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_sonar_uses_canonical_ci_for_manual_recovery() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf8"))
    assert "workflow_dispatch" in ci[True]
    assert "pull_request" in ci[True]
    assert ci[True]["push"]["branches"] == ["main"]
    assert not (ROOT / ".github/workflows/sonarcloud.yml").exists()
    assert ci["concurrency"]["cancel-in-progress"] == "$" + "{{ github.event_name != 'push' }}"


def test_sonar_uses_exact_run_coverage() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf8"))
    sonar = ci["jobs"]["sonarcloud"]
    coverage = ci["jobs"]["coverage"]
    assert sonar["name"] == "SonarCloud Scan"
    assert sonar["timeout-minutes"] == coverage["timeout-minutes"] == 45
    assert "coverage" in sonar["needs"]
    steps = {step["name"]: step for step in sonar["steps"] if "name" in step}
    assert steps["Download same-run coverage report"]["uses"].startswith(
        "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333"
    )
    assert steps["Verify exact-run and exact-SHA coverage report"]["env"] == {
        "SOURCE_SHA": "${{ github.sha }}",
        "SOURCE_RUN_ID": "${{ github.run_id }}",
        "SOURCE_ATTEMPT": "${{ needs.coverage.outputs.sonar_coverage_attempt }}",
    }
    assert steps["Require successful upstream coverage gate"]["if"] == (
        "needs.sonar-js-coverage.outputs.run_coverage == 'true'"
    )
    assert "COVERAGE_ARTIFACT_ID" in steps["Require successful upstream coverage gate"]["env"]
    assert "Run tests with coverage (non-Python fallback)" not in steps

    assert steps["SonarCloud Scan"]["uses"].startswith("SonarSource/sonarqube-scan-action@")
    assert len(steps["SonarCloud Scan"]["uses"].split("@")[-1]) == 40


def test_sonar_docs_only_path_gate_keeps_required_check_reporting() -> None:
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    changes = ci["jobs"]["changes"]
    assert "sonar-docs.outputs.docs_only" in changes["outputs"]["sonar_docs_only"]
    classify = next(s for s in changes["steps"] if s.get("id") == "sonar-docs")
    assert "git diff --no-renames --name-only -z" in classify["run"]
    assert "scripts/check_sonar_docs_only.py" in classify["run"]

    sonar = ci["jobs"]["sonarcloud"]
    assert "!cancelled()" in sonar["if"]
    steps = {step["name"]: step for step in sonar["steps"] if "name" in step}
    mode = next(
        step for step in ci["jobs"]["sonar-js-coverage"]["steps"] if step.get("id") == "sonar-mode"
    )
    assert mode["env"]["DOCS_ONLY"] == ("${{ needs.changes.outputs.sonar_docs_only }}")
    assert "docs-only change set outside Sonar analysis scope" in mode["run"]
    assert "Record intentional Sonar no-op" in steps


def test_manual_non_main_dispatch_does_not_run_branch_quality_gate() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["sonarcloud"]["steps"]
    mode = next(
        step
        for step in workflow["jobs"]["sonar-js-coverage"]["steps"]
        if step.get("id") == "sonar-mode"
    )
    assert mode["env"]["REF"] == "${{ github.ref }}"
    assert """"$EVENT_NAME" == 'workflow_dispatch' && "$REF" != 'refs/heads/main'""" in mode["run"]
    assert "manual non-main branch has no SonarCloud branch-analysis entitlement" in mode["run"]
    assert any(step.get("name") == "Record intentional Sonar no-op" for step in steps)
    assert any(step.get("name") == "Require successful upstream coverage gate" for step in steps)


def test_cloud_coverage_is_generated_on_the_parallel_exact_checkout() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf8"))
    changes = ci["jobs"]["changes"]
    assert changes["outputs"]["cloud"] == "$" + "{{ steps.filter.outputs.cloud }}"
    filters = next(step for step in changes["steps"] if step.get("id") == "filter")["with"]
    assert "apps/cloud/**" in yaml.safe_load(filters["filters"])["cloud"]
    steps = ci["jobs"]["sonar-js-coverage"]["steps"]
    names = [step.get("name") for step in steps]
    index = names.index("Generate same-checkout Cloud coverage")
    assert names.index("Checkout code") < index < names.index("Seal JavaScript coverage reports")
    coverage = steps[index]
    assert coverage["uses"] == "./.github/actions/cloud-coverage"
    assert coverage["if"] == "steps.sonar-mode.outputs.run_coverage == 'true'"
    assert "continue-on-error" not in coverage
    action = yaml.safe_load((ROOT / ".github/actions/cloud-coverage/action.yml").read_text("utf8"))
    assert action["runs"]["using"] == "composite"
    assert any(
        step.get("run") == "npm ci --ignore-scripts --no-audit --no-fund"
        for step in action["runs"]["steps"]
    )
    assert any(
        step.get("run") == "bash scripts/ci-sonar-coverage.sh" for step in action["runs"]["steps"]
    )
    script = (ROOT / "apps/cloud/scripts/ci-sonar-coverage.sh").read_text("utf8")
    assert "node --import tsx --test" in script
    assert "--experimental-test-coverage" in script
    assert "--test-reporter=lcov" in script
    assert "test/*.test.ts" in script
    assert "--test-coverage-include='scripts/*.mjs'" in script
    assert "test/portable-deployment.test.mjs" in script
    assert "scripts/check-production-compose.mjs scripts/check-ingress-candidate.mjs" in script
    assert "Missing deployment coverage record:" in script
    assert "s|^SF:scripts/|SF:apps/cloud/scripts/|" in script
    assert "--test-coverage-include='infra/edge-worker/*.mjs'" in script
    assert "test/device-edge-coverage.test.mjs" in script
    assert "test/cloudflare-edge.test.mjs" in script
    assert "scripts/test-edge-worker-candidate.mjs" in script
    assert "SF:infra/edge-worker/candidate.mjs" in script
    assert "s|^SF:infra/|SF:apps/cloud/infra/|" in script
    assert "127.0.0.1::5432" in script
    assert "read -r POSTGRES_PASSWORD < <(openssl rand -hex 16)" in script
    assert "-e POSTGRES_USER=kicad_test -e POSTGRES_PASSWORD " in script
    assert "unset POSTGRES_PASSWORD" in script
    assert 'export TEST_DATABASE_URL="postgresql://kicad_test:' in script
    assert "sed 's|^SF:src/|SF:apps/cloud/src/|'" in script
    assert "[[ -s coverage/lcov-sonar.info ]]" in script
    assert '[[ -n "$sources" ]]' in script
    assert "\ntest -" not in script
    config = (ROOT / "sonar-project.properties").read_text("utf8")
    assert "sonar.javascript.lcov.reportPaths=apps/cloud/coverage/lcov-sonar.info" in config


def test_apps_coverage_is_generated_and_required_for_every_scan() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf8"))
    steps = ci["jobs"]["sonar-js-coverage"]["steps"]
    names = [step.get("name") for step in steps]
    index = names.index("Generate same-checkout Apps SDK coverage")
    assert names.index("Generate same-checkout Cloud coverage") < index
    assert index < names.index("Seal JavaScript coverage reports")
    scanner = {step.get("name"): step for step in ci["jobs"]["sonarcloud"]["steps"]}
    step = steps[index]
    assert step["if"] == "steps.sonar-mode.outputs.run_coverage == 'true'"
    assert step["working-directory"] == "integrations/chatgpt-app/apps-sdk"
    assert "npm ci --ignore-scripts --no-audit --no-fund" in step["run"]
    assert "bash test/ci-sonar-coverage.sh" in step["run"]
    assert "continue-on-error" not in step
    report = "integrations/chatgpt-app/apps-sdk/coverage/lcov-sonar.info"
    guard = scanner["Require complete coverage inputs"]["run"]
    assert f"test -s {report}" in guard
    assert f"grep -Fxq 'SF:integrations/chatgpt-app/apps-sdk/src/server.ts' {report}" in guard
    config = (ROOT / "sonar-project.properties").read_text("utf8")
    expected = f"sonar.javascript.lcov.reportPaths=apps/cloud/coverage/lcov-sonar.info,{report}"
    assert expected in config


def test_main_scan_and_publication_require_actual_analysis() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf8"))
    sonar = ci["jobs"]["sonarcloud"]
    steps = {step["name"]: step for step in sonar["steps"] if "name" in step}
    mode = next(
        step["run"]
        for step in ci["jobs"]["sonar-js-coverage"]["steps"]
        if step.get("id") == "sonar-mode"
    )
    assert '[[ "$EVENT_NAME" == "$PR_EVENT" && "$RELEASE_METADATA_ONLY" == \'true\' ]]' in mode
    assert '[[ "$EVENT_NAME" == "$PR_EVENT" && "$DOCS_ONLY" == \'true\' ]]' in mode
    evidence = steps["Confirm analyzed main revision"]
    assert evidence["id"] == "main-sonar-evidence"
    assert "github.ref == 'refs/heads/main'" in evidence["if"]
    assert "needs.sonar-js-coverage.outputs.run_analysis == 'true'" in evidence["if"]
    assert "readonly PR_EVENT=pull_request" in mode
    assert "git rev-parse HEAD" in evidence["run"]
    assert ".scannerwork/report-task.txt" in evidence["run"]
    assert sonar["outputs"]["main_quality_verified"] == (
        "${{ steps.main-sonar-evidence.outputs.verified }}"
    )
    assert (
        "needs.sonarcloud.outputs.main_quality_verified == 'true'"
        in (ci["jobs"]["auto-publish-reviewed-release"]["if"])
    )


def test_dependabot_keeps_real_coverage_without_sonar_credentials() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf8"))
    steps = {step["name"]: step for step in ci["jobs"]["sonarcloud"]["steps"] if "name" in step}
    mode = next(
        step["run"]
        for step in ci["jobs"]["sonar-js-coverage"]["steps"]
        if step.get("id") == "sonar-mode"
    )
    assert "\"$PR_AUTHOR\" == 'dependabot[bot]'" in mode
    assert 'run_coverage="$run_analysis"' in mode
    assert "run_coverage=true" in mode
    for name in (
        "Checkout code",
        "Verify and install exact-run JavaScript coverage",
        "Require complete coverage inputs",
    ):
        assert steps[name]["if"] == "needs.sonar-js-coverage.outputs.run_coverage == 'true'"
        assert "SONAR_TOKEN" not in str(steps[name])
    assert (
        steps["SonarCloud Scan"]["if"] == "needs.sonar-js-coverage.outputs.run_analysis == 'true'"
    )


def test_execution_modes_are_exercised_by_required_workflow_policy() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf8"))
    steps = ci["jobs"]["workflow-policy"]["steps"]
    test_step = next(step for step in steps if step.get("name") == "Test Sonar execution modes")
    assert (
        test_step["run"]
        == "uv run --frozen --no-sync --all-extras bash scripts/ci/test_sonar_execution_modes.sh"
    )
    assert "if" not in test_step
    assert "continue-on-error" not in test_step
    assert "workflow-policy" in ci["jobs"]["required-pr-gate"]["needs"]
    assert (ROOT / "scripts/ci/test_sonar_execution_modes.sh").is_file()


def test_cloud_database_readiness_regression_runs_in_required_workflow() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf8"))
    steps = ci["jobs"]["workflow-policy"]["steps"]
    step = next(s for s in steps if s.get("name") == "Test Cloud coverage database readiness")
    assert step["run"] == "bash scripts/ci/test_cloud_coverage_readiness.sh"
    assert "if" not in step
    assert "continue-on-error" not in step
    assert (ROOT / "scripts/ci/test_cloud_coverage_readiness.sh").is_file()
