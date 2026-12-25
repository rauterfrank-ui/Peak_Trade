"""Offline interlocks. No service, remote provider or operator material."""

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
import pytest
from nacl.signing import SigningKey
from scripts.ops.paper_evidence_v1 import calendar as c, maintenance as m, replay, series, scope
from scripts.ops.scheduled_test_slots_v1 import manual
from scripts.ops import offline_paper_study_v1 as s
from src.ops.filegate_recovery_authority_v1 import _signed
from tests.ops.test_offline_paper_study_v1 import setup


def schedule():
    keys = [f"study:{n:016d}" for n in range(7)]
    return dict(development=keys[:3], comparison=keys[3:5], replication=keys[5:])


def test_reserved_run_has_actual_clock():
    key = schedule()["development"][0]
    rev = "d" * 40
    a, b = [manual._receipt(key, rev, t) for t in (10, 11)]
    assert a[0].id == b[0].id == c.reserved(key, rev)
    assert a[1] != b[1] and a[0].identity() != b[0].identity()
    assert c.reserved(key, "e" * 40) != a[0].id
    assert (
        manual._receipt("legacy-request", rev, 10)[0].id
        != manual._receipt("legacy-request", rev, 11)[0].id
    )
    repeated = schedule()
    repeated["replication"][1] = key
    with pytest.raises(ValueError, match="CALENDAR"):
        c.calendar(rev, **repeated)


def test_staged_schedule(tmp_path):
    rev = "a" * 40
    names = c.calendar(rev, **schedule())
    plans = {}
    archives = {}
    for lane, phases in names.items():
        root = tmp_path / lane
        root.mkdir(mode=0o700)
        archives[lane] = str(root)
        plans[lane] = s.retain(root / "plan.json", dict(phases, revision=rev, authority="NONE"))
    roles = {r: SigningKey.generate() for r in s.ROLES}
    keys = {r: bytes(k.verify_key).hex() for r, k in roles.items()}
    key = schedule()["development"][0]
    batch = dict(
        key=key,
        revision=rev,
        run=c.reserved(key, rev),
        opens=4,
        expires=20,
        slots=[1, 2, 4, 5],
        authority="NONE",
    )
    body = dict(
        shadow={k: dict(duration=10, gap=2) for k in ("1", "4")},
        revision=rev,
        keys=keys,
        batch=batch,
        plans=plans,
        archives=archives,
        series=str(tmp_path),
        calendar=schedule(),
        shutdown=21,
        review_at=22,
        automatic_followup=False,
    )
    signed = dict(
        body, signatures={r: _signed(dict(body, role=r), roles[r]) for r in ("mandate", "reviewer")}
    )
    pin = c.stage(tmp_path, signed, dict(paper_only=True), anchors=keys)
    assert s.checked(tmp_path / "review.json", pin)["authority"] == "NONE"
    with pytest.raises(ValueError):
        c.verify(dict(signed, review_at=23))
    with pytest.raises(ValueError):
        c.stage(tmp_path, signed, dict(paper_only=True), anchors={})
    with pytest.raises(ValueError):
        c.verify(dict(signed, signatures={}))
    with pytest.raises(ValueError):
        c.verify(dict(signed, automatic_followup=True))
    assert not (tmp_path / "enabled.json").exists()


@pytest.mark.parametrize("cut", range(10))
def test_switch_recovery(tmp_path, cut, monkeypatch):
    old = {str(i): str(i).encode() for i in range(9)}
    new = {k: v + b"!" for k, v in old.items()}
    paths = {k: tmp_path / k for k in old}
    for k, p in paths.items():
        m.ctl.save(p, old[k])
    count = 0
    save = m.ctl.save

    def write(p, b):
        nonlocal count
        if count == cut:
            raise OSError("STOP")
        save(p, b)
        count += 1

    with monkeypatch.context() as patch:
        patch.setattr(m.ctl, "save", write)
        if cut < 9:
            with pytest.raises(OSError):
                m._exchange(paths, old, new, lambda: None)
        else:
            m._exchange(paths, old, new, lambda: None)
            assert m.ins._read(tmp_path) == new
    for _ in range(2):
        m._exchange(paths, old, new, lambda: None, rollback=True)
        assert m.ins._read(tmp_path) == old
    paths["8"].write_bytes(b"foreign")
    with pytest.raises(ValueError, match="FOREIGN"):
        m._exchange(paths, old, new, lambda: None, rollback=True)
    assert paths["8"].read_bytes() == b"foreign"


def test_file_commit_boundaries(tmp_path, monkeypatch):
    dbfile = tmp_path / "copy"

    def change(db, root, confirmation):
        if not db.execute("SELECT * FROM jobs").fetchall():
            db.execute("insert into jobs values (1)")
            db.execute("insert into events values (1)")
        return "done"

    monkeypatch.setattr(m.incident, "_verified_transition", change)
    with closing(sqlite3.connect(dbfile)) as db:
        db.executescript("create table jobs(i);create table events(i);")
        with pytest.raises(ValueError, match="CONFIRM"):
            m._commit(db, tmp_path, "wrong", lambda: None)
        db.execute(
            "create trigger fail before insert on events begin select raise(abort,'stop');end"
        )
        with pytest.raises(sqlite3.IntegrityError):
            m._commit(db, tmp_path, m.incident.PIN, lambda: None)
        assert not db.execute("select * from jobs").fetchall()
        db.execute("drop trigger fail")

        def stop():
            raise ValueError("PAUSE")

        with pytest.raises(ValueError, match="PAUSE"):
            m._commit(db, tmp_path, m.incident.PIN, stop)
        assert not db.execute("select * from jobs").fetchall()
        m._commit(db, tmp_path, m.incident.PIN, lambda: None)
    with closing(sqlite3.connect(dbfile)) as db:
        m._commit(db, tmp_path, m.incident.PIN, lambda: None)
        assert db.total_changes == 0


def test_partial_stop(tmp_path):
    batch = dict(run=1, revision="x", slots=[1, 2, 4, 5], opens=1, expires=9, authority="NONE")
    row = dict(
        run=1,
        revision="x",
        slot=2,
        dispatch=2,
        seconds=7200,
        surface="PAPER_EXCHANGE",
        session="scheduled-1-s2",
    )
    series.claim(tmp_path, batch, row, 3)
    key = c.close(tmp_path, batch)
    assert not s.checked(tmp_path / "inventory.json", key)["all_claimed"]
    assert c.close(tmp_path, batch) == key
    with pytest.raises(ValueError, match="CLOSED"):
        series.claim(tmp_path, batch, row, 4)


def test_window_regression(tmp_path):
    times = [100, 103, 106, 109, 110.05]
    assert not s.coverage(times, 100, 10, 120, 110.2, 3)
    assert series.coverage(100.1, 10, 110.2, 20.2, times[1:], hard=120, duration=10, gap=3)[
        "covered"
    ]
    assert not series.coverage(100.1, 10, 110.2, 20.2, times[2:], hard=120, duration=10, gap=3)[
        "covered"
    ]


def test_missing_marker(tmp_path, monkeypatch):
    monkeypatch.setattr(scope.ctl, "directory", tmp_path)
    scope.ctl.dump(tmp_path / "enabled.json", dict(releases={"x": dict(evidence_sha256="x")}))
    with pytest.raises(ValueError, match="MISSING_SCOPE"):
        scope.enrolled("x")


@pytest.mark.parametrize("lane", [2, 5])
def test_decode_original(tmp_path, lane, monkeypatch):
    _, _, _, _, _, _, batches = setup(tmp_path, lane)
    _, packets = batches["0"]
    sample = next(packets).sample
    market = sample.market
    row = dict(
        received=market.observed_unix, point=sample.evidence(), bodies=s._raw(sample, "FIXTURE")
    )
    original = s._raw
    monkeypatch.setattr(s, "_raw", lambda v, source: original(v, "FIXTURE"))
    assert (
        replay.rebuild(row, market.slot, market.policy, None, "0").evidence() == sample.evidence()
    )
    row["bodies"]["mark"] = "00"
    with pytest.raises(ValueError, match="BODY"):
        replay.rebuild(row, market.slot, market.policy, None, "0")


def test_shadow_audit(tmp_path):
    facts = dict(session="scheduled-7-s1", revision="a", slot=1, dispatch=88)

    def row(t):
        return (
            json.dumps(dict(receive_ts_unix=t, venue_instrument_id="i", mid_price=1)).encode()
            + b"\n"
        )

    start = json.dumps(
        dict(
            session=facts["session"],
            lane="LANE_1",
            instrument="i",
            revision="a",
            started_at=100,
            source=sha256(row(99)).hexdigest(),
            authority="NONE",
        )
    ).encode()
    (tmp_path / "measurement-start.json").write_bytes(start)
    (tmp_path / "measurement-end.json").write_text(
        json.dumps(
            dict(
                start=sha256(start).hexdigest(),
                elapsed=15,
                ended_at=115,
                hard_end=116,
                status="DATA_AUDIT_REQUIRED",
                authority="NONE",
            )
        )
    )
    (tmp_path / "market_data_sequence.jsonl").write_bytes(
        b"".join(row(i) for i in [99, 103, 106, 109, 113])
    )
    assert c.shadow_window(tmp_path, facts, 10, 3)["count"] == 3
    with pytest.raises(ValueError, match="GAP"):
        c.shadow_window(tmp_path, facts, 10, 2)
