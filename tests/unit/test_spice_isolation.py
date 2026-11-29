from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp.utils import spice_isolation as iso


@pytest.fixture
def staged(tmp_path: Path) -> tuple[Path, Path, Path, tuple[Path, ...]]:
    snapshot = tmp_path / "input"
    snapshot.mkdir()
    stage = tmp_path / "stage"
    stage.mkdir()
    deck = stage / "op.cir"
    deck.write_text("fixture")
    cli = tmp_path / "ngspice"
    cli.write_bytes(b"\x7fELF")
    reports = tuple(deck.with_suffix(s) for s in (".log", ".raw", ".data"))
    return cli, snapshot, deck, reports


def test_missing_isolation_tool_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(iso.platform, "system", lambda: "Linux")
    monkeypatch.setattr(iso.os, "access", lambda *_: False)
    with pytest.raises(RuntimeError, match="requires executable"):
        iso._require_linux_tools()


@pytest.mark.parametrize(
    "fault",
    [
        "relative",
        "overlap",
        "missing_deck",
        "prior_report",
        "wrong_reports",
        "timeout",
        "not_elf",
        "relative_cli",
        "noncanonical_cli",
        "directory_cli",
    ],
)
def test_invalid_isolation_inputs_never_launch(
    staged: tuple[Path, Path, Path, tuple[Path, ...]],
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    cli, snapshot, deck, reports = staged
    monkeypatch.setattr(iso, "_require_linux_tools", lambda: None)
    monkeypatch.setattr(iso.subprocess, "run", lambda *_a, **_kw: pytest.fail("Invalid run"))
    timeout = 10.0
    if fault == "relative":
        snapshot = Path("relative")
    elif fault == "overlap":
        snapshot = deck.parent
    elif fault == "missing_deck":
        deck.unlink()
    elif fault == "prior_report":
        reports[0].touch()
    elif fault == "wrong_reports":
        reports = reports[:2]
    elif fault == "timeout":
        timeout = float("nan")
    elif fault == "relative_cli":
        cli = Path(cli.name)
    elif fault == "noncanonical_cli":
        cli = cli.parent / ".." / cli.parent.name / cli.name
    elif fault == "directory_cli":
        cli = cli.parent
    else:
        cli.write_bytes(b"not executable")
    with pytest.raises(ValueError, match="Linux isolation"):
        iso.run_linux_isolated(cli, snapshot, deck, reports, timeout)


@pytest.mark.parametrize("returncode", [0, 1])
def test_isolated_command_uses_only_fixed_report_binds_and_bounded_diagnostics(
    staged: tuple[Path, Path, Path, tuple[Path, ...]],
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
) -> None:
    cli, snapshot, deck, reports = staged
    monkeypatch.setattr(iso, "_require_linux_tools", lambda: None)

    def run(command: list[str], **kwargs: object) -> SimpleNamespace:
        assert command[:4] == ["/usr/bin/timeout", "--kill-after=1s", "10s", "/usr/bin/bwrap"]
        assert "--unshare-all" in command
        assert "--remount-ro" in command
        assert "--clearenv" in command
        assert command[-6:] == ["/opt/ngspice", "-n", "-b", "-o", str(reports[0]), str(deck)]
        assert command[-7] == "--"
        assert command.count("--bind") == 3
        for path in reports:
            i = command.index(str(path), command.index("--bind"))
            assert command[i - 1] == "--bind"
            assert command[i + 1] == str(path)
        assert kwargs["shell"] is False
        assert kwargs["env"] == {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        assert kwargs["timeout"] == 15
        reports[0].write_text("x" * 8192)
        reports[2].write_text("fresh")
        return SimpleNamespace(returncode=returncode)

    monkeypatch.setattr(iso.subprocess, "run", run)
    result = iso.run_linux_isolated(cli, snapshot, deck, reports, 120)
    assert isinstance(result, iso.IsolatedSpiceResult)
    assert result.returncode == returncode
    assert result.stdout == ""
    assert len(result.stderr) == (4096 if returncode else 0)
    assert not reports[1].exists()
    assert reports[2].read_text() == "fresh"
