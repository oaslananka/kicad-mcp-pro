"""Native DRC acceptance boundary for file-backed placement."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kicad_mcp.pcb.placement_drc_preflight import (
    PlacementDrcError,
    PlacementDrcEvidence,
    run_placement_drc_preflight,
)

BASELINE = "(kicad_pcb (generator baseline))"
CANDIDATE = "(kicad_pcb (generator candidate))"


def _finding(uid: str) -> dict[str, object]:
    return {
        "type": "silk_edge_clearance",
        "severity": "warning",
        "description": "Silkscreen clipped by board edge",
        "items": [{"uuid": uid, "pos": {"x": 1, "y": 2}}],
    }


def _open(net: str) -> dict[str, object]:
    return {"items": [{"description": f"Pad 1 [{net}] of R1 on F.Cu"}]}


def _report(
    *, violations: list[dict[str, object]] | None = None, nets: tuple[str, ...] = ()
) -> dict[str, object]:
    return {
        "violations": violations or [],
        "unconnected_items": [_open(net) for net in nets],
        "included_severities": ["error", "warning", "exclusion"],
        "ignored_checks": [],
    }


@pytest.fixture
def project(tmp_path: Path) -> Path:
    path = tmp_path / "project" / "demo.kicad_pro"
    path.parent.mkdir()
    path.write_text('{"meta": {"version": 1}}', encoding="utf-8")
    return path


def _run(
    project: Path, before: dict[str, object], after: dict[str, object]
) -> PlacementDrcEvidence:
    reports = iter([before, after])
    calls: list[Path] = []
    original = project.read_bytes()

    def cli(*args: str, timeout: float) -> tuple[int, str, str]:
        assert timeout == 15
        assert args[:4] == ("pcb", "drc", "--format", "json")
        assert "--severity-all" in args
        assert "--exit-code-violations" in args
        assert "--save-board" not in args
        board = Path(args[-1])
        assert board.parent != project.parent
        assert board.with_suffix(".kicad_pro").read_bytes() == original
        assert board.read_text(encoding="utf-8") == (BASELINE if not calls else CANDIDATE)
        calls.append(board)
        report = next(reports)
        Path(args[-2]).write_text(json.dumps(report), encoding="utf-8")
        return 5 if report.get("violations") or report.get("unconnected_items") else 0, "", ""

    evidence = run_placement_drc_preflight(
        BASELINE,
        CANDIDATE,
        project_file=project,
        project_root=project.parent,
        workspace_root=project.parent,
        run_cli=cli,
    )
    assert len(calls) == 2
    assert not any(path.exists() for path in calls)
    assert project.read_bytes() == original
    return evidence


@pytest.mark.parametrize("existing", [False, True])
def test_accepts_nonregressing_reports(project: Path, existing: bool) -> None:
    findings = [_finding("existing")] if existing else []
    report = _report(violations=findings, nets=("GND",))
    evidence = _run(project, report, report)
    evidence.verify_sources()


def test_rejects_same_count_replaced_warning(project: Path) -> None:
    before = _report(violations=[_finding("old")])
    after = _report(violations=[_finding("new")])
    with pytest.raises(PlacementDrcError, match="silk_edge_clearance"):
        _run(project, before, after)


def test_rejects_new_open_net_even_if_total_unchanged(project: Path) -> None:
    before = _report(nets=("GND",))
    after = _report(nets=("VCC",))
    with pytest.raises(PlacementDrcError, match="additional unconnected"):
        _run(project, before, after)


def test_rejects_regression_on_already_open_net(project: Path) -> None:
    before = _report(nets=("GND",))
    after = _report(nets=("GND", "GND"))
    with pytest.raises(PlacementDrcError, match="additional unconnected"):
        _run(project, before, after)


def test_accepts_fewer_unconnected_items(project: Path) -> None:
    _run(project, _report(nets=("GND", "GND")), _report(nets=("GND",)))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"included_severities": ["error"]}, "all severities"),
        ({"ignored_checks": "bad"}, "ignored checks"),
        ({"ignored_checks": [{"key": "unconnected_items"}]}, "connectivity evidence"),
        ({"ignored_checks": [{"key": "silk_edge_clearance"}]}, "settings changed"),
        ({"unconnected_items": None}, "malformed"),
        ({"unconnected_items": [{"items": []}]}, "identify unconnected"),
        ({"violations": [{"items": []}]}, "evidence could not"),
    ],
)
def test_rejects_invalid_or_incomplete_evidence(
    project: Path, change: dict[str, object], message: str
) -> None:
    before = _report()
    after = {**_report(), **change}
    with pytest.raises(PlacementDrcError, match=message):
        _run(project, before, after)


@pytest.mark.parametrize("code", [1, 124])
def test_non_success_exit_cannot_be_accepted(project: Path, code: int) -> None:
    def cli(*args: str, timeout: float) -> tuple[int, str, str]:
        Path(args[-2]).write_text(json.dumps(_report()), encoding="utf-8")
        return code, "", ""

    with pytest.raises(PlacementDrcError, match="did not complete"):
        run_placement_drc_preflight(
            BASELINE,
            CANDIDATE,
            project_file=project,
            project_root=project.parent,
            workspace_root=project.parent,
            run_cli=cli,
        )


def test_rejects_missing_report(project: Path) -> None:
    with pytest.raises(PlacementDrcError, match="did not complete"):
        run_placement_drc_preflight(
            BASELINE,
            CANDIDATE,
            project_file=project,
            project_root=project.parent,
            workspace_root=project.parent,
            run_cli=lambda *args, **kwargs: (0, "", ""),
        )


@pytest.mark.parametrize("change", ["custom", "missing", "malformed", "outside"])
def test_rejects_unverified_rule_context_without_running_cli(project: Path, change: str) -> None:
    root = project.parent
    if change == "custom":
        project.with_suffix(".kicad_dru").write_text("(version 1)", encoding="utf-8")
    elif change == "missing":
        project.unlink()
    elif change == "malformed":
        project.write_text("[]", encoding="utf-8")
    else:
        root = root / "different"
    with pytest.raises(PlacementDrcError):
        run_placement_drc_preflight(
            BASELINE,
            CANDIDATE,
            project_file=project,
            project_root=root,
            workspace_root=project.parent,
            run_cli=lambda *args, **kwargs: pytest.fail("Must not run DRC on unknown settings"),
        )


@pytest.mark.parametrize("change", ["changed", "removed", "custom"])
def test_rejects_rule_changes_after_preflight(project: Path, change: str) -> None:
    evidence = _run(project, _report(), _report())
    if change == "changed":
        project.write_text("{}", encoding="utf-8")
    elif change == "removed":
        project.unlink()
    else:
        project.with_suffix(".kicad_dru").write_text("(version 1)", encoding="utf-8")
    with pytest.raises(PlacementDrcError):
        evidence.verify_sources()
