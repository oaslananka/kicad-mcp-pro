"""Router output must belong to the current invocation, not a previous session."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp.utils import freerouting
from kicad_mcp.utils.freerouting import FreeRoutingRunner


@pytest.mark.parametrize("use_docker", [False, True], ids=["jar", "docker"])
@pytest.mark.parametrize(
    "scenario", ["missing", "empty", "nonzero", "timeout", "identical", "concurrent"]
)
def test_router_only_publishes_fresh_session(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch, use_docker: bool, scenario: str
) -> None:
    dsn = sample_project / "board.dsn"
    dsn.write_text("(pcb (net GND))", encoding="utf-8")
    ses = sample_project / "board.ses"
    ses.write_bytes(b"previous session")
    jar = sample_project / "router.jar"
    jar.write_bytes(b"test jar")
    before = set(sample_project.iterdir())
    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting._resolve_launcher",
        lambda name: str(Path.home() / "trusted-bin" / name),
    )

    def run(cmd, **kwargs: object):
        output = Path(cmd[cmd.index("-do") + 1])
        if use_docker:
            output = Path(cmd[cmd.index("-v") + 1].rsplit(":/work", 1)[0]) / output
        if scenario == "timeout":
            raise freerouting.subprocess.TimeoutExpired("freerouting-test", kwargs["timeout"])
        if scenario == "empty":
            output.write_bytes(b"")
        if scenario in {"identical", "nonzero", "concurrent"}:
            output.write_bytes(b"partial" if scenario == "nonzero" else b"previous session")
        if scenario == "concurrent":
            ses.write_bytes(b"external edit")
        return SimpleNamespace(returncode=1 if scenario == "nonzero" else 0, stdout="", stderr="")

    monkeypatch.setattr("kicad_mcp.utils.freerouting.subprocess.run", run)
    runner = FreeRoutingRunner()
    args = dict(use_docker=use_docker, freerouting_jar_path=jar)
    if scenario in {"missing", "empty", "timeout", "concurrent"}:
        with pytest.raises(RuntimeError):
            runner.run_freerouting(dsn, ses, **args)
    else:
        result = runner.run_freerouting(dsn, ses, **args)
        assert result.returncode == (1 if scenario == "nonzero" else 0)
        assert result.output_ses == ses.resolve()
    assert ses.read_bytes() == (
        b"external edit" if scenario == "concurrent" else b"previous session"
    )
    assert set(sample_project.iterdir()) == before


@pytest.mark.parametrize("concurrent", [False, True])
def test_new_session_creation_does_not_clobber_concurrent_file(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch, concurrent: bool
) -> None:
    dsn = sample_project / "board.dsn"
    dsn.write_text("(pcb (net GND))", encoding="utf-8")
    ses = sample_project / "board.ses"
    jar = sample_project / "router.jar"
    jar.write_bytes(b"test jar")
    before = set(sample_project.iterdir())
    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting._resolve_launcher",
        lambda name: str(Path.home() / "trusted-bin" / name),
    )

    def run(cmd, **kwargs: object):
        staged = Path(cmd[cmd.index("-do") + 1])
        assert staged != ses
        assert not staged.exists()
        staged.write_bytes(b"fresh")
        if concurrent:
            ses.write_bytes(b"external creation")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("kicad_mcp.utils.freerouting.subprocess.run", run)
    runner = FreeRoutingRunner()
    if concurrent:
        with pytest.raises(RuntimeError, match="publish the fresh SES"):
            runner.run_freerouting(dsn, ses, use_docker=False, freerouting_jar_path=jar)
    else:
        assert (
            runner.run_freerouting(dsn, ses, use_docker=False, freerouting_jar_path=jar).returncode
            == 0
        )
    assert ses.read_bytes() == (b"external creation" if concurrent else b"fresh")
    assert set(sample_project.iterdir()) == before | {ses}


@pytest.mark.parametrize("alias", ["input", "filtered", "diagnostic", "hardlink"])
def test_session_alias_is_refused_before_other_artifact_changes(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch, alias: str
) -> None:
    dsn = sample_project / "board.dsn"
    dsn.write_text("(pcb (network (net GND (pins R1-1 R2-1))))", encoding="utf-8")
    output = sample_project / "board.ses"
    drc = sample_project / "diagnostic.json"
    if alias == "input":
        output = dsn
    elif alias == "filtered":
        output = sample_project / "board.excluded.dsn"
    elif alias == "diagnostic":
        drc = output
    else:
        output.write_bytes(b"previous session")
        try:
            drc.hardlink_to(output)
        except OSError:
            pytest.skip("filesystem does not support hard links")
    if output != dsn:
        output.write_bytes(b"previous session")
    before = output.read_bytes()
    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting.subprocess.run",
        lambda *args, **kwargs: pytest.fail("alias must be rejected before the process"),
    )
    with pytest.raises(ValueError, match="SES destination must differ"):
        FreeRoutingRunner().run_freerouting(dsn, output, exclude_nets=["GND"], drc_report_path=drc)
    assert output.read_bytes() == before


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "directory"])
def test_router_output_must_be_independent_regular_file(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    dsn = sample_project / "board.dsn"
    dsn.write_text("(pcb (net GND))", encoding="utf-8")
    ses = sample_project / "board.ses"
    ses.write_bytes(b"old session")
    jar = sample_project / "router.jar"
    jar.write_bytes(b"test jar")
    before = set(sample_project.iterdir())
    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting._resolve_launcher",
        lambda name: str(Path.home() / "trusted-bin" / name),
    )

    def run(cmd, **kwargs: object):
        staged = Path(cmd[cmd.index("-do") + 1])
        if kind == "directory":
            staged.mkdir()
        else:
            try:
                if kind == "symlink":
                    staged.symlink_to(ses)
                else:
                    staged.hardlink_to(ses)
            except OSError:
                pytest.skip("filesystem does not support requested link")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("kicad_mcp.utils.freerouting.subprocess.run", run)
    with pytest.raises(RuntimeError, match="fresh nonempty SES"):
        FreeRoutingRunner().run_freerouting(dsn, ses, use_docker=False, freerouting_jar_path=jar)
    assert ses.read_bytes() == b"old session"
    assert set(sample_project.iterdir()) == before
