"""Check a schematic's sheet links before ``kicad-cli`` follows them.

``kicad-cli`` opens every child sheet itself, so a ``Sheetfile`` link in an
untrusted project can make it read a file outside the project. The readers here
follow KiCad's own lexing rather than the way KiCad writes files, because it also
accepts unquoted words, ``\\x`` escapes, legacy field names, comment lines, ``~``
and text variables. Anything that cannot be understood exactly is refused.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path, PureWindowsPath

from ..errors import UnsafePathError

# A quoted string never spans lines in KiCad, and a quote only opens a string at
# the start of a word. The last alternative catches an unterminated string.
_WORD = re.compile(r'"(?:[^"\\]|\\.)*"|[()]|[^ \t\r\n()"][^ \t\r\n()]*|"')
_BLANK = " \t\r\n\f\v"
_SHEET_FILE_FIELD = "sheetfile"
_MAX_SHEETS = 512
_MAX_SHEET_BYTES = 64 * 1024 * 1024


def assert_sheet_links_confined(schematic: Path, workspace: Path) -> None:
    """Raise when any sheet in ``schematic``'s hierarchy links outside its boundary.

    The boundary is ``workspace`` when the schematic is inside it. A staged copy
    elsewhere is confined to its own directory.
    """
    try:
        if not schematic.is_file():
            return
        root = schematic.resolve()
        boundary = workspace.resolve()
        if not root.is_relative_to(boundary):
            boundary = root.parent
        _walk(Path(os.path.abspath(schematic)), boundary)
    except UnsafePathError:
        raise
    except (OSError, RuntimeError, ValueError):
        raise _refused(schematic) from None


def _walk(schematic: Path, boundary: Path) -> None:
    pending = [schematic]
    seen: set[tuple[Path, str]] = set()
    while pending:
        sheet = pending.pop()
        key = (sheet.resolve(), os.path.dirname(sheet))
        if key in seen:
            continue
        seen.add(key)
        if len(seen) > _MAX_SHEETS:
            raise _refused(sheet)
        for link in _sheet_links(sheet):
            pending.extend(_confined_targets(sheet, link, boundary))


def _confined_targets(sheet: Path, link: str, boundary: Path) -> Iterator[Path]:
    """Yield the existing files ``link`` may name, after checking every reading of it."""
    if "$" in link or link.count("%") > 1 or link.startswith("~"):
        raise _refused(sheet)
    if Path(link).anchor or PureWindowsPath(link).anchor:
        raise _refused(sheet)
    # KiCad folds ".." as text; the filesystem resolves a symlinked folder first.
    written = os.path.dirname(sheet)
    real = os.path.realpath(written)
    readings = {
        os.path.normpath(os.path.join(written, link)),
        os.path.normpath(os.path.join(real, link)),
        os.path.join(real, link),
    }
    for reading in sorted(readings):
        target = Path(reading)
        if not target.resolve().is_relative_to(boundary):
            raise _refused(sheet)
        if target.is_file():
            yield target


def _sheet_links(sheet: Path) -> Iterator[str]:
    """Yield the value of every sheet-file field in one schematic."""
    if sheet.stat().st_size > _MAX_SHEET_BYTES:
        raise _refused(sheet)
    text = sheet.read_bytes().decode("utf-8-sig")
    if text.startswith("EESchema") and "$Sheet" in text:
        raise _refused(sheet)

    open_lists: list[list[str]] = []
    for word in _words(sheet, text):
        if word == "(":
            open_lists.append([])
        elif word == ")":
            if not open_lists:
                return
            closed = open_lists.pop()
            if open_lists and _head(closed) == "property" and _head(open_lists[-1]) == "sheet":
                yield from _links_in_property(sheet, closed[1:])
        elif open_lists:
            open_lists[-1].append(word)


def _words(sheet: Path, text: str) -> Iterator[str]:
    for line in text.split("\n"):
        if line.lstrip(_BLANK).startswith("#"):
            continue
        for match in _WORD.finditer(line):
            word = match.group()
            if word == '"':
                raise _refused(sheet)
            yield word


def _head(words: list[str]) -> str:
    return words[0].strip('"') if words else ""


def _links_in_property(sheet: Path, words: list[str]) -> Iterator[str]:
    # The name is the first word, or the second after KiCad's "private" keyword.
    index = 1 if words[:1] == ["private"] else 0
    if index + 1 >= len(words):
        return
    if "\\" in words[index]:
        raise _refused(sheet)
    if re.sub(r"[\s_]+", "", words[index].strip('"')).casefold() != _SHEET_FILE_FIELD:
        return
    value = _plain_value(sheet, words[index + 1])
    for candidate in {value, value.strip(_BLANK)}:
        if candidate:
            yield candidate


def _plain_value(sheet: Path, word: str) -> str:
    """Return a link with ``/`` separators, refusing escapes other than ``\\\\``."""
    if not word.startswith('"'):
        return word.replace("\\", "/")
    pieces = word[1:-1].split("\\\\")
    if any("\\" in piece for piece in pieces):
        raise _refused(sheet)
    return "/".join(pieces)


def _refused(sheet: Path) -> UnsafePathError:
    return UnsafePathError(
        f"A sheet link in '{sheet.name}' is not allowed. Sheet files must be plain "
        "relative paths inside the project or KICAD_MCP_WORKSPACE_ROOT."
    )


__all__ = ["assert_sheet_links_confined"]
