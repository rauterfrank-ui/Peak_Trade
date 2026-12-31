"""Private, explicitly bound 08c witness. No polling, registration or authority."""

import base64
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import hashlib
import os
from pathlib import Path
import re

from scripts.ops import offline_schedule_storage_v1 as storage

s, check = storage.s, storage.check
VERSION = "s4.schedule.failure.custody.v1"


def _file(path):
    stat = path.lstat()
    check(
        path.is_file()
        and not path.is_symlink()
        and stat.st_nlink == 1
        and stat.st_uid == os.getuid()
        and not stat.st_mode & 0o077,
        "CUSTODY_FILE",
    )
    data = s.read_v1(path)
    after = path.lstat()
    check(
        (stat.st_dev, stat.st_ino, stat.st_ctime_ns)
        == (after.st_dev, after.st_ino, after.st_ctime_ns),
        "CUSTODY_CHANGED",
    )
    return data


def _separate(a, b):
    first, second = s._identity(Path(a)), s._identity(Path(b))
    check(not first.is_relative_to(second) and not second.is_relative_to(first), "CUSTODY_OVERLAP")


def _policy(root, sequence, lineage, checkpoints=None):
    check(s.pin(lineage), "CUSTODY_LINE")
    _separate(root, sequence)
    for path in (root, sequence):
        storage.signals._layout(path)
    policy = dict(
        schema=VERSION,
        authority="NONE",
        lineage=lineage,
        root=storage._identity(str(root)),
        sequence=storage._identity(str(sequence)),
    )
    if checkpoints is not None:
        for path in (root, sequence):
            _separate(path, checkpoints)
        storage.signals._layout(checkpoints)
        policy["checkpoints"] = storage._identity(str(checkpoints))
    return policy


def _name(i):
    return f"{i // 2}." + ("receipt" if i % 2 else "claim")


def _diagnostics(claim):
    return [ref for ref in claim["initial"] or [] if ref["kind"] == "diagnostic"]


@dataclass(frozen=True)
class FailureCustody:
    """Hold anchor and any last confirmed checkpoint outside both directories."""

    root: Path
    anchor: str
    guard: object
    minimum: tuple | None = None
    checkpoints: object | None = None

    @classmethod
    def initialize(cls, root, sequence, lineage, *, guard):
        """One explicit bootstrap in two existing, separate, empty private roots."""
        guard()
        policy = _policy(root, sequence, lineage)
        check(not any(sequence.iterdir()) and not any(root.iterdir()), "CUSTODY_NONEMPTY")
        guard()
        s.publish_v1(root / "policy.json", policy)
        obj = cls(root, s.dg(policy), guard)
        obj._policy()
        return obj

    def _policy(self):
        self.guard()
        storage.signals._layout(self.root)
        storage._identity(str(self.root))
        value = _file(self.root / "policy.json")
        external = None
        if self.checkpoints is not None:
            from scripts.ops.offline_schedule_failure_checkpoint_v1 import CheckpointStore

            check(
                type(self.checkpoints) is CheckpointStore and self.checkpoints._origin() == value,
                "CHECKPOINT_BINDING",
            )
            external = self.checkpoints.root
        check(
            s.pin(self.anchor)
            and s.dg(value) == self.anchor
            and value == _policy(self.root, Path(value["sequence"][0]), value["lineage"], external),
            "CUSTODY_POLICY",
        )
        self.guard()
        return value

    def history(self):
        from scripts.ops.offline_schedule_failure_handoff_v1 import History

        policy = self._policy()
        return History(Path(policy["sequence"][0]), policy["lineage"], self)

    @contextmanager
    def _locked(self, *, write=False, repair=False):
        policy = self._policy()
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB)
            check(
                os.fstat(fd).st_ino == policy["root"][2] and self._policy() == policy,
                "CUSTODY_CHANGED",
            )
            files = set(os.listdir(fd)) - {"policy.json"}
            count = len(files)
            check(files == {_name(i) for i in range(count)}, "CUSTODY_SEQUENCE")
            if self.minimum is not None:
                size, pin = self.minimum
                check(
                    type(size) is int
                    and 0 <= size <= count
                    and s.pin(pin)
                    and self._tip(size) == pin,
                    "CUSTODY_ROLLBACK",
                )
            check(not repair or write, "CHECKPOINT_LOCK")
            if self.checkpoints is not None:
                self.checkpoints.verify(self, policy, count, repair=repair)
            yield policy, count
            check(policy == self._policy(), "CUSTODY_CHANGED")
        finally:
            os.close(fd)

    def _tip(self, count):
        return self.anchor if not count else s.dg(_file(self.root / _name(count - 1)))

    def _record(self, i, previous=None):
        packet = _file(self.root / _name(i))
        check(
            packet["anchor"] == self.anchor
            and packet["name"] == _name(i)
            and packet["previous"] == (self._tip(i) if previous is None else previous)
            and packet["authority"] == "NONE",
            "CUSTODY_RECORD",
        )
        body = packet["original"]
        if i % 2:
            check(
                [[s.dg(r) for r in group] for group in packet["evidence"]] == body["failure_pins"],
                "CUSTODY_FAILURE",
            )
        else:
            refs = _diagnostics(body)
            check(
                len(refs) == len(packet["evidence"])
                and all(
                    hashlib.sha256(base64.b64decode(raw, validate=True)).hexdigest()
                    == ref["sha256"]
                    for ref, raw in zip(refs, packet["evidence"], strict=True)
                ),
                "CUSTODY_DIAGNOSTIC",
            )
        if self.checkpoints is not None:
            self.checkpoints.check_packet(i, packet)
        return packet

    def _inventory(self, count):
        # Keep only verified pins for this one read. No retained raw packet cache.
        parent = self.anchor
        pins = {}
        for i in range(count):
            self.guard()
            record = self._record(i, parent)
            pins[_name(i)] = s.dg(record["original"])
            parent = s.dg(record)
        return pins, parent

    def checkpoint(self):
        """Read-only external rollback floor, including the empty genesis."""
        with self._locked() as (_, count):
            return count, self._inventory(count)[1]

    def _binding(self, policy):
        bound = dict(root=policy["root"], anchor=self.anchor)
        if self.checkpoints is not None:
            bound.update(checkpoints=policy["checkpoints"], origin=self.checkpoints.trusted)
        return bound

    def binding(self, identity, lineage, roots, initial):
        with self._locked() as (policy, count):
            check(identity == policy["sequence"] and lineage == policy["lineage"], "CUSTODY_OWNER")
            for name in [*roots, *(r["root"] for r in initial or [])]:
                _separate(self.root, name)
                if self.checkpoints is not None:
                    _separate(self.checkpoints.root, name)
            pins, _ = self._inventory(count)
            return self._binding(policy), pins

    @staticmethod
    def _index(address, policy):
        from scripts.ops.offline_schedule_failure_handoff_v1 import VERSION as handoff

        prefix = handoff + "/" + policy["lineage"] + "/"
        match = re.fullmatch(r"(0|[1-9][0-9]*)\.(claim|receipt)", address.removeprefix(prefix))
        check(address.startswith(prefix) and match, "CUSTODY_ADDRESS")
        return int(match[1]) * 2 + int(match[2] == "receipt")

    def lookup(self, address):
        with self._locked() as (policy, count):
            i = self._index(address, policy)
            check(i <= count + 1, "CUSTODY_INDEX")
            if i >= count:
                return None
            return s.dg(self._record(i)["original"])

    def original(self, digest):
        return s.sealed(self.evidence(digest)["body"]["original"])

    def evidence(self, digest):
        """Read a verified independent copy without substituting it for a day archive."""
        check(s.pin(digest), "CUSTODY_DIGEST")
        with self._locked() as (_, count):
            for i in range(count):
                item = self._record(i)
                if s.dg(item["original"]) == digest:
                    return s.sealed(item)
        raise ValueError("S4_SCHEDULE_CUSTODY_UNKNOWN")

    def _verify(self, policy, i, item):
        from scripts.ops import offline_schedule_bootstrap_v1 as b
        from scripts.ops import offline_schedule_failure_handoff_v1 as handoff

        if not i % 2:
            parent = s.dg(self._record(i - 1)["original"]) if i else None
            marker = dict(
                schema=handoff.VERSION,
                authority="NONE",
                lineage=policy["lineage"],
                location=policy["sequence"],
                index=i // 2,
                parent=parent,
                custody=self._binding(policy),
            )
            check(
                set(item) == {"marker", "operation", "archives", "initial"}
                and item["marker"] == marker
                and s.pin(item["operation"])
                and (not i or item["initial"] is None),
                "CUSTODY_CLAIM",
            )
            roots = item["archives"]
            check(type(roots) is list and roots and len(set(roots)) == len(roots), "CUSTODY_ROOTS")
            for name in roots:
                storage.signals._layout(Path(name))
                _separate(self.root, name)
                _separate(policy["sequence"][0], name)
                if self.checkpoints is not None:
                    _separate(self.checkpoints.root, name)
            b._resolve(item["initial"], [], b.p.clock())
            return [
                base64.b64encode(b.memory._file(r["receipt"]).read_bytes()).decode("ascii")
                for r in _diagnostics(item)
            ]

        request = self._record(i - 1)["original"]
        roots, heads = request["archives"], item["heads"]
        check(
            0 < len(heads) <= len(roots)
            and (item["status"] == "BLOCKED" or len(roots) == len(heads)),
            "CUSTODY_DAYS",
        )
        states = []
        for name, head in zip(roots[: len(heads)], heads, strict=True):
            self.guard()
            path = Path(name)
            old, count = b._read(path, head, prefix=b.archive.Prefix(path))
            plan = old.plan
            if len(roots) == 1:
                pin = s.dg([request["operation"], request["marker"]])
                if "followup" in plan:
                    pin = s.dg([pin, plan["followup"]])
                check(plan["draft_pin"] == pin, "CUSTODY_DAY")
            else:
                check(plan["resources"]["programme"] == request["operation"], "CUSTODY_PROGRAMME")
            state = b._status(old, count, head)
            check(state["status"] in ("BLOCKED", "PROPOSAL_ONLY"), "CUSTODY_OPEN")
            states.append(
                dict(
                    state,
                    result={
                        k: state["result"][k]
                        for k in ("preparation", "followup")
                        if k in state["result"]
                    }
                    if state["result"]
                    else None,
                )
            )
            del old, state
        expected = handoff.terminal(s.dg(request), states, b.p.clock, b.ctx._at, custody=True)
        check(item == expected, "CUSTODY_TERMINAL")
        return [r["failures"] for r in states]

    def _packet(self, policy, i, digest):
        path = Path(policy["sequence"][0]) / _name(i)
        data = _file(path)
        check(s.dg(data) == digest, "CUSTODY_PIN")
        evidence = self._verify(policy, i, data)
        packet = dict(
            anchor=self.anchor,
            authority="NONE",
            name=_name(i),
            previous=self._tip(i),
            original=data,
            evidence=evidence,
        )
        check(self._policy() == policy and _file(path) == data, "CUSTODY_CHANGED")
        return packet

    def _publish(self, i, packet):
        self.guard()
        s.publish_v1(self.root / _name(i), packet)
        check(self._record(i) == packet, "CUSTODY_READBACK")

    def keep(self, address, digest):
        """A pin alone is insufficient. Verify the proposal and take independent custody."""
        with self._locked(write=True) as (policy, count):
            i = self._index(address, policy)
            check(i <= count and s.pin(digest), "CUSTODY_INDEX")
            if i < count:
                data = _file(Path(policy["sequence"][0]) / _name(i))
                check(
                    s.dg(data) == digest and self._record(i)["original"] == data, "CUSTODY_CONFLICT"
                )
                return
            packet = self._packet(policy, i, digest)
            if self.checkpoints is not None:
                prepared = self.checkpoints.prepare(self, i, packet)
            self._publish(i, packet)
            if self.checkpoints is not None:
                self.checkpoints.confirm(self, prepared)
