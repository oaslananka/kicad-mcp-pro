"""Native saved/reopened geometry acceptance for the registered pair critics."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace as S

import pytest
from kipy.proto.board.board_types_pb2 import BoardLayer

from kicad_mcp.config import reset_config
from kicad_mcp.server import build_server
from tests.conftest import call_tool_payload, call_tool_text
from tests.integration.test_routing_native_drc_preflight import _run_native_python

_NATIVE_PAIR = """
import json
import pcbnew
import sys
board=pcbnew.BOARD()
board.SetCopperLayerCount(4)
def point(x,y):
    return pcbnew.VECTOR2I(pcbnew.FromMM(x),pcbnew.FromMM(y))
for name in ("USB_DP","USB_DN"):
    board.Add(pcbnew.NETINFO_ITEM(board,name))
for net,a,b in [
    ("USB_DP",(5,5),(10,5)),
    ("USB_DP",(20,5),(25,5)),
    ("USB_DN",(5,6),(15,6)),
]:
    track=pcbnew.PCB_TRACK(board)
    track.SetStart(point(*a))
    track.SetEnd(point(*b))
    track.SetWidth(pcbnew.FromMM(.2))
    track.SetLayer(pcbnew.F_Cu)
    track.SetNetCode(board.FindNet(net).GetNetCode())
    board.Add(track)
assert pcbnew.SaveBoard(sys.argv[1],board)
board=pcbnew.LoadBoard(sys.argv[1])
data=[dict(net=t.GetNetname(),start=[t.GetStart().x,t.GetStart().y],
           end=[t.GetEnd().x,t.GetEnd().y],width=t.GetWidth(),
           layer=t.GetLayerName()) for t in board.GetTracks()]
with open(sys.argv[2],"w",encoding="utf-8") as f:
    json.dump(data,f)
"""


@pytest.mark.anyio
async def test_native_saved_disconnected_pair_is_not_certified(
    sample_project, mock_board, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    if os.environ.get("KICAD_MCP_RUN_ROUTING_NATIVE_PREFLIGHT") != "1":
        pytest.skip("Explicit native KiCad acceptance opt-in required")
    native = Path("C:/Program Files/KiCad/10.0/bin/python.exe")
    if not native.is_file():
        pytest.skip("Pinned KiCad native executable unavailable")
    pcb = sample_project / "demo.kicad_pcb"
    exported = tmp_path / "tracks.json"
    env = os.environ.copy()
    env.update(
        KICAD_CONFIG_HOME=str(tmp_path / "config"), KICAD_DOCUMENTS_HOME=str(tmp_path / "documents")
    )
    _run_native_python(native, _NATIVE_PAIR, pcb, exported, env=env)
    digest = hashlib.sha256(pcb.read_bytes()).hexdigest()
    data = json.loads(exported.read_text(encoding="utf-8"))
    assert len(data) == 3
    assert all(t["layer"] == "F.Cu" for t in data)
    mock_board.get_tracks.return_value = [
        S(
            net=S(name=t["net"]),
            start=S(x_nm=t["start"][0], y_nm=t["start"][1]),
            end=S(x_nm=t["end"][0], y_nm=t["end"][1]),
            width=t["width"],
            layer=BoardLayer.BL_F_Cu,
        )
        for t in data
    ]
    mock_board.get_vias.return_value = []
    monkeypatch.setenv("KICAD_MCP_OPERATING_MODE", "experimental")
    reset_config()
    server = build_server("agent_full")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    for name in ("emc_check_differential_pair_symmetry", "si_check_differential_pair_skew"):
        result = await call_tool_payload(server, name, {"net_p": "USB_DP", "net_n": "USB_DN"})
        assert result["verdict"] == "WARN"
        assert "Disconnected centerline endpoint graph" in result["text"]
    assert hashlib.sha256(pcb.read_bytes()).hexdigest() == digest
