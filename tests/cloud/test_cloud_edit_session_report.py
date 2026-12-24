"""What the owner's terminal and the Cloud are told about an edit session."""

from __future__ import annotations

import pytest

from kicad_mcp.cloud_managed_read_transport import _signed_frame_outcome
from kicad_mcp.cloud_outbound_handshake import OutboundSessionOptions, _catalog_operations


def _options(*, edits: bool) -> OutboundSessionOptions:
    def factory(receipt):  # pragma: no cover - never called
        raise AssertionError

    if edits:
        factory.advertises_edit = True
    return OutboundSessionOptions(
        owner_managed_read=True,
        dispatcher_factory=factory,
        advertise_catalog=True,
        mcp_service_factory=factory,
    )


@pytest.mark.parametrize("edits", [True, False])
def test_the_cloud_is_told_whether_this_session_can_edit(edits) -> None:
    # "move_footprint" is the edit marker the Cloud reads (apps/cloud/src/mcp.ts).
    # The wire name stays because a deployed Cloud refuses unknown operations.
    assert ("move_footprint" in _catalog_operations(_options(edits=edits))) is edits


@pytest.mark.parametrize("edits", [True, False])
def test_the_windows_bridge_factory_says_whether_it_edits(monkeypatch, tmp_path, edits) -> None:
    from kicad_mcp import cloud_windows_connector, cloud_windows_write_marker

    monkeypatch.setattr(
        cloud_windows_write_marker, "default_windows_write_marker_directory", lambda: tmp_path
    )
    factory = cloud_windows_connector._owner_generic_mcp_factory(None, None, edits)
    assert factory.advertises_edit is edits


def test_the_terminal_says_why_nothing_was_edited() -> None:
    result = {
        "method": "call",
        "result": {
            "isError": True,
            "structuredContent": {
                "reason": "backup_failed",
                "backupError": "The project is too large to back up.",
            },
        },
    }
    outcome = _signed_frame_outcome("connector.mcp_request", result)
    assert outcome == "failed: no edit was made. The project is too large to back up."
