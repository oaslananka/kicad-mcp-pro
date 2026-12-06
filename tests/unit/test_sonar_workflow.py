from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_sonar_cancels_superseded_runs_for_the_same_ref() -> None:
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "sonarcloud.yml").read_text(encoding="utf-8")
    )

    assert workflow["concurrency"] == {
        "group": "sonarcloud-${{ github.ref }}",
        "cancel-in-progress": True,
    }


def test_sonar_uses_exact_run_coverage_and_preserves_manual_fallback() -> None:
    manual = (ROOT / ".github" / "workflows" / "sonarcloud.yml").read_text(encoding="utf-8")
    ci_raw = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    ci = yaml.safe_load(ci_raw)
    manual_workflow = yaml.safe_load(manual)
    assert "workflow_dispatch:" in manual
    assert "  pull_request:" not in manual
    assert "    branches: [main]" not in manual
    assert manual_workflow["jobs"]["sonarcloud"]["timeout-minutes"] == 45
    assert manual_workflow["jobs"]["sonarcloud"]["name"] == "SonarCloud Manual Diagnostic"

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
        "steps.sonar-mode.outputs.run_analysis == 'true'"
    )
    # The required scan runs precisely the same SHA-pinned upstream action as
    # the existing manual fallback, despite its YAML line-wrapped spelling.
    manual_scanner = next(
        step
        for step in manual_workflow["jobs"]["sonarcloud"]["steps"]
        if step.get("name") == "SonarCloud Scan"
    )
    assert steps["SonarCloud Scan"]["uses"] == manual_scanner["uses"]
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
    assert "always()" in sonar["if"]
    steps = {step["name"]: step for step in sonar["steps"] if "name" in step}
    assert steps["Determine Sonar execution mode"]["env"]["DOCS_ONLY"] == (
        "${{ needs.changes.outputs.sonar_docs_only }}"
    )
    assert (
        "docs-only change set outside Sonar analysis scope"
        in steps["Determine Sonar execution mode"]["run"]
    )
    assert "Record intentional Sonar no-op" in steps


def test_manual_non_main_dispatch_does_not_run_branch_quality_gate() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["sonarcloud"]["steps"]
    mode = next(step for step in steps if step.get("id") == "sonar-mode")
    assert mode["env"]["REF"] == "${{ github.ref }}"
    assert """"$EVENT_NAME" == 'workflow_dispatch' && "$REF" != 'refs/heads/main'""" in mode["run"]
    assert "manual non-main branch has no SonarCloud branch-analysis entitlement" in mode["run"]
    assert any(step.get("name") == "Record intentional Sonar no-op" for step in steps)
    assert any(step.get("name") == "Require successful upstream coverage gate" for step in steps)


def test_cloud_coverage_is_generated_on_the_scanner_checkout() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text("utf8"))
    manual = yaml.safe_load((ROOT / ".github/workflows/sonarcloud.yml").read_text("utf8"))
    changes = ci["jobs"]["changes"]
    assert changes["outputs"]["cloud"] == "$" + "{{ steps.filter.outputs.cloud }}"
    filters = next(step for step in changes["steps"] if step.get("id") == "filter")["with"]
    assert "apps/cloud/**" in yaml.safe_load(filters["filters"])["cloud"]
    for workflow in (ci, manual):
        steps = workflow["jobs"]["sonarcloud"]["steps"]
        names = [step.get("name") for step in steps]
        index = names.index("Generate same-checkout Cloud coverage")
        assert names.index("Checkout code") < index < names.index("SonarCloud Scan")
        coverage = steps[index]
        assert coverage["uses"] == "./.github/actions/cloud-coverage"
        assert "run_analysis == 'true'" in coverage["if"]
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
