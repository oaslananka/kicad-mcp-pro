"""KiCad CLI jobset export tools.

Wraps ``kicad-cli jobset`` subcommands for headless workflow automation.
"""

from __future__ import annotations

import json as _json
from collections.abc import Iterator
from pathlib import Path, PureWindowsPath
from typing import Any

from mcp.server.mcpserver import MCPServer as FastMCP

from ..config import get_config
from ..errors import UnsafePathError
from ..export.output_safety import require_safe_export_target
from .export_support import _ensure_output_dir, _run_cli, _run_cli_variants
from .metadata import headless_compatible


@headless_compatible
def jobset_list_templates() -> str:
    """List available KiCad jobset templates.

    Runs ``kicad-cli jobset list`` and returns the JSON output parsed
    as a readable summary.  Jobset templates define pre-configured batch
    export workflows (Gerber + drill + PDF + IPC-2581, etc.).
    """
    cfg = get_config()
    code, stdout, stderr = _run_cli_variants(
        [
            ["jobset", "list", "--format", "json", str(cfg.kicad_cli.parent)],
            ["jobset", "list", "--format", "json"],
        ]
    )
    if code != 0:
        return f"Failed to list jobset templates: {stderr or 'unknown error'}"

    try:
        templates: Any = _json.loads(stdout)
    except _json.JSONDecodeError:
        return stdout or "Jobset templates listed (non-JSON output)."

    if isinstance(templates, list):
        if not templates:
            return "No jobset templates found."
        lines = [f"# Available Jobset Templates ({len(templates)})", ""]
        for tpl in templates:
            name = tpl.get("name", tpl.get("title", "?"))
            desc = tpl.get("description", tpl.get("desc", ""))
            lines.append(f"- **{name}**")
            if desc:
                lines.append(f"  {desc}")
        return "\n".join(lines)

    return stdout or "Jobset templates listed."


@headless_compatible
def jobset_export(output_name: str = "") -> str:
    """Run a KiCad jobset to produce multiple export artifacts at once.

    A jobset is a JSON definition file that bundles several export steps
    (Gerber, drill, PDF, IPC-2581, ODB++, STEP, pick-and-place, BOM, …)
    into a single ``kicad-cli jobset export`` invocation.  The jobset
    definition is loaded from the project directory or from a template
    selected via ``jobset_list_templates``.

    Parameters
    ----------
    output_name : str
        Optional basename for the output archive (without extension).
        Defaults to the board basename.
    """
    cfg = get_config()
    if cfg.pcb_file is None:
        return "No PCB file configured. Call kicad_set_project() first."

    out_dir = _ensure_output_dir("jobset")
    board_stem = cfg.pcb_file.stem
    out_stem = Path(output_name.strip() or board_stem).name
    out_file = require_safe_export_target(out_dir / f"{out_stem}.zip")

    code, _, stderr = _run_cli_variants(
        [
            [
                "jobset",
                "export",
                "--output",
                str(out_file),
                str(cfg.pcb_file),
            ],
            [
                "jobset",
                "export",
                "--input",
                str(cfg.pcb_file),
                "--output",
                str(out_file),
            ],
        ]
    )
    if code != 0:
        return f"Jobset export failed: {stderr or 'unknown error'}"

    existing = sorted(p for p in out_dir.iterdir() if p.is_file())
    lines = [f"Jobset export completed in {out_dir}:", ""]
    for p in existing:
        size = _format_size(p.stat().st_size)
        lines.append(f"- {p.name}  ({size})")
    return "\n".join(lines)


def _refuse_unsafe_jobset(jobset_path: Path) -> None:
    """Refuse a jobset that could run a program or write outside the project.

    A jobset file is project content, so it is untrusted. KiCad's ``special_*``
    jobs run shell commands and copy arbitrary files.
    """
    try:
        document = _json.loads(jobset_path.read_text(encoding="utf-8-sig"))
        jobs = [str(job["type"]).casefold() for job in document["jobs"]]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise UnsafePathError("The jobset file could not be read as a KiCad jobset.") from exc
    if any(kind.startswith("special_") for kind in jobs):
        raise UnsafePathError(
            "Jobsets with command or file-copy jobs are not run by this server. "
            "Run them in KiCad after reviewing them."
        )
    if any(_leaves_project(value) for value in _output_values(document)):
        raise UnsafePathError("Jobset outputs must be plain relative paths inside the project.")


def _output_values(node: object) -> Iterator[str]:
    """Yield every string setting that names where a job writes."""
    if isinstance(node, dict):
        for key, value in node.items():
            name = str(key).casefold()
            if isinstance(value, str) and ("output" in name or name.endswith(("path", "dir"))):
                yield value
            else:
                yield from _output_values(value)
    elif isinstance(node, list):
        for item in node:
            yield from _output_values(item)


def _leaves_project(value: str) -> bool:
    path = PureWindowsPath(value)
    return bool(path.anchor) or ".." in path.parts or "$" in value or value.startswith("~")


def _resolve_jobset_output_args(output: str, project_dir: Path) -> list[str]:
    if not output:
        return []
    try:
        from ..path_safety import resolve_under

        out_path = resolve_under(project_dir, output)
        return ["--output", str(out_path)]
    except Exception as exc:
        raise ValueError(f"Unsafe output path: {exc}") from exc


@headless_compatible
def jobset_run(
    project_file: str = "",
    jobset_file: str = "",
    output: str = "",
    stop_on_error: bool = True,
) -> str:
    """Run a KiCad jobset file against a project.

    Parameters
    ----------
    project_file : str
        Path to the KiCad project file (.kicad_pro). If omitted, the active project is used.
    jobset_file : str
        Path to the jobset file (.kicad_jobset). This parameter is required.
    output : str
        Jobset file output directory or file path.
    stop_on_error : bool
        Stop processing jobs sequentially on the first failure of a job.
    """
    cfg = get_config()
    if not jobset_file:
        return "Error: jobset_file parameter is required."

    raw_project = project_file or cfg.project_file
    try:
        from ..path_safety import resolve_under

        proj_path = (
            resolve_under(cfg.project_dir or cfg.workspace, raw_project) if raw_project else None
        )
    except Exception as exc:
        raise ValueError(f"Unsafe project path: {exc}") from exc
    if proj_path is None or not proj_path.is_file():
        return "No KiCad project file configured or found. Call kicad_set_project() first."

    try:
        from ..path_safety import resolve_under

        jobset_path = resolve_under(cfg.project_dir or cfg.workspace, jobset_file)
    except Exception as exc:
        raise ValueError(f"Unsafe jobset path: {exc}") from exc

    if not jobset_path.exists():
        return f"Jobset file not found: {jobset_file}"

    out_args = _resolve_jobset_output_args(output, cfg.project_dir or cfg.workspace)
    _refuse_unsafe_jobset(jobset_path)

    cmd = ["jobset", "run"]
    if stop_on_error:
        cmd.append("--stop-on-error")
    cmd.extend(["--file", str(jobset_path)])
    cmd.extend(out_args)
    cmd.append(str(proj_path))

    code, stdout, stderr = _run_cli(*cmd)
    if code != 0:
        return f"Jobset run failed: {stderr or stdout or 'unknown error'}"
    return f"Jobset executed successfully:\n{stdout or 'No output returned'}"


@headless_compatible
def jobset_validate(jobset_file: str = "") -> str:
    """Validate a KiCad jobset file's basic JSON structure.

    Parameters
    ----------
    jobset_file : str
        Path to the jobset file (.kicad_jobset) to validate.
    """
    cfg = get_config()
    if not jobset_file:
        return "Error: jobset_file parameter is required."

    try:
        from ..path_safety import resolve_under

        jobset_path = resolve_under(cfg.project_dir or cfg.workspace, jobset_file)
    except Exception as exc:
        raise ValueError(f"Unsafe jobset path: {exc}") from exc

    if not jobset_path.exists():
        return f"Jobset file not found: {jobset_file}"

    try:
        with open(jobset_path, encoding="utf-8") as f:
            content = _json.load(f)
    except Exception as exc:
        return f"Validation failed: Invalid JSON format: {exc}"

    if "jobs" not in content:
        return "Validation failed: Missing required 'jobs' array key."

    jobs = content["jobs"]
    if not isinstance(jobs, list):
        return "Validation failed: 'jobs' must be a list."

    return f"Jobset file is valid. Found {len(jobs)} jobs defined."


def register(mcp: FastMCP) -> None:
    """Register jobset (batch export) tools."""
    mcp.tool()(jobset_list_templates)
    mcp.tool()(jobset_export)
    mcp.tool()(jobset_run)
    mcp.tool()(jobset_validate)


def _format_size(bytes_count: int) -> str:
    """Format a byte count as a human-readable string."""
    count = float(bytes_count)
    for unit in ("B", "KB", "MB", "GB"):
        if count < 1024.0:
            return f"{count:.1f} {unit}"
        count /= 1024.0
    return f"{count:.1f} TB"
