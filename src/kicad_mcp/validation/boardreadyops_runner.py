"""Run an installed BoardReadyOps on the active project and read its result.

BoardReadyOps is a separate command line program with rules of its own. This server only
asks it: it installs nothing, runs its own DRC and ERC itself, and no gate depends on the
answer. The project, the output and the reports of the program are untrusted data.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess  # nosec B404
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from typing import Literal, cast

from pydantic import BaseModel, ValidationError

from ..config import get_config
from ..export.output_safety import publish_staged_export, staged_export_file
from ..models.boardreadyops import (
    BoardReadyOpsFinding,
    BoardReadyOpsReport,
    RuleNotChecked,
    Severity,
    Status,
)
from ..path_safety import assert_within
from ..utils.launcher import find_program

PROGRAM = "boardreadyops"
OLDEST_VERSION = (1, 76, 0)
SUPPORTED = "1.76.0 or a later 1.x version"
JSON_NAME = "result.json"
HTML_NAME = "board-report.html"
LOG_NAME = "output.log"
_FORMAT = "schemaVersion"
# 0: nothing blocks, 1: something blocks or was not checked. Every other code has no result.
RESULT_CODES = (0, 1)
MOST_FINDINGS = 20
MOST_BYTES = 128 * 1024 * 1024
_VERSION_SECONDS = 30.0
_POLL_SECONDS = 0.1
_SEVERITIES: tuple[Severity, ...] = ("critical", "high", "medium", "low", "info")
_OWN_CHECKS = (
    RuleNotChecked(rule="drc.kicad", reason="This server runs KiCad DRC itself: run_drc."),
    RuleNotChecked(rule="erc.kicad", reason="This server runs KiCad ERC itself: run_erc."),
)
_VERSION = re.compile(r"\b(\d{1,6})\.(\d{1,6})\.(\d{1,6})\b")
_BATCH_SCRIPT = re.compile(r'%~?dp0%?\\([^"%]+\.[cm]?js)"')
_TERMINAL_COLOR = re.compile(r"\x1b\[[0-9;]*m")
_INSTALL = "Ask the user to install it: npm install --global boardreadyops"
_UPDATE = "Ask the user to update it: npm install --global boardreadyops@latest"
# What Node.js, KiCad and the operating system need. Tokens and settings of this server stay here.
_PASSED_ON = frozenset(
    "PATH PATHEXT SYSTEMROOT SYSTEMDRIVE WINDIR COMSPEC TEMP TMP TMPDIR HOME USERPROFILE APPDATA "
    "LOCALAPPDATA PROGRAMDATA PROGRAMFILES LANG LC_ALL LC_CTYPE LD_LIBRARY_PATH "
    "XDG_CONFIG_HOME XDG_CACHE_HOME XDG_DATA_HOME XDG_RUNTIME_DIR".split()
)
_KICAD_FOLDER = re.compile(r"KICAD(?!_MCP)\w*_(?:DIR|HOME|LIB)")


class _Resource(BaseModel):
    path: str


class _Place(BaseModel):
    x: float
    y: float
    units: str = "mm"
    layer: str | None = None


class _Location(BaseModel):
    line: int | None = None
    boardCoordinates: _Place | None = None  # noqa: N815 - the name in the report


class _Finding(BaseModel):
    ruleId: str  # noqa: N815 - the name in the report
    severity: Severity
    message: str
    resource: _Resource
    location: _Location | None = None
    suppressed: bool = False


class _NotChecked(BaseModel):
    ruleId: str  # noqa: N815 - the name in the report
    message: str


class _Tool(BaseModel):
    name: Literal["boardreadyops"]


class _Result(BaseModel):
    tool: _Tool
    status: Literal["passed", "failed"]
    findings: list[_Finding]
    notChecked: list[_NotChecked] = []  # noqa: N815 - the name in the report


class _NoResultError(Exception):
    """The run ended without a result that can be used."""

    def __init__(self, status: Status, summary: str, next_step: str = "") -> None:
        super().__init__(summary)
        self.status = status
        self.next_step = next_step


@dataclass(frozen=True, slots=True)
class _Ended:
    code: int
    output: str


def find_command() -> list[str] | None:
    """The configured program, else the one on ``PATH``. Never one from the project."""
    cfg = get_config()
    configured = cfg.boardreadyops_cli
    if configured is not None and (
        not configured.is_absolute()
        or (
            cfg.project_dir is not None
            and configured.resolve().is_relative_to(cfg.project_dir.resolve())
        )
    ):
        return None
    found = find_program(PROGRAM if configured is None else str(configured))
    if found is None:
        return None
    program = Path(found)
    return _without_shell(program) if program.suffix.lower() in (".cmd", ".bat") else [found]


def _without_shell(batch: Path) -> list[str] | None:
    """Node.js and the script behind a ``.cmd`` file of npm, which only a shell could run."""
    named = _BATCH_SCRIPT.search(batch.read_text(encoding="utf-8", errors="replace"))
    node = find_program("node")
    if named is None or node is None:
        return None
    script = batch.parent.joinpath(*named.group(1).split("\\"))
    return [node, str(script)] if script.is_file() else None


def run_boardreadyops(cancel: Event | None = None) -> BoardReadyOpsReport:
    """Check the active project and give the result, or say why there is none."""
    cfg = get_config()
    if cfg.project_dir is None:
        raise ValueError("No project is configured. Call kicad_set_project() first.")
    project = cfg.project_dir.resolve()
    assert_within(cfg.workspace, project)
    command = find_command()
    if command is None:
        return BoardReadyOpsReport(
            status="not_installed",
            summary="BoardReadyOps was not found, so nothing was checked.",
            next_step=f"{_INSTALL}. Or set KICAD_MCP_BOARDREADYOPS_CLI to its absolute path.",
        )
    version = ""
    with TemporaryDirectory(
        prefix="kicad-mcp-boardreadyops-", ignore_cleanup_errors=True
    ) as folder:
        stage = Path(folder).resolve()
        run = _Run(stage, cancel or Event())
        try:
            version = _supported_version(run, command)
            ended = run.wait(_check(command, project, stage), cfg.boardreadyops_timeout_sec)
            result = _read_result(ended, stage)
        except _NoResultError as reason:
            return BoardReadyOpsReport(
                status=reason.status,
                summary=str(reason),
                next_step=reason.next_step,
                program_version=version,
            )
        return _answer(result, ended.code, version, _publish(stage))


def _check(command: Sequence[str], project: Path, stage: Path) -> list[str]:
    cfg = get_config()
    words = [*command, "run", str(project)]
    if cfg.project_file is not None:
        words += ["--project", str(cfg.project_file.resolve())]
    # Safe mode: no plugin, notification or report file that the project itself asks for.
    words += ["--safe-mode", "--quiet", "--color", "never"]
    for own in _OWN_CHECKS:
        words += ["--skip", own.rule]
    if cfg.kicad_cli.is_file():
        words += ["--kicad-cli", str(cfg.kicad_cli.resolve())]
    return [*words, "--json", str(stage / JSON_NAME), "--html", str(stage / HTML_NAME)]


def _supported_version(run: _Run, command: Sequence[str]) -> str:
    said = _VERSION.search(run.wait([*command, "--version"], _VERSION_SECONDS).output)
    number = tuple(int(part) for part in said.groups()) if said else (0, 0, 0)
    if said is None or number < OLDEST_VERSION or number[0] != OLDEST_VERSION[0]:
        found = said.group() if said else "an unknown version"
        raise _NoResultError(
            "unsupported",
            f"BoardReadyOps {found} is installed. This server needs {SUPPORTED}.",
            f"{_UPDATE}. This server needs {SUPPORTED}.",
        )
    return said.group()


class _Run:
    """Runs one program after the other in a private folder and always ends what it started."""

    def __init__(self, stage: Path, cancel: Event) -> None:
        self._stage = stage
        self._cancel = cancel

    def wait(self, command: Sequence[str], seconds: float) -> _Ended:
        log = self._stage / LOG_NAME
        deadline = time.monotonic() + seconds
        try:
            with log.open("wb") as stream:
                # A list without a shell. The program comes from find_command, never from the
                # project, and the only words from outside are paths.
                # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit  # noqa: E501
                process = subprocess.Popen(  # nosec B603
                    command,
                    cwd=self._stage,
                    env=_environment(),
                    stdin=subprocess.DEVNULL,
                    stdout=stream,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        except OSError as error:
            raise _NoResultError(
                "failed", f"BoardReadyOps could not be started: {_plain(str(error))}"
            ) from error
        try:
            while process.poll() is None:
                self._may_go_on(deadline)
                self._cancel.wait(_POLL_SECONDS)
        finally:
            if process.poll() is None:
                _end_tree(process)
        self._check_size()
        return _Ended(process.returncode, log.read_text(encoding="utf-8", errors="replace"))

    def _may_go_on(self, deadline: float) -> None:
        if self._cancel.is_set():
            raise _NoResultError("failed", "The check was stopped.")
        if time.monotonic() > deadline:
            raise _NoResultError(
                "timeout",
                "BoardReadyOps did not finish in time and was stopped.",
                "Allow more time with KICAD_MCP_BOARDREADYOPS_TIMEOUT_SEC.",
            )
        self._check_size()

    def _check_size(self) -> None:
        files = (self._stage / name for name in (LOG_NAME, JSON_NAME, HTML_NAME))
        if sum(file.stat().st_size for file in files if file.is_file()) > MOST_BYTES:
            raise _NoResultError(
                "failed", "BoardReadyOps wrote too much output, so it was not read."
            )


def _environment() -> dict[str, str]:
    return {
        name: value
        for name, value in os.environ.items()
        if name.upper() in _PASSED_ON or _KICAD_FOLDER.fullmatch(name.upper())
    }


def _end_tree(process: subprocess.Popen[bytes]) -> None:
    """End the program and everything that it started, such as Node.js and kicad-cli."""
    if sys.platform == "win32":
        import ctypes

        folder = ctypes.create_unicode_buffer(260)
        ctypes.windll.kernel32.GetSystemDirectoryW(folder, len(folder))
        # taskkill from the folder that Windows itself names, not from PATH or the environment.
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit  # noqa: E501
        subprocess.run(  # nosec B603
            # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-tainted-env-args.dangerous-subprocess-use-tainted-env-args  # noqa: E501
            [str(Path(folder.value) / "taskkill.exe"), "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def _read_result(ended: _Ended, stage: Path) -> _Result:
    file = stage / JSON_NAME
    if ended.code not in RESULT_CODES or not file.is_file():
        said = _plain(ended.output[-2000:], 600) or "It wrote no message."
        raise _NoResultError(
            "failed", f"BoardReadyOps ended with exit code {ended.code} and no result: {said}"
        )
    try:
        content: object = json.loads(file.read_bytes())
        if isinstance(content, dict) and cast("dict[str, object]", content).get(_FORMAT) != 1:
            raise _NoResultError(
                "unsupported",
                "BoardReadyOps wrote a result in a format that this server does not know.",
                "Update this server.",
            )
        return _Result.model_validate(content)
    except (ValueError, RecursionError, ValidationError) as error:
        raise _NoResultError("failed", "The result of BoardReadyOps could not be read.") from error


def _publish(stage: Path) -> dict[str, str]:
    """Move the reports to the output folder of this server, never through a link."""
    folder = get_config().ensure_output_dir(PROGRAM)
    published: dict[str, str] = {}
    for name in (JSON_NAME, HTML_NAME):
        source = stage / name
        if source.is_file():
            with staged_export_file(folder / name) as staged:
                shutil.copyfile(source, staged)
                publish_staged_export(staged, folder / name)
            published[name] = str(folder / name)
    return published


def _answer(
    result: _Result, code: int, version: str, reports: dict[str, str]
) -> BoardReadyOpsReport:
    findings = sorted(
        (finding for finding in result.findings if not finding.suppressed),
        key=lambda finding: _SEVERITIES.index(finding.severity),
    )
    counted = Counter(finding.severity for finding in findings)
    passed = code == 0 and result.status == "passed"
    summary = f"BoardReadyOps {version} reports {len(findings)} findings"
    if result.notChecked:
        summary += f" and could not check {len(result.notChecked)} rules"
    return BoardReadyOpsReport(
        status="checked",
        summary=f"{summary}. DRC and ERC were left out, because this server runs them itself.",
        outcome="passed" if passed else "failed",
        program_version=version,
        counts={severity: counted[severity] for severity in _SEVERITIES},
        total_findings=len(findings),
        findings=[
            BoardReadyOpsFinding(
                rule=_plain(finding.ruleId, 100),
                severity=finding.severity,
                message=_plain(finding.message),
                file=_plain(finding.resource.path),
                position=_position(finding.location),
            )
            for finding in findings[:MOST_FINDINGS]
        ],
        not_checked=[
            RuleNotChecked(rule=_plain(item.ruleId, 100), reason=_plain(item.message))
            for item in result.notChecked[:MOST_FINDINGS]
        ],
        not_run_here=list(_OWN_CHECKS),
        json_report=reports.get(JSON_NAME, ""),
        html_report=reports.get(HTML_NAME, ""),
    )


def _position(location: _Location | None) -> str:
    if location is None:
        return ""
    place = location.boardCoordinates
    if place is not None:
        text = f"{place.x:g}, {place.y:g} {place.units}"
        return _plain(f"{text} on {place.layer}" if place.layer else text, 100)
    return "" if location.line is None else f"line {location.line}"


def _plain(text: str, most: int = 300) -> str:
    """One line of visible signs. The text can come from a design file."""
    visible = "".join(sign if sign.isprintable() else " " for sign in _TERMINAL_COLOR.sub("", text))
    line = " ".join(visible.split())
    return line if len(line) <= most else f"{line[: most - 1]}…"
