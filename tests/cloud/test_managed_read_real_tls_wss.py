"""Authenticated managed metadata exchange on disposable localhost TLS/WebSocket.

Only ephemeral fixture keys and a self-signed test authority are used. The
production signer, Cloud registration, startup service and real board are untouched.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import socket
import ssl
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from starlette.applications import Starlette
from test_cloud_managed_connector import _root
from test_isolated_tls_websocket_handshake import _synthetic_tls
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from kicad_mcp import cloud_managed_connector as connector
from kicad_mcp.cloud_outbound_handshake import (
    CloudHandshakeDeniedError,
    HandshakeReceipt,
    execute_owner_managed_read_session,
)
from kicad_mcp.cloud_pair_keys import _save_owner_binding
from kicad_mcp.cloud_read_dispatch import LocalReadDispatch
from kicad_mcp.cloud_readonly_boundary import (
    LocalReadDeniedError,
    OperatorProject,
    VerifiedLocalBinding,
)
from kicad_mcp.services import connector_lifecycle
from kicad_mcp.web import owner_routes
from kicad_mcp.web.routes import web_routes

DEVICE = "11111111-1111-4111-8111-111111111111"
PROJECT = "22222222-2222-4222-8222-222222222222"
SESSION = "33333333-3333-4333-8333-333333333333"


def _proof_signature(proof: object) -> bytes:
    assert isinstance(proof, dict)
    signature = proof.get("signature")
    assert isinstance(signature, str)
    return base64.urlsafe_b64decode(signature + "==")


def _request(sequence: int) -> dict[str, object]:
    return {
        "kind": "connector.authorized_read",
        "version": 1,
        "sequence": sequence,
        "request": {
            "kind": "connector.read_request",
            "version": 1,
            "requestId": str(uuid4()),
            "deviceId": DEVICE,
            "projectId": PROJECT,
            "operation": "project_summary",
            "deadlineUnixMs": int(time.time() * 1000) + 20_000,
        },
    }


@pytest.mark.anyio
@pytest.mark.parametrize("revoke_after_first", [False, True])
@pytest.mark.parametrize("mode", ["direct", "foreground", "dashboard"])
async def test_signed_tls_wss_two_reads_and_owner_off(
    tmp_path: Path,
    revoke_after_first: bool,
    mode: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    foreground = mode == "foreground"
    dashboard = mode == "dashboard"
    if (foreground or dashboard) and os.name != "posix":
        pytest.skip("POSIX foreground lifecycle")
    server_context, ca_pem = _synthetic_tls(tmp_path)
    client_context = ssl.create_default_context(cadata=ca_pem)
    signer = Ed25519PrivateKey.generate()
    public_key = signer.public_key()
    root = tmp_path / "private-design"
    root.mkdir()
    original = b'{"PRIVATE_SCHEMATIC": "NEVER_SEND"}'
    original_file = root / "board.kicad_pro"
    original_file.write_bytes(original)
    original_sha = hashlib.sha256(original).hexdigest()
    grant = [True]
    registry = None
    responses: list[dict[str, object]] = []
    event_order: list[str] = []
    ready_events: list[tuple[HandshakeReceipt, tuple[str, ...]]] = []
    first_read = asyncio.Event()
    second_read = asyncio.Event()
    next_read = asyncio.Event()
    socket_closed = asyncio.Event()

    async def server(ws: ServerConnection) -> None:
        hello = json.loads(await ws.recv())
        assert hello == {
            "kind": "device.hello",
            "version": 1,
            "ownerSub": "fixture-owner",
            "deviceId": DEVICE,
        }
        challenge = str(uuid4())
        nonce = base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")
        binding = base64.urlsafe_b64encode(bytes(range(32, 64))).decode().rstrip("=")
        device_challenge = {
            "kind": "device.challenge",
            "version": 1,
            "challengeId": challenge,
            "deviceId": DEVICE,
            "nonce": nonce,
            "expiresAtMs": int(time.time() * 1000) + 25_000,
        }
        await ws.send(json.dumps(device_challenge))
        device_proof = json.loads(await ws.recv())
        public_key.verify(
            _proof_signature(device_proof),
            b"kicad-cloud-device-handshake-v1\0"
            + challenge.encode()
            + b"\0"
            + DEVICE.encode()
            + b"\0"
            + nonce.encode(),
        )
        event_order.append("device-verified")
        session_challenge = {
            "kind": "connector.session_challenge",
            "version": 1,
            "challengeId": str(uuid4()),
            "deviceId": DEVICE,
            "sessionId": SESSION,
            "nonce": nonce,
            "binding": binding,
            "expiresAtMs": int(time.time() * 1000) + 25_000,
        }
        await ws.send(json.dumps(session_challenge))
        session_proof = json.loads(await ws.recv())
        public_key.verify(
            _proof_signature(session_proof),
            b"kicad-cloud-bound-session-v1\0"
            + SESSION.encode()
            + b"\0"
            + session_challenge["challengeId"].encode()
            + b"\0"
            + DEVICE.encode()
            + b"\0"
            + nonce.encode()
            + b"\0"
            + binding.encode(),
        )
        event_order.append("session-verified")
        await ws.send('{"kind":"connector.ready","version":1}')
        for sequence in (1, 2):
            if sequence == 2 and dashboard:
                if revoke_after_first:
                    await ws.wait_closed()
                    socket_closed.set()
                    return
                await next_read.wait()
            if sequence == 2 and revoke_after_first:
                grant[0] = False
                if registry is not None:
                    connector._remove_private_file(registry, connector._FOREGROUND_FILE)
            await ws.send(json.dumps(_request(sequence)))
            if sequence == 2 and revoke_after_first:
                # The server must receive no response once the local grant
                # is turned off, even from a formerly valid signed socket.
                async with asyncio.timeout(5):
                    with pytest.raises(ConnectionClosed):
                        await ws.recv()
                return
            response = json.loads(await ws.recv())
            responses.append(response)
            assert response["kind"] == "connector.read_result"
            assert response["sequence"] == sequence
            result = response["result"]
            assert result["operation"] == "project_summary"
            assert result["files"]["projectPresent"] is True
            assert "PRIVATE_SCHEMATIC" not in json.dumps(response)
            assert str(root) not in json.dumps(response)
            await ws.send(
                json.dumps(
                    {
                        "kind": "connector.read_ack",
                        "version": 1,
                        "sequence": sequence,
                        "requestId": result["requestId"],
                    }
                )
            )
            if dashboard:
                (first_read if sequence == 1 else second_read).set()
        if dashboard:
            await ws.wait_closed()
            socket_closed.set()

    async with serve(
        server, "127.0.0.1", 0, ssl=server_context, compression=None, max_size=1024
    ) as listener:
        assert listener.sockets
        port = listener.sockets[0].getsockname()[1]
        origin = f"https://localhost:{port}"

        def dispatcher_factory(receipt: HandshakeReceipt) -> LocalReadDispatch:
            return LocalReadDispatch(
                verified=VerifiedLocalBinding(
                    device_id=receipt.device_id,
                    project_id=PROJECT,
                    operations=frozenset({"project_summary"}),
                    session_id=receipt.session_id,
                    session_expires_unix_ms=int(time.time() * 1000) + 180_000,
                ),
                operator_project=OperatorProject(
                    device_id=DEVICE,
                    project_id=PROJECT,
                    directory=root,
                    filename_stem="board",
                ),
                current_authorization=lambda: grant[0],
                max_reads=16,
            )

        if dashboard:
            registry, local = _root(tmp_path)
            record = connector._single_registered_identity(registry)
            record.update(cloudOrigin=origin, directory=str(root))
            connector._write_private_json(registry / "projects", f"{PROJECT}.json", record)
            local.key_file.write_bytes(
                signer.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
            )
            _save_owner_binding(
                local.key_file,
                origin=origin,
                device_id=DEVICE,
                fingerprint=hashlib.sha256(
                    public_key.public_bytes(
                        serialization.Encoding.DER,
                        serialization.PublicFormat.SubjectPublicKeyInfo,
                    )
                ).hexdigest(),
                owner_sub="fixture-owner",
            )
            # Change only the fixture origin/trust root. All registry, key,
            # owner HTTP, lifecycle, signatures and transport code are real.
            monkeypatch.setattr(connector_lifecycle, "DEFAULT_CLOUD_ORIGIN", origin)
            monkeypatch.setattr(owner_routes, "DEFAULT_CLOUD_ORIGIN", origin)
            original_run = connector._run_connector

            async def run_with_test_ca(**kwargs: object) -> int:
                async def fixture_runner(
                    *,
                    origin: str,
                    trusted_origin: str,
                    owner_sub: str,
                    device_id: str,
                    signing_key: Ed25519PrivateKey,
                    dispatcher_factory: Callable[[HandshakeReceipt], LocalReadDispatch],
                    max_reads: int,
                ) -> HandshakeReceipt:
                    return await execute_owner_managed_read_session(
                        origin=origin,
                        trusted_origin=trusted_origin,
                        owner_sub=owner_sub,
                        device_id=device_id,
                        signing_key=signing_key,
                        dispatcher_factory=dispatcher_factory,
                        max_reads=max_reads,
                        tls_context=client_context,
                        on_ready=lambda receipt: ready_events.append((receipt, tuple(event_order))),
                    )

                return await original_run(**kwargs, session_runner=fixture_runner)

            monkeypatch.setattr(connector_lifecycle, "_run_connector", run_with_test_ca)
            manager = connector_lifecycle.ConnectorLifecycleManager(registry)
            app = Starlette(routes=web_routes)
            app.state.owner_services = SimpleNamespace(connector=manager)
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            sock.listen(16)
            http_port = sock.getsockname()[1]
            http_origin = f"http://127.0.0.1:{http_port}"
            monkeypatch.setattr(
                owner_routes,
                "get_config",
                lambda: SimpleNamespace(
                    host="127.0.0.1",
                    port=http_port,
                    project_dir=root,
                ),
            )
            http_server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="off"))
            task = asyncio.create_task(http_server.serve(sockets=[sock]))
            try:
                async with (
                    asyncio.timeout(15),
                    httpx.AsyncClient(base_url=http_origin, trust_env=False) as http,
                ):
                    while not http_server.started:
                        await asyncio.sleep(0.01)
                    prefix = "/api/cloud/connector/"
                    assert (await http.get(prefix + "status")).status_code == 403
                    session = await http.get("/api/owner/session")
                    headers = {
                        "Origin": http_origin,
                        "X-KiCad-Owner-CSRF": session.json()["csrf_token"],
                    }
                    status = (await http.get(prefix + "status")).json()
                    assert status == {
                        "registration": "registered",
                        "state": "off",
                        "can_start": True,
                        "can_stop": False,
                    }
                    assert (await http.post(prefix + "enable", json={})).status_code == 403
                    assert (
                        await http.post(prefix + "enable", headers=headers, json={})
                    ).status_code == 200
                    await first_read.wait()
                    status = (await http.get(prefix + "status")).json()
                    assert status == {
                        "registration": "registered",
                        "state": "connected",
                        "can_start": False,
                        "can_stop": True,
                    }
                    assert not (registry / connector._ENABLED_FILE).exists()
                    assert (registry / connector._APPLICATION_FILE).exists()
                    assert connector._session_lock_held(registry)
                    if not revoke_after_first:
                        next_read.set()
                        await second_read.wait()
                    assert (
                        await http.post(prefix + "disable", headers=headers, json={})
                    ).status_code == 200
                    await socket_closed.wait()
                    assert (await http.get(prefix + "status")).json() == {
                        "registration": "registered",
                        "state": "off",
                        "can_start": True,
                        "can_stop": False,
                    }
                    assert not (registry / connector._APPLICATION_FILE).exists()
                    assert not connector._session_lock_held(registry)
            finally:
                if manager.is_running():
                    await manager.stop()
                http_server.should_exit = True
                await asyncio.wait_for(task, timeout=5)
                sock.close()
        elif foreground:
            registry, _ = _root(tmp_path)
            record = connector._single_registered_identity(registry)
            record.update(cloudOrigin=origin, directory=str(root))
            connector._write_private_json(registry / "projects", f"{PROJECT}.json", record)
            monkeypatch.setattr(connector, "default_registry_root", lambda: registry)
            stop = asyncio.Event()

            async def fixture_runner(
                *,
                origin: str,
                trusted_origin: str,
                owner_sub: str,
                device_id: str,
                signing_key: Ed25519PrivateKey,
                dispatcher_factory: Callable[[HandshakeReceipt], LocalReadDispatch],
                **kwargs: object,
            ) -> HandshakeReceipt:
                # Only the trust root and read budget are supplied by the local
                # fixture. The real client signs, reads and drains its socket.
                try:
                    return await execute_owner_managed_read_session(
                        origin=origin,
                        trusted_origin=trusted_origin,
                        owner_sub=owner_sub,
                        device_id=device_id,
                        signing_key=signing_key,
                        dispatcher_factory=dispatcher_factory,
                        **{**kwargs, "max_reads": 2},
                        tls_context=client_context,
                        on_ready=lambda receipt: ready_events.append((receipt, tuple(event_order))),
                    )
                finally:
                    stop.set()

            async with asyncio.timeout(10):
                assert (
                    await connector._run_connector(
                        root=registry,
                        foreground=True,
                        expected_identity=record,
                        stop_event=stop,
                        key_loader=lambda *_: signer,
                        session_runner=fixture_runner,
                    )
                    == 0
                )
            assert not (registry / connector._FOREGROUND_FILE).exists()
            assert not (registry / connector._ENABLED_FILE).exists()
            assert not connector._session_lock_held(registry)
            assert connector._status() == "Off"
            output = capsys.readouterr().out
            assert "Connected" in output
            assert "PRIVATE_SCHEMATIC" not in output
            assert str(root) not in output
        else:
            operation = execute_owner_managed_read_session(
                origin=origin,
                trusted_origin=origin,
                owner_sub="fixture-owner",
                device_id=DEVICE,
                signing_key=signer,
                dispatcher_factory=dispatcher_factory,
                tls_context=client_context,
                max_reads=2,
                on_ready=lambda receipt: ready_events.append((receipt, tuple(event_order))),
            )
            if revoke_after_first:
                with pytest.raises((CloudHandshakeDeniedError, LocalReadDeniedError)):
                    await operation
            else:
                assert await operation == HandshakeReceipt(DEVICE, SESSION)

    assert event_order == ["device-verified", "session-verified"]
    assert ready_events == [
        (HandshakeReceipt(DEVICE, SESSION), ("device-verified", "session-verified"))
    ], "Only a valid signed Cloud ready frame may report Connected"
    assert len(responses) == (1 if revoke_after_first else 2)
    assert hashlib.sha256(original_file.read_bytes()).hexdigest() == original_sha


@pytest.mark.anyio
@pytest.mark.parametrize("max_reads", [-1, 0, 17, True, 1.5])
async def test_managed_read_budget_rejected_before_connect(max_reads: object) -> None:
    """Even the signed-session entrypoint rejects invalid read budgets."""
    signer = Ed25519PrivateKey.generate()
    with pytest.raises(CloudHandshakeDeniedError):
        await execute_owner_managed_read_session(
            origin="https://localhost:9",
            trusted_origin="https://localhost:9",
            owner_sub="fixture-owner",
            device_id=DEVICE,
            signing_key=signer,
            dispatcher_factory=lambda _: None,  # type: ignore[return-value]
            max_reads=max_reads,  # type: ignore[arg-type]
        )


@pytest.mark.anyio
async def test_managed_read_cannot_start_without_a_dispatcher() -> None:
    signing_key = Ed25519PrivateKey.generate()
    with pytest.raises(CloudHandshakeDeniedError):
        await execute_owner_managed_read_session(
            origin="https://localhost:9",
            trusted_origin="https://localhost:9",
            owner_sub="fixture-owner",
            device_id=DEVICE,
            signing_key=signing_key,
            dispatcher_factory=None,  # type: ignore[arg-type]
        )
