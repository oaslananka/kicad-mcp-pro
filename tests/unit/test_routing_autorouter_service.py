from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from kicad_mcp.errors import ManualStepRequiredError
from kicad_mcp.routing.autorouter import RoutingAutorouterService
from kicad_mcp.utils.freerouting import FreeRoutingResult

PCB = '(kicad_pcb\n\t(version 20250216)\n\t(net 0 "")\n\t(net 1 "GND")\n)\n'
SES = (
    "(session t.dsn (routes (resolution um 1) (network_out "
    '(net "GND" (wire (path F.Cu 250 2500 -5000 11000 -5000)) '
    '(via "Via[0-1]_600:300_um" 11000 -5000)))))'
)


class FakeRunner:
    def __init__(
        self,
        dsn: Path,
        result: FreeRoutingResult | Exception,
        *,
        staged: Path | Exception | None = None,
    ) -> None:
        self.dsn = dsn
        self.result = result
        self.staged = staged
        self.export_calls: list[tuple[Path, Path]] = []
        self.run_calls: list[dict[str, object]] = []
        self.stage_calls: list[Path] = []

    def export_dsn(self, pcb_path: Path, dsn_path: Path) -> Path:
        self.export_calls.append((pcb_path, dsn_path))
        if isinstance(self.result, ManualStepRequiredError):
            raise self.result
        return self.dsn

    def run_freerouting(
        self,
        dsn_path: Path,
        ses_path: Path,
        **kwargs: object,
    ) -> FreeRoutingResult:
        self.run_calls.append({"dsn_path": dsn_path, "ses_path": ses_path, **kwargs})
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def stage_ses(self, ses_path: Path) -> Path:
        self.stage_calls.append(ses_path)
        if isinstance(self.staged, Exception):
            raise self.staged
        return self.staged if isinstance(self.staged, Path) else ses_path


def _result(
    dsn: Path, ses: Path, *, returncode: int = 0, excluded_nets: tuple[str, ...] = ()
) -> FreeRoutingResult:
    return FreeRoutingResult(
        mode="docker",
        command=("docker", "run", "freerouting"),
        input_dsn=dsn,
        output_ses=ses,
        returncode=returncode,
        stdout="pass 4\n100% routed\nok",
        stderr="boom" if returncode else "",
        routed_pct=100.0,
        total_nets=1,
        unrouted_nets=[],
        pass_count=4,
        wall_seconds=1.25,
        stdout_tail="100% routed\nok",
        ses_path=ses,
        excluded_nets=excluded_nets,
    )


def _service(
    tmp_path: Path,
    runner: FakeRunner,
    *,
    current: str = PCB,
) -> tuple[RoutingAutorouterService, list[str]]:
    writes: list[str] = []

    def transaction(mutator):
        updated = mutator(current)
        writes.append(updated)
        return str(tmp_path / "demo.kicad_pcb")

    return (
        RoutingAutorouterService(
            runner_factory=lambda: runner,
            get_pcb_file=lambda: tmp_path / "demo.kicad_pcb",
            resolve_within_project=lambda path: tmp_path / Path(path),
            relative_project_path=lambda path: str(path.relative_to(tmp_path)),
            transactional_board_write=transaction,
        ),
        writes,
    )


@pytest.mark.anyio
async def test_autoroute_preserves_headless_apply_success_and_progress(tmp_path: Path) -> None:
    dsn = tmp_path / "output" / "routing" / "board.dsn"
    ses = tmp_path / "output" / "routing" / "board.ses"
    dsn.parent.mkdir(parents=True)
    dsn.write_text("(pcb)", encoding="utf-8")
    ses.write_text(SES, encoding="utf-8")
    runner = FakeRunner(dsn, _result(dsn, ses, excluded_nets=("NO_ROUTE",)))
    service, writes = _service(tmp_path, runner)
    progress: list[tuple[float, float, str]] = []

    async def report(value: float, total: float, message: str) -> None:
        progress.append((value, total, message))

    result = await service.autoroute(
        net_classes_to_ignore=["GND"],
        exclude_nets=["NO_ROUTE"],
        thread_count=8,
        report_progress=report,
    )

    assert result.ok is True
    assert result.changed is True
    assert result.human_gate_required is False
    assert writes
    assert [artifact.kind for artifact in result.artifacts] == ["dsn", "ses", "pcb"]
    assert "FreeRouting routed and applied: 1 segment(s), 1 via(s), 1 net(s)." in (
        result.state_delta.summary
    )
    assert "Ignored net classes: GND\n" in result.state_delta.summary
    assert "Excluded nets: NO_ROUTE" in result.state_delta.summary
    assert "Thread count: 8" in result.state_delta.summary
    assert "pcb_refill_zones()" in result.state_delta.summary
    assert "save the board, then run run_drc()" in result.state_delta.summary
    assert progress == [
        (10, 100, "Exporting DSN for FreeRouting..."),
        (40, 100, "Running FreeRouting..."),
        (85, 100, "Applying SES to board headlessly..."),
        (100, 100, "FreeRouting session processed."),
    ]


@pytest.mark.anyio
async def test_autoroute_preserves_gui_fallback_when_headless_apply_fails(
    tmp_path: Path,
) -> None:
    dsn = tmp_path / "output" / "routing" / "board.dsn"
    ses = tmp_path / "output" / "routing" / "board.ses"
    dsn.parent.mkdir(parents=True)
    dsn.write_text("(pcb)", encoding="utf-8")
    ses.write_text("ses", encoding="utf-8")
    runner = FakeRunner(dsn, _result(dsn, ses), staged=ses)
    service, writes = _service(tmp_path, runner)

    result = await service.autoroute()

    assert result.ok is True
    assert result.changed is False
    assert result.human_gate_required is True
    assert writes == []
    assert runner.stage_calls == [ses]
    assert "headless apply failed" in result.state_delta.summary
    assert "File > Import > Specctra Session" in result.state_delta.summary


@pytest.mark.anyio
async def test_autoroute_preserves_manual_export_gate(tmp_path: Path) -> None:
    dsn = tmp_path / "output" / "routing" / "board.dsn"
    runner = FakeRunner(dsn, ManualStepRequiredError("manual export required"))
    service, _ = _service(tmp_path, runner)

    result = await service.autoroute()

    assert result.ok is False
    assert result.human_gate_required is True
    assert result.errors == ["manual export required"]


@pytest.mark.anyio
async def test_autoroute_preserves_nonzero_runner_failure(tmp_path: Path) -> None:
    dsn = tmp_path / "output" / "routing" / "board.dsn"
    ses = tmp_path / "output" / "routing" / "board.ses"
    dsn.parent.mkdir(parents=True)
    dsn.write_text("(pcb)", encoding="utf-8")
    runner = FakeRunner(dsn, _result(dsn, ses, returncode=2))
    service, writes = _service(tmp_path, runner)

    result = await service.autoroute()

    assert result.ok is False
    assert result.changed is False
    assert writes == []
    assert len(runner.run_calls) == 1
    assert runner.stage_calls == []
    assert "Mode: docker" in result.errors[0]
    assert "stderr: boom" in result.errors[0]
    assert "KICAD_MCP_FREEROUTING_CLI" in result.errors[0]
    assert "use_docker=False" in result.errors[0]
    assert "KICAD_MCP_FREEROUTING_JAR" in result.errors[0]


@pytest.mark.anyio
async def test_missing_default_docker_image_names_the_unavailable_tag(tmp_path: Path) -> None:
    dsn = tmp_path / "output" / "routing" / "board.dsn"
    ses = tmp_path / "output" / "routing" / "board.ses"
    dsn.parent.mkdir(parents=True)
    dsn.write_text("(pcb)", encoding="utf-8")
    missing = replace(
        _result(dsn, ses, returncode=125),
        stderr=(
            'Unable to find image "ghcr.io/freerouting/freerouting:2.1.0" locally\n'
            "docker: Error response from daemon: failed to resolve reference "
            '"ghcr.io/freerouting/freerouting:2.1.0": not found.'
        ),
    )
    runner = FakeRunner(dsn, missing)
    service, writes = _service(tmp_path, runner)

    result = await service.autoroute()

    assert result.ok is False
    assert result.changed is False
    assert writes == []
    assert "ghcr.io/freerouting/freerouting:2.1.0" in result.errors[0]
    assert "#2108" in result.errors[0]
    assert "KICAD_MCP_FREEROUTING_CLI" in result.errors[0]


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["jar", "native"])
async def test_non_docker_failure_does_not_suggest_switching_off_docker(
    tmp_path: Path, mode: str
) -> None:
    dsn = tmp_path / "board.dsn"
    ses = tmp_path / "board.ses"
    runner = FakeRunner(dsn, replace(_result(dsn, ses, returncode=2), mode=mode))
    service, writes = _service(tmp_path, runner)

    result = await service.autoroute()

    assert not result.ok and not result.changed
    assert writes == [] and runner.stage_calls == []
    assert "use_docker=False" not in result.errors[0]


@pytest.mark.anyio
async def test_autoroute_preserves_missing_ses_failure(tmp_path: Path) -> None:
    dsn = tmp_path / "output" / "routing" / "board.dsn"
    ses = tmp_path / "output" / "routing" / "board.ses"
    dsn.parent.mkdir(parents=True)
    dsn.write_text("(pcb)", encoding="utf-8")
    runner = FakeRunner(dsn, _result(dsn, ses))
    service, _ = _service(tmp_path, runner)

    result = await service.autoroute()

    assert result.ok is False
    assert "SES session file is missing or empty" in result.errors[0]


@pytest.mark.anyio
async def test_autoroute_preserves_staging_failure(tmp_path: Path) -> None:
    dsn = tmp_path / "output" / "routing" / "board.dsn"
    ses = tmp_path / "output" / "routing" / "board.ses"
    dsn.parent.mkdir(parents=True)
    dsn.write_text("(pcb)", encoding="utf-8")
    ses.write_text("ses", encoding="utf-8")
    runner = FakeRunner(
        dsn,
        _result(dsn, ses),
        staged=FileNotFoundError("missing staged SES"),
    )
    service, _ = _service(tmp_path, runner)

    result = await service.autoroute()

    assert result.ok is False
    assert result.errors == [
        "FreeRouting autoroute failed while staging the SES file: missing staged SES"
    ]


@pytest.mark.anyio
async def test_path_resolution_error_timing_is_preserved(tmp_path: Path) -> None:
    dsn = tmp_path / "output" / "routing" / "board.dsn"
    runner = FakeRunner(dsn, RuntimeError("unused"))
    service = RoutingAutorouterService(
        runner_factory=lambda: runner,
        get_pcb_file=lambda: tmp_path / "demo.kicad_pcb",
        resolve_within_project=lambda _path: (_ for _ in ()).throw(ValueError("outside")),
        relative_project_path=str,
        transactional_board_write=lambda mutator: str(tmp_path / "demo.kicad_pcb"),
    )

    with pytest.raises(ValueError, match="outside"):
        await service.autoroute()


@pytest.mark.anyio
async def test_autoroute_rejects_unapproved_jar_before_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("KICAD_MCP_FREEROUTING_JAR", raising=False)
    runner = FakeRunner(tmp_path / "board.dsn", RuntimeError("not called"))
    service, writes = _service(tmp_path, runner)
    result = await service.autoroute(
        use_docker=False, freerouting_jar_path=str(tmp_path / "unapproved.jar")
    )
    assert not result.ok
    assert not runner.export_calls
    assert not runner.run_calls
    assert not writes


@pytest.mark.anyio
@pytest.mark.parametrize("valid_ses", [True, False])
async def test_autoroute_reports_incomplete_engine_evidence_without_false_percentage(
    tmp_path: Path, valid_ses: bool
) -> None:
    from dataclasses import replace

    dsn = tmp_path / "output" / "routing" / "board.dsn"
    ses = tmp_path / "output" / "routing" / "board.ses"
    dsn.parent.mkdir(parents=True)
    dsn.write_text("(pcb)", encoding="utf-8")
    ses.write_text(SES if valid_ses else "ses", encoding="utf-8")
    runner = FakeRunner(
        dsn,
        replace(_result(dsn, ses), routed_pct=None, autorouter_unrouted_items=1, total_nets=2),
        staged=ses,
    )
    service, _ = _service(tmp_path, runner)
    result = await service.autoroute()
    assert result.ok
    assert result.changed is valid_ses
    assert result.human_gate_required is not valid_ses
    assert "Routed: unknown" in result.state_delta.summary
    assert "autorouter stage remaining items: 1" in result.state_delta.summary
    assert "named unrouted nets: not reported" in result.state_delta.summary
    assert "100.00%" not in result.state_delta.summary


@pytest.mark.anyio
@pytest.mark.parametrize("apply_success", [True, False])
async def test_native_engine_diagnostic_is_not_native_drc(
    tmp_path: Path, apply_success: bool
) -> None:
    dsn = tmp_path / "board.dsn"
    ses = tmp_path / "board.ses"
    diagnostic = tmp_path / "engine.json"
    dsn.write_text("(pcb)", encoding="utf-8")
    ses.write_text(SES if apply_success else "invalid", encoding="utf-8")
    diagnostic.write_text("{}", encoding="utf-8")
    runner = FakeRunner(
        dsn, replace(_result(dsn, ses), mode="native", engine_diagnostic_path=diagnostic)
    )
    service, writes = _service(tmp_path, runner)
    result = await service.autoroute()
    assert result.ok and result.changed == apply_success
    assert bool(writes) == apply_success
    assert result.human_gate_required != apply_success
    assert "FreeRouting engine diagnostic: engine.json (not native KiCad DRC)." in (
        result.state_delta.summary
    )
    assert any(
        a.kind == "freerouting-diagnostic" and a.path == str(diagnostic) for a in result.artifacts
    )
