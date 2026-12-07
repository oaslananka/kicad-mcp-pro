#!/usr/bin/env bash
# Exercise the actual reviewed CI step with synthetic inputs and no credentials.
set -euo pipefail

scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
python3 - "$scratch/mode.sh" <<'PY'
import sys
from pathlib import Path

import yaml

workflow = yaml.safe_load(Path(".github/workflows/ci.yml").read_text("utf-8"))
step = next(
    step for step in workflow["jobs"]["sonarcloud"]["steps"]
    if step.get("id") == "sonar-mode"
)
Path(sys.argv[1]).write_text(step["run"], encoding="utf-8")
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
