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


def generation(tmp_path, edit=lambda body: None, *, signers=None, short=True):
    from tests.ops.test_offline_paper_cycle_v1 import fixture, D, XperpPaperSlotV1
    from scripts.ops.paper_evidence_v1 import registration

    rev = "a" * 40
    names = c.calendar(rev, **schedule())
    candidates = {}
    for lane, phases in names.items():
        path = tmp_path / lane
        path.mkdir(mode=0o700)
        slot = XperpPaperSlotV1("LANE_2", "SOL", "310919") if lane == "2" else fixture.UP_PAPER_SLOT
        obs = fixture._market(0, slot=slot, price=D(".2"), direction=1, depth=100)
        plan = s.originals.register(
            obs,
            revision=rev,
            side="BUY",
            minutes=1,
            registered=1,
            holdout=500 if short else 12000,
            max_lag=3,
            limit=D(100),
            minimum_delta=D(0),
            max_drawdown=D(1),
            uncertainty=D(2),
            **phases,
        )
        candidates[lane] = [registration.candidate(path, s.retain(path / "plan.json", plan), obs)]
    roles = {r: SigningKey.generate() for r in s.ROLES}
    if signers is not None:
        signers.update(roles)
    keys = {r: bytes(k.verify_key).hex() for r, k in roles.items()}
    key = schedule()["development"][0]
    batch = dict(
        key=key,
        revision=rev,
        run=c.reserved(key, rev),
        opens=4,
        expires=200 if short else 11000,
        slots=[1, 2, 4, 5],
        authority="NONE",
    )
    for d in ("preview", "series", "supervisor"):
        (tmp_path / d).mkdir(mode=0o700)
    body = dict(
        shadow={k: dict(duration=10, gap=2) for k in ("1", "4")},
        revision=rev,
        keys=keys,
        batch=batch,
        candidates=candidates,
        series=str(tmp_path / "series"),
        supervisor=str(tmp_path / "supervisor"),
        calendar=schedule(),
        shutdown=201 if short else 11060,
        review_at=202 if short else 11061,
        timing=dict(startup=10, closeout=5, stop_reserve=60),
        automatic_followup=False,
        package=dict(
            path=str(tmp_path / "package"), digest="d" * 64, paper_only=True, **{"from": "f" * 64}
        ),
        checkout=str(tmp_path),
        preview=str(tmp_path / "preview"),
        receiver_sha256=m.ctl.sha(b"receiver"),
    )
    edit(body)
    return dict(
        body, signatures={r: _signed(dict(body, role=r), roles[r]) for r in ("mandate", "reviewer")}
    )


def test_staged_schedule(tmp_path):
    signed = generation(tmp_path, short=False)
    root = tmp_path / "preview"
    keys = signed["keys"]
    pin = c.stage(root, signed, signed["package"], anchors=keys)
    packet = s.checked(root / "preview.json", pin)
    assert packet["authority"] == "NONE"
    assert set(packet["release"]) == {"path", "from", "digest", "paper_only", "evidence_sha256"}
    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        c.verify(dict(signed, timing=dict(signed["timing"], startup=1)))
    for change in (dict(review_at=11062), dict(signatures={}), dict(automatic_followup=True)):
        with pytest.raises(ValueError):
            c.verify(dict(signed, **change))
    with pytest.raises(ValueError):
        c.stage(root, signed, signed["package"], anchors={})
    with pytest.raises(ValueError):
        c.stage(tmp_path / "series", signed, signed["package"], anchors=keys)
    assert not (tmp_path / "enabled.json").exists()


@pytest.mark.parametrize(
    "field",
    [
        "market",
        "limit",
        "target",
        "policy",
        "contract",
        "overlap",
        "phase",
        "horizon",
        "lane",
        "extra",
        "missing",
    ],
)
def test_signed_invalid_design(tmp_path, field):
    def edit(body):
        entry = body["candidates"]["2"][0]
        if field == "contract":
            entry["contract"]["tick_size"] = "0"
        elif field == "lane":
            entry["slot"]["lane_id"] = "LANE_5"
        elif field == "overlap":
            body["series"] = entry["archive"]
        elif field == "phase":
            body["batch"]["expires"] = 12002
            body.update(shutdown=12062, review_at=12063)
        elif field == "extra":
            body["package"]["study"] = True
        elif field == "missing":
            del body["package"]["from"]
        else:
            plan = s.checked(tmp_path / "2/plan.json", entry["plan"])
            if field == "horizon":
                plan["target"].update(minutes=119, max_lag=59)
            elif field == "policy":
                plan["market"] = "0" * 64
            else:
                del plan[field]
            folder = tmp_path / "broken"
            folder.mkdir(mode=0o700)
            entry.update(archive=str(folder), plan=s.retain(folder / "plan.json", plan))

    trust = generation(tmp_path, edit, short=False)
    with pytest.raises(ValueError):
        c.stage(tmp_path / "preview", trust, trust["package"], anchors=trust["keys"])


@pytest.mark.parametrize("lane", [2, 5])
def test_selection_and_claim(tmp_path, monkeypatch, lane):
    from scripts.ops.paper_evidence_v1 import registration as reg
    from src.ops import ranked_slot_run_source_v1 as ranked
    from types import SimpleNamespace

    trust = generation(tmp_path)
    entry = trust["candidates"][str(lane)][0]
    monkeypatch.setattr(ranked, "read_ranked_paper_slot_v1", lambda cfg: (None, cfg))
    assert reg.selected(trust, lane, reg.reconstruct(entry).slot) == entry
    with pytest.raises(ValueError, match="UNREGISTERED"):
        reg.selected(trust, lane, None)
    monkeypatch.setattr(scope, "check_run", lambda *_: trust)
    monkeypatch.setattr(series, "journal", lambda *_: {})

    def missing(*args):
        raise ValueError("DENIED")

    monkeypatch.setattr(scope, "read_order", missing)
    with pytest.raises(ValueError, match="DENIED"):
        scope.before_child(
            SimpleNamespace(root=tmp_path), SimpleNamespace(id=1, sha="a", manual=False), lane
        )
    assert not any((tmp_path / "series").iterdir())


@pytest.mark.parametrize("count", [0, 1, 2])
def test_independent_stop(tmp_path, monkeypatch, count):
    from scripts.ops.paper_evidence_v1 import handover as h

    trust = generation(tmp_path)
    monkeypatch.setattr(m.ctl, "directory", tmp_path)
    monkeypatch.setattr(m, "quiescent", lambda: None)
    markers = h.markers(trust)
    for k in list(markers)[:count]:
        m.ctl.save(tmp_path / k, markers[k])
    calls = []

    stopper = h.GenerationStop(
        s.digest(trust),
        block_starts=lambda pin: calls.append("block"),
        halt=lambda pin: calls.append("stop"),
        verify=lambda pin: calls.append("verify") is None,
    )

    def tick(t, aborted=False):
        return h.deadline(
            trust,
            confirmation=s.digest(trust),
            now=t,
            aborted=aborted,
            stop=stopper,
            review=lambda: calls.append("review"),
        )

    assert tick(190) == "WAIT"
    assert tick(201 if count == 2 else 190, count < 2) == "STOPPED"
    assert tick(202) == "REVIEW_CALLED"
    assert tick(203) == "MANUAL_REVIEW"
    assert calls == ["block", "stop", "verify", "verify", "review", "verify"]
    for k in list(markers)[:count]:
        assert not (tmp_path / k).exists()
        assert m._file(tmp_path / "series" / "shutdown" / k) == markers[k]


@pytest.fixture
def timer_owner(tmp_path, monkeypatch):
    from contextlib import ExitStack
    from scripts.ops.paper_evidence_v1 import supervisor as timer, handover as h

    from scripts.ops.paper_evidence_v1 import service

    monkeypatch.setattr(service, "confirm", lambda *a, **kw: 17)
    with ExitStack() as stack:

        def issue(trust, pin):
            root = tmp_path / "supervisor"
            accepted = dict(
                revision=trust["revision"],
                receiver_sha256=trust["receiver_sha256"],
                transaction="c" * 64,
                journal="d" * 64,
            )
            check = dict(preview=pin, accepted=accepted, guard=h.timers(trust), authority="NONE")
            monkeypatch.setattr(h, "preflight", lambda *a, **kw: check)
            schedule = timer.register(
                tmp_path / "preview",
                pin,
                trust["keys"],
                directory=tmp_path,
                confirmation=accepted["transaction"],
                controller=tmp_path,
                journal_pin=accepted["journal"],
            )
            monkeypatch.setattr(h, "acceptance", lambda *a: accepted)
            record = timer._schedule(root, schedule)
            owner, key = stack.enter_context(timer._lease(root, schedule))
            return lambda at: timer._publish(record, owner, key, at)

        yield issue


def test_guard(tmp_path, timer_owner):
    from scripts.ops.paper_evidence_v1 import handover as h

    trust = generation(tmp_path, short=False)
    pin = c.stage(tmp_path / "preview", trust, trust["package"], anchors=trust["keys"])
    heartbeat = timer_owner(trust, pin)(5)
    h.guard(trust, heartbeat, 94)
    for now in (4, 95, 11000, float("nan")):
        with pytest.raises(ValueError):
            h.guard(trust, heartbeat, now)
    with pytest.raises(ValueError):
        h.guard(trust, dict(heartbeat, state="WAIT"), 6)
    with pytest.raises(ValueError, match="GUARD"):
        h.guard(trust, dict(heartbeat, at=11000), 11000)
    for stamp in (True, float("nan"), 0, 7):
        with pytest.raises(ValueError, match="GUARD"):
            h.guard(trust, dict(heartbeat, at=stamp), 6)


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
    facts = dict(session="scheduled-7-s1", revision="a", slot=1, dispatch=88, seconds=7200)
    (tmp_path / "session_manifest.json").write_text(
        json.dumps(
            dict(
                session_id=facts["session"],
                lane_id="LANE_1",
                canonical_instrument_id="c",
                venue_instrument_id="i",
            )
        )
    )
    (tmp_path / "planned_actual_timestamps.json").write_text(
        json.dumps(
            dict(started_wall=90, planned_duration_seconds=7200, earliest_start=80, expires_at=7290)
        )
    )
    stamps = [99, 103, 106, 109, 113]

    def row(t):
        return (
            json.dumps(
                dict(
                    sequence=stamps.index(t) + 1,
                    receive_ts_unix=t,
                    event_ts_unix=t,
                    canonical_instrument_id="c",
                    venue_instrument_id="i",
                    mid_price=1,
                )
            ).encode()
            + b"\n"
        )

    start = json.dumps(
        dict(
            session=facts["session"],
            lane="LANE_1",
            instrument="i",
            revision="a",
            started_at=100,
            mono=50,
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
    (tmp_path / "market_data_sequence.jsonl").write_bytes(b"".join(row(i) for i in stamps))
    assert c.shadow_window(tmp_path, facts, 10, 3)["count"] == 3
    with pytest.raises(ValueError, match="GAP"):
        c.shadow_window(tmp_path, facts, 10, 2)


@pytest.mark.parametrize("lane", [2, 5])
@pytest.mark.parametrize("mode", ["original", "replacement", "drive", "rotate", "grid"])
def test_signed_handoff(tmp_path, monkeypatch, lane, timer_owner, mode):
    """Temporary receiver, fake N5 reader and checkout, real journal and signatures."""
    from scripts.ops.paper_evidence_v1 import registration as reg, handover as h
    from src.ops import ranked_slot_run_source_v1 as ranked
    import time

    keys = {}
    trust = generation(tmp_path, signers=keys, short=False)
    rev = trust["revision"]
    batch = trust["batch"]
    pin = c.stage(tmp_path / "preview", trust, trust["package"], anchors=trust["keys"])
    now = 6
    for module in (time, scope, series):
        monkeypatch.setattr(module, "time", lambda: now)
    ctl = m.ctl
    for label in ("receiver", "directory", "learning"):
        folder = tmp_path / label
        folder.mkdir(mode=0o700)
        monkeypatch.setattr(ctl, label, folder)
    monkeypatch.setattr(manual, "BASE", ctl.receiver)
    monkeypatch.setattr(s, "check_installation", lambda *a: None)
    ctl.save(ctl.receiver / "receiver_host.py", b"receiver")
    from scripts.ops.paper_evidence_v1 import supervisor as timer

    monkeypatch.setattr(timer, "time", lambda: now)
    now = 3
    pulse = timer_owner(trust, pin)
    first = pulse(now)
    timer.ready(trust, anchors=trust["keys"], preview_pin=pin, schedule_pin=first["schedule"])
    assert not (ctl.directory / "enabled.json").exists()
    now = 6
    for k, v in h.markers(trust).items():
        ctl.save(ctl.directory / k, v)
    (tmp_path / "series" / "paper-guard.json").unlink()
    with pytest.raises(FileNotFoundError):
        scope.enrolled(rev)
    pulse(5)
    j = manual.Journal(ctl.receiver / "receiver")
    j.initialize(3600)
    # The same calendar was valid at opening. A fresh heartbeat cannot extend it.
    from datetime import datetime, timezone

    monkeypatch.setattr(h, "time", lambda: now)
    monkeypatch.setattr(ctl, "head", lambda: rev)
    monkeypatch.setattr(ctl, "host_plan", lambda rev: json.loads(h.markers(trust)["enabled.json"]))
    ctl.dump(
        ctl.receiver / "status.json",
        dict(
            state="POLL_OK",
            revision=rev,
            runs={},
            pid=17,
            utc=datetime.fromtimestamp(180, timezone.utc).isoformat(),
        ),
    )
    with j.transaction() as db:
        db.execute(manual.SCHEMA)
    now = 186
    heartbeat = pulse(now)
    with pytest.raises(ValueError, match="SERIES_WINDOW"):
        h.admission(trust, dict(heartbeat, at=now), anchors=trust["keys"], preview_pin=pin)
    for start in (False, True):
        with pytest.raises(ValueError, match="SERIES_WINDOW"), j.transaction() as db:
            manual._request(db, j, batch["key"], rev, start)
    with manual._reader(j) as db:
        assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    now = 185.75
    heartbeat = pulse(now)
    assert (
        h.admission(trust, dict(heartbeat, at=now), anchors=trust["keys"], preview_pin=pin)["key"]
        == batch["key"]
    )
    with pytest.raises(FileNotFoundError), j.transaction() as db:
        manual._request(db, j, batch["key"], rev, True)
    with pytest.raises(ValueError, match="SCHEDULE"):
        timer.handoff(trust, anchors=trust["keys"], preview_pin=pin, schedule_pin="0" * 64)
    delivered = timer.handoff(
        trust, anchors=trust["keys"], preview_pin=pin, schedule_pin=heartbeat["schedule"]
    )
    assert delivered["authority"] == "NONE"
    with manual._reader(j) as db:
        assert db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    with j.transaction() as db:
        receipt = manual._request(db, j, batch["key"], rev, True)
    assert receipt["run_id"] == batch["run"]
    run = manual.checked(batch["run"], rev)
    from dataclasses import replace

    assert timer.audit_handoff(trust, run, pin) == delivered["receipt"]
    with pytest.raises(ValueError, match="PREVIEW"):
        timer.audit_handoff(trust, run, "a" * 64)
    with pytest.raises(ValueError, match="HANDOFF"):
        timer.audit_handoff(trust, replace(run, created=276), pin)
    name = run.session(lane)
    entry = trust["candidates"][str(lane)][0]
    cfg = dict(
        session_id=name,
        lane=f"LANE_{lane}",
        authority="NONE",
        n5_source=dict(repository_sha=rev, ranking_root=str(tmp_path / "ranking")),
    )
    from types import SimpleNamespace

    from src.ops.productive_futures_ranking_producer_v1 import persistence_v1

    stamp = datetime.fromtimestamp(now, timezone.utc).isoformat()
    snapshot = SimpleNamespace(
        ranking_snapshot_id="test", integrity_digest="d" * 64, produced_at_wall_time=stamp
    )
    monkeypatch.setattr(
        persistence_v1,
        "load_and_validate_ranking_snapshot_v1",
        lambda *a, **kw: SimpleNamespace(ok=True, snapshot=snapshot),
    )
    binding = reg.reconstruct(entry)
    assignment = SimpleNamespace(
        selection=SimpleNamespace(
            ranking_snapshot_id="test",
            ranking_integrity_digest="d" * 64,
            selected_at_wall_time=stamp,
        ),
        global_assignment=True,
        require_current_v1=lambda t: None,
        instrument=SimpleNamespace(
            producer_observed_at=stamp,
            tick_size="2" if mode == "grid" else binding.native_contract.tick_size,
            lot_size=binding.native_contract.min_qty,
        ),
    )
    monkeypatch.setattr(
        ranked, "read_ranked_paper_slot_v1", lambda config: (assignment, binding.slot)
    )
    path = manual.host.profile_path(j.root / name)

    def prepare(*args):
        path.parent.mkdir(parents=True)
        ctl.dump(path, cfg)
        return [], manual.host.verify_profile(path, cfg)

    folder = tmp_path / str(lane) / "requests" / name

    def approve(_):
        request = s.originals.study.read_v1(folder / "request.json")
        if mode == "replacement":
            # Even a new pair of valid signatures must not replace the original request.
            request = dict(request, requested=now - 0.25)
            (folder / "request.json").unlink()
            s.retain(folder / "request.json", request)
        facts = request["facts"]
        o = dict(
            schema="offline_paper_collection.v1",
            source="PUBLIC",
            batch=batch,
            run=run.id,
            keys=s.digest(trust["keys"]),
            lane=cfg["lane"],
            session=name,
            plan=entry["plan"],
            assignments=facts["assignments"],
            receiver_sha256=trust["receiver_sha256"],
            journal=request["journal"],
            request=s.digest(request),
            authority="NONE",
            revision=rev,
            duration=70,
            gap=5,
            issued=now,
            expires=300,
            arm="wait",
            development=None,
        )
        ctl.dump(
            folder / "release.json",
            dict(
                order=o,
                signatures={k: _signed(dict(o, role=k), keys[k]) for k in ("mandate", "reviewer")},
            ),
        )

    monkeypatch.setattr(time, "sleep", approve)
    if mode in ("drive", "rotate", "grid"):
        host = manual.host
        local = manual._approval()
        provider = host.Host(
            tmp_path / "preview",
            tmp_path / "series",
            tmp_path / "supervisor",
            local.operator,
            local.approval,
        )
        monkeypatch.setattr(host, "preflight", lambda: None)
        monkeypatch.setattr(host, "clean_revision", lambda *_: None)
        monkeypatch.setattr(host, "prepare", prepare)

        def selected(*args):
            if mode == "rotate" and (folder / "release.json").exists():
                return dict(cfg, native_instrument_id="changed")
            return cfg

        monkeypatch.setattr(host, "selection", selected)
        called = []
        monkeypatch.setattr(host, "call_starter", lambda *args: called.append(args[0]))
        monkeypatch.setattr(host, "read_completion", lambda *args: "DONE")
        result = host.drive(j, run, lane, provider)
        row = j.job(run, lane)
        if mode == "grid":
            assert result == "BLOCKED" and row["reason"] == "SELECTION_GRID"
            assert not called and not folder.exists()
        elif mode == "rotate":
            assert result == "BLOCKED" and row["reason"] == "N5_CHANGED_DURING_RELEASE"
            assert not called
        else:
            assert result == "RETURNED", row["reason"]
            grant = json.loads(ctl.private(folder / "release.json"))
            claimed = s.originals.study.read_v1(
                tmp_path / "series" / f"slot-{lane}" / "source.json"
            )
            assert claimed["paper_order"] == s.digest(grant["order"])
            assert claimed["session"] == row["session"]
            assert called == [lane]
        return

    _, profile = prepare()
    j.change(run, lane, "QUEUED", "PREPARING")
    if mode == "replacement":
        with pytest.raises(ValueError, match="REQUEST_CHANGED"):
            scope.prepare_order(j, run, lane, cfg, profile, 350)
        assert j.job(run, lane)["state"] == "PREPARING"
        return
    order_pin = scope.prepare_order(j, run, lane, cfg, profile, 350)
    j.change(
        run,
        lane,
        "PREPARING",
        "STARTING",
        binding=dict(config=cfg, profile_digest=profile, dispatch_at=now),
    )
    grant = json.loads(ctl.private(folder / "release.json"))
    assert order_pin == s.digest(grant["order"])
    replacement = dict(grant["order"], duration=71)
    ctl.dump(
        folder / "release.json",
        dict(
            order=replacement,
            signatures={
                k: _signed(dict(replacement, role=k), keys[k]) for k in ("mandate", "reviewer")
            },
        ),
    )
    with pytest.raises(ValueError, match="ORDER_CHANGED"):
        scope.before_child(j, run, lane)
    with pytest.raises(ValueError, match="ORDER_CHANGED"):
        scope.read_order(trust, series.journal(run.id, rev, lane), cold=True)
    for changes in (dict(expires=now + 85), dict(duration=62)):
        order = dict(grant["order"], **changes)
        ctl.dump(
            folder / "release.json",
            dict(
                order=order,
                signatures={
                    k: _signed(dict(order, role=k), keys[k]) for k in ("mandate", "reviewer")
                },
            ),
        )
        with pytest.raises(ValueError, match="WINDOW"):
            scope.before_child(j, run, lane)
    ctl.dump(folder / "release.json", dict(grant, signatures={}))
    with pytest.raises(ValueError, match="ROLES"):
        scope.before_child(j, run, lane)
    claim = tmp_path / "series" / f"slot-{lane}" / "source.json"
    assert not claim.exists()
    ctl.dump(folder / "release.json", grant)
    receipt = tmp_path / "series" / f"paper-order-{lane}.json"
    receipt.rename(receipt.with_suffix(".held"))
    with pytest.raises(FileNotFoundError):
        scope.before_child(j, run, lane)
    assert not claim.exists()
    receipt.with_suffix(".held").rename(receipt)
    scope.before_child(j, run, lane)
    facts = s.originals.study.read_v1(claim)
    assert scope.read_order(trust, facts, cold=True)[1].order == grant["order"]
    with pytest.raises(ValueError, match="ORDER_CHANGED"):
        scope.read_order(trust, {k: v for k, v in facts.items() if k != "paper_order"}, cold=True)
    from scripts.ops.paper_evidence_v1 import host as capture

    directory, release = scope.read_order(trust, facts)
    monkeypatch.setattr(capture, "time", lambda: now)
    assert capture.Capture(directory, release, trust, lambda _: False).facts == facts
    with pytest.raises(ValueError, match="DISPATCH_WINDOW"):
        scope.read_order(trust, dict(facts, dispatch=215), cold=True)
    (tmp_path / "series" / (s.digest(grant["order"]) + ".revoked")).touch()
    with pytest.raises(ValueError, match="ORDER"):
        scope.read_order(trust, facts)
    j.change(run, lane, "STARTING", "RETURNED", reason="DONE")
    with manual._reader(j) as db:
        row = j._verify(db, run)[lane]
        h.verify_dispatch(db, run, row, facts)
        assert facts["paper_order"] == order_pin
        with pytest.raises(ValueError, match="DISPATCH"):
            h.verify_dispatch(db, run, row, dict(facts, job="0" * 64))


@pytest.mark.parametrize("lane", [2, 5])
def test_first_learning_link(tmp_path, monkeypatch, lane):
    from dataclasses import replace
    from scripts.ops.paper_evidence_v1 import registration

    k, _, _, _, _, _, training = setup(tmp_path, lane)
    grant, packets = training["0"]
    packets = list(packets)
    entry = registration.candidate(tmp_path, k, packets[0].sample.market)
    # The fixture order has no arm. Supply an explicit wait order with matching signatures.
    roles = {r: SigningKey.generate() for r in s.ROLES}
    keys = {r: bytes(sk.verify_key).hex() for r, sk in roles.items()}

    def sign(o, rs):
        return {r: _signed(dict(o, role=r), roles[r]) for r in rs}

    order = dict(grant.order, arm="wait", keys=s.digest(keys))
    grant = replace(grant, order=order, keys=keys, signatures=sign(order, ("mandate", "reviewer")))
    head = s.digest(order)
    for packet in packets[:-1]:
        head = s.digest(
            dict(
                previous=head,
                sequence=packet.sequence,
                received=packet.received,
                point=packet.sample.evidence(),
                rejection=None,
                bodies=s._raw(packet.sample, "FIXTURE"),
            )
        )
    end = packets[-1].at
    packets[-1] = s.End(
        end, sign(s.completion(order, head, len(packets) - 1, end), ("producer", "reviewer"))
    )
    monkeypatch.setattr(replay, "packets", lambda *a: iter(packets))
    link = replay.observation(tmp_path, grant, "fixture", tmp_path, entry)
    assert link["status"] == "MEASURED" and not link["trained"]
    assert link["row"]["known"] >= link["row"]["end"] and link["row"]["source"] == link["source"]
    assert replay.observation(tmp_path, grant, "fixture", tmp_path, entry) == link


@pytest.mark.parametrize("fault", ["missing", "empty", "wrong", "pause", "children", "review"])
def test_shutdown_before_evidence(tmp_path, monkeypatch, fault):
    from scripts.ops.paper_evidence_v1 import handover as h

    trust = generation(tmp_path)
    root = tmp_path / "series"
    monkeypatch.setattr(m.ctl, "directory", tmp_path)
    monkeypatch.setattr(m, "quiescent", lambda: None)
    if fault == "missing":
        root.rmdir()
    elif fault == "empty":
        (root / "shutdown.json").write_bytes(b"")
    elif fault == "wrong":
        s.retain(root / "shutdown.json", dict(series=s.digest(trust)))
    calls = []

    def action(name):
        def step(pin):
            assert pin == s.digest(trust)
            calls.append(name)
            if fault == name:
                raise RuntimeError(name)
            return True

        return step

    stop = h.GenerationStop(
        s.digest(trust),
        block_starts=action("pause"),
        halt=action("stop"),
        verify=action("children"),
    )

    def tick():
        return h.deadline(
            trust,
            confirmation=s.digest(trust),
            now=203,
            stop=stop,
            review=lambda: action("review")(s.digest(trust)),
        )

    with pytest.raises((FileNotFoundError, ValueError, RuntimeError)):
        tick()
    assert calls[:2] == ["pause", "stop"]
    if fault == "review":
        assert tick() == "MANUAL_REVIEW"
        assert calls.count("review") == 1
    else:
        assert "review" not in calls
    if fault in ("pause", "children"):
        assert not (root / "shutdown.json").exists()


def test_stale_stop_does_not_target_another_generation(tmp_path):
    from scripts.ops.paper_evidence_v1 import handover as h

    trust = generation(tmp_path)
    stop = h.GenerationStop(
        "0" * 64, block_starts=pytest.fail, halt=pytest.fail, verify=pytest.fail
    )
    with pytest.raises(ValueError, match="GENERATION"):
        h.deadline(trust, confirmation=s.digest(trust), now=203, stop=stop, review=pytest.fail)


def test_unconfirmed_children_block_archive(tmp_path, monkeypatch):
    from scripts.ops.paper_evidence_v1 import handover as h

    trust = generation(tmp_path)
    monkeypatch.setattr(m.ctl, "directory", tmp_path)
    monkeypatch.setattr(m, "quiescent", lambda: None)
    stop = h.GenerationStop(
        s.digest(trust),
        block_starts=lambda pin: None,
        halt=lambda pin: None,
        verify=lambda pin: False,
    )
    with pytest.raises(ValueError, match="STOP_UNCONFIRMED"):
        h.deadline(trust, confirmation=s.digest(trust), now=203, stop=stop, review=pytest.fail)
    assert not (tmp_path / "series" / "shutdown.json").exists()


def test_unbound_stop_cannot_authorize_review(tmp_path, monkeypatch):
    from scripts.ops.paper_evidence_v1 import handover as h

    trust = generation(tmp_path)
    monkeypatch.setattr(m.ctl, "directory", tmp_path)
    monkeypatch.setattr(m, "quiescent", lambda: None)
    with pytest.raises(ValueError, match="GENERATION"):
        h.deadline(
            trust, confirmation=s.digest(trust), now=203, stop=lambda: False, review=pytest.fail
        )
    assert not (tmp_path / "series" / "shutdown.json").exists()


@pytest.mark.parametrize("now", [float("nan"), float("inf"), -1, True, None])
def test_bad_clock_stops_without_review(tmp_path, monkeypatch, now):
    from scripts.ops.paper_evidence_v1 import handover as h

    trust = generation(tmp_path)
    monkeypatch.setattr(m.ctl, "directory", tmp_path)
    monkeypatch.setattr(m, "quiescent", lambda: None)
    calls = []
    stop = h.GenerationStop(
        s.digest(trust),
        block_starts=lambda pin: calls.append("block"),
        halt=lambda pin: calls.append("stop"),
        verify=lambda pin: True,
    )
    with pytest.raises(ValueError, match="CLOCK"):
        h.deadline(trust, confirmation=s.digest(trust), now=now, stop=stop, review=pytest.fail)
    assert calls == ["block", "stop"]
    assert not (tmp_path / "series" / "shutdown.json").exists()


@pytest.mark.parametrize("failure", ["block", "halt"])
def test_failed_abort_retries_even_before_deadline(tmp_path, monkeypatch, failure):
    from scripts.ops.paper_evidence_v1 import handover as h

    trust = generation(tmp_path)
    monkeypatch.setattr(m.ctl, "directory", tmp_path)
    monkeypatch.setattr(m, "quiescent", lambda: None)
    calls = []

    def step(name):
        def run(pin):
            calls.append(name)
            return name != failure or calls.count(name) > 1

        return run

    stop = h.GenerationStop(
        s.digest(trust),
        block_starts=step("block"),
        halt=step("halt"),
        verify=step("verify"),
    )

    def tick(aborted):
        return h.deadline(
            trust,
            confirmation=s.digest(trust),
            now=190,
            stop=stop,
            review=pytest.fail,
            aborted=aborted,
        )

    with pytest.raises(ValueError, match="START_BLOCK_FAILED|HALT_FAILED"):
        tick(True)
    assert not (tmp_path / "series" / "shutdown.json").exists()
    assert tick(False) == "STOPPED"
    assert calls == ["block", "halt", "block", "halt", "verify"]


def test_too_short_even_with_valid_signatures(tmp_path):
    trust = generation(tmp_path)
    assert trust["batch"]["expires"] - trust["batch"]["opens"] == 196
    with pytest.raises(ValueError, match="SERIES_WINDOW"):
        c.verify(trust)
    with pytest.raises(ValueError, match="SERIES_WINDOW"):
        c.stage(tmp_path / "preview", trust, trust["package"], anchors=trust["keys"])
    assert not list((tmp_path / "preview").iterdir())


@pytest.mark.parametrize(
    "field,value",
    [
        ("startup", True),
        ("closeout", 0),
        ("stop_reserve", -1),
        ("stop_reserve", 61),
        ("startup", 192),
        ("closeout", 187),
        ("shadow", 7190),
        ("missing", None),
    ],
)
def test_signed_timing_bounds(tmp_path, field, value):
    def edit(trust):
        if field == "shadow":
            trust["shadow"]["4"]["duration"] = value
        elif field == "missing":
            del trust["timing"]
        else:
            trust["timing"][field] = value

    trust = generation(tmp_path, edit, short=False)
    with pytest.raises(ValueError, match="TIMING|SERIES_WINDOW"):
        c.stage(tmp_path / "preview", trust, trust["package"], anchors=trust["keys"])


@pytest.mark.parametrize(
    "times,ok",
    [
        ([103, 106, 109], True),
        ([103, 106, 109, 110], True),
        ([103, 106, 109, 110.01], True),
        ([103, 106, 109, 111], True),
        ([103, 106, 109, 111.01], False),
        ([103, 106, 110.01], False),
        ([103, 107, 109, 110.01], False),
        ([110.01], False),
        ([103, 106, 109, 110.02, 110.01], False),
        ([99, 103, 106, 109], False),
    ],
)
def test_signed_window_boundaries(times, ok):
    result = series.coverage(100, 50, 111, 61, times, hard=115, duration=10, gap=3)
    assert result["covered"] is ok


def test_overrun_never_extends_authority():
    def covered(times, *, end=111, mono=61, hard=115, arm="wait", dev=None):
        return series.paper_coverage(
            dict(duration=10, gap=3, expires=115, arm=arm, development=dev),
            dict(started_at=90, duration_seconds=hard - 90),
            99,
            dict(wall=100, mono=50),
            end,
            mono,
            times,
        )["covered"]

    times = [99, 103, 106, 109, 110.01]
    assert covered(times)
    assert c.paper_window(100, 10, times) == dict(
        start=100, end=110, count=3, first_booked=103, last_booked=109, after_window=1, max_gap=3
    )
    assert not covered(times, hard=110.5)
    assert not covered(times, mono=59.99)
    assert not covered(times, end=109.99)
    assert not covered(times, arm="before")
    assert not covered(times, dev="holdout")
    assert not covered([99, 103, 106, 110.01])
    for stamp in (False, float("nan"), float("inf"), 99):
        with pytest.raises(ValueError, match="BOOKINGS"):
            covered([*times, stamp])
