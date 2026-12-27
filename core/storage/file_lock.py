"""Small cross-process advisory file locks for project-local state.

Locks are released by the operating system when a process exits, unlike
``threading.Lock`` or persistent O_EXCL marker files. Lock files contain no
application data and may safely remain in the workspace after release.
"""
from __future__ import annotations

import contextlib
import os
import stat
import time
from pathlib import Path
from typing import Iterator


class FileLockTimeout(TimeoutError):
    """Raised when another process holds an advisory lock past the deadline."""


def _try_lock(fd: int) -> None:
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        return
    import fcntl

    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(fd: int) -> None:
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        return
    import fcntl

    fcntl.flock(fd, fcntl.LOCK_UN)


def _is_lock_busy(exc: OSError) -> bool:
    if os.name == "nt":
        return getattr(exc, "errno", None) in {13, 36} or getattr(exc, "winerror", None) in {33, 36}
    return getattr(exc, "errno", None) in {11, 35}


@contextlib.contextmanager
def advisory_file_lock(
    path: str | Path,
    *,
    timeout: float = 15.0,
    poll_interval: float = 0.04,
) -> Iterator[None]:
    """Hold an exclusive lock on ``path`` across threads and processes.

    The lock target must be a regular, non-symlink file. Parent directories are
    created on demand and must not be symlinks. On Windows the first byte is
    locked with ``msvcrt``; POSIX uses ``flock``. Unsupported lock failures fail
    closed rather than silently degrading to a process-local mutex.
    """
    target = Path(path).expanduser()
    if not target.is_absolute():
        target = target.resolve()
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    if parent.is_symlink():
        raise PermissionError("Lock directory cannot be a symlink.")
    parent_resolved = parent.resolve()
    if target.exists() and target.is_symlink():
        raise PermissionError("Lock file cannot be a symlink.")

    flags = os.O_CREAT | os.O_RDWR
    flags |= getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(target), flags, 0o600)
    locked = False
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise PermissionError("Lock target is not a regular file.")
        try:
            target.resolve(strict=True).relative_to(parent_resolved)
        except (OSError, ValueError) as exc:
            raise PermissionError("Lock file resolves outside its lock directory.") from exc
        if os.name == "nt" and os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")
            os.fsync(fd)
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            try:
                _try_lock(fd)
                locked = True
                break
            except OSError as exc:
                if not _is_lock_busy(exc):
                    raise
                if time.monotonic() >= deadline:
                    raise FileLockTimeout(f"Timed out waiting for project lock: {target.name}") from exc
                time.sleep(max(0.005, min(float(poll_interval), deadline - time.monotonic())))
        yield
    finally:
        if locked:
            try:
                _unlock(fd)
            except OSError:
                pass
        os.close(fd)
