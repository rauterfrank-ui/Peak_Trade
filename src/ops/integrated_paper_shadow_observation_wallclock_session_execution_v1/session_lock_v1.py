"""Exclusive filesystem session lock."""

from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
import stat
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional


class SessionLockError(RuntimeError):
    """Fail-closed session lock error."""


@dataclass
class SessionLockV1:
    lock_path: Path
    session_id: str
    owner: str
    acquired: bool = False
    fd: Optional[int] = None

    def acquire(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        try:
            fd = os.open(str(self.lock_path), flags, 0o644)
        except FileExistsError as exc:
            raise SessionLockError("ABORT_DUPLICATE_SESSION") from exc
        payload = {
            "session_id": self.session_id,
            "owner": self.owner,
            "pid": os.getpid(),
        }
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            payload["locking_protocol"] = "exclusive_file_and_flock_v1"
            raw = (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8")
            if os.write(fd, raw) != len(raw):
                raise SessionLockError("LOCK_RECORD_INCOMPLETE")
            os.fsync(fd)
        except BaseException:
            try:
                if self._same_file(fd):
                    self.lock_path.unlink()
            finally:
                os.close(fd)
            raise
        self.fd = fd
        self.acquired = True

    def _same_file(self, fd: int) -> bool:
        try:
            return os.path.samestat(os.fstat(fd), self.lock_path.lstat())
        except FileNotFoundError:
            return False

    def assert_held(self) -> None:
        if not self.acquired or self.fd is None or not self._same_file(self.fd):
            raise SessionLockError("LOCK_LOSS")

    def release(self) -> None:
        if self.fd is None:
            return
        try:
            if self.acquired and self._same_file(self.fd):
                self.lock_path.unlink()
        finally:
            os.close(self.fd)
            self.fd = None
            self.acquired = False

    @contextmanager
    def hold_interrupted(self):
        """Hold the original inode during recovery. Preserve the crash marker on exit."""
        fd = os.open(self.lock_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise SessionLockError("INVALID_SESSION_LOCK")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise SessionLockError("SESSION_WRITER_ACTIVE") from exc
            record = json.loads(os.read(fd, 4096))
            if (
                record.get("locking_protocol") != "exclusive_file_and_flock_v1"
                or record.get("session_id") != self.session_id
                or record.get("owner") != self.owner
                or not self._same_file(fd)
            ):
                raise SessionLockError("INTERRUPTED_SESSION_LOCK_UNPROVEN")
            yield
        finally:
            os.close(fd)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"lock_path": str(self.lock_path), "fd": None}
