"""The owner's edit choice reaches the POSIX foreground bridge without a signing key."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp import cloud_managed_connector as connector
from kicad_mcp.cloud_outbound_handshake import HandshakeReceipt
from kicad_mcp.cloud_windows_write_issuer import _KICAD_CLOUD_ORIGIN

DEVICE = "11111111-1111-4111-8111-111111111111"
PROJECT = "22222222-2222-4222-8222-222222222222"
SESSION = "33333333-3333-4333-8333-333333333333"


@pytest.mark.parametrize(
    ("origin", "allow_edit", "expected"),
    [
        (_KICAD_CLOUD_ORIGIN, True, True),
        (_KICAD_CLOUD_ORIGIN, False, False),
        ("https://cloud.example.org", True, False),
    ],
)
def test_run_foreground_edit_choice_reaches_the_bridge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, origin: str, allow_edit: bool, expected: bool
) -> None:
    record = {"cloudOrigin": origin, "deviceId": DEVICE, "projectId": PROJECT}
    project = SimpleNamespace(project_directory=tmp_path, filename_stem="board")
    replay = SimpleNamespace(consume_once=lambda *_: True)
    monkeypatch.setattr(connector, "_is_enabled", lambda *_: True)
    monkeypatch.setattr(connector, "_private_write_replay", lambda _root: replay)
    monkeypatch.setattr(connector, "PcbGroupRecoveryFence", lambda _path: object())
    seen: list[tuple[set[str], bool]] = []

    async def run(**_identity: object) -> int:
        options = connector._posix_mcp_settings(
            tmp_path, record, project, connector._FOREGROUND_FILE
        )
        service = options["mcp_bridge_factory"](HandshakeReceipt(DEVICE, SESSION))
        seen.append((set(options), service.allow_write))
        return 0

    monkeypatch.setattr(connector, "_run_service", run)
    assert connector.run_foreground(record, allow_edit=allow_edit) == 0
    assert seen == [({"mcp_bridge_factory"}, expected)]
