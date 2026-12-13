"""The explicit native FreeRouting runtime must not alter legacy mode selection."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp.utils.freerouting import FreeRoutingRunner


@pytest.mark.parametrize("diagnostic", [False, True])
def test_native_cli_routes_before_optional_diagnostic(
    sample_project, monkeypatch, diagnostic
) -> None:
    cli = sample_project.parent / "trusted" / "freerouting-cli.exe"
    cli.parent.mkdir()
    cli.write_bytes(b"synthetic executable")
    monkeypatch.setenv("KICAD_MCP_FREEROUTING_CLI", str(cli))
    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting._resolve_launcher",
        lambda name: str(cli) if name == str(cli) else None,
    )
    dsn = sample_project / "input.dsn"
    dsn.write_text("(pcb (net GND))", encoding="utf-8")
    ses = sample_project / "output.ses"
    report = sample_project / "report.json"
    commands = []

    def run(cmd, **kwargs: object):
        commands.append(cmd)
        assert cmd[0] == str(cli)
        if "-do" in cmd:
            assert cmd[cmd.index("-inc") + 1] == "Power,Clock"
        if "-do" in cmd:
            assert "-drc" not in cmd
            assert "--router.autorouter.max_passes=3" in cmd
            assert "--router.max_threads=1" in cmd
            Path(cmd[cmd.index("-do") + 1]).write_bytes(b"fresh session")
        else:
            assert "-drc" in cmd
            input_arg = cmd[cmd.index("-de") + 1]
            assert input_arg.startswith(str(dsn) + "+")
            assert Path(input_arg.split("+", 1)[1]).read_bytes() == b"fresh session"
            Path(cmd[cmd.index("-drc") + 1]).write_text("{}", encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("kicad_mcp.utils.freerouting.subprocess.run", run)
    result = FreeRoutingRunner().run_freerouting(
        dsn,
        ses,
        use_docker=False,
        max_passes=3,
        thread_count=1,
        net_classes_to_ignore=["Power", "Clock", "Power"],
        drc_report_path=report if diagnostic else None,
    )
    assert result.mode == "native"
    assert ses.read_bytes() == b"fresh session"
    assert len(commands) == (2 if diagnostic else 1)
    assert report.exists() == diagnostic
    if diagnostic:
        assert report.read_text(encoding="utf-8") == "{}"


@pytest.mark.parametrize("kind", ["relative", "project", "missing"])
def test_native_cli_rejects_untrusted_executable(sample_project, monkeypatch, kind) -> None:
    cli = sample_project / "freerouting-cli.exe"
    if kind == "project":
        cli.write_bytes(b"not a trusted executable")
        cli.chmod(0o755)
    elif kind == "relative":
        cli = Path("freerouting-cli")
    else:
        cli = sample_project.parent / "missing.exe"
    monkeypatch.setenv("KICAD_MCP_FREEROUTING_CLI", str(cli))
    dsn = sample_project / "input.dsn"
    dsn.write_text("(pcb (net GND))", encoding="utf-8")
    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting.subprocess.run",
        lambda *args, **kwargs: pytest.fail("untrusted executable must not start"),
    )
    with pytest.raises(RuntimeError, match="trusted absolute executable"):
        FreeRoutingRunner().run_freerouting(dsn, sample_project / "output.ses", use_docker=False)


@pytest.mark.parametrize("failure", ["missing", "nonzero", "invalid", "array"])
def test_native_diagnostic_failure_preserves_previous_outputs(
    sample_project, monkeypatch, failure
) -> None:
    cli = sample_project.parent / "trusted-cli.exe"
    monkeypatch.setenv("KICAD_MCP_FREEROUTING_CLI", str(cli))
    monkeypatch.setattr("kicad_mcp.utils.freerouting._resolve_launcher", lambda name: str(cli))
    dsn = sample_project / "input.dsn"
    dsn.write_text("(pcb (net GND))", encoding="utf-8")
    ses = sample_project / "output.ses"
    ses.write_bytes(b"previous SES")
    report = sample_project / "report.json"
    report.write_bytes(b'{"previous":true}')
    before = set(sample_project.iterdir())

    def run(cmd, **kwargs: object):
        if "-do" in cmd:
            Path(cmd[cmd.index("-do") + 1]).write_bytes(b"fresh session")
        else:
            target = Path(cmd[cmd.index("-drc") + 1])
            if failure == "nonzero":
                return SimpleNamespace(returncode=1, stdout="", stderr="")
            if failure == "invalid":
                target.write_text("invalid", encoding="utf-8")
            if failure == "array":
                target.write_text("[]", encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("kicad_mcp.utils.freerouting.subprocess.run", run)
    with pytest.raises(RuntimeError, match="diagnostic"):
        FreeRoutingRunner().run_freerouting(dsn, ses, use_docker=False, drc_report_path=report)
    assert ses.read_bytes() == b"previous SES"
    assert report.read_bytes() == b'{"previous":true}'
    assert set(sample_project.iterdir()) == before


@pytest.mark.parametrize("use_docker", [False, True])
def test_existing_jar_or_docker_configuration_keeps_priority(
    sample_project, monkeypatch, use_docker
) -> None:
    cli = sample_project.parent / "trusted-cli.exe"
    jar = sample_project.parent / "configured.jar"
    jar.write_bytes(b"test jar")
    monkeypatch.setenv("KICAD_MCP_FREEROUTING_CLI", str(cli))
    monkeypatch.setenv("KICAD_MCP_FREEROUTING_JAR", str(jar))
    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting._resolve_launcher",
        lambda name: str(sample_project.parent / name),
    )
    dsn = sample_project / "input.dsn"
    dsn.write_text("(pcb (net GND))", encoding="utf-8")

    def run(cmd, **kwargs: object):
        target = Path(cmd[cmd.index("-do") + 1])
        if use_docker:
            target = Path(cmd[cmd.index("-v") + 1].rsplit(":/work", 1)[0]) / target
        target.write_bytes(b"fresh session")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("kicad_mcp.utils.freerouting.subprocess.run", run)
    result = FreeRoutingRunner().run_freerouting(
        dsn, sample_project / "output.ses", use_docker=use_docker
    )
    assert result.mode == ("docker" if use_docker else "jar")


@pytest.mark.parametrize("kind", ["dsn", "extension", "plus"])
def test_native_rejects_ambiguous_artifacts_before_start(sample_project, monkeypatch, kind) -> None:
    cli = sample_project.parent / "trusted-cli.exe"
    monkeypatch.setenv("KICAD_MCP_FREEROUTING_CLI", str(cli))
    dsn = sample_project / ("input+other.dsn" if kind == "plus" else "input.dsn")
    dsn.write_text("(pcb (net GND))", encoding="utf-8")
    report = dsn if kind == "dsn" else sample_project / "report.kicad_pcb"
    if kind == "plus":
        report = sample_project / "report.json"
    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting.subprocess.run",
        lambda *args, **kwargs: pytest.fail("invalid artifacts must not start the process"),
    )
    with pytest.raises(ValueError):
        FreeRoutingRunner().run_freerouting(
            dsn, sample_project / "output.ses", use_docker=False, drc_report_path=report
        )
    assert dsn.read_text(encoding="utf-8") == "(pcb (net GND))"


@pytest.mark.parametrize("failure", ["missing_executable", "budget_exhausted", "redirected_output"])
def test_native_cli_failure_at_execution_boundary(sample_project, monkeypatch, failure) -> None:
    cli = sample_project.parent / "trusted-cli.exe"
    monkeypatch.setenv("KICAD_MCP_FREEROUTING_CLI", str(cli))
    monkeypatch.setattr("kicad_mcp.utils.freerouting._resolve_launcher", lambda name: str(cli))
    dsn = sample_project / "input.dsn"
    dsn.write_text("(pcb (net GND))", encoding="utf-8")
    ses = sample_project / "output.ses"
    ses.write_bytes(b"previous session")
    report = sample_project / "report.json"
    report.write_bytes(b'{"previous":true}')
    sentinel = sample_project / "sentinel.ses"
    sentinel.write_bytes(b"sentinel")
    calls = []

    def run(cmd, **kwargs: object):
        calls.append(cmd)
        assert "-do" in cmd
        if failure == "missing_executable":
            raise FileNotFoundError("executable removed")
        Path(cmd[cmd.index("-do") + 1]).write_bytes(b"fresh session")
        if failure == "redirected_output":
            ses.unlink()
            try:
                ses.symlink_to(sentinel)
            except OSError:
                pytest.skip("filesystem does not support symlinks")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("kicad_mcp.utils.freerouting.subprocess.run", run)
    if failure == "budget_exhausted":
        ticks = iter([10.0, 12.0])
        monkeypatch.setattr("kicad_mcp.utils.freerouting.time.perf_counter", lambda: next(ticks))
    errors = {
        "missing_executable": "could not be started",
        "budget_exhausted": "timed out before the engine diagnostic",
        "redirected_output": "output path changed",
    }
    with pytest.raises(RuntimeError, match=errors[failure]):
        FreeRoutingRunner().run_freerouting(
            dsn,
            ses,
            use_docker=False,
            timeout=1,
            drc_report_path=report if failure == "budget_exhausted" else None,
        )
    assert len(calls) == 1
    assert report.read_bytes() == b'{"previous":true}'
    assert sentinel.read_bytes() == b"sentinel"
    if failure == "redirected_output":
        assert ses.is_symlink()
    else:
        assert ses.read_bytes() == b"previous session"
    assert not list(sample_project.glob(".freerouting-*"))
