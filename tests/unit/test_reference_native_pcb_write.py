"""No real user editor or provider is exercised in these contract tests."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import reference_native_pcb_write as proof


@pytest.mark.parametrize("pid,uid", [(12, 1000), (11, 1001)])
def test_wrong_peer_rejected(pid: int, uid: int) -> None:
    with pytest.raises(proof.NativeWriteError, match="peer"):
        proof.require_peer_identity((pid, uid, 0), expected_pid=11, expected_uid=1000)


def test_same_basename_in_wrong_project_rejected() -> None:
    board = Mock(name="board")
    board.name = "fixture.kicad_pcb"
    board.get_project.return_value.path = "/elsewhere"
    with pytest.raises(proof.NativeWriteError, match="identity"):
        proof.require_board_identity(board, Path("/work/project/fixture.kicad_pcb"))


def test_track_geometry_is_exact() -> None:
    assert proof.saved_track_matches([[10000000, 10000000, 20000000, 10000000, 250000, "F.Cu"]])
    assert not proof.saved_track_matches([])
    assert not proof.saved_track_matches([[10000000, 10000000, 20000000, 10000000, 260000, "F.Cu"]])
    assert not proof.saved_track_matches(
        [[10000000, 10000000, 20000000, 10000000, 250000, "F.Cu"]] * 2
    )


def test_write_proof_refuses_host_before_native_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import qualify_reference_native_gui as launcher

    monkeypatch.setattr(launcher, "_private_mounts", lambda **_: False)
    run = Mock()
    monkeypatch.setattr(proof.asyncio, "run", run)
    with pytest.raises(proof.NativeWriteError, match="boundary"):
        proof.verify_write(
            Path("/unreviewed/api.sock"), 11, Path("/work/project/fixture.kicad_pcb")
        )
    run.assert_not_called()
