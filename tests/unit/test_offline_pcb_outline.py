"""File-backed board outline writer: pure rendering, safety gates, and real kicad-cli parsing."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import pytest
from sexpdata import loads  # type: ignore[import-untyped]

from kicad_mcp.config import get_config
from kicad_mcp.errors import KiCadMcpError, UnsafePathError
from kicad_mcp.pcb.offline_outline import (
    OUTLINE_WRITE_VERSIONS,
    OutlineExistsError,
    OutlineSpec,
    OutlineVerificationError,
    OutlineWriteError,
    UnsupportedBoardVersionError,
    apply_outline_to_file,
    render_board_with_outline,
)
from kicad_mcp.tools.export_support import _run_cli

FIXTURE = (
    Path(__file__).parents[1] / "fixtures/kicad-10-0-7-drill-marks/npth-stored-full-drill.kicad_pcb"
)
VERSION = next(iter(OUTLINE_WRITE_VERSIONS))
HEAD = (
    f'(kicad_pcb\n\t(version {VERSION})\n\t(generator "pcbnew")\n'
    '\t(layers\n\t\t(25 "Edge.Cuts" user)\n\t)\n'
)


def board(body: str = "", *, newline: str = "\n") -> str:
    return (HEAD + body + ")\n").replace("\n", newline)


def edge_items(text: str) -> list[list[object]]:
    root = loads(text)
    return [
        item
        for item in root[1:]
        if isinstance(item, list)
        and str(item[0]).startswith("gr_")
        and any(
            isinstance(c, list) and str(c[0]) == "layer" and c[1] == "Edge.Cuts" for c in item[1:]
        )
    ]


def ok_cli(*args: str) -> tuple[int, str, str]:
    out = Path(args[args.index("--output") + 1])
    out.write_text(json.dumps({"violations": []}), encoding="utf-8")
    return 0, "", ""


SPEC = OutlineSpec(x_mm=100, y_mm=50, width_mm=50, height_mm=30)


def test_version_gate_refuses_unknown_and_non_board_text() -> None:
    old = board().replace(f"(version {VERSION})", "(version 20240101)")
    with pytest.raises(UnsupportedBoardVersionError):
        render_board_with_outline(old, SPEC)
    with pytest.raises(OutlineWriteError):
        render_board_with_outline("(kicad_sch (version 1))", SPEC)
    with pytest.raises(OutlineWriteError):
        render_board_with_outline(HEAD, SPEC)  # truncated: no closing paren


def test_rectangle_is_inserted_and_everything_else_is_preserved() -> None:
    original = board('\t(gr_text "x" (at 1 1) (layer "F.SilkS"))\n')
    new, removed = render_board_with_outline(original, SPEC)
    assert removed == 0
    items = edge_items(new)
    assert [str(i[0]) for i in items] == ["gr_rect"]
    assert new.startswith(original.rstrip()[:-1].rstrip("\n"))
    assert new.rstrip().endswith(")")
    start = next(c for c in items[0][1:] if isinstance(c, list) and str(c[0]) == "start")
    end = next(c for c in items[0][1:] if isinstance(c, list) and str(c[0]) == "end")
    assert (start[1:], end[1:]) == ([100, 50], [150, 80])


def test_existing_outline_needs_replace_and_only_top_level_edge_cuts_are_removed() -> None:
    body = (
        '\t(gr_rect (start 0 0) (end 10 10) (fill no) (layer "Edge.Cuts") (uuid "a"))\n'
        '\t(gr_line (start 0 0) (end 5 5) (layer "F.SilkS"))\n'
        '\t(gr_text "Edge.Cuts ) (tricky" (at 1 1) (layer "F.SilkS"))\n'
        '\t(footprint "X" (fp_line (start 0 0) (end 1 1) (layer "Edge.Cuts")))\n'
    )
    original = board(body)
    with pytest.raises(OutlineExistsError):
        render_board_with_outline(original, SPEC)
    new, removed = render_board_with_outline(original, SPEC, replace=True)
    assert removed == 1
    assert "(end 10 10)" not in new
    assert '(gr_line (start 0 0) (end 5 5) (layer "F.SilkS"))' in new
    assert "Edge.Cuts ) (tricky" in new
    assert '(fp_line (start 0 0) (end 1 1) (layer "Edge.Cuts"))' in new
    assert len(edge_items(new)) == 1


def test_crlf_line_endings_are_preserved() -> None:
    new, _ = render_board_with_outline(board(newline="\r\n"), SPEC)
    assert "\r\n" in new and "\n" not in new.replace("\r\n", "")


def test_rounded_rectangle_forms_a_closed_loop() -> None:
    new, _ = render_board_with_outline(board(), OutlineSpec(0, 0, 40, 20, corner_radius_mm=3))
    items = edge_items(new)
    assert sorted(str(i[0]) for i in items) == ["gr_arc"] * 4 + ["gr_line"] * 4
    ends: dict[tuple[float, float], int] = {}
    for item in items:
        for key in ("start", "end"):
            pt = next(c for c in item[1:] if isinstance(c, list) and str(c[0]) == key)
            ends[(float(pt[1]), float(pt[2]))] = ends.get((float(pt[1]), float(pt[2])), 0) + 1
    assert len(ends) == 8 and set(ends.values()) == {2}
    for item in (i for i in items if str(i[0]) == "gr_arc"):
        pts = {
            k: next(c for c in item[1:] if isinstance(c, list) and str(c[0]) == k)[1:]
            for k in ("start", "mid", "end")
        }
        mid_to_corner = [
            math.hypot(pts["mid"][0] - x, pts["mid"][1] - y) for x in (3, 37) for y in (3, 17)
        ]
        assert min(mid_to_corner) == pytest.approx(3, abs=1e-5)


@pytest.mark.parametrize(
    "spec",
    [
        OutlineSpec(0, 0, 0, 10),
        OutlineSpec(0, 0, -5, 10),
        OutlineSpec(0, 0, float("nan"), 10),
        OutlineSpec(float("inf"), 0, 10, 10),
        OutlineSpec(0, 0, 10, 10, corner_radius_mm=-1),
        OutlineSpec(0, 0, 10, 10, corner_radius_mm=5),
        OutlineSpec(0, 0, 10_000, 10),
    ],
)
def test_invalid_geometry_is_rejected(spec: OutlineSpec) -> None:
    with pytest.raises(OutlineWriteError):
        render_board_with_outline(board(), spec)


def make_file(tmp_path: Path, text: str | None = None) -> Path:
    path = tmp_path / "board.kicad_pcb"
    path.write_text(text or board(), encoding="utf-8", newline="")
    return path


def test_apply_writes_backup_and_replaces_atomically(tmp_path: Path) -> None:
    path = make_file(tmp_path)
    original = path.read_bytes()
    result = apply_outline_to_file(path, SPEC, allowed_root=tmp_path, run_cli=ok_cli)
    assert result.verified and result.items_written == 1 and result.items_removed == 0
    assert len(edge_items(path.read_text(encoding="utf-8"))) == 1
    assert result.backup_path.read_bytes() == original
    assert result.backup_path.parent == tmp_path / ".kicad-mcp-backups"
    assert not list(tmp_path.glob(".kicad-mcp-outline-*"))


def test_failed_verification_leaves_file_and_directory_untouched(tmp_path: Path) -> None:
    path = make_file(tmp_path)
    before = path.read_bytes()

    def bad_cli(*args: str) -> tuple[int, str, str]:
        return 1, "", "parse error"

    with pytest.raises(OutlineVerificationError):
        apply_outline_to_file(path, SPEC, allowed_root=tmp_path, run_cli=bad_cli)

    def invalid_outline_cli(*args: str) -> tuple[int, str, str]:
        out = Path(args[args.index("--output") + 1])
        out.write_text(json.dumps({"violations": [{"type": "invalid_outline"}]}), encoding="utf-8")
        return 0, "", ""

    with pytest.raises(OutlineVerificationError):
        apply_outline_to_file(path, SPEC, allowed_root=tmp_path, run_cli=invalid_outline_cli)
    assert path.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["board.kicad_pcb"]


def test_concurrent_edit_is_not_overwritten(tmp_path: Path) -> None:
    path = make_file(tmp_path)

    def racing_cli(*args: str) -> tuple[int, str, str]:
        path.write_text(
            board('\t(gr_text "user edit" (at 1 1) (layer "F.SilkS"))\n'), encoding="utf-8"
        )
        return ok_cli(*args)

    with pytest.raises(OutlineWriteError, match="changed"):
        apply_outline_to_file(path, SPEC, allowed_root=tmp_path, run_cli=racing_cli)
    assert "user edit" in path.read_text(encoding="utf-8")
    assert not edge_items(path.read_text(encoding="utf-8"))


def test_path_and_extension_safety(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    outside = make_file(tmp_path)
    with pytest.raises(UnsafePathError):
        apply_outline_to_file(outside, SPEC, allowed_root=root, run_cli=ok_cli)
    wrong = root / "board.txt"
    wrong.write_text(board(), encoding="utf-8")
    with pytest.raises(OutlineWriteError):
        apply_outline_to_file(wrong, SPEC, allowed_root=root, run_cli=ok_cli)
    with pytest.raises(OutlineWriteError):
        apply_outline_to_file(root / "missing.kicad_pcb", SPEC, allowed_root=root, run_cli=ok_cli)


def test_errors_are_typed() -> None:
    assert issubclass(OutlineWriteError, KiCadMcpError)
    assert UnsupportedBoardVersionError.code != OutlineWriteError.code


def test_unterminated_string_is_reported_as_truncated() -> None:
    with pytest.raises(OutlineWriteError, match="truncated"):
        render_board_with_outline(HEAD + '\t(gr_text "never closed (at 1 1)\n', SPEC)


def test_position_out_of_range_is_rejected() -> None:
    with pytest.raises(OutlineWriteError, match="position"):
        render_board_with_outline(board(), OutlineSpec(6000, 0, 10, 10))


def test_text_before_the_board_root_is_rejected() -> None:
    with pytest.raises(OutlineWriteError, match="Not a KiCad board"):
        render_board_with_outline("junk " + board(), SPEC)


def test_escaped_quotes_and_backslashes_in_strings_do_not_confuse_the_scanner() -> None:
    body = (
        '\t(gr_text "a \\" ) quote" (at 1 1) (layer "F.SilkS"))\n'
        '\t(gr_text "back\\\\" (at 2 2) (layer "F.SilkS"))\n'
        '\t(gr_rect (start 0 0) (end 10 10) (fill no) (layer "Edge.Cuts") (uuid "a"))\n'
    )
    new, removed = render_board_with_outline(board(body), SPEC, replace=True)
    assert removed == 1
    assert 'a \\" ) quote' in new and 'back\\\\"' in new
    assert len(edge_items(new)) == 1


def test_outline_sharing_a_line_with_other_items_keeps_the_rest_of_the_line() -> None:
    body = (
        '\t(gr_text "x" (at 1 1) (layer "F.SilkS")) '
        '(gr_rect (start 0 0) (end 10 10) (fill no) (layer "Edge.Cuts"))\n'
    )
    new, removed = render_board_with_outline(board(body), SPEC, replace=True)
    assert removed == 1
    assert '(gr_text "x" (at 1 1) (layer "F.SilkS"))' in new
    assert "(end 10 10)" not in new


def test_replacing_with_crlf_removes_the_whole_old_line() -> None:
    body = '\t(gr_rect (start 0 0) (end 10 10) (fill no) (layer "Edge.Cuts"))\n'
    new, removed = render_board_with_outline(board(body, newline="\r\n"), SPEC, replace=True)
    assert removed == 1
    assert "\n" not in new.replace("\r\n", "")
    assert "\r\n\r\n" not in new  # no blank line left behind


def test_closing_paren_on_the_same_line_as_the_last_item_gets_a_newline() -> None:
    compact = f'(kicad_pcb (version {VERSION}) (generator "pcbnew"))\n'
    new, _ = render_board_with_outline(compact, SPEC)
    assert len(edge_items(new)) == 1
    assert "\n\t(gr_rect" in new


def test_kicad_cli_that_cannot_run_is_a_verification_error(tmp_path: Path) -> None:
    path = make_file(tmp_path)
    before = path.read_bytes()

    def missing_cli(*args: str) -> tuple[int, str, str]:
        raise FileNotFoundError("kicad-cli is not available")

    with pytest.raises(OutlineVerificationError, match="could not run"):
        apply_outline_to_file(path, SPEC, allowed_root=tmp_path, run_cli=missing_cli)
    assert path.read_bytes() == before


def test_unreadable_drc_report_is_a_verification_error(tmp_path: Path) -> None:
    path = make_file(tmp_path)

    def garbage_cli(*args: str) -> tuple[int, str, str]:
        Path(args[args.index("--output") + 1]).write_text("not json", encoding="utf-8")
        return 0, "", ""

    with pytest.raises(OutlineVerificationError, match="unreadable"):
        apply_outline_to_file(path, SPEC, allowed_root=tmp_path, run_cli=garbage_cli)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["board.kicad_pcb"]


def test_non_utf8_board_file_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "board.kicad_pcb"
    path.write_bytes(b"(kicad_pcb \xff\xfe)")
    with pytest.raises(OutlineWriteError, match="UTF-8"):
        apply_outline_to_file(path, SPEC, allowed_root=tmp_path, run_cli=ok_cli)


def test_publish_failure_removes_backup_and_staged_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.pcb import board_file_publish

    path = make_file(tmp_path)
    before = path.read_bytes()

    def broken_replace(*args: object, **kwargs: object) -> None:
        raise PermissionError("locked by another process")

    monkeypatch.setattr(board_file_publish, "replace_if_unchanged", broken_replace)
    with pytest.raises(OutlineWriteError, match="Could not publish"):
        apply_outline_to_file(path, SPEC, allowed_root=tmp_path, run_cli=ok_cli)
    assert path.read_bytes() == before
    assert not list(tmp_path.glob(".kicad-mcp-outline-*"))
    backups = tmp_path / ".kicad-mcp-backups"
    assert not backups.exists() or not list(backups.iterdir())


def _real_cli_available() -> bool:
    # The production runner (also used by the tool) resolves kicad-cli from the config.
    return get_config().kicad_cli.exists()


@pytest.mark.skipif(not _real_cli_available(), reason="kicad-cli not available")
@pytest.mark.parametrize("radius", [0.0, 2.5])
def test_real_kicad_cli_accepts_and_checks_the_outline(tmp_path: Path, radius: float) -> None:
    run_cli = _run_cli

    path = tmp_path / "board.kicad_pcb"
    shutil.copyfile(FIXTURE, path)
    spec = OutlineSpec(100, 50, 50, 30, corner_radius_mm=radius)
    result = apply_outline_to_file(path, spec, allowed_root=tmp_path, run_cli=run_cli)
    assert result.verified
    # Independent second opinion: KiCad re-reads the written file and finds a valid outline.
    report = tmp_path / "again.json"
    code, _, err = run_cli("pcb", "drc", "--format", "json", "--output", str(report), str(path))
    assert code == 0, err
    types = {
        v["type"] for v in json.loads(report.read_text(encoding="utf-8")).get("violations", [])
    }
    assert "invalid_outline" not in types
    # Replacing needs explicit intent and also verifies cleanly.
    with pytest.raises(OutlineExistsError):
        apply_outline_to_file(path, spec, allowed_root=tmp_path, run_cli=run_cli)
    again = apply_outline_to_file(path, spec, allowed_root=tmp_path, run_cli=run_cli, replace=True)
    assert again.items_removed == (1 if radius == 0 else 8)
