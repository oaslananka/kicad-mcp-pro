"""Connector manager status and active-project fail-closed transitions."""

import asyncio
import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from kicad_mcp.services.connector_lifecycle import ConnectorLifecycleManager, ConnectorState

PROJECT = "00000000-0000-4000-8000-000000000002"
DEVICE = "00000000-0000-4000-8000-000000000001"


@pytest.fixture
def registry(tmp_path: Path) -> Path:
    root = tmp_path / "registry"
    root.mkdir(mode=0o700)
    (root / "projects").mkdir(mode=0o700)
    (root / "keys").mkdir(mode=0o700)
    return root


def identity(registry: Path) -> dict[str, str]:
    return {
        "ownerSub": "owner-one",
        "cloudOrigin": "https://kicad-mcp-pro.oaslananka.dev",
        "deviceId": DEVICE,
        "projectId": PROJECT,
        "keySlot": "key-slot",
        "directory": str(registry / "board"),
        "filenameStem": "board",
    }


def test_enabled_marker_without_owned_process_is_unavailable(registry: Path) -> None:
    mgr = ConnectorLifecycleManager(registry_root=registry)
    assert mgr.get_status().state == ConnectorState.OFF
    (registry / "connector-enabled.json").write_text("{}", encoding="utf-8")
    assert mgr.get_status().state == ConnectorState.UNAVAILABLE


@pytest.mark.parametrize("state", ["connected", "connecting"])
def test_fresh_status_requires_matching_process_and_schema(registry: Path, state: str) -> None:
    mgr = ConnectorLifecycleManager(registry_root=registry)
    mgr._owns_authority = True
    with (
        patch.object(mgr, "is_running", return_value=True),
        patch.object(mgr, "_resolve_active_record", return_value=identity(registry)),
        patch("kicad_mcp.services.connector_lifecycle._is_enabled", return_value=True),
        patch.object(mgr, "get_active_project_id", return_value=PROJECT),
        patch(
            "kicad_mcp.services.connector_lifecycle._read_private_json",
            return_value={
                "state": state,
                "updatedAtUnixMs": time.time_ns() // 1_000_000,
                "pid": os.getpid(),
            },
        ),
    ):
        result = mgr.get_status()
    assert result.state == ConnectorState(state)
    assert result.active_project_id == PROJECT


@pytest.mark.parametrize(
    "payload",
    [
        {"state": "connected", "updatedAtUnixMs": 10, "pid": os.getpid()},
        {"state": "connected", "updatedAtUnixMs": "not-int", "pid": os.getpid()},
        {"state": "connected", "updatedAtUnixMs": 10, "pid": -1, "extra": "forged"},
    ],
)
def test_stale_corrupt_and_forged_status_never_becomes_connected(
    registry: Path, payload: dict[str, object]
) -> None:
    mgr = ConnectorLifecycleManager(registry_root=registry)
    mgr._owns_authority = True
    with (
        patch.object(mgr, "is_running", return_value=True),
        patch.object(mgr, "_resolve_active_record", return_value=identity(registry)),
        patch("kicad_mcp.services.connector_lifecycle._is_enabled", return_value=True),
        patch.object(mgr, "get_active_project_id", return_value=PROJECT),
        patch("kicad_mcp.services.connector_lifecycle._read_private_json", return_value=payload),
    ):
        assert mgr.get_status().state == ConnectorState.UNAVAILABLE


def test_status_read_failure_is_unavailable_while_process_runs(registry: Path) -> None:
    mgr = ConnectorLifecycleManager(registry_root=registry)
    mgr._owns_authority = True
    with (
        patch.object(mgr, "is_running", return_value=True),
        patch.object(mgr, "_resolve_active_record", return_value=identity(registry)),
        patch("kicad_mcp.services.connector_lifecycle._is_enabled", return_value=True),
        patch(
            "kicad_mcp.services.connector_lifecycle._read_private_json",
            side_effect=OSError("damaged status"),
        ),
    ):
        assert mgr.get_status().state == ConnectorState.UNAVAILABLE


def test_active_project_requires_exact_verified_pointer(registry: Path) -> None:
    mgr = ConnectorLifecycleManager(registry_root=registry)
    with patch(
        "kicad_mcp.services.connector_lifecycle._single_registered_identity",
        return_value=identity(registry),
    ):
        assert mgr.get_active_project_id() == PROJECT
        with patch(
            "kicad_mcp.services.connector_lifecycle._read_private_json",
            return_value={"activeProjectId": "another-project"},
        ):
            assert mgr.get_active_project_id() is None
            with pytest.raises(ValueError, match="Active project"):
                mgr._resolve_active_record()
        with patch(
            "kicad_mcp.services.connector_lifecycle._read_private_json",
            return_value={"activeProjectId": PROJECT},
        ):
            assert mgr.get_active_project_id() == PROJECT


@pytest.mark.asyncio
async def test_project_switch_rejects_unknown_and_selects_registered_record(
    registry: Path,
) -> None:
    mgr = ConnectorLifecycleManager(registry_root=registry)
    with patch(
        "kicad_mcp.services.connector_lifecycle._single_registered_identity",
        return_value=identity(registry),
    ):
        assert not await mgr.switch_active_project("other")
        assert not (registry / "active_project.json").exists()
        assert await mgr.switch_active_project(PROJECT)
        assert mgr.get_active_project_id() == PROJECT


@pytest.mark.asyncio
async def test_start_fails_closed_without_valid_registration(registry: Path) -> None:
    mgr = ConnectorLifecycleManager(registry_root=registry)
    assert await mgr.start() is False
    assert mgr.get_status().state == ConnectorState.OFF


@pytest.mark.skipif(os.name != "posix", reason="POSIX connector session lock")
@pytest.mark.asyncio
async def test_dashboard_start_preserves_live_foreground_authority(registry: Path) -> None:
    from kicad_mcp.cloud_managed_connector import (
        _ENABLED_FILE,
        _FOREGROUND_FILE,
        _STATUS_FILE,
        ConnectorAlreadyRunningError,
        _connector_session_lock,
        _is_enabled,
        _local_session_authority,
        _write_status,
    )

    mgr = ConnectorLifecycleManager(registry_root=registry)
    record = identity(registry)
    with (
        patch(
            "kicad_mcp.services.connector_lifecycle._single_registered_identity",
            return_value=record,
        ),
        patch("kicad_mcp.cloud_managed_connector._single_registered_identity", return_value=record),
        _connector_session_lock(registry),
        _local_session_authority(registry, True, lambda _: record, record),
    ):
        _write_status(registry, "connected")
        before = {name: (registry / name).read_bytes() for name in (_FOREGROUND_FILE, _STATUS_FILE)}
        assert _is_enabled(registry, record, _FOREGROUND_FILE)
        assert mgr.get_status().state == ConnectorState.UNAVAILABLE
        try:
            with pytest.raises(ConnectorAlreadyRunningError):
                await mgr.start()
        finally:
            if mgr._task is not None:
                mgr._task.cancel()
                await asyncio.gather(mgr._task, return_exceptions=True)
        assert not (registry / _ENABLED_FILE).exists()
        assert _is_enabled(registry, record, _FOREGROUND_FILE)
        assert before == {name: (registry / name).read_bytes() for name in before}


@pytest.mark.skipif(os.name != "posix", reason="POSIX connector session lock")
@pytest.mark.asyncio
async def test_dashboard_stop_cannot_change_another_runner(registry: Path) -> None:
    from kicad_mcp.cloud_managed_connector import (
        _ENABLED_FILE,
        _STATUS_FILE,
        ConnectorAlreadyRunningError,
        _connector_session_lock,
        _identity_state,
        _write_status,
    )
    from kicad_mcp.cloud_pair_keys import _write_private_json

    mgr = ConnectorLifecycleManager(registry_root=registry)
    with _connector_session_lock(registry):
        _write_private_json(registry, _ENABLED_FILE, _identity_state(identity(registry)))
        _write_status(registry, "connected")
        before = {name: (registry / name).read_bytes() for name in (_ENABLED_FILE, _STATUS_FILE)}
        with pytest.raises(ConnectorAlreadyRunningError):
            await mgr.stop()
        assert before == {name: (registry / name).read_bytes() for name in before}


@pytest.mark.skipif(os.name != "posix", reason="POSIX connector session lock")
@pytest.mark.asyncio
async def test_start_returns_only_after_kernel_lock_acquired(registry: Path) -> None:
    from kicad_mcp.cloud_managed_connector import (
        _APPLICATION_FILE,
        _session_lock_held,
    )

    mgr = ConnectorLifecycleManager(registry_root=registry)
    record = identity(registry)

    async def session(_registry: object, stop: object, *_args: object) -> int:
        assert _session_lock_held(registry)
        assert isinstance(stop, asyncio.Event)
        await stop.wait()
        return 0

    with (
        patch(
            "kicad_mcp.services.connector_lifecycle._single_registered_identity",
            return_value=record,
        ),
        patch("kicad_mcp.cloud_managed_connector._run_registered_loop", side_effect=session),
    ):
        try:
            assert await mgr.start()
            assert _session_lock_held(registry)
            assert (registry / _APPLICATION_FILE).exists()
            assert await mgr.stop()
            assert not _session_lock_held(registry)
            assert not (registry / _APPLICATION_FILE).exists()
        finally:
            if mgr._task is not None:
                mgr._task.cancel()
                await asyncio.gather(mgr._task, return_exceptions=True)


@pytest.mark.skipif(os.name != "posix", reason="POSIX connector session lock")
@pytest.mark.asyncio
async def test_failed_dashboard_session_can_retry_without_new_registration(registry: Path) -> None:
    from kicad_mcp.cloud_managed_connector import _APPLICATION_FILE, _session_lock_held

    mgr = ConnectorLifecycleManager(registry_root=registry)
    record = identity(registry)
    lose_connection = asyncio.Event()
    count = 0

    async def session(_registry: object, stop: object, *_args: object) -> int:
        nonlocal count
        count += 1
        if count == 1:
            await lose_connection.wait()
            raise OSError("disposable connection failed")
        assert isinstance(stop, asyncio.Event)
        await stop.wait()
        return 0

    with (
        patch(
            "kicad_mcp.services.connector_lifecycle._single_registered_identity",
            return_value=record,
        ),
        patch("kicad_mcp.cloud_managed_connector._run_registered_loop", side_effect=session),
    ):
        try:
            assert await mgr.start()
            lose_connection.set()
            assert mgr._task is not None
            await mgr._task
            status = mgr.get_status()
            assert status.state == ConnectorState.OFF and status.error
            assert not _session_lock_held(registry)
            assert not (registry / _APPLICATION_FILE).exists()
            assert await mgr.start()
            assert count == 2
            assert await mgr.stop()
            assert mgr.get_status().state == ConnectorState.OFF
        finally:
            if mgr._task is not None and not mgr._task.done():
                mgr._task.cancel()
                await asyncio.gather(mgr._task, return_exceptions=True)


def test_status_without_owned_authority_is_unavailable(registry: Path) -> None:
    mgr = ConnectorLifecycleManager(registry)
    with patch.object(mgr, "is_running", return_value=True):
        assert mgr.get_status().state == ConnectorState.UNAVAILABLE


def test_registration_empty_damaged_and_wrong_origin(registry: Path) -> None:
    mgr = ConnectorLifecycleManager(registry)
    assert mgr.registration_state(None, "https://cloud.example") == "not_registered"
    (registry / "keys" / "pending.pem").write_text("pending", encoding="utf-8")
    assert mgr.registration_state(None, "https://cloud.example") == "needs_attention"
    with (
        patch.object(mgr, "_resolve_active_record", return_value=identity(registry)),
        patch("kicad_mcp.services.connector_lifecycle._load_bound_owner_key"),
    ):
        assert mgr.registration_state(None, "https://other.example") == "needs_attention"


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlink fixture")
def test_symlinked_registry_is_not_fresh(registry: Path) -> None:
    alias = registry.with_name("linked-registry")
    alias.symlink_to(registry, target_is_directory=True)
    assert (
        ConnectorLifecycleManager(alias).registration_state(None, "https://cloud.example")
        == "needs_attention"
    )


@pytest.mark.skipif(os.name != "posix", reason="POSIX connector session lock")
@pytest.mark.asyncio
async def test_configured_service_and_mismatched_project_are_preserved(registry: Path) -> None:
    from kicad_mcp.cloud_managed_connector import (
        _APPLICATION_FILE,
        _ENABLED_FILE,
        ConnectorAlreadyRunningError,
    )

    mgr = ConnectorLifecycleManager(registry)
    enabled = registry / _ENABLED_FILE
    enabled.write_text("existing", encoding="utf-8")
    with pytest.raises(ConnectorAlreadyRunningError):
        await mgr.start()
    assert enabled.read_text() == "existing"
    assert not (registry / _APPLICATION_FILE).exists()
    enabled.unlink()
    with patch.object(mgr, "_resolve_active_record", return_value=identity(registry)):
        assert not await mgr.start(registry / "wrong-project")
    assert not (registry / _APPLICATION_FILE).exists()
    assert await mgr.stop()


@pytest.mark.asyncio
async def test_cancelled_start_does_not_leave_worker(registry: Path) -> None:
    mgr = ConnectorLifecycleManager(registry)
    entered = asyncio.Event()

    async def waiting(**_kwargs: object) -> int:
        entered.set()
        await asyncio.Event().wait()
        return 0

    with patch("kicad_mcp.services.connector_lifecycle._run_connector", side_effect=waiting):
        starter = asyncio.create_task(mgr.start())
        await entered.wait()
        starter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await starter
    assert not mgr.is_running()
    assert await mgr.stop()
