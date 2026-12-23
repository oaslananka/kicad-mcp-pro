from __future__ import annotations

import csv
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from kicad_mcp.config import get_config, reset_config
from kicad_mcp.tools import library

DEMO_ROOT = Path("/usr/share/kicad/demos")
DEMOS = [
    ("royalblue54L_feather", "RoyalBlue54L-Feather.kicad_sch"),
    ("complex_hierarchy", "complex_hierarchy.kicad_sch"),
]


def _expand_reference_field(value: str) -> set[str]:
    references: set[str] = set()
    for token in value.split(","):
        reference = token.strip()
        if not reference:
            continue
        match = re.fullmatch(r"([A-Za-z_]+)(\d+)-([A-Za-z_]*)(\d+)", reference)
        if match and (not match.group(3) or match.group(3) == match.group(1)):
            references.update(
                f"{match.group(1)}{index}"
                for index in range(int(match.group(2)), int(match.group(4)) + 1)
            )
        else:
            references.add(reference)
    return references


def _cli_references(root: Path, output: Path) -> set[str]:
    cli = shutil.which("kicad-cli")
    assert cli is not None
    subprocess.run(
        [
            cli,
            "sch",
            "export",
            "bom",
            str(root),
            "-o",
            str(output),
            "--fields",
            "Reference,Value,Footprint,QUANTITY,DNP",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    with output.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    references: set[str] = set()
    for row in rows:
        references.update(_expand_reference_field(row.get("Reference", "")))
    return references


@pytest.mark.parametrize(("demo_name", "root_name"), DEMOS)
def test_bom_references_match_kicad_cli_for_demo_hierarchy(
    demo_name: str, root_name: str, tmp_path: Path
) -> None:
    root = DEMO_ROOT / demo_name / root_name
    if not root.is_file() or shutil.which("kicad-cli") is None:
        pytest.skip("KiCad demo project or kicad-cli is unavailable")

    reset_config()
    cfg = get_config()
    cfg.apply_project(root.parent)
    rows = library._schematic_component_rows()
    assert rows.issues == []
    our_references = {row["reference"] for row in rows}

    cli_references = _cli_references(root, tmp_path / f"{demo_name}.csv")

    assert our_references == cli_references
