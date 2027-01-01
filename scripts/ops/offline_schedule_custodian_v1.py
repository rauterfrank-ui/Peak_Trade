"""One-off Mac custody and cold re-entry. No listener, self-grant, schedule or market calls."""

from dataclasses import dataclass, replace
import os
from pathlib import Path
import pwd
import secrets
import socket
import stat
from typing import Callable

from scripts.ops import offline_schedule_operations_v1 as operations
from scripts.ops import offline_schedule_service_control_v1 as control
from scripts.ops import offline_schedule_progress_host_v1 as mac

s, check, trace = mac.s, mac.check, mac.proof.trace
VERSION = "s4.schedule.custodian.v1"


def paused():
    """Never use a caller-supplied HOME. Missing/unreadable state is not permission."""
    state = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local/state/peak_trade"
    for name in ("scheduled-learning-v1", "scheduled-test-slots-v1"):
        base = state / name
        info = base.lstat()
        check(
            base.resolve() == base and stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid(),
            "CUSTODIAN_PAUSE_PATH",
        )
        try:
            (base / "PAUSE").lstat()
        except FileNotFoundError:
            check(os.path.samestat(info, base.lstat()), "CUSTODIAN_PAUSE_PATH")
        else:
            return True
    return False


def _system(cycle):
    check(s.pin(cycle), "CUSTODIAN_CYCLE")
    return mac.SYSTEM / "custody-v1" / cycle


def service_locations(cycle, *, service_uid):
    """Report already staged directories under the separate service identity."""
    root = _system(cycle)
    paths = {k: mac.storage._identity(str(root / k)) for k in ("primary", "recovery", "issuance")}
    check(s.stamp(service_uid), "CUSTODIAN_ACCOUNT")
    mac._service(dict(paths, service_uid=service_uid))
    return paths


def private_locations(parent, *, trusted, cycle, public, veto):
    """Holder-only empty pair. External assignment precedes this call. No replacement."""
    operations.duty.h.attribution._offline()
    check(veto() is False and not paused(), "CUSTODIAN_VETO")
    check(
        s.pin(cycle)
        and s.pin(public)
        and trace.crypto_core_ed25519_is_valid_point(bytes.fromhex(public)),
        "CUSTODIAN_CYCLE",
    )
    check(mac.storage._identity(str(parent)) == trusted, "CUSTODIAN_PARENT")
    root = parent / cycle
    mac.storage.signals._layout(root)
    root.mkdir(mode=0o700)
    for folder in (root / "orders", root / "witness"):
        check(
            veto() is False and not paused() and mac.storage._identity(str(parent)) == trusted,
            "CUSTODIAN_PARENT",
        )
        folder.mkdir(mode=0o700)
        mac._sync(folder)
    mac._sync(root)
    mac._sync(parent)
    return s.sealed(mac.custody._identity(root / "orders", root / "witness", cycle, public))


def proposal(origin, *, origin_pin, locations, policy, registrar):
    """No defaults for accounts, keys, programme revision, capacity or expiry."""
    row = s.read(origin, origin_pin)
    check(
        set(locations) == {"primary", "recovery", "issuance"}
        and not ({"schema", "binding", "authority", "primary", "recovery"} & policy.keys()),
        "CUSTODIAN_FIELDS",
    )
    grant = s.sealed(
        dict(
            policy,
            schema=mac.VERSION,
            authority="NONE",
            binding=mac.proof.scope(row["cycle"], origin_pin, row["progress"]),
            primary=locations["primary"],
            recovery=locations["recovery"],
        )
    )
    packet = s.sealed(
        dict(
            schema=VERSION,
            origin=origin,
            grant=grant,
            registrar=registrar,
            issuance=locations["issuance"],
            authority="NONE",
        )
    )
    _read(packet, packet["sha256"])
    return packet


def _read(packet, trusted):
    check(s.pin(trusted), "CUSTODIAN_TRUST")
    data = s.read(packet, trusted)
    check(
        set(data) == {"schema", "authority", "registrar", "origin", "grant", "issuance"}
        and data["schema"] == VERSION
        and data["authority"] == "NONE",
        "CUSTODIAN_SCOPE",
    )
    grant = data["grant"]
    g = mac._policy(grant, grant["sha256"])
    origin = data["origin"]
    o = s.read(origin, origin["sha256"])
    public = data["registrar"]
    check(
        set(o) == {"schema", "progress", "cycle", "authority", "root", "witness"}
        and o["schema"] == mac.custody.VERSION
        and o["authority"] == "NONE"
        and g["binding"] == mac.proof.scope(o["cycle"], origin["sha256"], o["progress"])
        and s.pin(public)
        and trace.crypto_core_ed25519_is_valid_point(bytes.fromhex(public))
        and public not in (o["progress"], g["client"], g["reader"]),
        "CUSTODIAN_BINDING",
    )
    root, witness = Path(o["root"][0]), Path(o["witness"][0])
    check(
        root.is_absolute()
        and root.parent.name == o["cycle"]
        and root.name == "orders"
        and witness == root.with_name("witness")
        and all(s.stamp(x) for k in ("root", "witness") for x in o[k][1:]),
        "CUSTODIAN_PAIR",
    )
    for name in ("primary", "recovery", "issuance"):
        path, dev, inode = (data if name == "issuance" else g)[name]
        check(
            path == str(_system(o["cycle"]) / name)
            and dev == g["budget"][1]
            and s.stamp(dev)
            and s.stamp(inode),
            "CUSTODIAN_LAYOUT",
        )
    return data, g, o


@dataclass(frozen=True)
class Assignment:
    """The pinned holder grant is separate from fresh, independently signed decisions."""

    packet: dict
    trusted: str
    veto: Callable
    decide: Callable

    def read(self):
        data, g, o = _read(self.packet, self.trusted)
        mac._live(g, self.veto)
        return data, g, o

    def permit(self, phase, *, state=None, change=None, until=None):
        data, g, _ = self.read()
        before = mac._live(g, self.veto)
        deadline = min(g["until_ns"], before + g["timeout_ns"])
        if until is not None:
            deadline = min(deadline, until)
        check(before < deadline, "CUSTODIAN_EXPIRED")
        tick = mac.time.monotonic_ns()
        question = dict(
            schema=VERSION,
            assignment=self.trusted,
            phase=phase,
            state=None if state is None else s.dg(state),
            change=None if change is None else s.dg(change),
            nonce=secrets.token_hex(32),
            until_ns=deadline,
        )
        proof = self.decide(dict(question))
        now = mac._live(g, self.veto)
        check(proof is not None and before <= now < deadline, "CUSTODIAN_DENIED")
        trace._verify(
            data["registrar"], question, VERSION, "registrar", "allow", proof, before, now
        )
        check(
            now <= mac._live(g, self.veto) < deadline
            and 0 <= mac.time.monotonic_ns() - tick < deadline - before,
            "CUSTODIAN_EXPIRED",
        )
        return True


def decision(question, *, assignment, authorize, sign, veto):
    """Registrar side. The independent policy must check its own grant and current head."""
    question = dict(question)
    check(
        set(question) == {"schema", "assignment", "phase", "state", "change", "nonce", "until_ns"}
        and question["schema"] == VERSION
        and question["assignment"] == assignment
        and s.pin(assignment)
        and s.pin(question["nonce"])
        and s.stamp(question["until_ns"])
        and question["phase"]
        in ("reserve", "allocate", "open", "read", "prepare", "commit", "origin")
        and all(question[k] is None or s.pin(question[k]) for k in ("state", "change")),
        "CUSTODIAN_QUESTION",
    )
    phase = question["phase"]
    check(
        (question["state"] is not None) == (phase in ("read", "prepare", "commit", "origin"))
        and (question["change"] is not None) == (phase in ("prepare", "commit", "origin")),
        "CUSTODIAN_PHASE",
    )

    def guard():
        now = mac.time.time_ns()
        check(veto() is False and now < question["until_ns"], "CUSTODIAN_VETO")
        return now

    guard()
    if authorize(dict(question)) is not True:
        return None
    at = guard()
    tick = mac.time.monotonic_ns()
    signature = sign(trace.message(question, VERSION, "registrar", "allow", at))
    control._clock(at, tick, min(question["until_ns"], at + control.SECOND))
    guard()
    return dict(at_ns=at, signature=signature)


@dataclass(frozen=True)
class _Local:
    assignment: Assignment

    def _stop(self):
        return self.assignment.veto() is not False or paused()

    def _local(self):
        operations.duty.h.attribution._offline()
        data, g, o = self.assignment.read()
        check(
            os.getuid() == os.geteuid() == g["client_uid"] and not self._stop(), "CUSTODIAN_CLIENT"
        )
        root, witness = Path(o["root"][0]), Path(o["witness"][0])
        for path in (root, witness):
            mac.custody.files._separate(Path(g["budget"][0]), path)
        check(
            mac.custody._identity(root, witness, o["cycle"], o["progress"]) == o, "CUSTODIAN_ORIGIN"
        )
        return data, g, o


@dataclass(frozen=True)
class Reader(_Local):
    """Archive owner's physical reader. No client, registrar or register signing function."""

    sign: Callable

    def inspect(self, message, state):
        data, g, o = self._local()
        grant = data["grant"]
        mac._access(g, grant["sha256"], self._stop)
        return mac.readback(
            grant,
            trusted=grant["sha256"],
            root=Path(o["root"][0]),
            witness=Path(o["witness"][0]),
            sign=self.sign,
            veto=self._stop,
            message=message,
            state=state,
        )

    def budget_receipt(self, question):
        """Independent physical reader signs an existing allocation, never the estimate."""
        data, g, _ = self._local()
        grant = data["grant"]
        _budget_question(question, self.assignment.trusted, g)
        mac._access(g, grant["sha256"], self._stop)
        claim = mac.reservation(grant, grant["sha256"])
        at = mac._live(g, self._stop)
        tick = mac.time.monotonic_ns()
        proof = self.sign(trace.message(question, VERSION, "budget", claim, at))
        control._clock(at, tick, min(question["until_ns"], at + control.SECOND))
        check(mac._live(g, self._stop) < question["until_ns"], "CUSTODIAN_EXPIRED")
        return dict(at_ns=at, signature=proof)


@dataclass(frozen=True)
class Client(_Local):
    sign: Callable | mac.ClientApproval
    connect: Callable

    def reserve(self, *, create=False):
        data, g, _ = self._local()
        check(type(create) is bool, "CUSTODIAN_MODE")
        if create:
            self.assignment.permit("reserve")
        grant = data["grant"]
        return mac.reserve(grant, trusted=grant["sha256"], veto=self._stop, create=create)

    def _exchange(self, message):
        data, g, _ = self.assignment.read()
        check(
            os.getuid() == os.geteuid() == g["client_uid"] and not self._stop(), "CUSTODIAN_CLIENT"
        )
        grant = data["grant"]
        with self.connect() as channel:
            mac._live(g, self._stop)
            result = mac.exchange(channel, grant, trusted=grant["sha256"], message=message)
        mac._live(g, self._stop)
        return result

    def open(self, *, initialize=False):
        """Return the existing Operations dependency only after independent, physical readback."""
        data, g, o = self._local()
        grant = data["grant"]
        client = mac.client(
            grant, trusted=grant["sha256"], sign=self.sign, exchange=self._exchange, veto=self._stop
        )
        check(type(initialize) is bool, "CUSTODIAN_MODE")
        if initialize:
            state = client.request(o["cycle"], data["origin"]["sha256"])
            initial = mac.proof.initial(g["binding"])
            intent = mac.proof.intent("origin", "origin", data["origin"]["sha256"])
            check(
                state in (initial, mac.proof.advance(initial, "prepare", intent)), "CUSTODIAN_REUSE"
            )
            self.assignment.permit("origin", state=state, change=intent)
            mac.custody.Archive.initialize(
                Path(o["root"][0]),
                Path(o["witness"][0]),
                o["cycle"],
                guard=lambda: mac._live(g, self._stop),
                progress=client,
            )
        origin = data["origin"]
        operations.evidence.custody(
            trusted=origin["sha256"], origin=origin, veto=self._stop, progress=client
        )
        return operations.Custody(
            origin, origin["sha256"], grant, grant["sha256"], self.sign, self._exchange
        )


def _budget_question(question, trusted, g):
    check(
        set(question) == {"assignment", "nonce", "until_ns"}
        and question["assignment"] == trusted
        and s.pin(question["nonce"])
        and s.stamp(question["until_ns"])
        and mac.time.time_ns() < question["until_ns"] <= g["until_ns"],
        "CUSTODIAN_BUDGET",
    )


@dataclass(frozen=True)
class Custodian:
    """Service boundary. Allocation is never an operation on a client channel."""

    assignment: Assignment
    sign: socket.socket
    inspect: Callable
    observer: socket.socket | None = None

    def _issued(self, data):
        marker = Path(data["issuance"][0]) / "issuance"
        info = mac._regular(marker)
        check(
            info.st_size == 64
            and marker.read_bytes() == self.assignment.trusted.encode("ascii")
            and os.path.samestat(info, mac._regular(marker)),
            "CUSTODIAN_ISSUANCE",
        )

    def _host(self, *, allocate=False):
        data, g, o = self.assignment.read()
        grant = data["grant"]

        def guard():
            locations = service_locations(o["cycle"], service_uid=g["service_uid"])
            check(
                locations
                == dict(primary=g["primary"], recovery=g["recovery"], issuance=data["issuance"]),
                "CUSTODIAN_SERVICE",
            )
            if not allocate:
                self._issued(data)
            return self.assignment.veto() is not False

        gate = control.Guard(self.assignment, self.observer, guard)
        gate.signer(self.sign)

        def permit(pin, state, phase, item):
            check(pin == grant["sha256"] and (phase == "allocate") == allocate, "CUSTODIAN_PHASE")
            gate()
            decision = self.assignment.permit(phase, state=state, change=item, until=gate.end)
            gate()
            return decision

        return mac.Host(grant, grant["sha256"], gate, permit, self.inspect, self.sign)

    def allocate(self, *, budget_reader):
        host = self._host(allocate=True)
        data, g, _ = self.assignment.read()
        folder = Path(data["issuance"][0])
        check(not any(folder.iterdir()), "CUSTODIAN_ISSUED")
        before = mac._live(g, host.veto)
        deadline = min(host.veto.end, g["until_ns"], before + g["timeout_ns"])
        question = dict(
            assignment=self.assignment.trusted, nonce=secrets.token_hex(32), until_ns=deadline
        )
        proof = budget_reader(dict(question))
        now = mac._live(g, host.veto)
        check(before <= now < deadline, "CUSTODIAN_EXPIRED")
        trace._verify(
            g["reader"],
            question,
            VERSION,
            "budget",
            mac.reservation(host.packet, host.trusted),
            proof,
            before,
            now,
        )

        def once(*args):
            # Under the existing service lock, after approval but before the first image.
            check(
                host.authorize(*args) is True and mac._live(g, host.veto) < deadline,
                "CUSTODIAN_DENIED",
            )
            marker = folder / "issuance"
            fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(self.assignment.trusted.encode("ascii"))
                stream.flush()
            mac._sync(marker)
            mac._sync(folder)
            self._issued(data)
            return True

        return replace(host, authorize=once).provision()

    def serve_one(self, channel):
        self._host().serve_one(channel)
