"""One-shot Mac archive custody. No listener, credential import, grant or startup path."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
import time
from typing import Callable

from nacl.public import PrivateKey, PublicKey, SealedBox
from nacl.secret import SecretBox

from scripts.ops import offline_schedule_cycle_archive_v1 as cold
from scripts.ops import offline_schedule_service_control_v1 as control

s, check, mac = cold.s, cold.check, control.host
VERSION = "s4.schedule.archive-escrow.v1"
LIMIT = 16 * 1024**2


def _fingerprint(key):
    return hashlib.sha256(key).hexdigest()


def _root():
    check(os.getuid() == os.geteuid() == 0, "ESCROW_ACCOUNT")
    base = mac.SYSTEM / "archive-keys-v1"
    for path, mode in ((mac.SYSTEM, 0o711), (base, 0o700)):
        info = path.lstat()
        check(
            path.resolve(strict=True) == path
            and stat.S_ISDIR(info.st_mode)
            and info.st_uid == info.st_gid == 0
            and stat.S_IMODE(info.st_mode) == mode
            and info.st_dev == mac.SYSTEM.stat().st_dev,
            "ESCROW_DIRECTORY",
        )
    return base


def _private(path):
    info = path.lstat()
    check(stat.S_ISREG(info.st_mode), "ESCROW_PRIVATE")
    with os.fdopen(os.open(path, cold._FLAGS | os.O_NONBLOCK), "rb") as stream:
        check(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.getuid()
            and info.st_nlink == 1
            and info.st_dev == path.parent.stat().st_dev
            and stat.S_IMODE(info.st_mode) == 0o400
            and 0 < info.st_size <= LIMIT
            and os.path.samestat(info, os.fstat(stream.fileno())),
            "ESCROW_PRIVATE",
        )
        data = stream.read(LIMIT + 1)
        check(
            len(data) == info.st_size
            and cold.bundle._version(info) == cold.bundle._version(path.lstat()),
            "ESCROW_SWAP",
        )
        return data


def _publish(folder, fd, path, data, guard):
    check(0 < len(data) <= LIMIT, "ESCROW_SIZE")
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
        try:
            os.fchmod(tmp.fileno(), 0o400)
            tmp.write(data)
            tmp.flush()
            cold.bundle.sync(tmp.fileno())
            guard()
            cold._rename(tmp.name, path)
            cold.bundle.sync(fd)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    check(_private(path) == data, "ESCROW_READBACK")


def _issued(assignment):
    return control._binding(assignment, *control.inspect_rules(control._files()))


def _owner(uid):
    s.bridge.attribution._offline()
    check(s.stamp(uid) and uid > 0, "ESCROW_UID")
    control._clear(control.pauses(uid))


def _identity(binding):
    return {k: binding[k] for k in ("cycle", "grant", "client_uid")}


def _material(path, scope):
    data = _private(path)
    check(len(data) == 96 and data[:32] == bytes.fromhex(s.dg(scope)), "ESCROW_MATERIAL")
    return data[32:64], data[64:]


def provision(*, assignment, current, reopen=False):
    """Separate root-only provisioner. Never called by the request handler."""
    binding = _issued(assignment)
    _owner(binding["client_uid"])
    scope = _identity(binding)
    purpose = dict(schema=VERSION, purpose="inspect" if reopen else "provision", assignment=binding)
    head = control._head(current(), purpose)

    def guard():
        _owner(scope["client_uid"])
        check(
            binding == _issued(assignment) and head == control._head(current(), purpose),
            "ESCROW_CHANGED",
        )

    base = _root()
    with cold._locked(base) as fd:
        guard()
        path = base / (scope["cycle"] + ".keys")
        if not reopen:
            check(
                not any(
                    os.path.lexists(path.with_suffix(k)) for k in (".keys", ".order", ".receipt")
                ),
                "ESCROW_EXISTS",
            )
            _publish(base, fd, path, bytes.fromhex(s.dg(scope)) + secrets.token_bytes(64), guard)
        key, seal = _material(path, scope)
        guard()
        return s.sealed(
            dict(
                schema=VERSION,
                authority="NONE",
                **scope,
                key_id=_fingerprint(key),
                seal_id=_fingerprint(seal),
            )
        )


@dataclass(frozen=True)
class Order:
    """The owner and client are supplied their orders independently. No paths from the wire."""

    cycle: str
    grant: str
    client_uid: int
    key_id: str
    seal_id: str
    ticket: str
    programme: str
    terminal: str
    known_ns: int
    until_ns: int
    catalogue: tuple
    receipt: str | None = None
    destination: tuple | None = None

    @classmethod
    def from_terminal(
        cls, *, provisioned, provision_pin, terminal, terminal_pin, assignment, still_ns, catalogue
    ):
        """Freeze the independently observed quiescence time, never the retry time."""
        meta = s.read(provisioned, provision_pin)
        end = s.read(terminal, terminal_pin)
        active = _issued(assignment)
        limits = control.admission.bound(assignment.read()[1])["limits"]
        check(
            meta["schema"] == VERSION
            and meta["authority"] == end["authority"] == "NONE"
            and _identity(meta) == _identity(active)
            and end["status"] == "DONE"
            and end["quiescent"] is True
            and s.stamp(still_ns),
            "ESCROW_TERMINAL",
        )
        order = cls(
            **_identity(meta),
            key_id=meta["key_id"],
            seal_id=meta["seal_id"],
            ticket=end["ticket"],
            programme=end["programme"],
            terminal=terminal_pin,
            known_ns=still_ns,
            until_ns=min(active["calendar_end_ns"], still_ns + limits["archive_reserve_ns"]),
            catalogue=tuple(cold.storage._identity(str(catalogue))),
        )
        order.issued(assignment)
        return order

    def binding(self):
        check(
            all(
                s.pin(x)
                for x in (
                    self.cycle,
                    self.grant,
                    self.key_id,
                    self.seal_id,
                    self.ticket,
                    self.programme,
                    self.terminal,
                )
            )
            and self.key_id != self.seal_id
            and s.stamp(self.client_uid)
            and self.client_uid > 0
            and s.stamp(self.known_ns)
            and s.stamp(self.until_ns)
            and self.known_ns <= time.time_ns() < self.until_ns
            and (
                (self.receipt is self.destination is None)
                or (s.pin(self.receipt) and self.destination is not None)
            ),
            "ESCROW_ORDER",
        )
        return dict(schema=VERSION, authority="NONE", **asdict(self))

    def issued(self, assignment):
        data = _issued(assignment)
        limits = control.admission.bound(assignment.read()[1])["limits"]
        check(
            _identity(data) == _identity(self.binding())
            and data["known_ns"] <= self.known_ns < self.until_ns <= data["calendar_end_ns"]
            and self.until_ns - self.known_ns <= limits["archive_reserve_ns"],
            "ESCROW_WINDOW",
        )

    def verify(self, packet):
        value = s.read(packet, packet["sha256"] if self.receipt is None else self.receipt)
        proof = value["proof"]
        check(
            set(packet) == {"body", "sha256"}
            and set(value) == {"schema", "cycle", "authority", "proof", "inventory"}
            and value["schema"] == cold.VERSION
            and value["cycle"] == self.cycle
            and value["authority"] == "NONE"
            and proof == cold._proof(**proof)
            and proof["ticket"]["sha256"] == self.ticket
            and proof["ticket"]["body"]["profile"]["cycle"] == self.cycle
            and proof["terminal"]["sha256"] == self.terminal
            and proof["terminal"]["body"]["programme"] == self.programme,
            "ESCROW_PROOF",
        )
        return packet["sha256"]


def _work(order, request, guard):
    phase = request["phase"]
    check(
        phase in (("open", "confirm") if order.receipt is None else ("recover",))
        and (request["packet"] is None) == (phase != "confirm"),
        "ESCROW_PURPOSE",
    )
    base = _root()
    with cold._locked(base) as fd:
        guard()
        path = base / (order.cycle + ".keys")
        key, seal = _material(path, _identity(order.binding()))
        check(
            _fingerprint(key) == order.key_id and _fingerprint(seal) == order.seal_id, "ESCROW_KEY"
        )
        proof = path.with_suffix(".receipt")
        # A retry cannot slide the deadline by replacing the original work order.
        frozen = path.with_suffix(".order")
        box = SecretBox(seal)
        if phase == "open" and not os.path.lexists(frozen):
            check(not os.path.lexists(proof), "ESCROW_ORDER_LOST")
            _publish(
                base, fd, frozen, bytes(box.encrypt(cold.bundle.encode(order.binding()))), guard
            )
        previous = json.loads(box.decrypt(_private(frozen)))
        if phase == "recover":
            check(
                all(
                    previous[k] == v
                    for k, v in order.binding().items()
                    if k not in ("known_ns", "until_ns", "receipt", "destination", "catalogue")
                ),
                "ESCROW_ORIGIN",
            )
        else:
            check(s.dg(previous) == s.dg(order.binding()), "ESCROW_ORDER_CHANGED")
        if phase == "confirm":
            packet = request["packet"]
            pin = order.verify(packet)
            if not os.path.lexists(proof):
                _publish(base, fd, proof, bytes(box.encrypt(cold.bundle.encode(packet))), guard)
            held = json.loads(box.decrypt(_private(proof)))
            check(order.verify(held) == pin and held == packet, "ESCROW_CONFLICT")
            result = dict(pin=pin)
        else:
            held = None
            if phase == "recover" or os.path.lexists(proof):
                held = json.loads(box.decrypt(_private(proof)))
                order.verify(held)
            result = dict(key=key.hex(), packet=held)
        guard()
        check(_material(path, _identity(order.binding())) == (key, seal), "ESCROW_CHANGED")
        return result


def serve_one(channel, *, order, current, assignment=None):
    """Root peer. current supplies a fresh independently authorized, revocable head."""
    binding = order.binding()
    _owner(order.client_uid)
    control._peer(channel, order.client_uid)
    if order.receipt is None:
        order.issued(assignment)
    head = control._head(current(), binding)
    wall, tick = time.time_ns(), time.monotonic_ns()
    end = min(wall + control.SECOND, order.until_ns)
    q = mac._frame(channel, end, LIMIT)
    check(
        set(q) == {"phase", "order", "nonce", "recipient", "packet", "until_ns"}
        and q["order"] == s.dg(binding)
        and s.pin(q["nonce"])
        and s.pin(q["recipient"])
        and s.stamp(q["until_ns"])
        and q["until_ns"] <= order.until_ns,
        "ESCROW_REQUEST",
    )
    end = min(end, q["until_ns"])

    def guard():
        _owner(order.client_uid)
        if order.receipt is None:
            order.issued(assignment)
        check(control._head(current(), binding) == head, "ESCROW_CHANGED")
        control._clock(wall, tick, end)

    guard()
    reply = dict(request=s.dg(q), authority="NONE", result=_work(order, q, guard))
    encrypted = SealedBox(PublicKey(bytes.fromhex(q["recipient"]))).encrypt(
        cold.bundle.encode(reply)
    )
    guard()
    mac._frame(channel, end, 2 * LIMIT + 2048, dict(payload=encrypted.hex()))


@dataclass(frozen=True)
class Connection:
    """Archive worker with pre-connected one-use channels. The learner gets no key handle."""

    order: Order
    trusted: str
    connect: Callable
    assignment: object = None

    def _check(self):
        order = self.order
        check(
            s.dg(order.binding()) == self.trusted and os.getuid() == order.client_uid,
            "ESCROW_CLIENT",
        )
        for identity in (order.catalogue, order.destination):
            if identity is not None:
                check(tuple(cold.storage._identity(identity[0])) == identity, "ESCROW_LOCATION")

    def _ask(self, phase, guard, packet=None):
        guard()
        self._check()
        pair = PrivateKey.generate()
        start, tick = time.time_ns(), time.monotonic_ns()
        end = min(start + control.SECOND, self.order.until_ns)
        q = dict(
            phase=phase,
            order=self.trusted,
            nonce=secrets.token_hex(32),
            recipient=pair.public_key.encode().hex(),
            packet=packet,
            until_ns=end,
        )
        with self.connect() as channel:
            control._peer(channel, 0)
            control._clock(start, tick, end)
            mac._frame(channel, end, LIMIT, q)
            result = mac._frame(channel, end, 2 * LIMIT + 2048)
        row = json.loads(SealedBox(pair).decrypt(bytes.fromhex(result["payload"])))
        check(row["request"] == s.dg(q) and row["authority"] == "NONE", "ESCROW_REPLY")
        self._check()
        guard()
        control._clock(start, tick, end)
        return row["result"]

    def handle(self, operations):
        from scripts.ops import offline_schedule_continuity_v1 as duty
        from scripts.ops import offline_schedule_programme_custody_v1 as custody

        order = self.order
        start, tick = time.time_ns(), time.monotonic_ns()

        def stop():
            control._clock(start, tick, order.until_ns)
            return operations._stop()

        def guard():
            cold._guard(stop)

        guard()
        self._check()
        catalogue = Path(order.catalogue[0])

        def get_key(reply):
            key = bytes.fromhex(reply["key"])
            check(len(key) == 32 and _fingerprint(key) == order.key_id, "ESCROW_KEY")
            return key

        if order.receipt is not None:
            result = self._ask("recover", guard)
            packet = result["packet"]
            order.verify(packet)
            key = get_key(result)
            archive = cold.CycleArchive(catalogue, lambda _: key, stop, order.until_ns)
            status = archive.reconcile(
                order.cycle,
                trusted=order.receipt,
                destination=Path(order.destination[0]),
                detached=packet,
            )
            guard()
            self._check()
            return status

        order.issued(self.assignment)
        owner, grant = operations.custody.open(operations.directory, stop)
        check(
            type(owner) is custody.Archive
            and owner.cycle == order.cycle
            and s.dg(grant) == order.grant
            and owner.lookup("commission/programme") == order.programme,
            "ESCROW_PROGRAMME",
        )
        plan = s.read(owner._load("commission/registered"), order.programme)
        ticket = plan["days"][0]["proposal"]["body"]["study"]["storage"]
        body = s.read(ticket, order.ticket)
        check(
            body["profile"]["cycle"] == order.cycle
            and plan["revision"] == grant["revision"]
            and body["profile"]["custody"]["primary"] == str(owner.root)
            and body["profile"]["custody"]["witness"] == str(owner.witness),
            "ESCROW_SCOPE",
        )
        terminal = s.read(owner.original(order.terminal), order.terminal)
        check(
            terminal["ticket"] == order.ticket
            and terminal["programme"] == order.programme
            and terminal["status"] == "DONE"
            and terminal["quiescent"] is True
            and terminal["authority"] == "NONE",
            "ESCROW_TERMINAL",
        )
        host = duty.Programme(
            Path(plan["office"][0]),
            Path(plan["vault"][0]),
            order.programme,
            stop,
            custody.Journal(owner, order.programme),
        )

        def key_for(cycle):
            check(cycle == order.cycle, "ESCROW_CYCLE")
            return get_key(self._ask("open", guard))

        def confirm(packet):
            pin = order.verify(packet)
            reply = self._ask("confirm", guard, packet)
            check(reply == dict(pin=pin), "ESCROW_CONFIRM")
            order.issued(self.assignment)
            return pin

        archive = cold.CycleArchive(catalogue, key_for, stop, order.until_ns, confirm=confirm)
        address = cold.storage.VERSION + "/" + order.cycle + "/terminal"
        packet = owner.attest(address, order.terminal, archive=archive, programme=host)
        guard()
        self._check()
        return s.sealed(
            dict(
                status="ARCHIVED_OFFLINE",
                authority="NONE",
                cycle=order.cycle,
                receipt=order.verify(packet),
                terminal=order.terminal,
            )
        )
