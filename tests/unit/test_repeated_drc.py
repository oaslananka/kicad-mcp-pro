"""Repeated DRC must preserve findings and fail closed."""

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from kicad_mcp.validation.drc_runner import DrcRunResult
from kicad_mcp.validation.repeated_drc import (
    RepeatedDrcEvidence,
    collect_repeated_drc,
    input_fingerprints,
)


def finding(uid: str, *, severity: str = "error", excluded: bool = False) -> dict[str, Any]:
    return {
        "type": "clearance",
        "severity": severity,
        "excluded": excluded,
        "items": [{"uuid": uid, "pos": {"x": 1, "y": 2}, "description": "track"}],
    }


def report(*items: dict[str, Any]) -> dict[str, object]:
    return {
        "violations": list(items),
        "unconnected_items": [],
        "kicad_version": "10.0.7",
        "included_severities": ["error", "warning", "exclusion"],
        "ignored_checks": [],
    }


def collect(
    tmp_path: Path, reports: list[dict[str, object] | None]
) -> tuple[RepeatedDrcEvidence, list[int]]:
    calls = []

    def run(i: int) -> DrcRunResult:
        calls.append(i)
        r = reports[i - 1]
        return DrcRunResult(
            tmp_path / f"{i}.json",
            "findings" if r is not None else "unavailable",
            r,
            0,
            "",
            None if r is not None else "timed out",
        )

    return collect_repeated_drc(run, lambda: {"board": "hash"}), calls


def test_union_keeps_new_items_max_multiplicity_and_severity(tmp_path: Path) -> None:
    a, b, c = finding("a"), finding("b"), finding("a", severity="warning")
    result, calls = collect(tmp_path, [report(a, a, b), report(b, c), report(a, b)])
    assert calls == [1, 2, 3]
    assert result.report is not None
    assert len(result.report["violations"]) == 4
    assert result.unstable and result.problems and result.completed == 3


def test_reordering_items_and_timestamps_does_not_change_stability(tmp_path: Path) -> None:
    a = finding("a")
    b = deepcopy(a)
    a["items"].append({"uuid": "b"})
    b["items"].insert(0, {"uuid": "b"})
    first = report(a)
    second = report(b)
    second["date"] = "tomorrow"
    result, _ = collect(tmp_path, [first, second, first])
    assert not result.unstable and not result.problems and result.completed == 3


def test_cap_excluded_never_becomes_complete(tmp_path: Path) -> None:
    r = report(*[finding(str(i), excluded=True) for i in range(499)])
    result, calls = collect(tmp_path, [r, r, r])
    assert calls == [1, 2, 3]
    assert any("reporting limit" in p for p in result.problems)
    assert result.report is not None
    assert result.report["list_complete"] is False


def test_partial_result_retains_earlier_evidence(tmp_path: Path) -> None:
    result, calls = collect(tmp_path, [report(finding("a")), None, report()])
    assert calls == [1, 2]
    assert result.completed == 1 and result.problems and len(result.runs) == 2
    assert result.report is not None
    assert result.report["list_complete"] is False


@pytest.mark.parametrize(
    "key,value",
    [
        ("unconnected_items", None),
        ("violations", [{}]),
        ("included_severities", ["error"]),
        ("ignored_checks", [{"key": "unconnected_items"}]),
        ("list_complete", False),
    ],
)
def test_inadequate_report_blocks(tmp_path: Path, key: str, value: object) -> None:
    r = report()
    r[key] = value
    result, _ = collect(tmp_path, [r, r, r])
    assert result.problems


def test_policy_drift_blocks(tmp_path: Path) -> None:
    r = report()
    q = report()
    q["kicad_version"] = "10.0.8"
    result, _ = collect(tmp_path, [r, q, r])
    assert any("policy" in p.lower() for p in result.problems)


def test_input_drift_stops_before_next_run(tmp_path: Path) -> None:
    state = {"board": "initial"}

    def run(i: int) -> DrcRunResult:
        state["board"] = "changed"
        return DrcRunResult(tmp_path / f"{i}.json", "clean", report(), 0, "", None)

    result = collect_repeated_drc(run, lambda: dict(state))
    assert len(result.runs) == 1
    assert any("changed" in p.lower() for p in result.problems)


def test_fingerprint_includes_absent_rule_and_detects_creation(tmp_path: Path) -> None:
    b = tmp_path / "board.kicad_pcb"
    b.write_text("board")
    b.with_suffix(".kicad_pro").write_text("project")
    before = input_fingerprints(b, tmp_path)
    assert before["board.kicad_dru"] is None
    b.with_suffix(".kicad_dru").write_text("rule")
    assert input_fingerprints(b, tmp_path) != before


def test_fingerprint_rejects_external_symlink(tmp_path: Path) -> None:
    from kicad_mcp.errors import UnsafePathError

    root = tmp_path / "project"
    root.mkdir()
    b = root / "board.kicad_pcb"
    b.write_text("board")
    external = tmp_path / "outside"
    external.write_text("not project data")
    try:
        b.with_suffix(".kicad_dru").symlink_to(external)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(UnsafePathError):
        input_fingerprints(b, root)


def test_fingerprint_rejects_non_regular_rule(tmp_path: Path) -> None:
    b = tmp_path / "board.kicad_pcb"
    b.write_text("board")
    b.with_suffix(".kicad_dru").mkdir()
    with pytest.raises(ValueError, match="regular"):
        input_fingerprints(b, tmp_path)


def test_native_error_exit_cannot_qualify_partial_report(tmp_path: Path) -> None:
    def run(i: int) -> DrcRunResult:
        return DrcRunResult(tmp_path / f"{i}.json", "findings", report(finding("a")), 124, "", None)

    result = collect_repeated_drc(run, lambda: {"board": "hash"})
    assert result.problems
    assert result.completed == 0
    assert len(result.runs) == 1


def test_bounded_cli_stops_on_timeout_without_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from kicad_mcp.tools import export_support

    calls = []

    def run(*args: str, timeout: float | None = None, retry: bool = True):
        calls.append((args, timeout, retry))
        return 124, "", "timed out"

    monkeypatch.setattr(export_support, "get_config", lambda: SimpleNamespace(cli_timeout=120.0))
    monkeypatch.setattr(export_support.time, "monotonic", lambda: 100.0)
    monkeypatch.setattr(export_support, "_run_cli", run)
    with pytest.raises(TimeoutError):
        export_support._run_cli_variants([["first"], ["fallback"]], deadline=110.0)
    assert calls == [(("first",), 10.0, False)]


@pytest.mark.parametrize("missing_fill", [False, True])
def test_public_repeated_gate_keeps_strict_zone_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    missing_fill: bool,
) -> None:
    import json
    from types import SimpleNamespace

    from mcp.server.mcpserver import MCPServer

    from kicad_mcp.tools import validation

    b = tmp_path / "board.kicad_pcb"
    zone = (
        '(zone (net 1) (net_name "GND") (layer "F.Cu") (polygon (pts (xy 0 0) (xy 1 0) (xy 1 1))))'
    )
    b.write_text(f"(kicad_pcb {zone if missing_fill else ''})")
    project = b.with_suffix(".kicad_pro")
    project.write_text("{}")
    out = tmp_path / "output"
    out.mkdir()
    cfg = SimpleNamespace(
        pcb_file=b,
        project_file=project,
        project_root=tmp_path,
        workspace=tmp_path,
        kicad_cli=tmp_path / "kicad-cli",
    )
    monkeypatch.setattr(validation, "get_config", lambda: cfg)
    monkeypatch.setattr(validation, "_get_pcb_file", lambda: b)
    monkeypatch.setattr(validation, "_ensure_output_dir", lambda: out)
    called: list[Path] = []

    def fake_cli(variants: list[list[str]], *, deadline: float | None = None):
        assert deadline is not None
        args = variants[0]
        if "--help" in args:
            return 0, "--severity-all --exit-code-violations", ""
        path = Path(args[args.index("--output") + 1])
        called.append(path)
        path.write_text(json.dumps(report()))
        return 0, "", ""

    monkeypatch.setattr(validation, "_run_cli_variants", fake_cli)
    server = MCPServer("test")
    validation._register_pcb_gate_tools(server)
    tool = next(t for t in server._tool_manager.list_tools() if t.name == "pcb_quality_gate")
    assert tool.parameters["properties"]["repeated"]["default"] is False
    result = tool.fn(repeated=True)
    assert result.metadata["status"] == ("BLOCKED" if missing_fill else "PASS")
    assert result.metadata["repeated_drc"]["completed"] == 3
    union = result.metadata["repeated_drc"]["union_report"]
    union_path = Path(union["report_path"])
    assert union_path.is_relative_to(out) and union_path.is_file()
    assert json.loads(union_path.read_text())["violations"] == []
    import hashlib

    assert hashlib.sha256(union_path.read_bytes()).hexdigest() == union["sha256"]
    assert all("sha256" in row for row in result.metadata["repeated_drc"]["runs"])
    assert len(called) == len(set(called)) == 3
    assert all(p.is_relative_to(out) and p.is_file() for p in called)
    assert ("pcb_refill_zones" in result.next_action) == missing_fill
    again = tool.fn(repeated=True)
    assert again.metadata["status"] == result.metadata["status"]
    assert len(set(called)) == 6


def test_repeated_refill_probe_policy_drift_blocks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kicad_mcp.tools import validation

    b = tmp_path / "board.kicad_pcb"
    board = (
        '(kicad_pcb (zone (net 1) (net_name "GND") (layer "F.Cu") '
        "(polygon (pts (xy 0 0) (xy 1 0) (xy 1 1))) "
        '(filled_polygon (layer "F.Cu") (pts (xy 0 0) (xy 1 0) (xy 1 1)))))'
    )
    b.write_text(board)
    q = report()
    q["ignored_checks"] = [{"key": "clearance"}]
    monkeypatch.setattr(
        validation, "_refill_probe_report", lambda *args, **kwargs: (q, board, None)
    )
    blockers, _, refill = validation._zone_fill_check(
        report(), pcb_file=b, run_cli_variants=lambda _: (0, "", "")
    )
    assert any("policy" in p.lower() for p in blockers)
    assert not refill


def test_repeated_failure_guidance_preserves_mode_and_findings() -> None:
    from kicad_mcp.tools import validation
    from kicad_mcp.validation.gates import GateOutcome

    evidence = RepeatedDrcEvidence(problems=["Input changed"])
    outcome = GateOutcome(
        "PCB",
        "BLOCKED",
        "bad",
        [
            "FAIL: net pcb_refill_zones: 1 unconnected connection(s)",
            "Refill zones (pcb_refill_zones) and re-run this gate; "
            "the gate never modifies the board.",
        ],
        refill_recommended=True,
    )
    payload = validation._repeat_payload(outcome, evidence)
    assert "pcb_quality_gate(repeated=True)" in payload.next_action
    assert "FAIL: net pcb_refill_zones" in payload.text
    assert "Refill zones (pcb_refill_zones)" not in payload.text


def test_default_registered_gate_delegates_once(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp.server.mcpserver import MCPServer

    from kicad_mcp.tools import validation
    from kicad_mcp.validation.gates import GateOutcome

    calls: list[str] = []

    def standard() -> GateOutcome:
        calls.append("standard")
        return GateOutcome("PCB", "PASS", "Clean")

    monkeypatch.setattr(validation, "_evaluate_pcb_gate", standard)
    server = MCPServer("test")
    validation._register_pcb_gate_tools(server)
    tool = next(t for t in server._tool_manager.list_tools() if t.name == "pcb_quality_gate")
    result = tool.fn()
    assert calls == ["standard"]
    assert result.verdict == "PASS"
    assert "repeated_drc" not in result.metadata


def test_policy_order_is_not_drift(tmp_path: Path) -> None:
    a = report()
    a["ignored_checks"] = [{"key": "x"}, {"key": "y"}]
    b = deepcopy(a)
    b["ignored_checks"] = [{"key": "y"}, {"key": "x"}]
    b["included_severities"] = ["exclusion", "warning", "error"]
    result, _ = collect(tmp_path, [a, b, a])
    assert not result.problems and result.completed == 3


def test_rule_deletion_detected(tmp_path: Path) -> None:
    b = tmp_path / "board.kicad_pcb"
    b.write_text("board")
    rule = b.with_suffix(".kicad_dru")
    rule.write_text("rule")

    def run(i: int) -> DrcRunResult:
        rule.unlink()
        return DrcRunResult(tmp_path / f"{i}.json", "clean", report(), 0, "", None)

    result = collect_repeated_drc(run, lambda: input_fingerprints(b, tmp_path))
    assert len(result.runs) == 1 and result.problems


def test_unavailable_configuration_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    from kicad_mcp.tools import validation

    def missing() -> Path:
        raise ValueError("no board")

    monkeypatch.setattr(validation, "_get_pcb_file", missing)
    payload = validation._repeated_pcb_gate_report()
    assert payload.metadata["status"] == "BLOCKED"
    assert payload.metadata["repeated_drc"]["completed"] == 0


@pytest.mark.parametrize("key,value", [("kicad_version", None), ("ignored_checks", [None])])
def test_invalid_policy_metadata_blocks(tmp_path: Path, key: str, value: object) -> None:
    r = report()
    r[key] = value
    result, calls = collect(tmp_path, [r, r, r])
    assert calls == [1] and result.completed == 0 and result.problems


def test_missing_board_fingerprint_fails_closed(tmp_path: Path) -> None:
    def must_not_run(i: int) -> DrcRunResult:
        raise AssertionError("must not invoke CLI")

    result = collect_repeated_drc(
        must_not_run, lambda: input_fingerprints(tmp_path / "missing.kicad_pcb", tmp_path)
    )
    assert result.completed == 0 and result.problems and not result.runs


def test_input_drift_before_first_run_blocks(tmp_path: Path) -> None:
    snapshots = iter([{"board": "a"}, {"board": "b"}])

    def must_not_run(i: int) -> DrcRunResult:
        raise AssertionError("must not invoke CLI")

    result = collect_repeated_drc(must_not_run, lambda: next(snapshots))
    assert not result.runs and any("before" in p for p in result.problems)


def test_distinct_location_and_channel_are_retained(tmp_path: Path) -> None:
    a = finding("a")
    b = deepcopy(a)
    b["items"][0]["pos"]["x"] = 3
    first = report(a)
    second = report(b)
    second["unconnected_items"] = [a]
    second["items_not_passing_courtyard"] = [a]
    result, _ = collect(tmp_path, [first, second, first])
    assert result.report is not None and result.unstable
    assert len(result.report["violations"]) == 2
    assert len(result.report["unconnected_items"]) == 1
    assert len(result.report["items_not_passing_courtyard"]) == 1


def test_refill_probe_missing_policy_metadata_is_blocking() -> None:
    from kicad_mcp.validation.repeated_drc import refill_policy_problems

    assert refill_policy_problems(report(), {"unconnected_items": []})


def test_persist_evidence_rejects_outside_report(tmp_path: Path) -> None:
    from kicad_mcp.tools import validation

    out = tmp_path / "out"
    out.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    evidence = RepeatedDrcEvidence(
        report=report(), runs=[{"run": 1, "report_path": str(outside), "status": "clean"}]
    )
    assert validation._persist_repeated_evidence(evidence, out, tmp_path) is None
    assert evidence.problems and outside.read_text() == "{}"
    assert not (out / "union.json").exists()


def test_missing_report_after_run_blocks(tmp_path: Path) -> None:
    from kicad_mcp.tools import validation

    evidence = RepeatedDrcEvidence(
        report=report(),
        runs=[{"run": 1, "report_path": str(tmp_path / "missing.json"), "status": "clean"}],
    )
    union = validation._persist_repeated_evidence(evidence, tmp_path, tmp_path)
    assert union is not None and evidence.problems
    assert evidence.runs[0]["sha256"] is None
    assert evidence.report["list_complete"] is False


def test_bounded_cli_exhausted_before_launch(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from kicad_mcp.tools import export_support

    monkeypatch.setattr(export_support, "get_config", lambda: SimpleNamespace(cli_timeout=120.0))
    monkeypatch.setattr(export_support.time, "monotonic", lambda: 100.0)

    def unexpected(*args: str, **kwargs: object) -> tuple[int, str, str]:
        raise AssertionError("CLI must not launch after deadline")

    monkeypatch.setattr(export_support, "_run_cli", unexpected)
    with pytest.raises(TimeoutError, match="budget exhausted"):
        export_support._run_cli_variants([["first"]], deadline=100.0)


@pytest.mark.parametrize("bounded", [False, True])
def test_cli_variant_subprocess_timeout_policy(
    monkeypatch: pytest.MonkeyPatch, bounded: bool
) -> None:
    import subprocess
    from types import SimpleNamespace

    from kicad_mcp.tools import export_support

    calls = []

    def run(*args: str, **kwargs: object) -> tuple[int, str, str]:
        calls.append(args)
        if args == ("first",):
            raise subprocess.TimeoutExpired("kicad-cli", 1)
        return 0, "ok", ""

    monkeypatch.setattr(export_support, "get_config", lambda: SimpleNamespace(cli_timeout=120.0))
    monkeypatch.setattr(export_support.time, "monotonic", lambda: 100.0)
    monkeypatch.setattr(export_support, "_run_cli", run)
    if bounded:
        with pytest.raises(TimeoutError):
            export_support._run_cli_variants([["first"], ["fallback"]], deadline=110.0)
        assert calls == [("first",)]
    else:
        assert export_support._run_cli_variants([["first"], ["fallback"]]) == (0, "ok", "")
        assert calls == [("first",), ("fallback",)]


def test_repeat_final_zone_drift_never_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools import validation
    from kicad_mcp.validation.gates import GateOutcome

    baseline = {"board": "initial"}
    evidence = RepeatedDrcEvidence(report=report(), baseline=baseline, completed=3)
    snapshots = iter([baseline, {"board": "changed"}])
    monkeypatch.setattr(
        validation,
        "_evaluate_pcb_report",
        lambda *args, **kwargs: GateOutcome("PCB", "PASS", "clean"),
    )
    monkeypatch.setattr(validation.time, "monotonic", lambda: 100.0)
    outcome = validation._evaluate_repeated_evidence(
        evidence,
        lambda: next(snapshots),
        baseline,
        tmp_path / "board.kicad_pcb",
        lambda _: (0, "", ""),
        180.0,
    )
    payload = validation._repeat_payload(outcome, evidence)
    assert payload.metadata["status"] == "BLOCKED"
    assert any("during verification" in p for p in evidence.problems)
