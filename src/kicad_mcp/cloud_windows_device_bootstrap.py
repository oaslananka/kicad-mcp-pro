"""One owner-approved Windows device identity before any KiCad project is selected.

The Cloud UI can choose a project after the signed device connects. Until then,
only opaque folder selection messages are permitted on its signed socket.
No implicit file reads, project grants, native writes, or background services.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_pem_private_key,
)

from kicad_mcp.cloud_folder_browse_receiver import (
    BrowserFolderService,
    default_bindings_file,
)
from kicad_mcp.cloud_local_folder_browser import LocalFolderBrowser
from kicad_mcp.cloud_local_registry import _STEM, _UUID
from kicad_mcp.cloud_outbound_handshake import (
    execute_owner_folder_only_session,
)
from kicad_mcp.cloud_pair_keys import LocalApprovalDeniedError
from kicad_mcp.cloud_windows_binding import inspect_local_binding
from kicad_mcp.cloud_windows_credentials import create_credential, read_credential
from kicad_mcp.cloud_windows_enrollment import (
    WindowsEnrolledDevice,
    WindowsRegisteredProject,
)
from kicad_mcp.cloud_windows_local_selection import bind_owner_selected_project
from kicad_mcp.cloud_windows_project_path import read_windows_project_presence
from kicad_mcp.cloud_windows_project_record import inspect_project_reference
from kicad_mcp.cloud_windows_single_instance import owner_connector_instance

_PROJECT_SUFFIX = ".kicad_pro"
_DEVICE_SELECTION_SLOT = "2" * 32
_MARKER_FIELDS = frozenset({"recordId", "origin", "ownerSub", "deviceId", "fingerprint"})
_DENIED = "Saved Cloud device identity is unavailable."


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    if len({key for key, _ in pairs}) != len(pairs):
        raise LocalApprovalDeniedError(_DENIED)
    return dict(pairs)


def selected_device() -> WindowsEnrolledDevice | None:
    """Inspect the current-user vault and independently verify the saved key binding."""
    if os.name != "nt":
        raise LocalApprovalDeniedError(_DENIED)
    raw = read_credential(_DEVICE_SELECTION_SLOT, "selected")
    if raw is None:
        return None
    if len(raw) > 1024:
        raise LocalApprovalDeniedError(_DENIED)
    try:
        marker = json.loads(raw, object_pairs_hook=_unique)
        if (
            not isinstance(marker, dict)
            or set(marker) != _MARKER_FIELDS
            or not all(isinstance(value, str) for value in marker.values())
        ):
            raise LocalApprovalDeniedError(_DENIED)
        identity = WindowsEnrolledDevice(
            record_id=marker["recordId"],
            origin=marker["origin"],
            owner_sub=marker["ownerSub"],
            device_id=marker["deviceId"],
            fingerprint=marker["fingerprint"],
        )
        verified = inspect_local_binding(
            record_id=identity.record_id,
            expected_origin=identity.origin,
            expected_owner_sub=identity.owner_sub,
            expected_device_id=identity.device_id,
        )
        if verified.fingerprint != identity.fingerprint:
            raise LocalApprovalDeniedError(_DENIED)
        return identity
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise LocalApprovalDeniedError(_DENIED) from exc


def remember_device(device: WindowsEnrolledDevice) -> None:
    """Create-only marker; re-running the same command cannot invent another device."""
    if os.name != "nt" or not isinstance(device, WindowsEnrolledDevice):
        raise LocalApprovalDeniedError(_DENIED)
    document = {
        "recordId": device.record_id,
        "origin": device.origin,
        "ownerSub": device.owner_sub,
        "deviceId": device.device_id,
        "fingerprint": device.fingerprint,
    }
    blob = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    previous = selected_device()
    if previous is not None:
        if previous != device:
            raise LocalApprovalDeniedError("A different device is already paired on this computer.")
        return
    create_credential(_DEVICE_SELECTION_SLOT, "selected", blob)
    if selected_device() != device:
        raise LocalApprovalDeniedError(_DENIED)


def _device_marker_payload(device: WindowsEnrolledDevice) -> bytes:
    return json.dumps(
        {
            "recordId": device.record_id,
            "origin": device.origin,
            "ownerSub": device.owner_sub,
            "deviceId": device.device_id,
            "fingerprint": device.fingerprint,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()


def _verify_browser_repair_archive(
    project: WindowsRegisteredProject,
    previous: WindowsEnrolledDevice,
    replacement: WindowsEnrolledDevice,
) -> None:
    """Prove that the browser-repaired project replaces this owner's old folder."""
    from kicad_mcp.cloud_windows_connector import (
        _load_project_from_marker,
        selected_project,
    )
    from kicad_mcp.cloud_windows_local_selection import inspect_owner_selected_project

    archived = read_credential(project.registration_id, "archived_selected")
    if not isinstance(archived, bytes) or not 1 <= len(archived) <= 1024:
        raise LocalApprovalDeniedError(_DENIED)
    try:
        marker = json.loads(archived, object_pairs_hook=_unique)
        if not isinstance(marker, dict) or set(marker) != {
            "registrationId",
            "recordId",
            "deviceId",
            "projectId",
        }:
            raise LocalApprovalDeniedError(_DENIED)
        old_project = _load_project_from_marker(marker)
    except (ValueError, TypeError, KeyError) as exc:
        raise LocalApprovalDeniedError(_DENIED) from exc
    if (
        old_project.record_id != previous.record_id
        or old_project.device_id != previous.device_id
        or old_project.fingerprint != previous.fingerprint
        or old_project.origin != replacement.origin
        or old_project.owner_sub != replacement.owner_sub
        or old_project.project_id == project.project_id
        or old_project.device_id == replacement.device_id
        or selected_project() != project
    ):
        raise LocalApprovalDeniedError(_DENIED)
    old_binding = inspect_owner_selected_project(old_project)
    new_binding = inspect_owner_selected_project(project)
    if (
        old_binding.directory != new_binding.directory
        or old_binding.filename_stem != new_binding.filename_stem
    ):
        raise LocalApprovalDeniedError(_DENIED)


def _restore_stale_device_marker(old_bytes: bytes, new_bytes: bytes) -> None:
    """Roll back our failed selection change without touching foreign records."""
    from kicad_mcp.cloud_windows_credentials import delete_credential

    current = read_credential(_DEVICE_SELECTION_SLOT, "selected")
    if current == new_bytes:
        if not delete_credential(_DEVICE_SELECTION_SLOT, "selected"):
            raise LocalApprovalDeniedError(_DENIED)
    elif current is not None:
        # Another owner's selection is never ours to undo.
        raise LocalApprovalDeniedError(_DENIED)
    create_credential(_DEVICE_SELECTION_SLOT, "selected", old_bytes)


def _reconcile_browser_repaired_device(
    project: WindowsRegisteredProject,
    previous: WindowsEnrolledDevice,
    replacement: WindowsEnrolledDevice,
) -> None:
    """Switch a stale device marker only after a verified owner browser repair."""
    from kicad_mcp.cloud_windows_connector import selected_project
    from kicad_mcp.cloud_windows_credentials import delete_credential

    _verify_browser_repair_archive(project, previous, replacement)
    old_bytes = _device_marker_payload(previous)
    new_bytes = _device_marker_payload(replacement)
    with owner_connector_instance():
        if (
            selected_project() != project
            or selected_device() != previous
            or read_credential(_DEVICE_SELECTION_SLOT, "selected") != old_bytes
        ):
            raise LocalApprovalDeniedError(_DENIED)
        archived_device = read_credential(project.registration_id, "archived_device_selected")
        if archived_device is None:
            create_credential(project.registration_id, "archived_device_selected", old_bytes)
            if read_credential(project.registration_id, "archived_device_selected") != old_bytes:
                raise LocalApprovalDeniedError(_DENIED)
        elif archived_device != old_bytes:
            raise LocalApprovalDeniedError(_DENIED)
        if not delete_credential(_DEVICE_SELECTION_SLOT, "selected"):
            raise LocalApprovalDeniedError(_DENIED)
        try:
            create_credential(_DEVICE_SELECTION_SLOT, "selected", new_bytes)
            if selected_device() != replacement:
                raise LocalApprovalDeniedError(_DENIED)
        except Exception:
            _restore_stale_device_marker(old_bytes, new_bytes)
            raise LocalApprovalDeniedError(_DENIED) from None


def remember_existing_project_device(
    project: WindowsRegisteredProject, *, allow_repair_migration: bool = False
) -> None:
    """Reuse a verified project; reconcile only an owner-approved repaired identity."""
    from kicad_mcp.cloud_windows_connector import selected_project

    if not isinstance(project, WindowsRegisteredProject) or selected_project() != project:
        raise LocalApprovalDeniedError(_DENIED)
    device = WindowsEnrolledDevice(
        record_id=project.record_id,
        origin=project.origin,
        owner_sub=project.owner_sub,
        device_id=project.device_id,
        fingerprint=project.fingerprint,
    )
    previous = selected_device()
    if previous is None or previous == device:
        remember_device(device)
    elif allow_repair_migration:
        _reconcile_browser_repaired_device(project, previous, device)
    else:
        raise LocalApprovalDeniedError(_DENIED)


def verified_device_key(device: WindowsEnrolledDevice) -> Ed25519PrivateKey:
    """Re-check the actual current-user key before any outgoing signed connection."""
    if selected_device() != device:
        raise LocalApprovalDeniedError(_DENIED)
    raw = read_credential(device.record_id, "key")
    if raw is None:
        raise LocalApprovalDeniedError(_DENIED)
    key = load_pem_private_key(raw, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise LocalApprovalDeniedError(_DENIED)
    public = key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    if hashlib.sha256(public).hexdigest() != device.fingerprint:
        raise LocalApprovalDeniedError(_DENIED)
    return key


def adopt_browser_project(
    device: WindowsEnrolledDevice, project_id: str, selected_file: Path
) -> bool:
    """Adopt ONLY an explicitly owner-picked Cloud project UUID and native file.

    The Cloud app must have already verified owner session, CSRF and the
    signed folder binding request. A device-only identity never grants writes.
    """
    from kicad_mcp.cloud_windows_connector import (
        activate,
        remember_selected_project,
        selected_project,
    )

    if (
        selected_device() != device
        or selected_project() is not None
        or not isinstance(project_id, str)
        or _UUID.fullmatch(project_id) is None
        or not isinstance(selected_file, Path)
        or not selected_file.is_absolute()
        or selected_file.is_symlink()
        or selected_file.is_junction()
        or selected_file.suffix.lower() != _PROJECT_SUFFIX
        or _STEM.fullmatch(selected_file.stem) is None
        or not any(read_windows_project_presence(selected_file.parent, selected_file.stem).values())
    ):
        raise LocalApprovalDeniedError(_DENIED)
    registration_id = uuid.uuid4().hex
    project = WindowsRegisteredProject(
        registration_id=registration_id,
        record_id=device.record_id,
        origin=device.origin,
        owner_sub=device.owner_sub,
        device_id=device.device_id,
        fingerprint=device.fingerprint,
        project_id=project_id,
        filename_stem=selected_file.stem,
    )
    document = {
        "registrationId": project.registration_id,
        "recordId": project.record_id,
        "origin": project.origin,
        "ownerSub": project.owner_sub,
        "deviceId": project.device_id,
        "fingerprint": project.fingerprint,
        "projectId": project.project_id,
        "filenameStem": project.filename_stem,
    }
    create_credential(
        registration_id, "registration", json.dumps(document, sort_keys=True).encode()
    )
    inspect_project_reference(
        registration_id=registration_id,
        record_id=device.record_id,
        expected_origin=device.origin,
        expected_owner_sub=device.owner_sub,
        expected_device_id=device.device_id,
        expected_project_id=project_id,
        expected_filename_stem=selected_file.stem,
    )
    bind_owner_selected_project(project, selected_file.parent, owner_confirm=lambda _path: True)
    remember_selected_project(project)
    activate(project, owner_confirm=lambda _project: True)
    return True


def _folder_service(device: WindowsEnrolledDevice) -> BrowserFolderService:
    from kicad_mcp.cloud_windows_connector import selected_project

    return BrowserFolderService(
        LocalFolderBrowser([], default_bindings_file()),
        authorization=lambda: selected_device() == device and selected_project() is None,
        on_bound=lambda project_id, chosen: adopt_browser_project(device, project_id, chosen),
    )


def restore_existing_project(device: WindowsEnrolledDevice) -> bool:
    """Under the owner mutex, restore only a verified, previously bound project."""
    from kicad_mcp.cloud_device_inventory_status import inspect_inventory
    from kicad_mcp.cloud_windows_connector import selected_project
    from kicad_mcp.cloud_windows_scoped_projects import existing_targets, resolve

    if selected_device() != device or selected_project() is not None:
        return False
    targets = existing_targets(device)
    if not targets:
        return False
    key = verified_device_key(device)
    for target in targets[:25]:
        state = inspect_inventory(
            device.origin, device.owner_sub, device.device_id, target.project_id, key
        )
        if state in {"device_disabled", "device_revoked", "unverified", "unavailable"}:
            return False
        if state != "active":
            continue
        if selected_device() != device or resolve(device, target.project_id) != target:
            raise LocalApprovalDeniedError(_DENIED)
        return adopt_browser_project(
            device, target.project_id, target.directory / (target.filename_stem + _PROJECT_SUFFIX)
        )
    return False


def _restore_device_projects(
    device: WindowsEnrolledDevice, status_callback: Callable[[str], None]
) -> bool:
    from kicad_mcp.cloud_origin import KICAD_CLOUD_ORIGIN
    from kicad_mcp.cloud_windows_connector import selected_project

    if device.origin == KICAD_CLOUD_ORIGIN:
        from kicad_mcp.cloud_legacy_project_migration import legacy_candidates
        from kicad_mcp.cloud_windows_scoped_projects import migrate_legacy

        if legacy_candidates():
            migrate_legacy(
                device,
                verified_device_key(device),
                lambda: selected_device() == device and selected_project() is None,
                None,
            )
        if restore_existing_project(device):
            status_callback("Restored an existing Cloud project on this device.")
            return True
    return False


async def _wait_device_retry(delay: float, drain: asyncio.Event | None) -> None:
    if drain is None:
        await asyncio.sleep(delay)
    else:
        try:
            await asyncio.wait_for(drain.wait(), timeout=delay)
        except TimeoutError:
            pass


async def _attempt_device_session(
    device: WindowsEnrolledDevice,
    status_callback: Callable[[str], None],
    drain: asyncio.Event | None,
    failures: int,
) -> int | None:
    from kicad_mcp.cloud_windows_connector import (
        CloudOwnerReapprovalRequiredError,
        _is_remote_policy_rejection,
    )

    try:
        await execute_owner_folder_only_session(
            origin=device.origin,
            trusted_origin=device.origin,
            owner_sub=device.owner_sub,
            device_id=device.device_id,
            signing_key=verified_device_key(device),
            folder_service_factory=lambda _receipt: _folder_service(device),
            on_ready=lambda _receipt: status_callback(
                "Cloud acknowledged this device's signed session"
            ),
            on_activity=status_callback,
            drain=drain,
        )
        return 0
    except (OSError, ValueError) as exc:
        if drain is not None and drain.is_set():
            return None
        if _is_remote_policy_rejection(exc):
            raise CloudOwnerReapprovalRequiredError(
                "Cloud denied the signed device session."
            ) from exc
        status_callback("Connection interrupted; retrying")
        return failures + 1


def _device_draining(drain: asyncio.Event | None) -> bool:
    return drain is not None and drain.is_set()


async def run_device_only(
    device: WindowsEnrolledDevice,
    *,
    status_callback: Callable[[str], None],
    drain: asyncio.Event | None = None,
) -> None:
    """Reuse the owner key; retry signed network sessions until a folder is bound."""
    from kicad_mcp.cloud_windows_connector import (
        selected_project,
    )

    with owner_connector_instance(reuse_if_held=True):
        if _device_draining(drain):
            return
        if _restore_device_projects(device, status_callback):
            return
        failures = 0
        while selected_project() is None and not _device_draining(drain):
            if selected_device() != device:
                raise LocalApprovalDeniedError(_DENIED)
            status_callback("Connecting")
            next_failures = await _attempt_device_session(device, status_callback, drain, failures)
            if next_failures is None:
                return
            failures = next_failures
            if _device_draining(drain):
                return
            if selected_project() is None:
                delay = min(20, 1 + failures * 2)
                await _wait_device_retry(delay, drain)
        if _device_draining(drain):
            return
    status_callback("Project selected in Cloud; switching to local KiCad MCP tools")


def _archive_detached_markers(
    project: WindowsRegisteredProject,
    slots: tuple[tuple[str, str, str], ...],
    saved: dict[tuple[str, str], bytes | None],
) -> None:
    for slot, part, archive in slots:
        old = saved[(slot, part)]
        if read_credential(slot, part) != old:
            raise LocalApprovalDeniedError(_DENIED)
        if old is not None:
            if read_credential(project.registration_id, archive) is None:
                create_credential(project.registration_id, archive, old)
            if read_credential(project.registration_id, archive) != old:
                raise LocalApprovalDeniedError(_DENIED)


def _remove_detached_markers(
    device: WindowsEnrolledDevice,
    slots: tuple[tuple[str, str, str], ...],
    saved: dict[tuple[str, str], bytes | None],
) -> None:
    from kicad_mcp.cloud_windows_credentials import delete_credential

    for slot, part, _ in slots:
        old = saved[(slot, part)]
        if selected_device() != device or read_credential(slot, part) != old:
            raise LocalApprovalDeniedError(_DENIED)
        if old is not None and not delete_credential(slot, part):
            raise LocalApprovalDeniedError(_DENIED)


def detach_missing_project(
    device: WindowsEnrolledDevice,
    project: WindowsRegisteredProject,
    stop_previous: Callable[[], bool],
) -> None:
    """Drop only a verified deleted Cloud project's local selection, never its files.

    The caller holds the owner mutex and has just authenticated project_missing.
    Archive before deleting active first, selected last: a crash before the last
    deletion leaves the same selected project available for another diagnosis.
    """
    from kicad_mcp import cloud_windows_connector as connector

    if (
        selected_device() != device
        or connector.selected_project() != project
        or (
            project.record_id,
            project.origin,
            project.owner_sub,
            project.device_id,
            project.fingerprint,
        )
        != (device.record_id, device.origin, device.owner_sub, device.device_id, device.fingerprint)
        or owner_recovery_pending()
    ):
        raise LocalApprovalDeniedError(_DENIED)
    slots = (
        (connector._ACTIVE_RECORD_ID, "active", "detached_active"),
        (connector._SELECTED_RECORD_ID, "selected", "detached_selected"),
    )
    saved = {(slot, part): read_credential(slot, part) for slot, part, _ in slots}
    if saved[(connector._SELECTED_RECORD_ID, "selected")] is None:
        raise LocalApprovalDeniedError(_DENIED)
    if saved[(connector._ACTIVE_RECORD_ID, "active")] is not None:
        active = connector._active()
        if active is None or active.project != project:
            raise LocalApprovalDeniedError(_DENIED)
    if not stop_previous():
        raise LocalApprovalDeniedError(_DENIED)
    if selected_device() != device or connector.selected_project() != project:
        raise LocalApprovalDeniedError(_DENIED)
    _archive_detached_markers(project, slots, saved)
    _remove_detached_markers(device, slots, saved)
    if selected_device() != device or connector.selected_project() is not None:
        raise LocalApprovalDeniedError(_DENIED)


def project_without_folder() -> WindowsRegisteredProject | None:
    """Return the selected project when its registration is intact but its files are gone."""
    from kicad_mcp import cloud_windows_connector as connector
    from kicad_mcp.cloud_windows_local_selection import owner_selected_folder

    project = connector.selected_registration()
    if project is None:
        return None
    folder = owner_selected_folder(project)
    names = (
        project.filename_stem + suffix for suffix in (_PROJECT_SUFFIX, ".kicad_sch", ".kicad_pcb")
    )
    return None if any((folder / name).exists() for name in names) else project


def release_project_without_folder(stop_previous: Callable[[], bool]) -> None:
    """Drop the selection of a project whose folder is gone, on the owner's request.

    The caller holds the owner mutex. The markers are archived first, as for a
    project that was removed in Cloud; nothing in Cloud or in a folder changes.
    """
    from kicad_mcp import cloud_windows_connector as connector

    device = selected_device()
    project = project_without_folder()
    if (
        device is None
        or project is None
        or WindowsEnrolledDevice(
            project.record_id,
            project.origin,
            project.owner_sub,
            project.device_id,
            project.fingerprint,
        )
        != device
        or owner_recovery_pending()
    ):
        raise LocalApprovalDeniedError(_DENIED)
    slots = (
        (connector._ACTIVE_RECORD_ID, "active", "detached_active"),
        (connector._SELECTED_RECORD_ID, "selected", "detached_selected"),
    )
    saved = {(slot, part): read_credential(slot, part) for slot, part, _ in slots}
    active = connector._active_marker()
    if active is not None and active["registrationId"] != project.registration_id:
        raise LocalApprovalDeniedError(_DENIED)
    if not stop_previous() or project_without_folder() != project:
        raise LocalApprovalDeniedError(_DENIED)
    _archive_detached_markers(project, slots, saved)
    _remove_detached_markers(device, slots, saved)
    if connector.selected_registration() is not None:
        raise LocalApprovalDeniedError(_DENIED)


def _switch_slots() -> tuple[tuple[str, str, str], ...]:
    from kicad_mcp import cloud_windows_connector as connector

    return (
        (_DEVICE_SELECTION_SLOT, "selected", "archived_device_selected"),
        (connector._SELECTED_RECORD_ID, "selected", "archived_selected"),
        (connector._ACTIVE_RECORD_ID, "active", "archived_active"),
    )


def _load_switch_identity(record_id: str, origin: str) -> WindowsEnrolledDevice:
    raw = read_credential(record_id, "binding")
    if raw is None:
        raise LocalApprovalDeniedError(_DENIED)
    data = json.loads(raw, object_pairs_hook=_unique)
    if (
        not isinstance(data, dict)
        or set(data) != _MARKER_FIELDS
        or not all(isinstance(value, str) for value in data.values())
        or data["recordId"] != record_id
        or data["origin"] != origin
    ):
        raise LocalApprovalDeniedError(_DENIED)
    device = WindowsEnrolledDevice(
        record_id, origin, data["ownerSub"], data["deviceId"], data["fingerprint"]
    )
    verified = inspect_local_binding(
        record_id=record_id,
        expected_origin=origin,
        expected_owner_sub=device.owner_sub,
        expected_device_id=device.device_id,
    )
    if verified.fingerprint != device.fingerprint:
        raise LocalApprovalDeniedError(_DENIED)
    return device


def _verify_switch_markers(
    slots: tuple[tuple[str, str, str], ...], saved: dict[tuple[str, str], bytes | None], new: bytes
) -> None:
    # Check every marker before changing any. Only the old bytes, absence, or
    # the exact committed new device marker are legitimate interruption states.
    for slot, part, _ in slots:
        current = read_credential(slot, part)
        allowed: tuple[bytes | None, ...] = (None, saved[(slot, part)])
        if (slot, part) == (_DEVICE_SELECTION_SLOT, "selected"):
            allowed += (new,)
        if current not in allowed:
            raise LocalApprovalDeniedError(_DENIED)


def _remove_switch_markers(
    slots: tuple[tuple[str, str, str], ...],
    saved: dict[tuple[str, str], bytes | None],
    new: bytes,
    journal: bytes,
) -> None:
    from kicad_mcp.cloud_windows_credentials import delete_credential

    for slot, part, _ in reversed(slots):
        if read_credential(_DEVICE_SELECTION_SLOT, "recovery_switch") != journal:
            raise LocalApprovalDeniedError(_DENIED)
        current = read_credential(slot, part)
        if (slot, part) == (_DEVICE_SELECTION_SLOT, "selected") and current == new:
            continue
        if current is not None and (
            current != saved[(slot, part)] or not delete_credential(slot, part)
        ):
            raise LocalApprovalDeniedError(_DENIED)


def _clear_switch_journals(
    previous: WindowsEnrolledDevice, replacement: WindowsEnrolledDevice, journal: bytes
) -> None:
    from kicad_mcp.cloud_windows_credentials import delete_credential

    pending = read_credential(previous.record_id, "recovery_pending")
    if pending is not None:
        data = json.loads(pending, object_pairs_hook=_unique)
        if not isinstance(data, dict) or data.get("recordId") != replacement.record_id:
            raise LocalApprovalDeniedError(_DENIED)
        if not delete_credential(previous.record_id, "recovery_pending"):
            raise LocalApprovalDeniedError(_DENIED)
    if read_credential(_DEVICE_SELECTION_SLOT, "recovery_switch") != journal:
        raise LocalApprovalDeniedError(_DENIED)
    if not delete_credential(_DEVICE_SELECTION_SLOT, "recovery_switch"):
        raise LocalApprovalDeniedError(_DENIED)


def _finish_switch(
    previous: WindowsEnrolledDevice,
    replacement: WindowsEnrolledDevice,
    saved: dict[tuple[str, str], bytes | None],
    journal: bytes,
) -> None:
    from kicad_mcp import cloud_windows_connector as connector

    slots = _switch_slots()
    new = _device_marker_payload(replacement)
    _verify_switch_markers(slots, saved, new)
    _remove_switch_markers(slots, saved, new, journal)
    remember_device(replacement)
    if selected_device() != replacement or connector.selected_project() is not None:
        raise LocalApprovalDeniedError(_DENIED)
    if read_credential(slots[2][0], slots[2][1]) is not None:
        raise LocalApprovalDeniedError(_DENIED)
    _clear_switch_journals(previous, replacement, journal)


def resume_device_switch(origin: str, *, stop_previous: Callable[[], bool] | None = None) -> bool:
    """Finish a durable, already approved selection switch under the owner mutex."""
    journal = read_credential(_DEVICE_SELECTION_SLOT, "recovery_switch")
    if journal is None:
        return False
    data = json.loads(journal, object_pairs_hook=_unique)
    if (
        not isinstance(data, dict)
        or set(data) != {"previous", "replacement", "archives"}
        or not all(isinstance(data[key], str) for key in ("previous", "replacement"))
        or not isinstance(data["archives"], dict)
    ):
        raise LocalApprovalDeniedError(_DENIED)
    previous = _load_switch_identity(data["previous"], origin)
    replacement = _load_switch_identity(data["replacement"], origin)
    if (
        previous.owner_sub != replacement.owner_sub
        or previous.record_id == replacement.record_id
        or previous.device_id == replacement.device_id
        or previous.fingerprint == replacement.fingerprint
    ):
        raise LocalApprovalDeniedError(_DENIED)
    slots = _switch_slots()
    if set(data["archives"]) != {archive for _, _, archive in slots}:
        raise LocalApprovalDeniedError(_DENIED)
    saved = {}
    for slot, part, archive in slots:
        old = read_credential(replacement.record_id, archive)
        digest = hashlib.sha256(old).hexdigest() if old is not None else None
        if digest != data["archives"][archive]:
            raise LocalApprovalDeniedError(_DENIED)
        saved[(slot, part)] = old
    if stop_previous is not None and not stop_previous():
        raise LocalApprovalDeniedError(_DENIED)
    _finish_switch(previous, replacement, saved, journal)
    return True


def owner_recovery_pending() -> bool:
    """Read-only preflight; ordinary startup must not acquire a second mutex."""
    if read_credential(_DEVICE_SELECTION_SLOT, "recovery_switch") is not None:
        return True
    from kicad_mcp.cloud_windows_connector import selected_project

    previous = selected_device() or selected_project()
    return (
        previous is not None and read_credential(previous.record_id, "recovery_pending") is not None
    )


def resume_owner_recovery(origin: str, stop_previous: Callable[[], bool]) -> bool:
    """Before opening any session, continue only an already approved recovery."""
    if resume_device_switch(origin, stop_previous=stop_previous):
        return True
    from kicad_mcp.cloud_windows_connector import selected_project

    device = selected_device()
    project = selected_project()
    previous = device if device is not None else project
    if previous is None or read_credential(previous.record_id, "recovery_pending") is None:
        return False

    def no_new_approval(_page: str, _challenge: str, _code: str) -> None:
        raise LocalApprovalDeniedError(_DENIED)

    repair_device_only(
        origin=origin,
        alias="Recovery",
        approval=no_new_approval,
        stop_previous=stop_previous,
    )
    return True


def _repair_preflight(
    origin: str,
) -> tuple[WindowsEnrolledDevice, dict[tuple[str, str], bytes | None]]:
    from kicad_mcp import cloud_windows_connector as connector

    project = connector.selected_project()
    device = selected_device()
    if project is not None:
        legacy = WindowsEnrolledDevice(
            project.record_id,
            project.origin,
            project.owner_sub,
            project.device_id,
            project.fingerprint,
        )
        if device is not None and device != legacy:
            raise LocalApprovalDeniedError(_DENIED)
        previous = legacy
    elif device is not None:
        previous = device
    else:
        raise LocalApprovalDeniedError("No saved Cloud device to repair.")
    if previous.origin != origin:
        raise LocalApprovalDeniedError(_DENIED)

    slots = _switch_slots()
    saved = {(slot, part): read_credential(slot, part) for slot, part, _ in slots}
    active = connector._active() if saved[(connector._ACTIVE_RECORD_ID, "active")] else None
    if (
        (device is None) != (saved[(_DEVICE_SELECTION_SLOT, "selected")] is None)
        or (project is None) != (saved[(connector._SELECTED_RECORD_ID, "selected")] is None)
        or (
            saved[(connector._ACTIVE_RECORD_ID, "active")] is not None
            and (project is None or active is None or active.project != project)
        )
    ):
        raise LocalApprovalDeniedError(_DENIED)
    return previous, saved


def _verify_replacement(
    previous: WindowsEnrolledDevice,
    replacement: WindowsEnrolledDevice,
    origin: str,
    stop_previous: Callable[[], bool],
) -> None:
    if (
        replacement.origin != origin
        or replacement.owner_sub != previous.owner_sub
        or replacement.record_id == previous.record_id
        or replacement.device_id == previous.device_id
        or replacement.fingerprint == previous.fingerprint
    ):
        raise LocalApprovalDeniedError(_DENIED)
    verified = inspect_local_binding(
        record_id=replacement.record_id,
        expected_origin=origin,
        expected_owner_sub=replacement.owner_sub,
        expected_device_id=replacement.device_id,
    )
    if verified.fingerprint != replacement.fingerprint or not stop_previous():
        raise LocalApprovalDeniedError(_DENIED)


def _archive_and_record_switch(
    previous: WindowsEnrolledDevice,
    replacement: WindowsEnrolledDevice,
    slots: tuple[tuple[str, str, str], ...],
    saved: dict[tuple[str, str], bytes | None],
) -> bytes:
    if any(read_credential(slot, part) != saved[(slot, part)] for slot, part, _ in slots):
        raise LocalApprovalDeniedError(_DENIED)
    for slot, part, archive in slots:
        old = saved[(slot, part)]
        if old is not None:
            archived = read_credential(replacement.record_id, archive)
            if archived is None:
                create_credential(replacement.record_id, archive, old)
            if read_credential(replacement.record_id, archive) != old:
                raise LocalApprovalDeniedError(_DENIED)
    archives: dict[str, str | None] = {}
    for slot, part, archive in slots:
        old = saved[(slot, part)]
        archives[archive] = hashlib.sha256(old).hexdigest() if old is not None else None
    journal = json.dumps(
        {
            "previous": previous.record_id,
            "replacement": replacement.record_id,
            "archives": archives,
        },
        sort_keys=True,
    ).encode()
    create_credential(_DEVICE_SELECTION_SLOT, "recovery_switch", journal)
    return journal


def _restore_prior_markers(
    slots: tuple[tuple[str, str, str], ...],
    saved: dict[tuple[str, str], bytes | None],
    new_marker: bytes,
) -> None:

    # Only restore our exact prior markers; never overwrite a foreign change.
    for slot, part, _ in slots:
        _restore_prior_marker(slot, part, saved[(slot, part)], new_marker)


def _restore_prior_marker(slot: str, part: str, old: bytes | None, new_marker: bytes) -> None:
    from kicad_mcp.cloud_windows_credentials import delete_credential

    current = read_credential(slot, part)
    if slot == _DEVICE_SELECTION_SLOT and current == new_marker:
        if not delete_credential(slot, part):
            raise LocalApprovalDeniedError(_DENIED) from None
        current = None
    if current == old:
        return
    if current is not None:
        raise LocalApprovalDeniedError(_DENIED) from None
    if old is not None:
        create_credential(slot, part, old)
        if read_credential(slot, part) != old:
            raise LocalApprovalDeniedError(_DENIED) from None


def repair_device_only(
    *,
    origin: str,
    alias: str,
    approval: Callable[[str, str, str], None],
    stop_previous: Callable[[], bool],
) -> WindowsEnrolledDevice:
    """Replace only the device selection after browser approval.

    Caller holds the owner connector mutex. Old project markers are archived,
    not registered against the replacement. A later Add project is explicit.
    """
    from kicad_mcp import cloud_windows_connector as connector
    from kicad_mcp.cloud_windows_enrollment import enroll_windows_device

    previous, saved = _repair_preflight(origin)
    slots = _switch_slots()
    replacement = enroll_windows_device(
        origin=origin,
        alias=alias,
        owner_approval=approval,
        recovery_device_id=previous.device_id,
        recovery_owner_sub=previous.owner_sub,
        recovery_record_id=previous.record_id,
    )
    _verify_replacement(previous, replacement, origin, stop_previous)
    journal = _archive_and_record_switch(previous, replacement, slots, saved)
    new_marker = _device_marker_payload(replacement)
    try:
        _finish_switch(previous, replacement, saved, journal)
    except Exception:
        if selected_device() == replacement and connector.selected_project() is None:
            raise
        _restore_prior_markers(slots, saved, new_marker)
        raise
    return replacement


def _pairing_records() -> tuple[tuple[str, str, str], ...]:
    """Everything that ties this computer to one Cloud device, device marker first."""
    from kicad_mcp import cloud_windows_connector as connector

    return (
        ("selected device", _DEVICE_SELECTION_SLOT, "selected"),
        ("selected project", connector._SELECTED_RECORD_ID, "selected"),
        ("active connection", connector._ACTIVE_RECORD_ID, "active"),
        ("interrupted recovery", _DEVICE_SELECTION_SLOT, "recovery_switch"),
        ("unfinished first pairing", _DEVICE_SELECTION_SLOT, "initial_pending"),
    )


def _write_pairing_backup(folder: Path, saved: list[tuple[str, str, str, bytes]]) -> None:
    created = int(time.time() * 1000)
    payload = json.dumps(
        {
            "createdUnixMs": created,
            "records": [
                {
                    "name": name,
                    "slot": slot,
                    "part": part,
                    "data": base64.b64encode(raw).decode("ascii"),
                }
                for name, slot, part, raw in saved
            ],
        },
        indent=2,
    )
    target = folder / f"forgotten-pairing-{created}.json"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        # Exclusive create: an earlier backup is never overwritten.
        with target.open("x", encoding="utf-8") as stream:
            stream.write(payload)
        if target.read_text(encoding="utf-8") != payload:
            raise OSError("backup did not read back")
    except OSError as exc:
        raise LocalApprovalDeniedError(
            "The saved pairing could not be backed up. Nothing was removed."
        ) from exc


def forget_saved_pairing(*, backup_dir: Path, confirm: Callable[[], bool]) -> list[str]:
    """Back up, then remove, the saved pairing records; return their names.

    Records are handled as opaque bytes, so a stale or unreadable pairing can still
    be cleared. Device keys, project registrations and KiCad files are left alone.
    The caller holds the owner connector mutex.
    """
    from kicad_mcp.cloud_windows_credentials import delete_credential

    records = _pairing_records()
    if all(read_credential(slot, part) is None for _, slot, part in records) or not confirm():
        return []
    saved = [
        (name, slot, part, raw)
        for name, slot, part in records
        if (raw := read_credential(slot, part)) is not None
    ]
    _write_pairing_backup(backup_dir, saved)
    # Journals first and the device marker last, so a cut-off reset can be re-run.
    for _, slot, part, raw in reversed(saved):
        current = read_credential(slot, part)
        if current is not None and (current != raw or not delete_credential(slot, part)):
            raise LocalApprovalDeniedError(_DENIED)
    return [name for name, _, _, _ in saved]
