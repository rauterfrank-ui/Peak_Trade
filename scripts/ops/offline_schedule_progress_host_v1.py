"""Inactive macOS custody adapter. No installation, listener, self-grant or key material."""

from contextlib import closing, contextmanager
from copy import deepcopy
from dataclasses import dataclass
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import stat
import sys
import time
from typing import Callable

from scripts.ops import offline_schedule_programme_custody_v1 as custody

proof, storage, s, check = custody.proof, custody.storage, custody.s, custody.check
VERSION = "s4.schedule.progress.host.v1"
PAGE = 4096
SYSTEM = Path("/Library/Application Support/PeakTrade")
DB = "register.sqlite"
NEXT = "register.next"
HEAD = "current.json"


def _policy(packet, trusted):
    p = s.read(packet, trusted)
    check(
        set(p) - {"calendar"}
        == {
            "schema",
            "binding",
            "revision",
            "generation",
            "client",
            "reader",
            "client_uid",
            "service_uid",
            "budget",
            "primary",
            "recovery",
            "pages",
            "journal_bytes",
            "scratch_bytes",
            "known_ns",
            "until_ns",
            "timeout_ns",
            "authority",
        }
        and p["schema"] == VERSION
        and p["authority"] == "NONE",
        "HOST_GRANT",
    )
    b = p["binding"]
    check(
        b == proof.scope(b["cycle"], b["origin"], b["public"])
        and re.fullmatch("[a-f0-9]{40}", p["revision"])
        and all(
            s.stamp(p[k])
            for k in (
                "generation",
                "client_uid",
                "service_uid",
                "pages",
                "journal_bytes",
                "scratch_bytes",
                "known_ns",
                "until_ns",
                "timeout_ns",
            )
        )
        and p["client_uid"] != p["service_uid"]
        and p["known_ns"] < p["until_ns"]
        and len({b["public"], p["client"], p["reader"]}) == 3
        and all(
            s.pin(p[k]) and proof.trace.crypto_core_ed25519_is_valid_point(bytes.fromhex(p[k]))
            for k in ("client", "reader")
        ),
        "HOST_SCOPE",
    )
    # Two stable images, two simultaneous replacements and the temporary SQL rollback journal.
    check(
        5 <= p["pages"] < 2**31
        and p["journal_bytes"] >= 2 * p["pages"] * PAGE
        and p["scratch_bytes"] >= 4 * PAGE,
        "HOST_BOUNDS",
    )
    for k in ("budget", "primary", "recovery"):
        path, dev, inode = p[k]
        check(
            Path(path).is_absolute() and s.stamp(inode) and s.stamp(dev) and dev == p["budget"][1],
            "HOST_DEVICE",
        )
    return p


def reservation(packet, trusted):
    p = _policy(packet, trusted)
    return dict(
        grant=trusted,
        cycle=p["binding"]["cycle"],
        budget=p["budget"],
        bytes=4 * p["pages"] * PAGE + p["journal_bytes"] + p["scratch_bytes"],
    )


def _live(p, veto):
    now = time.time_ns()
    check(veto() is False and p["known_ns"] <= now <= time.time_ns() < p["until_ns"], "HOST_STOP")
    return now


def _access(p, trusted, veto, *, create=False, preview=False):
    check(os.getuid() == p["client_uid"], "HOST_CLIENT")
    _live(p, veto)
    storage.progress_reserve(reservation(s.sealed(p), trusted), create=create, preview=preview)
    _live(p, veto)


def reserve(packet, *, trusted, veto, create=False):
    """Client-side preview by default. Allocation only on the independent first grant."""
    p = _policy(packet, trusted)
    check(type(create) is bool, "HOST_GRANT")
    _access(p, trusted, veto, create=create, preview=not create)
    if create:
        _access(p, trusted, veto)
    return reservation(packet, trusted)


def _signed(query, role, value, sign):
    at = time.time_ns()
    return dict(at_ns=at, signature=sign(proof.trace.message(query, VERSION, role, value, at)))


def _verify(p, query, role, value, entry):
    now = time.time_ns()
    proof.trace._verify(
        p[role],
        query,
        VERSION,
        role,
        value,
        entry,
        max(p["known_ns"], query["until_ns"] - p["timeout_ns"]),
        min(query["until_ns"], now),
    )


@dataclass(frozen=True)
class ClientApproval:
    """A separate client principal receives the whole query, never a digest to sign."""

    ask: Callable

    def proof_for(self, query, grant, policy, veto):
        start = _live(policy, veto)
        tick = time.monotonic_ns()
        limit = min(query["until_ns"], start + 10**9)
        check(start < limit, "HOST_CLIENT_EXPIRED")
        proof_entry = deepcopy(self.ask(deepcopy(query), grant))
        end = _live(policy, veto)
        check(
            start <= end < limit and 0 <= time.monotonic_ns() - tick < limit - start,
            "HOST_CLIENT_EXPIRED",
        )
        proof.trace._verify(
            policy["client"], query, VERSION, "client", grant, proof_entry, start, end
        )
        return proof_entry


def client(packet, *, trusted, sign, exchange, veto):
    """External transport sees a bounded signed operation, never a path or a database handle."""
    p = _policy(packet, trusted)
    claim = reservation(packet, trusted)

    def send(query):
        check(query["binding"] == p["binding"], "HOST_BINDING")
        _access(p, trusted, veto)
        request = dict(query=query, grant=trusted)
        approval = (
            sign.proof_for(query, trusted, p, veto)
            if isinstance(sign, ClientApproval)
            else _signed(query, "client", trusted, sign)
        )
        response = exchange(dict(request, client=approval))
        _access(p, trusted, veto)
        return response

    return proof.Progress(p["binding"]["public"], p["timeout_ns"], send, veto, claim, s.sealed(p))


def _peer(channel, uid):
    """Check a connected local macOS descriptor supplied by the deployment owner."""
    check(
        sys.platform == "darwin"
        and channel.family == socket.AF_UNIX
        and channel.type == socket.SOCK_STREAM,
        "HOST_CHANNEL",
    )
    getpeer = ctypes.CDLL(None).getpeereid
    getpeer.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
    getpeer.restype = ctypes.c_int
    user, group = ctypes.c_uint(), ctypes.c_uint()
    check(
        getpeer(channel.fileno(), ctypes.byref(user), ctypes.byref(group)) == 0
        and user.value == uid,
        "HOST_PEER",
    )


def _frame(channel, until, limit, send=None):
    wall, tick = time.time_ns(), time.monotonic_ns()

    def deadline():
        now = time.time_ns()
        elapsed = time.monotonic_ns() - tick
        check(now >= wall and elapsed >= 0, "HOST_EXPIRED")
        remaining = until - max(now, wall + elapsed)
        check(remaining > 0, "HOST_EXPIRED")
        channel.settimeout(remaining / 10**9)

    def read(n):
        buf = bytearray()
        while len(buf) < n:
            deadline()
            block = channel.recv(min(65536, n - len(buf)))
            check(block, "HOST_TRUNCATED")
            buf.extend(block)
        return buf

    if send is not None:
        data = json.dumps(send, separators=(",", ":"), allow_nan=False).encode()
        check(0 < len(data) <= limit, "HOST_LENGTH")
        deadline()
        channel.sendall(len(data).to_bytes(4, "big") + data)
        return
    size = int.from_bytes(read(4), "big")
    check(0 < size <= limit, "HOST_LENGTH")
    return json.loads(read(size))


def exchange(channel, packet, *, trusted, message):
    """One already connected channel per request. No listener or background activity."""
    p = _policy(packet, trusted)
    _peer(channel, p["service_uid"])
    until = min(message["query"]["until_ns"], time.time_ns() + p["timeout_ns"])
    limit = p["pages"] * PAGE
    _frame(channel, until, limit, message)
    return _frame(channel, until, limit)


def readback(packet, *, trusted, root, witness, sign, veto, message, state):
    """Private physical reader under the archive owner. Never sign a claimed result."""
    p = _policy(packet, trusted)
    query = message["query"]
    _live(p, veto)
    check(
        os.getuid() == p["client_uid"]
        and message["grant"] == trusted
        and query["phase"] == "commit"
        and query["binding"] == p["binding"] == state["binding"]
        and query["expected"] == s.dg(state)
        and time.time_ns() < query["until_ns"],
        "HOST_READER",
    )
    _verify(p, query, "client", trusted, message["client"])
    check(custody.inspect(root, witness, state, query["change"]) is True, "HOST_READBACK")
    wall, tick = _live(p, veto), time.monotonic_ns()
    check(wall < query["until_ns"], "HOST_EXPIRED")
    result = _signed(query, "reader", trusted, sign)
    end = min(query["until_ns"], wall + 10**9)
    check(
        wall <= _live(p, veto) < end and 0 <= time.monotonic_ns() - tick < end - wall,
        "HOST_EXPIRED",
    )
    return result


def _service(p):
    uid = p["service_uid"]
    check(sys.platform == "darwin" and os.getuid() == os.geteuid() == uid, "HOST_SERVICE_ACCOUNT")
    for name in ("primary", "recovery"):
        path = Path(p[name][0])
        check(path.is_relative_to(SYSTEM) and path != SYSTEM, "HOST_SYSTEM_PATH")
        for parent in path.parents:
            st = parent.lstat()
            check(
                stat.S_ISDIR(st.st_mode) and st.st_uid in (0, uid) and not st.st_mode & 0o022,
                "HOST_PARENT",
            )


def _regular(path):
    st = path.lstat()
    check(
        stat.S_ISREG(st.st_mode)
        and st.st_nlink == 1
        and st.st_uid == os.getuid()
        and stat.S_IMODE(st.st_mode) == 0o600,
        "HOST_FILE",
    )
    return st


def _digest(path, limit):
    st = _regular(path)
    check(0 < st.st_size <= limit, "HOST_SIZE")
    with path.open("rb") as stream:
        check(os.path.samestat(st, os.fstat(stream.fileno())), "HOST_FILE")
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(1024**2), b""):
            h.update(block)
    check(st.st_ctime_ns == _regular(path).st_ctime_ns, "HOST_CHANGED")
    return h.hexdigest()


def _sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
        if sys.platform == "darwin" and not path.is_dir():
            fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
    finally:
        os.close(fd)


def _stage(path, source=None):
    if os.path.lexists(path):
        _regular(path)
        path.unlink()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        if source is not None:
            with source.open("rb") as src:
                shutil.copyfileobj(src, stream)


def _open(path, p, *, read=False):
    _regular(path)
    # No automatic database creation, even on first allocation (exclusive staging above).
    db = sqlite3.connect(
        path.as_uri() + ("?mode=ro&immutable=1" if read else "?mode=rw"), uri=True, timeout=0
    )
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        if not read:
            db.execute("PRAGMA page_size=4096")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA fullfsync=ON")
            check(
                db.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",)
                and db.execute("PRAGMA fullfsync").fetchone() == (1,)
                and db.execute("PRAGMA max_page_count=" + str(p["pages"])).fetchone()
                == (p["pages"],),
                "HOST_DURABILITY",
            )
        check(db.execute("PRAGMA page_size").fetchone() == (PAGE,), "HOST_PAGE")
        return db
    except BaseException:
        db.close()
        raise


def _require_control(veto, trusted):
    from scripts.ops import offline_schedule_service_control_v1 as control

    check(type(veto) is control.Guard and veto.binding["grant"] == trusted, "HOST_CONTROL")
    return veto


@dataclass(frozen=True)
class Host:
    """One custodian process per operation. All dependencies come from outside the request."""

    packet: dict
    trusted: str
    veto: Callable
    authorize: Callable
    inspect: Callable
    sign: socket.socket

    @contextmanager
    def _lock(self):
        p = _policy(self.packet, self.trusted)
        _service(p)
        _require_control(self.veto, self.trusted).signer(self.sign)
        root, backup = [Path(p[k][0]) for k in ("primary", "recovery")]
        custody.files._separate(root, backup)

        def guard():
            _live(p, self.veto)
            for name in ("primary", "recovery"):
                check(storage._identity(p[name][0]) == p[name], "HOST_LOCATION")
            snapshot = storage.ledger.store.capacity(
                root, planned=reservation(self.packet, self.trusted)["bytes"]
            )
            check(
                snapshot["status"] == "OK" and snapshot["load_per_cpu"] is not None, "HOST_CAPACITY"
            )
            _live(p, self.veto)

        guard()
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            check(os.path.samestat(os.fstat(fd), root.lstat()), "HOST_LOCATION")
            guard()
            yield p, root, backup, guard
            guard()
        finally:
            os.close(fd)

    def _publish(self, p, root, backup, guard, state, old):
        working = root / NEXT
        limit = p["pages"] * PAGE
        digest = _digest(working, limit)
        _sync(working)
        _stage(backup / NEXT, working)
        _sync(backup / NEXT)
        check(_digest(backup / NEXT, limit) == digest, "HOST_COPY")
        for folder in (root, backup):
            _sync(folder)
        head = dict(
            grant=self.trusted,
            sequence=state["sequence"],
            state=s.dg(state),
            image=digest,
            previous=old,
        )
        draft = backup / "head.next"
        _stage(draft)
        draft.write_bytes(json.dumps(s.sealed(head), sort_keys=True).encode())
        _sync(draft)
        guard()
        # Single commit point. Only exact images named by this receipt can be promoted.
        os.replace(draft, backup / HEAD)
        _sync(backup)
        return self._recover(p, root, backup, guard)

    def _recover(self, p, root, backup, guard):
        _regular(backup / HEAD)
        head = custody.files._file(backup / HEAD)
        check(head["grant"] == self.trusted and s.pin(head["image"]), "HOST_RECEIPT")
        limit = p["pages"] * PAGE
        targets = []
        valid = []
        for folder in (root, backup):
            current = folder / DB
            digest = _digest(current, limit) if os.path.lexists(current) else None
            if digest == head["image"]:
                valid.append(current)
                continue
            staged = folder / NEXT
            if digest is not None:
                check(digest == head["previous"] and os.path.lexists(staged), "HOST_ROLLBACK")
            if os.path.lexists(staged) and _digest(staged, limit) == head["image"]:
                valid.append(staged)
            targets.append(current)
        check(valid, "HOST_LOST")
        with closing(_open(valid[0], p, read=True)) as db:
            check(db.execute("PRAGMA quick_check").fetchall() == [("ok",)], "HOST_INTEGRITY")
            state = proof.Register(db, p["binding"])._replay()
            check(
                s.dg(state) == head["state"] and state["sequence"] == head["sequence"], "HOST_STATE"
            )
        for current in targets:
            guard()
            draft = current.parent / NEXT
            if draft not in valid:
                _stage(draft, next(f for f in valid if f.exists()))
                _sync(draft)
            check(_digest(draft, limit) == head["image"], "HOST_COPY")
            guard()
            os.replace(draft, current)
            valid.append(current)
            _sync(current.parent)
        return state, head["image"]

    def provision(self):
        """Holder only. Requires independently assigned empty locations and confirmed capacity."""
        with self._lock() as (p, root, backup, guard):
            check(not any(root.iterdir()) and not any(backup.iterdir()), "HOST_REUSE")
            check(self.authorize(self.trusted, None, "allocate", None) is True, "HOST_DENIED")
            guard()
            _stage(root / NEXT)
            with closing(_open(root / NEXT, p)) as db:
                register = proof.Register(db, p["binding"])
                register.provision()
                state = register.audit()
            return self._publish(p, root, backup, guard, state, None)[0]

    def serve_one(self, channel):
        p = _policy(self.packet, self.trusted)
        _service(p)
        gate = _require_control(self.veto, self.trusted)
        _peer(channel, p["client_uid"])
        until = _live(p, self.veto) + p["timeout_ns"]
        limit = p["pages"] * PAGE
        until = min(until, gate.end)
        msg = _frame(channel, until, limit)
        result = self.handle(msg)
        _live(p, self.veto)
        _frame(channel, min(until, gate.end, msg["query"]["until_ns"]), limit, result)

    def handle(self, message):
        message = deepcopy(message)
        with self._lock() as (p, root, backup, guard):
            q = message["query"]
            check(
                set(message) == {"query", "grant", "client"}
                and set(q) == {"binding", "nonce", "phase", "change", "expected", "until_ns"}
                and s.pin(q["nonce"])
                and message["grant"] == self.trusted
                and q["binding"] == p["binding"]
                and q["phase"] in ("read", "prepare", "commit")
                and s.stamp(q["until_ns"])
                and time.time_ns() < q["until_ns"] <= time.time_ns() + p["timeout_ns"],
                "HOST_REQUEST",
            )
            gate = _require_control(self.veto, self.trusted)
            gate.restrict(q["until_ns"])
            _verify(p, q, "client", self.trusted, message["client"])

            def still():
                guard()
                check(time.time_ns() < q["until_ns"], "HOST_EXPIRED")

            still()
            check(self.authorize(self.trusted, None, "open", None) is True, "HOST_DENIED")
            still()
            state, image = self._recover(p, root, backup, still)
            change = q["change"]
            if change and change.get("mandate"):
                check(
                    all(change["mandate"][k] == p[k] for k in ("generation", "revision")),
                    "HOST_MANDATE",
                )

            def permitted(before, phase, item):
                return before == state and self.authorize(self.trusted, before, phase, item) is True

            def physical(before, item):
                still()
                response = self.inspect(deepcopy(message), before)
                still()
                _verify(p, q, "reader", self.trusted, response)
                return True

            def response(state):
                still()
                at = time.time_ns()
                signature = gate.signed(self.sign, q, state, at)
                still()
                return dict(state=state, proof=dict(at_ns=at, signature=signature))

            if q["phase"] == "read":
                check(
                    q["expected"] is change is None and permitted(deepcopy(state), "read", None),
                    "HOST_DENIED",
                )
                return response(state)
            work = root / NEXT
            journal = root / (NEXT + "-journal")
            if os.path.lexists(journal):
                _regular(journal)
                still()
                journal.unlink()
            still()
            _stage(work, root / DB)
            check(_digest(work, p["pages"] * PAGE) == image, "HOST_COPY")
            with closing(_open(work, p)) as db:
                result = proof.Register(db, p["binding"]).transact(q, permitted, physical, still)
            check(not os.path.lexists(journal), "HOST_JOURNAL")
            final, _ = self._publish(p, root, backup, still, result, image)
            check(final == result, "HOST_CHANGED")
            still()
            return response(final)
