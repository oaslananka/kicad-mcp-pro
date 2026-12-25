"""Shared KiCad CLI and export path helpers.

This module intentionally has no dependency on public tool modules.  Keeping
these helpers here lets validation, DFM, routing, and export code share the
same CLI behavior without creating import cycles between tool modules.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from ..config import get_config
from ..schematic.sheet_guard import assert_sheet_links_confined
from ..utils import telemetry as otel

_CLI_RETRY_ATTEMPTS = 3
_CLI_RETRY_BASE_DELAY_SEC = 0.1
__all__ = ["_run_cli", "_run_cli_variants", "subprocess", "time"]
_TRANSIENT_CLI_PATTERNS = (
    "timeout",
    "timed out",
    "connection refused",
    "resource busy",
    "kicad is busy",
    "cannot respond to api requests",
    "gui appears to be busy",
    "temporarily unavailable",
    "ipc",
    "socket",
)


def _sanitize_cli_text(text: str) -> str:
    cfg = get_config()
    sanitized = text.replace(str(cfg.kicad_cli), "kicad-cli")
    if cfg.project_dir is not None:
        sanitized = sanitized.replace(str(cfg.project_dir), "<project>")
    sanitized = sanitized.strip()
    if (
        "kicad is busy" in sanitized.casefold()
        or "cannot respond to api requests" in sanitized.casefold()
    ):
        return (
            f"{sanitized} KiCad GUI appears to be busy or modal; retry after closing dialogs, "
            "finishing the current edit, or saving the board."
        )
    return sanitized


def _schematics_read_by(args: tuple[str, ...]) -> list[Path]:
    """Return the root schematics ``kicad-cli`` will open for these arguments."""
    outputs = {index + 1 for index, arg in enumerate(args) if arg in {"--output", "-o"}}
    inputs = [(index, Path(arg)) for index, arg in enumerate(args) if index not in outputs]
    if args[:1] == ("sch",):
        named = {index + 1 for index, arg in enumerate(args) if arg == "--input"}
        named.add(len(args) - 1)
        return [
            path
            for index, path in inputs
            if path.suffix.casefold() in {".kicad_sch", ".sch"} or index in named
        ]
    if args[:1] == ("jobset",) or "--schematic-parity" in args:
        return [
            path.with_suffix(".kicad_sch")
            for _, path in inputs
            if path.suffix.casefold() in {".kicad_pro", ".kicad_pcb"}
        ]
    return []


def _run_cli(*args: str, timeout: float | None = None, retry: bool = True) -> tuple[int, str, str]:
    """Run kicad-cli with the supplied arguments."""
    cfg = get_config()
    for schematic in _schematics_read_by(args):
        assert_sheet_links_confined(schematic, cfg.workspace)
    command = otel.safe_cli_command(args)
    started = time.perf_counter()
    status = "error"
    return_code: int | None = None
    last_result = (1, "", "The kicad-cli command did not run.")
    with otel.cli_span(command) as span:
        try:
            if not cfg.kicad_cli.exists():
                raise FileNotFoundError(
                    "kicad-cli is not available. Set KICAD_MCP_KICAD_CLI to a valid executable."
                )

            attempts = _CLI_RETRY_ATTEMPTS if retry else 1
            for attempt in range(attempts):
                try:
                    result = subprocess.run(
                        [str(cfg.kicad_cli), *args],
                        capture_output=True,
                        text=True,
                        errors="replace",
                        timeout=timeout or cfg.cli_timeout,
                        check=False,
                    )
                    last_result = (
                        result.returncode,
                        _sanitize_cli_text(result.stdout),
                        _sanitize_cli_text(result.stderr),
                    )
                except subprocess.TimeoutExpired as exc:
                    last_result = (
                        124,
                        _sanitize_cli_text(str(exc.stdout or "")),
                        "The kicad-cli command timed out.",
                    )
                except OSError as exc:
                    last_result = (1, "", _sanitize_cli_text(str(exc)))

                code, _stdout, stderr = last_result
                return_code = code
                status = {0: "ok", 124: "timeout"}.get(code, "error")
                if code == 0:
                    return last_result
                if attempt == attempts - 1:
                    return last_result
                if not _is_transient_cli_failure(stderr):
                    return last_result
                time.sleep(_CLI_RETRY_BASE_DELAY_SEC * (2**attempt))
            return last_result
        finally:
            otel.record_cli_invocation(command, status, time.perf_counter() - started)
            otel.finish_cli_span(span, status=status, return_code=return_code)


def _is_transient_cli_failure(stderr: str) -> bool:
    lowered = stderr.casefold()
    return any(pattern in lowered for pattern in _TRANSIENT_CLI_PATTERNS)


def _run_cli_with_deadline(variant: list[str], deadline: float) -> tuple[int, str, str]:
    remaining = min(get_config().cli_timeout, deadline - time.monotonic())
    if remaining <= 0:
        raise TimeoutError("PCB verification time budget exhausted.")
    result = _run_cli(*variant, timeout=remaining, retry=False)
    if result[0] == 124 or time.monotonic() >= deadline:
        raise TimeoutError("PCB verification time budget exhausted or CLI timed out.")
    return result


def _run_cli_variants(
    variants: list[list[str]], *, deadline: float | None = None
) -> tuple[int, str, str]:
    """Try multiple command variants and return the first success."""
    last_result = (1, "", "No CLI variants were attempted.")
    for variant in variants:
        try:
            result = (
                _run_cli(*variant)
                if deadline is None
                else _run_cli_with_deadline(variant, deadline)
            )
        except subprocess.TimeoutExpired:
            if deadline is not None:
                raise TimeoutError("PCB verification CLI timed out.") from None
            result = (124, "", "The kicad-cli command timed out.")
        if result[0] == 0:
            return result
        last_result = result
    return last_result


def _get_pcb_file() -> Path:
    cfg = get_config()
    if cfg.pcb_file is None or not cfg.pcb_file.exists():
        raise ValueError(
            "No PCB file is configured. Call kicad_set_project() or set KICAD_MCP_PCB_FILE."
        )
    return cfg.pcb_file


def _get_sch_file() -> Path:
    cfg = get_config()
    if cfg.sch_file is None or not cfg.sch_file.exists():
        raise ValueError(
            "No schematic file is configured. Call kicad_set_project() or set KICAD_MCP_SCH_FILE."
        )
    return cfg.sch_file


def _ensure_output_dir(subdir: str | None = None) -> Path:
    return get_config().ensure_output_dir(subdir)
