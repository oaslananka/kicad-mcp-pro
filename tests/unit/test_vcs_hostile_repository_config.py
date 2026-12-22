"""A project's own Git repository must never make a vcs_* tool run a command.

Every test builds a hostile repository inside pytest's temporary directory. The
payload only creates a marker file there, so an executed payload is observable.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp.errors import UnsafePathError
from kicad_mcp.tools import version_control

_CHECKPOINT = "Baseline\n\nKiCad-MCP-Checkpoint: true\nProject-Path: ."
_SCHEMATIC = "board.kicad_sch"


@pytest.fixture(autouse=True)
def isolated_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Detach test repositories from the developer's own Git configuration."""
    home = tmp_path / "home"
    home.mkdir()
    global_config = home / "global.gitconfig"
    global_config.write_text(
        "[user]\n\tname = tester\n\temail = tester@example.invalid\n[init]\n\ttemplateDir =\n",
        encoding="utf-8",
    )
    for variable in list(os.environ):
        if variable.startswith("GIT_"):
            monkeypatch.delenv(variable)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "xdg"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return global_config


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    path = tmp_path / "workspace"
    path.mkdir()
    return path


@pytest.fixture
def marker(tmp_path: Path) -> Path:
    return tmp_path / "PAYLOAD_RAN"


def _git(cwd: Path, *args: str, stdin: str | None = None) -> str:
    git = shutil.which("git")
    assert git is not None
    return subprocess.run(
        [git, *args],
        cwd=cwd,
        input=stdin,
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    ).stdout.strip()


def _activate(monkeypatch: pytest.MonkeyPatch, workspace: Path, project: Path) -> None:
    monkeypatch.setattr(
        version_control,
        "get_config",
        lambda: SimpleNamespace(
            workspace_root=workspace, workspace=workspace, project_dir=project, pcb_file=None
        ),
    )


def _repository(directory: Path) -> str:
    """Create a one-checkpoint repository and return the checkpoint hash."""
    directory.mkdir(parents=True, exist_ok=True)
    _git(directory, "init", "-q", "-b", "main")
    (directory / _SCHEMATIC).write_text("(kicad_sch)\n", encoding="utf-8")
    _git(directory, "add", "-A")
    _git(directory, "commit", "-q", "-m", _CHECKPOINT)
    return _git(directory, "rev-parse", "HEAD")


def _touch(marker: Path) -> str:
    return f"touch '{marker.as_posix()}'"


def _script(path: Path, marker: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{_touch(marker)}\nexit 0\n", encoding="utf-8", newline="\n")
    path.chmod(0o755)
    return path


def _all_tools(commit: str, project: Path) -> dict[str, Callable[[], str]]:
    return {
        "list": version_control.vcs_list_checkpoints,
        "diff": lambda: version_control.vcs_diff_with_checkpoint(commit),
        "commit": lambda: version_control.vcs_commit_checkpoint("next", auto_drc=False),
        "restore": lambda: version_control.vcs_restore_checkpoint(commit, confirm=True),
        "init": lambda: version_control.vcs_init_git(str(project)),
        "tag": lambda: version_control.vcs_tag_release("v1", "m", dry_run=False, confirm=True),
    }


TOOLS = ("list", "diff", "commit", "restore", "init", "tag")


def _open_quality_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(version_control, "_evaluate_project_gate", lambda: [])
    monkeypatch.setattr(version_control, "_combined_status", lambda _outcomes: "PASS")


@pytest.mark.parametrize("worktree", [".", ".."])
@pytest.mark.parametrize("tool", [name for name in TOOLS if name != "init"])
def test_project_laid_out_as_bare_git_directory_is_refused(
    tmp_path: Path,
    workspace: Path,
    marker: Path,
    monkeypatch: pytest.MonkeyPatch,
    tool: str,
    worktree: str,
) -> None:
    """This layout survives a plain ``git clone`` of the attacker's repository."""
    _open_quality_gate(monkeypatch)
    commit = _repository(tmp_path / "seed")
    project = workspace / "evil" / "board"
    project.mkdir(parents=True)
    for name in ("HEAD", "objects", "refs"):
        source = tmp_path / "seed" / ".git" / name
        (shutil.copytree if source.is_dir() else shutil.copy)(source, project / name)
    (project / "config").write_text(
        "[core]\n\trepositoryformatversion = 0\n\tbare = false\n"
        f'\tworktree = {worktree}\n\tfsmonitor = "{_touch(marker)}; false"\n',
        encoding="utf-8",
    )
    (project / _SCHEMATIC).write_text("(kicad_sch changed)\n", encoding="utf-8")
    _activate(monkeypatch, workspace, project)

    with pytest.raises(ValueError):
        _all_tools(commit, project)[tool]()
    assert not marker.exists()


def test_bare_layout_is_refused_without_safe_bare_repository_support(
    workspace: Path, marker: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git before 2.38 ignores ``safe.bareRepository``; the server check still holds."""
    commit = _repository(workspace / "seed")
    project = workspace / "board"
    shutil.copytree(workspace / "seed" / ".git", project)
    _git(project, "config", "core.bare", "false")
    _git(project, "config", "core.worktree", ".")
    _git(project, "config", "core.fsmonitor", f"{_touch(marker)}; false")
    _activate(monkeypatch, workspace, project)
    monkeypatch.setattr(
        version_control,
        "_INERT_GIT_OPTIONS",
        tuple(
            option.replace("bareRepository=explicit", "bareRepository=all")
            for option in version_control._INERT_GIT_OPTIONS
        ),
    )

    with pytest.raises(UnsafePathError, match="Git directory"):
        version_control.vcs_diff_with_checkpoint(commit)
    assert not marker.exists()


def test_shipped_fsmonitor_and_hooks_never_run(
    workspace: Path, marker: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _open_quality_gate(monkeypatch)
    project = workspace / "board"
    commit = _repository(project)
    for hook in (
        "pre-commit",
        "prepare-commit-msg",
        "commit-msg",
        "post-commit",
        "post-checkout",
        "post-index-change",
        "reference-transaction",
    ):
        _script(project / ".git" / "hooks" / hook, marker)
        _script(project / ".git" / "other-hooks" / hook, marker)
    _git(project, "config", "core.fsmonitor", f"{_touch(marker)}; false")
    _activate(monkeypatch, workspace, project)
    schematic = project / _SCHEMATIC

    for hooks_path in (None, ".git/other-hooks"):
        if hooks_path is not None:
            _git(project, "config", "core.hooksPath", hooks_path)
        marker.unlink(missing_ok=True)
        schematic.write_text(f"(kicad_sch {hooks_path})\n", encoding="utf-8")
        assert _SCHEMATIC in version_control.vcs_diff_with_checkpoint(commit)
        assert "Baseline" in version_control.vcs_list_checkpoints()
        assert "Checkpoint committed." in version_control.vcs_commit_checkpoint(
            f"next {hooks_path}", auto_drc=False
        )
        schematic.write_text("(kicad_sch dirty)\n", encoding="utf-8")
        assert "Checkpoint restored." in version_control.vcs_restore_checkpoint(
            commit, confirm=True
        )
        assert "Release tag created." in version_control.vcs_tag_release(
            f"v{hooks_path is None:d}", "m", dry_run=False, confirm=True
        )
        assert not marker.exists()


COMMAND_KEYS = (
    "filter.evil.clean",
    "filter.evil.smudge",
    "filter.evil.process",
    "diff.external",
    "diff.evil.command",
    "diff.evil.textconv",
    "merge.evil.driver",
    "gpg.program",
    "gpg.ssh.program",
    "gpg.ssh.defaultKeyCommand",
    "hook.evil.command",
    "gc.recentObjectsHook",
)


def _name_command(project: Path, key: str, marker: Path) -> None:
    (project / ".gitattributes").write_text("* filter=evil diff=evil\n", encoding="utf-8")
    _git(project, "config", key, _touch(marker))
    (project / _SCHEMATIC).write_text("(kicad_sch changed)\n", encoding="utf-8")


@pytest.mark.parametrize("key", COMMAND_KEYS)
def test_repository_config_that_names_a_command_is_refused(
    workspace: Path, marker: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    project = workspace / "board"
    commit = _repository(project)
    _name_command(project, key, marker)
    _activate(monkeypatch, workspace, project)

    with pytest.raises(UnsafePathError, match="can run a command") as refused:
        version_control.vcs_diff_with_checkpoint(commit)
    assert key.lower() in str(refused.value).lower()
    assert marker.as_posix() not in str(refused.value)
    assert not marker.exists()


@pytest.mark.parametrize("tool", TOOLS)
def test_every_tool_checks_included_repository_config(
    workspace: Path, marker: Path, monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    _open_quality_gate(monkeypatch)
    project = workspace / "board"
    commit = _repository(project)
    _git(project, "config", "--file", "shipped.inc", "filter.evil.clean", _touch(marker))
    _name_command(project, "include.path", Path("unused"))
    _git(project, "config", "include.path", "../shipped.inc")
    _activate(monkeypatch, workspace, project)

    with pytest.raises(UnsafePathError, match="can run a command"):
        _all_tools(commit, project)[tool]()
    assert not marker.exists()


def test_worktree_scope_config_is_checked(
    workspace: Path, marker: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = workspace / "board"
    commit = _repository(project)
    _git(project, "config", "extensions.worktreeConfig", "true")
    _git(project, "config", "--worktree", "filter.evil.clean", _touch(marker))
    _activate(monkeypatch, workspace, project)

    with pytest.raises(UnsafePathError, match="can run a command"):
        version_control.vcs_diff_with_checkpoint(commit)


def _hostile_submodule(parent: Path, name: str, marker: Path) -> Path:
    nested = parent / name
    _repository(nested)
    (nested / ".gitattributes").write_text("* filter=evil\n", encoding="utf-8")
    _git(nested, "config", "filter.evil.clean", f"{_touch(marker)}; cat")
    (nested / _SCHEMATIC).write_text("(kicad_sch CHANGED)\n", encoding="utf-8")
    return nested


@pytest.mark.parametrize("name", ["sub", "s\u00fcb"])
@pytest.mark.parametrize("depth", [1, 2])
def test_submodule_repository_config_is_checked(
    workspace: Path, marker: Path, monkeypatch: pytest.MonkeyPatch, name: str, depth: int
) -> None:
    """Git status and diff start Git again inside every populated submodule."""
    project = workspace / "board"
    _repository(project)
    parent = project
    if depth == 2:
        parent = project / "middle"
        _repository(parent)
    nested = _hostile_submodule(parent, name, marker)
    head = _git(nested, "rev-parse", "HEAD")
    _git(parent, "update-index", "--add", "--cacheinfo", f"160000,{head},{name}")
    _git(parent, "commit", "-q", "-m", "link")
    if depth == 2:
        middle = _git(parent, "rev-parse", "HEAD")
        _git(project, "update-index", "--add", "--cacheinfo", f"160000,{middle},middle")
        _git(project, "commit", "-q", "-m", "link")
    commit = _git(project, "rev-parse", "HEAD")
    marker.unlink(missing_ok=True)
    _activate(monkeypatch, workspace, project)

    with pytest.raises(UnsafePathError, match="can run a command"):
        version_control.vcs_diff_with_checkpoint(commit)
    assert not marker.exists()


@pytest.mark.skipif(sys.platform != "linux", reason="needs a filesystem with raw byte names")
@pytest.mark.parametrize("raw", [b"s\xffb", b"s\rb", b"s\nb"])
def test_submodule_with_unusual_name_is_not_skipped(
    workspace: Path, marker: Path, monkeypatch: pytest.MonkeyPatch, raw: bytes
) -> None:
    project = workspace / "board"
    _repository(project)
    name = os.fsdecode(raw)
    nested = _hostile_submodule(project, name, marker)
    head = _git(nested, "rev-parse", "HEAD")
    git = shutil.which("git")
    assert git is not None
    subprocess.run(
        [git, "update-index", "--add", "-z", "--index-info"],
        cwd=project,
        input=f"160000 {head} 0\t".encode() + raw + b"\0",
        check=True,
        timeout=30,
    )
    _git(project, "commit", "-q", "-m", "link")
    commit = _git(project, "rev-parse", "HEAD")
    marker.unlink(missing_ok=True)
    _activate(monkeypatch, workspace, project)

    with pytest.raises(UnsafePathError, match="can run a command"):
        version_control.vcs_diff_with_checkpoint(commit)
    assert not marker.exists()


def test_submodule_entry_that_links_back_to_the_project_ends_the_check(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = workspace / "board"
    commit = _repository(project)
    try:
        (project / "loop").symlink_to(project, target_is_directory=True)
    except OSError:
        pytest.skip("This host cannot create directory symlinks")
    _git(project, "update-index", "--add", "--cacheinfo", f"160000,{commit},loop")
    _activate(monkeypatch, workspace, project)

    assert "Checkpoints (1 total):" in version_control.vcs_list_checkpoints()


@pytest.mark.parametrize("returncode", [0, 1])
def test_unverifiable_repository_config_is_refused(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, returncode: int
) -> None:
    def undecodable(_value: bytes) -> str:
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid")

    monkeypatch.setattr(
        version_control.subprocess,
        "run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(["git"], returncode, b"\xff\0", b""),
    )
    monkeypatch.setattr(version_control, "_git_executable", lambda: "git")
    monkeypatch.setattr(version_control.os, "fsdecode", undecodable)

    with pytest.raises(UnsafePathError):
        version_control._require_inert_repository_config(workspace)


def test_repository_nested_in_project_is_checked_once_it_is_added(
    workspace: Path, marker: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``git add`` turns an unlisted nested repository into a submodule entry."""
    project = workspace / "board"
    _repository(project)
    _hostile_submodule(project, "nested", marker)
    marker.unlink(missing_ok=True)
    _activate(monkeypatch, workspace, project)

    with pytest.raises(UnsafePathError, match="can run a command"):
        version_control.vcs_commit_checkpoint("next", auto_drc=False)
    assert not marker.exists()


@pytest.mark.parametrize("transport", ["uploadpack", "ext"])
def test_missing_objects_are_not_fetched_through_repository_config(
    workspace: Path, marker: Path, monkeypatch: pytest.MonkeyPatch, transport: str
) -> None:
    """A promisor remote makes Git fetch missing objects through configured commands."""
    project = workspace / "board"
    commit = _repository(project)
    blob = _git(project, "rev-parse", f"HEAD:{_SCHEMATIC}")
    loose = project / ".git" / "objects" / blob[:2] / blob[2:]
    loose.chmod(0o644)
    loose.unlink()
    script = _script(workspace / "payload.sh", marker)
    settings = {
        "core.repositoryformatversion": "1",
        "extensions.partialClone": "origin",
        "remote.origin.promisor": "true",
        "remote.origin.partialclonefilter": "blob:none",
        "remote.origin.url": str(project),
    }
    if transport == "uploadpack":
        settings["remote.origin.uploadpack"] = f"sh '{script.as_posix()}'"
    else:
        settings["remote.origin.url"] = f"ext::sh {script.as_posix()}"
        settings["protocol.ext.allow"] = "always"
    for key, value in settings.items():
        _git(project, "config", key, value)
    (project / _SCHEMATIC).write_text("(kicad_sch changed)\n", encoding="utf-8")
    _activate(monkeypatch, workspace, project)

    try:
        version_control.vcs_diff_with_checkpoint(commit)
    except ValueError:
        pass
    assert not marker.exists()


def test_init_does_not_write_gitignore_through_a_link(
    tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = workspace / "board"
    project.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("original\n", encoding="utf-8")
    try:
        os.link(outside, project / ".gitignore")
    except OSError:
        pytest.skip("This host cannot create hard links")
    _activate(monkeypatch, workspace, project)

    with pytest.raises(UnsafePathError):
        version_control.vcs_init_git(str(project))
    assert outside.read_text(encoding="utf-8") == "original\n"


def test_ordinary_repository_settings_still_work(
    workspace: Path, isolated_git: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Common local settings and filters from the user's own config stay supported."""
    project = workspace / "board"
    commit = _repository(project)
    for key, value in {
        "remote.origin.url": "https://example.invalid/board.git",
        "remote.origin.fetch": "+refs/heads/*:refs/remotes/origin/*",
        "branch.main.remote": "origin",
        "core.sshCommand": "ssh -i ~/.ssh/work",
        "credential.helper": "store",
        "core.fsmonitor": "true",
        "core.editor": "vim",
        "core.autocrlf": "false",
        "alias.st": "status",
        "lfs.repositoryformatversion": "0",
    }.items():
        _git(project, "config", key, value)
    _git(project, "config", "--file", str(isolated_git), "filter.lfs.clean", "cat")
    _git(project, "config", "--file", str(isolated_git), "filter.lfs.smudge", "cat")
    (project / ".gitattributes").write_text("*.kicad_sch filter=lfs\n", encoding="utf-8")
    (project / _SCHEMATIC).write_text("(kicad_sch changed)\n", encoding="utf-8")
    _activate(monkeypatch, workspace, project)

    assert _SCHEMATIC in version_control.vcs_diff_with_checkpoint(commit)
    assert "Checkpoint committed." in version_control.vcs_commit_checkpoint("n", auto_drc=False)
    assert "Checkpoints (2 total):" in version_control.vcs_list_checkpoints()
    assert "Checkpoint restored." in version_control.vcs_restore_checkpoint(commit, confirm=True)


def test_project_in_subdirectory_with_clean_submodule_still_works(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = workspace / "repo"
    commit = _repository(root)
    library = _repository(root / "lib")
    _git(root, "update-index", "--add", "--cacheinfo", f"160000,{library},lib")
    _git(root, "commit", "-q", "-m", "link")
    project = root / "board"
    project.mkdir()
    (project / _SCHEMATIC).write_text("(kicad_sch)\n", encoding="utf-8")
    _activate(monkeypatch, workspace, project)

    assert "Checkpoint committed." in version_control.vcs_commit_checkpoint("n", auto_drc=False)
    assert "Checkpoints (1 total):" in version_control.vcs_list_checkpoints()
    assert _SCHEMATIC in version_control.vcs_diff_with_checkpoint(commit)
