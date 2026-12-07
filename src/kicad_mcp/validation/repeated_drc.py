"""Bounded three-run PCB DRC evidence; independent of the MCP transport."""

from __future__ import annotations

import hashlib
import json
import stat
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import UnsafePathError
from ..path_safety import assert_within
from .drc_report import (
    Report,
    ReportEntry,
    _violation_identity,
    connectivity_evidence_problems,
    report_completeness_problems,
    report_entries,
)
from .drc_runner import DrcRunResult, classify_drc_report

REPEAT_RUNS = 3
_CHANNELS = ("violations", "unconnected_items", "items_not_passing_courtyard")
Fingerprints = dict[str, str | None]


def input_fingerprints(board: Path, workspace: Path) -> Fingerprints:
    """Hash only contained native input files; record absent optional siblings."""
    paths = (
        board,
        board.with_suffix(".kicad_pro"),
        board.with_suffix(".kicad_dru"),
        board.parent / "fp-lib-table",
        board.parent / "sym-lib-table",
    )
    result: Fingerprints = {}
    for path in paths:
        assert_within(workspace, path)
        try:
            if not stat.S_ISREG(path.stat().st_mode):
                raise ValueError("PCB and rule inputs must be regular files.")
            with path.open("rb") as stream:
                result[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
        except FileNotFoundError:
            if path == board:
                raise
            result[path.name] = None
    return result


@dataclass(slots=True)
class RepeatedDrcEvidence:
    """Union is observed evidence, never proof of completeness by itself."""

    report: Report | None = None
    runs: list[dict[str, object]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    baseline: Fingerprints = field(default_factory=dict)
    completed: int = 0
    unstable: bool = False


def _policy_signature(report: Report) -> str:
    version = report.get("kicad_version")
    severities = report.get("included_severities")
    ignored = report.get("ignored_checks")
    if not isinstance(version, str) or not version:
        raise ValueError("DRC version is unavailable.")
    if (
        not isinstance(severities, list)
        or any(not isinstance(s, str) for s in severities)
        or not {"error", "warning", "exclusion"}.issubset(severities)
    ):
        raise ValueError("DRC report does not attest all requested severities.")
    if not isinstance(ignored, list) or any(
        not isinstance(x, dict) or not isinstance(x.get("key"), str) for x in ignored
    ):
        raise ValueError("DRC ignored-check policy metadata is unavailable or malformed.")
    return json.dumps(
        [
            version,
            sorted(severities),
            sorted(json.dumps(x, sort_keys=True) for x in ignored),
            report.get("coordinate_units"),
        ],
        sort_keys=True,
    )


def refill_policy_problems(stored: Report, refilled: Report) -> list[str]:
    """Check comparable policy and connectivity evidence in the scratch refill."""
    problems = connectivity_evidence_problems(refilled)
    try:
        if _policy_signature(stored) != _policy_signature(refilled):
            problems.append("DRC policy metadata changed in the refill probe.")
    except ValueError as exc:
        problems.append(f"Refill probe policy unavailable: {exc}")
    return problems


def _identity_groups(report: Report) -> dict[str, dict[str, list[ReportEntry]]]:
    grouped: dict[str, dict[str, list[ReportEntry]]] = {}
    for channel in _CHANNELS:
        entries: dict[str, list[ReportEntry]] = {}
        for entry in report_entries(report, channel):
            entries.setdefault(_violation_identity(entry), []).append(entry)
        grouped[channel] = entries
    return grouped


def _counts(groups: dict[str, dict[str, list[ReportEntry]]]) -> dict[str, Counter[str]]:
    return {
        channel: Counter({key: len(rows) for key, rows in items.items()})
        for channel, items in groups.items()
    }


def _merge_groups(
    union: dict[str, dict[str, list[ReportEntry]]],
    observed: dict[str, dict[str, list[ReportEntry]]],
) -> None:
    for channel, groups in observed.items():
        for key, entries in groups.items():
            if len(entries) > len(union[channel].get(key, [])):
                union[channel][key] = entries


def _observe_run(
    native: DrcRunResult,
    number: int,
    result: RepeatedDrcEvidence,
) -> tuple[Report, str, dict[str, dict[str, list[ReportEntry]]]]:
    report = native.report
    status, error = classify_drc_report(report)
    if (
        native.status not in {"clean", "findings"}
        or report is None
        or status == "malformed"
        or native.return_code not in {0, 5}
    ):
        raise ValueError(
            f"DRC run {number} unavailable or malformed: "
            f"{native.error or error or f'exit {native.return_code}'}"
        )
    problems = [
        *connectivity_evidence_problems(report),
        *report_completeness_problems(report),
    ]
    result.problems.extend(f"Run {number}: {p}" for p in problems)
    return report, _policy_signature(report), _identity_groups(report)


def _finalize(
    result: RepeatedDrcEvidence,
    union: dict[str, dict[str, list[ReportEntry]]],
) -> RepeatedDrcEvidence:
    if result.unstable:
        result.problems.append("DRC findings changed between runs; evidence is unstable.")
    if result.completed != REPEAT_RUNS:
        result.problems.append(f"Only {result.completed}/{REPEAT_RUNS} DRC runs completed.")
    if result.report is not None:
        for channel, entries_by_identity in union.items():
            result.report[channel] = [
                entry for key in sorted(entries_by_identity) for entry in entries_by_identity[key]
            ]
        if result.problems:
            result.report["list_complete"] = False
    return result


def collect_repeated_drc(
    run: Callable[[int], DrcRunResult],
    fingerprint: Callable[[], Fingerprints],
) -> RepeatedDrcEvidence:
    """Collect at most three runs, stopping on drift or unavailable evidence.

    The caller supplies a deadline-aware native runner. Capped results still
    contribute to the union, but cannot establish a complete gate.
    """
    result = RepeatedDrcEvidence()
    union: dict[str, dict[str, list[ReportEntry]]] = {key: {} for key in _CHANNELS}
    first_counts: dict[str, Counter[str]] | None = None
    first_policy: str | None = None
    try:
        result.baseline = fingerprint()
        for number in range(1, REPEAT_RUNS + 1):
            if fingerprint() != result.baseline:
                result.problems.append("PCB or rule input changed before a DRC run.")
                break
            native = run(number)
            row: dict[str, object] = {
                "run": number,
                "report_path": str(native.path),
                "status": native.status,
                "return_code": native.return_code,
            }
            result.runs.append(row)
            if fingerprint() != result.baseline:
                result.problems.append("PCB or rule input changed during a DRC run.")
                break
            try:
                report, policy, groups = _observe_run(native, number, result)
            except ValueError as exc:
                result.problems.append(f"Run {number}: {exc}")
                break
            if first_policy is not None and policy != first_policy:
                result.problems.append("DRC policy metadata changed between runs.")
                break
            first_policy = policy
            counts = _counts(groups)
            row["counts"] = {key: sum(value.values()) for key, value in counts.items()}
            row["policy"] = json.loads(policy)
            if first_counts is None:
                first_counts = counts
                result.report = dict(report)
            elif counts != first_counts:
                result.unstable = True
            _merge_groups(union, groups)
            result.completed += 1
    except (OSError, UnsafePathError, ValueError):
        result.problems.append("PCB or rule input could not be safely fingerprinted or read.")
    return _finalize(result, union)
