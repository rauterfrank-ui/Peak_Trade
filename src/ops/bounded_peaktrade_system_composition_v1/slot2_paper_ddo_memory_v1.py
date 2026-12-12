"""Independent Paper sessions on slots 2 and 5. Same-boot recovery under the existing Paper driver lock.

Named POSIX memory survives a driver exit. Only the original on-disk packet
and the subsequent ledger readback confer durability. No file I/O on offer.
"""

from collections import deque
from hashlib import sha256
import mmap
import os
import struct
import sys


_HEADER = mmap.PAGESIZE
_SLOT = 64 * 1024
_META = struct.Struct(">QI32s")
_MAX_RAW = _SLOT - 1 - _META.size
_WRITING = 1
_READY = 2


class Slot2PaperDdoMemory:
    """One producer, one consumer. A slot remains occupied until disk readback."""

    def __init__(self, handoff, capacity):
        # Python 3.11 SharedMemory's resource tracker unlinks on process death.
        # This owner needs explicit unlink at the end of the Paper session.
        import _posixshmem as shm

        root = handoff.root
        info = root.stat()
        number = 5 if getattr(handoff, "lane", None) == "LANE_5" else 2
        key = sha256(
            f"slot{number}-ddo-v1:{os.getuid()}:{info.st_dev}:{info.st_ino}:{root}:{handoff.profile_digest}".encode()
        ).digest()
        self._key = key
        self._name = f"/pt{number}" + key.hex()[:24]
        self._shm = shm
        self._free = deque()
        self._sequence = 0
        self._scanned = False
        self.rejected = 0
        self.unprotected = 0
        size = _HEADER + capacity * _SLOT
        created = False
        try:
            fd = shm.shm_open(self._name, os.O_CREAT | os.O_EXCL | os.O_RDWR, mode=0o600)
            created = True
        except FileExistsError:
            fd = shm.shm_open(self._name, os.O_RDWR, mode=0o600)
        try:
            if created:
                if sys.platform == "darwin":
                    os.ftruncate(fd, size)
                else:
                    # Reserve tmpfs space before touching pages on Linux.
                    os.posix_fallocate(fd, 0, size)
            meta = os.fstat(fd)
            if meta.st_uid != os.getuid() or meta.st_mode & 0o077 or meta.st_size != size:
                raise ValueError("SLOT2_DDO_MEMORY_OWNER_MISMATCH")
            self._data = mmap.mmap(fd, size, flags=mmap.MAP_SHARED)
            if created:
                self._data[: len(key)] = key
            elif self._data[: len(key)] != key:
                self._data.close()
                raise ValueError("SLOT2_DDO_MEMORY_BINDING_MISMATCH")
        except BaseException:
            if created:
                shm.shm_unlink(self._name)
            raise
        finally:
            os.close(fd)
        self._capacity = capacity

    def _checksum(self, sequence, raw):
        digest = sha256(self._key + sequence.to_bytes(8, "big"))
        digest.update(raw)
        return digest.digest()

    def recover(self):
        if self._scanned:
            raise ValueError("SLOT2_DDO_MEMORY_ALREADY_SCANNED")
        self._scanned = True
        items = []
        for index in range(self._capacity):
            pos = _HEADER + index * _SLOT
            state = self._data[pos]
            if state == 0:
                self._free.append(pos)
                continue
            sequence, length, checksum = _META.unpack_from(self._data, pos + 1)
            if state == _READY and 0 < length <= _MAX_RAW:
                start = pos + 1 + _META.size
                raw = self._data[start : start + length]
                if 0 < sequence < 2**63 and self._checksum(sequence, raw) == checksum:
                    items.append((sequence, pos, raw))
                    self._sequence = max(self._sequence, sequence)
                    continue
            self.rejected += 1
            self.release(pos)
        return sorted(items)

    def put(self, raw):
        if len(raw) > _MAX_RAW or not self._free:
            self.unprotected += 1
            return None
        pos = self._free.popleft()
        self._sequence += 1
        self._data[pos] = _WRITING
        _META.pack_into(
            self._data, pos + 1, self._sequence, len(raw), self._checksum(self._sequence, raw)
        )
        start = pos + 1 + _META.size
        self._data[start : start + len(raw)] = raw
        self._data[pos] = _READY
        return pos

    def release(self, pos):
        self._data[pos] = 0
        self._free.append(pos)

    def close(self):
        self._data.close()
        self._shm.shm_unlink(self._name)
