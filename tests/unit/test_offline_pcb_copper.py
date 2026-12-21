"""File-backed track and via writer: pure rendering, safety gates, and real kicad-cli parsing."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import pytest
from sexpdata import loads  # type: ignore[import-untyped]

from kicad_mcp.config import get_config
from kicad_mcp.errors import KiCadMcpError, UnsafePathError
from kicad_mcp.pcb.offline_copper import (
    COPPER_WRITE_VERSIONS,
    CopperVerificationError,
    CopperWriteError,
    TrackSpec,
    UnsupportedCopperVersionError,
    ViaSpec,
    apply_copper_to_file,
    render_board_with_copper,
)
from kicad_mcp.tools.export_support import _run_cli

VERSION = next(iter(COPPER_WRITE_VERSIONS))
HEAD = (
    f'(kicad_pcb\n\t(version {VERSION})\n\t(generator "pcbnew")\n'
    "\t(layers\n"
    '\t\t(0 "F.Cu" signal)\n\t\t(4 "In1.Cu" signal)\n\t\t(2 "B.Cu" signal)\n'
    '\t\t(25 "Edge.Cuts" user)\n\t)\n'
    '\t(footprint "R"\n\t\t(layer "F.Cu")\n\t\t(at 100 50)\n'
    '\t\t(pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net "GND"))\n'
    '\t\t(pad "2" smd rect (at 3 0) (size 1 1) (layers "F.Cu") (net "VCC"))\n\t)\n'
)


def board(body: str = "", *, newline: str = "\n") -> str:
    return (HEAD + body + ")\n").replace("\n", newline)


def copper_items(text: str, head: str) -> list[list[object]]:
    return [
        item
        for item in loads(text)[1:]
        if isinstance(item, list) and str(item[0]) == head and len(item) > 1
    ]


def field(item: list[object], name: str) -> list[object]:
    return next(c for c in item[1:] if isinstance(c, list) and str(c[0]) == name)


def ok_cli(*args: str) -> tuple[int, str, str]:
    if args[:2] == ("pcb", "drc"):
        out = Path(args[args.index("--output") + 1])
        out.write_text(
            json.dumps({"violations": [{"type": "clearance"}, {"type": "clearance"}]}),
            encoding="utf-8",
        )
    return 0, "", ""


TRACK = TrackSpec(start=(100.0, 50.0), end=(110.0, 50.0), layer="F.Cu", width_mm=0.25, net="GND")
VIA = ViaSpec(at=(110.0, 50.0), diameter_mm=0.8, drill_mm=0.4, net="GND")


def test_render_adds_a_native_looking_track_and_via_with_named_nets() -> None:
    text, edit = render_board_with_copper(board(), [TRACK], [VIA])
    segments = copper_items(text, "segment")
    vias = copper_items(text, "via")
    assert len(segments) == 1 and len(vias) == 1
    assert field(segments[0], "start")[1:] == [100.0, 50.0]
    assert field(segments[0], "end")[1:] == [110.0, 50.0]
    assert field(segments[0], "width")[1] == 0.25
    assert field(segments[0], "layer")[1] == "F.Cu"
    assert field(segments[0], "net")[1] == "GND"
    assert field(vias[0], "at")[1:] == [110.0, 50.0]
    assert field(vias[0], "size")[1] == 0.8
    assert field(vias[0], "drill")[1] == 0.4
    assert field(vias[0], "layers")[1:] == ["F.Cu", "B.Cu"]
    assert (edit.tracks_added, edit.vias_added, edit.skipped) == (1, 1, 0)
    assert len(edit.uuids) == 2


def test_render_keeps_every_other_byte_and_appends_before_the_root_close() -> None:
    original = board()
    text, _ = render_board_with_copper(original, [TRACK], [])
    assert text.startswith(original[:-2])
    assert text.endswith(")\n")


def test_render_preserves_crlf() -> None:
    text, _ = render_board_with_copper(board(newline="\r\n"), [TRACK], [VIA])
    assert "\n" not in text.replace("\r\n", "")
    assert len(copper_items(text, "segment")) == 1


def test_net_is_optional_and_then_omitted() -> None:
    text, _ = render_board_with_copper(
        board(), [TrackSpec(start=(0, 0), end=(1, 0), net="")], [ViaSpec(at=(1, 0), net="")]
    )
    assert all(
        "net" not in [str(c[0]) for c in s[1:] if isinstance(c, list)]
        for s in copper_items(text, "segment") + copper_items(text, "via")
    )


def test_unknown_net_is_refused_instead_of_invented() -> None:
    with pytest.raises(CopperWriteError, match="NOPE"):
        render_board_with_copper(board(), [TrackSpec(start=(0, 0), end=(1, 0), net="NOPE")], [])


def test_layer_aliases_and_copper_only_layers() -> None:
    text, _ = render_board_with_copper(
        board(), [TrackSpec(start=(0, 0), end=(1, 0), layer="In1_Cu")], []
    )
    assert field(copper_items(text, "segment")[0], "layer")[1] == "In1.Cu"
    for bad in ("Edge.Cuts", "F.SilkS", "Missing.Cu"):
        with pytest.raises(CopperWriteError, match="copper layer"):
            render_board_with_copper(board(), [TrackSpec(start=(0, 0), end=(1, 0), layer=bad)], [])


def test_through_via_needs_both_outer_layers() -> None:
    inner_only = '(kicad_pcb\n\t(version 20260206)\n\t(layers (0 "F.Cu" signal))\n)\n'
    with pytest.raises(CopperWriteError, match="B.Cu"):
        render_board_with_copper(inner_only, [], [ViaSpec(at=(0, 0))])


def test_unsupported_version_and_non_board_are_refused() -> None:
    with pytest.raises(UnsupportedCopperVersionError, match="20240108"):
        render_board_with_copper(board().replace(VERSION, "20240108"), [TRACK], [])
    with pytest.raises(UnsupportedCopperVersionError, match="unknown"):
        render_board_with_copper('(kicad_pcb\n\t(generator "x")\n)\n', [TRACK], [])
    with pytest.raises(CopperWriteError, match="Not a KiCad board"):
        render_board_with_copper("(kicad_sch (version 20260206))", [TRACK], [])
    assert issubclass(UnsupportedCopperVersionError, KiCadMcpError)


@pytest.mark.parametrize(
    "track",
    [
        TrackSpec(start=(0, 0), end=(0, 0)),
        TrackSpec(start=(0, 0), end=(1, 0), width_mm=0),
        TrackSpec(start=(0, 0), end=(1, 0), width_mm=-1),
        TrackSpec(start=(0, 0), end=(1, 0), width_mm=101),
        TrackSpec(start=(math.nan, 0), end=(1, 0)),
        TrackSpec(start=(0, 0), end=(math.inf, 0)),
        TrackSpec(start=(0, 0), end=(5001, 0)),
    ],
)
def test_invalid_track_geometry_is_rejected(track: TrackSpec) -> None:
    with pytest.raises(CopperWriteError):
        render_board_with_copper(board(), [track], [])


@pytest.mark.parametrize(
    "via",
    [
        ViaSpec(at=(0, 0), diameter_mm=0.4, drill_mm=0.4),
        ViaSpec(at=(0, 0), diameter_mm=0.4, drill_mm=0.5),
        ViaSpec(at=(0, 0), diameter_mm=0.8, drill_mm=0),
        ViaSpec(at=(0, 0), diameter_mm=21, drill_mm=0.4),
        ViaSpec(at=(math.nan, 0)),
        ViaSpec(at=(0, 5001)),
    ],
)
def test_invalid_via_geometry_is_rejected(via: ViaSpec) -> None:
    with pytest.raises(CopperWriteError):
        render_board_with_copper(board(), [], [via])


def test_empty_and_oversized_requests_are_rejected() -> None:
    with pytest.raises(CopperWriteError, match="at least one"):
        render_board_with_copper(board(), [], [])
    many = [TrackSpec(start=(0, i), end=(1, i)) for i in range(1001)]
    with pytest.raises(CopperWriteError, match="at most"):
        render_board_with_copper(board(), many, [])


def test_same_geometry_gets_the_same_uuid_and_is_skipped_on_reapply() -> None:
    first, edit = render_board_with_copper(board(), [TRACK], [VIA])
    again, repeat = render_board_with_copper(first, [TRACK], [VIA])
    assert again == first
    assert (repeat.tracks_added, repeat.vias_added, repeat.skipped) == (0, 0, 2)
    assert repeat.uuids == ()
    assert edit.uuids  # first application did add items


def test_duplicate_items_within_one_request_are_written_once() -> None:
    text, edit = render_board_with_copper(board(), [TRACK, TRACK], [VIA, VIA])
    assert len(copper_items(text, "segment")) == 1
    assert len(copper_items(text, "via")) == 1
    assert edit.skipped == 2


def test_truncated_board_is_rejected_and_one_line_board_gets_a_newline() -> None:
    with pytest.raises(CopperWriteError, match="truncated"):
        render_board_with_copper(board().rstrip().rstrip(")"), [TRACK], [])
    compact = f'(kicad_pcb (version {VERSION}) (layers (0 "F.Cu" signal) (2 "B.Cu" signal)))'
    text, _ = render_board_with_copper(compact, [TrackSpec(start=(0, 0), end=(1, 0))], [])
    assert len(copper_items(text, "segment")) == 1
    assert "\n\t(segment" in text


def make_file(tmp_path: Path, text: str | None = None) -> Path:
    path = tmp_path / "demo.kicad_pcb"
    path.write_text(text if text is not None else board(), encoding="utf-8", newline="")
    return path


def test_apply_publishes_backs_up_and_reports_evidence(tmp_path: Path) -> None:
    path = make_file(tmp_path)
    before = path.read_bytes()
    result = apply_copper_to_file(path, [TRACK], [VIA], allowed_root=tmp_path, run_cli=ok_cli)
    assert result.verified
    assert (result.tracks_added, result.vias_added, result.skipped) == (1, 1, 0)
    assert result.backup_path is not None and result.backup_path.read_bytes() == before
    assert result.board_version == VERSION
    assert result.violation_count == 2 and result.violation_types == {"clearance": 2}
    assert len(copper_items(path.read_text(encoding="utf-8"), "segment")) == 1


def test_reapply_is_a_no_op_without_backup_or_rewrite(tmp_path: Path) -> None:
    path = make_file(tmp_path)
    apply_copper_to_file(path, [TRACK], [], allowed_root=tmp_path, run_cli=ok_cli)
    after_first = path.read_bytes()
    backups = list((tmp_path / ".kicad-mcp-backups").iterdir())
    result = apply_copper_to_file(path, [TRACK], [], allowed_root=tmp_path, run_cli=ok_cli)
    assert (result.tracks_added, result.skipped, result.backup_path) == (0, 1, None)
    assert path.read_bytes() == after_first
    assert list((tmp_path / ".kicad-mcp-backups").iterdir()) == backups


def test_kicad_cli_rejection_leaves_the_board_untouched(tmp_path: Path) -> None:
    path = make_file(tmp_path)
    before = path.read_bytes()

    def rejecting(*args: str) -> tuple[int, str, str]:
        return 1, "", "syntax error"

    with pytest.raises(CopperVerificationError, match="syntax error"):
        apply_copper_to_file(path, [TRACK], [], allowed_root=tmp_path, run_cli=rejecting)
    assert path.read_bytes() == before
    assert not (tmp_path / ".kicad-mcp-backups").exists()


def test_missing_or_unreadable_drc_report_is_a_rejection(tmp_path: Path) -> None:
    path = make_file(tmp_path)

    def no_report(*args: str) -> tuple[int, str, str]:
        return 0, "", ""

    with pytest.raises(CopperVerificationError, match="rejected"):
        apply_copper_to_file(path, [TRACK], [], allowed_root=tmp_path, run_cli=no_report)

    def junk_report(*args: str) -> tuple[int, str, str]:
        Path(args[args.index("--output") + 1]).write_text("{not json", encoding="utf-8")
        return 0, "", ""

    with pytest.raises(CopperVerificationError, match="unreadable"):
        apply_copper_to_file(path, [TRACK], [], allowed_root=tmp_path, run_cli=junk_report)


def test_kicad_cli_that_cannot_run_is_a_rejection(tmp_path: Path) -> None:
    path = make_file(tmp_path)

    def missing(*args: str) -> tuple[int, str, str]:
        raise OSError("kicad-cli not found")

    with pytest.raises(CopperVerificationError, match="could not run"):
        apply_copper_to_file(path, [TRACK], [], allowed_root=tmp_path, run_cli=missing)


def test_round_trip_that_drops_an_item_is_a_rejection(tmp_path: Path) -> None:
    path = make_file(tmp_path)
    before = path.read_bytes()

    def dropping(*args: str) -> tuple[int, str, str]:
        if args[:2] == ("pcb", "upgrade"):
            target = Path(args[-1])
            target.write_text(
                "\n".join(
                    line
                    for line in target.read_text(encoding="utf-8").splitlines()
                    if "(segment" not in line
                ),
                encoding="utf-8",
            )
            return 0, "", ""
        return ok_cli(*args)

    with pytest.raises(CopperVerificationError, match="did not keep"):
        apply_copper_to_file(path, [TRACK], [], allowed_root=tmp_path, run_cli=dropping)
    assert path.read_bytes() == before


def test_round_trip_that_cannot_run_is_a_rejection(tmp_path: Path) -> None:
    path = make_file(tmp_path)

    def upgrade_missing(*args: str) -> tuple[int, str, str]:
        if args[:2] == ("pcb", "upgrade"):
            raise OSError("kicad-cli vanished")
        return ok_cli(*args)

    with pytest.raises(CopperVerificationError, match="could not run"):
        apply_copper_to_file(path, [TRACK], [], allowed_root=tmp_path, run_cli=upgrade_missing)


def test_failed_round_trip_command_is_a_rejection(tmp_path: Path) -> None:
    path = make_file(tmp_path)

    def failing_upgrade(*args: str) -> tuple[int, str, str]:
        if args[:2] == ("pcb", "upgrade"):
            return 3, "", "cannot load"
        return ok_cli(*args)

    with pytest.raises(CopperVerificationError, match="round-trip"):
        apply_copper_to_file(path, [TRACK], [], allowed_root=tmp_path, run_cli=failing_upgrade)


def test_path_and_file_safety_gates(tmp_path: Path) -> None:
    outside = tmp_path.parent / "elsewhere.kicad_pcb"
    outside.write_text(board(), encoding="utf-8")
    with pytest.raises(UnsafePathError):
        apply_copper_to_file(outside, [TRACK], [], allowed_root=tmp_path, run_cli=ok_cli)
    wrong = tmp_path / "demo.txt"
    wrong.write_text(board(), encoding="utf-8")
    with pytest.raises(CopperWriteError, match=r"\.kicad_pcb"):
        apply_copper_to_file(wrong, [TRACK], [], allowed_root=tmp_path, run_cli=ok_cli)
    with pytest.raises(CopperWriteError, match="regular file"):
        apply_copper_to_file(
            tmp_path / "missing.kicad_pcb", [TRACK], [], allowed_root=tmp_path, run_cli=ok_cli
        )
    binary = tmp_path / "bin.kicad_pcb"
    binary.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(CopperWriteError, match="UTF-8"):
        apply_copper_to_file(binary, [TRACK], [], allowed_root=tmp_path, run_cli=ok_cli)


def _real_cli_available() -> bool:
    return get_config().kicad_cli.exists()


@pytest.mark.skipif(not _real_cli_available(), reason="kicad-cli is not installed")
def test_real_kicad_cli_parses_and_keeps_the_written_copper(tmp_path: Path) -> None:
    """A KiCad 10 board saved by KiCad itself accepts the writer's tracks and vias."""
    native = tmp_path / "native.kicad_pcb"
    native.write_text(
        '(kicad_pcb (version 20240108) (generator "pcbnew") (generator_version "8.0")\n'
        '  (general (thickness 1.6) (legacy_teardrops no)) (paper "A4")\n'
        '  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))\n'
        '  (setup (pad_to_mask_clearance 0)) (net 0 "") (net 1 "GND")\n'
        '  (segment (start 90 50) (end 95 50) (width 0.25) (layer "F.Cu") (net 1)\n'
        '    (uuid "11111111-1111-4111-8111-111111111111")))\n',
        encoding="utf-8",
    )
    code, _, err = _run_cli("pcb", "upgrade", "--force", str(native))
    assert code == 0, err
    assert f"(version {VERSION})" in native.read_text(encoding="utf-8")

    result = apply_copper_to_file(
        native,
        [TrackSpec(start=(95, 50), end=(105, 50), layer="F.Cu", width_mm=0.3, net="GND")],
        [ViaSpec(at=(105, 50), diameter_mm=0.8, drill_mm=0.4, net="GND")],
        allowed_root=tmp_path,
        run_cli=_run_cli,
    )
    assert (result.tracks_added, result.vias_added) == (1, 1)
    saved = native.read_text(encoding="utf-8")
    assert len(copper_items(saved, "segment")) == 2
    assert len(copper_items(saved, "via")) == 1

    # KiCad itself re-reads and re-saves the result with both new items intact.
    resaved = tmp_path / "resaved.kicad_pcb"
    shutil.copyfile(native, resaved)
    code, _, err = _run_cli("pcb", "upgrade", "--force", str(resaved))
    assert code == 0, err
    final = resaved.read_text(encoding="utf-8")
    assert len(copper_items(final, "segment")) == 2
    assert len(copper_items(final, "via")) == 1
