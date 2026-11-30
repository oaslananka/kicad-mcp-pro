"""Private, board-scoped interprocess fence for an unconfirmed native edit group.

Normal verified operations release the fence automatically. Process exit or
an unknown outcome leaves a durable pending marker. No remote request can
clear a marker left by a different operation. The owner recovery UI must
separately prove native reconciliation before permitting another write.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import sys
from collections.abc import Callable, Generator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4

from kicad_mcp.cloud_pair_keys import open_owner_private_dir
from kicad_mcp.cloud_readonly_boundary import OperatorProject


class PcbGroupRecoveryError(RuntimeError):
    """A write is busy or recovery cannot be established safely."""


def _valid_stem(stem: object) -> bool:
    return (
        isinstance(stem, str)
        and 1 <= len(stem) <= 180
        and stem not in {".", ".."}
        and not stem.endswith(".")
        and not any(char in stem for char in ("/", "\\", ":", "\x00"))
    )


def _board_key(project: OperatorProject) -> str:
    if not project.directory.is_absolute() or not _valid_stem(project.filename_stem):
        raise PcbGroupRecoveryError("native edit group recovery required")
    directory = project.directory.resolve(strict=True)
    if not directory.is_dir():
        raise PcbGroupRecoveryError("native edit group recovery required")
    identity = os.path.normcase(str(directory / (project.filename_stem + ".kicad_pcb")))
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


class _BoardFiles:
    def __init__(self, root: Path, directory_fd: int | None, key: str) -> None:
        self.root = root
        self.fd = directory_fd
        self.pending_name = key + ".pending"
        self.lock_name = key + ".group.lock"

    def path(self, name: str) -> str:
        return name if self.fd is not None else str(self.root / name)

    def open(self, name: str, flags: int) -> int:
        flags |= getattr(os, "O_BINARY", 0) | getattr(os, "O_CLOEXEC", 0)
        if sys.platform != "win32" and self.fd is not None:
            flags |= os.O_NOFOLLOW | os.O_NONBLOCK
        return os.open(self.path(name), flags, 0o600, dir_fd=self.fd)

    def stat(self, name: str) -> os.stat_result:
        return os.stat(self.path(name), dir_fd=self.fd, follow_symlinks=False)

    def pending(self) -> bool:
        try:
            self.stat(self.pending_name)
            return True
        except FileNotFoundError:
            return False

    def sync(self) -> None:
        if self.fd is not None:
            os.fsync(self.fd)

    @staticmethod
    def check_record(info: os.stat_result, size: int) -> None:
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_size != size
            or getattr(info, "st_file_attributes", 0) & 0x400
        ):
            raise PcbGroupRecoveryError("native edit group recovery required")

        if sys.platform != "win32" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise PcbGroupRecoveryError("native edit group recovery required")

    @contextmanager
    def lock(self) -> Generator[None]:
        if sys.platform == "win32":
            from kicad_mcp.cloud_windows_write_lock import (
                _open_checked_exclusive_lock,
                _validated_api,
            )

            fd = _open_checked_exclusive_lock(
                _validated_api(), self.path(self.lock_name), getattr(os, "O_BINARY", 0)
            )
        else:
            import fcntl

            fd = self.open(self.lock_name, os.O_RDWR | os.O_CREAT)
            try:
                self.check_record(os.fstat(fd), 0)
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BaseException:
                os.close(fd)
                raise
        try:
            yield
        finally:
            os.close(fd)


class _HeldBoard:
    """Only the operation that creates a marker may clear its verified result."""

    def __init__(self, files: _BoardFiles) -> None:
        self._files = files
        self._token: bytes | None = None
        self._identity: tuple[int, int] | None = None
        self._active = True

    def start_group(self, instance: tuple[str, str] | None = None) -> None:
        if not self._active or self._token is not None:
            raise PcbGroupRecoveryError("native edit group recovery required")
        token = uuid4().hex.encode("ascii")
        if instance is not None:
            if len(instance) != 2 or not all(re.fullmatch(r"[a-f0-9]{64}", x) for x in instance):
                raise PcbGroupRecoveryError("native edit group recovery required")
            token += ("\n" + "\n".join(instance)).encode("ascii")
        files = self._files
        try:
            fd = files.open(files.pending_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        except OSError as exc:
            raise PcbGroupRecoveryError("native edit group recovery required") from exc
        try:
            info = os.fstat(fd)
            files.check_record(info, 0)
            if os.write(fd, token) != len(token):
                raise PcbGroupRecoveryError("native edit group recovery required")
            os.fsync(fd)
            files.sync()
            self._identity = (info.st_dev, info.st_ino)
            self._token = token
        finally:
            os.close(fd)

    def finish_verified_group(self) -> None:
        token = self._token
        if not self._active or token is None:
            raise PcbGroupRecoveryError("native edit group recovery required")
        files = self._files
        info = files.stat(files.pending_name)
        files.check_record(info, len(token))
        if (info.st_dev, info.st_ino) != self._identity:
            raise PcbGroupRecoveryError("native edit group recovery required")
        fd = files.open(files.pending_name, os.O_RDONLY)
        try:
            current = os.fstat(fd)
            files.check_record(current, len(token))
            if (current.st_dev, current.st_ino) != self._identity or os.read(
                fd, len(token) + 1
            ) != token:
                raise PcbGroupRecoveryError("native edit group recovery required")
        finally:
            os.close(fd)
        os.unlink(files.path(files.pending_name), dir_fd=files.fd)
        files.sync()
        self._token = None

    def close(self) -> None:
        self._active = False


class PcbGroupRecoveryFence:
    """Use the already provisioned owner-private Connector marker directory."""

    def __init__(self, owner_private_directory: Path) -> None:
        self._root = owner_private_directory

    @contextmanager
    def _files(self, project: OperatorProject) -> Generator[_BoardFiles]:
        key = _board_key(project)
        if os.name == "nt":
            from kicad_mcp.cloud_windows_project_path import _pinned_project

            with _pinned_project(self._root) as pinned:
                yield _BoardFiles(Path(pinned), None, key)
        elif os.name == "posix":
            fd = open_owner_private_dir(self._root / (key + ".pending"))
            try:
                yield _BoardFiles(self._root, fd, key)
            finally:
                os.close(fd)
        else:
            raise PcbGroupRecoveryError("native edit group recovery required")

    def pending(self, project: OperatorProject) -> bool:
        try:
            with self._files(project) as files:
                return files.pending()
        except Exception as exc:
            raise PcbGroupRecoveryError("native edit group recovery required") from exc

    def reconcile_restarted_editor(
        self, project: OperatorProject, probe: Callable[[], tuple[str, str]]
    ) -> bool:
        """Clear only a well-formed record from a different native instance.

        Invoke a trusted native read of the exact approved PCB under the
        board lock. Never accept a precomputed or remote-supplied identity.
        This does not claim that the previous operation committed or rolled back.
        """
        try:
            with self._files(project) as files, files.lock():
                if not files.pending():
                    return False
                info = files.stat(files.pending_name)
                files.check_record(info, 162)
                fd = files.open(files.pending_name, os.O_RDONLY)
                try:
                    current = os.fstat(fd)
                    files.check_record(current, 162)
                    if (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino):
                        return False
                    data = os.read(fd, 163).decode("ascii").split("\n")
                finally:
                    os.close(fd)
                if len(data) != 3 or not re.fullmatch(r"[a-f0-9]{32}", data[0]):
                    return False
                if not all(re.fullmatch(r"[a-f0-9]{64}", value) for value in data[1:]):
                    return False
                instance = probe()
                if len(instance) != 2 or not all(
                    re.fullmatch(r"[a-f0-9]{64}", value) for value in instance
                ):
                    return False
                if data[1] != instance[0] or data[2] == instance[1]:
                    return False
                os.unlink(files.path(files.pending_name), dir_fd=files.fd)
                files.sync()
                return True
        except Exception:
            return False

    @contextmanager
    def hold(self, project: OperatorProject) -> Generator[_HeldBoard]:
        with ExitStack() as stack:
            try:
                files = stack.enter_context(self._files(project))
                stack.enter_context(files.lock())
                if files.pending():
                    raise PcbGroupRecoveryError("native edit group recovery required")
            except Exception as exc:
                raise PcbGroupRecoveryError("native edit group recovery required") from exc
            held = _HeldBoard(files)
            try:
                yield held
            finally:
                held.close()
