"""Native DRC non-regression evidence for file-backed placement candidates."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from ..path_safety import assert_within
from ..validation.drc_report import (
    Report,
    connectivity_evidence_problems,
    newly_reported_drc_violations,
    report_entries,
    unconnected_nets,
)
from ..validation.drc_runner import classify_drc_report

RunCli = Callable[..., tuple[int, str, str]]


class PlacementDrcError(ValueError):
    """Native placement non-regression could not be established."""


@dataclass(frozen=True, slots=True)
class PlacementDrcEvidence:
    """Project settings captured for both disposable native DRC runs."""

    project_file: Path
    project_bytes: bytes

    def verify_sources(self) -> None:
        rules = self.project_file.with_suffix(".kicad_dru")
        if rules.exists() or rules.is_symlink():
            raise PlacementDrcError(
                "Custom DRC rule loading is not verified for auto-placement; "
                "place manually or disable auto_place."
            )
        try:
            unchanged = (
                not self.project_file.is_symlink()
                and self.project_file.read_bytes() == self.project_bytes
            )
        except OSError as exc:
            raise PlacementDrcError("Project DRC settings are unavailable.") from exc
        if not unchanged:
            raise PlacementDrcError("Project DRC settings changed during auto-placement.")


def _capture_project(project_file: Path) -> PlacementDrcEvidence:
    if project_file.is_symlink() or not project_file.is_file():
        raise PlacementDrcError("Native project DRC settings are unavailable.")
    data = project_file.read_bytes()
    if not isinstance(json.loads(data), dict):
        raise PlacementDrcError("Native project DRC settings are malformed.")
    evidence = PlacementDrcEvidence(project_file, data)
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


def _compare_reports(before: Report, after: Report) -> None:
    if before["ignored_checks"] != after["ignored_checks"]:
        raise PlacementDrcError("Native DRC check settings changed during auto-placement.")
    introduced = newly_reported_drc_violations(before, after)
    if introduced:
        kinds = sorted({str(item["type"]) for item in introduced})
        raise PlacementDrcError(
            f"Native DRC introduced {len(introduced)} finding(s): " + ", ".join(kinds[:5])
        )
    previous, unknown_before = unconnected_nets(report_entries(before, "unconnected_items"))
    current, unknown_after = unconnected_nets(report_entries(after, "unconnected_items"))
    if unknown_before or unknown_after:
        raise PlacementDrcError("Native DRC could not identify unconnected nets.")
    if any(len(entries) > len(previous.get(net, [])) for net, entries in current.items()):
        raise PlacementDrcError("Native DRC found additional unconnected items on a net.")


def run_placement_drc_preflight(
    baseline: str,
    candidate: str,
    *,
    project_file: Path,
    project_root: Path,
    workspace_root: Path,
    run_cli: RunCli,
) -> PlacementDrcEvidence:
    """Compare native DRC findings before any candidate is written to the real board.

    Both runs use the same captured project settings. Custom rules are deliberately
    not accepted until their native loading can be verified for placement-only boards.
    This is non-regression of reported checks, not a clean DRC or manufacturing claim.
    """
    try:
        assert_within(project_root, project_file)
        assert_within(workspace_root, project_file)
        evidence = _capture_project(project_file)
        with TemporaryDirectory(prefix="kicad-placement-drc-") as workspace:
            reports = []
            for name, content in (("baseline", baseline), ("candidate", candidate)):
                folder = Path(workspace) / name
                folder.mkdir()
                (folder / project_file.name).write_bytes(evidence.project_bytes)
                board = folder / project_file.with_suffix(".kicad_pcb").name
                board.write_text(content, encoding="utf-8")
                reports.append(_run_report(run_cli, board))
            before, after = reports
            _compare_reports(before=before, after=after)
        evidence.verify_sources()
        return evidence
    except PlacementDrcError:
        raise
    except (OSError, ValueError) as exc:
        raise PlacementDrcError("Native DRC evidence could not be read or prepared.") from exc
