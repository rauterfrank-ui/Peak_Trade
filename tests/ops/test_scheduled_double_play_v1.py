"""Golden cash flows and split/recovery checks for offline Paper studies."""

from dataclasses import replace
import decimal
from decimal import Decimal as D

import pytest

from scripts.ops import scheduled_double_play_study_v1 as study
from src.experiments import scheduled_double_play_v1 as dp
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def point(n, mid, *, episode="open", old=1, target=-1, switch=False):
    book = PaperBookV1(bids=((D(mid) - 1, D(50)),), asks=((D(mid) + 1, D(50)),))
    p = dp.Point(
        decision=str(n),
        episode=episode,
        cycle=str(n),
        source="case",
        observed=n + 0.1,
        book_time=n,
        stamp=n + 0.1,
        deadline=900,
        mark=D(mid),
        distance=D(10),
        counter=D(10 if switch else 1),
        old=D(old),
        target=D(target),
        switched=switch,
        book=book,
        fee=D("0.001"),
        unit=D(1),
    )
    return replace(p, booked=p.cash(p.target - p.old)) if switch else p


def test_reversal_reprices_old_depth_with_one_fee():
    p = point(10, 100, old=-7, target=6, switch=True)
    book = replace(p.book, asks=((D(101), D(7)), (D(102), D(6))))
    p = replace(p, book=book, booked=-D(1319) * D("1.001"))
    end = point(71, 102, old=6, target=-6, episode="new")
    rows = dp.measure([p, end])
    w = rows[0]["windows"]["60"]
    assert D(w["exit_minus_hold"]) == D(14) * D("1.001")
    assert D(w["turn_minus_exit"]) == 6 * (D(101) * D(".999") - D(102) * D("1.001"))
    assert D(w["turn_minus_recorded"]) == 0
    assert D(w["exit_minus_hold"]) + D(w["turn_minus_exit"]) == D(w["turn_minus_hold"]) > 0
    assert dp.summary(rows)["60"]["EXIT_HELPED_ENTRY_HURT"] == 1
    with pytest.raises(ValueError, match="TURN_FILL"):
        dp.measure([replace(p, booked=p.booked * 2), end])


@pytest.mark.parametrize("sign", [1, -1])
def test_missed_later_and_no_profit(sign):
    a = point(10, 100, old=sign, target=-sign)
    end = point(71, 100 - 10 * sign, old=sign, target=-sign)
    before = dp.measure([a, end])[0]
    assert before["windows"]["60"]["label"] == "MISSED_IN_WINDOW"
    later = point(40, 100 - 5 * sign, old=sign, target=-sign, switch=True)
    nxt = point(71, 100 - 10 * sign, old=-sign, target=sign, episode="new")
    w = dp.measure([a, later, nxt])[0]
    assert w["windows"]["60"]["label"] == "LATER_TURN"
    assert w["features"] == before["features"]
    unchanged = dp.measure([a, point(71, 100, old=sign, target=-sign)])[0]
    assert unchanged["windows"]["60"]["label"] == "NO_ADVANTAGE"


def test_missing_windows_preserve_reason_and_clock():
    a, b = point(10, 100), point(71, 90)

    def status(p=a, q=b):
        return dp.measure([p, q])[0]["windows"]["60"]["status"]

    assert status(q=point(76, 80)) == "LATE"
    assert status(q=point(69, 80)) == "END"
    assert status(replace(a, deadline=50)) == "FUNDING_UNRESOLVED"
    assert status(replace(a, target=None, blocked=("RISK",))) == "BLOCKED"
    assert status(replace(a, book=replace(a.book, bids=((D(99), D(1)),)))) == "DEPTH"
    with pytest.raises(ValueError, match="TURN_INPUT"):
        status(replace(a, book_time=12))
    with pytest.raises(ValueError, match="TURN_CONTINUITY"):
        status(q=replace(b, episode="other"))
    with pytest.raises(ValueError, match="TURN_DUPLICATE"):
        dp.measure([a, a])


def batch(slot, offset):
    rows = dp.measure(
        [
            replace(point(n + offset, mid), deadline=offset + 900)
            for n, mid in ((10, 100), (11, 100), (71, 90))
        ]
    )
    return dict(
        rows=rows,
        slot=slot,
        projection=str(offset),
        scope=dict(revision="same"),
        session=f"scheduled-{slot}-s{slot}",
        completed=offset + 90,
        created=offset + 1,
    )


def test_freeze_validation_nonoverlap_and_tamper():
    dev = batch(2, 0)
    test = batch(5, 100)
    prior = study._record(dev, 100, None)
    assert dp.evaluate(test)["status"] == "NO_FROZEN_PLAN"
    check = dp.evaluate(test, prior)
    assert check["status"] == "SCORED" and "models" not in check
    assert check["scores"]["60/HOLD/LONG/MISSED_IN_WINDOW"]["n"] == 1
    assert check["scores"]["60/HOLD/LONG/MISSED_IN_WINDOW"]["conditional_brier_sum"] == 0
    with pytest.raises(ValueError, match="DEVELOPMENT_ONLY"):
        dp.fit(test)
    for conflict in [
        dict(frozen_at=101),
        dict(result={}),
        dict(batch=dict(dev, scope={})),
        dict(batch=dict(dev, projection=test["projection"])),
    ]:
        with pytest.raises(ValueError, match="TURN_SPLIT"):
            dp.evaluate(test, dict(prior, **conflict))


def test_restore_bound_development_and_validate_only(tmp_path, monkeypatch):
    from scripts.ops.scheduled_test_slots_v1.journal import Run

    store = tmp_path.resolve()
    # The validation cutoff must follow the actual publication on disk.
    origin = int(study.time.time()) - 90
    data = {2: batch(2, origin), 5: batch(5, origin + 100)}
    for value in data.values():
        value.update(attempt=1, open_tail_excluded=0, admission="mock")
        value["scope"] = dict(implementation="a" * 40)

    def replay(base, store, run, slot):
        assert run.id == slot
        return data[slot]

    monkeypatch.setattr(study, "_batch", replay)
    monkeypatch.setattr(
        study.bridge,
        "verify_receipt",
        lambda *args: [dict(session="scheduled-2-s2", digest="mock")],
    )
    monkeypatch.setattr(study.bridge, "_paths", lambda *args: None)
    import types

    now = types.SimpleNamespace(time=lambda: origin + 100)
    monkeypatch.setattr(study, "time", now)

    def call(slot):
        return study.supplement(
            None, store, None, Run(slot, "a" * 40, data[slot]["created"], 1), slot
        )

    assert call(2)["status"] == "DEVELOPMENT"
    now.time = lambda: origin + 200
    receipt = call(5)
    assert receipt["status"] == "SCORED" and receipt == call(5)
    data[2]["rows"][0]["source"] = "other"
    with pytest.raises(ValueError, match="TURN_PRIOR_CHANGED"):
        call(5)


def test_automatic_consumer_only_after_both_branches_verified(monkeypatch):
    from scripts.ops import admit_scheduled_learning_v1 as a
    from scripts.ops.scheduled_test_slots_v1.journal import Run

    run = Run(5, "a" * 40, 100, 1)
    monkeypatch.setattr(a, "checked_run", lambda *args: run)
    monkeypatch.setattr(
        a.review, "prepare", lambda *args: dict(slots={str(i): {} for i in [1, 2, 4, 5]})
    )
    monkeypatch.setattr(
        a,
        "_slot",
        lambda r, s, *args, **kw: [dict(status="RESEARCH_VERIFIED" if s in (2, 5) else "BLOCKED")],
    )

    def measure(*args):
        args[-1]["digest"] = "mock"
        return dict(status="OFFLINE_VERIFIED" if args[4] == 2 else "UNAVAILABLE")

    monkeypatch.setattr(study.bridge, "supplement", measure)
    monkeypatch.setattr(study.bridge, "_paths", lambda *args: None)
    monkeypatch.setattr(study.bridge, "verify_receipt", lambda *args: None)
    monkeypatch.setattr(study.bridge, "check_snapshot", lambda *args: None)
    calls = []

    def invoke(base, store, approval, r, s, admission, completion):
        calls.append(s)
        raise ValueError("TURN_SCOPE")

    monkeypatch.setattr(study, "supplement", invoke)
    result = a._series(run.sha, run.id, research=True)
    assert calls == [2]
    assert result["2"][0]["double_play_study"]["status"] == "UNAVAILABLE"
    assert result["2"][0]["economics_study"]["status"] == "OFFLINE_VERIFIED"
    assert result["2"][0]["status"] == "RESEARCH_VERIFIED"
    assert "double_play_study" not in result["5"][0]
    assert "double_play_study" not in a._series(run.sha, run.id)["2"][0]


def _series_fixture(tmp_path, monkeypatch):
    """Real journal, episode join, market windows and cold study files. No running receiver."""
    from types import SimpleNamespace
    from datetime import datetime, timezone
    import time
    import json
    from scripts.ops.scheduled_test_slots_v1 import journal
    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_ddo_v1 import (
        Slot2PaperDdoBuffer,
    )

    turn = study.turn
    state = tmp_path.resolve()
    store = state / "scheduled-learning-v1"
    base = state / "scheduled-test-slots-v1"
    base.mkdir()
    queue = journal.Journal(base / "receiver")
    queue.initialize(3600)
    t = int(time.time()) + 10
    sha = "a" * 40
    runs = {2: journal.Run(2, sha, t - 500, 1), 5: journal.Run(5, sha, t, 1)}
    monkeypatch.setattr(journal, "time", SimpleNamespace(time=lambda: t))
    queue.enqueue(runs[5], requested=[5])
    monkeypatch.setattr(turn, "STATE", state)
    monkeypatch.setattr(study.bridge, "_paths", lambda *a: None)
    profile = dict(
        repository_sha=sha,
        contract=dict(quote_currency="USD", contract_size="1"),
        binding=dict(instrument_id="X", venue_native_id="X-SWAP"),
    )
    contract = turn.contract(profile)
    batches = {}
    packets = {}
    captures = {}
    raw = {}
    markets = {}
    for slot, run in runs.items():
        name = run.session(slot)
        offset = run.created
        episodes, rows, points, switches = [], [], [], {}
        last = "first-" + name
        for i, mid in enumerate(([94, 100, 115] if slot == 2 else [90])):
            episode = name + str(i)
            start = offset + 10 + 80 * i
            sign = 1 if i % 2 == 0 else -1
            p = point(start, 100, episode=episode, switch=True, old=sign, target=-sign)
            p = replace(p, stamp=start + 0.4, deadline=offset + 900)
            q = point(start + 61, mid, episode=name + str(i + 1), old=-sign, target=sign)
            points += [p, replace(q, deadline=p.deadline)]
            ddo = dict(
                batch=dict(
                    switched=True,
                    regime="bear" if sign > 0 else "bull",
                    decision=p.decision,
                    context=dict(session=name, instrument="X-SWAP"),
                )
            )
            ddo["digest"] = turn.digest(ddo["batch"])
            market = SimpleNamespace(
                observed_unix=p.observed, trade_deadline=p.deadline, source_hashes={"book": episode}
            )
            raw[p.decision] = json.dumps(ddo).encode()
            markets[p.decision] = market
            switches[p.decision] = dict(
                packet=turn.packet(ddo, market), contract=contract, unit="1", retry=False
            )
            episodes.append(
                dict(
                    episode=episode,
                    source_digest=episode,
                    currency="USD",
                    execution=dict(
                        settlement_currency="USD", fee_model="linear", funding_model="fixed"
                    ),
                    fills=[dict(decision_id=last), dict(decision_id=p.decision)],
                )
            )
            rows.append(
                dict(
                    decision=last,
                    case=name + "/" + episode,
                    label=dict(episode=episode),
                    chain_digest="chain-" + episode,
                    learning_digest="learn-" + episode,
                    source=episode,
                    scope={},
                )
            )
            last = p.decision
        captures[slot] = (points, switches)
        packet = dict(
            identity=dict(slot=slot, session=name),
            revision=sha,
            instrument="X",
            native="X-SWAP",
            returned_at=offset + 300,
            source=dict(episodes=episodes),
        )
        projection = study.bridge.b.digest(packet)
        packets[slot] = dict(packet=packet, content_digest=projection)
        a = dict(
            slot=slot,
            session=name,
            revision=sha,
            created=offset,
            attempt=1,
            keys=[r["source"] for r in rows],
            completed=offset + 320,
            rows=rows,
            instrument="X",
            native="X-SWAP",
            b_projection=projection,
        )
        batches[slot] = a
        record = dict(
            schema="scheduled_economics_study.v1",
            action="HOLD",
            authority="NONE",
            productive_apply_authorized=False,
            independent_quality_proven=False,
            role=study.bridge.b.ROLES[slot],
            batch=a,
            frozen_at=offset + 330,
        )
        if slot == 2:
            record["previous"] = []
            prior = dict(session=name, digest=study.digest_v1(record))
        else:
            record["frozen_plan"] = prior
        study.publish_v1(study.bridge._binding_path(store, name), study.bridge._binding(record))
        study.publish_v1(store / name / study.bridge.NAME, record)

    def capture(root, p, *, switches_out):
        points, switches = captures[p["identity"]["slot"]]
        switches_out.update(switches)
        return points

    monkeypatch.setattr(study, "capture", capture)
    monkeypatch.setattr(study.bridge, "_projection", lambda run, slot: packets[slot])
    monkeypatch.setattr(study.bridge, "_batch", lambda store, run, slot, keys: batches[slot])
    monkeypatch.setattr(
        study,
        "forward_test",
        lambda work: dict(
            digest=work.parent.name,
            frozen_at=datetime.fromtimestamp(t - 190, tz=timezone.utc).isoformat(),
        ),
    )
    clock = SimpleNamespace(time=lambda: t - 100)
    monkeypatch.setattr(study, "time", clock)
    monkeypatch.setattr(
        turn, "time", SimpleNamespace(time_ns=lambda: int(D(str(clock.time())) * 10**9))
    )

    def call(slot):
        return study.supplement(base, store, None, runs[slot], slot)["turn_decision"]

    assert call(2)["counts"] == {"SHORT": 2, "LONG": 1}
    clock.time = lambda: t + 1
    root = queue.root / runs[5].session(5)
    directory = root / "slot5-ddo"
    directory.mkdir(parents=True)
    decision = captures[5][0][0].decision
    handoff = SimpleNamespace(
        root=root,
        directory=directory,
        lane="LANE_5",
        _context=lambda: {},
        _freeze=lambda *a: raw[decision],
        _store=lambda data: "stored",
    )
    buffer = Slot2PaperDdoBuffer(handoff, capacity=2)
    buffer.turn_observer = turn.Observer.open(handoff, profile)
    clock.time = lambda: t + 10.2
    cycle = SimpleNamespace(replay=SimpleNamespace(evidence=SimpleNamespace(decision_id=decision)))

    def offer():
        return buffer.offer(None, markets[decision], cycle, None)

    return SimpleNamespace(
        turn=turn,
        store=store,
        contract=contract,
        t=t,
        clock=clock,
        call=call,
        buffer=buffer,
        handoff=handoff,
        profile=profile,
        directory=directory,
        decision=decision,
        raw=raw,
        captures=captures,
        batches=batches,
        offer=offer,
    )


def test_regular_net_consumed_before_first_fill_and_replayed(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)
    assert s.offer()["status"] == "BUFFERED"
    observer = s.buffer.turn_observer
    original = observer.receipt.copy()
    assert original["choices"]["full"]["candidate"] == "CLOSE"
    assert original["choices"]["without_latest"]["candidate"] == "TURN"
    assert s.offer()["status"] == "BUFFERED" and observer.receipt == original
    path = s.directory / s.turn.WITNESS
    assert not path.exists()
    assert s.buffer.persist_one() == "stored"
    commitment = s.turn.digest(original)
    times = s.turn.witness_times(path, commitment)
    assert times and times[0] <= times[1]
    assert s.buffer.persist_one() == "stored"
    assert s.turn.witness_times(path, commitment) == times
    assert s.turn.Observer.open(s.handoff, s.profile) is None
    # Map the real file clocks into this fixture's future session.
    actual = s.turn.witness_times
    offset = original["read_ns"] + 1000000 - times[0]
    monkeypatch.setattr(
        s.turn, "witness_times", lambda p, h: tuple(t + offset for t in actual(p, h))
    )
    assert not (s.directory / s.turn.READ).exists()
    observer.save(s.directory)
    s.clock.time = lambda: s.t + 400
    for precision in (12, 40, 60):
        with decimal.localcontext() as caller:
            caller.prec = precision
            caller.rounding = decimal.ROUND_UP
            caller.capitals = 0
            caller.traps[decimal.Inexact] = True
            caller.clear_flags()
            before = repr(caller)
            replay = s.call(5)
            assert decimal.getcontext() is caller and repr(caller) == before
        assert replay == s.call(5)
    result = s.call(5)
    assert result == s.call(5) and result["changed"] is True and result["status"] == "CONSUMED"
    assert result["witness"]["sha256"] == commitment
    assert result["comparison"]["full"]["baseline"] == "TURN"
    # Short sale at 99, buyback at 95 or 116, fees charged on each leg.
    assert D(result["comparison"]["full"]["expected_quote"]) == (D("3.806") - D("17.215")) / 2
    assert D(result["comparison"]["without_latest"]["expected_quote"]) == D("3.806")
    assert D(result["outcome"]["turn_minus_exit"]) > 0  # outcome cannot turn CLOSE back into TURN
    samples = observer.model["arms"]["SHORT"]["samples"]
    assert samples[1]["entry"] == s.captures[2][0][2].decision
    assert samples[1]["learning"] == "learn-scheduled-2-s22"
    assert samples[1]["forward"] == "scheduled-2-s22"
    s.batches[2]["rows"][2]["learning_digest"] = "substitution"
    with pytest.raises(ValueError, match="TURN_A_CHANGED"):
        s.call(5)


def test_no_backfill_or_substitution(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)
    observer = s.buffer.turn_observer
    model = observer.model
    assert s.turn.latest(s.store, s.contract, model["frozen_at"]) is None
    assert s.turn.latest(s.store, dict(s.contract, revision="b" * 40), s.t) is None
    assert s.turn.latest(s.store, dict(s.contract, binding={}), s.t) is None
    with monkeypatch.context() as patch:
        patch.setattr(s.handoff, "lane", "LANE_2")
        assert s.turn.Observer.open(s.handoff, s.profile) is None
    (s.store / "PAUSE").touch()
    with pytest.raises(ValueError, match="TURN_STORE"):
        s.turn.Observer.open(s.handoff, s.profile)
    (s.store / "PAUSE").unlink()
    s.clock.time = lambda: s.t + 400
    assert s.call(5)["status"] == "MISSING_READ"
    assert observer.receipt is None


def test_missing_direction_and_empty_control_are_not_close(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)
    m = s.buffer.turn_observer.model
    selected = s.turn.choice(m, {"side": "LONG"}, version=s.turn.digest(m))
    assert selected["choices"]["full"]["candidate"] == "CLOSE"
    assert selected["choices"]["without_latest"] is None
    m["arms"]["LONG"]["full"]["expected_quote"] = "1E-12"
    with decimal.localcontext() as caller:
        caller.capitals = 0
        tiny = s.turn.choice(m, {"side": "LONG"}, version=s.turn.digest(m))
        assert tiny["choices"]["full"] == {"fraction": "1E-12", "candidate": "TURN"}
    m["arms"]["LONG"]["full"] = dict(status="NO_HISTORY", n=0)
    empty = s.turn.choice(m, {"side": "LONG"}, version=s.turn.digest(m))
    assert empty["choices"] == {"full": None, "without_latest": None}


def test_cold_replay_rejects_resealed_model(tmp_path, monkeypatch):
    import json

    s = _series_fixture(tmp_path, monkeypatch)
    path = s.store / "scheduled-2-s2" / s.turn.MODEL
    body = study.bridge._read(path)
    body["arms"]["SHORT"]["full"]["expected_quote"] = "0.5"
    path.write_text(json.dumps(dict(body=body, sha256=s.turn.digest(body))))
    s.clock.time = lambda: s.t + 1
    with pytest.raises(ValueError, match="TURN_NET_CHANGED"):
        s.turn.Observer.open(s.handoff, s.profile)
    s.clock.time = lambda: s.t + 10.2
    assert s.offer()["status"] == "BUFFERED"
    assert s.buffer.turn_observer is None
    assert s.buffer.persist_one() == "stored"
    assert not (s.directory / s.turn.READ).exists()
    assert not (s.directory / s.turn.WITNESS).exists()
    s.clock.time = lambda: s.t + 400
    with pytest.raises(ValueError, match="TURN_NET_CHANGED"):
        s.call(5)


@pytest.mark.parametrize("error", ["time", "book", "choice", "model", "retry", "capture"])
def test_changed_read_is_never_consumption(tmp_path, monkeypatch, error):
    s = _series_fixture(tmp_path, monkeypatch)
    observer = s.buffer.turn_observer
    if error == "capture":
        s.raw[s.decision] = b"broken"
        assert s.offer()["status"] == "BUFFERED" and s.buffer.turn_observer is None
        return
    assert s.offer()["status"] == "BUFFERED"
    r = observer.receipt
    if error == "time":
        r["read_ns"] = (s.t + 10) * 10**9 + 400000000
    elif error == "book":
        r["packet"]["book"] = "wrong"
    elif error == "choice":
        r["choices"]["full"]["candidate"] = "TURN"
    elif error == "model":
        r["model"] = "substitute"
    elif error == "retry":
        s.captures[5][1][s.decision]["retry"] = True
    observer.save(s.directory)
    s.clock.time = lambda: s.t + 400
    if error == "retry":
        assert s.call(5)["status"] == "EXCLUDED_RETRY"
    else:
        with pytest.raises(ValueError, match="TURN_READ_(CLOCK|CHANGED)"):
            s.call(5)


def test_reconstructed_read_without_offer_is_not_consumed(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)
    obs = s.buffer.turn_observer
    s.clock.time = lambda: s.t + 400
    packet = s.captures[5][1][s.decision]["packet"]
    obs.receipt = dict(
        **s.turn.choice(obs.model, packet, version=obs.version),
        loaded_ns=(s.t + 1) * 10**9,
        read_ns=(s.t + 10) * 10**9 + 200000000,
    )
    obs.save(s.directory)
    assert s.buffer.persist_one() is None
    result = s.call(5)
    assert result == s.call(5)
    assert result["status"] == "UNVERIFIED_READ" and result["reason"] == "MISSING_WITNESS"
    assert "comparison" not in result


@pytest.mark.parametrize("offset", [-200000001, 0, 1])
def test_witness_must_follow_read_and_precede_fill(tmp_path, monkeypatch, offset):
    s = _series_fixture(tmp_path, monkeypatch)
    assert s.offer()["status"] == "BUFFERED"
    assert s.buffer.persist_one() == "stored"
    s.buffer.turn_observer.save(s.directory)
    t = (s.t + 10) * 10**9 + 400000000 + offset
    monkeypatch.setattr(s.turn, "witness_times", lambda *args: (t, t))
    s.clock.time = lambda: s.t + 400
    result = s.call(5)
    assert result["status"] == "UNVERIFIED_READ" and result["reason"] == "WITNESS_CLOCK"


def test_witness_is_bound_at_offer_not_save(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)
    assert s.offer()["status"] == "BUFFERED"
    obs = s.buffer.turn_observer
    obs.receipt["read_ns"] += 1
    assert s.buffer.persist_one() == "stored"
    obs.save(s.directory)
    s.clock.time = lambda: s.t + 400
    with pytest.raises(ValueError, match="TURN_WITNESS_CHANGED"):
        s.call(5)


def test_partial_witness_never_replaced_or_retried(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)
    assert s.offer()["status"] == "BUFFERED"
    path = s.directory / s.turn.WITNESS
    path.write_bytes(b"partial")

    def fail(raw):
        raise OSError("DDO")

    s.handoff._store = fail
    with pytest.raises(OSError, match="DDO"):
        s.buffer.persist_one()
    assert path.read_bytes() == b"partial"
    path.unlink()
    s.handoff._store = lambda raw: "stored"
    assert s.buffer.persist_one() == "stored" and not path.exists()


def test_witness_rejects_relinks_and_retimestamping(tmp_path):
    import os
    import time

    directory = tmp_path.resolve()
    path = directory / study.turn.WITNESS
    commitment = "a" * 64
    study.turn.witness(directory, (study.turn.witness_target(directory), commitment))
    modified, changed = study.turn.witness_times(path, commitment)
    assert modified <= changed <= time.time_ns()
    cutoff = changed - 500000000
    os.utime(path, ns=(modified - 10**9, modified - 10**9))
    mtime, ctime = study.turn.witness_times(path, commitment)
    assert mtime < cutoff <= ctime
    alias = directory / "alias"
    alias.hardlink_to(path)
    with pytest.raises(ValueError, match="TURN_WITNESS_PATH"):
        study.turn.witness_times(path, commitment)
    path.unlink()
    path.symlink_to(alias)
    with pytest.raises(ValueError, match="TURN_WITNESS_PATH"):
        study.turn.witness_times(path, commitment)


def test_real_file_clock_cannot_be_backfilled_by_setting_mtime(tmp_path, monkeypatch):
    import os
    import time

    s = _series_fixture(tmp_path, monkeypatch)
    model = s.buffer.turn_observer.model
    start = int(time.time()) - 4
    packet = dict(s.captures[5][1][s.decision]["packet"], observed=start + 1)
    receipt = dict(
        **s.turn.choice(model, packet, version=s.turn.digest(model)),
        loaded_ns=start * 10**9,
        read_ns=(start + 2) * 10**9,
    )
    path = s.directory / s.turn.WITNESS
    batch = dict(created=start, scope=dict(currency="USD"))
    evidence = dict(retry=False, packet=packet, unit="1")
    row = dict(observed=packet["observed"], mark="100", target="-1", windows={"60": {}})

    def compare(stamp):
        return study._compare(batch, dict(row, stamp=stamp), evidence, model, receipt, path)

    s.turn.witness(s.directory, (s.turn.witness_target(s.directory), s.turn.digest(receipt)))
    assert compare(time.time() + 1)["status"] == "CONSUMED"
    # Same claimed read, but the original fill happened before file creation.
    cutoff = start + 3
    assert compare(cutoff)["reason"] == "WITNESS_CLOCK"
    stamp = receipt["read_ns"] + 1000000
    os.utime(path, ns=(stamp, stamp))
    assert compare(cutoff)["reason"] == "WITNESS_CLOCK"


def test_replaced_witness_directory_gets_no_write(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)
    assert s.offer()["status"] == "BUFFERED"
    s.directory.rename(s.directory.with_name("prior"))
    s.directory.mkdir()
    assert s.buffer.persist_one() == "stored"
    assert not (s.directory / s.turn.WITNESS).exists()


@pytest.mark.parametrize("target", ["model", "plan"])
def test_late_publication_with_old_mtime_is_not_a_prior(tmp_path, monkeypatch, target):
    import os
    import time

    s = _series_fixture(tmp_path, monkeypatch)
    model = target == "model"
    path = s.store / "scheduled-2-s2" / (s.turn.MODEL if model else study.NAME)
    # Retain a pre-cutoff modification time while publishing after the cutoff.
    cutoff = int(time.time()) - 1
    assert s.buffer.turn_observer.model["frozen_at"] < cutoff
    staging = path.with_suffix(".prepared")
    path.rename(staging)
    os.utime(staging, ns=((cutoff - 1) * 10**9,) * 2)
    os.link(staging, path)
    staging.unlink()
    assert path.stat().st_mtime_ns < cutoff * 10**9 <= path.stat().st_ctime_ns
    s.clock.time = lambda: s.t + 400
    base = s.handoff.root.parent.parent
    batch = study._batch(base, s.store, study.Run(5, "a" * 40, s.t, 1), 5)
    with pytest.raises(ValueError, match="TURN_MODEL_CLOCK" if model else "TURN_PLAN_CLOCK"):
        if model:
            s.turn.latest(s.store, s.contract, cutoff)
        else:
            study._prior(base, s.store, dict(batch, created=cutoff))


@pytest.mark.parametrize("target", ["model", "plan"])
def test_publication_requires_stable_identity_and_strict_cutoff(tmp_path, monkeypatch, target):
    import json
    import shutil

    s = _series_fixture(tmp_path, monkeypatch)
    path = s.store / "scheduled-2-s2" / (s.turn.MODEL if target == "model" else study.NAME)
    body = study.bridge._read(path)
    cutoff = max(path.stat().st_ctime_ns, path.parent.stat().st_ctime_ns)
    check = s.turn.require_publication
    check(path, body, cutoff + 1, "CLOCK")
    with pytest.raises(ValueError, match="CLOCK"):
        check(path, body, cutoff, "CLOCK")
    with pytest.raises(ValueError, match="CLOCK"):
        check(path, dict(body, frozen_at=1), cutoff + 1, "CLOCK")

    # The new inode has identical bytes, a matching mtime and ample time to qualify.
    replacement = path.with_suffix(".replacement")
    shutil.copy2(path, replacement)
    load = json.load

    def swap(stream):
        packet = load(stream)
        replacement.replace(path)
        return packet

    monkeypatch.setattr(json, "load", swap)
    with pytest.raises(ValueError, match="CLOCK"):
        check(path, body, s.t * 10**9, "CLOCK")


def test_recheck_binds_the_model_source_plan_even_on_replay(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)
    base = s.handoff.root.parent.parent
    s.clock.time = lambda: s.t + 400
    batch = study._batch(base, s.store, study.Run(5, "a" * 40, s.t, 1), 5)
    model = s.buffer.turn_observer.model
    study._recheck(base, s.store, model, batch)
    with pytest.raises(ValueError, match="TURN_PLAN_CLOCK"):
        study._recheck(base, s.store, model, dict(batch, created=s.t - 30))


@pytest.mark.parametrize(
    "offset, accepted",
    [(-300_000_001, False), (-300_000_000, True), (-1, True), (0, False), (1, False)],
)
def test_read_nanoseconds_survive_choice_and_replay(tmp_path, monkeypatch, offset, accepted):
    s = _series_fixture(tmp_path, monkeypatch)
    fill = (s.t + 10) * 10**9 + 400_000_000
    read = fill + offset
    monkeypatch.setattr(s.turn.time, "time_ns", lambda: read)
    observer = s.buffer.turn_observer
    assert s.offer()["status"] == "BUFFERED"
    assert s.buffer.persist_one() == "stored"
    if offset < -300_000_000:
        assert s.buffer.turn_observer is None and observer.receipt is None
        assert not (s.directory / s.turn.WITNESS).exists()
        assert not (s.directory / s.turn.READ).exists()
        # A legacy receipt can still reach replay independently of the observer.
        packet = s.captures[5][1][s.decision]["packet"]
        receipt = dict(
            **s.turn.choice(observer.model, packet, version=observer.version),
            loaded_ns=observer.loaded_ns,
            read_ns=read,
        )
        study.publish_v1(s.directory / s.turn.READ, receipt)
    else:
        observer.save(s.directory)
    actual = s.turn.witness_times

    def witness(path, commitment):
        # Check the real file, then place both clocks at the simulated read.
        assert actual(path, commitment) is not None
        return read, read

    monkeypatch.setattr(s.turn, "witness_times", witness)
    s.clock.time = lambda: s.t + 400
    if not accepted:
        with pytest.raises(ValueError, match="TURN_READ_CLOCK"):
            s.call(5)
        return
    compare = study.reopening.compare_choice

    def checked(case, *, forecast):
        clocks = (
            forecast["training_known_at"],
            case["packet"]["observed"],
            forecast["frozen_at"],
            case["fill_cutoff"],
            case["packet"]["funding_deadline"],
        )
        assert all(type(t) is int for t in clocks)
        assert clocks == ((s.t - 100) * 10**9, fill - 300_000_000, read, fill, (s.t + 900) * 10**9)
        return compare(case, forecast=forecast)

    monkeypatch.setattr(study.reopening, "compare_choice", checked)
    result = s.call(5)
    assert result == s.call(5) and result["status"] == "CONSUMED"
    assert result["comparison"]["full"]["candidate"] == "CLOSE"
    assert result["comparison"]["without_latest"]["candidate"] == "TURN"
    saved = study.bridge._read(s.store / "scheduled-5-s5" / "turn-comparison-60-v1.json")
    assert saved["receipt"] == observer.receipt
    assert saved["receipt"]["read_ns"] == read
    assert saved["receipt"]["packet"]["observed"] == s.t + 10.1


def test_unix_ns_is_exact_independent_of_decimal_precision():
    from decimal import localcontext

    with localcontext() as ctx:
        ctx.prec = 6
        assert study._unix_ns(1_797_684_904.4) == 1_797_684_904_400_000_000
        assert study._unix_ns(1e-9) == 1
        for invalid in (True, "1", 0, -1, float("nan"), float("inf"), 1e-10):
            with pytest.raises(ValueError, match="TURN_READ_CLOCK"):
                study._unix_ns(invalid)


@pytest.mark.parametrize("restore", [False, True])
def test_late_session_directory_blocks_model_plan_and_recheck(tmp_path, monkeypatch, restore):
    import time

    s = _series_fixture(tmp_path, monkeypatch)
    base = s.handoff.root.parent.parent
    s.clock.time = lambda: s.t + 400
    batch = study._batch(base, s.store, study.Run(5, "a" * 40, s.t, 1), 5)
    model = s.buffer.turn_observer.model
    session = s.store / "scheduled-2-s2"
    staged = session.with_name("staged")
    if restore:
        session.rename(staged)
    else:
        staged.mkdir()
        for name in (study.NAME, s.turn.MODEL):
            study.publish_v1(staged / name, study.bridge._read(session / name))
        session.rename(session.with_name("other"))
    time.sleep(0.01)
    cutoff = time.time()
    assert s.turn.latest(s.store, s.contract, cutoff) is None
    time.sleep(0.01)
    staged.rename(session)
    assert (
        max((session / n).stat().st_ctime_ns for n in (study.NAME, s.turn.MODEL)) < cutoff * 10**9
    )
    assert session.stat().st_ctime_ns > cutoff * 10**9
    for _ in range(2):
        with pytest.raises(ValueError, match="TURN_MODEL_CLOCK"):
            s.turn.latest(s.store, s.contract, cutoff)
        with pytest.raises(ValueError, match="TURN_PLAN_CLOCK"):
            study._prior(base, s.store, dict(batch, created=cutoff))
        with pytest.raises(ValueError, match="TURN_PLAN_CLOCK"):
            study._recheck(base, s.store, model, dict(batch, created=cutoff))


@pytest.mark.parametrize("move_store", [False, True])
def test_directory_moved_away_and_back_during_publication_check(tmp_path, monkeypatch, move_store):
    import json
    import time

    s = _series_fixture(tmp_path, monkeypatch)
    session = s.store / "scheduled-2-s2"
    path = session / s.turn.MODEL
    body = study.bridge._read(path)
    load = json.load

    def move(stream):
        packet = load(stream)
        time.sleep(0.01)
        target = s.store if move_store else session
        target.rename(target.with_name("away")).rename(target)
        return packet

    monkeypatch.setattr(json, "load", move)
    with pytest.raises(ValueError, match="TURN_MODEL_CLOCK"):
        s.turn.require_publication(path, body, s.t * 10**9, "TURN_MODEL_CLOCK")


@pytest.mark.parametrize("restore", [False, True])
def test_late_store_blocks_model_plan_and_recheck(tmp_path, monkeypatch, restore):
    import time

    s = _series_fixture(tmp_path, monkeypatch)
    base = s.handoff.root.parent.parent
    s.clock.time = lambda: s.t + 400
    batch = study._batch(base, s.store, study.Run(5, "a" * 40, s.t, 1), 5)
    model = s.buffer.turn_observer.model
    store = s.store if restore else s.store.with_name("first-publication")
    session = s.store / "scheduled-2-s2"
    original = session.stat().st_ctime_ns
    staged = s.store.rename(s.store.with_name("staged"))
    time.sleep(0.01)
    cutoff = time.time()
    assert s.turn.latest(store, s.contract, cutoff) is None
    time.sleep(0.01)
    staged.rename(store)
    assert (store / session.name).stat().st_ctime_ns == original
    assert original < cutoff * 10**9 < store.stat().st_ctime_ns
    for _ in range(2):
        with pytest.raises(ValueError, match="TURN_MODEL_CLOCK"):
            s.turn.latest(store, s.contract, cutoff)
        with pytest.raises(ValueError, match="TURN_PLAN_CLOCK"):
            study._prior(base, store, dict(batch, created=cutoff))
        with pytest.raises(ValueError, match="TURN_PLAN_CLOCK"):
            study._recheck(base, store, model, dict(batch, created=cutoff))


def test_store_publication_requires_one_pre_cutoff_directory_clock(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)
    store = s.store
    path = store / "scheduled-2-s2" / s.turn.MODEL
    body = study.bridge._read(path)
    check = s.turn.require_publication
    store.rename(store.with_name("away")).rename(store)
    cutoff = min(store.stat().st_ctime_ns, store.parent.stat().st_ctime_ns)
    with pytest.raises(ValueError, match="CLOCK"):
        check(path, body, cutoff, "CLOCK")
    after = max(store.stat().st_ctime_ns, store.parent.stat().st_ctime_ns) + 1
    check(path, body, after, "CLOCK")
    (store.parent / "other-store").mkdir()
    check(path, body, after, "CLOCK")
    (store / "other-session").mkdir()
    with pytest.raises(ValueError, match="CLOCK"):
        check(path, body, after, "CLOCK")


@pytest.mark.parametrize("session", ["scheduled-2-s2", "scheduled-5-s5"])
def test_direct_paper_reader_requires_economic_binding(tmp_path, monkeypatch, session):
    s = _series_fixture(tmp_path, monkeypatch)
    s.clock.time = lambda: s.t + 400
    pin = study.bridge._binding_path(s.store, session)
    pin.unlink()
    with pytest.raises(ValueError, match="STUDY_(BINDING_MISSING|RECEIPT_CHANGED)"):
        s.call(5)
    assert not (s.store / "scheduled-5-s5" / study.NAME).exists()


@pytest.mark.parametrize("source", ["scheduled-2-s2", "scheduled-5-s5"])
@pytest.mark.parametrize("edge", ["study", "comparison", "readback"])
def test_lost_economic_pin_blocks_paper_publication(tmp_path, monkeypatch, source, edge):
    s = _series_fixture(tmp_path, monkeypatch)
    assert s.offer()["status"] == "BUFFERED"
    assert s.buffer.persist_one() == "stored"
    observer = s.buffer.turn_observer
    actual = s.turn.witness_times
    stamp = actual(s.directory / s.turn.WITNESS, s.turn.digest(observer.receipt))[0]
    offset = observer.receipt["read_ns"] + 1000000 - stamp
    monkeypatch.setattr(
        s.turn, "witness_times", lambda p, h: tuple(t + offset for t in actual(p, h))
    )
    observer.save(s.directory)
    s.clock.time = lambda: s.t + 400
    pin = study.bridge._binding_path(s.store, source)
    session = s.store / "scheduled-5-s5"
    plan = session / study.NAME
    comparison = session / "turn-comparison-60-v1.json"
    publish = study.publish_v1

    def interrupt(path, body, **kwargs):
        if path == comparison:
            assert body["result"]["status"] == "CONSUMED"
        if (edge == "study" and path == plan) or (edge == "comparison" and path == comparison):
            pin.unlink()
        publish(path, body, **kwargs)
        if edge == "readback" and path == comparison:
            pin.unlink()

    monkeypatch.setattr(study, "publish_v1", interrupt)
    for _ in range(2):
        with pytest.raises(ValueError, match="STUDY_(BINDING_MISSING|RECEIPT_CHANGED)"):
            s.call(5)
        assert not pin.exists()
        assert plan.exists() == (edge != "study")
        assert comparison.exists() == (edge == "readback")


def test_development_model_rechecks_binding_after_staging(tmp_path, monkeypatch):
    store = tmp_path.resolve() / "scheduled-learning-v1"
    session = store / "scheduled-2-s2"
    pin = study.bridge._binding_path(store, session.name)
    publish = study.bridge.packets.publish_v1

    def interrupt(path, body):
        publish(path, body)
        if path.name == study.turn.MODEL:
            assert path.parent.parent == session and path.is_file()
            pin.unlink()

    monkeypatch.setattr(study.bridge.packets, "publish_v1", interrupt)
    with pytest.raises(ValueError, match="STUDY_RECEIPT_CHANGED"):
        _series_fixture(tmp_path, monkeypatch)
    assert (session / study.NAME).is_file()
    assert not (session / study.turn.MODEL).exists()
    assert not list(session.glob(".prepared-*"))


def _witnessed_series(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)
    assert s.offer()["status"] == "BUFFERED" and s.buffer.persist_one() == "stored"
    observer = s.buffer.turn_observer
    actual = s.turn.witness_times
    stamp = actual(s.directory / s.turn.WITNESS, s.turn.digest(observer.receipt))[0]
    offset = observer.receipt["read_ns"] + 1000000 - stamp

    def times(path, digest):
        pair = actual(path, digest)
        return tuple(t + offset for t in pair) if pair else None

    monkeypatch.setattr(s.turn, "witness_times", times)
    observer.save(s.directory)
    s.clock.time = lambda: s.t + 400
    return s


def _paper_poll(s, tmp_path, monkeypatch):
    from tests.ops import test_scheduled_learning_economics_v1 as economics

    a = economics.a
    run = study.Run(5, "a" * 40, s.t, 1)
    real_paper = study.supplement
    poll, slots, progress, done = economics._pending_poll(s, monkeypatch, run, 5)
    monkeypatch.setattr(study, "supplement", real_paper)
    monkeypatch.setattr(a, "BASE", tmp_path.resolve() / "scheduled-test-slots-v1")
    slots["3"]["status"] = "TESTNET_DIAGNOSTIC"

    def measure(base, store, approval, r, slot, item, results, receipt):
        digest = study.digest_v1(study.bridge._bound_study(store, r.session(slot)))
        study.bridge.verify_receipt(store, r, slot, digest, completion=receipt)
        return dict(status="OFFLINE_VERIFIED")

    monkeypatch.setattr(study.bridge, "supplement", measure)
    return a, run, poll, slots, progress, done


@pytest.mark.parametrize(
    "target", ["control", "study", "read", "witness", "comparison", "replacement", "binding"]
)
@pytest.mark.parametrize("late", [False, True])
def test_paper_publications_survive_until_poll_completion(tmp_path, monkeypatch, target, late):
    from scripts.ops import paper_clock_feedback_v1 as clock

    s = _witnessed_series(tmp_path, monkeypatch)
    a, run, poll, _, progress, done = _paper_poll(s, tmp_path, monkeypatch)
    session = s.store / run.session(5)
    comparison = session / "turn-comparison-60-v1.json"
    files = dict(
        study=session / study.NAME,
        read=s.directory / s.turn.READ,
        witness=s.directory / s.turn.WITNESS,
        comparison=comparison,
        replacement=comparison,
        binding=study._binding_path(s.store, session.name),
    )
    interrupted = False

    def interrupt():
        nonlocal interrupted
        if interrupted:
            return
        assert study.bridge._read(comparison)["result"]["status"] == "CONSUMED"
        interrupted = True
        if target != "control":
            path = files[target]
            path.rename(tmp_path / "lost")
            if target == "replacement":
                path.write_bytes((tmp_path / "lost").read_bytes())

    finished = a._finished

    def final(key, rows, **kwargs):
        if key == "3":
            interrupt()
        return finished(key, rows, **kwargs)

    if late:
        monkeypatch.setattr(a, "_finished", final)
    else:
        monkeypatch.setattr(clock, "supplement", lambda *args, **kwargs: interrupt())
    row = poll()
    assert interrupted and row["economics_study"]["status"] == "OFFLINE_VERIFIED"
    if target == "control":
        assert done == {run.id} and not progress
        assert row["double_play_study"]["turn_decision"]["status"] == "CONSUMED"
        return
    assert row["double_play_study"]["status"] == "UNAVAILABLE"
    assert not done and "5" not in progress[run.id]
    assert poll()["double_play_study"]["status"] == "UNAVAILABLE" and not done
    assert files[target].exists() == (target == "replacement")


@pytest.mark.parametrize("filename", [study.NAME, study.turn.MODEL])
def test_development_completion_requires_both_paper_files(tmp_path, monkeypatch, filename):
    from scripts.ops import admit_scheduled_learning_v1 as a

    s = _series_fixture(tmp_path, monkeypatch)
    run = study.Run(2, "a" * 40, s.t - 500, 1)
    session = run.session(2)
    base = tmp_path.resolve() / "scheduled-test-slots-v1"
    monkeypatch.setattr(a, "BASE", base)
    monkeypatch.setattr(a, "STORE", s.store)
    current = study.bridge._bound_study(s.store, session)
    receipt = {}
    study.bridge.verify_receipt(s.store, run, 2, study.digest_v1(current), completion=receipt)
    result = study.supplement(base, s.store, None, run, 2, receipt["digest"], receipt)
    assert result["turn_decision"]["status"] == "FROZEN"
    rows = [
        dict(
            status="RESEARCH_VERIFIED",
            economics_study=dict(status="OFFLINE_VERIFIED"),
            double_play_study=result,
        )
    ]
    assert a._verify_study(run, "2", rows, {session: receipt})
    (s.store / session / filename).unlink()
    assert not a._verify_study(run, "2", rows, {session: receipt})
    assert rows[0]["double_play_study"]["status"] == "UNAVAILABLE"
    assert not a._finished("2", rows, research=True)


@pytest.mark.parametrize("edge", ["study", "comparison", "readback"])
@pytest.mark.parametrize("target", ["study", "read", "witness", "binding"])
def test_first_paper_publication_pins_inputs_before_either_link(
    tmp_path, monkeypatch, edge, target
):
    s = _witnessed_series(tmp_path, monkeypatch)
    session = s.store / "scheduled-5-s5"
    plan = session / study.NAME
    comparison = session / study.COMPARISON
    pin = study._binding_path(s.store, session.name)
    files = dict(
        study=plan,
        read=s.directory / s.turn.READ,
        witness=s.directory / s.turn.WITNESS,
        binding=pin,
    )
    publish = study.publish_v1
    lost = tmp_path / "lost"

    def interrupt(path, body, **kwargs):
        if path == plan:
            bound = study.bridge._read(pin)
            assert bound["study"] == study.digest_v1(body) and bound["decision"]
        if path == comparison:
            assert body["result"]["status"] == "CONSUMED"
            assert study.bridge._read(pin)["decision"] == study.digest_v1(body)
        if edge == "study" and path == plan and target != "study":
            files[target].rename(lost)
        if edge == "comparison" and path == comparison:
            files[target].rename(lost)
        publish(path, body, **kwargs)
        if (edge == "readback" and path == comparison) or (
            edge == "study" and path == plan and target == "study"
        ):
            files[target].rename(lost)

    with monkeypatch.context() as patch:
        patch.setattr(study, "publish_v1", interrupt)
        with pytest.raises(
            ValueError, match="TURN_READ_CHANGED|UNBOUND_SOURCE_FILE|TURN_RECEIPT_CHANGED"
        ):
            s.call(5)
    assert lost.is_file() and not files[target].exists()
    assert comparison.exists() == (edge == "readback")
    s.clock.time = lambda: s.t + 401
    for _ in range(2):
        with pytest.raises(ValueError, match="TURN_RECEIPT_CHANGED"):
            s.call(5)
        assert not files[target].exists() and comparison.exists() == (edge == "readback")


@pytest.mark.parametrize("loss", ["control", "plan", "read", "witness", "pin", "comparison"])
def test_cold_paper_replay_never_replaces_publications(tmp_path, monkeypatch, loss):
    s = _witnessed_series(tmp_path, monkeypatch)
    session = s.store / "scheduled-5-s5"
    plan = session / study.NAME
    comparison = session / study.COMPARISON
    pin = study._binding_path(s.store, session.name)
    original = s.call(5)
    assert original["status"] == "CONSUMED"
    files = dict(
        plan=plan,
        read=s.directory / s.turn.READ,
        witness=s.directory / s.turn.WITNESS,
        pin=pin,
        comparison=comparison,
    )
    if loss != "control":
        comparison.unlink()
        if loss != "comparison":
            files[loss].unlink()
        if loss == "pin":
            plan.unlink()
    before = {p: p.stat().st_ctime_ns for p in files.values() if p.exists()}
    s.clock.time = lambda: s.t + 500
    monkeypatch.setattr(study, "publish_v1", lambda *a, **kw: pytest.fail("cold replay wrote"))
    if loss == "control":
        assert s.call(5) == original
    else:
        with pytest.raises(ValueError, match="TURN_RECEIPT_CHANGED"):
            s.call(5)
    assert before == {p: p.stat().st_ctime_ns for p in files.values() if p.exists()}


@pytest.mark.parametrize("target", [study.NAME, study.turn.MODEL, "binding"])
def test_lost_development_cannot_be_refrozen_or_ignored(tmp_path, monkeypatch, target):
    s = _series_fixture(tmp_path, monkeypatch)
    session = s.store / "scheduled-2-s2"
    path = study._binding_path(s.store, session.name) if target == "binding" else session / target
    path.unlink()
    s.clock.time = lambda: s.t + 400
    for slot in (2, 5):
        with pytest.raises(ValueError, match="TURN_RECEIPT_CHANGED|TURN_NET_CHANGED"):
            s.call(slot)
        assert not path.exists()
    assert not (s.store / "scheduled-5-s5" / study.NAME).exists()


@pytest.mark.parametrize("change", ["freeze", "read", "binding", "attempt_type"])
def test_cold_paper_replay_rejects_resealed_outputs(tmp_path, monkeypatch, change):
    s = _witnessed_series(tmp_path, monkeypatch)
    assert s.call(5)["status"] == "CONSUMED"
    session = s.store / "scheduled-5-s5"
    plan = session / study.NAME
    comparison = session / study.COMPARISON
    pin = study._binding_path(s.store, session.name)

    def replace_packet(path, body):
        path.unlink()
        study.publish_v1(path, body)

    s.clock.time = lambda: s.t + 401
    result = study.bridge._read(comparison)
    if change == "attempt_type":
        record = study.bridge._read(plan)
        assert record["batch"]["attempt"] == 1
        record["batch"]["attempt"] = True
        replace_packet(plan, record)
    elif change == "freeze":
        record = dict(study.bridge._read(plan), frozen_at=s.clock.time())
        replace_packet(plan, record)
        replace_packet(comparison, dict(result, study=study.digest_v1(record)))
    elif change == "read":
        (s.directory / s.turn.READ).unlink()
        replace_packet(comparison, dict(result, receipt=None, result=dict(status="MISSING_READ")))
    else:
        replace_packet(pin, dict(study.bridge._read(pin), prior=None))
    with pytest.raises(ValueError, match="TURN_RECEIPT_CHANGED"):
        s.call(5)


def test_receipt_must_still_match_its_commitment_before_first_study(tmp_path, monkeypatch):
    s = _witnessed_series(tmp_path, monkeypatch)
    session = s.store / "scheduled-5-s5"
    pin = study._binding_path(s.store, session.name)
    read = s.directory / s.turn.READ
    publish = study.publish_v1

    def change_after_binding(path, body, **kwargs):
        publish(path, body, **kwargs)
        if path == pin:
            receipt = study.bridge._read(read)
            packet = receipt["packet"]
            deadline = packet["funding_deadline"]
            packet["funding_deadline"] = (
                int(deadline) if isinstance(deadline, float) else float(deadline)
            )
            assert packet["funding_deadline"] == deadline
            read.unlink()
            publish(read, receipt)

    monkeypatch.setattr(study, "publish_v1", change_after_binding)
    with pytest.raises(ValueError, match="TURN_READ_CHANGED"):
        s.call(5)
    assert pin.exists() and not (session / study.NAME).exists()


@pytest.mark.parametrize(
    "target", ["paper", "study", "economics", "binding", "model", "pause", "memory"]
)
def test_observer_requires_bound_publications_at_choice(tmp_path, monkeypatch, target):
    s = _series_fixture(tmp_path, monkeypatch)
    observer = s.buffer.turn_observer
    root = s.store / "scheduled-2-s2"
    paths = dict(
        paper=study._binding_path(s.store, root.name),
        study=root / study.NAME,
        economics=root / study.bridge.NAME,
        binding=study.bridge._binding_path(s.store, root.name),
        model=root / s.turn.MODEL,
    )
    if target == "memory":
        observer.model["arms"]["SHORT"]["full"]["expected_quote"] = "0.5"
    else:
        if target == "pause":
            (s.store / "PAUSE").touch()
        else:
            paths[target].unlink()
        if target == "model":
            assert s.turn.Observer.open(s.handoff, s.profile) is None
        else:
            with pytest.raises(
                ValueError, match="UNBOUND_SOURCE_FILE|STUDY_RECEIPT_CHANGED|TURN_STORE"
            ):
                s.turn.Observer.open(s.handoff, s.profile)
    monkeypatch.setattr(s.turn, "choice", lambda *a, **kw: pytest.fail("unbound model"))
    assert s.offer()["status"] == "BUFFERED"
    assert s.buffer.turn_observer is None and observer.receipt is None
    assert s.buffer.persist_one() == "stored"
    assert not (s.directory / s.turn.READ).exists()
    assert not (s.directory / s.turn.WITNESS).exists()


def test_observer_discards_choice_on_concurrent_loss(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)
    observer = s.buffer.turn_observer
    choice = s.turn.choice
    pin = study._binding_path(s.store, "scheduled-2-s2")

    def interrupt(*args, **kwargs):
        result = choice(*args, **kwargs)
        pin.unlink()
        return result

    monkeypatch.setattr(s.turn, "choice", interrupt)
    assert s.offer()["status"] == "BUFFERED" and not pin.exists()
    assert s.buffer.turn_observer is None and observer.receipt is None
    assert s.buffer.persist_one() == "stored"
    assert not (s.directory / s.turn.WITNESS).exists()


@pytest.mark.parametrize("filename", [study.turn.READ, study.turn.WITNESS])
@pytest.mark.parametrize("when", ["absent", "pending", "market", "before", "after", "dangling"])
def test_missing_turn_evidence_is_bound_through_completion(tmp_path, monkeypatch, filename, when):
    s = _witnessed_series(tmp_path, monkeypatch)
    path = s.directory / filename
    data = path.read_bytes()
    path.unlink()
    a, run, _, slots, progress, _ = _paper_poll(s, tmp_path, monkeypatch)

    if when == "market":
        from scripts.ops import paper_clock_feedback_v1 as clock

        def deliver(*args, **kwargs):
            if not path.exists():
                path.write_bytes(data)
            return dict(status="OBSERVED")

        monkeypatch.setattr(clock, "supplement", deliver)

    class During(set):
        def add(self, rid):
            if when == "before":
                path.write_bytes(data)
            super().add(rid)
            if when == "after":
                path.write_bytes(data)
            if when == "dangling":
                path.symlink_to(tmp_path / "missing")

    done = During()

    def poll():
        response = a.poll(run.sha, research=True, completed=done, progress=progress)
        return response["runs"][run.id]["5"][0]["double_play_study"]

    if when == "pending":
        slots["3"]["status"] = "QUEUED"
    result = poll()
    if when in ("absent", "pending"):
        decision = result["turn_decision"]
        if filename == s.turn.READ:
            assert decision["status"] == "MISSING_READ"
        else:
            assert decision["reason"] == "MISSING_WITNESS"
        if when == "absent":
            assert done == {run.id} and not progress
            return
        assert not done
        path.write_bytes(data)
        slots["3"]["status"] = "TESTNET_DIAGNOSTIC"
        result = poll()
    if when == "dangling":
        assert path.is_symlink() and not path.exists()
    else:
        assert path.read_bytes() == data
    assert result["status"] == "UNAVAILABLE" and not done
    assert poll()["status"] == "UNAVAILABLE" and not done


@pytest.mark.parametrize("session", ["scheduled-2-s2", "scheduled-5-s5"])
@pytest.mark.parametrize("binding", [False, True])
def test_economics_survives_final_paper_check(tmp_path, monkeypatch, session, binding):
    s = _witnessed_series(tmp_path, monkeypatch)
    _, run, poll, _, progress, done = _paper_poll(s, tmp_path, monkeypatch)
    bridge = study.bridge
    path = bridge._binding_path(s.store, session) if binding else s.store / session / bridge.NAME
    check = bridge.check_snapshot

    def interrupt(snapshot, reason):
        if done and reason == "TURN_RECEIPT_CHANGED" and path.exists():
            path.unlink()
        check(snapshot, reason)

    monkeypatch.setattr(bridge, "check_snapshot", interrupt)
    for _ in range(2):
        row = poll()
        assert not path.exists() and not done
        assert row["economics_study"]["status"] == "UNAVAILABLE"
        assert "double_play_study" not in row
        assert "5" not in progress[run.id]
        assert run.session(5) in progress[run.id]["receipts"]


@pytest.mark.parametrize("change", ["loss", "replace", "transient"])
def test_run_snapshot_covers_the_last_file_scan(tmp_path, monkeypatch, change):
    s = _witnessed_series(tmp_path, monkeypatch)
    a, run, _, _, progress, done = _paper_poll(s, tmp_path, monkeypatch)
    check = study.bridge.check_snapshot
    path = s.directory / s.turn.READ
    before = path.read_bytes()
    checks = []

    def interrupt(snapshot, reason):
        check(snapshot, reason)
        if reason == "RUN_RECEIPT_CHANGED" and not checks:
            assert path in snapshot and s.store / run.session(5) / study.bridge.NAME in snapshot
            assert s.store / "scheduled-2-s2" / study.bridge.NAME in snapshot
            checks.append(reason)
            if change == "transient":
                raise ValueError(reason)
            path.unlink()
            if change == "replace":
                path.write_bytes(before)

    monkeypatch.setattr(study.bridge, "check_snapshot", interrupt)

    def poll():
        return a.poll(run.sha, research=True, completed=done, progress=progress)["runs"][run.id]

    result = poll()
    assert checks and not done and run.session(5) in progress[run.id]["receipts"]
    if change == "transient":
        assert result == dict(status="BLOCKED", reason="RUN_RECEIPT_CHANGED")
        assert poll()["5"][0]["double_play_study"]["turn_decision"]["status"] == "CONSUMED"
        assert done == {run.id} and not progress
    else:
        for report in (result, poll()):
            row = report["5"][0]
            assert row["economics_study"]["status"] == "OFFLINE_VERIFIED"
            assert row["double_play_study"]["status"] == "UNAVAILABLE"
        assert not done and "5" not in progress[run.id]


@pytest.mark.parametrize("change", ["full", "without_latest", "other_side", "refit", "source"])
def test_open_rederives_model_even_with_matching_paper_binding(tmp_path, monkeypatch, change):
    s = _series_fixture(tmp_path, monkeypatch)
    root = s.store / "scheduled-2-s2"
    path = root / s.turn.MODEL
    pin = study._binding_path(s.store, root.name)
    plan = study.bridge._read(root / study.NAME)
    model = study.bridge._read(path)
    arm = model["arms"]["SHORT"]
    if change == "source":
        s.batches[2]["rows"][2]["learning_digest"] = "substitution"
    else:
        if change == "refit":
            # Both estimates agree with the new samples, but not the original market windows.
            inputs = []
            for sample in arm["samples"]:
                sample["net_fraction"] = "0.5"
                sample["net"] = str(D(sample["nominal"]) / 2)
                inputs.append(dict(decision=sample["decision"], net_fraction=D("0.5")))
            arm["full"] = study.signal._fit(inputs, {}, (), D(1))
            arm["without_latest"] = study.signal._fit(inputs[:-1], {}, (), D(1))
        elif change == "other_side":
            model["arms"]["LONG"]["full"]["expected_quote"] = "0.5"
        else:
            arm[change]["expected_quote"] = "0.5"
        path.unlink()
        pin.unlink()
        study.publish_v1(path, model)
        study.publish_v1(pin, study._binding(plan, None, model))
    assert s.turn.latest(s.store, s.contract, s.t) == model
    with pytest.raises(
        ValueError, match="TURN_A_CHANGED" if change == "source" else "TURN_NET_CHANGED"
    ):
        s.turn.Observer.open(s.handoff, s.profile)
    assert not (s.directory / s.turn.READ).exists()
    assert not (s.directory / s.turn.WITNESS).exists()


@pytest.mark.parametrize(
    "fault", ["before_start", "late_load", "future", "expired", "rollback", "expires_during_choice"]
)
def test_invalid_clock_does_not_publish_a_choice(tmp_path, monkeypatch, fault):
    s = _series_fixture(tmp_path, monkeypatch)
    observer = s.buffer.turn_observer
    start = s.t * 10**9
    observed = start + 10_100_000_000
    deadline = start + 900_000_000_000
    if fault == "before_start":
        observer.loaded_ns = start - 1
    if fault == "late_load":
        observer.loaded_ns = observed + 1
    now = {"future": observed - 1, "expired": deadline}.get(fault, observed + 2)
    after = {"rollback": now - 1, "expires_during_choice": deadline}.get(fault, now)
    times = iter([now, after])
    monkeypatch.setattr(s.turn.time, "time_ns", lambda: next(times))
    calls = []
    choice = s.turn.choice

    def track(*args, **kwargs):
        calls.append(True)
        return choice(*args, **kwargs)

    monkeypatch.setattr(s.turn, "choice", track)
    assert s.offer()["status"] == "BUFFERED"
    assert len(calls) == int(fault in ("rollback", "expires_during_choice"))
    assert s.buffer.turn_observer is None and observer.receipt is None
    assert s.buffer.persist_one() == "stored"
    assert not (s.directory / s.turn.READ).exists()
    assert not (s.directory / s.turn.WITNESS).exists()


def test_development_replayed_only_at_load_and_clock_equality_allowed(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)
    batch = study._batch
    calls = []

    def track(base, store, run, slot):
        calls.append((run.id, slot))
        return batch(base, store, run, slot)

    monkeypatch.setattr(study, "_batch", track)
    observed = s.t * 10**9 + 10_100_000_000
    monkeypatch.setattr(s.turn.time, "time_ns", lambda: observed)
    observer = s.turn.Observer.open(s.handoff, s.profile)
    assert calls == [(2, 2)]
    s.buffer.turn_observer = observer
    assert s.offer()["status"] == "BUFFERED"
    assert observer.receipt["loaded_ns"] == observer.receipt["read_ns"] == observed
    assert observer.receipt["choices"]["full"]["candidate"] == "CLOSE"
    assert calls == [(2, 2)]


@pytest.mark.parametrize(
    "stage", ["scan", "directories", "cleanup", "completed", "late", "warm_scan"]
)
def test_completion_detects_in_place_witness_change(tmp_path, monkeypatch, stage):
    s = _witnessed_series(tmp_path, monkeypatch)
    a, run, _, _, progress, done = _paper_poll(s, tmp_path, monkeypatch)
    path = s.directory / s.turn.WITNESS
    original = path.read_bytes()
    altered = (b"0" if original[:1] != b"0" else b"1") + original[1:]

    def change():
        before = path.stat()
        with path.open("r+b") as stream:
            stream.write(altered[:1])
        assert path.stat().st_ino == before.st_ino and path.read_bytes() == altered

    def tick():
        return a.poll(run.sha, research=True, completed=done, progress=progress)["runs"]

    if stage not in ("scan", "directories", "cleanup"):
        assert tick()[run.id]["5"][0]["double_play_study"]["status"] == "SCORED"
        assert not tick() and done == {run.id} and not progress
    if stage in ("scan", "warm_scan"):
        check = study.bridge.check_snapshot

        def interrupt(snapshot, reason):
            check(snapshot, reason)
            if reason == "RUN_RECEIPT_CHANGED" and path.read_bytes() == original:
                change()

        monkeypatch.setattr(study.bridge, "check_snapshot", interrupt)
    elif stage == "directories":
        check = a._check_completion_directories

        def interrupt(*args):
            check(*args)
            change()

        monkeypatch.setattr(a, "_check_completion_directories", interrupt)
    elif stage == "cleanup":

        class Interrupt(dict):
            def pop(self, key):
                value = super().pop(key)
                assert key in done
                change()
                return value

        progress = Interrupt()
    elif stage == "late":

        def late(*args):
            change()
            return {}

        monkeypatch.setattr(a, "_late_shadow_reviews", late)
    else:
        change()
    for _ in range(2):
        result = tick()[run.id]["5"][0]
        assert result["economics_study"]["status"] == "OFFLINE_VERIFIED"
        assert result["double_play_study"]["status"] == "UNAVAILABLE"
        assert not done and "5" not in progress[run.id] and path.read_bytes() == altered


@pytest.mark.parametrize("filename", [study.turn.READ, study.turn.WITNESS])
def test_completed_missing_input_cannot_be_filled_after_skip(tmp_path, monkeypatch, filename):
    s = _witnessed_series(tmp_path, monkeypatch)
    path = s.directory / filename
    data = path.read_bytes()
    path.unlink()
    a, run, poll, _, progress, done = _paper_poll(s, tmp_path, monkeypatch)
    assert poll()["double_play_study"]["status"] == "SCORED"
    assert not a.poll(run.sha, research=True, completed=done, progress=progress)["runs"]
    path.write_bytes(data)
    for _ in range(2):
        assert poll()["double_play_study"]["status"] == "UNAVAILABLE"
        assert not done and path.read_bytes() == data


@pytest.mark.parametrize(
    "stage", ["before", "choice", "final_scan", "directory", "replacement", "witness", "save"]
)
def test_original_plan_required_through_model_read(tmp_path, monkeypatch, stage):
    from src.experiments.scheduled_learning_continuation_v1 import original_source

    s = _series_fixture(tmp_path, monkeypatch)
    plan = s.store / "scheduled-2-s2/research/core/forward.json"
    plan.parent.mkdir(parents=True)
    plan.write_bytes(b"original")
    forward = study.forward_test

    def replay(work):
        original_source(plan).read_bytes()
        return forward(work)

    monkeypatch.setattr(study, "forward_test", replay)
    s.clock.time = lambda: s.t + 1
    observer = s.turn.Observer.open(s.handoff, s.profile)
    s.clock.time = lambda: s.t + 10.2
    s.buffer.turn_observer = observer
    assert plan in observer.files
    choice = s.turn.choice

    def interrupt(*args, **kwargs):
        assert stage != "before"
        result = choice(*args, **kwargs)
        if stage == "choice":
            plan.unlink()
        if stage == "replacement":
            copy = plan.with_suffix(".copy")
            copy.write_bytes(plan.read_bytes())
            copy.replace(plan)
        if stage in ("final_scan", "directory"):
            identity = s.turn.file_identity

            def change_after_read(path):
                value = identity(path)
                if path == plan and stage == "directory":
                    plan.parent.rename(plan.parent.with_name("away"))
                elif path == plan:
                    plan.write_bytes(b"modified")
                return value

            monkeypatch.setattr(s.turn, "file_identity", change_after_read)
        return result

    monkeypatch.setattr(s.turn, "choice", interrupt)
    if stage == "before":
        plan.unlink()
    assert s.offer()["status"] == "BUFFERED"
    if stage in ("witness", "save"):
        assert observer.receipt["choices"]["full"]["candidate"] == "CLOSE"
    if stage in ("choice", "directory"):
        assert not plan.exists()
    if stage == "final_scan":
        assert plan.read_bytes() == b"modified"
    if stage == "witness":
        plan.unlink()
    assert s.buffer.persist_one() == "stored"
    if stage == "save":
        plan.unlink()
    if stage in ("save", "witness"):
        with pytest.raises((OSError, ValueError)):
            observer.save(s.directory)
    else:
        assert s.buffer.turn_observer is None and observer.receipt is None
    assert (s.directory / s.turn.WITNESS).exists() == (stage == "save")
    assert not (s.directory / s.turn.READ).exists()


@pytest.mark.parametrize(
    "name", ["status.json", "cycles/1.json", "receipts/1.json", "public/1/result.json"]
)
def test_original_ddo_and_market_reads_stay_bound_after_open(tmp_path, monkeypatch, name):
    from scripts.ops import scheduled_double_play_source_v1 as source

    s = _series_fixture(tmp_path, monkeypatch)
    capture = study.capture
    path = s.handoff.root.parent / "scheduled-2-s2" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")

    def read(root, packet, **kwargs):
        if name.startswith("cycles/"):
            source.source._input(path).read_bytes()
        else:
            source.source._read(path)
        return capture(root, packet, **kwargs)

    monkeypatch.setattr(study, "capture", read)
    s.clock.time = lambda: s.t + 1
    observer = s.turn.Observer.open(s.handoff, s.profile)
    assert path in observer.files
    s.buffer.turn_observer = observer
    s.clock.time = lambda: s.t + 10.2
    path.unlink()
    assert s.offer()["status"] == "BUFFERED"
    assert observer.receipt is None
    assert not (s.directory / s.turn.WITNESS).exists()
    assert not (s.directory / s.turn.READ).exists()


@pytest.mark.parametrize("when", ["completion", "skip", "offer", "witness", "save", "unrelated"])
@pytest.mark.parametrize("collection", ["public", "slot2-ddo/cycles", "reversals"])
def test_source_set_survives_confirmation_and_model_use(tmp_path, monkeypatch, when, collection):
    from scripts.ops import scheduled_double_play_source_v1 as source

    s = (
        _witnessed_series(tmp_path, monkeypatch)
        if when in ("completion", "skip")
        else _series_fixture(tmp_path, monkeypatch)
    )
    root = s.handoff.root.parent / "scheduled-2-s2"
    public = root / collection
    market = collection == "public"
    status = root / "slot2-ddo/status.json"
    status.parent.mkdir(parents=True, exist_ok=True)
    status.write_bytes(b"{}")
    original = public / ("one/result.json" if market else "one.json")
    original.parent.mkdir(parents=True)
    original.write_text('{"status":"FIRST_FILL_BOOKED"}')
    extra = public / "two" if market else public
    if market:
        extra.mkdir()
    capture = study.capture

    def read(root, packet, **kwargs):
        if market:
            source._index(public.parent)
        else:
            source.source._read(status)
            source.source._read(original)
        return capture(root, packet, **kwargs)

    def add():
        if when == "unrelated":
            (extra / "note.txt").write_text("ok")
        else:
            (extra / ("result.json" if market else "two.json")).write_bytes(original.read_bytes())

    monkeypatch.setattr(study, "capture", read)
    if when in ("completion", "skip"):
        a, run, _, _, _, done = _paper_poll(s, tmp_path, monkeypatch)

        class Progress(dict):
            def pop(self, key):
                partial = super().pop(key)
                if when == "completion":
                    add()
                return partial

        progress = Progress()

        def poll():
            return a.poll(run.sha, research=True, completed=done, progress=progress)["runs"]

        if when == "skip":
            poll()
            assert done == {run.id} and not poll()
            add()
        row = poll()[run.id]["5"][0]
        assert row["economics_study"]["status"] == "OFFLINE_VERIFIED"
        assert row["double_play_study"]["status"] == "UNAVAILABLE" and not done
        return

    s.clock.time = lambda: s.t + 1
    observer = s.turn.Observer.open(s.handoff, s.profile)
    assert original in observer.files
    s.buffer.turn_observer = observer
    s.clock.time = lambda: s.t + 10.2
    if when not in ("save", "witness"):
        add()
    assert s.offer()["status"] == "BUFFERED"
    if when == "witness":
        add()
    assert s.buffer.persist_one() == "stored"
    assert (s.directory / s.turn.WITNESS).exists() == (when in ("save", "unrelated"))
    if when == "save":
        add()
        with pytest.raises(ValueError, match="TURN_RECEIPT_CHANGED"):
            observer.save(s.directory)
    elif when == "unrelated":
        observer.save(s.directory)
    elif when == "offer":
        assert observer.receipt is None
    assert (s.directory / s.turn.READ).exists() == (when == "unrelated")


@pytest.mark.parametrize("finite", [False, True])
def test_low_descriptor_limit_preserves_all_vnode_watches(tmp_path, monkeypatch, finite):
    import os
    import select
    from contextlib import ExitStack

    if not hasattr(select, "kqueue"):
        pytest.skip("kqueue only")
    import resource

    get, set_limit = resource.getrlimit, resource.setrlimit
    limit = get(resource.RLIMIT_NOFILE)
    if limit[1] != resource.RLIM_INFINITY and limit[1] < 2048:
        pytest.skip("insufficient hard limit for kqueue")
    files = {}
    for i in range(384):
        path = tmp_path / str(i)
        path.write_bytes(b"before")
        files[path] = study.turn.file_identity(path)
    # Exercise a finite ceiling without irreversibly lowering pytest's hard limit.
    if finite:

        def capped(which, pair):
            assert pair[0] <= pair[1] == 960
            set_limit(which, (pair[0], limit[1]))

        monkeypatch.setattr(resource, "getrlimit", lambda which: (get(which)[0], 960))
        monkeypatch.setattr(resource, "setrlimit", capped)
    low = (256, 960 if finite else limit[1])
    before = set(os.listdir("/dev/fd"))
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, low)
        for i in (0, 383):
            with ExitStack() as stack:
                changed = study.turn.watch_files(files, stack, set())
                assert resource.getrlimit(resource.RLIMIT_NOFILE) == low
                assert not changed()
                with ExitStack() as nested:
                    inner = study.turn.watch_files(files, nested, set())
                    assert resource.getrlimit(resource.RLIMIT_NOFILE) == low
                    if finite:
                        assert max(map(int, os.listdir("/dev/fd"))) < 960
                    assert not inner()
                    (tmp_path / str(i)).write_bytes(b"after")
                    assert inner() and changed()
        with pytest.raises(FileNotFoundError), ExitStack() as stack:
            study.turn.watch_files({**files, tmp_path / "missing": True}, stack, set())
        assert resource.getrlimit(resource.RLIMIT_NOFILE) == low
    finally:
        set_limit(resource.RLIMIT_NOFILE, limit)
    assert set(os.listdir("/dev/fd")) == before


def test_paper_replay_promotes_only_a_revalidated_b_absence(tmp_path, monkeypatch):
    s = _witnessed_series(tmp_path, monkeypatch)
    a, run, _, _, progress, done = _paper_poll(s, tmp_path, monkeypatch)
    store = tmp_path.resolve() / "scheduled-slot-economics-v1"
    monkeypatch.setattr(study.bridge.b, "STORE", store)
    source = store / "scheduled-2-s2" / ("a" * 64 + ".json")
    source.parent.mkdir(parents=True)
    projection = study.bridge._projection

    def replay(origin, slot):
        if slot == 2:
            if source.exists():
                if study.bridge.original_source(source).read_bytes() != b"valid":
                    raise ValueError("STUDY_B_CONFLICT")
            else:
                study.bridge.original_source(source, missing=True)
        return projection(origin, slot)

    monkeypatch.setattr(study.bridge, "_projection", replay)

    def poll():
        return a.poll(run.sha, research=True, completed=done, progress=progress)["runs"]

    assert poll()[run.id]["5"][0]["double_play_study"]["status"] == "SCORED"
    assert a._proofs(done)[run.id][0][source] is None
    source.write_bytes(b"invalid")
    for _ in range(2):
        assert poll()[run.id]["5"][0]["double_play_study"]["status"] == "UNAVAILABLE"
        assert not done
    source.write_bytes(b"valid")
    assert poll()[run.id]["5"][0]["double_play_study"]["status"] == "SCORED"
    assert not poll() and a._proofs(done)[run.id][0][source] == s.turn.file_identity(source)
    source.write_bytes(b"valid")
    for _ in range(2):
        assert poll()[run.id]["5"][0]["double_play_study"]["status"] == "UNAVAILABLE"
        assert not done


@pytest.mark.parametrize("new_child", [False, True])
def test_market_insertion_behind_last_scan(tmp_path, monkeypatch, new_child):
    from contextlib import ExitStack

    turn = study.turn
    public = tmp_path / "public"
    first = public / "first/result.json"
    first.parent.mkdir(parents=True)
    first.write_bytes(b"{}")
    second = public / "second/result.json"
    if not new_child:
        second.parent.mkdir()
    files = {first: turn.file_identity(first)}
    original = turn.check_market_results

    def insert(*args):
        original(*args)
        if new_child:
            second.parent.mkdir()
        second.write_bytes(b"{}")

    with ExitStack() as stack:
        changed = turn.watch_files(files, stack, turn.source_directories(files, tmp_path))
        monkeypatch.setattr(turn, "check_market_results", insert)
        assert changed()


@pytest.mark.parametrize("folder", ["slot2-ddo/cycles", "slot5-ddo/cycles", "reversals"])
def test_ddo_insertion_after_final_scan(tmp_path, monkeypatch, folder):
    from contextlib import ExitStack

    turn = study.turn
    directory = tmp_path / folder
    directory.mkdir(parents=True)
    first = directory / "one.json"
    first.write_bytes(b"{}")
    files = {first: turn.file_identity(first)}
    status = tmp_path / "slot2-ddo/status.json"
    status.parent.mkdir(exist_ok=True)
    status.write_bytes(b"{}")
    files[status] = turn.file_identity(status)
    original = turn.check_ddo_results

    def insert(*args):
        original(*args)
        (directory / "two.json").write_bytes(first.read_bytes())

    with ExitStack() as stack:
        changed = turn.watch_files(files, stack, turn.source_directories(files, tmp_path))
        monkeypatch.setattr(turn, "check_ddo_results", insert)
        assert changed()


def test_witnessed_economic_effect_reaches_research_poll(tmp_path, monkeypatch):
    s = _witnessed_series(tmp_path, monkeypatch)
    _, run, poll, _, _, done = _paper_poll(s, tmp_path, monkeypatch)
    row = poll()["double_play_study"]["turn_decision"]
    feedback = row["economic_feedback"]
    assert done == {run.id}
    assert feedback["chosen"] == "CLOSE" and feedback["without_latest"] == "TURN"
    assert D(feedback["candidate_minus_baseline"]) == -D(row["outcome"]["turn_minus_exit"]) < 0
    assert feedback["latest_sample_effect"] == feedback["candidate_minus_baseline"]
    assert feedback["next_step"] == "INVESTIGATE_NET_DETERIORATION"
    assert not feedback["training_allowed"] and feedback["independent_improvement"] is None
    saved = study.bridge._read(s.store / run.session(5) / study.COMPARISON)
    assert (
        saved.pop("economic_feedback") == feedback
        and study.digest_v1(saved) == feedback["comparison"]
    )
    assert s.call(5)["economic_feedback"] == feedback


@pytest.mark.parametrize(
    "outcome,omitted,expected",
    [
        ("FUNDING_UNRESOLVED", "TURN", "REVIEW_MEASUREMENT"),
        ("MEASURED", None, "REQUIRE_INDEPENDENT_REPLICATION"),
        ("MEASURED", "CLOSE", "REQUIRE_INDEPENDENT_REPLICATION"),
    ],
)
def test_economic_effect_does_not_invent_a_missing_arm(outcome, omitted, expected):
    row = dict(
        status="CONSUMED",
        currency="USD",
        comparison=dict(
            full=dict(candidate="CLOSE", baseline="TURN"), without_latest=dict(candidate=omitted)
        ),
        outcome=dict(
            status=outcome, turn_minus_exit="-2.5", known_at=120, crossed_protection_distance=False
        ),
    )
    result = study._economic_feedback(dict(result=row))
    assert result["next_step"] == expected
    if outcome != "MEASURED":
        assert result["candidate_minus_baseline"] is result["latest_sample_effect"] is None
    else:
        assert result["candidate_minus_baseline"] == "2.5"
        assert (
            result["latest_sample_effect"] is None
            if omitted is None
            else D(result["latest_sample_effect"]) == 0
        )
        row["outcome"]["crossed_protection_distance"] = True
        assert study._economic_feedback(dict(result=row))["next_step"] == "REVIEW_PROTECTION_PATH"


def test_replay_old_comparison_derives_without_backfill(tmp_path, monkeypatch):
    s = _witnessed_series(tmp_path, monkeypatch)
    with monkeypatch.context() as mp:
        prepare = study._prepare_decision

        def legacy(*args):
            body, decision, *rest = prepare(*args)
            body.pop("economic_feedback")
            decision.pop("economic_feedback")
            return body, decision, *rest

        mp.setattr(study, "_prepare_decision", legacy)
        s.call(5)
    path = s.store / "scheduled-5-s5" / study.COMPARISON
    before = path.read_bytes()
    restored = s.call(5)["economic_feedback"]["diagnostic"]
    assert path.read_bytes() == before
    assert restored["changed"] and restored["development"] == "scheduled-2-s2"
    assert D(restored["error_reduction"]) < 0
    assert set(restored["sensitivity"]) == {"30", "60", "180"}
    assert restored["sensitivity"]["180"]["candidate_minus_baseline"] is None
    assert D(restored["sensitivity"]["60"]["candidate_minus_baseline"]) < 0


def test_same_witness_opposite_payoff_does_not_change_frozen_model(tmp_path, monkeypatch):
    s = _witnessed_series(tmp_path, monkeypatch)
    model = s.store / "scheduled-2-s2" / study.turn.MODEL
    before = model.read_bytes()
    points = s.captures[5][0]
    old = points[-1]
    points[-1] = replace(
        point(old.stamp, 115, episode=old.episode, old=-1, target=1), deadline=old.deadline
    )
    feedback = s.call(5)["economic_feedback"]
    assert feedback["chosen"] == "CLOSE" and feedback["without_latest"] == "TURN"
    assert D(feedback["latest_sample_effect"]) > 0
    assert feedback["next_step"] == "REQUIRE_INDEPENDENT_REPLICATION"
    assert feedback["diagnostic"]["sensitivity"] is None and model.read_bytes() == before
