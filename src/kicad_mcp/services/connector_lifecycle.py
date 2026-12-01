"""Application-owned lifecycle manager for the KiCad Cloud Connector.

Manages start, stop, single instance, safe active-project switching,
and status monitoring without requiring systemd on Windows/macOS.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from kicad_mcp.cloud_local_registry import default_registry_root
from kicad_mcp.cloud_managed_connector import (
    _APPLICATION_FILE,
    _CONNECTED_STATUS_MAX_AGE_MS,
    _CONNECTING_STATUS_MAX_AGE_MS,
    _ENABLED_FILE,
    _FOREGROUND_FILE,
    _STATUS_FIELDS,
    _STATUS_FILE,
    ConnectorAlreadyRunningError,
    _identity_state,
    _is_enabled,
    _remove_private_file,
    _run_connector,
    _session_lock_held,
    _write_status,
)
from kicad_mcp.cloud_once import _load_bound_owner_key
from kicad_mcp.cloud_pair_keys import _read_private_json, _write_private_json
from kicad_mcp.cloud_registered_pilot import _single_registered_identity
from kicad_mcp.services.cloud_onboarding import DEFAULT_CLOUD_ORIGIN

_ACTIVE_PROJECT_FILE = "active_project.json"

logger = logging.getLogger(__name__)


class ConnectorState(StrEnum):
    OFF = "off"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    UNAVAILABLE = "unavailable"


@dataclass
class ConnectorStatus:
    state: ConnectorState
    active_project_id: str | None = None
    updated_at: float | None = None
    error: str | None = None


class ConnectorLifecycleManager:
    """Manages the in-process / application-owned Cloud Connector task."""

    def __init__(self, registry_root: Path | None = None) -> None:
        self.root = registry_root if registry_root is not None else default_registry_root()
        self._task: asyncio.Task[int] | None = None
        self._stop_event: asyncio.Event | None = None
        self._lock = asyncio.Lock()
        self._owns_authority = False
        self._failed = False

    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def has_external_connector(self) -> bool:
        return not self.is_running() and (
            os.path.lexists(self.root / _ENABLED_FILE) or _session_lock_held(self.root)
        )

    def get_status(self) -> ConnectorStatus:
        active_proj = self.get_active_project_id()
        if not self.is_running() and (
            os.path.lexists(self.root / _FOREGROUND_FILE) or _session_lock_held(self.root)
        ):
            # A different runner may still issue Cloud reads; never report Off.
            return ConnectorStatus(state=ConnectorState.UNAVAILABLE, active_project_id=active_proj)
        if not os.path.lexists(self.root / _ENABLED_FILE) and not self.is_running():
            return ConnectorStatus(
                state=ConnectorState.OFF,
                active_project_id=active_proj,
                error="Connector stopped unexpectedly" if self._failed else None,
            )

        if not self.is_running():
            return ConnectorStatus(state=ConnectorState.UNAVAILABLE, active_project_id=active_proj)

        return self._running_status(active_proj)

    def _running_status(self, active_proj: str | None) -> ConnectorStatus:
        try:
            if not self._owns_authority or not _is_enabled(
                self.root, self._resolve_active_record(), _APPLICATION_FILE
            ):
                return ConnectorStatus(
                    state=ConnectorState.UNAVAILABLE, active_project_id=active_proj
                )
            status_data = _read_private_json(self.root, _STATUS_FILE)
            raw_state = status_data.get("state")
            updated = status_data.get("updatedAtUnixMs")
            if (
                status_data.keys() != _STATUS_FIELDS
                or type(updated) is not int
                or status_data.get("pid") != os.getpid()
            ):
                return ConnectorStatus(
                    state=ConnectorState.UNAVAILABLE, active_project_id=active_proj
                )
            age = time.time_ns() // 1_000_000 - updated
            if raw_state == "connected" and 0 <= age <= _CONNECTED_STATUS_MAX_AGE_MS:
                return ConnectorStatus(
                    state=ConnectorState.CONNECTED, active_project_id=active_proj
                )
            if raw_state == "connecting" and 0 <= age <= _CONNECTING_STATUS_MAX_AGE_MS:
                return ConnectorStatus(
                    state=ConnectorState.CONNECTING, active_project_id=active_proj
                )
            return ConnectorStatus(state=ConnectorState.UNAVAILABLE, active_project_id=active_proj)
        except (OSError, ValueError):
            return ConnectorStatus(state=ConnectorState.UNAVAILABLE, active_project_id=active_proj)

    @contextmanager
    def _application_authority(
        self, ready: asyncio.Future[bool], project_dir: Path | None
    ) -> Iterator[None]:
        """Publish and revoke only our marker while the worker owns the session lock."""
        if os.path.lexists(self.root / _ENABLED_FILE):
            raise ConnectorAlreadyRunningError(
                "Another Connector is configured. Stop it using its original controls."
            )
        record = self._resolve_active_record()
        if project_dir is not None and (
            record["cloudOrigin"] != DEFAULT_CLOUD_ORIGIN
            or not self._matches_project(record, project_dir)
        ):
            raise ValueError("Selected local project does not match Cloud registration")
        if project_dir is not None:
            _load_bound_owner_key(
                self.root / "keys" / f"{record['keySlot']}.pem",
                record["cloudOrigin"],
                record["deviceId"],
            )
        self._owns_authority = True
        try:
            _write_private_json(
                self.root, _APPLICATION_FILE, _identity_state(record, _APPLICATION_FILE)
            )
            _write_status(self.root, "connecting")
            ready.set_result(True)
            yield
        finally:
            try:
                _remove_private_file(self.root, _APPLICATION_FILE)
                _write_status(self.root, "unavailable")
            finally:
                self._owns_authority = False

    async def _run_owned(
        self, stop: asyncio.Event, ready: asyncio.Future[bool], project_dir: Path | None
    ) -> int:
        try:
            result = await _run_connector(
                root=self.root,
                stop_event=stop,
                application_authority=self._application_authority(ready, project_dir),
            )
            self._failed = not stop.is_set()
            return result
        except Exception as exc:
            self._failed = ready.done() and not stop.is_set()
            if not ready.done():
                ready.set_exception(exc)
            else:
                logger.exception("Application Connector stopped unexpectedly")
            return 1
        finally:
            if not ready.done():
                ready.set_result(False)

    async def start(self, project_dir: Path | None = None) -> bool:
        """Acknowledge startup only after the worker owns the kernel session lock."""
        async with self._lock:
            if self.is_running():
                return False
            ready: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
            self._failed = False
            self._stop_event = asyncio.Event()
            self._task = asyncio.create_task(self._run_owned(self._stop_event, ready, project_dir))
            try:
                return await asyncio.shield(ready) and self.is_running()
            except (OSError, ValueError):
                logger.exception("Cannot start connector: registration or authority unavailable")
                return False
            except asyncio.CancelledError:
                self._task.cancel()
                await asyncio.gather(self._task, return_exceptions=True)
                if ready.done() and not ready.cancelled():
                    ready.exception()
                raise

    async def stop(self) -> bool:
        """Stop only this application's session; never revoke another runner."""
        async with self._lock:
            task = self._task
            if task is None or task.done():
                if (
                    os.path.lexists(self.root / _ENABLED_FILE)
                    or os.path.lexists(self.root / _FOREGROUND_FILE)
                    or _session_lock_held(self.root)
                ):
                    raise ConnectorAlreadyRunningError(
                        "Another Connector is configured. Stop it using its original controls."
                    )
                self._task = None
                self._failed = False
                return True
            if self._stop_event is not None:
                self._stop_event.set()
            if self._owns_authority:
                _remove_private_file(self.root, _APPLICATION_FILE)
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=5.0)
            except TimeoutError:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            except asyncio.CancelledError:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                raise
            finally:
                if task.done():
                    self._task = None
            stopped = not self._owns_authority and not os.path.lexists(
                self.root / _APPLICATION_FILE
            )
            if stopped:
                self._failed = False
            return stopped

    def get_active_project_id(self) -> str | None:
        """Return the unique verified registration, never an arbitrary record."""
        try:
            record = _single_registered_identity(self.root)
            try:
                pointer = _read_private_json(self.root, _ACTIVE_PROJECT_FILE)
            except Exception:
                if os.path.lexists(self.root / _ACTIVE_PROJECT_FILE):
                    return None
                return record["projectId"]
            return (
                record["projectId"]
                if pointer.get("activeProjectId") == record["projectId"]
                else None
            )
        except (OSError, ValueError):
            return None

    def _resolve_active_record(self) -> dict[str, str]:
        record = _single_registered_identity(self.root)
        if self.get_active_project_id() != record["projectId"]:
            raise ValueError("Active project does not match the verified registration")
        return record

    @staticmethod
    def _matches_project(record: dict[str, str], project_dir: Path | None) -> bool:
        if project_dir is None or project_dir.resolve() != Path(record["directory"]).resolve():
            return False
        matches = list(project_dir.glob("*.kicad_pro"))
        return (
            len(matches) == 1 and matches[0].is_file() and matches[0].stem == record["filenameStem"]
        )

    def registration_state(self, project_dir: Path | None, origin: str) -> str:
        """Report local registration only, never a remote grant or connection."""
        try:
            if self.root.is_symlink():
                return "needs_attention"
            folders = (self.root / "projects", self.root / "keys")
            if not any(
                os.path.lexists(path) and (path.is_symlink() or any(path.iterdir()))
                for path in folders
            ):
                return "not_registered"
            record = self._resolve_active_record()
            _load_bound_owner_key(
                self.root / "keys" / f"{record['keySlot']}.pem",
                record["cloudOrigin"],
                record["deviceId"],
            )
            if record["cloudOrigin"] != origin:
                return "needs_attention"
            return (
                "registered" if self._matches_project(record, project_dir) else "different_project"
            )
        except (OSError, ValueError):
            return "needs_attention"

    def set_active_project(self, project_path_or_id: str) -> None:
        """Select only the uniquely verified local registration."""
        record = _single_registered_identity(self.root)
        if project_path_or_id not in (record["projectId"], record["directory"]):
            raise ValueError("Project is not the verified registration")
        _write_private_json(
            self.root, _ACTIVE_PROJECT_FILE, {"activeProjectId": record["projectId"]}
        )

    async def switch_active_project(self, project_id: str) -> bool:
        """Select the registered project; unverified identifiers fail closed."""
        async with self._lock:
            # Never switch the active registry binding under an in-flight read.
            # Stop the connector before selecting another project.
            if self.is_running():
                return self.get_active_project_id() == project_id
            try:
                self.set_active_project(project_id)
            except (OSError, ValueError):
                return False
            return True
