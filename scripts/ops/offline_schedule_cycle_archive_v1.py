"""Passive S4 cold storage. Only a verified DONE can enter. Restore is always isolated."""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import plistlib
import secrets
import time
import shutil
import stat
import subprocess
import sys
import tempfile
from typing import Callable

from scripts.ops import offline_schedule_cycle_bundle_v1 as bundle
from scripts.ops import offline_schedule_storage_v1 as storage

s, check = storage.s, storage.check
VERSION = "s4.schedule.cold.v1"
MOUNT = Path("/Volumes/DATA Komplete")
VOLUME = "E73CD266-3CAF-38FA-9E22-8A83BAF38D75"
PARTITION = "C9B48F3B-203F-41B4-818F-7D9429730005"
FOLDER = "PeakTrade-Cycle-Archive-v1"
_FLAGS = os.O_RDONLY | os.O_NOFOLLOW
_DIR = _FLAGS | os.O_DIRECTORY


def _device():
    check(
        sys.platform == "darwin" and MOUNT.resolve(strict=True) == MOUNT and MOUNT.is_mount(),
        "COLD_MOUNT",
    )
    data = plistlib.loads(
        subprocess.check_output(["/usr/sbin/diskutil", "info", "-plist", str(MOUNT)], timeout=10)
    )
    check(
        data["VolumeUUID"] == VOLUME
        and data["DiskUUID"] == PARTITION
        and data["MountPoint"] == str(MOUNT)
        and data["Internal"] is False
        and data["FilesystemType"] == "hfs"
        and data["BusProtocol"] == "USB"
        and data["WritableVolume"] is True,
        "COLD_DEVICE",
    )
    return MOUNT.stat()


def _guard(veto):
    from scripts.ops import offline_schedule_custodian_v1 as custodian

    s.bridge.attribution._offline()
    check(veto() is False and not custodian.paused(), "COLD_VETO")


def _capacity(root, planned):
    state = storage.ledger.store.capacity(root, planned=planned)
    check(state["status"] == "OK" and state["load_per_cpu"] is not None, "COLD_CAPACITY")


@contextmanager
def _medium(create):
    """Keep the original descriptors across the entire write and cold read."""
    before = _device()
    fd = os.open(MOUNT, _DIR)
    try:
        check(os.path.samestat(os.fstat(fd), before), "COLD_MOUNT")
        if create:
            try:
                os.mkdir(FOLDER, mode=0o700, dir_fd=fd)
            except FileExistsError:
                pass
            else:
                bundle.sync(fd)
        vault = os.open(FOLDER, _DIR, dir_fd=fd)
        try:

            def stable():
                check(
                    os.path.samestat(before, MOUNT.lstat())
                    and os.fstat(vault).st_dev == before.st_dev
                    and os.path.samestat(os.fstat(vault), (MOUNT / FOLDER).lstat()),
                    "COLD_MOUNT",
                )

            stable()
            yield vault, stable
            stable()
            check(os.path.samestat(before, _device()), "COLD_MOUNT")
        finally:
            os.close(vault)
    finally:
        os.close(fd)


def _roots(ticket):
    profile = ticket["profile"]
    result = {k: Path(profile[k]) for k in ("office", "vault", "effects")}
    if "custody" in profile:
        result.update({k: Path(profile["custody"][k]) for k in ("primary", "witness")})
    for row in ticket["days"]:
        day = row["day"]
        check(str(int(day)) == day and int(day) > 0 and int(day) % s.DAY == 0, "COLD_DAY")
        for k in ("archive", "work", "records", "register"):
            result[day + "-" + k] = Path(row[k])
    check(len(result) == 3 + 2 * ("custody" in profile) + 4 * len(ticket["days"]), "COLD_SCOPE")
    return result


def _separate(root, others):
    storage.signals._layout(root)
    here = s._identity(root)
    for path in [MOUNT, *others]:
        there = s._identity(path)
        check(not here.is_relative_to(there) and not there.is_relative_to(here), "COLD_OVERLAP")


def _sources(ticket, roots):
    for root in roots.values():
        future, identity = ticket["locations"][str(root)]
        current = storage._future(str(root)) if future else storage._identity(str(root))
        check(current == identity, "COLD_IDENTITY")
        storage._identity(str(root))
        _separate(root, [Path(k) for k in ticket["locations"] if k != str(root)])


def _proof(ticket, terminal, effect):
    body = s.read(ticket, ticket["sha256"])
    record = s.read(terminal, terminal["sha256"])
    change = s.read(effect, record["next_effect"])
    check(
        record["status"] == "DONE"
        and record["quiescent"] is True
        and record["authority"] == body["authority"] == change["authority"] == "NONE"
        and record["ticket"] == change["ticket"] == ticket["sha256"]
        and change["programme"] == record["programme"]
        and change["readbacks"] == record["readbacks"]
        and change["evidence"] == record["evidence"]
        and len(record["readbacks"]) == len(body["days"])
        and s.pin(body["profile"]["cycle"]),
        "COLD_PROOF",
    )
    return dict(ticket=ticket, terminal=terminal, effect=effect)


def _packet(path):
    info = path.lstat()
    check(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and info.st_nlink == 1
        and not info.st_mode & 0o077,
        "COLD_RECEIPT",
    )
    with os.fdopen(os.open(path, _FLAGS | os.O_NONBLOCK), "rb") as file:
        check(os.path.samestat(info, os.fstat(file.fileno())), "COLD_SWAP")
        return json.load(file)


def _name(receipt):
    return receipt["cycle"] + ".s4"


def _context(receipt):
    return bundle.encode(
        [VERSION, VOLUME, PARTITION, receipt["cycle"], s.dg(receipt["proof"]), receipt["inventory"]]
    )


def _exists(directory, name):
    try:
        os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def _read(directory, name, receipt, key, guard, target=None):
    info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    proof = bundle.encode(receipt["proof"])
    count = receipt["inventory"]
    check(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and info.st_dev == os.fstat(directory).st_dev
        and info.st_size == bundle.length(proof, count),
        "COLD_FILE",
    )
    with os.fdopen(os.open(name, _FLAGS | os.O_NONBLOCK, dir_fd=directory), "rb") as stream:
        check(os.path.samestat(info, os.fstat(stream.fileno())), "COLD_SWAP")
        bundle.read(stream, proof, count, key, _context(receipt), guard, target)
        check(
            bundle._version(info)
            == bundle._version(os.stat(name, dir_fd=directory, follow_symlinks=False)),
            "COLD_SWAP",
        )


def _publish(directory, receipt, key, guard, roots):
    name = _name(receipt)
    count = receipt["inventory"]
    proof = bundle.encode(receipt["proof"])
    if not _exists(directory, name):
        _capacity(MOUNT, bundle.length(proof, count) + 1024**2)
        tmp = ".pending-" + secrets.token_hex(16)
        fd = os.open(
            tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory
        )
        try:
            with os.fdopen(fd, "wb") as stream:
                bundle.write(stream, roots, proof, count, key, _context(receipt), guard)
            _read(directory, tmp, receipt, key, guard)
            guard()
            _rename(tmp, name, directory)
        finally:
            if _exists(directory, tmp):
                os.unlink(tmp, dir_fd=directory)
        bundle.sync(directory)
    _read(directory, name, receipt, key, guard)


def _rename(source, destination, directory=None):
    """Publish a complete directory only. Never replace even an empty directory."""
    libc = ctypes.CDLL(None, use_errno=True)
    src, dst = os.fsencode(source), os.fsencode(destination)
    if sys.platform == "darwin":
        rc = (
            libc.renamex_np(src, dst, 4)
            if directory is None
            else libc.renameatx_np(directory, src, directory, dst, 4)
        )  # RENAME_EXCL
    else:
        fd = -100 if directory is None else directory
        rc = libc.renameat2(fd, src, fd, dst, 1)  # RENAME_NOREPLACE
    if rc != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), destination)


def _local_space(root, receipt):
    """Count the proposed cold copy once, beside all existing local budget claims."""
    count = receipt["inventory"]
    planned = count["bytes"] + (count["files"] + count["dirs"]) * max(
        4096, os.statvfs(root).f_frsize
    )
    _capacity(root, planned)
    ticket = receipt["proof"]["ticket"]["body"]
    ledger = Path(ticket["profile"]["budget"])
    check(
        ticket["locations"][str(ledger)] == [False, storage._identity(str(ledger))], "COLD_LEDGER"
    )
    dev = str(root.stat().st_dev)
    check(root.stat().st_dev == ledger.stat().st_dev, "COLD_RESTORE_VOLUME")
    claim = dict(binding=s.dg(receipt), bytes={dev: planned})
    state = storage.ledger._inspect(
        ledger,
        {dev: root},
        s.dg([VERSION, "restore", receipt["cycle"]]),
        claim,
        extra={},
        commit=False,
    )
    check(state == "OK", "COLD_BUDGET_" + state)


def _verify_tree(target, receipt, guard):
    check(target.resolve(strict=True) == target, "COLD_ROOT")
    storage._identity(str(target))
    labels = _roots(receipt["proof"]["ticket"]["body"])
    check(set(os.listdir(target)) == set(labels), "COLD_CONTENT")
    check(
        bundle.inventory({k: target / k for k in labels}, guard) == receipt["inventory"],
        "COLD_CONTENT",
    )


@contextmanager
def _locked(root):
    storage._identity(str(root))
    fd = os.open(root, _DIR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield fd
    finally:
        os.close(fd)


@dataclass(frozen=True)
class CycleArchive:
    """An existing private local receipt directory and a separate per-cycle key provider."""

    catalogue: Path
    key_for: Callable[[str], bytes]
    veto: Callable[[], bool]

    deadline_ns: int
    confirm: Callable[[dict], str] | None = None

    def guard(self):
        check(s.stamp(self.deadline_ns) and time.time_ns() < self.deadline_ns, "COLD_DEADLINE")
        _guard(self.veto)

    def _key(self, cycle):
        value = self.key_for(cycle)
        check(type(value) is bytes and len(value) == 32, "COLD_KEY")
        return value

    def close(self, ticket, *, keeper, programme):
        """Resolve the independently registered terminal. No scanning of arbitrary directories."""
        self.guard()
        body = s.read(ticket, ticket["sha256"])
        cycle = body["profile"]["cycle"]
        check(s.pin(cycle), "COLD_CYCLE")
        trusted = keeper.lookup(storage.VERSION + "/" + cycle + "/terminal")
        return storage.complete(
            ticket, keeper=keeper, trusted=trusted, programme=programme, archive=self
        )

    def _before_release(self, ticket, terminal, effect, *, already_closed):
        self.guard()
        proof = _proof(ticket, terminal, effect)
        body = ticket["body"]
        cycle = body["profile"]["cycle"]
        _separate(self.catalogue, [Path(k) for k in body["locations"]])
        key = self._key(cycle)
        with _locked(self.catalogue) as local:
            path = self.catalogue / (cycle + ".json")
            exists = os.path.lexists(path)
            check(exists or not already_closed, "COLD_UNVERIFIED")
            if exists:
                packet = _packet(path)
                receipt = s.read(packet, packet["sha256"])
                check(
                    receipt["proof"] == proof
                    and receipt["cycle"] == cycle
                    and receipt["schema"] == VERSION
                    and receipt["authority"] == "NONE",
                    "COLD_CONFLICT",
                )
            roots = _roots(body)
            if not already_closed:
                _sources(body, roots)
                current = dict(
                    schema=VERSION,
                    authority="NONE",
                    cycle=cycle,
                    proof=proof,
                    inventory=bundle.inventory(roots, self.guard),
                )
                if exists:
                    check(receipt == current, "COLD_CHANGED")
                receipt = current
            with _medium(not exists) as (directory, stable):

                def guard():
                    self.guard()
                    stable()

                if exists:
                    _read(directory, _name(receipt), receipt, key, guard)
                else:
                    _publish(directory, receipt, key, guard, roots)
                if not already_closed:
                    _sources(body, roots)
                    check(bundle.inventory(roots, guard) == receipt["inventory"], "COLD_CHANGED")
            self.guard()
            packet = s.sealed(receipt)
            if not exists:
                with tempfile.NamedTemporaryFile(dir=self.catalogue, delete=False) as tmp:
                    try:
                        tmp.write(bundle.encode(packet))
                        tmp.flush()
                        bundle.sync(tmp.fileno())
                        self.guard()
                        _rename(tmp.name, path)
                    finally:
                        Path(tmp.name).unlink(missing_ok=True)
                bundle.sync(local)
            check(_packet(path) == packet, "COLD_RECEIPT")
            if self.confirm is not None:
                self.guard()
                check(
                    self.confirm(packet) == packet["sha256"] and _packet(path) == packet,
                    "COLD_CONFIRM",
                )
                self.guard()
            return packet

    def reconcile(self, cycle, *, trusted, destination, detached=None):
        """One autonomous recovery check per externally pinned receipt. No key or receipt discovery on USB."""
        self.guard()
        check(s.pin(cycle) and s.pin(trusted), "COLD_ANCHOR")
        with _locked(self.catalogue):
            path = self.catalogue / (cycle + ".json")
            if detached is None or os.path.lexists(path):
                packet = _packet(path)
                check(detached is None or packet == detached, "COLD_CONFLICT")
            else:
                packet = detached
        receipt = s.read(packet, trusted)
        check(
            receipt["cycle"] == cycle
            and receipt["schema"] == VERSION
            and receipt["authority"] == "NONE",
            "COLD_RECEIPT",
        )
        body = receipt["proof"]["ticket"]["body"]
        roots = _roots(body)
        try:
            _sources(body, roots)
            intact = bundle.inventory(roots, self.guard) == receipt["inventory"]
        except FileNotFoundError:
            intact = False
        self.guard()
        if not intact:
            return self.restore(packet, trusted=trusted, destination=destination)
        return s.sealed(
            dict(status="INTACT_OFFLINE", authority="NONE", cycle=cycle, receipt=trusted)
        )

    def restore(self, packet, *, trusted, destination):
        """Autonomously reconstruct an absent cold copy, never rebind it as a running learner."""
        self.guard()
        receipt = s.read(packet, trusted)
        proof = receipt["proof"]
        check(
            receipt["schema"] == VERSION
            and receipt["authority"] == "NONE"
            and receipt["cycle"] == proof["ticket"]["body"]["profile"]["cycle"]
            and proof == _proof(**proof),
            "COLD_RECEIPT",
        )
        root = Path(destination)
        _separate(root, [self.catalogue, *map(Path, proof["ticket"]["body"]["locations"])])
        target = root / receipt["cycle"]
        key = self._key(receipt["cycle"])
        with _locked(root) as local, _medium(False) as (directory, stable):

            def guard():
                self.guard()
                stable()

            if os.path.lexists(target):
                _read(directory, _name(receipt), receipt, key, guard)
                _verify_tree(target, receipt, guard)
            else:
                _local_space(root, receipt)
                tmp = Path(tempfile.mkdtemp(prefix=".recovery-", dir=root))
                try:
                    _read(directory, _name(receipt), receipt, key, guard, tmp)
                    _verify_tree(tmp, receipt, guard)
                    for base, _, _ in os.walk(tmp, topdown=False):
                        fd = os.open(base, _DIR)
                        try:
                            bundle.sync(fd)
                        finally:
                            os.close(fd)
                    guard()
                    _rename(tmp, target)
                    bundle.sync(local)
                finally:
                    if tmp.exists():
                        shutil.rmtree(tmp)
                _verify_tree(target, receipt, guard)
        self.guard()
        return s.sealed(
            dict(
                status="RESTORED_OFFLINE",
                authority="NONE",
                cycle=receipt["cycle"],
                receipt=trusted,
                root=storage._identity(str(target)),
                tree=receipt["inventory"]["tree"],
            )
        )
