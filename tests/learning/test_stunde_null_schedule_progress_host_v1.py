"""Temporary stores, artificial role keys and isolated pressure only. No real service."""

from dataclasses import replace
from pathlib import Path
import os
import time
from types import SimpleNamespace
import pytest
from nacl.signing import SigningKey

from scripts.ops import offline_schedule_progress_host_v1 as h
from tests.learning import test_stunde_null_schedule_commission_v1 as fixture
from tests.learning.test_stunde_null_schedule_storage_v1 import (
    cycle as cycle,
    lab as lab,
    pressure as pressure,
    n1_path_reservation as n1_path_reservation,
)

s, space = h.s, h.storage
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def setup(parent, budget, cycle_id, *, keys=None):
    t = SimpleNamespace(veto=False, allowed=True, signed=0)
    t.a, t.b, t.root, t.safe = [parent / name for name in ("a", "b", "main", "safe")]
    for path in (t.a, t.b, t.root, t.safe):
        path.mkdir(mode=0o700)
    t.budget = budget
    t.keys = keys or [SigningKey.generate() for _ in range(3)]
    public, client, reader = [bytes(k.verify_key).hex() for k in t.keys]
    origin = s.dg(h.custody._identity(t.a, t.b, cycle_id, public))
    now = time.time_ns()
    t.p = dict(
        schema=h.VERSION,
        binding=h.proof.scope(cycle_id, origin, public),
        client=client,
        reader=reader,
        service_uid=os.getuid() + 1,
        client_uid=os.getuid(),
        authority="NONE",
        revision="b" * 40,
        generation=1,
        budget=space._identity(str(budget)),
        primary=space._identity(str(t.root)),
        recovery=space._identity(str(t.safe)),
        pages=128,
        journal_bytes=2**20,
        scratch_bytes=2**16,
        known_ns=now,
        until_ns=now + 3600 * 10**9,
        timeout_ns=10**10,
    )
    return connect(t)


def connect(t):
    t.packet = s.sealed(t.p)
    t.trusted = t.packet["sha256"]
    t.reserve = lambda create=False: h.reserve(
        t.packet, trusted=t.trusted, veto=lambda: t.veto, create=create
    )

    def sign(raw):
        t.signed += 1
        return t.keys[0].sign(raw).signature.hex()

    def physical(message, state):
        return h.readback(
            t.packet,
            trusted=t.trusted,
            root=t.a,
            witness=t.b,
            sign=lambda raw: t.keys[2].sign(raw).signature.hex(),
            veto=lambda: t.veto,
            message=message,
            state=state,
        )

    t.host = h.Host(t.packet, t.trusted, lambda: t.veto, lambda *args: t.allowed, physical, sign)
    t.client = h.client(
        t.packet,
        trusted=t.trusted,
        sign=lambda raw: t.keys[1].sign(raw).signature.hex(),
        exchange=lambda msg: t.host.handle(msg),
        veto=lambda: t.veto,
    )
    t.start = lambda: h.custody.Archive.initialize(
        t.a, t.b, t.p["binding"]["cycle"], guard=lambda: None, progress=t.client
    )
    return t


@pytest.fixture
def local(tmp_path, pressure):
    folder = tmp_path.resolve()
    budget = folder / "budget"
    budget.mkdir(mode=0o700)
    t = setup(folder, budget, s.dg(1))
    t.pressure = pressure
    return t


def register_only(monkeypatch):
    # This suite isolates the SQLite host. Account, policy and observer are tested in the
    # custodian suite with the real gate. No production transport is connected.
    class Boundary:
        end = 2**63 - 1

        def signer(self, channel):
            pass

        def restrict(self, until):
            pass

        def signed(self, sign, query, state, at):
            return sign(h.proof.trace.message(query, h.proof.VERSION, "progress", state, at))

    monkeypatch.setattr(h, "_service", lambda p: None)
    monkeypatch.setattr(h, "_require_control", lambda *args: Boundary())


@pytest.fixture
def allocated(local, monkeypatch):
    t = local
    register_only(monkeypatch)
    t.claim = t.reserve(True)
    t.host.provision()
    t.archive = t.start()
    return t


def test_separate_account_required(local):
    t = local
    with pytest.raises(ValueError, match="HOST_SERVICE_ACCOUNT"):
        t.host.provision()
    assert not list(t.root.iterdir()) and not list(t.safe.iterdir())
    t.p["service_uid"] = os.getuid()
    with pytest.raises(ValueError, match="HOST_SCOPE"):
        connect(t)


def test_preview_is_not_a_reservation(local):
    t = local
    assert t.reserve()["bytes"] == 4 * 128 * 4096 + 2**20 + 2**16
    assert not list(t.budget.iterdir())
    with pytest.raises((ValueError, RuntimeError), match="RESERVATION_LOST"):
        t.start()


def test_same_volume_sum_and_missing_reserve(cycle, tmp_path):
    c = cycle
    parent = tmp_path.resolve() / "holder"
    parent.mkdir(mode=0o700)
    t = setup(parent, c.budget, c.profile["cycle"])
    claim = t.reserve(True)
    t.reserve(True)
    before = c.ticket["body"]["volumes"]
    c.profile["custody"] = dict(
        primary=str(t.a), witness=str(t.b), primary_bytes=12345, witness_bytes=54321, progress=claim
    )
    ticket = c.plan()["body"]["storage"]
    space._access(ticket, create=True)
    view = space.snapshot(ticket)
    dev = str(t.budget.stat().st_dev)
    expected = before[dev] + 12345 + 54321 + 4 * 2**20
    assert ticket["body"]["volumes"] == {dev: expected}
    assert view["volumes"][dev]["planned_bytes"] == expected + claim["bytes"]
    (t.budget / "allocations.json").unlink()
    (t.budget / "reservations-v1").rename(t.budget / "absent")
    with pytest.raises((ValueError, RuntimeError), match="RESERVATION_LOST"):
        space.monitor(ticket)
    assert not (t.budget / "reservations-v1").exists()


@pytest.mark.parametrize(
    "bad", ["device", "alias", "pages", "journal_bytes", "scratch_bytes", "timeout_ns", "expiry"]
)
def test_grant_rejected(local, bad):
    t = local
    if bad == "device":
        t.p["primary"][1] += 1
    elif bad == "alias":
        t.p["reader"] = t.p["client"]
    elif bad == "expiry":
        t.p["until_ns"] = t.p["known_ns"] + 1
    else:
        t.p[bad] = 1 if bad != "timeout_ns" else True
    with pytest.raises(ValueError, match="HOST"):
        connect(t).reserve(True)
    assert not list(t.budget.iterdir())


def test_complete_mandate_and_checkpoint(allocated):
    t = allocated
    a = t.archive
    owner = fixture.bind_day(a)
    a._store("commission/request", a.original(owner.trusted))
    a.checkpoint("123", 0, None, s.dg(1))
    assert a._current()["sequence"] == 12
    assert a.lookup("commission/request") == owner.trusted
    assert a.heads("123") == (1, s.dg(1))
    assert (t.root / h.DB).read_bytes() == (t.safe / h.DB).read_bytes()
    with pytest.raises(ValueError, match="HOST_REUSE"):
        t.host.provision()


@pytest.mark.parametrize(
    "what", ["primary", "recovery", "both", "receipt", "substitute", "link", "stale"]
)
def test_protected_restart(allocated, what):
    t = allocated
    a = t.archive
    before = (t.root / h.DB).read_bytes()
    a.attest("fit/a", s.dg(1))
    main, backup = t.root / h.DB, t.safe / h.DB
    if what in ("primary", "recovery"):
        (main if what == "primary" else backup).unlink()
        assert a.lookup("fit/a") == s.dg(1)
        assert main.read_bytes() == backup.read_bytes()
        return
    if what == "both":
        main.unlink()
        backup.unlink()
    elif what == "receipt":
        (t.safe / h.HEAD).unlink()
    elif what == "substitute":
        t.root.rename(t.root.with_name("old"))
        t.root.mkdir(mode=0o700)
    elif what == "link":
        main.unlink()
        main.symlink_to(backup)
    elif what == "stale":
        main.write_bytes(before)
    with pytest.raises((ValueError, FileNotFoundError)):
        a.lookup("fit/a")
    with pytest.raises(ValueError):
        t.host.provision()


@pytest.mark.parametrize("edge", ["before", "head", "first"])
def test_cut_at_publication(allocated, monkeypatch, edge):
    t = allocated
    move = os.replace

    def crash(src, dst, *args, **kwargs):
        if dst == t.safe / h.HEAD and edge == "before":
            raise InterruptedError
        move(src, dst, *args, **kwargs)
        if dst == {"head": t.safe / h.HEAD, "first": t.root / h.DB}.get(edge):
            raise InterruptedError

    with monkeypatch.context() as m:
        m.setattr(h.os, "replace", crash)
        with pytest.raises(InterruptedError):
            t.archive.attest("fit/a", s.dg(4))
    if edge == "before":
        assert t.archive.lookup("fit/a") is None
    else:
        with pytest.raises(ValueError, match="PROGRESS_INCOMPLETE"):
            t.archive.lookup("fit/a")
    t.archive.attest("fit/a", s.dg(4))
    assert t.archive._current()["sequence"] == 4


def test_denial_and_wrong_reader(allocated):
    t = allocated
    t.allowed = False
    with pytest.raises(ValueError, match="HOST_DENIED"):
        t.archive.lookup("fit/a")
    t.allowed = True
    t.host = replace(t.host, inspect=lambda msg, state: msg["client"])
    with pytest.raises(ValueError, match="JOURNAL_SIGNATURE"):
        t.archive.attest("fit/a", s.dg(1))
    assert t.archive._current()["pending"]["pin"] == s.dg(1)


def test_stale_client_or_wrong_grant(allocated):
    t = allocated
    original = t.host

    def alter(message):
        message["query"]["nonce"] = s.dg(1)
        return original.handle(message)

    t.host = SimpleNamespace(handle=alter)
    with pytest.raises(ValueError, match="JOURNAL_SIGNATURE"):
        t.archive.lookup("fit/a")
    t.host = replace(original, trusted=s.dg(1))
    with pytest.raises(ValueError):
        t.archive.lookup("fit/a")


def test_capacity_loss_and_stop(allocated):
    t = allocated
    t.pressure.free = 20 * 2**30 + t.claim["bytes"]
    with pytest.raises(ValueError, match="STORAGE_PROGRESS_RESERVE_WARN"):
        t.archive.attest("fit/a", s.dg(1))
    t.pressure.free = 10 * 2**30
    with pytest.raises(ValueError, match="STORAGE_PROGRESS_STORAGE_STOP"):
        t.archive.verify()
    t.pressure.free = 100 * 2**30
    (t.root / "PAUSE").touch()
    with pytest.raises(ValueError, match="STORAGE_PATH"):
        t.archive.verify()
    assert not any(p.exists() for p in t.archive._address("fit/a"))


@pytest.mark.skipif(h.sys.platform != "darwin", reason="macOS peer credentials")
def test_local_peer_and_bounded_stream(local):
    import socket

    left, right = socket.socketpair()
    with left, right:
        h._peer(left, os.getuid())
        with pytest.raises(ValueError, match="HOST_PEER"):
            h._peer(left, os.getuid() + 1)
        deadline = time.time_ns() + 10**9
        h._frame(left, deadline, 100, {"test": True})
        assert h._frame(right, deadline, 100) == {"test": True}
        left.sendall((101).to_bytes(4, "big"))
        with pytest.raises(ValueError, match="HOST_LENGTH"):
            h._frame(right, deadline, 100)
        with pytest.raises(ValueError, match="HOST_EXPIRED"):
            h._frame(left, 1, 100, {"test": 1})
        left.sendall((10).to_bytes(4, "big") + b"a")
        left.shutdown(socket.SHUT_WR)
        with pytest.raises(ValueError, match="HOST_TRUNCATED"):
            h._frame(right, deadline, 100)


def test_wrong_mandate_revision(local, monkeypatch):
    t = local
    t.p["revision"] = "c" * 40
    connect(t)
    register_only(monkeypatch)
    t.reserve(True)
    t.host.provision()
    a = t.start()
    with pytest.raises(ValueError, match="HOST_MANDATE"):
        fixture.bind_day(a)
    assert a._current()["sequence"] == 2


def test_read_after_revocation(allocated):
    t = allocated
    t.veto = True
    with pytest.raises(ValueError, match="PROGRESS_VETO"):
        t.archive.lookup("fit/item")
    with pytest.raises(ValueError, match="HOST_STOP"):
        t.host.provision()


def test_refuse_new_claim_and_guard_paused_budget(allocated):
    t = allocated
    other = dict(t.claim, bytes=t.claim["bytes"] + 1)
    with pytest.raises((ValueError, RuntimeError), match="STUDY_ALLOCATION_CHANGED"):
        space.progress_reserve(other, create=True)
    (t.budget / "PAUSE").touch()
    with pytest.raises(ValueError, match="STORAGE_PATH"):
        t.archive.lookup("fit/a")


@pytest.mark.skipif(h.sys.platform != "darwin", reason="macOS peer credentials")
def test_one_signed_request_on_connected_stream(allocated):
    import socket

    t = allocated

    def send(message):
        left, right = socket.socketpair()
        with left, right:
            limit = t.p["pages"] * h.PAGE
            until = message["query"]["until_ns"]
            h._frame(left, until, limit, message)
            t.host.serve_one(right)
            return h._frame(left, until, limit)

    client = h.client(
        t.packet,
        trusted=t.trusted,
        sign=lambda raw: t.keys[1].sign(raw).signature.hex(),
        exchange=send,
        veto=lambda: False,
    )
    a = replace(t.archive, progress=client)
    a.attest("fit/socket", s.dg("proof"))
    assert a.lookup("fit/socket") == s.dg("proof")


@pytest.mark.parametrize("bad", ["", "key", "scope", "query", "time", "pause"])
def test_whole_client_query_checked_before_exchange(local, bad):
    t = local
    t.reserve(True)
    seen = []

    def approve(query, grant):
        assert query["binding"] == t.p["binding"] and grant == t.trusted
        if bad == "query":
            query["phase"] = "commit"
        if bad == "scope":
            grant = "0" * 64
        if bad == "pause":
            t.veto = True
        key = t.keys[2 if bad == "key" else 1]
        answer = h._signed(query, "client", grant, lambda raw: key.sign(raw).signature.hex())
        if bad == "time":
            answer["at_ns"] = 1
        query.clear()
        return answer

    def exchange(message):
        seen.append(message["query"]["phase"])
        raise RuntimeError("verified")

    progress = h.client(
        t.packet,
        trusted=t.trusted,
        sign=h.ClientApproval(approve),
        exchange=exchange,
        veto=lambda: t.veto,
    )
    binding = t.p["binding"]
    with pytest.raises(
        ValueError if bad else RuntimeError, match="JOURNAL|HOST_STOP" if bad else "verified"
    ):
        progress.request(binding["cycle"], binding["origin"])
    assert seen == ([] if bad else ["read"])


def test_connections_deny_cross_role_and_missing_grant(monkeypatch):
    from scripts.ops import offline_schedule_mac_roles_v1 as roles

    def forbidden(*args):
        pytest.fail("unexpected connection")

    link = roles.Connections(None, forbidden, forbidden, forbidden)
    for action in (
        lambda: link.archive_client(forbidden),
        lambda: link.allocate(None, None),
        lambda: link.serve(None, None, None, None),
    ):
        with pytest.raises(ValueError, match="ROLE_SEPARATION"):
            action()

    def stopped():
        raise ValueError("unavailable")

    monkeypatch.setattr(roles.control, "_files", stopped)
    with pytest.raises(ValueError, match="unavailable"):
        link._ask("client", {})
