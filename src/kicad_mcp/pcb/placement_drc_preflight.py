"""Native DRC non-regression evidence for file-backed placement candidates."""

from __future__ import annotations

import json
import secrets
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from ..path_safety import assert_within
from ..validation.drc_report import (
    Report,
    ReportEntry,
    connectivity_evidence_problems,
    newly_reported_drc_violations,
    report_entries,
    unconnected_nets,
)
from ..validation.drc_runner import classify_drc_report

RunCli = Callable[..., tuple[int, str, str]]
_CUSTOM_RULE_SUFFIX = ".kicad_dru"


class PlacementDrcError(ValueError):
    """Native placement non-regression could not be established."""


class _PlacementDrcRegressionError(PlacementDrcError):
    """Complete evidence establishes a candidate regression."""


class PlacementConnectivityRegressionError(_PlacementDrcRegressionError):
    """Comparable native reports show additional unconnected items on a net."""


@dataclass(frozen=True, slots=True)
class PlacementDrcEvidence:
    """Project settings captured for the disposable native DRC runs."""

    project_file: Path
    project_bytes: bytes
    custom_rule_bytes: bytes | None = None
    selected_index: int = 0

    @property
    def used_fallback(self) -> bool:
        return self.selected_index != 0

    def verify_sources(self) -> None:
        try:
            unchanged = (
                not self.project_file.is_symlink()
                and self.project_file.read_bytes() == self.project_bytes
                and _read_custom_rules(self.project_file.with_suffix(_CUSTOM_RULE_SUFFIX))
                == self.custom_rule_bytes
            )
        except OSError as exc:
            raise PlacementDrcError("Project DRC settings are unavailable.") from exc
        if not unchanged:
            raise PlacementDrcError(
                "Project DRC settings or custom rules changed during auto-placement."
            )


def _read_custom_rules(rules_file: Path) -> bytes | None:
    try:
        mode = rules_file.lstat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise PlacementDrcError("Custom DRC rules must be a regular project file.")
    return rules_file.read_bytes()


def _capture_project(project_file: Path) -> PlacementDrcEvidence:
    if project_file.is_symlink() or not project_file.is_file():
        raise PlacementDrcError("Native project DRC settings are unavailable.")
    data = project_file.read_bytes()
    if not isinstance(json.loads(data), dict):
        raise PlacementDrcError("Native project DRC settings are malformed.")
    rules = _read_custom_rules(project_file.with_suffix(_CUSTOM_RULE_SUFFIX))
    evidence = PlacementDrcEvidence(project_file, data, rules)
    evidence.verify_sources()
    return evidence


def _run_report(run_cli: RunCli, board: Path) -> Report:
    report_path = board.with_name("placement-drc.json")
    code, _, _ = run_cli(
        "pcb",
        "drc",
        "--format",
        "json",
        "--severity-all",
        "--exit-code-violations",
        "--output",
        str(report_path),
        str(board),
        timeout=15.0,
    )
    if code not in (0, 5) or not report_path.is_file():
        raise PlacementDrcError("Native DRC did not complete; retry with a working KiCad CLI.")
    parsed = json.loads(report_path.read_text(encoding="utf-8"))
    status, _ = classify_drc_report(parsed)
    if status not in ("clean", "findings"):
        raise PlacementDrcError("Native DRC report is malformed.")
    report = cast(Report, parsed)
    severities = report.get("included_severities")
    if not isinstance(severities, list) or not all(
        severity in severities for severity in ("error", "warning", "exclusion")
    ):
        raise PlacementDrcError("Native DRC report does not include all severities.")
    ignored = report.get("ignored_checks")
    if not isinstance(ignored, list) or any(
        not isinstance(entry, dict) or not isinstance(entry.get("key"), str) for entry in ignored
    ):
        raise PlacementDrcError("Native DRC report does not identify ignored checks.")
    if connectivity_evidence_problems(report):
        raise PlacementDrcError("Native DRC connectivity evidence is unavailable.")
    return report


def _prepare_board(folder: Path, content: str, evidence: PlacementDrcEvidence) -> Path:
    folder.mkdir()
    project = folder / evidence.project_file.name
    project.write_bytes(evidence.project_bytes)
    if evidence.custom_rule_bytes is not None:
        project.with_suffix(_CUSTOM_RULE_SUFFIX).write_bytes(evidence.custom_rule_bytes)
    board = project.with_suffix(".kicad_pcb")
    board.write_text(content, encoding="utf-8")
    return board


def _verify_rule_loading(run_cli: RunCli, probe: Path, report: Report) -> None:
    # Only the disposable probe receives the marker. The original rule bytes
    # remain intact on the two boards used for the actual comparison.
    marker = f"KICAD_MCP_PLACEMENT_RULE_WITNESS_{secrets.token_hex(8)}"
    sentinel = (
        f'\n(rule "{marker}" (constraint courtyard_clearance (min 500mm)) (severity error))\n'
    )
    with probe.with_suffix(_CUSTOM_RULE_SUFFIX).open("ab") as rules:
        rules.write(sentinel.encode("utf-8"))
    witnessed = _run_report(run_cli, probe)
    ignored_courtyard = any(
        entry.get("key") == "courtyards_overlap"
        for entry in report_entries(report, "ignored_checks")
    )
    if (
        ignored_courtyard
        or witnessed["ignored_checks"] != report["ignored_checks"]
        or not any(
            entry.get("type") == "courtyards_overlap"
            and entry.get("severity") == "error"
            and marker in str(entry.get("description", ""))
            for entry in report_entries(witnessed, "violations")
        )
    ):
        raise PlacementDrcError(
            "Native custom DRC rule loading could not be verified for auto-placement; "
            "place manually or disable auto_place."
        )


def _unconnected_regression_message(
    previous: dict[str, list[ReportEntry]], current: dict[str, list[ReportEntry]]
) -> str | None:
    increases = []
    for net, entries in current.items():
        before, after = len(previous.get(net, [])), len(entries)
        if after > before:
            increases.append((net, before, after))
    if not increases:
        return None
    details = []
    for net, before, after in sorted(increases)[:5]:
        # Net names are report data, not instructions. Quote control characters
        # and bound diagnostic size without changing the comparison identity.
        name = json.dumps(net[:80])
        if len(net) > 80:
            name += " (truncated)"
        details.append(f"{name}: {before} -> {after} (+{after - before})")
    if len(increases) > 5:
        details.append(f"{len(increases) - 5} more net(s)")
    return (
        "Native DRC found additional unconnected items on a net: "
        + "; ".join(details)
        + ". Inspect these nets for unintended pad contact or disconnected copper "
        "before retrying. This is not proof that the board is infeasible."
    )


def _compare_reports(before: Report, after: Report) -> None:
    if before["ignored_checks"] != after["ignored_checks"]:
        raise PlacementDrcError("Native DRC check settings changed during auto-placement.")
    previous, unknown_before = unconnected_nets(report_entries(before, "unconnected_items"))
    current, unknown_after = unconnected_nets(report_entries(after, "unconnected_items"))
    if unknown_before or unknown_after:
        raise PlacementDrcError("Native DRC could not identify unconnected nets.")
    introduced = newly_reported_drc_violations(before, after)
    if introduced:
        kinds = sorted({str(item["type"]) for item in introduced})
        raise _PlacementDrcRegressionError(
            f"Native DRC introduced {len(introduced)} finding(s): " + ", ".join(kinds[:5])
        )
    regression = _unconnected_regression_message(previous, current)
    if regression is not None:
        raise PlacementConnectivityRegressionError(regression)


def _report_for_content(
    workspace: Path,
    name: str,
    content: str,
    evidence: PlacementDrcEvidence,
    run_cli: RunCli,
) -> Report:
    board = _prepare_board(workspace / name, content, evidence)
    report = _run_report(run_cli, board)
    if evidence.custom_rule_bytes is not None:
        probe = _prepare_board(workspace / f"{name}-probe", content, evidence)
        _verify_rule_loading(run_cli, probe, report)
    return report


def _compare_candidates(
    workspace: Path,
    baseline: str,
    candidates: tuple[str | None, ...],
    evidence: PlacementDrcEvidence,
    run_cli: RunCli,
) -> PlacementDrcEvidence:
    before = _report_for_content(workspace, "baseline", baseline, evidence, run_cli)
    seen = {baseline}
    regression: _PlacementDrcRegressionError | None = None
    for index, content in enumerate(candidates):
        if content is None or content in seen:
            continue
        seen.add(content)
        evidence.verify_sources()
        name = ("candidate", "fallback", "fallback-2")[index]
        after = _report_for_content(workspace, name, content, evidence, run_cli)
        try:
            _compare_reports(before=before, after=after)
        except _PlacementDrcRegressionError as exc:
            regression = exc
            continue
        return PlacementDrcEvidence(
            project_file=evidence.project_file,
            project_bytes=evidence.project_bytes,
            custom_rule_bytes=evidence.custom_rule_bytes,
            selected_index=index,
        )
    if regression is not None:
        evidence.verify_sources()
        raise regression
    raise PlacementDrcError("No distinct placement candidate could be verified.")


def run_placement_drc_preflight(
    baseline: str,
    candidate: str,
    *,
    project_file: Path,
    project_root: Path,
    workspace_root: Path,
    run_cli: RunCli,
    fallback_candidate: str | None = None,
    final_fallback_candidate: str | None = None,
) -> PlacementDrcEvidence:
    """Compare native DRC findings before any candidate is written to the real board.

    All reports use the same captured project settings and custom rule bytes.
    Custom rules additionally require a native courtyard witness on separate copies.
    At most two distinct alternatives may be checked against the same baseline,
    only after complete evidence establishes regression in the preceding candidate.
    This is non-regression of reported checks, not a clean DRC or manufacturing claim.
    """
    if candidate == baseline:
        raise PlacementDrcError("No distinct placement candidate could be verified.")
    try:
        assert_within(project_root, project_file)
        assert_within(workspace_root, project_file)
        rules_file = project_file.with_suffix(_CUSTOM_RULE_SUFFIX)
        assert_within(project_root, rules_file)
        assert_within(workspace_root, rules_file)
        evidence = _capture_project(project_file)
        with TemporaryDirectory(prefix="kicad-placement-drc-") as workspace:
            evidence = _compare_candidates(
                Path(workspace),
                baseline,
                (candidate, fallback_candidate, final_fallback_candidate),
                evidence,
                run_cli,
            )
        evidence.verify_sources()
        return evidence
    except PlacementDrcError:
        raise
    except (OSError, ValueError) as exc:
        raise PlacementDrcError("Native DRC evidence could not be read or prepared.") from exc
