"""Temporary stores and test keys only. No operational authority or admission."""

from dataclasses import replace
import json
import sqlite3

import pytest

from scripts.ops import offline_schedule_evidence_v1 as evidence
from tests.learning import test_stunde_null_schedule_commission_v1 as fixture

api, s = fixture.api, fixture.s
proof = api.custody.proof


@pytest.fixture
def peer(tmp_path):
    holder = fixture.Holder(tmp_path.resolve(), s.dg("cycle"))
    yield holder
    holder.db.close()


def reopen(a, **kwargs):
    return evidence.custody(
        trusted=a.trusted,
        origin=json.loads((a.root / "origin.json").read_bytes()),
        veto=lambda: False,
        progress=a.progress,
        **kwargs,
    )


def test_two_receipts_missing_never_free(peer):
    a = peer.start()
    key = "fit/one"
    assert a.lookup(key) is None
    a.attest(key, s.dg(1))
    state = peer.register.audit()
    a.attest(key, s.dg(1))
    assert state == peer.register.audit()
    for path in a._address(key):
        path.unlink()
    for op in [
        lambda: reopen(a).lookup(key),
        lambda: a.attest(key, s.dg(1)),
        lambda: a.attest(key, s.dg(2)),
    ]:
        with pytest.raises(ValueError, match="PROGRESS_ADDRESS"):
            op()
    assert not any(p.exists() for p in a._address(key))
    assert state == peer.register.audit()


@pytest.mark.parametrize("loss", ["last", "replace", "gap", "first", "older", "longer"])
def test_days_through_source(peer, loss):
    a = peer.start()
    fixture.bind_day(a)
    item = dict(root="unused", draft=dict(windows={"123": {}}))
    a.checkpoint("123", 0, None, s.dg(1))
    a.checkpoint("123", 1, s.dg(1), s.dg(2))
    seq = peer.register.audit()["sequence"]
    a.checkpoint("123", 1, s.dg(1), s.dg(2))
    assert api._source(reopen(a), item)["head"] == s.dg(2)
    assert a.heads("124") == (0, None)
    for folder in (a.root, a.witness):
        if loss == "longer":
            s.publish_v1(folder / "head-123-2", dict(extra=True))
            continue
        if loss in ("gap", "first", "older"):
            (folder / "head-123-0").unlink()
        if loss != "gap":
            (folder / "head-123-1").unlink()
        if loss in ("replace", "older"):
            if loss == "older":
                s.publish_v1(
                    folder / "head-123-0",
                    dict(origin=a.trusted, name="head-123-0", previous=None, pin=s.dg(8)),
                )
            s.publish_v1(
                folder / "head-123-1",
                dict(
                    origin=a.trusted,
                    name="head-123-1",
                    previous=s.dg(8 if loss == "older" else 1),
                    pin=s.dg(2 if loss == "older" else 9),
                ),
            )
    with pytest.raises(ValueError, match="ESCROW_(SEQUENCE|CHAIN)"):
        api._source(reopen(a), item)
    with pytest.raises(ValueError, match="ESCROW_(SEQUENCE|CHAIN)"):
        a.checkpoint("123", 2, s.dg(2), s.dg(3))
    assert seq == peer.register.audit()["sequence"]


def cut(monkeypatch, n):
    write = s.publish_v1

    def crash(path, body):
        nonlocal n
        if n == 0:
            raise InterruptedError
        n -= 1
        write(path, body)

    monkeypatch.setattr(s, "publish_v1", crash)


@pytest.mark.parametrize("stage", [0, 1])
def test_origin_intent(peer, stage, monkeypatch):
    with monkeypatch.context() as m:
        cut(m, stage)
        with pytest.raises(InterruptedError):
            peer.start()
    assert peer.register.audit()["pending"]["kind"] == "origin"
    a = peer.start()
    assert reopen(a).lookup("commission/request") is None
    for folder in (a.root, a.witness):
        (folder / "origin.json").unlink()
    with pytest.raises(ValueError, match="ESCROW_REUSE"):
        peer.start()
    assert not any(a.root.iterdir())


@pytest.mark.parametrize(
    "kind,stage", [("pin", 1), ("day", 1), ("original", 0), ("original", 1), ("original", 2)]
)
def test_resume_same_only(peer, kind, stage, monkeypatch):
    a = peer.start()
    if kind == "day":
        fixture.bind_day(a)
    before = peer.register.audit()["sequence"]
    packet = s.sealed(dict(real=False))
    pin = packet["sha256"]

    def op():
        if kind == "pin":
            a.attest("fit/item", pin)
        elif kind == "original":
            a.retain(packet, trusted=pin)
        else:
            a.checkpoint("123", 0, None, pin)

    with monkeypatch.context() as m:
        cut(m, stage)
        with pytest.raises(InterruptedError):
            op()
    with pytest.raises(ValueError, match="PROGRESS_INCOMPLETE"):
        reopen(a)
    with pytest.raises(ValueError, match="PROGRESS_PENDING"):
        a.attest("fit/item", s.dg(2))
    if kind == "original" and not stage:
        with pytest.raises(FileNotFoundError):
            reopen(a, resume=True)
        with pytest.raises(ValueError, match="SEAL"):
            reopen(a, resume=True, packet=s.sealed({}))
    assert peer.register.audit()["sequence"] == before + 1
    a = reopen(a, resume=True, packet=packet if kind == "original" else None)
    op()
    assert peer.register.audit()["sequence"] == before + 2
    if kind == "pin":
        assert a.lookup("fit/item") == pin
    elif kind == "original":
        assert a.original(pin) == packet
    else:
        assert a.heads("123") == (1, pin)


def test_commit_reply_lost(peer):
    a = peer.start()

    def lose(query):
        result = peer.exchange(query)
        if query["phase"] == "commit":
            raise InterruptedError
        return result

    broken = replace(a, progress=replace(a.progress, exchange=lose))
    with pytest.raises(InterruptedError):
        broken.attest("fit/item", s.dg(1))
    a.attest("fit/item", s.dg(1))
    assert peer.register.audit()["sequence"] == 4


def test_replay_timeout_and_trust(peer):
    a = peer.start()
    prior = []

    def record(q):
        prior.append(peer.exchange(q))
        return prior[-1]

    replace(a, progress=replace(a.progress, exchange=record)).verify()
    for exchange in [lambda q: prior[0], lambda q: None]:
        with pytest.raises(ValueError, match="JOURNAL|PROGRESS"):
            replace(a, progress=replace(a.progress, exchange=exchange)).lookup("free")
    with pytest.raises(ValueError, match="PROGRESS"):
        replace(a, progress=replace(a.progress, timeout_ns=1)).verify()
    with pytest.raises(ValueError, match="ESCROW_IDENTITY"):
        replace(a, cycle=s.dg("other")).verify()
    peer.veto = True
    with pytest.raises(ValueError, match="PROGRESS_VETO"):
        a.lookup("free")
    peer.veto = False
    peer.permitted = False
    with pytest.raises(ValueError, match="PROGRESS_DENIED"):
        a.lookup("free")
    assert evidence.custody(
        trusted=a.trusted,
        origin=json.loads((a.root / "origin.json").read_bytes()),
        veto=lambda: False,
    )["body"]["missing"] == ["independent_progress"]


def test_revocation_between_mirrors(peer, monkeypatch):
    a = peer.start()
    publish = s.publish_v1

    def veto(path, body):
        publish(path, body)
        peer.veto = True

    with monkeypatch.context() as m:
        m.setattr(s, "publish_v1", veto)
        with pytest.raises(ValueError, match="PROGRESS_VETO"):
            a.attest("fit/key", s.dg(1))
    assert peer.register.audit()["pending"] is not None
    assert [p.exists() for p in a._address("fit/key")] == [True, False]
    peer.veto = False
    assert reopen(a, resume=True).lookup("fit/key") == s.dg(1)


def test_competing_requests_and_readback(peer):
    a = peer.start()
    other = fixture.Holder(peer.path.parent, a.cycle, peer.key, create=False)
    try:
        state = a._current()
        first = proof.intent("address", "fit/name", s.dg(1))
        second = proof.intent("address", "fit/name", s.dg(2))
        peer.db.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            other.start()
        peer.db.rollback()
        held = a._current(phase="prepare", state=state, change=first)
        with pytest.raises(ValueError, match="PROGRESS_STALE"):
            other.client.request(a.cycle, a.trusted, phase="prepare", state=state, change=second)
        with pytest.raises(FileNotFoundError):
            a._current(phase="commit", state=held, change=first)
        assert peer.register.audit() == held
        a.attest("fit/name", s.dg(1))
        assert other.register.audit()["sequence"] == 4
    finally:
        other.db.close()


@pytest.mark.parametrize("damage", ["missing", "history", "rollback", "fork", "snapshot"])
def test_register_loss_never_bootstraps(peer, damage):
    a = peer.start()
    a.attest("fit/key", s.dg(1))
    with peer.db:
        peer.db.execute(
            {
                "missing": "DELETE FROM progress",
                "history": "DELETE FROM history WHERE seq=2",
                "rollback": "DELETE FROM history WHERE seq=4",
                "fork": "UPDATE history SET tip='other' WHERE seq=4",
                "snapshot": "UPDATE progress SET body='{}'",
            }[damage]
        )
    for read in [peer.register.audit, lambda: a.lookup("fit/key")]:
        with pytest.raises(ValueError, match="PROGRESS"):
            read()


def test_untracked_receipt_not_adopted(peer):
    a = peer.start()
    for path in a._address("fit/item"):
        s.publish_v1(path, dict(key="fit/item", origin=a.trusted, pin=s.dg(1)))
    with pytest.raises(ValueError, match="PROGRESS_ADDRESS"):
        a.lookup("fit/item")


def test_original_loss_blocks_even_on_retry(peer):
    a = peer.start()
    packet = s.sealed(dict(test=True))
    pin = packet["sha256"]
    a.retain(packet, trusted=pin)
    a._object(pin).unlink()
    with pytest.raises(FileNotFoundError):
        a.retain(packet, trusted=pin)
    assert not a._object(pin).exists()


@pytest.mark.parametrize("key", ["commission/request", "commission/mandate", "original"])
def test_order_context_and_missing_address(peer, key):
    a = peer.start()
    with pytest.raises(ValueError, match="PROGRESS_MANDATE"):
        a.checkpoint("123", 0, None, s.dg(1))
    owner = fixture.bind_day(a)
    packet = a.original(owner.trusted)
    a._store("commission/request", packet)
    if key == "original":
        key = "original/" + owner.trusted
    state = peer.register.audit()
    assert state["mandate"] == dict(
        case=owner.mandate.trusted, revision="b" * 40, generation=1, request=owner.trusted
    )
    for path in a._address(key):
        path.unlink()
    with pytest.raises(ValueError, match="PROGRESS_ADDRESS"):
        reopen(a)._load(key)
    assert peer.register.audit() == state


def test_independent_history_replayed_on_change(peer):
    a = peer.start()
    a.attest("fit/item", s.dg(1))
    with peer.db:
        peer.db.execute("UPDATE history SET tip='other' WHERE seq=2")
    with pytest.raises(ValueError, match="PROGRESS_HISTORY"):
        a.lookup("fit/item")


def test_lost_mandate_receipts_do_not_reissue(peer):
    a = peer.start()
    owner = fixture.bind_day(a)
    for p in a._address("commission/mandate"):
        p.unlink()
    with pytest.raises(ValueError, match="PROGRESS_ADDRESS"):
        owner.mandate.reopen(a, a.original(owner.trusted)["body"], fixture.duty.now)


def test_quota_refusal_keeps_outstanding_intent(peer):
    a = peer.start()

    def quota(state, phase, item):
        return phase != "commit"

    peer.authorize = quota
    with pytest.raises(ValueError, match="PROGRESS_DENIED"):
        a.attest("fit/key", s.dg(1))
    with pytest.raises(ValueError, match="PROGRESS_INCOMPLETE"):
        a.lookup("fit/key")
    assert peer.register.audit()["sequence"] == 3
    peer.authorize = lambda *_: True
    assert reopen(a, resume=True).lookup("fit/key") == s.dg(1)


def test_different_signer_and_foreign_origin(peer):
    a = peer.start()
    with pytest.raises(ValueError, match="PROGRESS_QUERY"):
        a.progress.request(a.cycle, s.dg("other"))

    def forge(q):
        result = peer.exchange(q)
        result["proof"]["signature"] = "00" * 64
        return result

    with pytest.raises(ValueError, match="JOURNAL_SIGNATURE"):
        replace(a, progress=replace(a.progress, exchange=forge)).verify()
