"""Causal replay and economic separation for individual Paper horizons."""

import gzip
import json
from dataclasses import replace
from decimal import Decimal as D
from hashlib import sha256

import pytest

from scripts.ops import compare_slot_signal_horizon_v1 as cli
from src.experiments import slot_signal_horizon_v1 as study
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from tests.ops.test_scheduled_double_play_v1 import point


def _session(count=8):
    points, rows, links = [], [], []
    books = [dict(decision="first", episode_after="0", time=1, target="-1")]
    for n in range(count):
        t = 10 + n * 10
        side = 1 if n % 2 == 0 else -1
        start = replace(
            point(t, 100, episode=str(n), old=-side, target=side, switch=True), stamp=t + 0.5
        )
        stop = point(t + 6, 100 + 4 * side, episode=str(n + 1), old=side, target=-side)
        points.extend((start, stop))
        links.append(
            dict(
                decision=start.decision,
                episode=start.episode,
                successor=stop.episode,
                old=str(-side),
                new=str(side),
                fill=str(n),
                booking=start.stamp,
                event=t - 5,
                confirmed_ns=(t + 1) * 10**9,
                research=dict(entry=books[-1]["decision"]),
                old_net="-2",
            )
        )
        books.append(
            dict(
                decision=start.decision,
                episode_after=stop.episode,
                time=start.stamp,
                target=str(side),
                funding="0",
                mark="100",
                fill=str(n),
            )
        )
        for p in (start, stop):
            rows.append(
                dict(
                    decision=p.decision,
                    episode=p.episode,
                    cycle=p.cycle,
                    stamp=p.stamp,
                    role="EXIT" if p.switched else "HOLD_OPEN" if n == count - 1 else "HOLD_CLOSED",
                )
            )
    return points, dict(
        session="scheduled-123-s2",
        revision="a" * 40,
        projection="b" * 64,
        currency="USDT",
        points=rows,
        books=books,
        links=links,
        open_episode=str(count),
    )


def test_order_trigger_fill_wait_forecast_and_cash():
    points, session = _session()
    report = study.compare_signal_horizons_v1(points, session)
    assert report == study.compare_signal_horizons_v1(points, session)
    assert report["authority"] == "NONE"
    assert report["initial"]["entry"] == "first"
    cases = report["cases"]
    assert [c["window"]["status"] for c in cases[:2]] == ["NO_DURATION"] * 2
    assert cases[-1]["duration"]["status"] == "OPEN"
    assert cases[0]["duration"]["signal_s"] == 4.5
    assert cases[0]["duration"]["delay_s"] == 5.5
    assert cases[0]["duration"]["holding_s"] == 10
    assert cases[2]["forecast"]["matched"] == dict(parents=["10"], signal_s=4.5, holding_s=10)
    assert cases[2]["forecast"]["models"]["base"]["status"] == "NO_HISTORY"
    assert cases[2]["window"]["lag_seconds"] == 1
    assert D(cases[2]["window"]["turn_minus_exit"]) == D("1.796")
    assert D(cases[2]["window"]["turn_minus_recorded"]) == 0
    assert cases[4]["forecast"]["training"] == ["30"]
    assert cases[4]["forecast"]["models"]["base"]["choice"] == "TURN"
    assert report["summary"]["matched_cases"]["both"]["brier"] == 0
    assert report["summary"]["timed"] == 5
    for case in cases:
        f = case["forecast"]
        assert f["as_of"] < case["fill"]
        assert f["sha256"] == canonical_digest_v1({k: v for k, v in f.items() if k != "sha256"})
        assert f["decision"] not in f["training"]


def test_future_price_and_ending_do_not_change_forecast():
    points, session = _session()
    original = study.compare_signal_horizons_v1(points, session)["cases"]
    points[9] = point(56, 85, episode="5", old=1, target=-1)
    changed = study.compare_signal_horizons_v1(points, session)["cases"]
    assert changed[:4] == original[:4]
    assert changed[4]["forecast"] == original[4]["forecast"]
    assert changed[4]["window"] != original[4]["window"]
    assert changed[5]["forecast"] == original[5]["forecast"]
    assert changed[6]["forecast"]["models"]["base"]["choice"] == "CLOSE"
    short = study.compare_signal_horizons_v1(*_session(5))
    assert short["cases"][-1]["forecast"] == original[4]["forecast"]


def test_wait_for_confirmation_and_end_book_strictly_before_packet():
    points, session = _session()
    session["links"][1]["confirmed_ns"] = 30100000000
    session["links"][1]["event"] = 19.5
    cases = study.compare_signal_horizons_v1(points, session)["cases"]
    assert cases[2]["forecast"]["matched"] is None
    assert cases[4]["forecast"]["matched"]["parents"] == ["10", "30"]
    session["links"][1]["confirmed_ns"] = 21000000000
    session["links"][1]["event"] = 20
    cases = study.compare_signal_horizons_v1(points, session)["cases"]
    assert cases[2]["window"]["end"] == "40"
    assert "30" not in cases[3]["forecast"]["training"]
    assert cases[4]["forecast"]["training"] == ["30"]


def test_zero_mass_amounts_and_missing_group():
    samples = [
        dict(decision=str(i), features=dict(k="2"), net_fraction=D(y))
        for i, y in enumerate(["0.2", "-0.1", "0", "-0.1"])
    ]
    fit = study._fit(samples, dict(k="2"), ("k",), D(10))
    assert fit["positive"] == fit["zero"] == 1 and fit["negative"] == 2
    assert fit["probability"] == 0.25
    assert D(fit["expected_quote"]) == 0 and fit["choice"] == "CLOSE"
    assert study._fit(samples, dict(k="3"), ("k",), D(10))["status"] == "NO_GROUP"


@pytest.mark.parametrize("reason", ["LATE", "END", "DEPTH", "FUNDING_UNRESOLVED"])
def test_missing_windows_are_never_losses(reason):
    points, session = _session(3)
    if reason == "LATE":
        points[-1] = point(41, 104, episode="3", old=1, target=-1)
        session["points"][-1].update(decision="41", cycle="41", stamp=41.1)
    elif reason == "END":
        points.pop()
        session["points"].pop()
    elif reason == "DEPTH":
        book = replace(points[-1].book, bids=((D(103), D("0.5")),))
        points[-1] = replace(points[-1], book=book)
    else:
        points[-2] = replace(points[-2], deadline=35)
    result = study.compare_signal_horizons_v1(points, session)
    assert result["cases"][-1]["window"]["status"] == reason
    assert result["summary"]["measured"] == 0
    assert result["summary"]["available"]["base"]["brier"] is None


@pytest.mark.parametrize(
    "field,bad",
    [
        ("event", 30),
        ("event", 1),
        ("confirmed_ns", 0),
        ("fill", "other"),
        ("successor", "other"),
        ("new", "100"),
        ("old", "2"),
        ("booking", 0),
    ],
)
def test_wrong_source_rejected(field, bad):
    points, session = _session()
    session["links"][0][field] = bad
    with pytest.raises(ValueError, match="FILL_OR_CLOCK"):
        study.compare_signal_horizons_v1(points, session)


def test_score_keeps_costs_regret_and_abstention_separate():
    cases = []
    for i, (net, choice, prob) in enumerate(
        [("2", "CLOSE", 0.25), ("-3", "CLOSE", 0.5), ("1", "TURN", 1)]
    ):
        prediction = dict(status="ESTIMATE", choice=choice, probability=prob, expected_quote="0")
        cases.append(
            dict(
                forecast=dict(
                    as_of=i * 2,
                    decision=str(i),
                    matched=None,
                    models={name: prediction for name in study.ARMS},
                ),
                window=dict(
                    status="MEASURED",
                    known_at=i * 2 + 2,
                    turn_minus_exit=net,
                    signed_mark_return=0.1,
                ),
            )
        )
    result = study._summary(cases)
    base = result["matched_cases"]["base"]
    assert base["n"] == 3 and base["positive"] == 2
    assert base["brier"] == pytest.approx((0.75**2 + 0.5**2) / 3)
    assert base["avoided_losses"] == "3" and base["missed_gains"] == "2"
    assert base["change_vs_always_turn"] == "1"
    assert result["nonoverlapping_decisions"] == ["0", "2"]
    assert result["favorable_mark_without_net_gain"] == 1
    cases[0]["forecast"]["models"]["scope"] = dict(status="NO_GROUP")
    result = study._summary(cases)
    assert all(v["n"] == 2 for v in result["matched_cases"].values())
    assert result["available"]["base"]["n"] == 3


def test_window_ending_on_current_packet_is_unavailable_for_training():
    points, session = _session()
    session["links"][1]["event"] = 20
    session["links"][1]["confirmed_ns"] = 43100000000
    # Directly check the time boundary even when a comparable side is present.
    sample = dict(decision="old", known=10, side="BUY", features={}, net_fraction=D(1))
    forecast = study._forecast(
        decision="current",
        at=10,
        side="BUY",
        features={},
        nominal=D(1),
        durations=[],
        samples=[sample],
    )
    assert forecast["training"] == []
    assert forecast["models"]["base"]["status"] == "NO_HISTORY"
    cases = study.compare_signal_horizons_v1(points, session)["cases"]
    assert cases[2]["forecast"]["matched"] is None


def test_original_trigger_and_next_book_control():
    points, session = _session(2)
    first, end = [
        replace(p, cycle=f"scheduled-123-s2:occupied:{ms}:LANE_2")
        for p, ms in zip(points[::2], [5000, 15000])
    ]
    first_link, last_link = session["links"]
    first_link["next_compare"] = dict(
        end=end.decision, time=end.book_time, exit_minus_hold="0", turn_minus_exit="-2.2"
    )
    last_link["next_compare"] = None
    cli._check_original_turns([first, end], session, "2")
    first_link["next_compare"]["turn_minus_exit"] = "0"
    with pytest.raises(ValueError, match="NEXT_BOOK"):
        cli._check_original_turns([first, end], session, "2")
    first_link["event"] = 5.001
    with pytest.raises(ValueError, match="TRIGGER"):
        cli._check_original_turns([first, end], session, "2")


def test_archive_binding_and_duplicate(tmp_path, monkeypatch):
    points, session = _session()
    monkeypatch.setattr(cli, "_capture", lambda s: ("TEST", points))
    path = tmp_path / "archive.gz"

    def prepare(sessions):
        raw = gzip.compress(
            json.dumps(dict(schema="schritt09.paper.1", sessions=sessions)).encode()
        )
        path.write_bytes(raw)
        return sha256(raw).hexdigest()

    digest = prepare([session])
    result = cli.compare_archive_v1(path, digest)
    assert canonical_digest_v1(result["body"]) == result["sha256"]
    assert result["body"]["independent_quality_proven"] is False
    assert result["body"]["productive_apply_authorized"] is False
    duplicate = prepare([session, session])
    with pytest.raises(ValueError, match="DIGEST"):
        cli.compare_archive_v1(path, digest)
    with pytest.raises(ValueError, match="ARCHIVE"):
        cli.compare_archive_v1(path, duplicate)
