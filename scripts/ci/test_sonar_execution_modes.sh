#!/usr/bin/env bash
# Exercise the actual reviewed CI step with synthetic inputs and no credentials.
set -euo pipefail

scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
python3 - "$scratch/mode.sh" "$scratch/guard.sh" <<'PY'
import sys
from pathlib import Path

import yaml

workflow = yaml.safe_load(Path(".github/workflows/ci.yml").read_text("utf-8"))
step = next(
    step for step in workflow["jobs"]["sonar-js-coverage"]["steps"]
    if step.get("id") == "sonar-mode"
)
Path(sys.argv[1]).write_text(step["run"], encoding="utf-8")
guard = next(
    step for step in workflow["jobs"]["sonarcloud"]["steps"]
    if step.get("name") == "Require successful JavaScript coverage producer"
)
Path(sys.argv[2]).write_text(guard["run"], encoding="utf-8")
PY

run_case() {
    local scenario="$1" event="$2" ref="$3" author="$4" head_repo="$5"
    local metadata="$6" docs="$7" analysis="$8" coverage="$9" fork="${10:-false}"
    local output="$scratch/$scenario.output"
    # Only fixture values and the executable search path reach the child.
    env -i PATH="$PATH" EVENT_NAME="$event" REF="refs/heads/$ref" \
        PR_AUTHOR="$author" REPOSITORY=owner/repo PR_HEAD_REPO="$head_repo" \
        REPOSITORY_FORK="$fork" RELEASE_METADATA_ONLY="$metadata" DOCS_ONLY="$docs" GITHUB_OUTPUT="$output" \
        timeout 10s bash "$scratch/mode.sh"
    grep -Fxq "run_analysis=$analysis" "$output"
    grep -Fxq "run_coverage=$coverage" "$output"
    [[ "$(wc -l < "$output")" -eq 3 ]]
    printf 'PASS: %s\n' "$scenario"
}

run_case main-metadata push main '' owner/repo true false true true
run_case main-docs push main '' owner/repo false true true true
run_case manual-main workflow_dispatch main '' owner/repo true true true true
run_case manual-feature workflow_dispatch feature '' owner/repo false false false false
run_case renovate pull_request pr 'renovate[bot]' owner/repo false false true true
run_case dependabot pull_request pr 'dependabot[bot]' owner/repo false false false true
run_case fork-dependabot pull_request pr 'dependabot[bot]' external/repo false false false false
run_case release-metadata pull_request pr owner owner/repo true false false false
run_case docs pull_request pr owner owner/repo false true false false
run_case external pull_request pr external external/repo false false false false
run_case fork-copy-main push main '' owner/repo false false false false true
run_case fork-copy-bot pull_request pr 'dependabot[bot]' owner/repo false false false false true

# Run the actual scanner precondition with valid and invalid upstream states.
guard_case() {
    local name="$1" result="$2" coverage="$3" analysis="$4" artifact="$5" expected="$6"
    local status=0
    env -i PATH="$PATH" PRODUCER_RESULT="$result" RUN_COVERAGE="$coverage" \
        RUN_ANALYSIS="$analysis" ARTIFACT_ID="$artifact" \
        timeout 10s bash "$scratch/guard.sh" || status=$?
    if [[ "$expected" == pass ]]; then
        [[ "$status" == 0 ]]
    else
        [[ "$status" == 1 ]]
    fi
    printf 'PASS: %s\n' "$name"
}
guard_case guard-real success true true 123 pass
guard_case guard-dependabot success true false 123 pass
guard_case guard-noop success false false '' pass
guard_case guard-failed failure true true 123 reject
guard_case guard-skipped skipped false false '' reject
guard_case guard-cancelled cancelled false false '' reject
guard_case guard-missing-mode success '' '' '' reject
guard_case guard-missing-artifact success true true '' reject
guard_case guard-invalid-artifact success true false bogus reject
guard_case guard-contradictory success false true '' reject
guard_case guard-noop-with-artifact success false false 123 reject
guard_case guard-zero-artifact success true true 0 reject
