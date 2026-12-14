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
from tests.integration.test_routing_native_drc_preflight import (
    _run_native_python,
)
from tests.integration.test_routing_native_drc_preflight import (
    native_toolchain as native_toolchain,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("KICAD_MCP_RUN_ROUTING_NATIVE_PREFLIGHT") != "1",
    reason="Explicit native KiCad acceptance opt-in required",
)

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
collision = sys.argv[3] == "collision"
if collision:
    board.Add(pcbnew.NETINFO_ITEM(board,"usb_dp"))
    fp=pcbnew.FOOTPRINT(board)
    fp.SetReference("TP1")
    fp.SetPosition(point(20,20))
    board.Add(fp)
    pad=pcbnew.PAD(fp)
    pad.SetNumber("1")
    pad.SetPosition(point(20,20))
    pad.SetSize(point(1,1))
    pad.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
    pad.SetLayerSet(pad.SMDMask())
    pad.SetNetCode(board.FindNet("usb_dp").GetNetCode())
    fp.Add(pad)
positive = (
    [("USB_DP",(5,5),(15,5))]
    if collision
    else [("USB_DP",(5,5),(10,5)),("USB_DP",(20,5),(25,5))]
)
for net,a,b in positive+[("USB_DN",(5,6),(15,6))]:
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
    json.dump({"tracks":data,"nets":sorted(str(n) for n in board.GetNetsByName().keys())},f)
"""


@pytest.mark.anyio
@pytest.mark.parametrize("scenario", ["disconnected", "collision"])
async def test_native_saved_pair_incomplete_evidence_is_not_certified(
    sample_project,
    mock_board,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    scenario: str,
    native_toolchain: tuple[Path, Path],
) -> None:
    _, native = native_toolchain
    pcb = sample_project / "demo.kicad_pcb"
    exported = tmp_path / "tracks.json"
    env = os.environ.copy()
    env.update(
        KICAD_CONFIG_HOME=str(tmp_path / "config"), KICAD_DOCUMENTS_HOME=str(tmp_path / "documents")
    )
    _run_native_python(native, _NATIVE_PAIR, pcb, exported, scenario, env=env)
    digest = hashlib.sha256(pcb.read_bytes()).hexdigest()
    evidence = json.loads(exported.read_text(encoding="utf-8"))
    data = evidence["tracks"]
    assert len(data) == (2 if scenario == "collision" else 3)
    assert ("usb_dp" in evidence["nets"]) == (scenario == "collision")
    mock_board.get_nets.return_value = [S(name=name) for name in evidence["nets"]]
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
        expected = (
            "ambiguous case-insensitive net identity"
            if scenario == "collision"
            else "Disconnected centerline endpoint graph"
        )
        assert expected in result["text"]
        if scenario == "collision":
            assert "ps" not in result["text"]
    assert hashlib.sha256(pcb.read_bytes()).hexdigest() == digest
