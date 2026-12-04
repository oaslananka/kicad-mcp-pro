"""Exercise the installed launcher boundary without importing the MCP runtime."""

from __future__ import annotations

import builtins
import os
import sys
from types import ModuleType
from unittest.mock import Mock

import pytest

from kicad_mcp import __version__, cli_bootstrap


def _block_server_import(monkeypatch, error: ImportError) -> None:
    original_import = builtins.__import__

    def blocked(
        name: str,
        global_ns: dict[str, object] | None = None,
        local_ns: dict[str, object] | None = None,
        fromlist: tuple[str, ...] = (),
        level: int = 0,
    ) -> ModuleType:
        if name == "server" or name == "kicad_mcp.server":
            raise error
        return original_import(name, global_ns, local_ns, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", blocked)


def test_version_does_not_import_runtime(monkeypatch, capsys) -> None:
    _block_server_import(monkeypatch, ModuleNotFoundError(name="cryptography.exceptions"))
    monkeypatch.setattr(sys, "argv", ["kicad-mcp-pro", "--version"])
    cli_bootstrap.main()
    captured = capsys.readouterr()
    assert captured.out == f"{__version__}\n"
    assert captured.err == ""


@pytest.mark.parametrize(
    ("manager", "hint"),
    [
        ("uv", "uv tool upgrade --reinstall --no-cache kicad-mcp-pro"),
        ("pipx", "pipx reinstall kicad-mcp-pro"),
        ("unknown", "package manager that installed this launcher"),
    ],
)
def test_broken_runtime_has_stderr_only_recovery(monkeypatch, capsys, manager, hint) -> None:
    _block_server_import(monkeypatch, ModuleNotFoundError(name="cryptography.exceptions"))
    monkeypatch.setattr(sys, "argv", ["kicad-mcp-pro", "doctor"])
    monkeypatch.setattr(cli_bootstrap, "install_manager", lambda: manager)
    with pytest.raises(SystemExit) as error:
        cli_bootstrap.main()
    assert error.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cryptography.exceptions" in captured.err
    assert hint in captured.err


def test_unnamed_import_error(monkeypatch, capsys) -> None:
    _block_server_import(monkeypatch, ImportError("native import failed"))
    monkeypatch.setattr(sys, "argv", ["kicad-mcp-pro"])
    with pytest.raises(SystemExit):
        cli_bootstrap.main()
    assert "unknown" in capsys.readouterr().err


@pytest.mark.parametrize("arguments", [[], ["--help"], ["serve", "--version"], ["doctor"]])
def test_healthy_commands_delegate_unchanged(monkeypatch, capsys, arguments) -> None:
    server = ModuleType("kicad_mcp.server")
    entrypoint = Mock()
    server.main = entrypoint
    monkeypatch.setitem(sys.modules, "kicad_mcp.server", server)
    argv = ["kicad-mcp-pro", *arguments]
    monkeypatch.setattr(sys, "argv", argv)
    cli_bootstrap.main()
    entrypoint.assert_called_once_with()
    assert sys.argv == argv
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory alias and interpreter symlinks")
def test_uv_directory_alias_keeps_interpreter_identity(monkeypatch, tmp_path) -> None:
    real_root = tmp_path / "real"
    real_bin = real_root / "kicad-mcp-pro" / "bin"
    real_bin.mkdir(parents=True)
    alias = tmp_path / "alias"
    alias.symlink_to(real_root, target_is_directory=True)
    interpreter = real_bin / "python"
    interpreter.symlink_to(sys.executable)
    monkeypatch.setenv("UV_TOOL_DIR", str(alias))
    assert cli_bootstrap.install_manager(interpreter) == "uv"
    monkeypatch.setenv("UV_TOOL_DIR", str(real_root))
    assert cli_bootstrap.install_manager(alias / "kicad-mcp-pro/bin/python") == "uv"
    assert cli_bootstrap.install_manager(sys.executable) == "unknown"
