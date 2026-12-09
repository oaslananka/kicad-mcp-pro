"""Create and verify same-workflow coverage artifacts using immutable run identity.

The artifact is an *internal* report hand-off, not an authorization token. Both
producer and consumer must belong to one GitHub Actions workflow run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

COVERAGE_FILE = Path("coverage.xml")
MANIFEST_FILE = Path("ci-coverage-manifest.json")
JS_MANIFEST_FILE = Path("ci-js-coverage-manifest.json")
JS_REPORTS = {
    "cloud_sha256": Path("apps/cloud/coverage/lcov-sonar.info"),
    "apps_sdk_sha256": Path("integrations/chatgpt-app/apps-sdk/coverage/lcov-sonar.info"),
}
COMMIT_RE = re.compile(r"[0-9a-f]{40}\Z")


def _sha256(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Coverage artifact must be a regular file: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest_for(
    *, sha: str, run_id: int, attempt: int, report_set: str = "python"
) -> dict[str, str | int]:
    if not COMMIT_RE.fullmatch(sha) or run_id < 1 or attempt < 1:
        raise ValueError("Invalid coverage run identity")
    if report_set == "python":
        reports = {"coverage_sha256": COVERAGE_FILE}
    elif report_set == "javascript":
        reports = JS_REPORTS
    else:
        raise ValueError("Unknown coverage report set")
    return {
        "schema_version": 1,
        "commit": sha,
        "run_id": run_id,
        "attempt": attempt,
        **{key: _sha256(path) for key, path in reports.items()},
    }


def _manifest_path(report_set: str) -> Path:
    return JS_MANIFEST_FILE if report_set == "javascript" else MANIFEST_FILE


def write_manifest(*, sha: str, run_id: int, attempt: int, report_set: str = "python") -> None:
    path = _manifest_path(report_set)
    if path.is_symlink():
        raise ValueError("Coverage manifest cannot be a symlink")
    data = manifest_for(sha=sha, run_id=run_id, attempt=attempt, report_set=report_set)
    path.write_text(json.dumps(data, sort_keys=True) + "\n", encoding="utf-8")


def verify_manifest(*, sha: str, run_id: int, attempt: int, report_set: str = "python") -> None:
    path = _manifest_path(report_set)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Coverage manifest must be a regular file")
    expected = manifest_for(sha=sha, run_id=run_id, attempt=attempt, report_set=report_set)
    received = json.loads(path.read_text(encoding="utf-8"))
    if received != expected:
        raise ValueError("Coverage report is missing, tampered with, or from a different run")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("create", "verify"))
    parser.add_argument("--sha", required=True)
    parser.add_argument("--run-id", required=True, type=int)
    parser.add_argument("--attempt", required=True, type=int)
    parser.add_argument("--report-set", choices=("python", "javascript"), default="python")
    args = parser.parse_args()
    try:
        if args.operation == "create":
            write_manifest(
                sha=args.sha, run_id=args.run_id, attempt=args.attempt, report_set=args.report_set
            )
        else:
            verify_manifest(
                sha=args.sha, run_id=args.run_id, attempt=args.attempt, report_set=args.report_set
            )
    except (OSError, ValueError, TypeError) as exc:
        parser.exit(1, f"coverage identity check failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
