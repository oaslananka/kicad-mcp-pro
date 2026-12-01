from pathlib import Path

import pytest

from kicad_mcp.services import local_project_preference as preference


@pytest.fixture
def root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    root = tmp_path.resolve() / "dashboard"
    monkeypatch.setattr(preference, "_preference_root", lambda: root)
    return root


def test_valid_choice_and_invalid_folder(root: Path, tmp_path: Path) -> None:
    assert preference.recent_project() is None
    project = tmp_path.resolve() / "board"
    project.mkdir()
    assert not preference.remember_project(project)
    assert not preference.remember_project(Path("relative"))
    (project / "demo.kicad_pro").write_text("{}", encoding="utf-8")
    assert preference.remember_project(project)
    assert preference.recent_project() == str(project)
    (project / "demo.kicad_pro").unlink()
    # A hint does not probe or activate its target during startup.
    assert preference.recent_project() == str(project)
    assert not preference.remember_project(project)


@pytest.mark.parametrize(
    "content",
    ["{", '{"directory":"relative"}', '{"directory":7}', '{"directory":"/tmp","extra":true}'],
)
def test_corrupt_record_is_ignored(root: Path, content: str) -> None:
    root.mkdir(mode=0o700)
    record = root / "recent-project.json"
    record.write_text(content, encoding="utf-8")
    record.chmod(0o600)
    assert preference.recent_project() is None


def test_redirected_record_is_not_followed(root: Path, tmp_path: Path) -> None:
    root.mkdir(mode=0o700)
    target = tmp_path / "untouched.json"
    target.write_text("untouched", encoding="utf-8")
    try:
        (root / "recent-project.json").symlink_to(target)
    except OSError:
        pytest.skip("Symlink creation unavailable")
    project = tmp_path.resolve() / "board"
    project.mkdir()
    (project / "demo.kicad_pro").write_text("{}", encoding="utf-8")
    assert preference.recent_project() is None
    assert not preference.remember_project(project)
    assert target.read_text(encoding="utf-8") == "untouched"
