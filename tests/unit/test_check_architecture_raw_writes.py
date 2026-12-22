"""The architecture check must notice new writes that can follow a committed link."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts import check_architecture_boundaries as boundaries


def _package(tmp_path: Path, source: str, name: str = "tools/example.py") -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    "call",
    [
        'path.write_text("x")',
        'path.write_bytes(b"x")',
        "path.mkdir(exist_ok=True)",
        'path.open("w")',
        'path.open(mode="ab")',
        'open(path, "r+")',
        "shutil.copyfile(a, path)",
    ],
)
def test_unreviewed_raw_write_is_reported(tmp_path: Path, call: str) -> None:
    [error] = boundaries._raw_write_errors(_package(tmp_path, f"{call}\n"), {})

    assert "kicad_mcp/tools/example.py has 1 raw write(s) at lines [1]" in error
    assert "output_safety" in error


@pytest.mark.parametrize(
    "call",
    ['path.open("x")', "path.open()", 'open(path, "rb")', 'path.read_text("w")', "items.copy()"],
)
def test_reads_and_exclusive_creation_are_allowed(tmp_path: Path, call: str) -> None:
    assert boundaries._raw_write_errors(_package(tmp_path, f"{call}\n"), {}) == []


def test_reviewed_number_must_match_exactly(tmp_path: Path) -> None:
    root = _package(tmp_path, 'path.write_text("x")\n')

    assert boundaries._raw_write_errors(root, {"tools/example.py": 1}) == []
    assert len(boundaries._raw_write_errors(root, {"tools/example.py": 2})) == 1
    assert len(boundaries._raw_write_errors(root, {"tools/example.py": 1, "gone.py": 1})) == 1


def test_host_side_modules_are_exempt(tmp_path: Path) -> None:
    root = _package(tmp_path, 'path.write_text("x")\n', "cloud_example.py")

    assert boundaries._raw_write_errors(root, {}) == []


def test_repository_matches_the_reviewed_numbers() -> None:
    assert boundaries._raw_write_errors(boundaries.SRC_ROOT / "kicad_mcp") == []
