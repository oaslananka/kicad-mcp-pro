"""A schematic edit must not change who can read or write the file."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from unittest.mock import patch

import pytest

from kicad_mcp.tools import schematic as s

SOURCE = (
    '(kicad_sch (version 20260306) (generator "eeschema")'
    ' (uuid "55555555-5555-4555-8555-555555555555")'
    ' (paper "A4") (lib_symbols)\n'
    '(sheet_instances (path "/" (page "1")))\n)\n'
)
LABEL = '(label "ADDED" (at 0 0 0) (uuid "33333333-3333-4333-8333-333333333333"))'


def add_label(content: str) -> str:
    return content.replace("\n(sheet_instances", "\n" + LABEL + "\n(sheet_instances")


@pytest.mark.skipif(os.name == "nt", reason="Windows has no POSIX permission bits")
@pytest.mark.parametrize("mode", [0o644, 0o664, 0o640])
@pytest.mark.parametrize("normalize_wires", [True, False])
def test_edit_keeps_the_file_mode(tmp_path: Path, mode: int, normalize_wires: bool) -> None:
    path = tmp_path / "mode.kicad_sch"
    path.write_text(SOURCE)
    path.chmod(mode)

    with patch.object(s, "_record_schematic_visual_diff", return_value=None):
        s._transactional_write_to_schematic_file(path, add_label, normalize_wires=normalize_wires)

    assert '(label "ADDED"' in path.read_text()
    assert stat.S_IMODE(path.stat().st_mode) == mode
