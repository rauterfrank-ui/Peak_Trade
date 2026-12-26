"""One local OKX contract per running test slot, across sessions and checkouts."""

from contextlib import contextmanager, ExitStack
import fcntl
import json
import os
import stat

from src.ops import nonlive_write_paths_v1 as boundary


def _root():
    # The OS account, not HOME, the git checkout or the session directory.
    return boundary._account_home() / ".local/state/peak_trade/independent-slot-occupancy-v1"


@contextmanager
def _file(path):
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "r+b", buffering=0) as stream:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or info.st_mode & 0o077
            or not os.path.samestat(info, path.lstat())
        ):
            raise ValueError("SLOT_OCCUPANCY_FILE_INVALID")
        yield stream


@contextmanager
def _gate(root):
    boundary.require_nonlive_write_paths_v1(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise ValueError("SLOT_OCCUPANCY_DIRECTORY_INVALID")
    with _file(root / "gate") as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        yield


def _contract(native):
    if (
        not isinstance(native, str)
        or not native
        or native.strip() != native
        or len(native.encode()) > 256
    ):
        raise ValueError("SLOT_OCCUPANCY_ID_INVALID")
    return native.upper()


def _active(root):
    running = {}
    for number in range(1, 6):
        path = root / str(number)
        if not os.path.lexists(path):
            continue
        with _file(path) as lease:
            try:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                # The owning process still holds this file. Unlocked bytes after
                # exit (including SIGKILL) are never treated as a reservation.
                raw = lease.read(1025)
                if len(raw) > 1024:
                    raise ValueError("SLOT_OCCUPANCY_RECORD_INVALID")
                record = json.loads(raw)
                if not isinstance(record, dict) or record.get("slot") != number:
                    raise ValueError("SLOT_OCCUPANCY_RECORD_INVALID")
                native = _contract(record.get("native"))
                if native in running.values():
                    raise ValueError("SLOT_OCCUPANCY_CONFLICT")
                running[number] = native
    return running


def active_contracts():
    """Advisory selection snapshot. Dispatch always checks again under the gate."""
    root = _root()
    if not os.path.lexists(root):
        return {}
    with _gate(root):
        return _active(root)


@contextmanager
def occupy(slot, native):
    """Claim the validated contract before any session effects, until the last fd closes."""
    if type(slot) is not int or not 1 <= slot <= 5:
        raise ValueError("SLOT_OCCUPANCY_LANE_INVALID")
    native = _contract(native)
    root = _root()
    with ExitStack() as lifetime:
        with _gate(root):
            running = _active(root)
            if slot in running:
                raise ValueError("SLOT_ALREADY_RUNNING")
            if native in running.values():
                raise ValueError("SLOT_INSTRUMENT_ALREADY_RUNNING")
            stream = lifetime.enter_context(_file(root / str(slot)))
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            record = json.dumps(dict(slot=slot, native=native), ensure_ascii=False).encode()
            stream.truncate(0)
            if len(record) > 1024 or stream.write(record) != len(record):
                raise ValueError("SLOT_OCCUPANCY_WRITE_FAILED")
        yield stream.fileno()
