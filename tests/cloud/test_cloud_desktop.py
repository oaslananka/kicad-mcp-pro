"""The desktop app's controller: pair once, serve, pause, and never loop on refusal."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from kicad_mcp.cloud_desktop import DesktopConnector, editing_allowed
from kicad_mcp.cloud_windows_connector import CloudOwnerReapprovalRequiredError
from kicad_mcp.cloud_windows_single_instance import CloudConnectorAlreadyRunningError


@dataclass
class FakePorts:
    device: object | None = None
    project: object | None = None
    pairings: int = 0
    calls: list[str] = field(default_factory=list)
    pair_error: Exception | None = None
    session_error: Exception | None = None
    findings: list[str | Exception] = field(default_factory=list)

    def diagnose(self) -> str:
        self.calls.append("diagnose")
        finding = self.findings.pop(0) if self.findings else "needs_attention"
        if isinstance(finding, Exception):
            raise finding
        return finding

    def pair_again(self) -> None:
        self.calls.append("pair again")
        self.device, self.project, self.session_error = "new device", None, None

    def leave_project(self) -> None:
        self.calls.append("leave")
        self.project, self.session_error = None, None

    def saved_device(self) -> object | None:
        return self.device

    def saved_project(self) -> object | None:
        return self.project

    def pair(self) -> None:
        self.pairings += 1
        if self.pair_error is not None:
            raise self.pair_error
        self.device = "device"

    async def run_device(
        self, device: object, stop: asyncio.Event, status: Callable[[str], None]
    ) -> None:
        await self._session("device", stop, status)

    async def run_project(
        self, project: object, stop: asyncio.Event, status: Callable[[str], None]
    ) -> None:
        await self._session("project", stop, status)

    async def _session(self, kind: str, stop: asyncio.Event, status: Callable[[str], None]) -> None:
        self.calls.append(kind)
        if self.session_error is not None:
            raise self.session_error
        status("Connected")
        await stop.wait()
        self.calls.append(f"{kind} stopped")


async def until(predicate: Callable[[], bool]) -> None:
    for _ in range(500):
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition was not reached")


@pytest.mark.anyio
async def test_first_start_pairs_once_then_waits_for_a_project(tmp_path: Path) -> None:
    ports = FakePorts()
    app = DesktopConnector(ports, tmp_path)
    task = asyncio.create_task(app.serve())
    await until(lambda: app.status == "waiting_for_project")
    assert ports.pairings == 1
    assert ports.calls == ["device"]
    app.quit()
    await task
    assert ports.calls == ["device", "device stopped"]


@pytest.mark.anyio
async def test_pause_disconnects_and_survives_a_restart(tmp_path: Path) -> None:
    ports = FakePorts(device="device", project="project")
    app = DesktopConnector(ports, tmp_path)
    task = asyncio.create_task(app.serve())
    await until(lambda: app.status == "online")

    app.pause()
    await until(lambda: app.status == "paused")
    assert ports.calls == ["project", "project stopped"]
    app.quit()
    await task

    again = DesktopConnector(ports, tmp_path)
    second = asyncio.create_task(again.serve())
    await until(lambda: again.status == "paused")
    await asyncio.sleep(0.05)
    assert ports.calls == ["project", "project stopped"]

    again.resume()
    await until(lambda: again.status == "online")
    again.quit()
    await second


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("error", "status"),
    [
        (CloudOwnerReapprovalRequiredError(), "needs_attention"),
        (CloudConnectorAlreadyRunningError(), "already_running"),
        (RuntimeError("unexpected"), "needs_attention"),
    ],
)
async def test_a_refused_session_waits_for_the_person(
    tmp_path: Path, error: Exception, status: str
) -> None:
    ports = FakePorts(device="device", project="project", session_error=error)
    app = DesktopConnector(ports, tmp_path)
    task = asyncio.create_task(app.serve())
    await until(lambda: app.status == status)
    await asyncio.sleep(0.05)
    assert [call for call in ports.calls if call != "diagnose"] == ["project"]
    assert ports.pairings == 0
    app.quit()
    await task


@pytest.mark.anyio
async def test_declined_pairing_is_not_repeated_until_the_person_retries(tmp_path: Path) -> None:
    ports = FakePorts(pair_error=ValueError("declined"))
    app = DesktopConnector(ports, tmp_path)
    task = asyncio.create_task(app.serve())
    await until(lambda: app.status == "needs_attention")
    await asyncio.sleep(0.05)
    assert ports.pairings == 1
    ports.pair_error = None
    app.resume()
    await until(lambda: app.status == "waiting_for_project")
    assert ports.pairings == 2
    app.quit()
    await task


@pytest.mark.anyio
async def test_a_dropped_network_is_retried(tmp_path: Path) -> None:
    ports = FakePorts(device="device", project="project", session_error=OSError("down"))
    app = DesktopConnector(ports, tmp_path, retry_seconds=0.01)
    task = asyncio.create_task(app.serve())
    await until(lambda: ports.calls.count("project") >= 2)
    assert app.status in {"offline", "connecting"}
    ports.session_error = None
    await until(lambda: app.status == "online")
    app.quit()
    await task


@pytest.mark.anyio
@pytest.mark.parametrize(
    "message",
    ["Connection interrupted; retrying", "Disconnected — reconnecting", "Reconnecting"],
)
async def test_a_lost_connection_is_not_shown_as_online(tmp_path: Path, message: str) -> None:
    seen: list[str] = []

    class Dropping(FakePorts):
        async def run_project(
            self, project: object, stop: asyncio.Event, status: Callable[[str], None]
        ) -> None:
            status("Connected")
            status(message)
            await stop.wait()

    app = DesktopConnector(
        Dropping(device="device", project="project"), tmp_path, on_status=seen.append
    )
    task = asyncio.create_task(app.serve())
    await until(lambda: "online" in seen and app.status == "offline")
    app.quit()
    await task


@pytest.mark.anyio
async def test_editing_starts_on_and_a_change_reconnects_and_is_remembered(tmp_path: Path) -> None:
    ports = FakePorts(device="device", project="project")
    app = DesktopConnector(ports, tmp_path)
    assert editing_allowed(tmp_path)
    task = asyncio.create_task(app.serve())
    await until(lambda: app.status == "online")

    app.toggle_editing()
    await until(lambda: ports.calls == ["project", "project stopped", "project"])
    assert not editing_allowed(tmp_path)

    app.toggle_editing()
    await until(lambda: ports.calls.count("project") == 3)
    assert editing_allowed(tmp_path)
    app.quit()
    await task


@pytest.mark.anyio
async def test_a_project_removed_in_cloud_does_not_stop_the_app(tmp_path: Path) -> None:
    class Detached(FakePorts):
        def diagnose(self) -> str:
            self.project, self.session_error = None, None
            return super().diagnose()

    ports = Detached(
        device="device",
        project="project",
        session_error=CloudOwnerReapprovalRequiredError(),
        findings=["recovered"],
    )
    app = DesktopConnector(ports, tmp_path)
    task = asyncio.create_task(app.serve())
    await until(lambda: app.status == "waiting_for_project")
    assert ports.calls == ["project", "diagnose", "device"]
    app.quit()
    await task


@pytest.mark.anyio
async def test_a_repair_that_does_not_help_is_tried_once(tmp_path: Path) -> None:
    ports = FakePorts(
        device="device",
        project="project",
        session_error=CloudOwnerReapprovalRequiredError(),
        findings=["recovered", "recovered", "recovered"],
    )
    app = DesktopConnector(ports, tmp_path)
    task = asyncio.create_task(app.serve())
    await until(lambda: app.status == "needs_attention")
    await asyncio.sleep(0.05)
    assert ports.calls == ["project", "diagnose"] * 2
    app.quit()
    await task


@pytest.mark.anyio
async def test_a_computer_removed_in_cloud_pairs_again_only_on_request(tmp_path: Path) -> None:
    ports = FakePorts(
        device="device",
        project="project",
        session_error=CloudOwnerReapprovalRequiredError(),
        findings=["removed"],
    )
    app = DesktopConnector(ports, tmp_path)
    task = asyncio.create_task(app.serve())
    await until(lambda: app.status == "removed")
    app.leave_project()  # belongs to another status
    await asyncio.sleep(0.05)
    assert ports.calls == ["project", "diagnose"]

    app.resume()
    await until(lambda: app.status == "waiting_for_project")
    assert ports.calls == ["project", "diagnose", "pair again", "device"]
    app.quit()
    await task


@pytest.mark.anyio
async def test_a_missing_folder_can_be_retried_or_left_behind(tmp_path: Path) -> None:
    ports = FakePorts(
        device="device",
        project="project",
        session_error=ValueError("folder"),
        findings=["folder_missing", "folder_missing"],
    )
    app = DesktopConnector(ports, tmp_path)
    task = asyncio.create_task(app.serve())
    await until(lambda: app.status == "folder_missing")
    app.resume()
    await until(lambda: ports.calls.count("diagnose") == 2 and app.status == "folder_missing")
    assert "leave" not in ports.calls

    app.leave_project()
    await until(lambda: app.status == "waiting_for_project")
    assert ports.calls[-2:] == ["leave", "device"]
    app.quit()
    await task


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("finding", "status"), [("offline", "offline"), (OSError("vault"), "needs_attention")]
)
async def test_a_refusal_without_an_answer_is_not_blamed_on_the_person(
    tmp_path: Path, finding: str | Exception, status: str
) -> None:
    ports = FakePorts(
        device="device", project="project", session_error=ValueError(), findings=[finding]
    )
    app = DesktopConnector(ports, tmp_path, retry_seconds=5)
    task = asyncio.create_task(app.serve())
    await until(lambda: app.status == status)
    ports.session_error = None
    app.resume()
    await until(lambda: app.status == "online")
    app.quit()
    await task
