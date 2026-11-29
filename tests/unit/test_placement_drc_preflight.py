"""Native DRC acceptance boundary for file-backed placement."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from kicad_mcp.pcb.placement_drc_preflight import (
    PlacementConnectivityRegressionError,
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


def test_refusal_identifies_net_and_before_after_counts(project: Path) -> None:
    before = _report(nets=("GND", "GND", "UART_RX"))
    after = _report(nets=("GND", "GND", "GND", "USB_D_P"))
    with pytest.raises(
        PlacementConnectivityRegressionError, match="additional unconnected"
    ) as error:
        _run(project, before, after)
    message = str(error.value)
    assert '"GND": 2 -> 3 (+1)' in message
    assert '"USB_D_P": 0 -> 1 (+1)' in message
    assert "UART_RX" not in message
    assert "Inspect" in message


def test_refusal_limits_net_details_and_escapes_untrusted_names(project: Path) -> None:
    long_name = "A" * 5000
    untrusted = 'B\n\x1b"\u202e'
    names = (long_name, untrusted, "C", "D", "E", "F", "G")
    before = _report()
    after = _report(nets=tuple(reversed(names)))
    with pytest.raises(PlacementDrcError, match="additional unconnected") as error:
        _run(project, before, after)
    message = str(error.value)
    assert "2 more net(s)" in message
    assert '"C": 0 -> 1 (+1)' in message
    assert '"E": 0 -> 1 (+1)' in message
    assert '"F":' not in message
    assert json.dumps(untrusted) in message
    assert "\n" not in message
    assert "\x1b" not in message
    assert "\u202e" not in message
    assert len(message) < 1000
    assert long_name not in message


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


@pytest.mark.parametrize("change", ["directory", "missing", "malformed", "outside"])
def test_rejects_unverified_rule_context_without_running_cli(project: Path, change: str) -> None:
    root = project.parent
    if change == "directory":
        project.with_suffix(".kicad_dru").mkdir()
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


_CUSTOM_RULES = b'(version 1)\n(rule "user courtyard" (constraint courtyard_clearance (min 1mm)))\n'


def _custom_probe_report(data: bytes, markers: set[str], failure: str | None) -> dict[str, object]:
    assert data.startswith(_CUSTOM_RULES)
    marker = data[len(_CUSTOM_RULES) :].decode().split('"')[1]
    assert marker.startswith("KICAD_MCP_PLACEMENT_RULE_WITNESS_")
    assert marker not in markers
    markers.add(marker)
    finding = {
        **_finding("witness"),
        "type": "courtyards_overlap",
        "severity": "error",
        "description": f"Rule '{marker}'",
    }
    if failure == "missing":
        return _report()
    report = _report(violations=[finding])
    if failure == "ignored":
        report["ignored_checks"] = [{"key": "courtyards_overlap"}]
    elif failure:
        key = {"marker": "description", "severity": "severity", "type": "type"}[failure]
        finding[key] = "wrong"
    return report


def _run_custom(
    project: Path,
    *,
    witness_failure: tuple[str, str] | None = None,
    change_rules: bool = False,
    disabled: bool = False,
    candidate_report: dict[str, object] | None = None,
) -> PlacementDrcEvidence:
    rules = project.with_suffix(".kicad_dru")
    rules.write_bytes(_CUSTOM_RULES)
    original = project.read_bytes()
    calls: list[Path] = []
    markers: set[str] = set()

    def cli(*args: str, timeout: float) -> tuple[int, str, str]:
        board = Path(args[-1])
        name = board.parent.name
        assert timeout == 15
        assert board.with_suffix(".kicad_pro").read_bytes() == original
        assert board.read_text(encoding="utf-8") == (
            BASELINE if name.startswith("baseline") else CANDIDATE
        )
        data = board.with_suffix(".kicad_dru").read_bytes()
        calls.append(board)
        report = candidate_report if name == "candidate" and candidate_report else _report()
        if name.endswith("-probe"):
            failure = witness_failure[1] if witness_failure and name == witness_failure[0] else None
            report = _custom_probe_report(data, markers, failure)
        else:
            assert data == _CUSTOM_RULES
        if disabled:
            report["ignored_checks"] = [{"key": "courtyards_overlap"}]
        if change_rules and name == "candidate-probe":
            rules.write_bytes(b"(version 1)\n")
        Path(args[-2]).write_text(json.dumps(report), encoding="utf-8")
        return 5 if report.get("violations") else 0, "", ""

    evidence = run_placement_drc_preflight(
        BASELINE,
        CANDIDATE,
        project_file=project,
        project_root=project.parent,
        workspace_root=project.parent,
        run_cli=cli,
    )
    assert [board.parent.name for board in calls] == [
        "baseline",
        "baseline-probe",
        "candidate",
        "candidate-probe",
    ]
    assert len(markers) == 2
    assert not any(board.exists() for board in calls)
    assert rules.read_bytes() == _CUSTOM_RULES
    return evidence


def test_custom_rules_require_independent_witnesses(project: Path) -> None:
    evidence = _run_custom(project)
    evidence.verify_sources()


@pytest.mark.parametrize(
    "failure",
    [
        ("baseline-probe", "missing"),
        ("candidate-probe", "missing"),
        ("candidate-probe", "marker"),
        ("candidate-probe", "severity"),
        ("candidate-probe", "type"),
        ("candidate-probe", "ignored"),
    ],
)
def test_custom_rule_missing_or_invalid_witness_refuses_placement(
    project: Path, failure: tuple[str, str]
) -> None:
    with pytest.raises(PlacementDrcError, match="rule loading"):
        _run_custom(project, witness_failure=failure)
    assert project.with_suffix(".kicad_dru").read_bytes() == _CUSTOM_RULES


def test_custom_rule_witness_does_not_replace_actual_findings(project: Path) -> None:
    candidate = _report(violations=[_finding("new")])
    with pytest.raises(PlacementDrcError, match="silk_edge_clearance"):
        _run_custom(project, candidate_report=candidate)


def test_custom_rule_change_during_preflight_rejected(project: Path) -> None:
    with pytest.raises(PlacementDrcError, match="custom rules changed"):
        _run_custom(project, change_rules=True)


@pytest.mark.parametrize("remove", [False, True])
def test_custom_rule_change_after_preflight_rejected(project: Path, remove: bool) -> None:
    evidence = _run_custom(project)
    rules = project.with_suffix(".kicad_dru")
    if remove:
        rules.unlink()
    else:
        rules.write_bytes(b"(version 1)\n")
    with pytest.raises(PlacementDrcError, match="custom rules changed"):
        evidence.verify_sources()


def test_custom_rule_symlink_rejected(project: Path) -> None:
    target = project.parent / "other.kicad_dru"
    target.write_bytes(_CUSTOM_RULES)
    try:
        project.with_suffix(".kicad_dru").symlink_to(target)
    except OSError:
        pytest.skip("Symlinks unavailable on this device")
    with pytest.raises(PlacementDrcError, match="regular project file"):
        run_placement_drc_preflight(
            BASELINE,
            CANDIDATE,
            project_file=project,
            project_root=project.parent,
            workspace_root=project.parent,
            run_cli=lambda *args, **kwargs: pytest.fail("Must not follow custom-rule symlinks"),
        )
    assert target.read_bytes() == _CUSTOM_RULES


def test_disabled_courtyard_check_cannot_prove_rule_loading(project: Path) -> None:
    with pytest.raises(PlacementDrcError, match="rule loading"):
        _run_custom(project, disabled=True)


@pytest.mark.parametrize(
    ("failure", "expected_names", "accept"),
    [
        ("finding", ["baseline", "candidate", "fallback"], True),
        ("open", ["baseline", "candidate", "fallback"], True),
        ("settings", ["baseline", "candidate"], False),
        ("unknown", ["baseline", "candidate"], False),
        ("timeout", ["baseline", "candidate"], False),
        ("source", ["baseline", "candidate"], False),
        ("both", ["baseline", "candidate", "fallback"], False),
        ("clean", ["baseline", "candidate"], True),
    ],
)
def test_batch_preflight_preserves_first_move_only_after_verified_regression(
    project: Path, failure: str, expected_names: list[str], accept: bool
) -> None:
    first = "(kicad_pcb (generator first))"
    calls: list[str] = []
    original = project.read_bytes()

    def cli(*args: str, timeout: float) -> tuple[int, str, str]:
        board = Path(args[-1])
        name = board.parent.name
        calls.append(name)
        assert board.with_suffix(".kicad_pro").read_bytes() == original
        assert (
            board.read_text(encoding="utf-8")
            == {"baseline": BASELINE, "candidate": CANDIDATE, "fallback": first}[name]
        )
        report = _report(nets=("GND",))
        if name == "candidate":
            if failure in ("finding", "both", "source", "unknown"):
                report["violations"] = [_finding("new")]
            if failure == "open":
                report = _report(nets=("GND", "GND"))
            if failure == "unknown":
                report["unconnected_items"] = [{"items": []}]
            if failure == "settings":
                report["ignored_checks"] = [{"key": "silk_edge_clearance"}]
            if failure == "source":
                project.write_text("{}", encoding="utf-8")
            if failure == "timeout":
                return 124, "", ""
        if name == "fallback" and failure == "both":
            report["violations"] = [_finding("another")]
        Path(args[-2]).write_text(json.dumps(report), encoding="utf-8")
        return 5, "", ""

    def run() -> PlacementDrcEvidence:
        return run_placement_drc_preflight(
            BASELINE,
            CANDIDATE,
            project_file=project,
            project_root=project.parent,
            workspace_root=project.parent,
            run_cli=cli,
            fallback_candidate=first,
        )

    if accept:
        evidence = run()
        assert evidence.used_fallback is (failure != "clean")
        evidence.verify_sources()
    else:
        with pytest.raises(PlacementDrcError):
            run()
    assert calls == expected_names


@pytest.mark.parametrize(
    ("mode", "expected", "selected"),
    [
        ("primary", ["baseline", "candidate"], 0),
        ("batch", ["baseline", "candidate", "fallback"], 1),
        ("first", ["baseline", "candidate", "fallback", "fallback-2"], 2),
        ("unknown", ["baseline", "candidate", "fallback"], None),
        ("timeout", ["baseline", "candidate", "fallback"], None),
        ("changed", ["baseline", "candidate", "fallback"], None),
        ("all_bad", ["baseline", "candidate", "fallback", "fallback-2"], None),
    ],
)
def test_three_candidates_share_baseline_and_stop_on_missing_evidence(
    project: Path,
    mode: str,
    expected: list[str],
    selected: int | None,
) -> None:
    calls: list[str] = []
    batch = "(kicad_pcb (generator batch))"
    first = "(kicad_pcb (generator first))"
    original = project.read_bytes()

    def cli(*args: str, timeout: float) -> tuple[int, str, str]:
        board = Path(args[-1])
        name = board.parent.name
        calls.append(name)
        assert board.with_suffix(".kicad_pro").read_bytes() == original
        assert (
            board.read_text(encoding="utf-8")
            == {
                "baseline": BASELINE,
                "candidate": CANDIDATE,
                "fallback": batch,
                "fallback-2": first,
            }[name]
        )
        report = _report(nets=("GND",))
        if name == "candidate" and mode != "primary":
            report["violations"] = [_finding("primary")]
        if name == "fallback" and mode not in ("primary", "batch"):
            report["violations"] = [_finding("batch")]
            if mode == "unknown":
                report["unconnected_items"] = [{"items": []}]
            if mode == "timeout":
                return 124, "", ""
            if mode == "changed":
                project.write_text("{}", encoding="utf-8")
        if name == "fallback-2" and mode == "all_bad":
            report["violations"] = [_finding("first")]
        Path(args[-2]).write_text(json.dumps(report), encoding="utf-8")
        return 5, "", ""

    def run() -> PlacementDrcEvidence:
        return run_placement_drc_preflight(
            BASELINE,
            CANDIDATE,
            project_file=project,
            project_root=project.parent,
            workspace_root=project.parent,
            run_cli=cli,
            fallback_candidate=batch,
            final_fallback_candidate=first,
        )

    if selected is None:
        with pytest.raises(PlacementDrcError):
            run()
    else:
        evidence = run()
        assert evidence.selected_index == selected
        assert evidence.used_fallback is (selected != 0)
        evidence.verify_sources()
    assert calls == expected


def test_unchanged_primary_does_not_authorize_alternative(project: Path) -> None:
    with pytest.raises(PlacementDrcError, match="distinct placement candidate"):
        run_placement_drc_preflight(
            BASELINE,
            BASELINE,
            project_file=project,
            project_root=project.parent,
            workspace_root=project.parent,
            fallback_candidate=CANDIDATE,
            run_cli=lambda *args, **kwargs: pytest.fail("No candidate regression was established"),
        )


def test_duplicate_alternatives_do_not_repeat_native_checks(project: Path) -> None:
    calls: list[str] = []

    def cli(*args: str, timeout: float) -> tuple[int, str, str]:
        board = Path(args[-1])
        calls.append(board.parent.name)
        report = _report()
        if board.parent.name != "baseline":
            report["violations"] = [_finding("new")]
        Path(args[-2]).write_text(json.dumps(report), encoding="utf-8")
        return 5, "", ""

    with pytest.raises(PlacementDrcError, match="introduced"):
        run_placement_drc_preflight(
            BASELINE,
            CANDIDATE,
            project_file=project,
            project_root=project.parent,
            workspace_root=project.parent,
            run_cli=cli,
            fallback_candidate=CANDIDATE,
            final_fallback_candidate=BASELINE,
        )
    assert calls == ["baseline", "candidate"]


def test_changed_project_cannot_supply_connectivity_review(project: Path) -> None:
    def cli(*args: str, timeout: float) -> tuple[int, str, str]:
        candidate = Path(args[-1]).parent.name == "candidate"
        report = _report(nets=("GND", "GND") if candidate else ("GND",))
        Path(args[-2]).write_text(json.dumps(report), encoding="utf-8")
        if candidate:
            project.write_text("{}", encoding="utf-8")
        return 5, "", ""

    with pytest.raises(PlacementDrcError, match="settings or custom rules changed") as error:
        run_placement_drc_preflight(
            BASELINE,
            CANDIDATE,
            project_file=project,
            project_root=project.parent,
            workspace_root=project.parent,
            run_cli=cli,
        )
    assert not isinstance(error.value, PlacementConnectivityRegressionError)
