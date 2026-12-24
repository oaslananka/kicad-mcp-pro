"""A remote write needs an exact, short-lived, single-use ticket."""

import hashlib
import json

import pytest

from kicad_mcp.cloud_generic_mcp_proof import (
    GenericMcpProofDeniedError,
    verify_generic_mcp_write_ticket,
)
from kicad_mcp.cloud_readonly_boundary import OperatorProject, VerifiedLocalBinding

DEVICE = "11111111-1111-4111-8111-111111111111"
PROJECT = "22222222-2222-4222-8222-222222222222"
SESSION = "33333333-3333-4333-8333-333333333333"
REQUEST = "44444444-4444-4444-8444-444444444444"
OTHER = "55555555-5555-4555-8555-555555555555"
NOW = 3000000000000
ARGS = '{"reference":"R1"}'


def ticket(**changes: object) -> bytes:
    body = {
        "kind": "connector.mcp_tool_write",
        "version": 2,
        "requestId": REQUEST,
        "deviceId": DEVICE,
        "projectId": PROJECT,
        "sessionId": SESSION,
        "deadlineUnixMs": NOW + 5000,
        "toolName": "sch_add_symbol",
        "argumentsSha256": hashlib.sha256(ARGS.encode()).hexdigest(),
    }
    body.update(changes)
    return json.dumps({k: v for k, v in body.items() if v is not None}).encode()


def context(tmp_path, *, consume=None) -> dict:
    seen: set[tuple[str, str]] = set()

    def once(session, request):
        if (session, request) in seen:
            return False
        seen.add((session, request))
        return True

    return dict(
        verified=VerifiedLocalBinding(
            device_id=DEVICE,
            project_id=PROJECT,
            session_id=SESSION,
            operations=frozenset({"mcp_bridge"}),
            session_expires_unix_ms=NOW + 20000,
        ),
        operator_project=OperatorProject(
            device_id=DEVICE, project_id=PROJECT, directory=tmp_path, filename_stem="test"
        ),
        now_unix_ms=NOW,
        consume_once=consume or once,
    )


def test_exact_ticket_is_accepted_once(tmp_path) -> None:
    kw = context(tmp_path)
    cmd = verify_generic_mcp_write_ticket(ticket(), arguments_json=ARGS, **kw)
    assert cmd == {
        "toolName": "sch_add_symbol",
        "arguments": {"reference": "R1"},
        "requestId": REQUEST,
        "projectId": PROJECT,
        "deadlineUnixMs": NOW + 5000,
    }
    with pytest.raises(GenericMcpProofDeniedError):
        verify_generic_mcp_write_ticket(ticket(), arguments_json=ARGS, **kw)


@pytest.mark.parametrize(
    "changes",
    [
        {"version": 1},
        {"version": True},
        {"kind": "connector.signed_mcp_tool"},
        {"deviceId": OTHER},
        {"projectId": OTHER},
        {"sessionId": OTHER},
        {"requestId": "not-a-uuid"},
        {"deadlineUnixMs": NOW},
        {"deadlineUnixMs": NOW + 11000},
        {"toolName": "export_manufacturing_package"},
        {"toolName": "kicad_get_version"},
        {"toolName": "no_such_tool"},
        {"argumentsSha256": "0" * 64},
        {"argumentsSha256": None},
        {"extra": "field"},
    ],
)
def test_wrong_ticket_is_refused(tmp_path, changes) -> None:
    with pytest.raises(GenericMcpProofDeniedError):
        verify_generic_mcp_write_ticket(ticket(**changes), arguments_json=ARGS, **context(tmp_path))


@pytest.mark.parametrize(
    "raw",
    [b"", b"[]", b"{}", b"{" + b" " * 3000, ticket()[:-1] + b',"version":2}'],
)
def test_malformed_ticket_is_refused(tmp_path, raw) -> None:
    with pytest.raises(GenericMcpProofDeniedError):
        verify_generic_mcp_write_ticket(raw, arguments_json=ARGS, **context(tmp_path))


def test_other_arguments_are_refused(tmp_path) -> None:
    with pytest.raises(GenericMcpProofDeniedError):
        verify_generic_mcp_write_ticket(
            ticket(), arguments_json='{"reference":"R2"}', **context(tmp_path)
        )


def test_unavailable_replay_record_refuses_the_write(tmp_path) -> None:
    def broken(_session, _request):
        raise OSError("marker folder unavailable")

    with pytest.raises(GenericMcpProofDeniedError):
        verify_generic_mcp_write_ticket(
            ticket(), arguments_json=ARGS, **context(tmp_path, consume=broken)
        )
