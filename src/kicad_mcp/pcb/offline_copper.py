"""File-backed track and via writer (see docs/development/file-backed-pcb-writes.md).

Appends explicit straight track segments and through vias to a ``.kicad_pcb`` file and leaves every
other byte untouched. Nets are referenced by name, which is how KiCad 10 stores them, and a net
that the board does not already contain is refused instead of invented. The candidate is parsed by
the real ``kicad-cli`` and re-saved by it before the file is replaced, so the write is accepted
only if KiCad itself keeps every new item. No KiCad GUI, IPC connection or SWIG runtime is involved.
This is a placement primitive: it does not plan routes and does not gate on DRC results.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import tempfile
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import KiCadMcpError
from ..utils.sexpr import _sexpr_string
from .board_file_publish import (
    NothingToPublishError,
    board_format_version,
    publish_board_edit,
)
from .offline_outline import RunCli, _top_level_items

# Versions whose emitted syntax was verified against a real kicad-cli. Add only with evidence.
COPPER_WRITE_VERSIONS = frozenset({"20260206"})
_MAX_EXTENT_MM = 5000.0
_MAX_WIDTH_MM = 100.0
_MAX_VIA_DIAMETER_MM = 20.0
_MAX_ITEMS = 1000
_UUID_NAMESPACE = uuid.UUID("0c3d7a52-6f1e-5b8a-9d42-7e5a1c9b3f60")
_COPPER_LAYER = re.compile(r'\(\s*\d+\s+"([^"]+)"\s+(?:signal|power|mixed|jumper)\b')
_NET_NAME = re.compile(r'\(net\s+"((?:\\.|[^"\\])*)"\)')
_THROUGH_LAYERS = ("F.Cu", "B.Cu")


class CopperWriteError(KiCadMcpError, ValueError):
    """The tracks or vias could not be written; the board file was not modified."""

    code = "PCB_COPPER_WRITE_REJECTED"
    hint = "Correct the track/via request or board file and retry; the board was not modified."


class UnsupportedCopperVersionError(CopperWriteError):
    """The board's format version is not one whose syntax this writer has verified."""

    code = "PCB_FORMAT_VERSION_UNSUPPORTED"
    hint = "Upgrade the board with `kicad-cli pcb upgrade` (or KiCad) and retry."


class CopperVerificationError(CopperWriteError):
    """kicad-cli rejected the candidate board or did not keep every new item."""

    code = "PCB_COPPER_VERIFICATION_FAILED"
    hint = "The candidate was discarded; the board file is unchanged."


@dataclass(frozen=True, slots=True)
class TrackSpec:
    """One straight track segment in millimetres on a copper layer."""

    start: tuple[float, float]
    end: tuple[float, float]
    layer: str = "F.Cu"
    width_mm: float = 0.25
    net: str = ""


@dataclass(frozen=True, slots=True)
class ViaSpec:
    """One through via in millimetres (F.Cu to B.Cu)."""

    at: tuple[float, float]
    diameter_mm: float = 0.8
    drill_mm: float = 0.4
    net: str = ""


@dataclass(frozen=True, slots=True)
class CopperEdit:
    """What a render added; items already present are counted as skipped."""

    tracks_added: int
    vias_added: int
    skipped: int
    uuids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CopperWriteResult:
    """Evidence returned after a verified, published write (or a verified no-op)."""

    path: Path
    backup_path: Path | None
    board_version: str
    tracks_added: int
    vias_added: int
    skipped: int
    violation_count: int
    violation_types: dict[str, int] = field(default_factory=dict)
    verified: bool = False


def _fmt(value: float) -> str:
    return f"{round(value, 6):.6f}".rstrip("0").rstrip(".") or "0"


def _finite(*values: float) -> bool:
    return all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)


def _validate_track(track: TrackSpec) -> None:
    coords = (*track.start, *track.end)
    if not _finite(*coords, track.width_mm):
        raise CopperWriteError("Track geometry must be finite numbers.")
    if any(abs(v) > _MAX_EXTENT_MM for v in coords):
        raise CopperWriteError("Track position is out of range.")
    if not 0 < track.width_mm <= _MAX_WIDTH_MM:
        raise CopperWriteError(f"Track width must be in (0, {_MAX_WIDTH_MM:g}] mm.")
    if track.start == track.end:
        raise CopperWriteError("A track must have a non-zero length.")


def _validate_via(via: ViaSpec) -> None:
    if not _finite(*via.at, via.diameter_mm, via.drill_mm):
        raise CopperWriteError("Via geometry must be finite numbers.")
    if any(abs(v) > _MAX_EXTENT_MM for v in via.at):
        raise CopperWriteError("Via position is out of range.")
    if not 0 < via.drill_mm < via.diameter_mm <= _MAX_VIA_DIAMETER_MM:
        raise CopperWriteError(f"A via needs 0 < drill < diameter <= {_MAX_VIA_DIAMETER_MM:g} mm.")


def _validate_request(tracks: Sequence[TrackSpec], vias: Sequence[ViaSpec]) -> None:
    if not tracks and not vias:
        raise CopperWriteError("Provide at least one track or via.")
    if len(tracks) + len(vias) > _MAX_ITEMS:
        raise CopperWriteError(f"Provide at most {_MAX_ITEMS} tracks and vias per call.")
    for track in tracks:
        _validate_track(track)
    for via in vias:
        _validate_via(via)


def _board_layers(text: str) -> list[str]:
    return _COPPER_LAYER.findall(text)


def _resolve_layer(layer: str, copper: Sequence[str]) -> str:
    candidate = layer if layer in copper else layer.replace("_", ".")
    if candidate not in copper:
        raise CopperWriteError(
            f"{layer!r} is not a copper layer of this board (available: {', '.join(copper)})."
        )
    return candidate


def _check_net(net: str, known: set[str]) -> str:
    if not net:
        return ""
    quoted = _sexpr_string(net)
    if quoted[1:-1] not in known:
        raise CopperWriteError(
            f"Net {net!r} does not exist on the board; create it from the schematic netlist first."
        )
    return f" (net {quoted})"


def _item_uuid(*parts: object) -> str:
    return str(uuid.uuid5(_UUID_NAMESPACE, "|".join(str(part) for part in parts)))


def _render_items(
    text: str, tracks: Sequence[TrackSpec], vias: Sequence[ViaSpec]
) -> tuple[list[str], CopperEdit]:
    copper = _board_layers(text)
    known = set(_NET_NAME.findall(text))
    lines: list[str] = []
    uuids: list[str] = []
    added = {"track": 0, "via": 0}
    skipped = 0

    def take(kind: str, item_uuid: str, line: str) -> None:
        nonlocal skipped
        if item_uuid in uuids or f'"{item_uuid}"' in text:
            skipped += 1
            return
        uuids.append(item_uuid)
        lines.append(line)
        added[kind] += 1

    for track in tracks:
        layer = _resolve_layer(track.layer, copper)
        net = _check_net(track.net, known)
        item_uuid = _item_uuid("segment", track.net, layer, track.start, track.end, track.width_mm)
        take(
            "track",
            item_uuid,
            f"(segment (start {_fmt(track.start[0])} {_fmt(track.start[1])}) "
            f"(end {_fmt(track.end[0])} {_fmt(track.end[1])}) (width {_fmt(track.width_mm)}) "
            f'(layer "{layer}"){net} (uuid "{item_uuid}"))',
        )
    for via in vias:
        if not all(name in copper for name in _THROUGH_LAYERS):
            raise CopperWriteError("Through vias need both F.Cu and B.Cu in the board's layers.")
        net = _check_net(via.net, known)
        item_uuid = _item_uuid("via", via.net, via.at, via.diameter_mm, via.drill_mm)
        take(
            "via",
            item_uuid,
            f"(via (at {_fmt(via.at[0])} {_fmt(via.at[1])}) (size {_fmt(via.diameter_mm)}) "
            f'(drill {_fmt(via.drill_mm)}) (layers "F.Cu" "B.Cu"){net} (uuid "{item_uuid}"))',
        )
    return lines, CopperEdit(added["track"], added["via"], skipped, tuple(uuids))


def render_board_with_copper(
    board_text: str,
    tracks: Sequence[TrackSpec],
    vias: Sequence[ViaSpec],
) -> tuple[str, CopperEdit]:
    """Return ``(new_text, edit)``; pure, never touches the filesystem."""
    _validate_request(tracks, vias)
    if not board_text.lstrip().startswith("(kicad_pcb"):
        raise CopperWriteError("Not a KiCad board file.")
    version = board_format_version(board_text)
    if version not in COPPER_WRITE_VERSIONS:
        raise UnsupportedCopperVersionError(
            f"Board format version {version or 'unknown'} is not verified for track and via "
            f"writes (supported: {', '.join(sorted(COPPER_WRITE_VERSIONS))})."
        )
    lines, edit = _render_items(board_text, tracks, vias)
    if not lines:
        return board_text, edit
    try:
        _, close_index = _top_level_items(board_text)
    except KiCadMcpError as exc:
        raise CopperWriteError(str(exc)) from exc
    newline = "\r\n" if "\r\n" in board_text else "\n"
    head = board_text[:close_index].rstrip("\t ")
    if not head.endswith(("\n", "\r")):
        head += newline
    added = "".join(f"\t{line}{newline}" for line in lines)
    return head + added + board_text[close_index:], edit


@dataclass(frozen=True, slots=True)
class _CliEvidence:
    violation_count: int
    violation_types: dict[str, int]


def _verify_candidate(text: str, uuids: Sequence[str], run_cli: RunCli) -> _CliEvidence:
    with tempfile.TemporaryDirectory(prefix="kicad-mcp-copper-") as scratch:
        candidate = Path(scratch) / "candidate.kicad_pcb"
        report = Path(scratch) / "drc.json"
        candidate.write_text(text, encoding="utf-8", newline="")
        try:
            code, stdout, stderr = run_cli(
                "pcb", "drc", "--format", "json", "--output", str(report), str(candidate)
            )
        except OSError as exc:
            raise CopperVerificationError(f"kicad-cli could not run: {exc}") from exc
        if code != 0 or not report.is_file():
            raise CopperVerificationError(
                f"kicad-cli rejected the candidate board: {(stderr or stdout).strip()[:300]}"
            )
        try:
            raw = json.loads(report.read_text(encoding="utf-8")).get("violations", [])
        except (OSError, ValueError) as exc:
            raise CopperVerificationError("kicad-cli produced an unreadable DRC report.") from exc
        types = Counter(str(v.get("type", "unknown")) for v in raw if isinstance(v, dict))
        roundtrip = Path(scratch) / "roundtrip.kicad_pcb"
        shutil.copyfile(candidate, roundtrip)
        try:
            code, stdout, stderr = run_cli("pcb", "upgrade", "--force", str(roundtrip))
        except OSError as exc:
            raise CopperVerificationError(f"kicad-cli could not run: {exc}") from exc
        if code != 0:
            raise CopperVerificationError(
                f"kicad-cli round-trip failed: {(stderr or stdout).strip()[:300]}"
            )
        saved = roundtrip.read_text(encoding="utf-8")
        missing = [item for item in uuids if f'"{item}"' not in saved]
        if missing:
            raise CopperVerificationError(
                f"KiCad did not keep {len(missing)} of {len(uuids)} new item(s) on re-save."
            )
        return _CliEvidence(sum(types.values()), dict(types))


def apply_copper_to_file(
    path: Path,
    tracks: Sequence[TrackSpec],
    vias: Sequence[ViaSpec],
    *,
    allowed_root: Path,
    run_cli: RunCli,
) -> CopperWriteResult:
    """Verify then atomically publish new copper; back up the original first.

    Re-applying identical items is a verified no-op: nothing is rewritten and no backup is made.
    """
    evidence: list[_CliEvidence] = []
    edits: list[CopperEdit] = []

    def transform(text: str) -> tuple[str, CopperEdit]:
        new_text, edit = render_board_with_copper(text, tracks, vias)
        edits.append(edit)
        if new_text == text:
            raise NothingToPublishError(edit, "", path)
        return new_text, edit

    def verify(candidate: str) -> None:
        evidence.append(_verify_candidate(candidate, edits[-1].uuids, run_cli))

    try:
        published = publish_board_edit(
            path,
            allowed_root=allowed_root,
            error=CopperWriteError,
            staging_prefix=".kicad-mcp-copper-",
            transform=transform,
            verify=verify,
        )
    except NothingToPublishError as skipped:
        return CopperWriteResult(
            path=skipped.path,
            backup_path=None,
            board_version=skipped.board_version,
            tracks_added=0,
            vias_added=0,
            skipped=edits[-1].skipped,
            violation_count=0,
        )
    proof = evidence[0]
    edit = published.payload
    return CopperWriteResult(
        path=published.path,
        backup_path=published.backup_path,
        board_version=published.board_version,
        tracks_added=edit.tracks_added,
        vias_added=edit.vias_added,
        skipped=edit.skipped,
        violation_count=proof.violation_count,
        violation_types=proof.violation_types,
        verified=True,
    )
