"""Private offline custody. The commissioning owner and the receipt writer are separate."""

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import re

from scripts.ops import offline_schedule_failure_custody_v1 as files
from scripts.ops import offline_schedule_progress_v1 as proof
from scripts.ops import offline_schedule_requests_v1 as dispatch

storage, s, check = files.storage, files.s, files.check
VERSION = "s4.schedule.programme.custody.v1"


def _identity(root, witness, cycle, public):
    check(s.pin(cycle), "ESCROW_CYCLE")
    files._separate(root, witness)
    for folder in (root, witness):
        storage.signals._layout(folder)
    return dict(
        schema=VERSION,
        progress=public,
        cycle=cycle,
        authority="NONE",
        root=storage._identity(str(root)),
        witness=storage._identity(str(witness)),
    )


def inspect(root, witness, state, item):
    """Holder-side physical readback, using only independently registered locations."""
    binding = state["binding"]
    origin = binding["origin"]
    policy = _identity(root, witness, binding["cycle"], binding["public"])
    check(
        s.dg(policy) == origin
        and state["pending"] == item
        and all(files._file(p / "origin.json") == policy for p in (root, witness)),
        "PROGRESS_ORIGIN",
    )
    key, pin = item["key"], item["pin"]
    if item["kind"] == "origin":
        return True
    if item["kind"] == "day":
        name = f"head-{key}-{item['index']}"
        expected = dict(origin=origin, name=name, previous=item["previous"], pin=pin)
    else:
        name = "pin-" + s.dg([origin, key]) + ".json"
        expected = dict(origin=origin, key=key, pin=pin)
        if key.startswith("original/") or key.startswith("commission/"):
            body = files._file(root / ("original-" + pin + ".json"))
            check(s.dg(body) == pin, "PROGRESS_ORIGINAL")
            if key.startswith("original/"):
                check(key == "original/" + pin, "PROGRESS_ORIGINAL")
            else:
                check(state["addresses"].get("original/" + pin) == pin, "PROGRESS_ORIGINAL")
            if item["mandate"] and key.startswith("original/"):
                check(
                    body["custody"] == origin
                    and body["revision"] == item["mandate"]["revision"]
                    and item["mandate"]["request"] == pin,
                    "PROGRESS_MANDATE",
                )
            elif item["mandate"]:
                case = body["case"]
                check(
                    item["mandate"]
                    == dict(
                        case=s.dg(case),
                        generation=case["generation"],
                        revision=case["revision"],
                        request=case["request"],
                    )
                    and case["cycle"] == binding["cycle"]
                    and case["custody"] == origin,
                    "PROGRESS_MANDATE",
                )
    check(all(files._file(p / name) == expected for p in (root, witness)), "PROGRESS_READBACK")
    return True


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

    progress: proof.Progress

    @classmethod
    def initialize(cls, root, witness, cycle, *, guard, progress):
        guard()
        check(type(progress) is proof.Progress, "PROGRESS_REQUIRED")
        policy = _identity(root, witness, cycle, progress.public)
        obj = cls(root, witness, cycle, s.dg(policy), guard, progress)
        with obj._exclusive(True):
            state = obj._current()
            change = proof.intent("origin", "origin", obj.trusted)
            check(not state["opened"], "ESCROW_REUSE")
            for folder in (root, witness):
                names = {p.name for p in folder.iterdir()}
                check(
                    not names or (state["pending"] == change and names == {"origin.json"}),
                    "ESCROW_REUSE",
                )
            obj._write(
                state, change, [(folder / "origin.json", policy) for folder in (root, witness)]
            )
        obj.verify()
        return obj

    def _current(self, **kw):
        self.guard()
        check(type(self.progress) is proof.Progress, "PROGRESS_REQUIRED")
        state = self.progress.request(self.cycle, self.trusted, **kw)
        self.guard()
        return state

    def _policy(self):
        self.guard()
        policy = _identity(self.root, self.witness, self.cycle, self.progress.public)
        check(s.dg(policy) == self.trusted, "ESCROW_IDENTITY")
        return policy

    def _local(self):
        policy = self._policy()
        check(
            all(
                files._file(folder / "origin.json") == policy
                for folder in (self.root, self.witness)
            ),
            "ESCROW_IDENTITY",
        )

    def verify(self):
        self._local()
        state = self._current()
        check(state["opened"] and state["pending"] is None, "PROGRESS_INCOMPLETE")
        self._local()

    @contextmanager
    def _exclusive(self, write):
        self._policy()
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            # Never wait past the operator veto or a hard research deadline.
            try:
                fcntl.flock(fd, (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("ESCROW_BUSY") from exc
            check(os.path.samestat(os.fstat(fd), self.root.lstat()), "ESCROW_IDENTITY")
            self._policy()
            yield
            self._policy()
        finally:
            os.close(fd)

    @contextmanager
    def _lock(self, write):
        with self._exclusive(write):
            self._local()
            state = self._current()
            check(state["opened"] and (write or state["pending"] is None), "PROGRESS_INCOMPLETE")
            yield state
            self._local()
            if not write:
                check(s.dg(self._current()) == s.dg(state), "PROGRESS_CHANGED")

    def _write(self, state, change, rows):
        if state["pending"] is None:
            check(not any(os.path.lexists(p) for p, _ in rows), "PROGRESS_UNTRACKED")
            state = self._current(phase="prepare", state=state, change=change)
        else:
            check(s.dg(state["pending"]) == s.dg(change), "PROGRESS_PENDING")
        for path, body in rows:
            if change["kind"] == "origin":
                self._policy()
            else:
                self._local()
            check(s.dg(self._current()) == s.dg(state), "PROGRESS_CHANGED")
            s.publish_v1(path, body)
        check(all(s.dg(files._file(p)) == s.dg(b) for p, b in rows), "PROGRESS_READBACK")
        self._local()
        final = self._current(phase="commit", state=state, change=change)
        check(s.dg(self._current()) == s.dg(final), "PROGRESS_CHANGED")
        check(all(s.dg(files._file(p)) == s.dg(b) for p, b in rows), "PROGRESS_READBACK")

    def resume(self, *, packet=None):
        """Holder only. Repair one previously authorized incomplete write, never confirmed loss."""
        with self._lock(True) as state:
            change = state["pending"]
            if change is None:
                check(packet is None, "PROGRESS_UNEXPECTED")
                return
            key, pin = change["key"], change["pin"]
            if change["kind"] == "day":
                check(packet is None, "PROGRESS_UNEXPECTED")
                index, previous = self._chain(key, state, retry=True)
                check((index, previous) == (change["index"], change["previous"]), "ESCROW_PARENT")
                name = f"head-{key}-{index}"
                row = dict(origin=self.trusted, name=name, previous=previous, pin=pin)
                self._write(state, change, [(p / name, row) for p in (self.root, self.witness)])
                return
            check(change["kind"] == "address", "PROGRESS_KIND")
            body = None
            if key == "original/" + pin:
                body = files._file(self._object(pin)) if packet is None else s.read(packet, pin)
                check(s.dg(body) == pin, "ESCROW_CONTENT")
            else:
                check(packet is None, "PROGRESS_UNEXPECTED")
                if key.startswith(("commission/", "qualification/")) or key.endswith("/terminal"):
                    check(
                        self._read("original/" + pin, state) == pin
                        and s.dg(files._file(self._object(pin))) == pin,
                        "ESCROW_CONTENT",
                    )
            self._bind(key, pin, state, original=body, mandate=change["mandate"])

    def _address(self, key):
        check(type(key) is str and key and key.strip() == key, "ESCROW_KEY")
        name = "pin-" + s.dg([self.trusted, key]) + ".json"
        return self.root / name, self.witness / name

    def _pair(self, key):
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

    def _read(self, key, state):
        pin = self._pair(key)
        check(pin == state["addresses"].get(key), "PROGRESS_ADDRESS")
        return pin

    def lookup(self, address):
        with self._lock(False) as state:
            return self._read(address, state)

    def _bind(self, key, digest, state, *, original=None, mandate=None):
        check(s.pin(digest), "ESCROW_PIN")
        change = proof.intent("address", key, digest, mandate=mandate)
        if state["pending"] is None:
            previous = self._read(key, state)
            if previous is not None:
                check(previous == digest, "ESCROW_CONFLICT")
                if mandate is not None:
                    check(state["mandate"] == mandate, "PROGRESS_MANDATE")
                return
        rows = [] if original is None else [(self._object(digest), original)]
        rows.extend((p, dict(origin=self.trusted, key=key, pin=digest)) for p in self._address(key))
        self._write(state, change, rows)

    def _object(self, digest):
        check(s.pin(digest), "ESCROW_PIN")
        return self.root / ("original-" + digest + ".json")

    def original(self, digest):
        check(s.pin(digest), "ESCROW_PIN")
        with self._lock(False) as state:
            check(self._read("original/" + digest, state) == digest, "ESCROW_ORIGINAL")
            body = files._file(self._object(digest))
            check(s.dg(body) == digest, "ESCROW_CONTENT")
            return s.sealed(body)

    def _mandate(self, case):
        check(
            case["custody"] == self.trusted
            and case["cycle"] == self.cycle
            and all(self.progress.public not in keys for keys in case["keys"].values()),
            "PROGRESS_INDEPENDENCE",
        )
        return dict(
            generation=case["generation"],
            revision=case["revision"],
            case=s.dg(case),
            request=case["request"],
        )

    def retain(self, packet, *, trusted, case=None):
        """For the independent owner only. Never accept a digest inferred by the caller's reader."""
        body = s.read(packet, trusted)
        with self._lock(True) as state:
            name = "original/" + trusted
            path = self._object(trusted)
            context = None if case is None else self._mandate(case)
            self._bind(name, trusted, state, original=body, mandate=context)
            check(s.dg(files._file(path)) == trusted, "ESCROW_CONTENT")

    def attest(self, key, digest, *, archive=None, programme=None):
        """Pre-existing qualification anchors or an independently supplied terminal receipt."""
        check(
            key.startswith(("fit/", "universe/", "bootstrap/", "release/", "qualification/"))
            or key == storage.VERSION + "/" + self.cycle + "/terminal",
            "ESCROW_OWNER_KEY",
        )
        if archive is not None:
            from scripts.ops import offline_schedule_cycle_archive_v1 as cold
            from scripts.ops import offline_schedule_continuity_v1 as continuity

            check(
                type(archive) is cold.CycleArchive
                and key.endswith("/terminal")
                and type(programme) is continuity.Programme
                and type(programme.keeper) is Journal
                and programme.keeper._store is self
                and programme.keeper.trusted == programme.trusted,
                "COLD_PROGRAMME",
            )
            archive.guard()
        if key.startswith("qualification/") or key.endswith("/terminal"):
            self.original(digest)
        with self._lock(True) as state:
            self._bind(key, digest, state)
        # Only after closing the independent custody lock. Retry the identical
        # event on failure, never invent a second terminal or bypass the reader.
        if archive is not None:
            terminal = s.read(self.original(digest), digest)
            if terminal["status"] == "DONE":
                check(terminal["programme"] == programme.trusted, "COLD_PROGRAMME")
                plan = s.read(self._load("commission/registered"), programme.trusted)
                ticket = plan["days"][0]["proposal"]["body"]["study"]["storage"]
                check(ticket["body"]["profile"]["cycle"] == self.cycle, "COLD_CYCLE")
                return archive.close(ticket, keeper=programme.keeper, programme=programme)

    def _store(self, key, packet):
        """Internal immutable planning state. It cannot issue a qualification."""
        check(key.startswith("commission/"), "ESCROW_KEY")
        self.retain(packet, trusted=packet["sha256"])
        with self._lock(True) as state:
            mandate = None
            if key == "commission/mandate":
                case = s.read(packet, packet["sha256"])["case"]
                mandate = self._mandate(case)
            self._bind(key, packet["sha256"], state, mandate=mandate)

    def _load(self, key):
        digest = self.lookup(key)
        return None if digest is None else self.original(digest)

    def _chain(self, day, state, *, retry=False):
        check(type(day) is str and re.fullmatch("[1-9][0-9]*", day), "ESCROW_DAY")
        prefix = "head-" + day + "-"
        pins = state["days"].get(day, [])
        names = {p.name for folder in (self.root, self.witness) for p in folder.glob(prefix + "*")}
        if retry:
            names.discard(prefix + str(len(pins)))
        check(names == {prefix + str(i) for i in range(len(pins))}, "ESCROW_SEQUENCE")
        tip = None
        for i, pin in enumerate(pins):
            name = prefix + str(i)
            row = files._file(self.root / name)
            check(
                row == files._file(self.witness / name)
                and s.pin(pin)
                and row == dict(origin=self.trusted, name=name, previous=tip, pin=pin),
                "ESCROW_CHAIN",
            )
            tip = pin
        return len(pins), tip

    def heads(self, day):
        with self._lock(False) as state:
            return self._chain(day, state)

    def checkpoint(self, day, index, previous, digest):
        change = proof.intent("day", day, digest, index=index, previous=previous)
        with self._lock(True) as state:
            count, tip = self._chain(day, state, retry=state["pending"] == change)
            if state["pending"] is None and index == count - 1 and tip == digest:
                pins = state["days"][day]
                check(previous == (pins[-2] if index else None), "ESCROW_PARENT")
                return
            check((index, previous) == (count, tip), "ESCROW_PARENT")
            name = f"head-{day}-{index}"
            row = dict(origin=self.trusted, name=name, previous=previous, pin=digest)
            self._write(state, change, [(p / name, row) for p in (self.root, self.witness)])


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
        with self._store._lock(True) as state:
            self._store._bind(address, digest, state)
