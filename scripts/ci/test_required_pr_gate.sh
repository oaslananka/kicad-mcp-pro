#!/usr/bin/env bash
# Exercise the actual gate script with synthetic results, without credentials.
set -euo pipefail
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
python3 - "$scratch" <<'PY'
from pathlib import Path
import re
import sys
import yaml

root = Path(sys.argv[1])
gate = yaml.safe_load(Path(".github/workflows/ci.yml").read_text("utf-8"))["jobs"]["required-pr-gate"]
body = gate["steps"][0]["run"]
pattern = re.compile(r"\$\{\{ needs\.([a-z0-9-]+)\.result \}\}")
jobs = set(pattern.findall(body))
assert jobs == set(gate["needs"])
cases = (
    ("pass-pr", {"release-readiness": "skipped"}),
    ("pass-main", {"release-readiness": "skipped"}),
    ("pass-manual", {"changes": "skipped", "release-readiness": "skipped"}),
    ("pass-release", {}),
    ("fail-release-skip", {"release-readiness": "skipped"}),
    ("fail-failure", {"coverage": "failure", "release-readiness": "skipped"}),
    ("fail-cancelled-job", {"coverage": "cancelled", "release-readiness": "skipped"}),
    ("fail-unexpected-skip", {"coverage": "skipped", "release-readiness": "skipped"}),
    ("fail-unknown-result", {"coverage": "", "release-readiness": "skipped"}),
)
for name, overrides in cases:
    script = pattern.sub(lambda m: overrides.get(m[1], "success"), body)
    script = re.sub(r"\$\{\{ needs\.changes\.outputs\.[a-z_]+ \}\}", "false", script)
    assert "$" + "{{" not in script
    (root / name).write_text(script, encoding="utf-8")
(root / "fail-cancelled-workflow").write_text(gate["steps"][1]["run"], encoding="utf-8")
PY
for fixture in "$scratch"/{pass,fail}-*; do
    name="$(basename "$fixture")"
    event=pull_request
    head=feature
    case "$name" in
        pass-main) event=push; head='' ;;
        pass-manual) event=workflow_dispatch; head='' ;;
        pass-release|fail-release-skip) head=release-please--branches--main ;;
        pass-pr|fail-failure|fail-cancelled-job|fail-unexpected-skip|fail-unknown-result|fail-cancelled-workflow) ;;
        *) printf 'Unknown gate fixture: %s\n' "$name" >&2; exit 1 ;;
    esac
    result=0
    env -i PATH="$PATH" GITHUB_EVENT_NAME="$event" GITHUB_HEAD_REF="$head" \
        GITHUB_STEP_SUMMARY="$fixture.summary" \
        timeout 10s bash "$fixture" || result=$?
    if [[ "$name" == pass-* ]]; then
        [[ "$result" -eq 0 ]]
        grep -Fq 'All required jobs passed' "$fixture.summary"
    else
        [[ "$result" -eq 1 ]]
        if [[ "$name" == fail-cancelled-workflow ]]; then
            grep -Fq 'Workflow cancelled' "$fixture.summary"
        else
            grep -Fq 'A required job failed' "$fixture.summary"
        fi
    fi
    printf 'PASS: %s\n' "$name"
done
