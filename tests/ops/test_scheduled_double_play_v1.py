"""Golden cash flows and split/recovery checks for offline Paper studies."""

from dataclasses import replace
from decimal import Decimal as D

import pytest

from scripts.ops import scheduled_double_play_study_v1 as study
from src.experiments import scheduled_double_play_v1 as dp
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1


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
    rows = dp.measure([point(10 + offset, 100), point(11 + offset, 100), point(71 + offset, 90)])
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
    data = {2: batch(2, 0), 5: batch(5, 100)}
    for value in data.values():
        value.update(attempt=1, open_tail_excluded=0)
        value["scope"] = dict(implementation="a" * 40)

    def replay(base, store, run, slot):
        assert run.id == slot
        return data[slot]

    monkeypatch.setattr(study, "_batch", replay)
    monkeypatch.setattr(study.bridge, "_paths", lambda *args: None)
    import types

    now = types.SimpleNamespace(time=lambda: 100)
    monkeypatch.setattr(study, "time", now)

    def call(slot):
        return study.supplement(
            None, store, None, Run(slot, "a" * 40, data[slot]["created"], 1), slot
        )

    assert call(2)["status"] == "DEVELOPMENT"
    now.time = lambda: 200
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
    monkeypatch.setattr(
        study.bridge,
        "supplement",
        lambda *args: dict(status="OFFLINE_VERIFIED" if args[4] == 2 else "UNAVAILABLE"),
    )
    calls = []

    def invoke(base, store, approval, r, s):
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
