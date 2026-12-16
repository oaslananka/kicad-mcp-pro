"""FastMCP-free board statistics export behavior."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

from .output_safety import safe_export_file

type GetPcbFile = Callable[[], Path]
type EnsureOutputDir = Callable[[str | None], Path]
type RunCliVariants = Callable[[list[list[str]]], tuple[int, str, str]]
type ReadPreview = Callable[[Path], str]


@dataclass(frozen=True)
class ExportBoardStatsService:
    """Export board statistics through injected filesystem and CLI seams."""

    get_pcb_file: GetPcbFile
    ensure_output_dir: EnsureOutputDir
    run_cli_variants: RunCliVariants
    read_preview: ReadPreview

    def get_board_stats(self) -> str:
        """Export board statistics and return a readable preview."""
        out_file = self.ensure_output_dir(None) / "board_stats.txt"
        return self._export(out_file, json_output=False)

    def export_board_stats(self, output_name: str | None = None) -> str:
        """Export board statistics to JSON-compatible output when available."""
        name = output_name.strip() if output_name else "board_stats.json"
        if name in {"", ".", ".."} or "/" in name or "\\" in name or PureWindowsPath(name).drive:
            raise ValueError("Output name must be a single file name, not a path.")
        return self._export(self.ensure_output_dir("stats") / name, json_output=True)

    def _export(self, out_file: Path, *, json_output: bool) -> str:
        pcb_file = self.get_pcb_file()
        try:
            if not safe_export_file(out_file):
                return "Board stats export failed: redirected or non-regular output file."
            # The output directory has already been validated by configuration.
            # Run the CLI on a fresh private artifact, never on a pre-existing target.
            format_args = ["--format", "json"] if json_output else []
            with TemporaryDirectory(prefix=".board-stats-", dir=out_file.parent) as stage:
                for attempt in ("primary", "fallback"):
                    staged = Path(stage) / attempt / out_file.name
                    staged.parent.mkdir()
                    command = (
                        [
                            "pcb",
                            "export",
                            "stats",
                            "--output",
                            str(staged),
                            *format_args,
                            str(pcb_file),
                        ]
                        if attempt == "primary"
                        else [
                            "pcb",
                            "export",
                            "stats",
                            "--input",
                            str(pcb_file),
                            "--output",
                            str(staged),
                            *format_args,
                        ]
                    )
                    code, stdout, stderr = self.run_cli_variants([command])
                    if code == 0:
                        break
                if code != 0:
                    return f"Board stats export failed: {stderr or 'unknown error'}"
                if not safe_export_file(staged):
                    return "Board stats export failed: redirected or non-regular CLI output."
                if not staged.is_file():
                    if json_output:
                        return "Board stats export completed but no output file was produced."
                    return stdout or "Board statistics were generated without a text report."

                # Read only the fresh staged result; atomically replace the destination.
                if json_output:
                    try:
                        report = json.loads(staged.read_text(encoding="utf-8"))
                        if not isinstance(report, dict):
                            raise ValueError("Expected a JSON object")
                        result = json.dumps(report, indent=2, allow_nan=False)
                    except ValueError:
                        return "Board stats export failed: CLI did not produce a valid JSON object."
                else:
                    result = self.read_preview(staged)
                if not safe_export_file(out_file):
                    return "Board stats export failed: redirected or non-regular output file."
                staged.replace(out_file)
                return result
        except OSError:
            return "Board stats export failed: could not produce or publish the report."
