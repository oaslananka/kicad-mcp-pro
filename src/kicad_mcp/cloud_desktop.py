"""Run the owner's Cloud Connector for the desktop app, without a terminal.

The controller only decides *when* to run the existing Connector core. Pairing,
signed sessions, permissions and backups stay where they already are.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from kicad_mcp.cloud_windows_single_instance import CloudConnectorAlreadyRunningError

_PAUSED_MARKER = "paused"
_READ_ONLY_MARKER = "read-only"
_ONLINE = ("Connected", "Cloud acknowledged this device's signed session")


def editing_allowed(state_dir: Path) -> bool:
    """Whether apps may edit projects here; on until the person turns it off."""
    return not (state_dir / _READ_ONLY_MARKER).exists()


class DesktopPorts(Protocol):
    """The parts of the Connector the app drives."""

    def saved_device(self) -> object | None:
        """Return the paired device, if this computer has one."""

    def saved_project(self) -> object | None:
        """Return the selected project, if there is one."""

    def pair(self) -> None:
        """Pair this computer; blocks until the person approves in the browser."""

    async def run_device(
        self, device: object, stop: asyncio.Event, status: Callable[[str], None]
    ) -> None:
        """Stay online without a project until one is chosen or ``stop`` is set."""

    async def run_project(
        self, project: object, stop: asyncio.Event, status: Callable[[str], None]
    ) -> None:
        """Serve the selected project until ``stop`` is set."""


class DesktopConnector:
    """Keep the Connector running unless the person paused it or it was refused.

    ``serve``, ``pause``, ``resume``, ``toggle_editing`` and ``quit`` belong to one event loop.
    """

    def __init__(
        self,
        ports: DesktopPorts,
        state_dir: Path,
        *,
        on_status: Callable[[str], None] | None = None,
        retry_seconds: float = 15.0,
    ) -> None:
        """Remember where the pause choice is kept and who wants status changes."""
        self._ports = ports
        self._paused_marker = state_dir / _PAUSED_MARKER
        self._read_only_marker = state_dir / _READ_ONLY_MARKER
        self._on_status = on_status
        self._retry_seconds = retry_seconds
        self._wake = asyncio.Event()
        self._stop = asyncio.Event()
        self._quit = False
        self.status = "starting"

    @property
    def paused(self) -> bool:
        """Whether the person asked to stay disconnected."""
        return self._paused_marker.exists()

    def pause(self) -> None:
        """Disconnect now and stay disconnected, also after a restart."""
        self._paused_marker.parent.mkdir(parents=True, exist_ok=True)
        self._paused_marker.touch()
        self._interrupt()

    def resume(self) -> None:
        """Connect again, or retry after a refusal."""
        self._paused_marker.unlink(missing_ok=True)
        self._interrupt()

    def toggle_editing(self) -> None:
        """Turn editing on or off and reconnect, so the change applies at once."""
        if self._read_only_marker.exists():
            self._read_only_marker.unlink(missing_ok=True)
        else:
            self._read_only_marker.parent.mkdir(parents=True, exist_ok=True)
            self._read_only_marker.touch()
        self._interrupt()

    def quit(self) -> None:
        """Disconnect and end ``serve``."""
        self._quit = True
        self._interrupt()

    def _interrupt(self) -> None:
        self._stop.set()
        self._wake.set()

    def _set(self, status: str) -> None:
        if status == self.status:
            return
        self.status = status
        if self._on_status is not None:
            self._on_status(status)

    def _connector_said(self, message: str) -> None:
        lowered = message.lower()
        if message in _ONLINE:
            self._set("online" if self._ports.saved_project() else "waiting_for_project")
        elif any(word in lowered for word in ("reconnect", "disconnected", "interrupted")):
            self._set("offline")
        elif message == "Connecting":
            self._set("connecting")

    async def serve(self) -> None:
        """Run until ``quit``."""
        while not self._quit:
            self._wake.clear()
            self._stop = asyncio.Event()
            if self.paused:
                self._set("paused")
                await self._wake.wait()
                continue
            try:
                await self._run_once()
            except CloudConnectorAlreadyRunningError:
                await self._wait_for_person("already_running")
            except ValueError:  # includes a refused session that needs the owner
                await self._wait_for_person("needs_attention")
            except OSError:
                self._set("offline")
                await self._wait(self._retry_seconds)
            except Exception as exc:  # noqa: BLE001 - a tray app must not vanish silently
                # The type only: messages can carry local paths.
                print(f"Connector stopped: {type(exc).__name__}", file=sys.stderr)
                await self._wait_for_person("needs_attention")

    async def _run_once(self) -> None:
        device = self._ports.saved_device()
        project = self._ports.saved_project()
        if device is None and project is None:
            self._set("pairing")
            await asyncio.to_thread(self._ports.pair)
            return
        self._set("connecting")
        if project is None:
            await self._ports.run_device(device, self._stop, self._connector_said)
        else:
            await self._ports.run_project(project, self._stop, self._connector_said)
        # A session that ended by itself without choosing a project must not spin.
        if not self._stop.is_set() and self._ports.saved_project() == project:
            await self._wait(self._retry_seconds)

    async def _wait_for_person(self, status: str) -> None:
        self._set(status)
        if not self._wake.is_set():
            await self._wake.wait()

    async def _wait(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
        except TimeoutError:
            pass
