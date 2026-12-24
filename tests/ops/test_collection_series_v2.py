"""Finite Paper collection across scheduled days. No network, child process or real starter."""

import datetime as dt
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import pytest
from tests.ops import test_development_intake_v1 as fixture
from scripts.ops.autonomy_control_v1 import (
    auftragspruefung as orders,
    erhebung as c,
    steuerung as ctl,
    studien,
    trainingsoriginale as originals,
)
from scripts.ops.scheduled_test_slots_v1 import journal as j, host
from src.ops.filegate_recovery_authority_v1 import _signed
from src.experiments.double_play_comparison_lock_v1 import digest

NS = 10**9
rev = fixture.REV


def pair(base):
    return dict(
        canonical=f"okx_eea:linear_perpetual:{base}:USDT:USDT:{base.lower()}-usdt-swap",
        native=f"{base}-USDT-SWAP",
    )


@pytest.fixture
def series(tmp_path, monkeypatch):
    folder = tmp_path.resolve()
    mp = monkeypatch
    lab = fixture.lab.__wrapped__(folder, mp)
    mp.setattr(time, "time", lambda: lab.now[0])
    role = lab.register("COLLECT", lambda r: r.update(expires_ns=1000000 * NS))
    register = orders.roles(role, rev, "COLLECT")
    cfg = dict(
        revision=rev,
        identity=digest(register),
        instruments=[pair("TEST"), pair("NEXT")],
        generation=digest("one"),
        previous=None,
        reserve_ns=NS,
        start_ns=140 * NS,
        end_ns=400000 * NS,
        max_sessions=2,
        authority="NONE",
    )

    def release(config, review="reviewer", mandate="mandate"):
        m = _signed(config, lab.keys[mandate])
        a = _signed(dict(collection=digest(m), roles=digest(register)), lab.keys[review])
        return dict(
            paper_only=True,
            collection=dict(roles=role, order=lab.save("test-order", dict(mandate=m, review=a))),
        )

    mp.setattr(ctl, "receiver", folder)
    mp.setattr(ctl, "learning", folder / "learning")
    mp.setattr(ctl, "directory", folder / "control")
    ctl.directory.mkdir(mode=0o700)
    mp.setenv(c.FLAG, "1")
    mp.setenv("PEAK_TRADE_PAPER_ONLY", "1")
    mp.setattr(ctl, "work_section", lambda *a, **kw: nullcontext())
    mp.setattr(ctl, "head", lambda: rev)
    mp.setattr(host, "clean_revision", lambda x: None)
    mp.setattr(host, "preflight", lambda: None)
    journal = j.Journal(folder / "receiver")
    journal.initialize(3600)
    path = journal.root / "active-slots.json"
    ctl.dump(path, dict(revision=rev, assignments=j.assignments([2])))
    bundle = {"receiver_host.py": b"erhebung.poll(", "active-slots.json": path.read_bytes()}
    mp.setattr(ctl, "payload", lambda folder: bundle)
    mp.setattr(ctl, "deployed", lambda: bundle)

    def install(body, expires=450000):
        item = dict(release(body), digest=ctl.fingerprint(bundle), path=str(folder))
        ctl.dump(
            ctl.directory / "enabled.json",
            dict(scope="LOCAL_SCHEDULED_TEST_SERVICES_V1", expires=expires, releases={rev: item}),
        )

    install(cfg)
    calls = []
    approved = host.Host(
        folder / "topology", folder / "ranking", folder / "universe", "mock", "test-only"
    )
    for key in ("topology_root", "ranking_root", "universe_root"):
        getattr(approved, key).mkdir()
    mp.setattr(host, "prepare", lambda *a, **k: (None, digest("test")))
    mp.setattr(host, "call_starter", lambda *a: calls.append("dummy"))
    mp.setattr(host, "read_completion", lambda *a: "WINDOW_ENDED_OCCUPIED")

    def schedule(h, r, _):
        with host.BackgroundSlots() as pool:
            pool.schedule(h, r, approved)
            states = {i: f.result(timeout=10) for i, f in pool.active.items()}
            for slot in (1, 4, 5):
                assert h.job(r, slot)["state"] == "NOT_REQUESTED"
            assert h.plan(r)["requested"] == [2]
            return states[2]

    worker = SimpleNamespace(
        workers=SimpleNamespace(active={}), schedule=schedule, preview=lambda *a: approved
    )

    def trial(number, t, base="TEST", *, late=12, change=False):
        lab.now[0] = t + late
        r = j.Run(number, rev, t, 1)
        info = dict(
            repository=dict(full_name=j.PROJECT),
            head_repository=dict(full_name=j.PROJECT),
            path=j.WORKFLOW,
            workflow_id=j.WORKFLOW_ID,
            event="schedule",
            id=number,
            head_branch="main",
            head_sha=rev,
            status="completed",
            conclusion="success",
            run_attempt=1,
            created_at=dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%S%z"
            ),
            display_title=j.FIVE_SLOT_TITLE,
        )
        mp.setattr(c.receiver, "_deliveries", lambda v: dict(workflow_runs=[info]))
        mp.setattr(c.receiver, "checked_run", lambda *a, **kw: r)
        reads = []

        def selection(run, s, k):
            token = "changed" if change and reads else "first"
            reads.append(token)
            return dict(
                session_id=run.session(s),
                lane="LANE_2",
                surface="PAPER_EXCHANGE",
                authority="NONE",
                n5_source=dict(repository_sha=rev, selection_id=token),
                native_instrument_id=pair(base)["native"],
                canonical_instrument_id=pair(base)["canonical"],
            )

        mp.setattr(host, "selection", selection)
        return c.poll(j.Journal(journal.root), rev, worker).get(number)

    def roster():
        return c.ledger.inventory(journal.db, rev)

    return SimpleNamespace(**locals())


def test_three_days_and_contracts(series, monkeypatch):
    s = series
    assert s.trial(1, 180, "OTHER") is None
    assert s.trial(1, 180) is None
    assert s.roster()["spent"] == 0 and not s.calls
    with s.journal.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
        assert db.execute("SELECT run FROM collection_skip_v2").fetchone()[0] == 1
    assert s.trial(2, 86580) == "RETURNED"
    assert s.trial(2, 86580) is None
    assert s.trial(3, 172980, "NEXT") == "RETURNED"
    assert s.trial(4, 259380) is None
    assert len(s.calls) == s.roster()["spent"] == 2
    roster = s.roster()
    assert roster["groups"] == [
        dict(pair("NEXT"), sessions=["scheduled-3-s2"]),
        dict(pair("TEST"), sessions=["scheduled-2-s2"]),
    ]

    def model(path):
        base = "NEXT" if "scheduled-3-s2" in str(path) else "TEST"
        return dict(contract=dict(contract=dict(symbol=pair(base)["native"])))

    monkeypatch.setattr(originals.turn.bridge, "_read", model)
    monkeypatch.setattr(originals, "collect", lambda names, *a: (names, {}))
    assert [r["batches"] for r in c.training(roster, rev, 170 * NS)] == [
        ["scheduled-3-s2"],
        ["scheduled-2-s2"],
    ]


@pytest.mark.parametrize("expire", [True, False])
def test_retry_or_expire(series, monkeypatch, expire):
    s = series
    with monkeypatch.context() as mp:

        def fail(*a, **kw):
            raise ValueError("INTERRUPTED")

        mp.setattr(host, "prepare", fail)
        assert s.trial(1, 180) == "PREPARING"
    assert not s.calls and s.roster()["spent"] == 1
    if expire:
        assert s.trial(2, 86580) == "RETURNED"
        assert s.journal.job(j.Run(1, rev, 180, 1), 2)["state"] == "EXPIRED"
    else:
        with pytest.raises(ValueError, match="CHANGED"):
            s.trial(1, 180, "NEXT", late=30)
        assert s.trial(1, 180, late=60) == "RETURNED"
    assert len(s.calls) == s.roster()["spent"] == 1


def test_pre_dispatch_denial(series):
    s = series
    assert s.trial(1, 180, change=True) == "UNCERTAIN"
    assert not s.calls
    assert s.trial(2, 86580) == "RETURNED"
    assert s.journal.job(j.Run(1, rev, 180, 1), 2)["state"] == "COLLECTION_NOT_STARTED"
    assert s.roster()["spent"] == len(s.calls) == 1


def test_uncertain_is_charged(series, monkeypatch):
    s = series

    def interrupt(*a):
        raise ValueError("INTERRUPTED")

    monkeypatch.setattr(host, "read_completion", interrupt)
    assert s.trial(1, 180) == "UNCERTAIN"
    assert s.trial(2, 86580) is None
    assert s.roster()["spent"] == len(s.calls) == 1
    assert not s.roster()["groups"]


def test_order_chain(series):
    s = series
    assert s.trial(1, 180) == "RETURNED"
    change = dict(s.cfg, end_ns=410000 * NS)
    s.install(change)
    with pytest.raises(ValueError, match="PREDECESSOR"):
        c.current(rev)
    s.install(dict(change, previous=s.roster()["head"]))
    assert s.trial(2, 86580) == "RETURNED"
    assert s.trial(3, 172980) is None
    assert s.roster()["spent"] == len(s.calls) == 2
    s.install(s.cfg)
    with pytest.raises(ValueError, match="PREDECESSOR"):
        c.current(rev)


def test_withdrawal(series):
    s = series
    c.current(rev)
    active = Path(s.lab.active["path"])
    raw = active.read_bytes()
    active.unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        c.current(rev)
    ctl.save(active, raw)
    with pytest.raises(ValueError, match="WITHDRAWN"):
        s.trial(1, 180)
    assert not s.calls


def test_plan_and_reserve(series):
    s = series
    s.install(s.cfg, expires=193)
    with pytest.raises(ValueError, match="PLAN_TOO_SHORT"):
        s.trial(1, 180)
    s.install(s.cfg)
    assert s.trial(2, 392787) is None
    assert not s.calls


@pytest.mark.parametrize(
    "patch",
    [
        dict(instruments=[]),
        dict(instruments=[pair("TEST")] * 2),
        dict(instruments=[dict(pair("TEST"), native="OTHER")]),
        dict(
            instruments=[
                dict(pair("TEST"), canonical=pair("TEST")["canonical"].replace(":TEST:", ":ABC:"))
            ]
        ),
        dict(max_sessions=True),
        dict(previous=""),
        dict(reserve_ns=0),
        dict(end_ns=7341 * NS),
        dict(generation=digest("two")),
    ],
)
def test_signed_limits(series, patch):
    with pytest.raises(ValueError):
        c.manifest(series.release(dict(series.cfg, **patch)), rev, [2])


def test_queue_resumes_from_journal_without_second_delivery(series, monkeypatch):
    s = series
    with monkeypatch.context() as mp:
        mp.setattr(s.worker, "schedule", lambda *a: "QUEUED")
        assert s.trial(1, 180) == "QUEUED"
    monkeypatch.setattr(
        c.receiver, "_deliveries", lambda *a: pytest.fail("pending source must win")
    )
    assert c.poll(j.Journal(s.journal.root), rev, s.worker) == {1: "RETURNED"}
    assert s.roster()["spent"] == len(s.calls) == 1


def test_withdraw_in_preparation(series, monkeypatch):
    s = series
    active = Path(s.lab.active["path"])
    raw = active.read_bytes()

    def prepare(*a, **kw):
        active.unlink()
        return None, digest("test")

    monkeypatch.setattr(host, "prepare", prepare)
    assert s.trial(1, 180) == "PREPARING"
    ctl.save(active, raw)
    with pytest.raises(ValueError, match="WITHDRAWN"):
        s.trial(2, 86580)
    assert s.roster()["spent"] == 0 and not s.calls


def test_denial_requires_intact_history(series):
    s = series
    assert s.trial(1, 180, change=True) == "UNCERTAIN"
    with s.journal.transaction() as db:
        db.execute("UPDATE events SET reason='DIFFERENT' WHERE run=1 AND state='UNCERTAIN'")
    with pytest.raises(ValueError, match="NONSTART"):
        s.trial(2, 86580)
    assert s.roster()["spent"] == 1 and not s.calls


def test_source_failure_before_call(series, monkeypatch):
    s = series

    def fail(*a):
        def changed(*a, **kw):
            raise ValueError("SOURCE_CHANGED")

        monkeypatch.setattr(c.receiver, "checked_run", changed)
        return None, digest("test")

    monkeypatch.setattr(host, "prepare", fail)
    assert s.trial(1, 180) == "UNCERTAIN"
    assert c.ledger.retire(s.journal, j.Run(1, rev, 180, 1))
    assert not s.calls and s.roster()["spent"] == 0


def test_other_main_and_pause(series, monkeypatch):
    s = series
    assert s.trial(1, 180) == "RETURNED"
    for folder in (ctl.receiver, ctl.learning):
        folder.mkdir(exist_ok=True)
        (folder / "PAUSE").touch()
        with pytest.raises(ValueError, match="DISABLED"):
            s.trial(2, 86580)
        (folder / "PAUSE").unlink()
    monkeypatch.setattr(ctl, "head", lambda: "b" * 40)
    with pytest.raises(ValueError, match="COLLECTION_HOST"):
        s.trial(2, 86580)
    assert s.roster()["spent"] == len(s.calls) == 1


def test_same_contract_different_profiles(series, monkeypatch):
    s = series
    assert s.trial(1, 180) == "RETURNED"
    assert s.trial(2, 86580) == "RETURNED"
    assert len(s.roster()["groups"]) == 1
    monkeypatch.setattr(
        originals.turn.bridge,
        "_read",
        lambda path: dict(
            contract=dict(contract=dict(symbol=pair("TEST")["native"], profile=str(path)))
        ),
    )
    monkeypatch.setattr(originals, "collect", lambda names, *a: (names, {}))
    groups = list(c.training(s.roster(), rev, 170 * NS))
    assert len(groups) == 2 and groups[0]["profile"] != groups[1]["profile"]
    assert all(len(g["batches"]) == 1 for g in groups)


def test_overlapping_reservations(series, monkeypatch):
    s = series
    monkeypatch.setattr(s.worker, "schedule", lambda *a: "QUEUED")
    assert s.trial(1, 180) == "QUEUED"
    r = j.Run(2, rev, 180, 1)
    held = studien.reservation(s.journal, j.Run(1, rev, 180, 1))
    assert (
        s.journal.enqueue(r, requested=[2], study=dict(held, identity=r.identity(), block=2))
        is None
    )
    assert s.roster()["spent"] == 1 and not s.calls
