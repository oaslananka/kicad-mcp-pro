"""Cooperative same-user lease for the legacy Linux deployment entrypoints.

The runtime directory must be independently trusted and private. Never
delete, replace or repair an existing lock automatically. No root elevation.
"""

import fcntl
import os
import stat
import sys
from pathlib import Path

LOCK = "kicad-cloud-production.lock"
FD = 9
ENTRYPOINTS = {
    "watcher": "production-deploy-if-ready.sh",
    "bootstrap": "bootstrap-production-vps.sh",
}
MARKER = "--held-production-lease"


def runtime_directory() -> Path:
    path = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    info = path.lstat()
    if (
        not path.is_absolute()
        or path.resolve(strict=True) != path
        or not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o700
    ):
        raise ValueError("Unsafe deployment runtime directory")
    return path


def assert_identity(path: Path, fd: int) -> None:
    opened = os.fstat(fd)
    current = path.lstat()
    if (
        not stat.S_ISREG(opened.st_mode)
        or opened.st_uid != os.getuid()
        or stat.S_IMODE(opened.st_mode) != 0o600
        or opened.st_nlink != 1
        or not os.path.samestat(opened, current)
    ):
        raise ValueError("Unsafe or replaced deployment lock")


def acquire(fd: int) -> None:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def main() -> int:
    action, *args = sys.argv[1:]
    path = runtime_directory() / LOCK
    if action == "assert" and not args:
        assert_identity(path, FD)
        acquire(FD)
        return 0
    if action not in ENTRYPOINTS:
        return 2
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        assert_identity(path, fd)
        try:
            acquire(fd)
        except BlockingIOError:
            print("Previous deployment still active; refusing concurrent work", file=sys.stderr)
            return 0 if action == "watcher" else 1
        assert_identity(runtime_directory() / LOCK, fd)
        os.dup2(fd, FD, inheritable=True)
        if fd != FD:
            os.close(fd)
            fd = FD
        os.set_inheritable(FD, True)
        script = Path(__file__).resolve().parent / ENTRYPOINTS[action]
        # Fixed executable and allowlisted script; argv stays data, not shell code.
        # Exec preserves the locked open file description across re-entry.
        os.execv("/usr/bin/bash", ["bash", str(script), MARKER, *args])  # noqa: S606
    finally:
        # exec retains FD in the shell. On failure, process exit releases it.
        os.close(fd)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError):
        print("Deployment lease unavailable or unsafe; refusing", file=sys.stderr)
        sys.exit(1)
