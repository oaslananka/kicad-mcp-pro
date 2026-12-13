"""Launcher resolution must never trust a project directory."""

import os

import pytest

from kicad_mcp.utils.freerouting import _resolve_launcher


@pytest.mark.parametrize("name", ["docker", "java"])
def test_launcher_rejects_project_and_relative_paths(monkeypatch, tmp_path, fake_cli, name) -> None:
    project = tmp_path / "project"
    trusted = tmp_path / "trusted"
    project.mkdir()
    trusted.mkdir()
    filename = name + (".exe" if os.name == "nt" else "")
    for directory in (project, trusted):
        candidate = directory / filename
        candidate.write_text("synthetic file, never executed", encoding="utf-8")
        candidate.chmod(0o755)
    monkeypatch.chdir(project)
    monkeypatch.setenv("KICAD_MCP_WORKSPACE_ROOT", str(project))
    monkeypatch.setenv("PATH", os.pathsep.join((".", str(project), str(trusted))))
    assert _resolve_launcher(name) == str((trusted / filename).resolve())
    assert _resolve_launcher(str(project / filename)) is None
    monkeypatch.setenv("PATH", os.pathsep.join((".", str(project))))
    assert _resolve_launcher(name) is None
