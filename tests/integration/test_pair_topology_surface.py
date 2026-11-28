from types import SimpleNamespace as S

import pytest
from kipy.proto.board.board_types_pb2 import BoardLayer

from kicad_mcp.config import reset_config
from kicad_mcp.server import build_server
from tests.conftest import call_tool_payload, call_tool_text


def _track(net, start, end, layer=BoardLayer.BL_F_Cu):
    def point(p):
        return S(x_nm=int(p[0] * 1_000_000), y_nm=int(p[1] * 1_000_000))

    return S(net=S(name=net), start=point(start), end=point(end), width=200_000, layer=layer)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "scenario",
    [
        "disconnected",
        "branch",
        "layer_change",
        "same_net",
        "unverified_endpoints",
        "unrouted_case_collision",
    ],
)
@pytest.mark.parametrize(
    "name", ["emc_check_differential_pair_symmetry", "si_check_differential_pair_skew"]
)
async def test_registered_pair_checks_do_not_certify_unverified_path(
    sample_project, mock_board, monkeypatch, scenario, name
) -> None:
    p = "USB_DP"
    n = "USB_DN"
    positive = [_track(p, (0, 0), (10, 0))]
    if scenario == "disconnected":
        positive = [_track(p, (0, 0), (5, 0)), _track(p, (20, 0), (25, 0))]
    elif scenario == "branch":
        positive = [_track(p, (0, 0), (4, 0)), _track(p, (4, 0), (8, 0)), _track(p, (4, 0), (4, 2))]
    elif scenario == "layer_change":
        positive = [_track(p, (0, 0), (5, 0)), _track(p, (5, 0), (10, 0), BoardLayer.BL_B_Cu)]
    elif scenario == "same_net":
        n = p
    mock_board.get_tracks.return_value = positive + [_track("USB_DN", (0, 1), (10, 1))]
    mock_board.get_vias.return_value = []
    mock_board.get_pads.return_value = []
    mock_board.get_nets.return_value = [S(name="USB_DP"), S(name="USB_DN")]
    if scenario == "unrouted_case_collision":
        mock_board.get_nets.return_value.append(S(name="usb_dp"))
    monkeypatch.setenv("KICAD_MCP_OPERATING_MODE", "experimental")
    reset_config()
    server = build_server("agent_full")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    before = (sample_project / "demo.kicad_pcb").read_bytes()
    result = await call_tool_payload(server, name, {"net_p": p, "net_n": n})
    assert isinstance(result, dict), result
    assert result["verdict"] == "WARN", (scenario, name, result)
    expected = {
        "disconnected": "Disconnected centerline endpoint graph",
        "branch": "Branched endpoint graph",
        "layer_change": "Multiple layers",
        "same_net": "Two distinct exact net names",
        "unverified_endpoints": "Pad endpoints",
        "unrouted_case_collision": "ambiguous case-insensitive net identity",
    }
    assert expected[scenario] in result["text"]
    if scenario == "unrouted_case_collision":
        assert "ps" not in result["text"]
    assert "physical delay remain unverified" in result["text"]
    assert (sample_project / "demo.kicad_pcb").read_bytes() == before
