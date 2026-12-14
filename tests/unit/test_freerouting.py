from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from kicad_mcp.errors import ManualStepRequiredError
from kicad_mcp.utils.freerouting import FreeRoutingRunner


def test_export_dsn_copies_existing_sibling_dsn(sample_project: Path) -> None:
    pcb_path = sample_project / "demo.kicad_pcb"
    source_dsn = sample_project / "demo.dsn"
    source_dsn.write_text("dsn", encoding="utf-8")

    runner = FreeRoutingRunner()
    staged = runner.export_dsn(pcb_path, Path("output/routing/board.dsn"))

    assert staged.exists()
    assert staged.read_text(encoding="utf-8") == "dsn"


def test_export_dsn_requires_manual_export_when_cli_lacks_specctra(sample_project: Path) -> None:
    runner = FreeRoutingRunner()

    with pytest.raises(ManualStepRequiredError) as exc_info:
        runner.export_dsn(sample_project / "demo.kicad_pcb", Path("output/routing/board.dsn"))

    assert "Specctra DSN" in str(exc_info.value)
    assert exc_info.value.code == "MANUAL_STEP_REQUIRED"


def test_run_freerouting_docker_builds_expected_command(
    sample_project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dsn_path = sample_project / "board.dsn"
    ses_path = sample_project / "board.ses"
    dsn_path.write_text("dsn", encoding="utf-8")
    observed: list[list[str]] = []

    def fake_run(cmd, capture_output, text, timeout, check, **kwargs: object):
        _ = (capture_output, text, timeout, check)
        _ = kwargs
        observed.append(cmd)
        target = Path(cmd[cmd.index("-v") + 1].rsplit(":/work", 1)[0])
        (target / cmd[cmd.index("-do") + 1]).write_text("ses", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="pass 3\n100% routed\nok", stderr="")

    monkeypatch.setattr("kicad_mcp.utils.freerouting.subprocess.run", fake_run)
    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting._resolve_launcher",
        lambda name: str(Path.home() / "trusted-bin" / name),
    )

    result = FreeRoutingRunner().run_freerouting(
        dsn_path,
        ses_path,
        max_passes=55,
        thread_count=6,
        use_docker=True,
        net_classes_to_ignore=["GND", "PWR"],
        exclude_nets=["SHIELD"],
        drc_report_path=sample_project / "freerouting.drc.json",
    )

    assert result.returncode == 0
    assert result.routed_pct == 100.0
    assert result.total_nets == 0
    assert result.pass_count == 3
    assert result.ses_path == ses_path.resolve()
    assert observed
    assert observed[0][:3] == [str(Path.home() / "trusted-bin" / "docker"), "run", "--rm"]
    assert "-de" in observed[0]
    assert "-do" in observed[0]
    assert "-mt" in observed[0]
    assert "--router.max_passes=55" in observed[0]
    assert "-inc" in observed[0]
    # -inc carries net classes only; excluded nets are removed from a DSN copy.
    assert observed[0][observed[0].index("-inc") + 1] == "GND,PWR"
    assert "SHIELD" not in " ".join(observed[0])
    assert "-drc" in observed[0]


def test_run_freerouting_falls_back_to_jar_when_docker_missing(
    sample_project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dsn_path = sample_project / "board.dsn"
    ses_path = sample_project / "board.ses"
    jar_path = sample_project / "freerouting.jar"
    dsn_path.write_text("(pcb (net A) (net B))", encoding="utf-8")
    jar_path.write_text("jar", encoding="utf-8")
    observed: list[list[str]] = []

    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting._resolve_launcher",
        lambda name: None if name == "docker" else str(Path.home() / "trusted-bin" / name),
    )

    def fake_run(cmd, capture_output, text, timeout, check, **kwargs: object):
        _ = (capture_output, text, timeout, check)
        _ = kwargs
        observed.append(cmd)
        Path(cmd[cmd.index("-do") + 1]).write_text("ses", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="unrouted net B", stderr="")

    monkeypatch.setattr("kicad_mcp.utils.freerouting.subprocess.run", fake_run)

    result = FreeRoutingRunner().run_freerouting(
        dsn_path,
        ses_path,
        use_docker=True,
        freerouting_jar_path=jar_path,
    )

    assert observed[0][:2] == [str(Path.home() / "trusted-bin" / "java"), "-jar"]
    assert result.mode == "jar"
    assert result.total_nets == 2
    assert result.unrouted_nets == ["B"]
    assert result.routed_pct == 50.0


def test_missing_docker_explains_opt_in_native_recovery(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dsn = sample_project / "board.dsn"
    dsn.write_text("(pcb (net GND))", encoding="utf-8")
    ses = sample_project / "board.ses"
    ses.write_bytes(b"previous SES")
    monkeypatch.setattr("kicad_mcp.utils.freerouting._resolve_launcher", lambda _name: None)
    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting.subprocess.run",
        lambda *args, **kwargs: pytest.fail("no runtime should be launched"),
    )
    with pytest.raises(RuntimeError, match="KICAD_MCP_FREEROUTING_CLI") as exc:
        FreeRoutingRunner().run_freerouting(dsn, ses, use_docker=True)
    assert "use_docker=False" in str(exc.value)
    assert ses.read_bytes() == b"previous SES"


def test_run_freerouting_jar_requires_jar_path(sample_project: Path) -> None:
    dsn_path = sample_project / "board.dsn"
    ses_path = sample_project / "board.ses"
    dsn_path.write_text("dsn", encoding="utf-8")

    runner = FreeRoutingRunner()
    with pytest.raises(RuntimeError) as exc_info:
        runner.run_freerouting(dsn_path, ses_path, use_docker=False)

    assert "FreeRouting JAR path is required" in str(exc_info.value)


def test_stage_ses_copies_session(sample_project: Path, tmp_path: Path) -> None:
    ses_path = tmp_path / "board.ses"
    ses_path.write_text("ses", encoding="utf-8")

    staged = FreeRoutingRunner().stage_ses(ses_path)

    assert staged.exists()
    assert staged.read_text(encoding="utf-8") == "ses"
    assert staged.parent.name == "routing"


def test_import_ses_stages_then_requires_manual_gui_step(
    sample_project: Path, tmp_path: Path
) -> None:
    ses_path = tmp_path / "board.ses"
    ses_path.write_text("ses", encoding="utf-8")

    # The session is staged (a real action), but applying it has no headless path, so
    # import_ses must never silently succeed: it raises a clear manual-step error.
    runner = FreeRoutingRunner()
    pcb_path = sample_project / "demo.kicad_pcb"
    with pytest.raises(ManualStepRequiredError) as exc_info:
        runner.import_ses(pcb_path, ses_path)

    assert "File > Import > Specctra Session" in str(exc_info.value)
    staged = sample_project / "output" / "routing" / "board.ses"
    assert staged.exists()


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("pass 3: 100% routed", 100.0),
        ("Pass 11\n 97.25 % completed", 97.25),
        ("input (100 nets) 42%ROUTED", 42.0),
        ("1.2.3%routed", 2.3),
        ("9" * 12_000 + "not-a-percent\n12.5% completed", 12.5),
    ],
)
def test_routed_percent_parser_matches_freerouting_output_without_backtracking(
    output: str, expected: float
) -> None:
    from kicad_mcp.utils.freerouting import _parse_routed_pct

    assert _parse_routed_pct(output, 0, []) == expected


def test_routed_percent_parser_retains_fallback_on_unrecognized_status() -> None:
    from kicad_mcp.utils.freerouting import _parse_routed_pct

    assert _parse_routed_pct("25% negotiating", 8, ["N1", "N2"]) == 75.0
    assert _parse_routed_pct("no percent", 0, []) is None


@pytest.mark.parametrize(
    ("log", "expected"),
    [
        ("Auto-routing stage completed: final score: 555.56 (1 unrouted and 0 violations)", None),
        ("Auto-routing stage completed: final score: 1000.00 (0 unrouted and 0 violations)", None),
        (
            "100% routed\nAuto-routing stage completed: "
            "final score: 555.56 (1 unrouted and 0 violations)",
            None,
        ),
        ("100% routed\nunrouted net B", None),
        ("75% routed", 75.0),
        ("100% routed\n90% routed", 90.0),
        ("99.999% routed", 99.99),
        ("150% routed", None),
        ("no completion statistics", None),
    ],
)
def test_completion_evidence_does_not_infer_success_from_ses(
    log: str, expected: float | None
) -> None:
    from kicad_mcp.utils.freerouting import (
        _parse_autorouter_unrouted_items,
        _parse_routed_pct,
        _parse_unrouted_nets,
    )

    assert (
        _parse_routed_pct(log, 2, _parse_unrouted_nets(log), _parse_autorouter_unrouted_items(log))
        == expected
    )


def test_autorouter_stage_count_uses_completed_stage_not_intermediate_pass() -> None:
    from kicad_mcp.utils.freerouting import _parse_autorouter_unrouted_items

    log = (
        "Auto-routing pass #1 completed (3 unrouted and 0 violations).\n"
        "Auto-routing stage completed: started with 2 unrouted nets, "
        "completed in 0.01 seconds, final score: 555.56 (1 unrouted and 0 violations)"
    )
    assert _parse_autorouter_unrouted_items(log) == 1
    assert _parse_autorouter_unrouted_items("pass #1 (3 unrouted and 0 violations)") is None
    assert (
        _parse_autorouter_unrouted_items(
            "Auto-routing stage completed: final score: 1000 (0 unrouted and 0 violations)"
        )
        == 0
    )
