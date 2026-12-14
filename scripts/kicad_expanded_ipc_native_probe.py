"""Explicit opt-in native acceptance probe for expanded KiCad IPC.

Use the locked SDK environment and a local installed KiCad bin directory.
Only disposable repository fixture copies, private settings and an owned editor
are used. A semantic mismatch is a failed qualification, not a skipped test.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.metadata
import json
import os
import shutil
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from kipy.board import Board
    from kipy.board_types import ReferencePoint, Table

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "tests/fixtures/kicad-10-0-7-drill-marks/npth-stored-full-drill.kicad_pcb"
)
FIXTURE_SHA256 = "efce7e87bda545a6a4e35c6fecebafca63c2a15c3f3fb7d31a56b261117a935c"
REPLACEMENT_FILE_NAME = "probe-b.txt"

REQUIRED_CHECKS = frozenset(
    {
        "empty_read",
        "rollback",
        "create_read",
        "reference_update",
        "table_update",
        "embedded_add",
        "embedded_replace",
        "save",
        "observed_roundtrip",
        "requested_roundtrip",
        "delete_clear",
        "persisted_delete_clear",
        "fixture_unchanged",
        "user_config_unchanged",
    }
)


def _qualified(report: dict[str, Any]) -> bool:
    checks = report.get("checks")
    return (
        "error" not in report
        and isinstance(checks, dict)
        and REQUIRED_CHECKS == checks.keys()
        and all(value is True for value in checks.values())
    )


def _sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _prepare(root: Path, bin_dir: Path, *, linux: bool = False) -> tuple[Path, dict[str, str], str]:
    if _sha(FIXTURE) != FIXTURE_SHA256:
        raise RuntimeError("Native fixture does not match the reviewed hash")
    profile = root / "config/10.0"
    profile.mkdir(parents=True)
    for name in ("tmp", "docs", "project"):
        (root / name).mkdir()
    (profile / "kicad_common.json").write_text(
        json.dumps(
            {
                "api": {"enable_server": True},
                "graphics": {"canvas_type": 2},
                "do_not_show_again": {
                    "update_check_prompt": True,
                    "data_collection_prompt": True,
                },
            }
        ),
        encoding="utf-8",
    )
    share = bin_dir.parent / "share/kicad"
    for name in ("sym-lib-table", "fp-lib-table"):
        shutil.copyfile(share / "template" / name, profile / name)
    (profile / "design-block-lib-table").write_text(
        "(design_block_lib_table (version 7))\n", encoding="utf-8"
    )
    board = root / "project/probe.kicad_pcb"
    shutil.copyfile(FIXTURE, board)
    board.with_suffix(".kicad_pro").write_text("{}\n", encoding="utf-8")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("KICAD_MCP_", "KICAD_API_"))
    }
    env.update(
        KICAD_CONFIG_HOME=str(root / "config"),
        KICAD_DOCUMENTS_HOME=str(root / "docs"),
        TEMP=str(root / "tmp"),
        TMP=str(root / "tmp"),
        KICAD10_TEMPLATE_DIR=str(share / "template"),
        KICAD10_SYMBOL_DIR=str(share / "symbols"),
        KICAD10_FOOTPRINT_DIR=str(share / "footprints"),
    )
    if linux:
        (root / "cache").mkdir()
        env.update(
            TMPDIR=str(root / "tmp"),
            XDG_CONFIG_HOME=str(root / "config"),
            XDG_CACHE_HOME=str(root / "cache"),
            KICAD_CACHE_HOME=str(root / "cache"),
            LIBGL_ALWAYS_SOFTWARE="1",
        )
    return board, env, "ipc://" + str(root / "tmp/kicad/api.sock")


@contextmanager
def _editor(
    executable: Path, board: Path, env: dict[str, str], endpoint: str
) -> Iterator[tuple[str, Board]]:
    import pytest
    from kipy import KiCad

    from tests.gui.test_kicad_gui_live_context import _launch_process, _stop_process

    # Reuse the owned editor lifecycle used by the native GUI recovery tests.
    # The caller's token cannot identify this newly created private instance.
    with pytest.MonkeyPatch.context() as isolated:
        isolated.delenv("KICAD_API_TOKEN", raising=False)
        managed = _launch_process("expanded-ipc", executable, board, board.parent / "logs", env=env)
        try:
            for _ in range(20):
                if managed.process.poll() is not None:
                    raise RuntimeError("Owned PCB Editor exited")
                try:
                    client = KiCad(socket_path=endpoint, timeout_ms=1000)
                    version = str(client.get_version())
                    live = client.get_board()
                except Exception:
                    time.sleep(0.5)
                    continue
                identity = live.get_project()
                if (
                    Path(identity.path).resolve() != board.parent.resolve()
                    or identity.name != board.stem
                    or live.name != board.name
                ):
                    raise RuntimeError("Private board identity mismatch")
                yield version, live
                return
            raise RuntimeError("Private PCB Editor IPC not ready")
        finally:
            _stop_process(managed)


def _items() -> tuple[ReferencePoint, Table]:
    from kipy.board_types import BoardLayer, ReferencePoint, Table, TableCell, TableStrokeMode
    from kipy.geometry import Vector2

    layer = BoardLayer.BL_Dwgs_User
    point = ReferencePoint()
    point.layer = layer
    point.position = Vector2.from_xy_mm(15, 15)
    point.size = 1_000_000
    table = Table()
    table.layer = layer
    table.column_count = 1
    table.column_widths = [10_000_000]
    table.row_heights = [5_000_000]
    table.external_border = TableStrokeMode.TSM_ENABLED
    table.header_separator = TableStrokeMode.TSM_DISABLED
    table.row_separators = TableStrokeMode.TSM_DISABLED
    table.column_separators = TableStrokeMode.TSM_DISABLED
    cell = TableCell()
    cell.column_span = cell.row_span = 1
    cell.text.layer = layer
    cell.text.top_left = Vector2.from_xy_mm(20, 20)
    cell.text.bottom_right = Vector2.from_xy_mm(30, 25)
    cell.text.value = "SDK090"
    cell.text.attributes.size = Vector2.from_xy_mm(1, 1)
    cell.text.attributes.stroke_width = 150_000
    cell.text.attributes.line_spacing = 1
    table.cells = [cell]
    return point, table


def _point_state(item: ReferencePoint) -> dict[str, Any]:
    return {
        "id": item.id.value,
        "position_nm": [item.position.x, item.position.y],
        "size_nm": item.size,
    }


def _table_state(item: Table) -> dict[str, Any]:
    return {
        "id": item.id.value,
        "text": item.cells[0].text.value,
        "columns": item.column_count,
        "widths_nm": item.column_widths,
        "heights_nm": item.row_heights,
    }


def _read_pair(live: Board) -> tuple[ReferencePoint, Table]:
    points, tables = live.get_reference_points(), live.get_tables()
    if len(points) != 1 or len(tables) != 1:
        raise RuntimeError("Expected one reference point and one table")
    return points[0], tables[0]


def _file_matches(live: Board, name: str, payload: bytes) -> bool:
    import zstandard

    files = live.get_embedded_files().files
    return (
        len(files) == 1
        and files[0].name == name
        and zstandard.decompress(
            base64.b64decode(files[0].data, validate=True), max_output_size=1024
        )
        == payload
    )


def _create_pair(
    live: Board, board: Path, initial: str | None, checks: dict[str, bool]
) -> tuple[ReferencePoint, Table]:
    from kipy.geometry import Vector2

    tx = live.begin_commit()
    try:
        created = live.create_items(list(_items()))
        if len(created) != 2:
            raise RuntimeError("Rollback probe did not create both items")
    finally:
        live.drop_commit(tx)
    checks["rollback"] = (
        not live.get_reference_points() and not live.get_tables() and _sha(board) == initial
    )
    if not checks["rollback"]:
        raise RuntimeError("Rollback did not restore fixture")
    tx = live.begin_commit()
    try:
        if len(live.create_items(list(_items()))) != 2:
            raise RuntimeError("Create did not return both items")
    except Exception:
        live.drop_commit(tx)
        raise
    live.push_commit(tx, "Private expanded IPC probe")
    point, table = _read_pair(live)
    checks["create_read"] = (
        point.position == Vector2.from_xy_mm(15, 15)
        and point.size == 1_000_000
        and table.cells[0].text.value == "SDK090"
    )
    if not checks["create_read"]:
        raise RuntimeError("Created object semantics differ")
    return point, table


def _update_matches(
    requested: dict[str, Any], returned: dict[str, Any], observed: dict[str, Any]
) -> bool:
    """Require independent returned and live snapshots to match the requested state."""
    return requested == returned and requested == observed


def _update_pair(live: Board, point: ReferencePoint, table: Table, report: dict[str, Any]) -> None:
    from kipy.geometry import Vector2

    checks = report["checks"]
    report["reference_before"] = _point_state(point)
    point.position = Vector2.from_xy_mm(16, 16)
    report["reference_requested"] = _point_state(point)
    returned = live.update_items(point)
    if len(returned) != 1:
        raise RuntimeError("Reference point update did not return one item")
    report["reference_returned"] = _point_state(returned[0])
    report["reference_observed"] = _point_state(_read_pair(live)[0])
    checks["reference_update"] = _update_matches(
        report["reference_requested"], report["reference_returned"], report["reference_observed"]
    )
    report["table_before"] = _table_state(table)
    table.cells[0].text.value = "SDK090 updated"
    report["table_requested"] = _table_state(table)
    returned = live.update_items(table)
    if len(returned) != 1:
        raise RuntimeError("Table update did not return one item")
    report["table_returned"] = _table_state(returned[0])
    report["table_observed"] = _table_state(_read_pair(live)[1])
    checks["table_update"] = _update_matches(
        report["table_requested"], report["table_returned"], report["table_observed"]
    )


def _embed_and_save(
    live: Board, board: Path, initial: str | None, payload: bytes, report: dict[str, Any]
) -> None:
    from kipy.common_types import EmbeddedFile

    checks = report["checks"]
    first = b"synthetic embedded file A"
    live.add_embedded_files(EmbeddedFile.from_bytes(first, "probe-a.txt"))
    checks["embedded_add"] = _file_matches(live, "probe-a.txt", first)
    live.set_embedded_files(EmbeddedFile.from_bytes(payload, REPLACEMENT_FILE_NAME))
    checks["embedded_replace"] = _file_matches(live, REPLACEMENT_FILE_NAME, payload)
    live.save()
    saved = _sha(board)
    checks["save"] = saved is not None and saved != initial
    report["saved_sha256"] = saved


def _verify_reopen(
    editor: Path,
    board: Path,
    env: dict[str, str],
    endpoint: str,
    payload: bytes,
    report: dict[str, Any],
) -> None:
    checks = report["checks"]
    saved = report["saved_sha256"]
    with _editor(editor, board, env, endpoint) as (version, live):
        if version != report["native_version"]:
            raise RuntimeError("Editor version changed on reopen")
        point, table = _read_pair(live)
        report["reference_reopened"] = _point_state(point)
        report["table_reopened"] = _table_state(table)
        checks["observed_roundtrip"] = (
            report["reference_reopened"] == report["reference_observed"]
            and report["table_reopened"] == report["table_observed"]
            and _file_matches(live, REPLACEMENT_FILE_NAME, payload)
            and _sha(board) == saved
        )
        checks["requested_roundtrip"] = (
            report["reference_reopened"] == report["reference_requested"]
            and report["table_reopened"] == report["table_requested"]
        )
        live.remove_items([point, table])
        live.set_embedded_files([])
        checks["delete_clear"] = (
            not live.get_tables()
            and not live.get_reference_points()
            and not live.get_embedded_files().files
        )
        live.save()
        deleted_sha = _sha(board)
        report["deleted_sha256"] = deleted_sha
    with _editor(editor, board, env, endpoint) as (version, live):
        if version != report["native_version"]:
            raise RuntimeError("Editor version changed on deletion reopen")
        checks["persisted_delete_clear"] = (
            deleted_sha is not None
            and deleted_sha != saved
            and _sha(board) == deleted_sha
            and not live.get_tables()
            and not live.get_reference_points()
            and not live.get_embedded_files().files
        )


def _exercise(
    editor: Path, board: Path, env: dict[str, str], endpoint: str, report: dict[str, Any]
) -> None:
    from kipy.board_types import BoardLayer

    checks = report["checks"]
    initial = _sha(board)
    payload = b"synthetic embedded file B"
    with _editor(editor, board, env, endpoint) as (version, live):
        report["native_version"] = version
        if not version.startswith("10."):
            raise RuntimeError("Expected KiCad 10 native editor")
        if BoardLayer.BL_Dwgs_User not in live.get_enabled_layers():
            raise RuntimeError("Fixture drawing layer not enabled")
        if live.get_reference_points() or live.get_tables() or live.get_embedded_files().files:
            raise RuntimeError("Expected empty expanded object collections")
        checks["empty_read"] = True
        point, table = _create_pair(live, board, initial, checks)
        _update_pair(live, point, table, report)
        _embed_and_save(live, board, initial, payload, report)
    _verify_reopen(editor, board, env, endpoint, payload, report)


def _installed_editor(
    parser: argparse.ArgumentParser, raw: Path, *, linux: bool
) -> tuple[Path, Path]:
    """Require a local non-redirected editor from the explicitly selected installation."""
    if not raw.is_absolute() or raw.drive.startswith("\\\\"):
        parser.error("Select a local absolute KiCad bin directory")
    bin_dir = raw.resolve(strict=True)
    editor = bin_dir / ("pcbnew" if linux else "pcbnew.exe")
    if (
        bin_dir.drive.startswith("\\\\")
        or not editor.is_file()
        or editor.resolve(strict=True) != editor
    ):
        parser.error("Select the installed local PCB Editor")
    return bin_dir, editor


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-dir", type=Path, required=True)
    parser.add_argument(
        "--linux-isolated",
        action="store_true",
        help="Opt in on Linux inside a disposable isolated Xvfb session (caller responsibility)",
    )
    args = parser.parse_args()
    linux = sys.platform == "linux"
    if sys.platform != "win32" and not linux:
        parser.error("Use a Windows desktop or an isolated Linux Xvfb session")
    if linux and (not args.linux_isolated or not os.environ.get("DISPLAY")):
        parser.error("Linux requires --linux-isolated and a private Xvfb display")
    if not linux and args.linux_isolated:
        parser.error("--linux-isolated is only valid on Linux")
    bin_dir, editor = _installed_editor(parser, args.bin_dir, linux=linux)
    binding = importlib.metadata.version("kicad-python")
    if binding not in ({"0.9.3"} if linux else {"0.9.0", "0.9.3"}):
        parser.error("Use a reviewed kicad-python 0.9.0/0.9.3 environment (Linux 0.9.3)")
    config_root = (
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        if linux
        else Path(os.environ["APPDATA"])
    )
    config = config_root / "kicad/10.0/kicad_common.json"
    before = _sha(config)
    report: dict[str, Any] = {
        "schema": "expanded-ipc-native-probe.v2",
        "binding": binding,
        "platform": sys.platform,
        "scope": "private native fixture; not MCP support",
        "fixture_sha256": FIXTURE_SHA256,
        "checks": {},
    }
    try:
        with tempfile.TemporaryDirectory(prefix="kicad-expanded-ipc-") as scratch:
            board, env, endpoint = _prepare(Path(scratch), bin_dir, linux=linux)
            _exercise(editor, board, env, endpoint, report)
    except Exception as exc:
        report["error"] = type(exc).__name__
    report["checks"]["fixture_unchanged"] = _sha(FIXTURE) == FIXTURE_SHA256
    report["checks"]["user_config_unchanged"] = _sha(config) == before
    passed = _qualified(report)
    report["status"] = "pass" if passed else "blocked"
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
