"""Programs must never be started from the current or project directory."""

import os
import subprocess
from pathlib import Path

import pytest

from kicad_mcp import diagnostics
from kicad_mcp.tools import manufacturing_panelization, version_control


def _fake_program(directory: Path, name: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    program = directory / (name + (".exe" if os.name == "nt" else ""))
    program.write_text("synthetic file, never executed", encoding="utf-8")
    program.chmod(0o755)
    return program


@pytest.fixture
def folders(monkeypatch, tmp_path, fake_cli) -> tuple[Path, Path]:
    """A current directory holding planted programs, and an operator PATH folder."""
    project = tmp_path / "project"
    trusted = tmp_path / "trusted"
    project.mkdir()
    trusted.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    monkeypatch.setenv("PATH", os.pathsep.join((".", str(project), str(trusted))))
    return project, trusted


@pytest.fixture
def launched(monkeypatch) -> list[str]:
    """Record argv[0] instead of starting anything."""
    programs: list[str] = []

    def record(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        programs.append(str(argv[0]))
        return subprocess.CompletedProcess(argv, 0, "uv 1.0.0\n", "")

    monkeypatch.setattr(subprocess, "run", record)
    return programs


def test_panelization_starts_only_a_kikit_outside_the_project(folders, launched) -> None:
    project, trusted = folders
    _fake_program(project, "kikit")
    real = _fake_program(trusted, "kikit")

    manufacturing_panelization._run_kikit(["kikit", "panelize"])

    assert launched == [str(real.resolve())]


def test_panelization_ignores_a_planted_kikit(folders, launched) -> None:
    project, _trusted = folders
    _fake_program(project, "kikit")
    service = manufacturing_panelization._default_dependencies().service

    assert service.kikit_available() is False
    with pytest.raises(FileNotFoundError):
        manufacturing_panelization._run_kikit(["kikit", "panelize"])
    assert launched == []


def test_git_is_not_taken_from_the_current_directory(folders) -> None:
    project, trusted = folders
    _fake_program(project, "git")

    with pytest.raises(ValueError, match="Git was not found"):
        version_control._git_executable()

    real = _fake_program(trusted, "git")
    assert Path(version_control._git_executable()).resolve() == real.resolve()


def test_uv_probe_skips_the_current_directory(folders, launched) -> None:
    project, trusted = folders
    _fake_program(project, "uv")
    real = _fake_program(trusted, "uv")

    diagnostics._detect_uv_version()

    assert [Path(program).resolve() for program in launched] == [real.resolve()]


def test_doctor_runs_nothing_from_a_folder_that_imitates_a_checkout(folders, launched) -> None:
    project, _trusted = folders
    (project / "pyproject.toml").write_text(
        '[project]\nname = "kicad-mcp-pro"\nversion = "0.0.0"\n', encoding="utf-8"
    )
    (project / "scripts").mkdir()
    (project / "scripts" / "dev-toolchain.env").write_text(
        "".join(
            f"{key}=1.0.0\n"
            for key in (
                "KICAD_CLI_VERSION",
                "NODE_VERSION",
                "PNPM_VERSION",
                "PYTHON_VERSION",
                "TASK_VERSION",
                "UV_VERSION",
            )
        ),
        encoding="utf-8",
    )
    (project / ".venv" / "bin").mkdir(parents=True)
    for name in ("python", "python.exe"):
        planted = project / ".venv" / "bin" / name
        planted.write_text("synthetic file, never executed", encoding="utf-8")
        planted.chmod(0o755)

    report = diagnostics.build_doctor_report()

    assert [program for program in launched if Path(program).is_relative_to(project)] == []
    assert report.development is None
