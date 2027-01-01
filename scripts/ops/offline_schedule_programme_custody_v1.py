"""Private offline custody. The commissioning owner and the receipt writer are separate."""

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import re

from scripts.ops import offline_schedule_failure_custody_v1 as files
from scripts.ops import offline_schedule_requests_v1 as dispatch

storage, s, check = files.storage, files.s, files.check
VERSION = "s4.schedule.programme.custody.v1"


def _identity(root, witness, cycle):
    check(s.pin(cycle), "ESCROW_CYCLE")
    files._separate(root, witness)
    for folder in (root, witness):
        storage.signals._layout(folder)
    return dict(
        schema=VERSION,
        cycle=cycle,
        authority="NONE",
        root=storage._identity(str(root)),
        witness=storage._identity(str(witness)),
    )


@dataclass(frozen=True)
class Archive:
    """Independent write-once originals and a second receipt directory per commission.

    Keep the origin digest outside both locations. A single missing mirror is a
    loss, never an empty namespace. No implicit creation during a read.
    """

    root: Path
    witness: Path
    cycle: str
    trusted: str
    guard: object

    @classmethod
    def initialize(cls, root, witness, cycle, *, guard):
        guard()
        policy = _identity(root, witness, cycle)
        check(not any(root.iterdir()) and not any(witness.iterdir()), "ESCROW_REUSE")
        for folder in (root, witness):
            guard()
            s.publish_v1(folder / "origin.json", policy)
        obj = cls(root, witness, cycle, s.dg(policy), guard)
        obj.verify()
        return obj

    def verify(self):
        self.guard()
        policy = _identity(self.root, self.witness, self.cycle)
        check(
            s.dg(policy) == self.trusted
            and all(
                files._file(folder / "origin.json") == policy
                for folder in (self.root, self.witness)
            ),
            "ESCROW_IDENTITY",
        )

    @contextmanager
    def _lock(self, write):
        self.verify()
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            # Never wait past the operator veto or a hard research deadline.
            try:
                fcntl.flock(fd, (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("ESCROW_BUSY") from exc
            check(os.path.samestat(os.fstat(fd), self.root.lstat()), "ESCROW_IDENTITY")
            self.verify()
            yield
            self.verify()
        finally:
            os.close(fd)

    def _address(self, key):
        check(type(key) is str and key and key.strip() == key, "ESCROW_KEY")
        name = "pin-" + s.dg([self.trusted, key]) + ".json"
        return self.root / name, self.witness / name

    def _read(self, key):
        a, b = self._address(key)
        if not os.path.lexists(a) and not os.path.lexists(b):
            return None
        check(os.path.lexists(a) and os.path.lexists(b), "ESCROW_PARTIAL")
        row = files._file(a)
        check(
            row == files._file(b)
            and s.pin(row["pin"])
            and row == dict(origin=self.trusted, key=key, pin=row["pin"]),
            "ESCROW_RECEIPT",
        )
        return row["pin"]

    def lookup(self, address):
        with self._lock(False):
            return self._read(address)

    def _bind(self, key, digest):
        check(s.pin(digest), "ESCROW_PIN")
        previous = self._read(key)
        if previous is not None:
            check(previous == digest, "ESCROW_CONFLICT")
            return
        for path in self._address(key):
            self.verify()
            s.publish_v1(path, dict(origin=self.trusted, key=key, pin=digest))
        check(self._read(key) == digest, "ESCROW_RECEIPT")

    def _object(self, digest):
        check(s.pin(digest), "ESCROW_PIN")
        return self.root / ("original-" + digest + ".json")

    def original(self, digest):
        check(s.pin(digest), "ESCROW_PIN")
        with self._lock(False):
            check(self._read("original/" + digest) == digest, "ESCROW_ORIGINAL")
            body = files._file(self._object(digest))
            check(s.dg(body) == digest, "ESCROW_CONTENT")
            return s.sealed(body)

    def retain(self, packet, *, trusted):
        """For the independent owner only. Never accept a digest inferred by the caller's reader."""
        body = s.read(packet, trusted)
        with self._lock(True):
            name = "original/" + trusted
            path = self._object(trusted)
            if self._read(name) is None:
                s.publish_v1(path, body)
                self._bind(name, trusted)
            check(s.dg(files._file(path)) == trusted, "ESCROW_CONTENT")

    def attest(self, key, digest):
        """Pre-existing qualification anchors or an independently supplied terminal receipt."""
        check(
            key.startswith(("fit/", "universe/", "bootstrap/", "release/", "qualification/"))
            or key == storage.VERSION + "/" + self.cycle + "/terminal",
            "ESCROW_OWNER_KEY",
        )
        if key.startswith("qualification/") or key.endswith("/terminal"):
            self.original(digest)
        with self._lock(True):
            self._bind(key, digest)

    def _store(self, key, packet):
        """Internal immutable planning state. It cannot issue a qualification."""
        check(key.startswith("commission/"), "ESCROW_KEY")
        self.retain(packet, trusted=packet["sha256"])
        with self._lock(True):
            self._bind(key, packet["sha256"])

    def _load(self, key):
        digest = self.lookup(key)
        return None if digest is None else self.original(digest)

    def heads(self, day):
        """Replay both ordered checkpoint lists without trusting a local bootstrap head."""
        check(day.isdecimal(), "ESCROW_DAY")
        prefix = "head-" + day + "-"
        with self._lock(False):
            names = {
                p.name for folder in (self.root, self.witness) for p in folder.glob(prefix + "*")
            }
            check(names == {prefix + str(i) for i in range(len(names))}, "ESCROW_SEQUENCE")
            tip = None
            for i in range(len(names)):
                name = prefix + str(i)
                row = files._file(self.root / name)
                check(
                    row == files._file(self.witness / name)
                    and s.pin(row["pin"])
                    and row == dict(origin=self.trusted, name=name, previous=tip, pin=row["pin"]),
                    "ESCROW_CHAIN",
                )
                tip = row["pin"]
            return len(names), tip

    def checkpoint(self, day, index, previous, digest):
        check(
            day.isdecimal() and s.pin(digest) and type(index) is int and index >= 0, "ESCROW_HEAD"
        )
        name = f"head-{day}-{index}"
        with self._lock(True):
            row = dict(origin=self.trusted, name=name, previous=previous, pin=digest)
            for folder in (self.root, self.witness):
                if index:
                    prior = files._file(folder / f"head-{day}-{index - 1}")
                    check(
                        prior["pin"] == previous and prior["origin"] == self.trusted,
                        "ESCROW_PARENT",
                    )
                else:
                    check(previous is None, "ESCROW_PARENT")
                self.verify()
                s.publish_v1(folder / name, row)
            check(
                files._file(self.root / name) == files._file(self.witness / name) == row,
                "ESCROW_CHAIN",
            )


@dataclass(frozen=True)
class Journal:
    """Restricted PinKeeper for one approved programme. No owner deposit or signing API."""

    _store: Archive
    trusted: str

    def original(self, digest):
        return self._store.original(digest)

    def lookup(self, address):
        return self._store.lookup(address)

    def keep(self, address, digest):
        check(type(address) is str and ".." not in address.split("/"), "ESCROW_RECEIPT_KEY")
        check(
            s.pin(self.trusted) and self.lookup("commission/programme") == self.trusted,
            "ESCROW_PROGRAMME",
        )
        if address == "programme":
            check(digest == self.trusted, "ESCROW_PROGRAMME")
        elif address.startswith("qualified/"):
            check(self.lookup("commission/" + address) == digest, "ESCROW_QUALIFIED")
        elif address != dispatch._KEY:
            check(
                self.lookup("programme") == self.trusted
                and (
                    address == "learning-origin"
                    or (
                        re.fullmatch(r"[1-9][0-9]*/.+", address)
                        and not address.endswith("/successor")
                    )
                ),
                "ESCROW_RECEIPT_KEY",
            )
        with self._store._lock(True):
            self._store._bind(address, digest)
