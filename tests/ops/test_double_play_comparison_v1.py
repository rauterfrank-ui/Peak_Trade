"""Independent cash controls for the report. All books here are synthetic."""

from copy import deepcopy
from dataclasses import replace
from decimal import Decimal as D

import pytest

from src.experiments import double_play_comparison_v1 as study
from tests.ops.test_scheduled_double_play_v1 import point
from tests.ops.test_slot_signal_horizon_v1 import _session


def window(*points, seconds=60):
    return study.window(points, [p.book_time for p in points], 0, seconds)


def test_partial_levels_close_reversal_and_one_fee():
    p = point(10, 100, old=-7, target=6, switch=True)
    p = replace(
        p, book=replace(p.book, asks=((D(101), D(7)), (D(102), D(6)))), booked=-D(1319) * D("1.001")
    )
    end = point(71, 102, old=6, target=-6, episode="new")
    w = window(p, end)
    assert w["legs"]["turn"]["levels"] == [["101", "7"], ["102", "6"]]
    assert D(w["legs"]["turn"]["fee"]) == D("1.319")
    assert D(w["legs"]["close"]["turnover"]) == 707
    assert D(w["exit_minus_hold"]) == D("14.014")
    assert D(w["turn_minus_exit"]) == D("-7.218")
    assert D(w["turn_minus_hold"]) == D("6.796")
    assert w["leader"] == "S" and D(w["turn_minus_recorded"]) == 0
    assert w["strict_hold"] is None and w["flows"]["U"] == w["flows"]["G"]


@pytest.mark.parametrize("old", [-1, 1])
@pytest.mark.parametrize("factor", [1, 10])
def test_direction_scale_and_strict_advantage(old, factor):
    p = replace(point(10, 100, old=old, target=-old), unit=D(factor))
    end = replace(point(71, 100 - old * 10, old=old, target=-old), unit=D(factor))
    w = window(p, end)
    assert w["strict_hold"] == "MISSED_IN_WINDOW"
    assert w["leader"] == "U" and D(w["turn_minus_recorded"]) == D(w["turn_minus_hold"])
    assert D(w["old_mark_value"]) == old * factor * 100
    assert D(w["turn_minus_hold"]) == D(w["exit_minus_hold"]) + D(w["turn_minus_exit"])
    assert w["known_at"] == end.observed > w["book_time"]


def test_booked_path_includes_intervening_fill_but_not_end_action():
    first = point(10, 100)
    later = point(40, 95, switch=True)
    end = point(71, 90, old=-1, target=1, episode="new", switch=True)
    w = window(first, later, end)
    assert w["strict_hold"] == "LATER_TURN" and w["recorded_fills"] == ["40"]
    assert D(w["flows"]["G"]) == later.booked + end.cash(D(1))
    assert D(w["turn_minus_recorded"]) == D(w["flows"]["U"]) - D(w["flows"]["G"])
    assert window(first, later, replace(end, booked=D("999"))) == w


def test_better_turn_than_hold_does_not_imply_strict_advantage():
    p = point(10, 100)
    end = point(71, 96)
    intervening = point(30, 110, switch=True)
    w = window(p, intervening, replace(end, old=D(-1), target=D(1), episode="new"))
    assert w["leader"] == "U" and D(w["turn_minus_recorded"]) < 0
    assert w["strict_hold"] == "NO_ADVANTAGE"


def test_tie_is_not_assigned_to_holding():
    p = point(10, 100)
    w = window(p, point(71, 100))
    assert w["leader"] == "TIE" and w["leaders"] == ["H", "S"]
    assert D(w["exit_minus_hold"]) == 0 and w["strict_hold"] == "NO_ADVANTAGE"


def test_separate_fill_and_receipt_clocks():
    start = replace(point(10, 100, switch=True), stamp=15)
    too_early = point(71, 90, episode="new", old=-1, target=1)
    first = replace(point(80, 90, episode="new", old=-1, target=1), observed=88, stamp=88)
    later = point(89, 200, episode="new", old=-1, target=1)
    w = window(start, too_early, first, later)
    assert w["target_time"] == 75 and w["lag_seconds"] == 5
    assert w["end"] == "80" and w["known_at"] == 88
    assert window(start, too_early, first) == w
    assert window(start, too_early)["status"] == "END"
    assert window(start, replace(first, book_time=80.001))["status"] == "LATE"


@pytest.mark.parametrize("deadline,receipt", [(900, 900), (901, 71.1)])
def test_funding_deadline_is_not_a_zero_cost_default(deadline, receipt):
    w = window(point(10, 100), replace(point(71, 90), observed=receipt, deadline=deadline))
    assert w["status"] == "FUNDING_UNRESOLVED" and "flows" not in w


def test_depth_and_blocked_price_only_are_distinct():
    p = point(10, 100, old=31, target=-30)
    end = point(71, 95, old=31, target=-30)
    depth = window(p, end)
    assert depth["status"] == "DEPTH" and depth["depth_missing"] == ["turn"]
    assert depth["exit_status"] == "BOOK_ONLY" and "turn_minus_exit" not in depth
    blocked = window(replace(p, target=None, blocked=("SPREAD",)), end)
    assert blocked["status"] == "BLOCKED" and blocked["blocked"] == ["SPREAD"]
    assert blocked["exit_minus_hold"] == depth["exit_minus_hold"] and "flows" not in blocked
    missing = window(replace(p, target=None, blocked=("SPREAD",)))
    assert missing["status"] == "BLOCKED" and missing["exit_status"] == "END"


@pytest.fixture
def sample():
    pts, s = _session(1)
    pts[1] = point(71, 104, old=1, target=-1, episode="1")
    s["points"][1].update(decision="71", cycle="71", stamp=71.1, parent=None, entry=None)
    s["points"][0].update(parent="closed", entry="first")
    s["books"][0].update(
        n=0,
        fill="initial",
        mark="100",
        qty="1",
        price="100",
        notional="100",
        fee=".1",
        gross_total="0",
        fees_total=".1",
        floating="0",
        equity="24.9",
        funding="0",
    )
    s["books"][1].update(
        n=1,
        qty="2",
        price="101",
        notional="202",
        fee=".202",
        gross_total="-1",
        fees_total=".302",
        floating="-1",
        equity="22.698",
    )
    split = dict(
        session=s["session"],
        instrument="example",
        currency="USDT",
        development=["10"],
        excluded=[],
        decision_cutoffs=[dict(decision="10", observed=10.1, fill=10.5)],
    )
    pair = dict(
        split=split,
        review_ref="review",
        bindings=dict(
            market_context_contract=dict(
                contract=dict(
                    quote_currency="USDT",
                    symbol="example",
                    contract_size="1",
                    contract_type="linear",
                )
            ),
            fee_model=dict(rate="0.001"),
            portfolio=dict(initial="25", currency="USDT"),
        ),
    )
    return pts, s, pair


def test_two_fresh_replays_before_pricing(sample):
    pts, s, pair = sample
    calls = []

    def capture(session):
        calls.append(session)
        return "example", deepcopy(pts)

    _, path, proof = study.repeat(capture, s, pair)
    assert len(calls) == 2 and proof == [study.digest(path)] * 2
    assert path["bookings"][1]["net"] == "-202.202"
    assert path["decisions"][1]["checkpoint"] == 1


@pytest.mark.parametrize(
    "field",
    [
        "fee",
        "fees_total",
        "gross_total",
        "equity",
        "mark",
        "price",
        "notional",
        "funding",
        "qty",
        "target",
        "time",
        "decision",
        "fill",
        "floating",
    ],
)
def test_account_tamper_fails_closed(sample, field):
    pts, s, pair = sample
    s["books"][1][field] = "initial" if field == "fill" else "888"
    with pytest.raises(ValueError):
        study.baseline(pts, s, pair)


@pytest.mark.parametrize(
    "change", ["late_receipt", "different_book", "changed_source", "clock", "regime", "unit"]
)
def test_original_and_second_replay_cannot_drift(sample, change):
    pts, s, pair = sample
    p = pts[1]
    altered = dict(
        late_receipt=replace(p, observed=72),
        different_book=replace(p, book=point(71, 105).book),
        changed_source=replace(p, source="other"),
        clock=replace(p, stamp=73),
        regime=replace(p, counter=p.distance),
        unit=replace(p, unit=D(10)),
    )
    runs = iter([pts, [pts[0], altered[change]]])
    with pytest.raises(ValueError, match="REPLAY|ORIGINAL"):
        study.repeat(lambda _: ("example", next(runs)), s, pair)


@pytest.fixture
def prepared(sample):
    pts, s, pair = sample
    _, path, proof = study.repeat(lambda _: ("example", pts), s, pair)
    selection = dict(
        session=s["session"],
        review="review",
        development=["10"],
        excluded=[],
        disposition="DIAGNOSTIC_ONLY",
        baseline="a",
        candidate="b",
    )
    h = dict(
        cases={
            "closed": dict(episode="0", entry="first", closing_decision="10", session=s["session"])
        },
        registrations={},
    )
    pair["arms"] = {}
    for role in ("baseline", "candidate"):
        eid = selection[role]
        identity = dict(role=role)
        pair["arms"][role] = dict(experiment_id=eid, identity=identity)
        h["registrations"][eid] = dict(
            role=role,
            session=s["session"],
            review_ref="review",
            status="PLANNED_ONLY",
            record=dict(
                experiment_id=eid, experiment_identity=identity, comparison_status="DEFERRED"
            ),
            prior=dict(history_status="CHECKED", failure=dict(assessment=dict(detected=False))),
        )
    rows = study.owner.measure(pts)
    for p, r, meta in zip(pts, rows, s["points"], strict=True):
        r.update(book_time=p.book_time, parent=meta["parent"], price_checks={})
        for k, w in r["windows"].items():
            r["price_checks"][k] = dict(status=w["status"])
            if w["status"] == "MEASURED":
                r["price_checks"][k] = dict(
                    status="BOOK_ONLY",
                    end=w["end"],
                    known=w["known_at"],
                    exit_minus_hold=w["exit_minus_hold"],
                )
    s["links"][0]["windows"] = {
        k: dict(
            w,
            lag=w.get("lag_seconds"),
            known=w.get("known_at"),
            protection_warning=w.get("crossed_protection_distance"),
        )
        for k, w in rows[0]["windows"].items()
    }
    return pts, path, proof, {"10": "x", "71": "y"}, s, dict(rows=rows), pair, selection, h


def test_targets_exclude_open_tail_and_never_fill_missing_with_zero(prepared):
    *args, h = prepared
    result = study.compare(*args, history=h)
    assert result["rows"][1]["cohort"] == "HOLD_OPEN"
    assert len(result["targets"]) == 3
    missing, measured, last = result["targets"]
    assert missing["window_status"] == "LATE" and last["window_status"] == "END"
    assert "turn_minus_exit" not in missing and "known_at" not in last
    assert measured["turn_minus_exit"] == "1.796" and measured["known_at"] == 71.1
    assert result["summary"]["HOLD_CLOSED"]["60"]["total"] == 0


def test_historical_veto_kept_only_as_control(prepared):
    *args, h = prepared
    pair, selection = args[-2:]
    for value in (pair["split"], selection):
        value.update(development=[], excluded=[dict(decision="10", reason="EXIT_VETO")])
    pair["split"]["decision_cutoffs"] = []
    out = study.compare(*args, history=h)
    assert out["targets"] == [] and out["summary"]["EXIT"]["60"]["status"]["MEASURED"] == 1
    assert out["rows"][0]["cohort"] == "EXIT_VETO"


@pytest.mark.parametrize(
    "name", ["case", "arm", "prior", "clock", "veto", "recorded", "cash", "price", "legacy"]
)
def test_wrong_parent_or_numbers_rejected(prepared, name):
    *args, h = prepared
    session, legacy, pair, selection = args[-4:]
    if name == "case":
        h["cases"]["closed"]["entry"] = "new"
    if name == "arm":
        selection["baseline"] = "b"
    if name == "prior":
        h["registrations"]["a"]["prior"]["failure"]["assessment"]["detected"] = True
    if name == "clock":
        pair["split"]["decision_cutoffs"][0]["observed"] = 11
    if name == "veto":
        selection["excluded"] = [dict(decision="10", reason="EXIT_VETO")]
    if name == "recorded":
        session["links"][0]["windows"]["60"]["end"] = "other"
    if name == "cash":
        session["links"][0]["windows"]["60"]["turn_minus_exit"] = "0"
    if name == "price":
        legacy["rows"][0]["price_checks"]["60"]["exit_minus_hold"] = "0"
    if name == "legacy":
        legacy["rows"][0]["source"] = "other"
    with pytest.raises(ValueError):
        study.compare(*args, history=h)


def test_resealed_report_still_needs_original():
    body = dict(sessions=[])
    valid = dict(body=body, sha256=study.digest(body))
    assert study.read_report(valid, valid, valid["sha256"])["authority"] == "NONE"
    changed = dict(sessions=[], authority="APPLY")
    tampered = dict(body=changed, sha256=study.digest(changed))
    with pytest.raises(ValueError, match="READBACK"):
        study.read_report(tampered, valid, tampered["sha256"])
