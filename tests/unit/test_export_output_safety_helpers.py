from pathlib import Path

import pytest

from kicad_mcp.export.output_safety import safe_export_file, safe_export_tree


def test_regular_and_missing_outputs_are_allowed(tmp_path: Path) -> None:
    target = tmp_path / "report.txt"
    assert safe_export_file(target)
    target.write_text("report", encoding="utf-8")
    assert safe_export_file(target)
    assert safe_export_tree(tmp_path)


def test_directory_is_not_a_single_file(tmp_path: Path) -> None:
    assert not safe_export_file(tmp_path)


def test_multiple_links_are_not_safe_for_direct_writes(tmp_path: Path) -> None:
    original = tmp_path / "original.txt"
    original.write_text("preserve", encoding="utf-8")
    linked = tmp_path / "linked.txt"
    try:
        linked.hardlink_to(original)
    except (OSError, NotImplementedError):
        pytest.skip("Hard links are unavailable")
    assert not safe_export_file(linked)
    assert not safe_export_tree(tmp_path)


def test_tree_does_not_follow_redirected_subdirectories(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    benign = tmp_path / "benign"
    benign.mkdir()
    try:
        (root / "alias").symlink_to(benign, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable")
    assert not safe_export_tree(root)


def test_tree_accepts_missing_and_nested_regular_outputs(tmp_path: Path) -> None:
    assert safe_export_tree(tmp_path / "missing")
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "report.txt").write_text("report", encoding="utf-8")
    assert safe_export_tree(tmp_path)
    assert not safe_export_tree(nested / "report.txt")


@pytest.mark.parametrize("error", [PermissionError, ValueError])
def test_output_checks_fail_closed_on_inspection_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    def unavailable(path: Path) -> None:
        raise error("synthetic inspection error")

    monkeypatch.setattr(Path, "lstat", unavailable)
    assert not safe_export_file(tmp_path)
    assert not safe_export_tree(tmp_path)


def test_tree_check_fails_closed_on_directory_read_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unavailable(path: Path) -> None:
        raise PermissionError("synthetic directory read error")

    monkeypatch.setattr(Path, "iterdir", unavailable)
    assert not safe_export_tree(tmp_path)
