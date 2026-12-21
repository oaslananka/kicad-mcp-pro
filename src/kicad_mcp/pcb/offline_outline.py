"""File-backed board outline writer (prototype; see docs/development/file-backed-pcb-writes.md).

Edits only top-level ``Edge.Cuts`` graphics of a ``.kicad_pcb`` file and leaves every other byte
untouched. The candidate is parsed by the real ``kicad-cli`` before the file is replaced, the
destination is confined under a trusted root, and a concurrent edit makes the write fail instead of
being overwritten. No KiCad GUI, IPC connection or SWIG runtime is involved.
"""

from __future__ import annotations

import json
import math
import re
import tempfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..errors import KiCadMcpError
from ..utils.sexpr import _sexpr_string
from .board_file_publish import board_format_version, publish_board_edit

# Versions whose emitted syntax was verified against a real kicad-cli. Add only with evidence.
OUTLINE_WRITE_VERSIONS = frozenset({"20260206"})
_MAX_EXTENT_MM = 5000.0
_STROKE = "(stroke (width 0.1) (type default))"
_GRAPHIC_HEADS = frozenset({"gr_line", "gr_rect", "gr_arc", "gr_circle", "gr_poly", "gr_curve"})
_EDGE_LAYER = re.compile(r'\(layer\s+"Edge\.Cuts"\s*\)')

RunCli = Callable[..., tuple[int, str, str]]


class OutlineWriteError(KiCadMcpError, ValueError):
    """The outline could not be written; the board file was not modified."""

    code = "PCB_OUTLINE_WRITE_REJECTED"
    hint = "Correct the outline request or board file and retry; the board was not modified."


class UnsupportedBoardVersionError(OutlineWriteError):
    """The board's format version is not one whose syntax this writer has verified."""

    code = "PCB_FORMAT_VERSION_UNSUPPORTED"
    hint = "Upgrade the board with `kicad-cli pcb upgrade` (or KiCad) and retry."


class OutlineExistsError(OutlineWriteError):
    """The board already has an outline and replacement was not requested."""

    code = "PCB_OUTLINE_EXISTS"
    hint = "Pass replace=True to replace the existing Edge.Cuts outline."


class OutlineVerificationError(OutlineWriteError):
    """kicad-cli rejected the candidate board or reported an invalid outline."""

    code = "PCB_OUTLINE_VERIFICATION_FAILED"
    hint = "The candidate was discarded; the board file is unchanged."


@dataclass(frozen=True, slots=True)
class OutlineSpec:
    """A rectangular board outline in millimetres; (x, y) is the top-left corner."""

    x_mm: float
    y_mm: float
    width_mm: float
    height_mm: float
    corner_radius_mm: float = 0.0


@dataclass(frozen=True, slots=True)
class OutlineWriteResult:
    """Evidence returned after a verified, published outline write."""

    path: Path
    backup_path: Path
    board_version: str
    items_written: int
    items_removed: int
    verified: bool


def _fmt(value: float) -> str:
    return f"{round(value, 6):.6f}".rstrip("0").rstrip(".") or "0"


def _validate(spec: OutlineSpec) -> None:
    values = (spec.x_mm, spec.y_mm, spec.width_mm, spec.height_mm, spec.corner_radius_mm)
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
        raise OutlineWriteError("Outline geometry must be finite numbers.")
    if not (0 < spec.width_mm <= _MAX_EXTENT_MM and 0 < spec.height_mm <= _MAX_EXTENT_MM):
        raise OutlineWriteError(f"Outline width and height must be in (0, {_MAX_EXTENT_MM:g}] mm.")
    if abs(spec.x_mm) > _MAX_EXTENT_MM or abs(spec.y_mm) > _MAX_EXTENT_MM:
        raise OutlineWriteError("Outline position is out of range.")
    if not 0 <= spec.corner_radius_mm < min(spec.width_mm, spec.height_mm) / 2:
        raise OutlineWriteError("Corner radius must be >= 0 and less than half the shorter side.")


def _string_end(text: str, quote_index: int) -> int:
    """Return the index of the quote closing the string opened at ``quote_index``."""
    index = quote_index + 1
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == '"':
            return index
        index += 1
    return len(text)


def _top_level_items(text: str) -> tuple[list[tuple[int, int]], int]:
    """Return spans of the root's direct children and the index of the root's closing paren."""
    spans: list[tuple[int, int]] = []
    depth = 0
    item_start = -1
    index = text.find("(")
    while 0 <= index < len(text):
        char = text[index]
        if char == '"':
            index = _string_end(text, index)
        elif char == "(":
            depth += 1
            if depth == 2:
                item_start = index
        elif char == ")":
            depth -= 1
            if depth == 1:
                spans.append((item_start, index + 1))
            elif depth == 0:
                return spans, index
        index += 1
    raise OutlineWriteError("Board file is truncated or unbalanced.")


def _edge_cuts_spans(text: str, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    found: list[tuple[int, int]] = []
    for begin, end in spans:
        head = re.match(r"\(\s*([A-Za-z_]+)", text[begin:end])
        if head and head.group(1) in _GRAPHIC_HEADS and _EDGE_LAYER.search(text[begin:end]):
            found.append((begin, end))
    return found


def _whole_line(text: str, begin: int, end: int) -> tuple[int, int]:
    """Widen an item's span to its whole line when it is alone on it, so no blank line remains."""
    line_begin = begin
    while line_begin > 0 and text[line_begin - 1] in "\t ":
        line_begin -= 1
    if line_begin > 0 and text[line_begin - 1] not in "\r\n":
        return begin, end
    line_end = end
    if text.startswith("\r\n", end):
        line_end += 2
    elif end < len(text) and text[end] == "\n":
        line_end += 1
    return line_begin, line_end


def outline_item_count(spec: OutlineSpec) -> int:
    """Number of Edge.Cuts graphics a spec produces."""
    return 1 if spec.corner_radius_mm == 0 else 8


def _outline_items(spec: OutlineSpec, new_uuid: Callable[[], uuid.UUID]) -> list[str]:
    x, y, w, h, r = spec.x_mm, spec.y_mm, spec.width_mm, spec.height_mm, spec.corner_radius_mm
    tail = f'(layer "Edge.Cuts") (uuid {_sexpr_string(str(new_uuid()))}))'
    if r == 0:
        return [
            f"(gr_rect (start {_fmt(x)} {_fmt(y)}) (end {_fmt(x + w)} {_fmt(y + h)}) "
            f"{_STROKE} (fill no) {tail}"
        ]
    left, right, top, bottom = x, x + w, y, y + h
    diag = r * (1 - math.sqrt(0.5))

    def pt(px: float, py: float) -> str:
        return f"{_fmt(px)} {_fmt(py)}"

    def line(a: tuple[float, float], b: tuple[float, float]) -> str:
        t = f'(layer "Edge.Cuts") (uuid {_sexpr_string(str(new_uuid()))}))'
        return f"(gr_line (start {pt(*a)}) (end {pt(*b)}) {_STROKE} {t}"

    def arc(a: tuple[float, float], m: tuple[float, float], b: tuple[float, float]) -> str:
        t = f'(layer "Edge.Cuts") (uuid {_sexpr_string(str(new_uuid()))}))'
        return f"(gr_arc (start {pt(*a)}) (mid {pt(*m)}) (end {pt(*b)}) {_STROKE} {t}"

    return [
        line((left + r, top), (right - r, top)),
        arc((right - r, top), (right - diag, top + diag), (right, top + r)),
        line((right, top + r), (right, bottom - r)),
        arc((right, bottom - r), (right - diag, bottom - diag), (right - r, bottom)),
        line((right - r, bottom), (left + r, bottom)),
        arc((left + r, bottom), (left + diag, bottom - diag), (left, bottom - r)),
        line((left, bottom - r), (left, top + r)),
        arc((left, top + r), (left + diag, top + diag), (left + r, top)),
    ]


def render_board_with_outline(
    board_text: str,
    spec: OutlineSpec,
    *,
    replace: bool = False,
    new_uuid: Callable[[], uuid.UUID] = uuid.uuid4,
) -> tuple[str, int]:
    """Return ``(new_text, removed_count)``; pure, never touches the filesystem."""
    _validate(spec)
    if not board_text.lstrip().startswith("(kicad_pcb"):
        raise OutlineWriteError("Not a KiCad board file.")
    version = board_format_version(board_text)
    if version not in OUTLINE_WRITE_VERSIONS:
        raise UnsupportedBoardVersionError(
            f"Board format version {version or 'unknown'} is not verified for outline writes "
            f"(supported: {', '.join(sorted(OUTLINE_WRITE_VERSIONS))})."
        )
    spans, close_index = _top_level_items(board_text)
    existing = _edge_cuts_spans(board_text, spans)
    if existing and not replace:
        raise OutlineExistsError(
            f"The board already has {len(existing)} Edge.Cuts outline item(s)."
        )
    newline = "\r\n" if "\r\n" in board_text else "\n"
    kept: list[str] = []
    cursor = 0
    for begin, end in existing:
        line_begin, line_end = _whole_line(board_text, begin, end)
        kept.append(board_text[cursor:line_begin])
        cursor = line_end
    kept.append(board_text[cursor:])
    stripped = "".join(kept)
    _, close_index = _top_level_items(stripped)
    head = stripped[:close_index].rstrip("\t ")
    if not head.endswith(("\n", "\r")):
        head += newline
    added = "".join(f"\t{item}{newline}" for item in _outline_items(spec, new_uuid))
    return head + added + stripped[close_index:], len(existing)


def _verify_candidate(text: str, run_cli: RunCli) -> None:
    with tempfile.TemporaryDirectory(prefix="kicad-mcp-outline-") as scratch:
        candidate = Path(scratch) / "candidate.kicad_pcb"
        report = Path(scratch) / "drc.json"
        candidate.write_text(text, encoding="utf-8", newline="")
        try:
            code, stdout, stderr = run_cli(
                "pcb", "drc", "--format", "json", "--output", str(report), str(candidate)
            )
        except OSError as exc:
            raise OutlineVerificationError(f"kicad-cli could not run: {exc}") from exc
        if code != 0 or not report.is_file():
            raise OutlineVerificationError(
                f"kicad-cli rejected the candidate board: {(stderr or stdout).strip()[:300]}"
            )
        try:
            violations = json.loads(report.read_text(encoding="utf-8")).get("violations", [])
        except (OSError, ValueError) as exc:
            raise OutlineVerificationError("kicad-cli produced an unreadable DRC report.") from exc
        if any(isinstance(v, dict) and v.get("type") == "invalid_outline" for v in violations):
            raise OutlineVerificationError("kicad-cli reports the new outline as invalid.")


def apply_outline_to_file(
    path: Path,
    spec: OutlineSpec,
    *,
    allowed_root: Path,
    run_cli: RunCli,
    replace: bool = False,
) -> OutlineWriteResult:
    """Verify then atomically publish a new outline; back up the original first."""
    published = publish_board_edit(
        path,
        allowed_root=allowed_root,
        error=OutlineWriteError,
        staging_prefix=".kicad-mcp-outline-",
        transform=lambda text: render_board_with_outline(text, spec, replace=replace),
        verify=lambda candidate: _verify_candidate(candidate, run_cli),
    )
    return OutlineWriteResult(
        path=published.path,
        backup_path=published.backup_path,
        board_version=published.board_version,
        items_written=outline_item_count(spec),
        items_removed=published.payload,
        verified=True,
    )
