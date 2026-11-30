"""Windows current-user local Connector core tests; no live tasks or HTTP."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from kicad_mcp import cloud_windows_connector as connector
from kicad_mcp.cloud_outbound_handshake import HandshakeReceipt
from kicad_mcp.cloud_pair_keys import LocalApprovalDeniedError
from kicad_mcp.cloud_windows_enrollment import WindowsRegisteredProject
from kicad_mcp.cloud_windows_local_selection import WindowsLocalProjectSelection


@pytest.fixture(autouse=True)
def _isolate_test_connector_mutex(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unit tests use their own mutex, never the owner's running Connector."""
    from kicad_mcp import cloud_windows_single_instance

    monkeypatch.setattr(
        cloud_windows_single_instance,
        "_MUTEX_NAME",
        rf"Local\KiCadMcpProUnitTest_{uuid4().hex}",
    )


@pytest.fixture
def local_user_connector(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[WindowsRegisteredProject, dict[tuple[str, str], bytes], Path]:
    directory = tmp_path / "board"
    directory.mkdir()
    (directory / "demo.kicad_pro").touch()

    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    fingerprint = hashlib.sha256(public).hexdigest()
    project = WindowsRegisteredProject(
        registration_id="a" * 32,
        record_id="b" * 32,
        origin="https://cloud.example",
        owner_sub="provider|owner-42",
        device_id="19ee4be9-0aec-448e-9873-721ae113ec02",
        fingerprint=fingerprint,
        project_id="29ee4be9-0aec-448e-9873-721ae113ec02",
        filename_stem="demo",
    )
    selected = WindowsLocalProjectSelection(
        registration_id=project.registration_id,
        record_id=project.record_id,
        device_id=project.device_id,
        project_id=project.project_id,
        filename_stem=project.filename_stem,
        directory=directory,
    )
    record = {
        "registrationId": project.registration_id,
        "recordId": project.record_id,
        "origin": project.origin,
        "ownerSub": project.owner_sub,
        "deviceId": project.device_id,
        "fingerprint": project.fingerprint,
        "projectId": project.project_id,
        "filenameStem": project.filename_stem,
    }
    store: dict[tuple[str, str], bytes] = {
        (project.registration_id, "registration"): json.dumps(record).encode(),
        (project.record_id, "key"): key.private_bytes(
            Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
        ),
    }
    monkeypatch.setattr(connector, "os", SimpleNamespace(name="nt"))

    def read(record_id: str, part: str) -> bytes | None:
        return store.get((record_id, part))

    def create(record_id: str, part: str, value: bytes) -> None:
        if (record_id, part) in store:
            raise LocalApprovalDeniedError("duplicate")
        store[(record_id, part)] = value

    def delete(record_id: str, part: str) -> bool:
        return store.pop((record_id, part), None) is not None

    monkeypatch.setattr(connector, "read_credential", read)
    monkeypatch.setattr(connector, "create_credential", create)
    monkeypatch.setattr(connector, "delete_credential", delete)
    monkeypatch.setattr(
        connector,
        "inspect_project_reference",
        lambda **_kwargs: SimpleNamespace(fingerprint=project.fingerprint),
    )
    monkeypatch.setattr(connector, "inspect_owner_selected_project", lambda _: selected)
    return project, store, directory


def test_local_default_off_and_owner_cancel_never_enables(
    local_user_connector,
) -> None:
    project, store, _path = local_user_connector
    assert connector.local_state() == "Off"
    assert connector._active() is None
    with pytest.raises(LocalApprovalDeniedError, match="owner declined"):
        connector.activate(project, owner_confirm=lambda _: False)
    assert connector.local_state() == "Off"
    assert (connector._ACTIVE_RECORD_ID, "active") not in store


def test_activation_is_only_local_configuration_not_remote_connection(
    local_user_connector,
) -> None:
    project, store, _ = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    assert connector.local_state() == "Configured (not connected)"
    active = connector._active()
    assert active is not None
    assert active.project == project
    assert active.selected.project_id == project.project_id
    assert connector._current_authorization(project) is True
    with pytest.raises(LocalApprovalDeniedError):
        connector.activate(project, owner_confirm=lambda _: True)
    assert connector.deactivate() is True
    assert connector.local_state() == "Off"
    assert connector._current_authorization(project) is False
    assert connector.deactivate() is False


def test_corrupt_or_unrelated_active_marker_denies(
    local_user_connector,
) -> None:
    project, store, _ = local_user_connector
    key = (connector._ACTIVE_RECORD_ID, "active")
    store[key] = b'{"deviceId":"a","deviceId":"b"}'
    with pytest.raises(LocalApprovalDeniedError):
        connector._active()
    assert connector.local_state() == "Unavailable"
    store[key] = json.dumps(
        {
            "registrationId": project.registration_id,
            "recordId": project.record_id,
            "deviceId": project.device_id,
            "projectId": "39ee4be9-0aec-448e-9873-721ae113ec02",
        }
    ).encode()
    with pytest.raises(LocalApprovalDeniedError):
        connector._active()
    assert connector.local_state() == "Unavailable"


@pytest.mark.asyncio
async def test_managed_windows_session_uses_signed_outbound_readonly_dispatch(
    local_user_connector,
) -> None:
    project, _store, folder = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    stop = asyncio.Event()
    session_id = "39ee4be9-0aec-448e-9873-721ae113ec02"
    captured: list[dict[str, object]] = []

    async def fake_session(**kwargs: object) -> HandshakeReceipt:
        assert kwargs["origin"] == "https://cloud.example"
        assert kwargs["trusted_origin"] == "https://cloud.example"
        assert kwargs["device_id"] == project.device_id
        assert kwargs["owner_sub"] == project.owner_sub
        assert isinstance(kwargs["signing_key"], Ed25519PrivateKey)
        assert kwargs["max_reads"] == 16
        dispatch = kwargs["dispatcher_factory"](
            HandshakeReceipt(device_id=project.device_id, session_id=session_id)
        )
        assert dispatch.native_drc is False
        assert dispatch._project.directory == folder
        assert dispatch._verified.operations == frozenset({"project_summary"})
        captured.append({"session": session_id})
        stop.set()
        return HandshakeReceipt(device_id=project.device_id, session_id=session_id)

    await asyncio.wait_for(connector.run_connector(stop=stop, session_runner=fake_session), 5)
    assert captured == [{"session": session_id}]


@pytest.mark.asyncio
async def test_deactivation_cancels_running_session_without_cloud_access(
    local_user_connector,
) -> None:
    project, _store, _ = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    stop = asyncio.Event()
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def fake_session(**kwargs: object) -> HandshakeReceipt:
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        raise AssertionError("must never complete")

    async def revoke() -> None:
        await started.wait()
        assert connector.deactivate() is True

    await asyncio.wait_for(
        asyncio.gather(connector.run_connector(stop=stop, session_runner=fake_session), revoke()),
        5,
    )
    assert cancelled.is_set()
    assert connector.local_state() == "Off"


@pytest.mark.asyncio
async def test_stop_cancels_running_session_without_changing_vault(
    local_user_connector,
) -> None:
    project, store, _ = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    stop = asyncio.Event()
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def fake_session(**kwargs: object) -> HandshakeReceipt:
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
        raise AssertionError("must never complete")

    async def signal_stop() -> None:
        await started.wait()
        stop.set()

    await asyncio.wait_for(
        asyncio.gather(
            connector.run_connector(stop=stop, session_runner=fake_session),
            signal_stop(),
        ),
        5,
    )
    assert cancelled.is_set()
    assert (connector._ACTIVE_RECORD_ID, "active") in store


@pytest.mark.asyncio
async def test_inactive_windows_connector_never_opens_socket(
    local_user_connector,
) -> None:
    _project, _store, _ = local_user_connector
    stop = asyncio.Event()

    async def no_call(**_kwargs: object) -> HandshakeReceipt:
        raise AssertionError("No socket while Off")

    await asyncio.wait_for(connector.run_connector(stop=stop, session_runner=no_call), 3)


def test_remembered_project_survives_local_off_without_remote_access(
    local_user_connector,
) -> None:
    project, store, _folder = local_user_connector
    assert connector.selected_project() is None
    connector.remember_selected_project(project)
    assert connector.selected_project() == project
    assert connector.local_state() == "Off"
    assert connector._active() is None
    assert connector.deactivate() is False
    assert connector.selected_project() == project
    assert (connector._SELECTED_RECORD_ID, "selected") in store


def test_selected_project_cannot_be_replaced_silently(
    local_user_connector,
) -> None:
    project, store, _folder = local_user_connector
    connector.remember_selected_project(project)
    before = store[(connector._SELECTED_RECORD_ID, "selected")]
    with pytest.raises(LocalApprovalDeniedError):
        connector.remember_selected_project(project)
    assert store[(connector._SELECTED_RECORD_ID, "selected")] == before


def test_tampered_selected_project_fails_without_auto_pairing(
    local_user_connector,
) -> None:
    project, store, _folder = local_user_connector
    connector.remember_selected_project(project)
    key = (connector._SELECTED_RECORD_ID, "selected")
    store[key] = b'{"deviceId":"x","deviceId":"y"}'
    with pytest.raises(LocalApprovalDeniedError):
        connector.selected_project()
    assert connector.local_state() == "Off"


def test_connector_rejects_corrupt_vault_records_and_missing_identity(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, vault, _directory = local_user_connector
    active_key = (connector._ACTIVE_RECORD_ID, "active")
    selected_key = (connector._SELECTED_RECORD_ID, "selected")
    valid_marker = {
        "registrationId": project.registration_id,
        "recordId": project.record_id,
        "deviceId": project.device_id,
        "projectId": project.project_id,
    }
    for malformed in [b"x" * 1025, b'{"deviceId":"bad"}', b"[]"]:
        vault[active_key] = malformed
        with pytest.raises(LocalApprovalDeniedError):
            connector._active_marker()
    vault[active_key] = json.dumps(valid_marker).encode()
    registration = vault.pop((project.registration_id, "registration"))
    with pytest.raises(LocalApprovalDeniedError):
        connector._active()
    vault[(project.registration_id, "registration")] = registration
    vault[(project.registration_id, "registration")] = b"x" * 2049
    with pytest.raises(LocalApprovalDeniedError):
        connector._active()
    vault[(project.registration_id, "registration")] = registration
    monkeypatch.setattr(
        connector, "inspect_project_reference", lambda **_kw: SimpleNamespace(fingerprint="bad")
    )
    with pytest.raises(LocalApprovalDeniedError):
        connector._active()
    monkeypatch.setattr(
        connector,
        "inspect_project_reference",
        lambda **_kw: SimpleNamespace(fingerprint=project.fingerprint),
    )

    for malformed in [b"x" * 1025, b'{"deviceId":"bad"}', b"[]"]:
        vault[selected_key] = malformed
        with pytest.raises(LocalApprovalDeniedError):
            connector.selected_project()
    vault.pop(selected_key)
    assert connector.selected_project() is None


def test_connector_rejects_missing_or_mismatched_private_keys(
    local_user_connector,
) -> None:
    project, vault, _directory = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    key_id = (project.record_id, "key")
    valid = vault.pop(key_id)
    with pytest.raises(LocalApprovalDeniedError):
        connector._active()
    vault[key_id] = valid
    replacement = Ed25519PrivateKey.generate()
    vault[key_id] = replacement.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    with pytest.raises(LocalApprovalDeniedError):
        connector._active()


def test_connector_denies_invalid_owner_selection_or_dispatch(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, _vault, directory = local_user_connector
    with pytest.raises(LocalApprovalDeniedError):
        connector.remember_selected_project(object())  # type: ignore[arg-type]
    with pytest.raises(LocalApprovalDeniedError):
        connector.activate(object(), owner_confirm=lambda _: True)  # type: ignore[arg-type]
    selected = WindowsLocalProjectSelection(
        registration_id=project.registration_id,
        record_id=project.record_id,
        device_id=project.device_id,
        project_id="different-project",
        filename_stem=project.filename_stem,
        directory=directory,
    )
    monkeypatch.setattr(connector, "inspect_owner_selected_project", lambda _: selected)
    with pytest.raises(LocalApprovalDeniedError):
        connector.activate(project, owner_confirm=lambda _: True)

    receipt = HandshakeReceipt(device_id="wrong-device", session_id="session")
    with pytest.raises(LocalApprovalDeniedError):
        connector._dispatcher(project, selected, receipt)
    monkeypatch.setattr(connector, "_active", lambda: (_ for _ in ()).throw(OSError("vault")))
    assert connector._current_authorization(project) is False


def test_connector_posix_guards_remain_fail_closed(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, _vault, _directory = local_user_connector
    monkeypatch.setattr(connector, "os", SimpleNamespace(name="posix"))
    with pytest.raises(LocalApprovalDeniedError):
        connector._active_marker()
    with pytest.raises(LocalApprovalDeniedError):
        connector.selected_project()
    with pytest.raises(LocalApprovalDeniedError):
        connector.remember_selected_project(project)
    with pytest.raises(LocalApprovalDeniedError):
        connector.activate(project, owner_confirm=lambda _: True)
    with pytest.raises(LocalApprovalDeniedError):
        connector.deactivate()
    assert connector.local_state() == "Unavailable"


@pytest.mark.asyncio
async def test_connector_refuses_non_windows_session_before_socket(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(connector, "os", SimpleNamespace(name="posix"))

    async def unreachable(**_kwargs: object) -> HandshakeReceipt:
        raise AssertionError("must not open a Cloud session")

    stop = asyncio.Event()
    with pytest.raises(LocalApprovalDeniedError):
        await connector.run_connector(stop=stop, session_runner=unreachable)


def test_connector_scheduled_entrypoint_requires_local_marker(
    local_user_connector, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    project, _vault, _directory = local_user_connector
    assert connector.main(["run"]) == 2
    assert "Off" in capsys.readouterr().err
    connector.activate(project, owner_confirm=lambda _: True)

    def fake_run(task: object) -> None:
        task.close()

    monkeypatch.setattr(connector.asyncio, "run", fake_run)
    assert connector.main(["run"]) == 0

    def stopped(task: object) -> None:
        task.close()
        raise KeyboardInterrupt

    monkeypatch.setattr(connector.asyncio, "run", stopped)
    assert connector.main(["run"]) == 0


def test_scheduled_owner_policy_rejection_exits_without_credential_mutation(
    local_user_connector, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    project, store, _directory = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    before = dict(store)

    def policy_refused(task: object) -> None:
        task.close()
        raise connector.CloudOwnerReapprovalRequiredError("private server reason")

    monkeypatch.setattr(connector.asyncio, "run", policy_refused)
    assert connector.main(["run"]) == 3
    text = capsys.readouterr().err
    assert "policy 1008" in text
    assert "pairing may still be valid" in text
    assert "KiCad editor" not in text
    assert "credentials are unchanged" in text
    assert "private server reason" not in text
    assert store == before


def test_policy_rejection_inspects_received_close_code_not_untrusted_reason() -> None:
    from websockets.exceptions import ConnectionClosedError
    from websockets.frames import Close

    assert connector._is_remote_policy_rejection(
        ConnectionClosedError(Close(1008, "untrusted reason"), Close(1008, "reply"), True)
    )
    assert not connector._is_remote_policy_rejection(
        ConnectionClosedError(Close(1011, "failure"), Close(1011, "failure"), True)
    )
    assert not connector._is_remote_policy_rejection(OSError("transient network failure"))
    # A deep exception cause chain cannot create an implicit policy decision.
    chain = [OSError("opaque transport") for _ in range(5)]
    for i in range(len(chain) - 1):
        chain[i].__cause__ = chain[i + 1]
    assert not connector._is_remote_policy_rejection(chain[0])


@pytest.mark.asyncio
async def test_connector_retries_transient_session_failures_and_cancels(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, _vault, _directory = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    stop = asyncio.Event()
    calls: list[str] = []
    monkeypatch.setattr(connector, "reconnect_delay_seconds", lambda *_args: 0)

    async def unstable(**_kwargs: object) -> HandshakeReceipt:
        calls.append("attempt")
        if len(calls) == 1:
            raise OSError("transient socket failure")
        stop.set()
        return HandshakeReceipt(device_id=project.device_id, session_id="session")

    await asyncio.wait_for(connector.run_connector(stop=stop, session_runner=unstable), 3)
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_foreground_connected_is_emitted_only_from_authenticated_ready_callback(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, _store, _ = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    stop = asyncio.Event()
    statuses: list[str] = []
    receipt = HandshakeReceipt(
        device_id=project.device_id,
        session_id="39ee4be9-0aec-448e-9873-721ae113ec02",
    )

    async def signed_runner(**kwargs: object) -> HandshakeReceipt:
        assert kwargs["device_id"] == project.device_id
        callback = kwargs.get("on_ready")
        assert callable(callback)
        callback(receipt)
        stop.set()
        return receipt

    async def authorized(_project, _task, _revoked) -> bool:
        return True

    monkeypatch.setattr(connector, "execute_owner_managed_read_session", signed_runner)
    monkeypatch.setattr(connector, "_await_authorized_session", authorized)
    await asyncio.wait_for(
        connector.run_connector(
            stop=stop, session_runner=signed_runner, status_callback=statuses.append
        ),
        5,
    )
    assert statuses == ["Connecting", "Connected"]


@pytest.mark.asyncio
async def test_foreground_signed_session_error_reports_disconnect_not_connected(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, _store, _ = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    stop = asyncio.Event()
    statuses: list[str] = []

    async def failed_session(**kwargs: object) -> HandshakeReceipt:
        assert kwargs.get("on_ready") is not None
        stop.set()
        raise OSError("simulated connector transport failure")

    async def authorized(_project, _task, _revoked) -> bool:
        return True

    monkeypatch.setattr(connector, "execute_owner_managed_read_session", failed_session)
    monkeypatch.setattr(connector, "_await_authorized_session", authorized)
    await asyncio.wait_for(
        connector.run_connector(
            stop=stop, session_runner=failed_session, status_callback=statuses.append
        ),
        5,
    )
    assert statuses == ["Connecting", "Disconnected — reconnecting"]


@pytest.mark.asyncio
async def test_cloud_policy_1008_stops_reconnect_without_changing_owner_pairing(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    from websockets.exceptions import ConnectionClosedError
    from websockets.frames import Close

    from kicad_mcp.cloud_outbound_handshake import CloudHandshakeDeniedError

    project, _store, _folder = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    statuses: list[str] = []
    calls = 0

    async def server_refused(**_kwargs: object) -> HandshakeReceipt:
        nonlocal calls
        calls += 1
        socket_close = ConnectionClosedError(Close(1008, "policy"), Close(1008, "policy"), True)
        raise CloudHandshakeDeniedError("handshake denied") from socket_close

    monkeypatch.setattr(connector, "reconnect_delay_seconds", lambda *_args: 0)
    with pytest.raises(connector.CloudOwnerReapprovalRequiredError):
        await asyncio.wait_for(
            connector.run_connector(
                stop=asyncio.Event(),
                session_runner=server_refused,
                status_callback=statuses.append,
            ),
            3,
        )
    assert calls == 1, "a policy rejection must never cause a credential retry storm"
    assert statuses[0] == "Connecting"
    assert any("1008" in status for status in statuses)
    assert any("/devices" in status for status in statuses)
    assert any("pairing may still be valid" in status for status in statuses)
    assert not any("KiCad editor" in status for status in statuses)
    assert any("same setup command" in status for status in statuses)
    assert not any("Connected" == status for status in statuses)
    assert connector.selected_project() is None, "no implicit write to selected credentials"
    assert connector.local_state() == "Configured (not connected)"


@pytest.mark.parametrize("close_code", [1011, 1013])
@pytest.mark.asyncio
async def test_nonpolicy_websocket_close_remains_retryable(
    local_user_connector, monkeypatch: pytest.MonkeyPatch, close_code: int
) -> None:
    from websockets.exceptions import ConnectionClosedError
    from websockets.frames import Close

    from kicad_mcp.cloud_outbound_handshake import CloudHandshakeDeniedError

    project, _store, _folder = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    stop = asyncio.Event()
    calls = 0
    statuses: list[str] = []

    async def transient(**_kwargs: object) -> HandshakeReceipt:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise CloudHandshakeDeniedError("handshake denied") from ConnectionClosedError(
                Close(close_code, "failure"), Close(close_code, "failure"), True
            )
        stop.set()
        return HandshakeReceipt(device_id=project.device_id, session_id="verified-test")

    monkeypatch.setattr(connector, "reconnect_delay_seconds", lambda *_args: 0)
    await asyncio.wait_for(
        connector.run_connector(
            stop=stop, session_runner=transient, status_callback=statuses.append
        ),
        3,
    )
    assert calls == 2
    assert any("Disconnected" in status and "reconnecting" in status for status in statuses)


def test_explicit_repair_switches_to_new_signed_identity_without_erasing_old(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    old, vault, folder = local_user_connector
    connector.remember_selected_project(old)
    connector.activate(old, owner_confirm=lambda _: True)
    old_selected = vault[(connector._SELECTED_RECORD_ID, "selected")]
    old_active = vault[(connector._ACTIVE_RECORD_ID, "active")]
    old_key = vault[(old.record_id, "key")]
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    new = WindowsRegisteredProject(
        registration_id="c" * 32,
        record_id="d" * 32,
        origin=old.origin,
        owner_sub=old.owner_sub,
        device_id="f9ee4be9-0aec-448e-9873-721ae113ec02",
        fingerprint=hashlib.sha256(public).hexdigest(),
        project_id="e9ee4be9-0aec-448e-9873-721ae113ec02",
        filename_stem=old.filename_stem,
    )
    record = {
        "registrationId": new.registration_id,
        "recordId": new.record_id,
        "origin": new.origin,
        "ownerSub": new.owner_sub,
        "deviceId": new.device_id,
        "fingerprint": new.fingerprint,
        "projectId": new.project_id,
        "filenameStem": new.filename_stem,
    }
    vault[(new.registration_id, "registration")] = json.dumps(record).encode()
    vault[(new.record_id, "key")] = key.private_bytes(
        Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
    )
    monkeypatch.setattr(
        connector,
        "inspect_project_reference",
        lambda **kw: SimpleNamespace(
            fingerprint=(
                old.fingerprint if kw["registration_id"] == old.registration_id else new.fingerprint
            )
        ),
    )
    monkeypatch.setattr(
        connector,
        "inspect_owner_selected_project",
        lambda project: WindowsLocalProjectSelection(
            registration_id=project.registration_id,
            record_id=project.record_id,
            device_id=project.device_id,
            project_id=project.project_id,
            filename_stem=project.filename_stem,
            directory=folder,
        ),
    )
    before = dict(vault)
    with pytest.raises(LocalApprovalDeniedError):
        connector.repair_selected_project(old, new, owner_confirm=lambda *_: False)
    assert vault == before

    connector.repair_selected_project(old, new, owner_confirm=lambda *_: True)
    assert connector.selected_project() == new
    assert connector.local_state() == "Off"
    assert vault[(old.record_id, "key")] == old_key
    assert vault[(new.registration_id, "archived_selected")] == old_selected
    assert vault[(new.registration_id, "archived_active")] == old_active
    connector.activate(new, owner_confirm=lambda _: True)
    assert connector._current_authorization(new) is True
    assert connector._current_authorization(old) is False


def test_repair_rolls_back_selected_and_active_markers_when_switch_fails(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    old, vault, folder = local_user_connector
    connector.remember_selected_project(old)
    connector.activate(old, owner_confirm=lambda _: True)
    before_selected = vault[(connector._SELECTED_RECORD_ID, "selected")]
    before_active = vault[(connector._ACTIVE_RECORD_ID, "active")]
    new_key = Ed25519PrivateKey.generate()
    new_public = new_key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    new = WindowsRegisteredProject(
        registration_id="c" * 32,
        record_id="d" * 32,
        origin=old.origin,
        owner_sub=old.owner_sub,
        device_id="f9ee4be9-0aec-448e-9873-721ae113ec02",
        fingerprint=hashlib.sha256(new_public).hexdigest(),
        project_id="e9ee4be9-0aec-448e-9873-721ae113ec02",
        filename_stem="demo",
    )
    monkeypatch.setattr(
        connector,
        "inspect_owner_selected_project",
        lambda project: WindowsLocalProjectSelection(
            project.registration_id,
            project.record_id,
            project.device_id,
            project.project_id,
            project.filename_stem,
            folder,
        ),
    )
    monkeypatch.setattr(
        connector,
        "inspect_project_reference",
        lambda **kw: SimpleNamespace(
            fingerprint=(
                old.fingerprint if kw["registration_id"] == old.registration_id else new.fingerprint
            )
        ),
    )
    # The caller has staged this new, owner-approved registration; a local
    # failure during the final selected-marker write must restore old authority.
    vault[(new.registration_id, "registration")] = json.dumps(
        {
            "registrationId": new.registration_id,
            "recordId": new.record_id,
            "origin": new.origin,
            "ownerSub": new.owner_sub,
            "deviceId": new.device_id,
            "fingerprint": new.fingerprint,
            "projectId": new.project_id,
            "filenameStem": new.filename_stem,
        }
    ).encode()
    vault[(new.record_id, "key")] = new_key.private_bytes(
        Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
    )
    old_create = connector.create_credential

    def fails_once(record_id: str, part: str, data: bytes) -> None:
        if record_id == connector._SELECTED_RECORD_ID and part == "selected":
            monkeypatch.setattr(connector, "create_credential", old_create)
            raise OSError("simulated storage interruption")
        return old_create(record_id, part, data)

    monkeypatch.setattr(connector, "create_credential", fails_once)
    with pytest.raises((OSError, LocalApprovalDeniedError)):
        connector.repair_selected_project(old, new, owner_confirm=lambda *_: True)
    assert vault[(connector._SELECTED_RECORD_ID, "selected")] == before_selected
    assert vault[(connector._ACTIVE_RECORD_ID, "active")] == before_active
    assert vault[(new.registration_id, "archived_selected")] == before_selected


def _staged_repair_candidate(
    local_user_connector: tuple[WindowsRegisteredProject, dict[tuple[str, str], bytes], Path],
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[WindowsRegisteredProject, WindowsRegisteredProject, dict[tuple[str, str], bytes], Path]:
    """Fully synthetic two-key Windows vault; never contacts the real system."""
    previous, vault, folder = local_user_connector
    connector.remember_selected_project(previous)
    connector.activate(previous, owner_confirm=lambda _: True)
    signing_key = Ed25519PrivateKey.generate()
    public = signing_key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    replacement = WindowsRegisteredProject(
        registration_id="c" * 32,
        record_id="d" * 32,
        origin=previous.origin,
        owner_sub=previous.owner_sub,
        device_id="f9ee4be9-0aec-448e-9873-721ae113ec02",
        fingerprint=hashlib.sha256(public).hexdigest(),
        project_id="e9ee4be9-0aec-448e-9873-721ae113ec02",
        filename_stem=previous.filename_stem,
    )
    vault[(replacement.registration_id, "registration")] = json.dumps(
        {
            "registrationId": replacement.registration_id,
            "recordId": replacement.record_id,
            "origin": replacement.origin,
            "ownerSub": replacement.owner_sub,
            "deviceId": replacement.device_id,
            "fingerprint": replacement.fingerprint,
            "projectId": replacement.project_id,
            "filenameStem": replacement.filename_stem,
        }
    ).encode()
    vault[(replacement.record_id, "key")] = signing_key.private_bytes(
        Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
    )
    monkeypatch.setattr(
        connector,
        "inspect_project_reference",
        lambda **kw: SimpleNamespace(
            fingerprint=(
                previous.fingerprint
                if kw["registration_id"] == previous.registration_id
                else replacement.fingerprint
            )
        ),
    )
    monkeypatch.setattr(
        connector,
        "inspect_owner_selected_project",
        lambda project: WindowsLocalProjectSelection(
            registration_id=project.registration_id,
            record_id=project.record_id,
            device_id=project.device_id,
            project_id=project.project_id,
            filename_stem=project.filename_stem,
            directory=folder,
        ),
    )
    return previous, replacement, vault, folder


@pytest.mark.parametrize(
    "field,value",
    [
        ("origin", "https://untrusted.example"),
        ("owner_sub", "foreign-owner"),
        ("device_id", "19ee4be9-0aec-448e-9873-721ae113ec02"),
        ("project_id", "29ee4be9-0aec-448e-9873-721ae113ec02"),
        ("record_id", "b" * 32),
        ("registration_id", "a" * 32),
        ("fingerprint", "0" * 64),
        ("filename_stem", "another-project"),
    ],
)
def test_repair_rejects_cross_identity_or_reused_keys_before_mutation(
    local_user_connector, monkeypatch: pytest.MonkeyPatch, field: str, value: str
) -> None:
    from dataclasses import replace

    old, candidate, vault, _folder = _staged_repair_candidate(local_user_connector, monkeypatch)
    forged = replace(candidate, **{field: value})
    before = dict(vault)
    with pytest.raises(LocalApprovalDeniedError):
        connector.repair_selected_project(old, forged, owner_confirm=lambda *_: True)
    assert vault == before
    assert connector.selected_project() == old


def test_repair_rejects_foreign_folder_before_any_credential_change(
    local_user_connector, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    old, candidate, vault, folder = _staged_repair_candidate(local_user_connector, monkeypatch)
    unrelated = tmp_path / "foreign"
    unrelated.mkdir()
    monkeypatch.setattr(
        connector,
        "inspect_owner_selected_project",
        lambda project: WindowsLocalProjectSelection(
            project.registration_id,
            project.record_id,
            project.device_id,
            project.project_id,
            project.filename_stem,
            unrelated if project == candidate else folder,
        ),
    )
    before = dict(vault)
    with pytest.raises(LocalApprovalDeniedError):
        connector.repair_selected_project(old, candidate, owner_confirm=lambda *_: True)
    assert vault == before


@pytest.mark.parametrize(
    "corruption",
    [
        "missing-registration",
        "missing-key",
        "invalid-key",
        "wrong-algorithm",
        "wrong-signing-key",
        "missing-selection",
        "foreign-active",
    ],
)
def test_repair_rejects_unverified_new_private_key_or_vault_state(
    local_user_connector, monkeypatch: pytest.MonkeyPatch, corruption: str
) -> None:
    from cryptography.hazmat.primitives.asymmetric import rsa

    old, candidate, vault, _ = _staged_repair_candidate(local_user_connector, monkeypatch)
    if corruption == "missing-registration":
        vault.pop((candidate.registration_id, "registration"))
    elif corruption == "missing-key":
        vault.pop((candidate.record_id, "key"))
    elif corruption == "invalid-key":
        vault[(candidate.record_id, "key")] = b"not a private key"
    elif corruption == "wrong-algorithm":
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        vault[(candidate.record_id, "key")] = key.private_bytes(
            Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
        )
    elif corruption == "wrong-signing-key":
        vault[(candidate.record_id, "key")] = Ed25519PrivateKey.generate().private_bytes(
            Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
        )
    elif corruption == "missing-selection":
        vault.pop((connector._SELECTED_RECORD_ID, "selected"))
    elif corruption == "foreign-active":
        monkeypatch.setattr(connector, "_active", lambda: SimpleNamespace(project=candidate))
    before = dict(vault)
    with pytest.raises(LocalApprovalDeniedError):
        connector.repair_selected_project(old, candidate, owner_confirm=lambda *_: True)
    assert vault == before


def test_repair_refuses_unverifiable_archive_without_switching_old_authority(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    old, candidate, vault, _ = _staged_repair_candidate(local_user_connector, monkeypatch)
    previous_selected = vault[(connector._SELECTED_RECORD_ID, "selected")]
    previous_active = vault[(connector._ACTIVE_RECORD_ID, "active")]
    read = connector.read_credential

    def corrupt_archive(record_id: str, part: str) -> bytes | None:
        if record_id == candidate.registration_id and part == "archived_selected":
            return b"corrupt archive"
        return read(record_id, part)

    monkeypatch.setattr(connector, "read_credential", corrupt_archive)
    with pytest.raises(LocalApprovalDeniedError):
        connector.repair_selected_project(old, candidate, owner_confirm=lambda *_: True)
    assert vault[(connector._SELECTED_RECORD_ID, "selected")] == previous_selected
    assert vault[(connector._ACTIVE_RECORD_ID, "active")] == previous_active


@pytest.mark.parametrize("step", ["delete-old-active", "delete-old-selection", "post-switch"])
def test_repair_restores_old_authority_if_marker_switch_is_interrupted(
    local_user_connector, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    old, candidate, vault, _ = _staged_repair_candidate(local_user_connector, monkeypatch)
    previous_selected = vault[(connector._SELECTED_RECORD_ID, "selected")]
    previous_active = vault[(connector._ACTIVE_RECORD_ID, "active")]
    if step.startswith("delete-old"):
        original_delete = connector.delete_credential
        blocked = (
            connector._ACTIVE_RECORD_ID
            if step == "delete-old-active"
            else connector._SELECTED_RECORD_ID
        )

        def refuse_one(record_id: str, part: str) -> bool:
            if record_id == blocked:
                return False
            return original_delete(record_id, part)

        monkeypatch.setattr(connector, "delete_credential", refuse_one)
    else:
        original_remember = connector.remember_selected_project

        def force_bad_postcondition(project: WindowsRegisteredProject) -> None:
            original_remember(project)
            monkeypatch.setattr(connector, "_active_marker", lambda: {"invalid": True})

        monkeypatch.setattr(connector, "remember_selected_project", force_bad_postcondition)

    with pytest.raises(LocalApprovalDeniedError):
        connector.repair_selected_project(old, candidate, owner_confirm=lambda *_: True)
    assert vault[(connector._SELECTED_RECORD_ID, "selected")] == previous_selected
    assert vault[(connector._ACTIVE_RECORD_ID, "active")] == previous_active
    assert vault[(old.record_id, "key")]


def test_signed_device_dispatch_reads_cloud_added_second_project(
    local_user_connector, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A device-bound project must be usable, not just displayed as Registered."""
    import time

    from kicad_mcp import cloud_windows_scoped_projects as scoped
    from kicad_mcp.cloud_readonly_boundary import LocalReadDeniedError

    project, store, _directory = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    second_id = "4a775779-a8b0-4d64-b287-4539f4823032"
    second_dir = tmp_path / "other"
    second_dir.mkdir()
    (second_dir / "second.kicad_pro").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(scoped, "read_credential", connector.read_credential)
    monkeypatch.setattr(scoped, "create_credential", connector.create_credential)
    monkeypatch.setattr(
        scoped, "read_windows_project_presence", lambda *_: {"projectPresent": True}
    )
    assert scoped.save(project, second_id, second_dir / "second.kicad_pro")
    receipt = HandshakeReceipt(
        device_id=project.device_id, session_id="b390e00c-3260-4d7f-a09f-e816d0b63043"
    )
    selected = connector.inspect_owner_selected_project(project)
    dispatch = connector._dispatcher(project, selected, receipt)
    try:
        frame = json.dumps(
            {
                "kind": "connector.read_request",
                "version": 1,
                "requestId": "0b9fd53b-ff7c-477d-917a-5e921edc2e02",
                "deviceId": project.device_id,
                "projectId": second_id,
                "operation": "project_summary",
                "deadlineUnixMs": int(time.time() * 1000) + 25_000,
            }
        ).encode()
        result = dispatch.read(frame, sequence=1)
        assert result["projectId"] == second_id
        assert result["files"]["projectPresent"] is True
        store.pop((scoped._slot(scoped._identity(project, second_id)), "secondary_project"))
        with pytest.raises(LocalReadDeniedError):
            dispatch.assert_delivery_authorized(
                frame, device_id=receipt.device_id, session_id=receipt.session_id
            )
    finally:
        dispatch.close()


@pytest.mark.asyncio
async def test_foreground_signed_connector_passes_tool_activity_to_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    history: list[str] = []
    receipt = HandshakeReceipt(
        "19ee4be9-0aec-448e-9873-721ae113ec02",
        "39ee4be9-0aec-448e-9873-721ae113ec02",
    )

    async def signed_session(**kwargs: object) -> HandshakeReceipt:
        on_ready = kwargs["on_ready"]
        on_activity = kwargs["on_activity"]
        assert callable(on_ready)
        assert callable(on_activity)
        on_ready(receipt)
        on_activity("Tool call 1: project_summary completed")
        return receipt

    monkeypatch.setattr(connector, "execute_owner_managed_read_session", signed_session)
    runner = connector._session_runner_with_status(signed_session, history.append)
    result = await runner(
        origin="https://cloud.example",
        trusted_origin="https://cloud.example",
        owner_sub="owner",
        device_id=receipt.device_id,
        signing_key=Ed25519PrivateKey.generate(),
        dispatcher_factory=lambda _: None,
        max_reads=1,
    )
    assert result == receipt
    assert history == ["Connected", "Tool call 1: project_summary completed"]


@pytest.mark.asyncio
async def test_windows_connector_native_write_runner_wires_revisions_and_executor(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.cloud_pcb_group_recovery import PcbGroupRecoveryError, PcbGroupRecoveryFence
    from kicad_mcp.cloud_readonly_boundary import OperatorProject

    project, _store, directory = local_user_connector
    markers = directory.parent / "write-markers"
    markers.mkdir(mode=0o700)
    monkeypatch.setattr(
        "kicad_mcp.cloud_windows_write_marker.default_windows_write_marker_directory",
        lambda: markers,
    )
    pcb_content = "(kicad_pcb (version 20240108))"
    (directory / "demo.kicad_pcb").write_text(pcb_content, encoding="utf-8")

    class FakeProject:
        path = str(directory)

    class FakeBoard:
        name = "demo.kicad_pcb"

        def get_project(self) -> object:
            return FakeProject()

        def get_as_string(self) -> str:
            return pcb_content

    monkeypatch.setattr("kicad_mcp.connection.get_board", lambda: FakeBoard())
    if os.name != "nt":
        monkeypatch.setattr(
            "kicad_mcp.cloud_native_write_dispatch.read_operator_board_revision",
            lambda *_: "0" * 64,
        )
    monkeypatch.setattr(
        "kicad_mcp.cloud_native_write_dispatch.execute_verified_signed_pcb_move",
        lambda proof, issuer_key, verified, operator_project, consume_once, **kwargs: {
            "requestId": "test-req",
            "operation": "pcb_move_footprint",
            "nativeCommitted": True,
            "session_id": verified.session_id,
            "project_id": verified.project_id,
        },
    )
    connector.activate(project, owner_confirm=lambda _: True)
    stop = asyncio.Event()
    received_kwargs: dict[str, object] = {}
    issuer_private = Ed25519PrivateKey.generate()
    issuer_public = issuer_private.public_key()
    receipt = HandshakeReceipt(project.device_id, "33333333-3333-4333-8333-333333333333")

    async def fake_session(**kwargs: object) -> HandshakeReceipt:
        received_kwargs.update(kwargs)
        # Exercise dispatcher_factory
        dispatcher_factory = kwargs["dispatcher_factory"]
        assert callable(dispatcher_factory)
        dispatch = dispatcher_factory(receipt)
        dispatch.close()
        stop.set()
        return receipt

    await asyncio.wait_for(
        connector.run_connector(
            stop=stop,
            session_runner=fake_session,
            allow_native_write=True,
            issuer_key=issuer_public,
        ),
        3,
    )
    native_write = received_kwargs["native_write"]
    assert callable(native_write.revisions_preparer)
    revisions = native_write.revisions_preparer(project.project_id)
    assert "expectedBoardSha256" in revisions
    assert callable(native_write.write_executor)

    res = native_write.write_executor(project.project_id, b'{"proof": true}', True)
    assert res["nativeCommitted"] is True
    assert res["session_id"] == receipt.session_id
    assert res["project_id"] == project.project_id
    target = OperatorProject(
        project.device_id, project.project_id, directory, project.filename_stem
    )
    with PcbGroupRecoveryFence(markers).hold(target) as held:
        held.start_group()
    with pytest.raises(PcbGroupRecoveryError):
        native_write.write_executor(project.project_id, b'{"proof": true}', True)


def test_background_task_duplicate_connector_reports_actionable_reason(
    local_user_connector, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from kicad_mcp.cloud_windows_single_instance import CloudConnectorAlreadyRunningError

    project, _store, _folder = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)

    async def duplicate(**_kwargs: object) -> None:
        raise CloudConnectorAlreadyRunningError(
            "Another Cloud Connector is already running in this Windows login."
        )

    monkeypatch.setattr(connector, "run_connector", duplicate)
    result = connector.main(["run"])
    assert result == 2
    output = capsys.readouterr()
    assert "Another Cloud Connector is already running" in output.err
    assert "local owner registration" not in output.err


def test_successful_long_signed_session_refreshs_quickly_without_handshake_flood() -> None:
    assert connector._session_retry_delay(True, 241.0, 0, 0.5) == 2.0
    assert connector._session_retry_delay(True, 16.0, 0, 0.5) == 16.0
    assert connector._session_retry_delay(False, 241.0, 2, 0.5) == 61.0
    assert connector._session_retry_delay(True, 241.0, 3, 1.0) == 3.0


@pytest.mark.asyncio
async def test_foreground_generic_mcp_factory_uses_owner_selection_and_revocation(
    local_user_connector: tuple[WindowsRegisteredProject, dict[tuple[str, str], bytes], Path],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Only an owner-approved foreground session chooses project and edit rights."""
    import kicad_mcp.cloud_windows_write_marker as markers
    from kicad_mcp.cloud_generic_mcp_transport import GenericProjectMcpService

    project, _store, folder = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    selection = WindowsLocalProjectSelection(
        registration_id=project.registration_id,
        record_id=project.record_id,
        device_id=project.device_id,
        project_id=project.project_id,
        filename_stem=project.filename_stem,
        directory=folder,
    )
    key = Ed25519PrivateKey.generate()
    receipt = HandshakeReceipt(
        device_id=project.device_id, session_id="39ee4be9-0aec-448e-9873-721ae113ec02"
    )
    marker_calls: list[tuple[str, str]] = []
    monkeypatch.setattr(markers, "default_windows_write_marker_directory", lambda: tmp_path)

    def fake_consume(_path: Path, sid: str, req: str) -> bool:
        assert _path == tmp_path
        marker_calls.append((sid, req))
        return True

    monkeypatch.setattr(markers, "consume_windows_write_marker", fake_consume)
    seen: list[GenericProjectMcpService] = []

    async def signed_runner(**kwargs: object) -> HandshakeReceipt:
        factory = kwargs["mcp_bridge_factory"]
        assert callable(factory)
        service = factory(receipt)
        assert isinstance(service, GenericProjectMcpService)
        assert service.authorized() is True
        target = service.local_project(project.project_id)
        assert target is not None
        assert target.directory == folder
        assert target.filename_stem == project.filename_stem
        assert service.local_project("39ee4be9-0aec-448e-9873-721ae113ec02") is None
        seen.append(service)
        return receipt

    signed_runner._kicad_supports_folder_browse = True  # type: ignore[attr-defined]

    assert await connector._run_owner_session(project, selection, key, signed_runner) == receipt
    assert len(seen) == 1
    assert seen[0].allow_write is False
    assert seen[0].consume_once is None

    assert (
        await connector._run_owner_session(
            project,
            selection,
            key,
            signed_runner,
            allow_native_write=True,
            issuer_key=key.public_key(),
        )
        == receipt
    )
    assert len(seen) == 2
    assert seen[1].allow_write is True
    assert seen[1].issuer is key.public_key() or seen[1].issuer is not None
    assert seen[1].consume_once is not None
    assert seen[1].consume_once(receipt.session_id, "44444444-4444-4444-8444-444444444444")
    assert marker_calls == [(receipt.session_id, "44444444-4444-4444-8444-444444444444")]
    assert connector.deactivate() is True
    assert seen[1].authorized() is False


@pytest.mark.asyncio
async def test_normal_signed_session_expiration_recovers_without_new_pairing(
    local_user_connector, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A successful session lease expiration must retry, not demand device repair."""
    from websockets.exceptions import ConnectionClosedOK
    from websockets.frames import Close

    from kicad_mcp.cloud_outbound_handshake import CloudHandshakeDeniedError

    project, _store, _folder = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    stop = asyncio.Event()
    attempts = 0
    statuses: list[str] = []

    async def lease_ends(**_kwargs: object) -> HandshakeReceipt:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise CloudHandshakeDeniedError("lease ended") from ConnectionClosedOK(
                Close(1000, "session_expired"), Close(1000, "session_expired"), True
            )
        stop.set()
        return HandshakeReceipt(device_id=project.device_id, session_id="new-lease")

    monkeypatch.setattr(connector, "reconnect_delay_seconds", lambda *_args: 0)
    await asyncio.wait_for(
        connector.run_connector(
            stop=stop, session_runner=lease_ends, status_callback=statuses.append
        ),
        3,
    )
    assert attempts == 2
    assert statuses.count("Connecting") >= 1
    assert not any("policy 1008" in status for status in statuses)
    assert connector.local_state() == "Configured (not connected)"


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["project_missing", "active", "project_disabled", "unavailable"])
async def test_official_windows_foreground_checks_primary_before_socket(
    monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    from types import SimpleNamespace

    from kicad_mcp.cloud_windows_write_issuer import _KICAD_CLOUD_ORIGIN

    project = SimpleNamespace(
        origin=_KICAD_CLOUD_ORIGIN,
        owner_sub="owner",
        device_id=str(uuid4()),
        project_id=str(uuid4()),
    )
    key = Ed25519PrivateKey.generate()
    active = SimpleNamespace(project=project, selected=None, signing_key=key)
    events = []
    stop = asyncio.Event()

    def inspect(*_args: object) -> str:
        events.append("inventory")
        return state

    def legacy_candidates() -> dict[str, Path]:
        # A synthetic identity must never read the physical owner's cache.
        events.append("legacy")
        return {}

    async def attempt(*_args: object, **_kwargs: object):
        events.append("socket")
        stop.set()
        return None

    monkeypatch.setattr(connector, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(connector, "_active", lambda: active)
    monkeypatch.setattr(connector, "_current_authorization", lambda _: True)
    monkeypatch.setattr("kicad_mcp.cloud_device_inventory_status.inspect_inventory", inspect)
    monkeypatch.setattr(
        "kicad_mcp.cloud_legacy_project_migration.legacy_candidates", legacy_candidates
    )
    monkeypatch.setattr(connector, "_attempt_authorized_session", attempt)
    if state == "project_missing":
        with pytest.raises(connector.CloudOwnerReapprovalRequiredError):
            await connector.run_connector(stop=stop, status_callback=lambda _: None)
    else:
        await connector.run_connector(stop=stop, status_callback=lambda _: None)
    expected = {
        "project_missing": ["inventory"],
        "active": ["inventory", "legacy", "socket"],
        "project_disabled": ["inventory", "legacy", "socket"],
        "unavailable": ["inventory", "socket"],
    }
    assert events == expected[state]


@pytest.mark.asyncio
async def test_windows_update_drain_exits_without_reconnecting(
    local_user_connector, monkeypatch
) -> None:
    project, _store, _folder = local_user_connector
    connector.activate(project, owner_confirm=lambda _: True)
    drain = asyncio.Event()
    calls = []

    async def signed_session(**kwargs: object) -> HandshakeReceipt:
        assert kwargs["drain"] is drain
        calls.append("socket")
        drain.set()
        return HandshakeReceipt(project.device_id, str(uuid4()))

    monkeypatch.setattr(connector, "execute_owner_managed_read_session", signed_session)
    await asyncio.wait_for(
        connector.run_connector(
            stop=asyncio.Event(),
            drain=drain,
            session_runner=signed_session,
            status_callback=lambda _: None,
        ),
        2,
    )
    assert calls == ["socket"]
    assert connector.local_state() == "Configured (not connected)"
