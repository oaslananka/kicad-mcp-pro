from __future__ import annotations

import json
from pathlib import Path

import pytest

from kicad_mcp.export.board_stats import ExportBoardStatsService


class FakeCli:
    def __init__(
        self, result: tuple[int, str, str] = (0, "", ""), report: str | None = None
    ) -> None:
        self.result = result
        self.report = report
        self.calls: list[list[list[str]]] = []

    def __call__(self, variants: list[list[str]]) -> tuple[int, str, str]:
        self.calls.append(variants)
        if self.report is not None:
            args = variants[0]
            Path(args[args.index("--output") + 1]).write_text(self.report, encoding="utf-8")
        return self.result


def _output_dir(root: Path, subdir: str | None = None) -> Path:
    target = root if not subdir else root / subdir
    target.mkdir(parents=True, exist_ok=True)
    return target


def test_get_board_stats_preserves_preview_and_cli_variants(tmp_path: Path) -> None:
    board = tmp_path / "demo.kicad_pcb"
    output = tmp_path / "output"
    output.mkdir()
    (output / "board_stats.txt").write_text("old report", encoding="utf-8")
    cli = FakeCli(report="raw stats")
    service = ExportBoardStatsService(
        get_pcb_file=lambda: board,
        ensure_output_dir=lambda subdir=None: _output_dir(output, subdir),
        run_cli_variants=cli,
        read_preview=lambda path: f"preview:{path.read_text(encoding='utf-8')}",
    )

    assert service.get_board_stats() == "preview:raw stats"
    staged = Path(cli.calls[0][0][4])
    assert staged.parent.parent.parent == output
    assert staged.name == "board_stats.txt"
    assert not staged.exists()
    assert (output / "board_stats.txt").read_text(encoding="utf-8") == "raw stats"
    assert cli.calls == [[["pcb", "export", "stats", "--output", str(staged), str(board)]]]


def test_export_board_stats_preserves_json_output_and_path_validation(tmp_path: Path) -> None:
    board = tmp_path / "demo.kicad_pcb"
    output = tmp_path / "output"
    stats_dir = output / "stats"
    stats_dir.mkdir(parents=True)
    (stats_dir / "board_stats.json").write_text('{"nets": 0}', encoding="utf-8")
    cli = FakeCli(report='{"nets": 3}')
    service = ExportBoardStatsService(
        get_pcb_file=lambda: board,
        ensure_output_dir=lambda subdir=None: _output_dir(output, subdir),
        run_cli_variants=cli,
        read_preview=lambda path: path.read_text(encoding="utf-8"),
    )

    assert service.export_board_stats() == json.dumps({"nets": 3}, indent=2)
    staged = Path(cli.calls[0][0][4])
    assert staged.parent.parent.parent == stats_dir
    assert staged.name == "board_stats.json"
    assert not staged.exists()
    assert json.loads((stats_dir / "board_stats.json").read_text(encoding="utf-8")) == {"nets": 3}
    assert cli.calls[0][0] == [
        "pcb",
        "export",
        "stats",
        "--output",
        str(staged),
        "--format",
        "json",
        str(board),
    ]
    with pytest.raises(ValueError, match="single file name"):
        service.export_board_stats("nested/stats.json")


@pytest.mark.parametrize("json_export", [False, True])
@pytest.mark.parametrize("dangling", [False, True])
def test_board_stats_rejects_redirected_output(
    tmp_path: Path, json_export: bool, dangling: bool
) -> None:
    output = tmp_path / "output"
    target_dir = _output_dir(output, "stats" if json_export else None)
    target = target_dir / ("board_stats.json" if json_export else "board_stats.txt")
    dummy = tmp_path / "unrelated.txt"
    if not dangling:
        dummy.write_text("dummy", encoding="utf-8")
    try:
        target.symlink_to(dummy)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable")
    cli = FakeCli()
    service = ExportBoardStatsService(
        get_pcb_file=lambda: tmp_path / "demo.kicad_pcb",
        ensure_output_dir=lambda subdir=None: _output_dir(output, subdir),
        run_cli_variants=cli,
        read_preview=lambda path: pytest.fail("Redirected output must not be read"),
    )

    result = service.export_board_stats() if json_export else service.get_board_stats()

    assert "failed" in result.lower()
    assert not cli.calls
    if dangling:
        assert not dummy.exists()
    else:
        assert dummy.read_text(encoding="utf-8") == "dummy"


def test_get_board_stats_reports_cli_failure_without_reading_old_report(tmp_path: Path) -> None:
    output = _output_dir(tmp_path / "output")
    old_report = output / "board_stats.txt"
    old_report.write_text("old report", encoding="utf-8")
    service = ExportBoardStatsService(
        get_pcb_file=lambda: tmp_path / "demo.kicad_pcb",
        ensure_output_dir=lambda subdir=None: _output_dir(output, subdir),
        run_cli_variants=FakeCli((1, "", "invalid PCB")),
        read_preview=lambda path: pytest.fail("Failed export must not read an old report"),
    )

    assert service.get_board_stats() == "Board stats export failed: invalid PCB"
    assert old_report.read_text(encoding="utf-8") == "old report"


@pytest.mark.parametrize("json_export", [False, True])
def test_board_stats_does_not_reuse_old_report_on_missing_output(
    tmp_path: Path, json_export: bool
) -> None:
    output = tmp_path / "output"
    target_dir = _output_dir(output, "stats" if json_export else None)
    target = target_dir / ("board_stats.json" if json_export else "board_stats.txt")
    target.write_text("old report", encoding="utf-8")
    service = ExportBoardStatsService(
        get_pcb_file=lambda: tmp_path / "demo.kicad_pcb",
        ensure_output_dir=lambda subdir=None: _output_dir(output, subdir),
        run_cli_variants=FakeCli(),
        read_preview=lambda path: pytest.fail("Old output must not be read"),
    )
    result = service.export_board_stats() if json_export else service.get_board_stats()

    assert "old report" not in result
    assert target.read_text(encoding="utf-8") == "old report"


@pytest.mark.parametrize("json_export", [False, True])
def test_board_stats_fallback_does_not_publish_partial_failed_attempt(
    tmp_path: Path, json_export: bool
) -> None:
    output = _output_dir(tmp_path / "output")
    target_dir = _output_dir(output, "stats" if json_export else None)
    target = target_dir / ("board_stats.json" if json_export else "board_stats.txt")
    target.write_text("previous valid report", encoding="utf-8")

    def simulated_cli(variants: list[list[str]]) -> tuple[int, str, str]:
        for args in variants:
            path = Path(args[args.index("--output") + 1])
            if "--input" not in args:
                path.write_text("incomplete synthetic report", encoding="utf-8")
                continue
            return 0, "success without artifact", ""
        return 1, "", "failed first attempt"

    service = ExportBoardStatsService(
        get_pcb_file=lambda: tmp_path / "demo.kicad_pcb",
        ensure_output_dir=lambda subdir=None: _output_dir(output, subdir),
        run_cli_variants=simulated_cli,
        read_preview=lambda path: pytest.fail("Partial output must not be read"),
    )
    result = service.export_board_stats() if json_export else service.get_board_stats()
    assert result == (
        "Board stats export completed but no output file was produced."
        if json_export
        else "success without artifact"
    )
    assert target.read_text(encoding="utf-8") == "previous valid report"


def test_board_stats_preserves_previous_report_on_publish_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = _output_dir(tmp_path / "output")
    target = output / "board_stats.txt"
    target.write_text("previous report", encoding="utf-8")

    def unavailable(path: Path, destination: Path) -> None:
        raise PermissionError("synthetic publish error")

    service = ExportBoardStatsService(
        get_pcb_file=lambda: tmp_path / "demo.kicad_pcb",
        ensure_output_dir=lambda subdir=None: _output_dir(output, subdir),
        run_cli_variants=FakeCli(report="new report"),
        read_preview=lambda path: path.read_text(encoding="utf-8"),
    )
    monkeypatch.setattr(Path, "replace", unavailable)
    assert (
        service.get_board_stats()
        == "Board stats export failed: could not produce or publish the report."
    )
    assert target.read_text(encoding="utf-8") == "previous report"


@pytest.mark.parametrize(
    "report",
    [
        b"PCB statistics report",
        b'{"nets":',
        b"[]",
        b"null",
        b'{"nets": NaN}',
        b'{"nets": "\xff"}',
    ],
)
@pytest.mark.parametrize("has_previous", [False, True])
def test_board_stats_json_rejects_invalid_output_before_publish(
    tmp_path: Path, report: bytes, has_previous: bool
) -> None:
    output = _output_dir(tmp_path / "output", "stats")
    target = output / "board_stats.json"
    previous = b'{"nets": 7}'
    if has_previous:
        target.write_bytes(previous)

    def cli(variants: list[list[str]]) -> tuple[int, str, str]:
        args = variants[0]
        Path(args[args.index("--output") + 1]).write_bytes(report)
        return 0, "", ""

    service = ExportBoardStatsService(
        get_pcb_file=lambda: tmp_path / "demo.kicad_pcb",
        ensure_output_dir=lambda subdir=None: _output_dir(tmp_path / "output", subdir),
        run_cli_variants=cli,
        read_preview=lambda path: pytest.fail("JSON export must not read a text preview"),
    )
    assert (
        service.export_board_stats()
        == "Board stats export failed: CLI did not produce a valid JSON object."
    )
    if has_previous:
        assert target.read_bytes() == previous
    else:
        assert not target.exists()


def test_board_stats_json_fallback_requests_json_and_publishes_fresh_object(
    tmp_path: Path,
) -> None:
    board = tmp_path / "demo.kicad_pcb"
    output = tmp_path / "output"
    calls: list[list[str]] = []

    def cli(variants: list[list[str]]) -> tuple[int, str, str]:
        args = variants[0]
        calls.append(args)
        staged = Path(args[args.index("--output") + 1])
        if "--input" not in args:
            staged.write_text("partial report", encoding="utf-8")
            return 1, "", "synthetic primary failure"
        staged.write_text('{"nets": 3}', encoding="utf-8")
        return 0, "", ""

    service = ExportBoardStatsService(
        get_pcb_file=lambda: board,
        ensure_output_dir=lambda subdir=None: _output_dir(output, subdir),
        run_cli_variants=cli,
        read_preview=lambda path: pytest.fail("JSON export must not read a text preview"),
    )
    assert service.export_board_stats() == json.dumps({"nets": 3}, indent=2)
    assert len(calls) == 2
    assert all("--format" in args and args[args.index("--format") + 1] == "json" for args in calls)
    assert json.loads((output / "stats" / "board_stats.json").read_text(encoding="utf-8")) == {
        "nets": 3
    }
