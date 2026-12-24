"""Append-only development records. Only the external reviewer can confirm a head."""

import fcntl
import json
import os
import tempfile
from pathlib import Path
from contextlib import contextmanager
from time import time_ns

from scripts.ops.autonomy_control_v1 import steuerung as ctl
from src.experiments.double_play_comparison_lock_v1 import digest, encode, sealed, read, pin, stamp
from src.ops.filegate_recovery_authority_v1 import _verify
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

FLOW = ("OPEN", "ORDER1", "SELECT1", "SIGNAL", "SHADOW", "ORDER2", "SELECT2", "PAPER", "EXPORT")
ROLES = dict(
    OPEN="mandate",
    ORDER1="mandate",
    ORDER2="mandate",
    SIGNAL="producer",
    SHADOW="producer",
    PAPER="producer",
    EXPORT="mandate",
)


def check(ok, code):
    if not ok:
        raise ValueError("DEVELOPMENT_" + code)


def private(folder):
    info = folder.lstat()
    check(
        folder.resolve() == folder
        and folder.is_dir()
        and info.st_uid == os.getuid()
        and info.st_mode & 0o077 == 0,
        "DIRECTORY",
    )


def write(folder, name, packet):
    dest = folder / name
    data = encode(packet)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".pending-", delete=False) as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        try:
            os.link(tmp.name, dest)
        finally:
            os.unlink(tmp.name)
        os.fsync(fd)
        check(ctl.private(dest) == data, "READBACK")
    finally:
        os.close(fd)


def packet(path):
    raw = ctl.private(path)
    body = json.loads(raw)
    check(encode(body) == raw, "ENCODING")
    return body


class Series:
    def __init__(self, cfg, revision):
        self.cfg = cfg
        self.key = digest(cfg)
        self.root = Path(cfg["records"])
        self.control = Path(cfg["control"])
        self.keys = cfg["keys"]
        check(
            set(cfg)
            == {
                "revision",
                "authority",
                "identity",
                "canonical",
                "records",
                "control",
                "keys",
                "expires_ns",
                "request",
                "reserve_ns",
                "groups",
            }
            and cfg["revision"] == revision
            and cfg["authority"] == "NONE"
            and pin(cfg["identity"])
            and pin(cfg["request"])
            and pin(cfg["groups"])
            and stamp(cfg["expires_ns"])
            and stamp(cfg["reserve_ns"])
            and isinstance(cfg["canonical"], str)
            and cfg["canonical"].strip()
            and set(self.keys) == {"mandate", "producer", "reviewer"}
            and all(pin(v) for v in self.keys.values())
            and len(set(self.keys.values())) == 3,
            "MANIFEST",
        )
        require_nonlive_write_paths_v1(self.root, self.control)
        for folder in (self.root, self.control):
            private(folder)
        check(
            self.root != self.control
            and self.root not in self.control.parents
            and self.control not in self.root.parents,
            "SEPARATION",
        )

    @contextmanager
    def locked(self):
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)

    def verify(self, event, action, prior, now):
        if action in ROLES:
            b = _verify(event, self.keys[ROLES[action]])
        else:
            b = event
        check(
            set(b) == {"series", "previous", "action", "issued_ns", "expires_ns", "payload"}
            and b["series"] == self.key
            and b["previous"] == prior
            and b["action"] == action
            and stamp(b["issued_ns"])
            and stamp(b["expires_ns"])
            and b["issued_ns"] <= now < b["expires_ns"] <= self.cfg["expires_ns"],
            "COMMAND",
        )
        return b

    def snapshot(self):
        """Read both stores again, including all prior signatures. No automatic repair."""
        rows = {}
        prior = self.key
        confirmed = True
        last = 0
        names = set()
        copies = set()
        for i, action in enumerate(FLOW):
            name = f"{i:02d}-{action}.json"
            if not os.path.lexists(self.root / name):
                break
            check(confirmed, "UNCONFIRMED")
            row = packet(self.root / name)
            body = read(row, row["sha256"])
            at = body["accepted_ns"]
            command = self.verify(body["event"], action, prior, at)
            check(stamp(at) and last <= command["issued_ns"] <= at, "CLOCK")
            names.add(name)
            rows[action] = body
            prior = row["sha256"]
            last = at
            confirmed = os.path.lexists(self.control / name)
            if confirmed:
                ack = _verify(packet(self.control / name), self.keys["reviewer"])
                check(
                    ack == dict(series=self.key, index=i, record=row)
                    and digest(ack["record"]) == digest(row),
                    "COPY",
                )
                copies.add(name)
        for folder, expected in ((self.root, names), (self.control, copies)):
            check(
                {p.name for p in folder.iterdir() if not p.name.startswith(".pending-")}
                == expected,
                "CHAIN",
            )
        return rows, prior, confirmed

    def audit(self):
        """Rebuild the V4 handoff solely from reviewer-signed copies, without a clock reset."""
        from .entwicklung import finish

        prior = self.key
        rows = {}
        for i, action in enumerate(FLOW):
            ack = _verify(packet(self.control / f"{i:02d}-{action}.json"), self.keys["reviewer"])
            row = ack["record"]
            check(ack["series"] == self.key and ack["index"] == i, "REVIEW")
            b = read(row, row["sha256"])
            self.verify(b["event"], action, prior, b["accepted_ns"])
            rows[action] = b
            prior = row["sha256"]
        result = finish(self.cfg, rows, rows["EXPORT"]["event"]["body"]["payload"])
        check(encode(result) == encode(rows["EXPORT"]["result"]), "REPLAY")
        return dict(head=prior, series=self.key, **result)

    def confirm(self, copy, *, gate=None):
        with self.locked():
            rows, head, confirmed = self.snapshot()
            ack = _verify(copy, self.keys["reviewer"])
            i = len(rows) - 1
            check(
                i >= 0
                and ack
                == dict(
                    series=self.key, index=i, record=packet(self.root / f"{i:02d}-{FLOW[i]}.json")
                )
                and ack["record"]["sha256"] == head,
                "COPY",
            )
            check(
                encode(ack["record"]) == ctl.private(self.root / f"{i:02d}-{FLOW[i]}.json"), "COPY"
            )
            if gate is not None:
                gate()
            if not confirmed:
                write(self.control, f"{i:02d}-{FLOW[i]}.json", copy)
            return self.snapshot()[1]

    def advance(self, event, *, gate, select=False):
        from .entwicklung import transition

        with self.locked():
            rows, head, confirmed = self.snapshot()
            gate()
            for row in rows.values():
                if digest(row["event"]) == digest(event):
                    check(not select, "DUPLICATE_START")
                    return head
            i = len(rows)
            check(confirmed and i < len(FLOW), "UNCONFIRMED")
            action = FLOW[i]
            check(select == (action not in ROLES), "HOST_ONLY")
            b = self.verify(event, action, head, time_ns())
            check(not rows or b["issued_ns"] >= rows[FLOW[i - 1]]["accepted_ns"], "CLOCK")
            result = transition(self, rows, action, b["payload"])
            gate()
            at = time_ns()
            self.verify(event, action, head, at)
            if action == "SIGNAL":
                check(
                    at < result["body"]["record"]["body"]["target_ns"] - 60 * 10**9, "LATE_SIGNAL"
                )
            if action in ("SHADOW", "PAPER"):
                slot = "1" if action == "SHADOW" else "2"
                check(
                    at < result["state"]["body"]["spec"]["windows"][slot]["end_ns"], "LATE_RESULT"
                )
            row = sealed(dict(event=event, result=result, accepted_ns=at))
            write(self.root, f"{i:02d}-{action}.json", row)
            check(self.snapshot()[1] == row["sha256"], "COMMIT")
            return row["sha256"]
