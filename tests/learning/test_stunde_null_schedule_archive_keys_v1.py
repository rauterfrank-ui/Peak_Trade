"""Private lab: real socket frames, random test keys, no root service or external device."""

from contextlib import contextmanager, nullcontext
from dataclasses import replace
import os
import socket
import threading
import time
from types import SimpleNamespace
import pytest
from nacl.exceptions import CryptoError
from scripts.ops import offline_schedule_archive_keys_v1 as a
from scripts.ops import offline_schedule_operations_v1 as ops
from scripts.ops import offline_schedule_programme_custody_v1 as custody
from scripts.ops import offline_schedule_custodian_v1 as holder
from tests.learning.test_stunde_null_schedule_cycle_archive_v1 import lab as lab

c, s, store, ctl = a.cold, a.s, a.cold.storage, a.control


def approval(binding):
    return dict(
        binding=binding,
        epoch=1,
        status="CLEARED",
        kill_switch=False,
        revoked=False,
        unresolved=False,
        authority="NONE",
    )


@pytest.fixture
def setup(lab, monkeypatch):
    t = lab
    root = t.folder("separate")
    revision = "a" * 40
    grant = dict(revision=revision)
    entry = dict(
        cycle=t.profile["cycle"],
        client_uid=os.getuid(),
        grant=s.dg(grant),
        known_ns=time.time_ns() - 10**9,
        calendar_end_ns=time.time_ns() + 90 * 10**9,
    )
    state = SimpleNamespace(paused=False, veto=False, invalid=False, faults=[], asks=[], cut=None)
    monkeypatch.setattr(a, "_root", lambda: root)
    monkeypatch.setattr(a, "_issued", lambda _: entry.copy())
    monkeypatch.setattr(
        ctl.admission, "bound", lambda g: dict(limits=dict(archive_reserve_ns=80 * 10**9))
    )
    assignment = SimpleNamespace(read=lambda: (None, grant, None))
    monkeypatch.setattr(ctl, "pauses", lambda uid: dict.fromkeys(ctl.PAUSES, state.paused))
    peer = ctl._peer

    def verify(ch, uid):
        assert uid in (0, os.getuid())
        if a.mac.sys.platform == "darwin":
            peer(ch, os.getuid())

    monkeypatch.setattr(ctl, "_peer", verify)

    def create():
        return a.provision(
            assignment=assignment,
            current=lambda: approval(dict(schema=a.VERSION, purpose="provision", assignment=entry)),
        )

    record = create()
    owner = custody.Archive(
        t.roots["primary"], t.roots["witness"], entry["cycle"], s.dg("origin"), lambda: None, None
    )
    t.plan["revision"] = revision
    plan = s.sealed(t.plan)
    effect = s.sealed(dict(t.effect["body"], programme=plan["sha256"]))
    terminal = s.sealed(dict(t.record, programme=plan["sha256"], next_effect=effect["sha256"]))
    address = store.VERSION + "/" + owner.cycle + "/terminal"
    pins = {"commission/programme": plan["sha256"], "commission/registered": plan["sha256"]}
    objects = {x["sha256"]: x for x in (effect, terminal, plan)}

    def bind(self, key, digest, _):
        assert pins.setdefault(key, digest) == digest

    monkeypatch.setattr(custody.Archive, "_lock", lambda self, write: nullcontext({}))
    monkeypatch.setattr(custody.Archive, "_bind", bind)
    monkeypatch.setattr(custody.Archive, "lookup", lambda self, k: pins.get(k))
    monkeypatch.setattr(custody.Archive, "original", lambda self, k: objects[k])
    service = ops.Operations(lambda: state.veto, SimpleNamespace(open=lambda *args: (owner, grant)))
    key_path = root / (owner.cycle + ".keys")
    proof_path = key_path.with_suffix(".receipt")
    kid = record["body"]
    order = a.Order(
        owner.cycle,
        s.dg(grant),
        os.getuid(),
        kid["key_id"],
        kid["seal_id"],
        t.ticket["sha256"],
        plan["sha256"],
        terminal["sha256"],
        time.time_ns(),
        time.time_ns() + 60 * 10**9,
        tuple(store._identity(str(t.cat))),
    )

    def recovery(pin):
        return replace(order, receipt=pin, destination=tuple(store._identity(str(t.target))))

    def event(o=order, other=None, client=service):
        issue = other or o

        def current():
            return dict(approval(issue.binding()), revoked=state.invalid)

        @contextmanager
        def connect():
            x, y = socket.socketpair()
            state.asks.append(True)

            def server():
                with y:
                    try:
                        a.serve_one(y, order=issue, current=current, assignment=assignment)
                    except Exception as exc:
                        state.faults.append(exc)

            worker = threading.Thread(target=server)
            worker.start()
            try:
                with x:
                    yield x
            finally:
                worker.join(timeout=3)
                assert not worker.is_alive()

        con = a.Connection(o, s.dg(o.binding()), connect, assignment)
        return client.archive_event(con)

    return SimpleNamespace(**locals())


def test_complete_event_and_detached_restart(setup):
    r = setup
    original = r.t.orig.read_bytes()
    reply = r.event()
    pin = reply["body"]["receipt"]
    assert reply["body"]["status"] == "ARCHIVED_OFFLINE" and reply["body"]["authority"] == "NONE"
    assert r.event() == reply and r.pins[r.address] == r.terminal["sha256"]
    assert not r.state.faults and len(r.state.asks) == 4
    local = r.t.cat / (r.owner.cycle + ".json")
    assert pin == c._packet(local)["sha256"]
    for path in (r.proof_path, r.key_path):
        assert path.stat().st_mode & 0o777 == 0o400
    assert b"inventory" not in r.proof_path.read_bytes()
    material = r.key_path.read_bytes()
    for path in (local, r.proof_path, r.t.file):
        data = path.read_bytes()
        for key in (material[32:64], material[64:]):
            assert key not in data and key.hex().encode() not in data
    fresh = ops.Operations(lambda: False)
    o = r.recovery(pin)
    assert r.event(o, client=fresh)["body"]["status"] == "INTACT_OFFLINE"
    r.entry.clear()
    r.objects.clear()
    local.unlink()
    r.t.orig.unlink()
    status = r.event(o, client=fresh)
    assert status == r.event(o, client=fresh)
    assert status["body"]["status"] == "RESTORED_OFFLINE"
    assert (r.t.dest / "effects/evidence").read_bytes() == original and not r.t.orig.exists()
    assert not r.state.faults


@pytest.mark.parametrize(
    "fault",
    [
        "veto",
        "pause",
        "root_pause",
        "revoked",
        "foreign_order",
        "expired",
        "stale_grant",
        "wrong_key",
        "lost",
        "writable",
        "linked",
        "swapped",
        "deadline",
        "terminal",
        "programme",
        "location",
        "no_volume",
    ],
)
def test_failed_closure(setup, monkeypatch, fault):
    r = setup
    o = r.order
    other = None
    if fault == "pause":
        monkeypatch.setattr(holder, "paused", lambda: True)
    if fault == "veto":
        r.state.veto = True
    if fault == "root_pause":
        r.state.paused = True
    if fault == "revoked":
        r.state.invalid = True
    if fault == "foreign_order":
        other = replace(o, ticket=s.dg(2))
    if fault == "expired":
        o = replace(o, until_ns=1)
    if fault == "deadline":
        o = replace(o, until_ns=o.known_ns + 81 * 10**9)
    if fault == "stale_grant":
        r.entry["grant"] = s.dg(1)
    if fault == "wrong_key":
        o = replace(o, key_id=s.dg(3))
    if fault == "lost":
        r.key_path.unlink()
    if fault == "linked":
        os.link(r.key_path, r.root / "extra")
    if fault == "writable":
        r.key_path.chmod(0o600)
    if fault == "swapped":
        p = r.key_path
        p.chmod(0o600)
        p.write_bytes(p.read_bytes()[:32] + os.urandom(64))
        p.chmod(0o400)
    if fault == "terminal":
        o = replace(o, terminal=r.effect["sha256"])
    if fault == "programme":
        o = replace(o, programme=s.dg("other"))
    if fault == "location":
        o = replace(o, catalogue=(str(r.t.cat), 1, 2))
    if fault == "no_volume":
        r.t.disk.rmdir()
    with pytest.raises((OSError, ValueError, KeyError)):
        r.event(o, other)
    assert store.monitor(r.t.ticket) == "OK" and not r.proof_path.exists() and not r.t.file.exists()
    if fault in (
        "pause",
        "veto",
        "deadline",
        "expired",
        "location",
        "stale_grant",
        "terminal",
        "programme",
    ):
        assert not r.state.asks and r.address not in r.pins
    if fault == "lost":
        assert not r.key_path.exists()


@pytest.mark.parametrize("after", [False, True])
def test_ack_interrupted_and_resumed(setup, monkeypatch, after):
    r = setup
    work = a._work

    def fault(order, q, guard):
        if q["phase"] == "confirm":
            if after:
                work(order, q, guard)
            raise OSError("no reply")
        return work(order, q, guard)

    with monkeypatch.context() as m:
        m.setattr(a, "_work", fault)
        with pytest.raises((ValueError, OSError)):
            r.event()
    assert (
        store.monitor(r.t.ticket) == "OK" and r.t.file.exists() and r.proof_path.exists() == after
    )
    old = r.t.file.read_bytes()
    assert r.event()["body"]["status"] == "ARCHIVED_OFFLINE"
    assert old == r.t.file.read_bytes() and r.proof_path.exists()


@pytest.mark.parametrize(
    "fault",
    [
        "wrong_pin",
        "untrusted",
        "lost_key",
        "lost_receipt",
        "tamper",
        "mismatch",
        "no_role",
        "pause",
        "other_phase",
    ],
)
def test_recovery_requires_independent_proof(setup, fault):
    r = setup
    o = r.recovery(r.event()["body"]["receipt"])
    r.t.orig.unlink()
    other = None
    if fault == "wrong_pin":
        o = replace(o, receipt=s.dg("other"))
    if fault == "no_role":
        r.state.invalid = True
    if fault == "pause":
        r.state.paused = True
    if fault == "untrusted":
        o = replace(o, ticket=s.dg(1))
    if fault == "lost_key":
        r.key_path.unlink()
    if fault == "lost_receipt":
        r.proof_path.unlink()
    if fault == "tamper":
        p = r.proof_path
        p.chmod(0o600)
        p.write_bytes(p.read_bytes()[:-1] + bytes([p.read_bytes()[-1] ^ 1]))
        p.chmod(0o400)
    if fault == "mismatch":
        next(r.t.cat.iterdir()).write_text('{"body":{}}')
    if fault == "other_phase":
        other = r.order
    with pytest.raises((OSError, ValueError)):
        r.event(o, other)
    if fault == "tamper":
        assert isinstance(r.state.faults[-1], CryptoError)
    assert not r.t.dest.exists()


def test_no_overwrite_on_second_provision(setup):
    raw = setup.key_path.read_bytes()
    with pytest.raises(ValueError, match="ESCROW_EXISTS"):
        setup.create()
    assert raw == setup.key_path.read_bytes()


def test_dormant_system_precedes_secret_access(monkeypatch):
    monkeypatch.setattr(a, "_root", lambda: pytest.fail("key access"))
    monkeypatch.setattr(
        ctl, "inspect_rules", lambda _: ({}, dict(state="DORMANT", signing=dict(routes={})))
    )
    monkeypatch.setattr(ctl, "_files", lambda: ())
    with pytest.raises(ValueError, match="CONTROL_DORMANT"):
        a.provision(assignment=None, current=None)


def test_key_readback_only_after_interruption(setup):
    r = setup

    def reopen():
        return a.provision(
            assignment=r.assignment,
            current=lambda: approval(dict(schema=a.VERSION, purpose="inspect", assignment=r.entry)),
            reopen=True,
        )

    assert reopen() == r.record
    r.key_path.unlink()
    with pytest.raises(FileNotFoundError):
        reopen()
    assert not r.key_path.exists()


def test_order_from_originals_uses_fixed_time(setup):
    r = setup

    def issue(still):
        return a.Order.from_terminal(
            provisioned=r.record,
            provision_pin=r.record["sha256"],
            terminal=r.terminal,
            terminal_pin=r.terminal["sha256"],
            assignment=r.assignment,
            still_ns=still,
            catalogue=r.t.cat,
        )

    o = issue(r.order.known_ns)
    assert o == issue(o.known_ns) and o.until_ns == o.known_ns + 80 * 10**9
    assert r.event(o)["body"]["status"] == "ARCHIVED_OFFLINE"
    with pytest.raises((ValueError, OSError)):
        r.event(issue(o.known_ns + 1))
    assert "ESCROW_ORDER_CHANGED" in str(r.state.faults[-1])
    with pytest.raises(ValueError):
        issue(time.time_ns() + 10**9)


def test_confirm_does_not_create_key_or_order(setup):
    r = setup
    with pytest.raises(FileNotFoundError):
        a._work(r.order, dict(phase="confirm", packet={}), lambda: None)
    assert not r.proof_path.exists()


def test_held_copy_must_equal_proof(setup):
    r = setup
    r.event()
    local = c._packet(next(r.t.cat.iterdir()))
    local["body"]["inventory"]["tree"] = s.dg("different")
    with pytest.raises(ValueError, match="ESCROW_CONFLICT"):
        a._work(r.order, dict(phase="confirm", packet=s.sealed(local["body"])), lambda: None)


def test_root_private_mode_does_not_accept_world_readable(setup):
    r = setup
    r.key_path.chmod(0o444)
    with pytest.raises(ValueError, match="ESCROW_PRIVATE"):
        a._private(r.key_path)


def test_wrong_actual_peer_stops_before_send(setup, monkeypatch):
    r = setup

    def reject(channel, uid):
        raise ValueError("unapproved peer")

    monkeypatch.setattr(ctl, "_peer", reject)
    with pytest.raises(ValueError, match="unapproved peer"):
        r.event()
    assert not r.t.file.exists() and store.monitor(r.t.ticket) == "OK"


def test_mid_commit_veto_preserves_claim(setup, monkeypatch):
    r = setup
    before = a._publish

    def pause(folder, fd, path, data, guard):
        if path == r.proof_path:
            r.state.paused = True
        return before(folder, fd, path, data, guard)

    monkeypatch.setattr(a, "_publish", pause)
    with pytest.raises((ValueError, OSError)):
        r.event()
    assert r.t.file.exists() and not r.proof_path.exists()
    assert store.monitor(r.t.ticket) == "OK"
    assert not list(r.root.glob("tmp*"))
