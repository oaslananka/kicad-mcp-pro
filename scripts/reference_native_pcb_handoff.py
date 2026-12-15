"""Experimental initial handoff inside the disposable private native launcher.

Only fully assigned, fully mapped stock footprint pad graphs are accepted. No project
copy, caller-selected CLI, live-editor reload or benchmark approval is provided.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import stat
import subprocess  # nosec B404
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from defusedxml import ElementTree
from mcp.types import CallToolResult

from kicad_mcp.evals.reference_agent_runner import reference_project_manifest_digest
from scripts import qualify_reference_native_gui as launcher
from scripts.reference_native_pcb_write import NativeWriteError

_PROJECT = Path("/work/project")
_SCH_SUFFIX = ".kicad_sch"
_PRO_SUFFIX = ".kicad_pro"
_PCB_SUFFIX = ".kicad_pcb"
_DRU_SUFFIX = ".kicad_dru"
_PROJECT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\.kicad_(?:sch|pcb|pro|dru)")
_MAX_PROJECT_BYTES = 64 * 1024 * 1024
_MAX_PROJECT_FILES = 64


@dataclass(frozen=True, slots=True)
class PinnedProject:
    board_name: str
    files: tuple[tuple[str, bytes], ...]

    @property
    def manifest(self) -> tuple[tuple[str, str], ...]:
        return tuple((name, hashlib.sha256(data).hexdigest()) for name, data in self.files)

    @property
    def digest(self) -> str:
        return reference_project_manifest_digest(self.manifest)


def _read_project_file(directory_fd: int, name: str, limit: int) -> bytes:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_nlink != 1
            or before.st_uid != os.getuid()
            or not 0 < before.st_size <= limit
        ):
            raise NativeWriteError("unreviewed project file identity or size")
        data = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
        if (
            len(data) != before.st_size
            or before.st_mtime_ns != after.st_mtime_ns
            or before.st_ctime_ns != after.st_ctime_ns
            or after.st_nlink != 1
        ):
            raise NativeWriteError("project file changed during snapshot")
        return data


def read_project_snapshot(root: Path) -> PinnedProject:
    """Read a private flat fixture with one root board and optional matching rules."""
    if root.resolve(strict=True) != root or not root.is_absolute():
        raise NativeWriteError("project directory is redirected")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise NativeWriteError("project directory must be owner-private")
        names = sorted(os.listdir(fd))
        if not 3 <= len(names) <= _MAX_PROJECT_FILES or any(
            not _PROJECT_NAME.fullmatch(name) for name in names
        ):
            raise NativeWriteError("unreviewed project file inventory")
        boards = [name for name in names if name.endswith(_PCB_SUFFIX)]
        projects = [name for name in names if name.endswith(_PRO_SUFFIX)]
        rules = [name for name in names if name.endswith(_DRU_SUFFIX)]
        if (
            len(boards) != 1
            or projects != [Path(boards[0]).with_suffix(_PRO_SUFFIX).name]
            or Path(boards[0]).with_suffix(_SCH_SUFFIX).name not in names
            or (rules and rules != [Path(boards[0]).with_suffix(_DRU_SUFFIX).name])
        ):
            raise NativeWriteError(
                "project requires one matching root board, schematic and project"
            )
        files: list[tuple[str, bytes]] = []
        remaining = _MAX_PROJECT_BYTES
        for name in names:
            data = _read_project_file(fd, name, remaining)
            remaining -= len(data)
            files.append((name, data))
        if sorted(os.listdir(fd)) != names:
            raise NativeWriteError("project inventory changed during snapshot")
        return PinnedProject(boards[0], tuple(files))
    finally:
        os.close(fd)


def stage_pinned_project(source: Path, destination: Path, digest: str) -> PinnedProject:
    snapshot = read_project_snapshot(source)
    if snapshot.digest != digest:
        raise NativeWriteError("approved project digest mismatch")
    if any(destination.iterdir()):
        raise NativeWriteError("project staging directory is not empty")
    for name, data in snapshot.files:
        with (destination / name).open("xb") as stream:
            stream.write(data)
    if read_project_snapshot(destination) != snapshot:
        raise NativeWriteError("staged project digest mismatch")
    return snapshot


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate project settings key")
        result[key] = value
    return result


def _reject_json_constant(_value: str) -> None:
    raise ValueError("non-finite project settings number")


def _same_json(left: object, right: object) -> bool:
    # Preserve types and decimal precision; Python bool/int equality and binary
    # floating-point rounding must not hide an engineering settings change.
    if type(left) is not type(right):
        return False
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_same_json(v, right[k]) for k, v in left.items())
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            _same_json(a, b) for a, b in zip(left, right, strict=True)
        )
    return bool(left == right)


def _native_settings_match(original: bytes, saved: bytes, board_name: str) -> bool:
    """Accept only unchanged JSON or the observed KiCad 10 root-sheet initialization."""
    try:
        before = json.loads(
            original,
            object_pairs_hook=_unique_json_object,
            parse_float=Decimal,
            parse_constant=_reject_json_constant,
        )
        after = json.loads(
            saved,
            object_pairs_hook=_unique_json_object,
            parse_float=Decimal,
            parse_constant=_reject_json_constant,
        )
        if not isinstance(before, dict) or not isinstance(after, dict):
            return False
        if _same_json(before, after):
            return True
        schematic = before.get("schematic")
        if not isinstance(schematic, dict) or schematic.get("top_level_sheets") != []:
            return False
        root = Path(board_name).stem
        schematic["top_level_sheets"] = [
            {
                "filename": root + _SCH_SUFFIX,
                "name": root,
                "uuid": "00000000-0000-0000-0000-000000000000",
            }
        ]
        return _same_json(before, after)
    except (ValueError, ArithmeticError, RecursionError):
        return False


def verify_staged_sources(
    root: Path, snapshot: PinnedProject, *, allow_native_normalization: bool = False
) -> PinnedProject:
    """Verify design inputs, returning the exact bounded on-disk state."""
    if root.resolve(strict=True) != root:
        raise NativeWriteError("staged project redirected")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        actual = {
            name
            for name in os.listdir(fd)
            if Path(name).suffix in {_PCB_SUFFIX, _PRO_SUFFIX, _SCH_SUFFIX, _DRU_SUFFIX}
        }
        if actual != {name for name, _ in snapshot.files}:
            raise NativeWriteError("staged design inventory changed")
        files: list[tuple[str, bytes]] = []
        remaining = _MAX_PROJECT_BYTES
        for name, original in snapshot.files:
            data = _read_project_file(fd, name, remaining)
            remaining -= len(data)
            if (
                name != snapshot.board_name
                and data != original
                and not (
                    allow_native_normalization
                    and name.endswith(_PRO_SUFFIX)
                    and _native_settings_match(original, data, snapshot.board_name)
                )
            ):
                raise NativeWriteError("staged source changed")
            files.append((name, data))
        return PinnedProject(snapshot.board_name, tuple(files))
    finally:
        os.close(fd)


_NATIVE_READER = """
import json, pcbnew, sys
board = pcbnew.LoadBoard(sys.argv[1])
print(json.dumps({
    "tracks": len(list(board.GetTracks())),
    "zones": board.GetAreaCount(),
    "footprints": sorted([
        [fp.GetReference(), fp.GetFPID().GetUniStringLibId(), fp.GetValue(),
         sorted([[p.GetNumber(), p.GetNetname()] for p in fp.Pads()])]
        for fp in board.GetFootprints()
    ])
}))
"""


def _native_board_graph(board: Path) -> dict[str, Any]:
    result = subprocess.run(  # nosec B603
        ["/usr/bin/python3", "-I", "-c", _NATIVE_READER, str(board)],
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )
    value = json.loads(result.stdout.strip().splitlines()[-1])
    if not isinstance(value, dict) or set(value) != {"tracks", "zones", "footprints"}:
        raise NativeWriteError("native readback unavailable")
    return value


def _expected_graph(xml: Path) -> dict[str, Any]:
    """Read the independently exported XML, rejecting ambiguous or incomplete graphs."""
    document = ElementTree.parse(xml, forbid_dtd=True)
    components: dict[str, tuple[str, str]] = {}
    pads: dict[str, dict[str, str]] = {}
    for component in document.findall("./components/comp"):
        reference = component.get("ref")
        footprint = component.findtext("footprint")
        value = component.findtext("value")
        if not reference or reference in components or not footprint or not value:
            raise NativeWriteError("initial handoff requires unique assigned footprints")
        components[reference] = (footprint, value)
        pads[reference] = {}
    if not components:
        raise NativeWriteError("initial handoff requires schematic components")
    for net in document.findall("./nets/net"):
        name = net.get("name")
        if not name:
            raise NativeWriteError("initial handoff requires named nets")
        for node in net.findall("node"):
            reference, pin = node.get("ref"), node.get("pin")
            if reference not in pads or not pin or pin in pads[reference]:
                raise NativeWriteError("ambiguous or missing native pin membership")
            pads[reference][pin] = name
    if any(not pins for pins in pads.values()):
        raise NativeWriteError("initial handoff requires mapped component pads")
    return {
        "tracks": 0,
        "zones": 0,
        "footprints": [
            [ref, *components[ref], sorted([pin, net] for pin, net in pads[ref].items())]
            for ref in sorted(components)
        ],
    }


_STOCK_FOOTPRINT_ROOT = Path("/usr/share/kicad/footprints")
_STOCK_PAD_READER = """
import json, pcbnew, sys
result = {}
for identity, path in json.load(sys.stdin).items():
    from pathlib import Path
    source = Path(path)
    footprint = pcbnew.FootprintLoad(str(source.parent), source.stem)
    if footprint is None:
        raise ValueError("stock footprint unavailable")
    result[identity] = [pad.GetNumber() for pad in footprint.Pads()]
print(json.dumps(result))
"""


def _stock_footprint_path(identity: str) -> Path:
    parts = identity.split(":")
    if len(parts) != 2 or any(
        not part
        or part in {".", ".."}
        or len(part) > 255
        or "/" in part
        or "\\" in part
        or any(ord(char) < 32 or ord(char) == 127 for char in part)
        for part in parts
    ):
        raise NativeWriteError("unreviewed stock footprint identity")
    library, name = parts
    path = _STOCK_FOOTPRINT_ROOT / f"{library}.pretty" / f"{name}.kicad_mod"
    if path.resolve(strict=True) != path or not path.is_file():
        raise NativeWriteError("unreviewed stock footprint path")
    return path


def _stock_pad_numbers(identities: tuple[str, ...]) -> dict[str, list[str]]:
    """Read physical pad multiplicity from the independent native stock library."""
    try:
        paths = {identity: str(_stock_footprint_path(identity)) for identity in identities}
        result = subprocess.run(  # nosec B603
            ["/usr/bin/python3", "-I", "-c", _STOCK_PAD_READER],
            input=json.dumps(paths),
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
        numbers = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise NativeWriteError("native stock physical pad inventory unavailable") from exc
    if (
        not isinstance(numbers, dict)
        or set(numbers) != set(identities)
        or any(
            not isinstance(pads, list) or any(not isinstance(pad, str) for pad in pads)
            for pads in numbers.values()
        )
    ):
        raise NativeWriteError("native stock physical pad inventory invalid")
    return numbers


def _expected_physical_graph(xml: Path) -> dict[str, Any]:
    """Expand logical pin nets using independent, exact stock pad multiplicity."""
    graph = _expected_graph(xml)
    footprints = graph["footprints"]
    inventory = _stock_pad_numbers(tuple(sorted({entry[1] for entry in footprints})))
    for entry in footprints:
        logical = dict(entry[3])
        physical = inventory[entry[1]]
        # No new acceptance of unmapped or mechanical pads: preserve the
        # existing fully-mapped boundary and require every physical instance.
        if not physical or "" in physical or set(physical) != logical.keys():
            raise NativeWriteError("physical pad inventory does not match schematic pins")
        entry[3] = sorted([number, logical[number]] for number in physical)
    return graph


def _source_snapshot(board: Path) -> dict[Path, str]:
    project = board.with_suffix(_PRO_SUFFIX)
    schematic = board.with_suffix(_SCH_SUFFIX)
    if (
        board.parent != _PROJECT
        or board.suffix != _PCB_SUFFIX
        or _PROJECT.resolve(strict=True) != _PROJECT
        or any(
            path.is_symlink() or not path.is_file() or path.resolve(strict=True) != path
            for path in (board, project, schematic)
        )
    ):
        raise NativeWriteError("private project identity mismatch")
    paths = list(_PROJECT.rglob("*"))
    if any(path.is_symlink() for path in paths):
        raise NativeWriteError("private source must not contain symlinks")
    sources = sorted(path for path in paths if path.suffix == _SCH_SUFFIX)
    from kicad_mcp.project.native_hierarchy import inspect_sheet_instances

    inspect_sheet_instances(
        _PROJECT, schematic.name, tuple(path.relative_to(_PROJECT).as_posix() for path in sources)
    )
    return {path: launcher._digest(path) for path in (*sources, project)}


async def _sync_offline(board: Path) -> None:
    from kicad_mcp.config import get_config, reset_config
    from kicad_mcp.connection import reset_connection
    from kicad_mcp.evals.reference_ipc_guard import guard_offline_reference_ipc
    from kicad_mcp.evals.reference_ops_server import build_reference_ops_server

    # This process is owned by the disposable launcher. No live IPC can be reached.
    os.environ.update(
        {
            "KICAD_MCP_PROFILE": "pcb_layout",
            "KICAD_MCP_OPERATING_MODE": "write",
            "KICAD_MCP_TRANSPORT": "stdio",
            "KICAD_MCP_PROJECT_DIR": str(board.parent),
            "KICAD_MCP_PROJECT_FILE": str(board.with_suffix(_PRO_SUFFIX)),
            "KICAD_MCP_PCB_FILE": str(board),
            "KICAD_MCP_SCH_FILE": str(board.with_suffix(_SCH_SUFFIX)),
            "KICAD_MCP_WORKSPACE_ROOT": str(board.parent),
            "KICAD_MCP_KICAD_CLI": "/usr/bin/kicad-cli",
            "KICAD_MCP_TELEMETRY_ENABLED": "false",
            "KICAD_MCP_IPC_CONNECTION_TIMEOUT": "1",
        }
    )
    with guard_offline_reference_ipc():
        reset_config()
        reset_connection()
        try:
            cfg = get_config()
            if cfg.pcb_file != board or cfg.sch_file != board.with_suffix(_SCH_SUFFIX):
                raise NativeWriteError("private offline configuration mismatch")
            server = build_reference_ops_server(phase_name="pcb")
            result = await server.call_tool(
                "pcb_sync_from_schematic",
                {"auto_place": False, "allow_open_board": False, "force": False},
            )
            if not isinstance(result, CallToolResult) or result.is_error is not False:
                raise NativeWriteError("initial schematic transfer refused")
        finally:
            reset_connection()


def prepare_initial_board(board: Path) -> dict[str, Any]:
    """Sync an empty private board and independently verify it before opening GUI."""
    if not launcher._private_mounts():
        raise NativeWriteError("private offline mount boundary invalid")
    sources = _source_snapshot(board)
    if _native_board_graph(board) != {"tracks": 0, "zones": 0, "footprints": []}:
        raise NativeWriteError("initial handoff requires empty board")
    xml = Path("/work/runtime/initial-handoff.xml")
    if xml.exists() or xml.is_symlink():
        raise NativeWriteError("initial handoff evidence already exists")
    subprocess.run(  # nosec B603
        [
            "/usr/bin/kicad-cli",
            "sch",
            "export",
            "netlist",
            "--format",
            "kicadxml",
            "--output",
            str(xml),
            str(board.with_suffix(_SCH_SUFFIX)),
        ],
        capture_output=True,
        timeout=30,
        check=True,
    )
    expected = _expected_physical_graph(xml)
    asyncio.run(_sync_offline(board))
    observed = _native_board_graph(board)
    if observed != expected or _source_snapshot(board) != sources:
        raise NativeWriteError("initial handoff native graph or source mismatch")
    return observed
