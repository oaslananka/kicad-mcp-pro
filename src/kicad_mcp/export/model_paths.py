"""Point a board's stock 3D models at the files the installed KiCad really ships.

Boards made with older KiCad versions reference ``${KICAD6_3DMODEL_DIR}/....wrl``. Newer
libraries ship only the ``.step`` file under another variable, so kicad-cli drops the part.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

_STOCK_MODEL = re.compile(
    r'(\(model\s+")\$\{(KICAD\d*_3DMODEL_DIR|KISYS3DMOD)\}/([^"]+)\.(?:wrl|step|stp)(")',
    re.IGNORECASE,
)
_PROJECT_MODEL = re.compile(r'(\(model\s+")\$\{KIPRJMOD\}')


def _installed_model(variable: str, relative: str, models_dir: Path) -> Path | None:
    configured = os.environ.get(variable)
    if configured and any(
        (Path(configured) / f"{relative}{suffix}").is_file() for suffix in (".step", ".stp")
    ):
        return None
    root = models_dir.resolve()
    candidate = (root / f"{relative}.step").resolve()
    return candidate if candidate.is_relative_to(root) and candidate.is_file() else None


@contextmanager
def board_with_installed_models(pcb_file: Path, models_dir: Path | None) -> Iterator[Path]:
    """Yield the board, or a temporary copy whose stock models resolve; never edit the board."""
    if models_dir is None or not models_dir.is_dir() or not pcb_file.is_file():
        yield pcb_file
        return
    found = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal found
        model = _installed_model(match.group(2), match.group(3), models_dir)
        if model is None:
            return match.group(0)
        found += 1
        return f"{match.group(1)}{model.as_posix()}{match.group(4)}"

    # newline="" keeps every other byte of the copy as it is on disk.
    with pcb_file.open(encoding="utf-8", newline="") as handle:
        content = _STOCK_MODEL.sub(replace, handle.read())
    if not found:
        yield pcb_file
        return
    project = pcb_file.parent.resolve().as_posix()
    content = _PROJECT_MODEL.sub(lambda match: match.group(1) + project, content)
    with TemporaryDirectory(prefix="kicad-mcp-3d-") as directory:
        staged = Path(directory) / pcb_file.name
        staged.write_text(content, encoding="utf-8", newline="")
        yield staged
