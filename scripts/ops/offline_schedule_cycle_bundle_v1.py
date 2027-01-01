"""Streaming, encrypted data only. No path supplied by a volume can choose a restore root."""

from __future__ import annotations

import hashlib
import json
import os
import ctypes
import stat
import struct
import unicodedata

from nacl import bindings
from nacl.exceptions import CryptoError
from src.learning import stunde_null_schedule_v1 as s

check = s._check
BLOCK = 1024 * 1024
MAGIC = b"PT-S4-COLD-1\n"
FINAL = bindings.crypto_secretstream_xchacha20poly1305_TAG_FINAL
EXTRA = bindings.crypto_secretstream_xchacha20poly1305_ABYTES
HEADER = bindings.crypto_secretstream_xchacha20poly1305_HEADERBYTES


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sync(fd):
    os.fsync(fd)


def _path(name):
    parts = name.split("/")
    check(
        len(parts) <= 128
        and all(x not in ("", ".", "..") and "\0" not in x and "\\" not in x for x in parts),
        "BUNDLE_PATH",
    )
    return name


def _node(info, device):
    return (
        info.st_dev == device
        and info.st_uid == os.getuid()
        and (stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1))
    )


def _version(info):
    return (
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mode,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _attributes(fd):
    if hasattr(os, "listxattr"):
        return os.listxattr(fd)
    # Darwin does not expose listxattr through Python's os module.
    fn = ctypes.CDLL(None, use_errno=True).flistxattr
    fn.restype = ctypes.c_ssize_t
    size = fn(fd, None, 0, 0)
    check(size >= 0, "BUNDLE_XATTR")
    if not size:
        return []
    buf = ctypes.create_string_buffer(size)
    check(fn(fd, buf, size, 0) == size, "BUNDLE_XATTR")
    return [n.decode() for n in buf.raw.split(b"\x00") if n]


def _walk(parent, name, label, device, guard):
    guard()
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    check(_node(info, device), "BUNDLE_ENTRY")
    directory = stat.S_ISDIR(info.st_mode)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(name, flags | (os.O_DIRECTORY if directory else 0), dir_fd=parent)
    try:
        version = _version(info)
        check(_version(os.fstat(fd)) == version, "BUNDLE_CHANGED")
        # No loss of alternate data streams or host security labels.
        check(
            not set(_attributes(fd))
            - {"com.apple.provenance", "com.apple.lastuseddate#PS", "com.apple.FinderInfo"},
            "BUNDLE_XATTR",
        )
        if directory:
            yield (_path(label), None, None)
            names = sorted(os.listdir(fd))
            check(
                len(names) == len({unicodedata.normalize("NFC", x).casefold() for x in names}),
                "BUNDLE_ALIAS",
            )
            for child in names:
                yield from _walk(fd, child, label + "/" + child, device, guard)
        else:
            yield (_path(label), info.st_size, fd)
        check(
            _version(os.fstat(fd)) == version
            and _version(os.stat(name, dir_fd=parent, follow_symlinks=False)) == version,
            "BUNDLE_CHANGED",
        )
    finally:
        os.close(fd)


def _entries(roots, guard):
    for label, root in sorted(roots.items()):
        check(root.resolve(strict=True) == root and root.is_dir(), "BUNDLE_ROOT")
        parent = os.open(root.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            yield from _walk(parent, root.name, label, root.lstat().st_dev, guard)
        finally:
            os.close(parent)


class Count:
    def __init__(self):
        self.hash = hashlib.sha256()
        self.files = self.dirs = self.size = self.frames = self.wire = 0

    def add(self, data):
        self.frames += 1
        self.wire += 4 + EXTRA + len(data)
        self.hash.update(struct.pack(">I", len(data)))
        self.hash.update(data)

    def entry(self, name, size):
        if size is None:
            self.dirs += 1
        else:
            self.files += 1
            self.size += size
        header = encode([name, size])
        self.add(header)
        return header

    def result(self):
        return dict(
            files=self.files,
            dirs=self.dirs,
            bytes=self.size,
            frames=self.frames,
            wire=self.wire,
            tree=self.hash.hexdigest(),
        )


def inventory(roots, guard, emit=None):
    total = Count()
    for name, size, fd in _entries(roots, guard):
        header = total.entry(name, size)
        if emit:
            emit(header)
        if size is None:
            continue
        remaining = size
        with os.fdopen(fd, "rb", closefd=False) as src:
            while remaining:
                guard()
                n = min(remaining, BLOCK)
                data = src.read(n)
                check(len(data) == n, "BUNDLE_SHORT")
                total.add(data)
                if emit:
                    emit(data)
                remaining -= n
    return total.result()


def _frame(out, data):
    check(0 < len(data) <= BLOCK + EXTRA, "BUNDLE_LENGTH")
    out.write(struct.pack(">I", len(data)))
    out.write(data)


def write(out, roots, proof, expected, key, context, guard):
    state = bindings.crypto_secretstream_xchacha20poly1305_state()
    out.write(MAGIC)
    out.write(bindings.crypto_secretstream_xchacha20poly1305_init_push(state, key))

    def push(data, tag=0):
        _frame(out, bindings.crypto_secretstream_xchacha20poly1305_push(state, data, context, tag))

    actual = inventory(roots, guard, push)
    check(actual == expected, "BUNDLE_CHANGED")
    for offset in range(0, len(proof), BLOCK):
        guard()
        push(proof[offset : offset + BLOCK])
    push(encode(actual), FINAL)
    out.flush()
    sync(out.fileno())


def length(proof, expected):
    return (
        len(MAGIC)
        + HEADER
        + expected["wire"]
        + len(proof)
        + len(encode(expected))
        + (1 + (len(proof) + BLOCK - 1) // BLOCK) * (4 + EXTRA)
    )


def _exact(stream, n):
    buf = stream.read(n)
    check(len(buf) == n, "BUNDLE_SHORT")
    return buf


def read(stream, proof, expected, key, context, guard, target=None):
    """Authenticate in order and require exactly one final frame. Never execute archive contents."""
    state = bindings.crypto_secretstream_xchacha20poly1305_state()
    check(_exact(stream, len(MAGIC)) == MAGIC, "BUNDLE_FORMAT")
    bindings.crypto_secretstream_xchacha20poly1305_init_pull(state, _exact(stream, HEADER), key)

    def pull(tag=0):
        guard()
        size = struct.unpack(">I", _exact(stream, 4))[0]
        check(EXTRA < size <= BLOCK + EXTRA, "BUNDLE_LENGTH")
        try:
            data, seen = bindings.crypto_secretstream_xchacha20poly1305_pull(
                state, _exact(stream, size), context
            )
        except CryptoError as exc:
            raise ValueError("S4_SCHEDULE_BUNDLE_AUTH") from exc
        check(seen == tag, "BUNDLE_TAG")
        return data

    count = Count()
    for _ in range(expected["files"] + expected["dirs"]):
        raw = pull()
        name, size = json.loads(raw)
        check(
            isinstance(name, str)
            and (size is None or type(size) is int and 0 <= size <= expected["bytes"] - count.size),
            "BUNDLE_ENTRY",
        )
        check(count.entry(_path(name), size) == raw, "BUNDLE_ENCODING")
        if target is not None:
            dest = target / name
            check(
                dest.parent.resolve(strict=True) == dest.parent and dest.is_relative_to(target),
                "BUNDLE_PATH",
            )
        if size is None:
            if target is not None:
                dest.mkdir(mode=0o700)
            continue
        file = None
        if target is not None:
            file = os.fdopen(
                os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb"
            )
        try:
            while size:
                part = pull()
                check(len(part) == min(size, BLOCK), "BUNDLE_LENGTH")
                count.add(part)
                if file:
                    file.write(part)
                size -= len(part)
            if file:
                file.flush()
                sync(file.fileno())
        finally:
            if file:
                file.close()
    for offset in range(0, len(proof), BLOCK):
        check(pull() == proof[offset : offset + BLOCK], "BUNDLE_PROOF")
    check(
        pull(FINAL) == encode(expected) and count.result() == expected and not stream.read(1),
        "BUNDLE_END",
    )
    guard()
