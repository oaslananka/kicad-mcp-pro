"""Bounded snapshots of supported SPICE model references; not an OS sandbox."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from ..path_safety import reject_foreign_windows_path

_MAX_FILES = 64
_MAX_BYTES = 8 * 1024 * 1024
_MAX_DEPTH = 8
_FILE = r'(?:"([^"\r\n]+)"|([^\s"\x00]+))'
_INCLUDE = re.compile(r"\s*\.(?:include|inc)\s+" + _FILE + r"\s*", re.I)
_LIB = re.compile(r"\s*\.lib\s+" + _FILE + r"\s+([a-z0-9_+-]+)\s*", re.I)
_SECTION = re.compile(r"\s*\.lib\s+[a-z0-9_+-]+\s*", re.I)
_REFERENCE = re.compile(r"\s*\.(?:include|inc|incpslt|lib)\b", re.I)
# ngspice matches these as prefixes, so ".controlx" opens a control section too.
_CONTROL = re.compile(r"\s*(?:\.control|\.endc|!)", re.I)
# XSPICE code models that start a program or load a library named by the deck.
_PROGRAM_MODEL = re.compile(r"\bd_(?:process|cosim)\b", re.I)
# Only statements, directives and continuations are kept. ngspice runs several
# comment forms ("*#", "$#", "##", ";#", a "*ng_script" header) as commands.
_STATEMENT = re.compile(r"\s*[A-Za-z.+]")


def validate_spice_netlist(content: str) -> None:
    """Reject supplied active control sections and program-starting models."""
    lines = content.splitlines()
    if any(_CONTROL.match(line) for line in lines):
        raise ValueError("Untrusted SPICE control statements are not supported.")
    if any(_STATEMENT.match(line) and _PROGRAM_MODEL.search(line) for line in lines):
        raise ValueError("Untrusted SPICE models that start programs are not supported.")


def _without_comment(line: str) -> str:
    return line if _STATEMENT.match(line) else ""


def _literal_path(path: Path) -> str:
    value = path.as_posix()
    if any(char in value for char in ('"', "$", "`", "\r", "\n", "\x00")):
        raise ValueError("Unsupported SPICE model path.")
    return value


def _rewrite_line(line: str, base: Path, locate: Callable[[Path], Path], *, model: bool) -> str:
    match = _INCLUDE.fullmatch(line) or _LIB.fullmatch(line)
    if match:
        reference = match.group(1) or match.group(2)
        reject_foreign_windows_path(reference)
        target = _literal_path(locate(base / reference))
        if match.re is _LIB:
            return f'.lib "{target}" {match.group(3)}'
        return f'.include "{target}"'
    if _REFERENCE.match(line) and not (model and _SECTION.fullmatch(line)):
        raise ValueError(
            "Unsupported SPICE model reference; use a literal include or library section."
        )
    return line


def rewrite_model_references(
    content: str,
    base: Path,
    locate: Callable[[Path], Path],
    *,
    model: bool = False,
    title: bool = False,
) -> str:
    """Rewrite only the supported literal file references and drop comments.

    ``title`` marks a whole deck, whose first line ngspice reads as its title.
    """
    validate_spice_netlist(content)
    lines = content.splitlines()
    kept = [_without_comment(line) for line in lines]
    if title and lines:
        kept[0] = kept[0] or "simulation"
    return "\n".join(_rewrite_line(line, base, locate, model=model) for line in kept) + "\n"


def read_bounded_spice_bytes(path: Path, *, consumed: int = 0) -> bytes:
    """Read at most the remaining input budget plus one byte for rejection."""
    if not path.is_file():
        raise ValueError("SPICE input must be a regular file.")
    with path.open("rb") as handle:
        data = handle.read(max(0, _MAX_BYTES - consumed) + 1)
    if consumed + len(data) > _MAX_BYTES:
        raise ValueError("SPICE model byte limit exceeded.")
    return data


def check_spice_text_budget(content: str) -> None:
    """Do not publish a prepared deck beyond the input budget."""
    if len(content.encode("utf-8")) > _MAX_BYTES:
        raise ValueError("SPICE model byte limit exceeded.")


class SpiceInputSnapshot:
    """Capture a bounded supported model graph into one private run directory."""

    def __init__(self, directory: Path, roots: tuple[Path, ...]) -> None:
        self.directory = directory.resolve(strict=True)
        if any(not root.is_absolute() for root in roots):
            raise ValueError("SPICE model roots must be absolute.")
        self.roots = tuple(root.resolve(strict=True) for root in roots)
        if any(not root.is_dir() for root in self.roots):
            raise ValueError("SPICE model roots must be directories.")
        self._files: dict[Path, Path] = {}
        self._visiting: set[Path] = set()
        self._bytes = 0

    def capture(self, source: Path) -> Path:
        return self._visit(source, 0)

    def _read(self, path: Path) -> str:
        data = read_bounded_spice_bytes(path, consumed=self._bytes)
        self._bytes += len(data)
        return data.decode("utf-8-sig")

    def _visit(self, source: Path, depth: int) -> Path:
        if depth > _MAX_DEPTH:
            raise ValueError("SPICE model depth limit exceeded.")
        path = source.resolve(strict=True)
        if depth and not any(path.is_relative_to(root) for root in self.roots):
            raise ValueError("SPICE model is outside approved roots.")
        if path in self._visiting:
            raise ValueError("SPICE model reference cycle.")
        if path in self._files:
            return self._files[path]
        if len(self._files) >= _MAX_FILES:
            raise ValueError("SPICE model file count limit exceeded.")
        content = self._read(path)
        destination = self.directory / f"input_{len(self._files):03d}.cir"
        self._files[path] = destination
        self._visiting.add(path)
        rewritten = rewrite_model_references(
            content,
            path.parent,
            lambda child: self._visit(child, depth + 1),
            model=depth > 0,
            title=depth == 0,
        )
        destination.write_text(rewritten, encoding="utf-8")
        self._visiting.remove(path)
        return destination
