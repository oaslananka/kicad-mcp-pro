from __future__ import annotations

import csv
import re
import shutil
from pathlib import Path

import pytest

from kicad_mcp.config import get_config, reset_config
from kicad_mcp.tools import library
from kicad_mcp.tools.export_support import _run_cli

DEMO_ROOT = Path("/usr/share/kicad/demos")
FEATURED_DEMOS = (
    "royalblue54L_feather/RoyalBlue54L-Feather.kicad_sch",
    "complex_hierarchy/complex_hierarchy.kicad_sch",
    "simulation/power_supplies/boost/smps-com.kicad_sch",
)


def _demo_roots() -> list[Path]:
    found = (
        sorted(
            project.with_suffix(".kicad_sch")
            for project in DEMO_ROOT.rglob("*.kicad_pro")
            if project.with_suffix(".kicad_sch").is_file()
        )
        if DEMO_ROOT.is_dir()
        else []
    )
    featured = [DEMO_ROOT / relative for relative in FEATURED_DEMOS]
    return list(dict.fromkeys([*featured, *found])) or [DEMO_ROOT / FEATURED_DEMOS[0]]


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
    code, _stdout, stderr = _run_cli(
        "sch",
        "export",
        "bom",
        str(root),
        "-o",
        str(output),
        "--fields",
        "Reference,Value,Footprint,QUANTITY,DNP",
        retry=False,
    )
    assert code == 0, stderr
    with output.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    references: set[str] = set()
    for row in rows:
        references.update(_expand_reference_field(row.get("Reference", "")))
    return references


@pytest.mark.parametrize("root", _demo_roots(), ids=lambda path: str(path.relative_to(DEMO_ROOT)))
def test_bom_references_match_kicad_cli_for_demo_hierarchy(root: Path, tmp_path: Path) -> None:
    if (
        not root.is_file()
        or shutil.which("kicad-cli") is None
        or not get_config().kicad_cli.exists()
    ):
        pytest.skip("KiCad demo project or kicad-cli is unavailable")

    reset_config()
    cfg = get_config()
    cfg.apply_project(
        root.parent,
        project_file=root.with_suffix(".kicad_pro"),
        sch_file=root,
    )
    rows = library._schematic_component_rows()
    assert rows.issues == []
    our_references = {row["reference"] for row in rows}

    cli_references = _cli_references(root, tmp_path / f"{root.stem}.csv")

    assert our_references == cli_references
