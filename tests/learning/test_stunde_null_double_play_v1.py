"""05b. Offline Paper cash legs, horizon clocks, development and read-only verification."""

import json
from dataclasses import asdict, replace
from decimal import Decimal as D

import pytest

from src.learning import stunde_null_double_play_v1 as x
from tests.ops.conftest import n1_path_reservation as n1_path_reservation
from tests.ops.test_scheduled_double_play_v1 import _series_fixture, point

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.mark.parametrize("direction", [1, -1])
def test_three_replacements_one_position_common_end(direction):
    points = []
    for i, mid in enumerate((100, 97, 103, 91)):
        sign = direction * (-1) ** i
        points.append(point(10 + 21 * i, mid, episode=str(i), old=sign, target=-sign, switch=i < 3))
    rows = x.measure(points)
    w = rows[0]["windows"]["60"]
    p, _, _, end = points
    assert w["recorded_fills"] == [p.decision for p in points[:-1]]
    assert w["end"] == end.decision and w["known_at"] == end.observed
    assert {k: D(v) for k, v in w["flows"].items()} == dict(
        H=end.cash(-p.old),
        S=p.cash(-p.old),
        U=p.booked + end.cash(-p.target),
        G=sum(p.booked for p in points[:-1]) + end.cash(-end.old),
    )
    assert D(w["exit_minus_hold"]) + D(w["turn_minus_exit"]) == D(w["turn_minus_hold"])
    assert D(w["turn_minus_recorded"]) != 0
    with pytest.raises(ValueError, match="CONTINUITY"):
        x.measure(points[:1] + points[2:])


@pytest.mark.parametrize(
    "case", ["END", "LATE", "MEASURED", "BLOCKED", "DEPTH", "FUNDING_UNRESOLVED"]
)
def test_clocks_and_partial_evidence(case):
    p = point(10, 100)
    t = p.stamp + 65 + (0.001 if case == "LATE" else 0)
    end = point(t, 98)
    if case == "BLOCKED":
        p = replace(p, target=None, blocked=("SPREAD",))
    if case == "FUNDING_UNRESOLVED":
        end = replace(end, deadline=901)
    if case == "DEPTH":
        p = replace(p, target=D(-50))
    row = x.measure([p] if case == "END" else [p, end])[0]
    w = row["windows"]["60"]
    assert w["status"] == case
    assert ("flows" in w) == (case == "MEASURED")
    if case in ("BLOCKED", "DEPTH"):
        assert w["exit_status"] == "BOOK_ONLY" and "turn_minus_exit" not in w
    if case == "MEASURED":
        assert w["known_at"] == end.observed > t and w["lag_seconds"] == 5


@pytest.mark.parametrize("old", [1, -1])
def test_fill_allocation_and_unsigned_size(old):
    p = point(10, 100, old=old, target=-2 * old, switch=True)
    px = D(100 - old)
    before = dict(episode=p.episode, event=dict(decision="start", active_id="a"))
    event = dict(
        prior_id="a",
        active_id="b",
        fill="one",
        decision=p.decision,
        reason="REPLACE",
        side="SELL" if old > 0 else "BUY",
    )
    after = dict(
        episode="next",
        event=event,
        terms=dict(old=old, target=-2 * old, net=3, turnover=str(3 * px)),
    )
    src = dict(
        episode=p.episode,
        entry="start",
        exit=p.decision,
        active="b",
        fill="one",
        total=str(3 * px),
        fee=str(3 * px * p.fee),
        vwap=str(px),
        closed=str(px),
        closed_fee=str(px * p.fee),
        opened_fee=str(2 * px * p.fee),
        rounding="0",
    )
    result = x._split(p, src, before, after)
    assert D(result["opened"]) == 2 * px and D(result["booked"]) == p.booked
    for changes in (
        dict(rounding="0.01"),
        dict(closed_fee="0", opened_fee=src["fee"]),
        dict(fill="other"),
    ):
        with pytest.raises(ValueError):
            x._split(p, dict(src, **changes), before, after)
    with pytest.raises(ValueError, match="REPLACEMENT"):
        x._split(p, src, before, dict(after, terms=dict(after["terms"], net=-3)))


def test_paired_readback(tmp_path, monkeypatch):
    s = _series_fixture(tmp_path, monkeypatch)

    def binding(slot):
        path = x.study._binding_path(s.store, s.batches[slot]["session"])
        return x.digest_v1(x.study.bridge._read(path))

    pin = binding(2)
    assert s.offer()["status"] == "BUFFERED"
    observer = s.buffer.turn_observer
    assert s.buffer.persist_one() == "stored"
    actual = s.turn.witness_times
    shift = (
        observer.receipt["read_ns"]
        + 1000000
        - actual(s.directory / s.turn.WITNESS, s.turn.digest(observer.receipt))[0]
    )
    monkeypatch.setattr(
        s.turn, "witness_times", lambda p, h: tuple(t + shift for t in actual(p, h))
    )
    observer.save(s.directory)
    s.clock.time = lambda: s.t + 400
    assert s.call(5)["status"] == "CONSUMED"
    run5 = x.study.Run(5, s.batches[5]["revision"], s.batches[5]["created"], 1)
    returned = x.study.supplement(
        tmp_path.resolve() / "scheduled-test-slots-v1", s.store, None, run5, 5
    )

    def run(slot):
        a = s.batches[slot]
        return x.study.Run(slot, a["revision"], a["created"], 1)

    def replay(anchor=pin):
        return x.replay(
            tmp_path.resolve() / "scheduled-test-slots-v1",
            s.store,
            run(2),
            run(5),
            binding2=anchor,
            binding5=binding(5),
        )

    result = replay()
    assert result == replay()
    b = result["body"]
    assert returned["reversal_activity"] == b["reversal_activity"]["5"]
    assert returned["digest"] == b["study"]
    assert b["score"]["frozen"] == b["plan"]
    for slot, count in ((2, 3), (5, 1)):
        activity = b["reversal_activity"][str(slot)]
        assert activity["booked_turns"] == count
        assert activity["max_turns_in_60s"] == 1
        assert activity["minutes_with_multiple_turns"] == 0
    assert not b["training_allowed"] and b["authority"] == "NONE"
    feedback = b["decision"]["economic_feedback"]
    assert (feedback["chosen"], feedback["without_latest"]) == ("CLOSE", "TURN")
    assert (
        D(feedback["candidate_minus_baseline"])
        == D(feedback["latest_sample_effect"])
        == -D("7.810")
    )
    with pytest.raises(ValueError, match="BINDING"):
        replay("b" * 64)
    (s.directory / s.turn.READ).unlink()
    with pytest.raises((ValueError, RuntimeError, FileNotFoundError)):
        replay()


def test_no_active_context(monkeypatch):
    monkeypatch.setattr(x.attribution.capture, "current_capture_binding_v0", lambda: object())
    with pytest.raises(ValueError, match="OFFLINE"):
        x.measure([point(10, 100)])


def test_separate_proof_pins():
    report = x.sealed(
        dict(
            schema=x.VERSION,
            register=x.start.REGISTER,
            authority="NONE",
            paper2="a" * 64,
            paper5="a" * 64,
            study="c" * 64,
            tests="d" * 64,
            n1="e" * 64,
        )
    )
    with pytest.raises(ValueError, match="REPORT"):
        x.project(b"", report, report_pin=report["sha256"])


@pytest.mark.parametrize("slot", [2, 5])
def test_closed_parent_keeps_terminal_quote_only(slot):
    p = point(10, 100, switch=True)
    q = point(71, 95, episode="new", old=-1, target=1)
    session = f"scheduled-1-s{slot}"
    initial = dict(
        episode="open", event=dict(reason="RESERVE", decision="entry", active_id="A", fill="first")
    )
    replacement = dict(
        episode="new",
        event=dict(
            reason="REPLACE",
            decision=p.decision,
            active_id="B",
            fill="second",
            prior_id="A",
            effective_at=str(p.stamp),
            side="SELL",
        ),
        terms=dict(old=1, target=-1, net=2, turnover="198"),
    )
    cap = x.sealed(
        dict(
            schema="stunde_null_capital.v1",
            slot=slot,
            session=session,
            authority="NONE",
            instrument="X",
            native="X-USD",
            quote="USD",
            revision="r",
            successor_open=True,
            events=[initial, replacement],
        )
    )
    contract = dict(
        revision="r",
        binding=dict(instrument_id="X", venue_native_id="X-USD", fee_rate="0.001"),
        contract=dict(quote_currency="USD", contract_size="1"),
    )
    evidence = dict(
        contract=contract,
        retry=False,
        unit="1",
        packet=dict(
            instrument="X-USD",
            session=session,
            observed=p.observed,
            side="SHORT",
            decision=p.decision,
            funding_deadline=p.deadline,
            ddo="d" * 64,
        ),
    )
    source = dict(
        episode="open",
        parent="a" * 64,
        measurement="b" * 64,
        entry="entry",
        exit=p.decision,
        active="B",
        fill="second",
        closed="99",
        closed_fee=".099",
        opened_fee=".099",
        fee=".198",
        total="198",
        vwap="99",
        rounding="0",
    )
    data = dict(
        slot=slot,
        session=session,
        contract=contract,
        capital=cap["sha256"],
        sources=[source],
        points=json.loads(json.dumps([asdict(p), asdict(q)], default=str)),
        original=x.digest_v1(x.dp.measure([p, q])),
        switches={p.decision: evidence},
    )

    def replay(packet):
        return x.archive(packet, cap, trusted=packet["sha256"], capital_pin=cap["sha256"])["body"]

    a = replay(x.sealed(data))
    assert a["open_tail_excluded"] == 1 and len(a["rows"]) == 1
    assert a["rows"][0]["windows"]["60"]["end"] == q.decision
    evidence["packet"]["session"] = "wrong"
    with pytest.raises(ValueError, match="TRIGGER"):
        replay(x.sealed(data))


def test_paper_reversals_follow_fill_time_and_cross_minute_boundaries():
    # The first decision precedes the UTC boundary, its fill belongs to the new minute.
    points = [
        replace(point(59, 100, episode="a", switch=True), stamp=60.0),
        point(79, 98, episode="b", old=-1, target=1, switch=True),
        point(119, 103, episode="c", switch=True),
        replace(point(119.5, 102, episode="d", old=-1, target=1, switch=True), stamp=120.0),
        point(121, 104, episode="e"),
    ]
    rows = x.measure(points)
    activity = x.study.reversal_activity(rows)
    assert activity == dict(
        booked_turns=4,
        minutes_with_multiple_turns=1,
        max_turns_in_60s=3,
        utc_minutes_with_turns=[
            dict(start_unix=60, count=3, to_long=1, to_short=2),
            dict(start_unix=120, count=1, to_long=1, to_short=0),
        ],
    )
    assert x.study.reversal_activity([rows[-1]]) == dict(
        booked_turns=0, minutes_with_multiple_turns=0, max_turns_in_60s=0, utc_minutes_with_turns=[]
    )
    assert x.study.reversal_activity(rows[2:])["max_turns_in_60s"] == 2
    for bad in (
        rows[0],
        dict(rows[1], target="-1"),
        dict(rows[1], stamp=59),
        dict(rows[1], stamp=float("inf")),
    ):
        with pytest.raises((ValueError, RuntimeError), match="TURN_ACTIVITY"):
            x.study.reversal_activity([rows[0], bad])
