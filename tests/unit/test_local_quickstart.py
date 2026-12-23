"""Local-first quickstart regressions."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from kicad_mcp.server import app
from kicad_mcp.setup import detect_installed_agents, detect_kicad_project_directory


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch, tmp_path) -> None:
    # Path.expanduser() uses HOME/USERPROFILE, not Path.home(); isolate both.
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("APPDATA", str(home / "AppData"))
    monkeypatch.setattr(Path, "home", lambda: home)
    for name in ("OPENCODE", "CLAUDE_CODE", "CURSOR", "VSCODE_MCP", "CODEX", "GEMINI_CLI"):
        monkeypatch.delenv(name, raising=False)


def test_project_detection_is_shallow_and_requires_a_real_kicad_file(tmp_path: Path) -> None:
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "board.kicad_pcb").write_text("(kicad_pcb)", encoding="utf-8")
    assert detect_kicad_project_directory(tmp_path) is None
    assert detect_kicad_project_directory(nested) == nested.resolve()


def test_agent_detection_uses_available_cli_executables(monkeypatch) -> None:
    monkeypatch.setattr(
        "kicad_mcp.setup.shutil.which", lambda name: "/usr/bin/codex" if name == "codex" else None
    )
    monkeypatch.setattr("kicad_mcp.server._detect_client", lambda: None)
    assert detect_installed_agents() == ["codex"]


@pytest.mark.parametrize(
    ("agent", "scope", "opencode_version"),
    [
        ("codex", "user", "2"),
        ("cursor", "project", "2"),
        ("gemini", "project", "2"),
        ("vscode", "project", "2"),
        ("claude-code", "project", "2"),
        ("opencode", "project", "1"),
        ("opencode", "project", "2"),
    ],
)
def test_quickstart_pins_its_own_version_before_saved_stdio_smoke(
    tmp_path: Path, monkeypatch, agent: str, scope: str, opencode_version: str
) -> None:
    """The running CLI's version, not a stale uvx cache entry, is used for the smoke."""
    from kicad_mcp import __version__
    from kicad_mcp.setup import configured_stdio_parameters

    monkeypatch.setenv("KICAD_MCP_OPENCODE_CONFIG_VERSION", opencode_version)
    for module in ("server", "setup"):
        monkeypatch.setattr(
            f"kicad_mcp.{module}.find_program",
            lambda name: "/trusted/uvx" if name in {"uvx", "/trusted/uvx"} else None,
        )
    (tmp_path / "board.kicad_pro").write_text("{}", encoding="utf-8")
    called: list[bool] = []

    async def verify_saved(project: Path, **kwargs: object) -> tuple[bool, str]:
        assert kwargs == {"agent": agent, "scope": scope}
        parameters = configured_stdio_parameters(project, agent=agent, scope=scope)
        assert parameters.command == "/trusted/uvx"
        assert parameters.args[:3] == [
            "--from",
            f"kicad-mcp-pro=={__version__}",
            "kicad-mcp-pro",
        ]
        called.append(True)
        return True, "Version-pinned MCP server connected."

    monkeypatch.setattr("kicad_mcp.setup.run_local_mcp_smoke", verify_saved)
    result = CliRunner().invoke(
        app,
        [
            "quickstart",
            "--agent",
            agent,
            "--project-dir",
            str(tmp_path),
            "--scope",
            scope,
            "--no-skills",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "MCP runtime pinned to" in result.output
    assert "rerun quickstart after upgrading" in result.output
    assert called == [True]


def test_pinned_quickstart_rejects_saved_older_runtime(tmp_path: Path, monkeypatch) -> None:
    from kicad_mcp import __version__
    from kicad_mcp.setup import configured_stdio_parameters, setup_agent

    monkeypatch.setattr("kicad_mcp.setup.find_program", lambda name: "/trusted/uvx")
    setup_agent(
        "cursor",
        str(tmp_path),
        scope="project",
        write=True,
        stdio_command="/trusted/uvx",
        stdio_version=__version__,
    )
    path = tmp_path / ".cursor/mcp.json"
    text = path.read_text()
    assert f"kicad-mcp-pro=={__version__}" in text
    path.write_text(text.replace(f"kicad-mcp-pro=={__version__}", "kicad-mcp-pro==4.26.0"))
    with pytest.raises(ValueError, match="runtime version"):
        configured_stdio_parameters(tmp_path, agent="cursor", scope="project")


def test_quickstart_installs_readonly_and_runs_stdio_smoke(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "board.kicad_pro").write_text("{}", encoding="utf-8")
    installed: list[dict[str, object]] = []
    smoke: list[Path] = []

    def fake_setup_agent(agent: str, **kwargs: object) -> str:
        installed.append({"agent": agent, **kwargs})
        return "✓ Config written to /tmp/cursor-mcp.json"

    async def fake_smoke(project: Path, **kwargs: object) -> tuple[bool, str]:
        assert kwargs == {"agent": "cursor", "scope": "project"}
        smoke.append(project)
        return True, "MCP stdio initialized; kicad_get_server_info succeeded."

    monkeypatch.setattr("kicad_mcp.setup.setup_agent", fake_setup_agent)
    monkeypatch.setattr("kicad_mcp.setup.run_local_mcp_smoke", fake_smoke)

    result = CliRunner().invoke(
        app,
        ["quickstart", "--agent", "cursor", "--project-dir", str(tmp_path)],
    )

    assert result.exit_code == 0, result.output
    assert installed == [
        {
            "agent": "cursor",
            "project_dir": str(tmp_path.resolve()),
            "mode": "readonly",
            "write": True,
            "scope": "project",
            "transport": "stdio",
            "stdio_command": __import__("shutil").which("uvx"),
            "stdio_version": __import__("kicad_mcp").__version__,
        }
    ]
    assert smoke == [tmp_path.resolve()]
    assert "Cloud is not required" in result.output
    assert "MCP launch verified" in result.output
    assert (tmp_path / ".cursor/skills/pcb-design/SKILL.md").is_file()


def test_opencode_quickstart_explains_safe_cli_reload(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KICAD_MCP_OPENCODE_CONFIG_VERSION", "2")
    (tmp_path / "board.kicad_pro").write_text("{}", encoding="utf-8")

    async def fake_smoke(project: Path, **kwargs: object) -> tuple[bool, str]:
        assert project == tmp_path.resolve()
        assert kwargs == {"agent": "opencode", "scope": "project"}
        return True, "Read-only MCP tool discovery succeeded."

    monkeypatch.setattr("kicad_mcp.setup.run_local_mcp_smoke", fake_smoke)
    result = CliRunner().invoke(
        app,
        ["quickstart", "--agent", "opencode", "--project-dir", str(tmp_path), "--no-skills"],
    )

    assert result.exit_code == 0, result.output
    assert (tmp_path / "opencode.json").is_file()
    assert "MCP launch verified" in result.output
    assert "opencode reload" in result.output
    assert "opencode mcp list" in result.output
    assert result.output.index("opencode mcp list") < result.output.index("opencode reload")
    assert "Cloud remains optional" in result.output


def test_opencode_v1_quickstart_does_not_offer_v2_reload(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("KICAD_MCP_OPENCODE_CONFIG_VERSION", "1")
    (tmp_path / "board.kicad_pro").write_text("{}", encoding="utf-8")

    async def fake_smoke(project: Path, **kwargs: object) -> tuple[bool, str]:
        return True, "Read-only MCP tool discovery succeeded."

    monkeypatch.setattr("kicad_mcp.setup.run_local_mcp_smoke", fake_smoke)
    result = CliRunner().invoke(
        app,
        ["quickstart", "--agent", "opencode", "--project-dir", str(tmp_path), "--no-skills"],
    )
    assert result.exit_code == 0, result.output
    config = json.loads((tmp_path / "opencode.json").read_text())
    entry = config["mcp"]["kicad"]
    from kicad_mcp import __version__

    assert entry["command"][1:] == [
        "--from",
        f"kicad-mcp-pro=={__version__}",
        "kicad-mcp-pro",
    ]
    assert "args" not in entry
    from kicad_mcp.setup import configured_stdio_parameters

    parameters = configured_stdio_parameters(tmp_path.resolve(), agent="opencode", scope="project")
    assert parameters.args == [
        "--from",
        f"kicad-mcp-pro=={__version__}",
        "kicad-mcp-pro",
    ]
    assert parameters.env["KICAD_MCP_OPERATING_MODE"] == "readonly"
    assert "MCP launch verified" in result.output
    assert "opencode reload" not in result.output


def test_quickstart_rejects_non_project_without_writing(tmp_path: Path, monkeypatch) -> None:
    def fail_if_called(*args: object, **kwargs: object) -> str:
        raise AssertionError("must not write configuration for an invalid project")

    monkeypatch.setattr("kicad_mcp.setup.setup_agent", fail_if_called)
    result = CliRunner().invoke(
        app,
        ["quickstart", "--agent", "cursor", "--project-dir", str(tmp_path)],
    )

    assert result.exit_code == 2
    assert "does not contain a KiCad project" in result.output


def test_quickstart_rejects_remote_only_agent(tmp_path: Path) -> None:
    (tmp_path / "board.kicad_pro").write_text("{}", encoding="utf-8")
    result = CliRunner().invoke(
        app,
        ["quickstart", "--agent", "chatgpt", "--project-dir", str(tmp_path)],
    )

    assert result.exit_code == 2
    assert "supported local agent" in result.output


def test_agent_detection_prefers_embedded_agent_environment(monkeypatch) -> None:
    monkeypatch.setattr("kicad_mcp.setup.shutil.which", lambda _: None)
    monkeypatch.setenv("CODEX", "1")
    assert detect_installed_agents() == ["codex"]


def test_missing_uvx_never_writes_config_or_reports_ready(tmp_path, monkeypatch) -> None:
    (tmp_path / "board.kicad_pro").write_text("{}")
    monkeypatch.setattr("kicad_mcp.server.find_program", lambda _: None)
    result = CliRunner().invoke(
        app, ["quickstart", "--agent", "cursor", "--project-dir", str(tmp_path)]
    )
    assert result.exit_code == 1
    assert "uv" in result.output
    assert not (tmp_path / ".cursor").exists()


@pytest.mark.anyio
async def test_saved_launcher_failure_cannot_be_hidden_by_current_python(
    tmp_path, monkeypatch
) -> None:
    from kicad_mcp import __version__
    from kicad_mcp.setup import run_local_mcp_smoke, setup_agent

    setup_agent("cursor", str(tmp_path), write=True, scope="project", stdio_version=__version__)
    monkeypatch.setattr("kicad_mcp.setup.find_program", lambda _: None)
    ok, message = await run_local_mcp_smoke(tmp_path, agent="cursor", scope="project")
    assert not ok
    assert "uvx" in message


@pytest.mark.parametrize(
    "agent", ["codex", "cursor", "vscode", "opencode", "gemini", "claude-code"]
)
def test_saved_stdio_parameters_match_each_native_config(tmp_path, monkeypatch, agent) -> None:
    from kicad_mcp.setup import AGENTS, configured_stdio_parameters, setup_agent

    monkeypatch.setattr("kicad_mcp.setup.find_program", lambda _: "/trusted/uvx")
    scope = "project" if "project" in AGENTS[agent].supports_scope else "user"
    setup_agent(agent, str(tmp_path), write=True, scope=scope, stdio_command="/trusted/uvx")
    parameters = configured_stdio_parameters(tmp_path, agent=agent, scope=scope)
    assert parameters.command == "/trusted/uvx"
    assert parameters.args[0] == "kicad-mcp-pro"
    assert parameters.env["KICAD_MCP_PROJECT_DIR"] == str(tmp_path)
    assert parameters.env["KICAD_MCP_OPERATING_MODE"] == "readonly"
    assert parameters.env["KICAD_MCP_TRANSPORT"] == "stdio"
    assert parameters.cwd == str(tmp_path)


def test_smoke_refuses_changed_saved_launcher(tmp_path) -> None:
    import json

    from kicad_mcp.setup import configured_stdio_parameters, setup_agent

    setup_agent("cursor", str(tmp_path), write=True, scope="project")
    path = tmp_path / ".cursor/mcp.json"
    config = json.loads(path.read_text())
    config["mcpServers"]["kicad"]["command"] = "unexpected-command"
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError, match="saved|changed|match"):
        configured_stdio_parameters(tmp_path, agent="cursor", scope="project")


def test_conflicting_skill_fails_before_config_write(tmp_path) -> None:
    (tmp_path / "board.kicad_pro").write_text("{}")
    existing = tmp_path / ".cursor/skills/pcb-design/SKILL.md"
    existing.parent.mkdir(parents=True)
    existing.write_text("My review")
    result = CliRunner().invoke(
        app, ["quickstart", "--agent", "cursor", "--project-dir", str(tmp_path)]
    )
    assert result.exit_code == 1
    assert "--no-skills" in result.output
    assert not (tmp_path / ".cursor/mcp.json").exists()
    assert existing.read_text() == "My review"


def test_no_skills_preserves_existing_skill_and_reports_verification_limit(
    tmp_path, monkeypatch
) -> None:
    (tmp_path / "board.kicad_pro").write_text("{}")
    existing = tmp_path / ".cursor/skills/pcb-design/SKILL.md"
    existing.parent.mkdir(parents=True)
    existing.write_text("My review")

    async def smoke(project, **kwargs: object) -> None:
        return True, "Verified saved launch command"

    monkeypatch.setattr("kicad_mcp.setup.run_local_mcp_smoke", smoke)
    result = CliRunner().invoke(
        app, ["quickstart", "--agent", "cursor", "--project-dir", str(tmp_path), "--no-skills"]
    )
    assert result.exit_code == 0, result.output
    assert existing.read_text() == "My review"
    assert "MCP launch verified" in result.output
    assert "actual agent" in result.output


def test_smoke_failure_reports_saved_config_without_installing_skills(
    tmp_path, monkeypatch
) -> None:
    (tmp_path / "board.kicad_pro").write_text("{}")

    async def smoke(project, **kwargs: object) -> None:
        return False, "Saved launcher failed"

    monkeypatch.setattr("kicad_mcp.setup.run_local_mcp_smoke", smoke)
    result = CliRunner().invoke(
        app, ["quickstart", "--agent", "cursor", "--project-dir", str(tmp_path)]
    )
    assert result.exit_code == 1
    assert "saved" in result.output
    assert (tmp_path / ".cursor/mcp.json").is_file()
    assert not (tmp_path / ".cursor/skills").exists()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "behavior",
    [
        "ok",
        "unpinned",
        "wrong-name",
        "wrong-version",
        "wrong-info-name",
        "wrong-info-version",
        "wrong-mode",
        "wrong-transport",
        "unstructured",
        "missing-tool",
        "unexpected-write-tool",
        "unexpected-unknown-tool",
        "duplicate-tool",
        "full-default-profile",
        "tool-error",
        "empty",
        "transport-error",
    ],
)
async def test_smoke_checks_protocol_outcomes_from_saved_launch(
    tmp_path, monkeypatch, behavior
) -> None:
    from kicad_mcp import __version__
    from kicad_mcp.setup import run_local_mcp_smoke, setup_agent

    setup_agent(
        "cursor",
        str(tmp_path),
        write=True,
        scope="project",
        stdio_version=None if behavior == "unpinned" else __version__,
    )
    monkeypatch.setattr("kicad_mcp.setup.find_program", lambda _: "/trusted/uvx")

    observed: list[str] = []

    @asynccontextmanager
    async def transport(parameters):
        observed.append("launch")
        assert parameters.command == "/trusted/uvx"
        yield (object(), object())

    class Session:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def __aenter__(self) -> Session:
            return self

        async def __aexit__(self, *args: object) -> None:
            pass

        async def initialize(self):
            if behavior == "transport-error":
                raise RuntimeError("PRIVATE_TOKEN_DO_NOT_PRINT")
            return SimpleNamespace(
                server_info=SimpleNamespace(
                    name="PRIVATE_TOKEN_DO_NOT_PRINT"
                    if behavior == "wrong-name"
                    else "kicad-mcp-pro",
                    version="0.0.1" if behavior == "wrong-version" else __version__,
                )
            )

        async def list_tools(self):
            observed.append("list")
            if behavior == "missing-tool":
                names = []
            elif behavior == "unexpected-write-tool":
                names = ["kicad_get_server_info", "pcb_delete_items"]
            elif behavior == "unexpected-unknown-tool":
                names = ["kicad_get_server_info", "unreviewed_vendor_tool"]
            elif behavior == "duplicate-tool":
                names = ["kicad_get_server_info", "kicad_get_server_info"]
            elif behavior == "full-default-profile":
                from kicad_mcp.tools.router import tools_for_profile

                names = list(tools_for_profile("default"))
            else:
                names = ["kicad_get_server_info"]
            return SimpleNamespace(tools=[SimpleNamespace(name=name) for name in names])

        async def call_tool(self, name, arguments):
            observed.append("call")
            assert name == "kicad_get_server_info"
            assert arguments == {}
            info = {
                "server": "other" if behavior == "wrong-info-name" else "kicad-mcp-pro",
                "version": "0.0.1" if behavior == "wrong-info-version" else __version__,
                "operatingMode": {"active": "write" if behavior == "wrong-mode" else "readonly"},
                "transport": {"type": "sse" if behavior == "wrong-transport" else "stdio"},
            }
            return SimpleNamespace(
                is_error=behavior == "tool-error",
                content=[] if behavior == "empty" else [object()],
                structured_content=None if behavior == "unstructured" else info,
            )

    monkeypatch.setattr("mcp.client.stdio.stdio_client", transport)
    monkeypatch.setattr("mcp.ClientSession", Session)
    ok, message = await run_local_mcp_smoke(tmp_path, agent="cursor", scope="project")
    assert ok == (behavior in {"ok", "full-default-profile"})
    assert "PRIVATE_TOKEN" not in message
    if behavior in {"unexpected-write-tool", "unexpected-unknown-tool", "duplicate-tool"}:
        assert observed == ["launch", "list"]
        assert "unexpected" in message.lower() or "duplicate" in message.lower()
    elif behavior == "unpinned":
        assert not observed
        assert "pin" in message.lower()
    elif behavior in {"wrong-name", "wrong-version"}:
        assert observed == ["launch"]
        assert "identity" in message.lower()


def test_skill_cli_install_status_and_remove(tmp_path) -> None:
    arguments = ["--agent", "cursor", "--project-dir", str(tmp_path)]
    runner = CliRunner()
    installed = runner.invoke(app, ["skills", "install", *arguments])
    assert installed.exit_code == 0, installed.output
    status = runner.invoke(app, ["skills", "status", *arguments])
    assert status.exit_code == 0, status.output
    assert "7/7" in status.output
    removed = runner.invoke(app, ["skills", "remove", *arguments])
    assert removed.exit_code == 0, removed.output
    assert "Removed 7" in removed.output


@pytest.mark.parametrize(
    "arguments",
    [
        ["unknown", "--agent", "cursor"],
        ["install", "--agent", "chatgpt"],
        ["install", "--agent", "claude-desktop"],
        ["install", "--agent", "cursor", "--scope", "global"],
    ],
)
def test_skill_cli_rejects_invalid_selection(arguments) -> None:
    assert CliRunner().invoke(app, ["skills", *arguments]).exit_code != 0


@pytest.mark.parametrize("detected", [[], ["cursor"], ["cursor", "codex"]])
def test_quickstart_selects_or_prompts_for_detected_agent(tmp_path, monkeypatch, detected) -> None:
    (tmp_path / "board.kicad_pro").write_text("{}")
    monkeypatch.setattr("kicad_mcp.setup.detect_installed_agents", lambda: detected)

    async def smoke(project, **kwargs: object):
        return True, "Launch checked"

    monkeypatch.setattr("kicad_mcp.setup.run_local_mcp_smoke", smoke)
    result = CliRunner().invoke(
        app, ["quickstart", "--project-dir", str(tmp_path)], input="cursor\n"
    )
    assert result.exit_code == 0, result.output
    assert "Agent: cursor" in result.output


@pytest.mark.parametrize("valid", [True, False])
def test_quickstart_prompts_for_missing_project(tmp_path, monkeypatch, valid) -> None:
    monkeypatch.chdir(tmp_path)
    project = tmp_path / "chosen"
    project.mkdir()
    if valid:
        (project / "board.kicad_pro").write_text("{}")

    async def smoke(project, **kwargs: object):
        return True, "Launch checked"

    monkeypatch.setattr("kicad_mcp.setup.run_local_mcp_smoke", smoke)
    result = CliRunner().invoke(app, ["quickstart", "--agent", "cursor"], input=str(project) + "\n")
    assert result.exit_code == (0 if valid else 2), result.output


def test_quickstart_rejects_invalid_scope_before_writing(tmp_path) -> None:
    (tmp_path / "board.kicad_pro").write_text("{}")
    result = CliRunner().invoke(
        app,
        ["quickstart", "--agent", "cursor", "--project-dir", str(tmp_path), "--scope", "invalid"],
    )
    assert result.exit_code == 2
    assert not (tmp_path / ".cursor").exists()
