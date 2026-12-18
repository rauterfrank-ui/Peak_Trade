"""Step 18 contract, cash attribution, archival routing and holdout separation."""

from copy import deepcopy
from decimal import Decimal as D
import gzip
import json
from types import SimpleNamespace

import pytest

from src.experiments import double_play_reality_gap_v1 as gap
from src.experiments import research_quote_evidence_v1 as quote


@pytest.mark.parametrize("attack", ["seal", "memory", "comparison", "resealed"])
def test_i23_paper_requires_the_pinned_historical_plan_and_parents(tmp_path, monkeypatch, attack):
    from scripts.ops import prepare_double_play_forecast_loop_v1 as archive
    from scripts.ops import prepare_double_play_robustness_review_v1 as review
    from scripts.ops import verify_reality_gap_i23_v1 as reader

    def store(name, **fields):
        packet = reader.sealed(dict(authority="NONE", productive_apply_authorized=False, **fields))
        path = tmp_path / name
        path.write_bytes(gzip.compress(json.dumps(packet).encode()))
        return path, packet["sha256"]

    (tmp_path / "Schritt-11-test.json").write_text("{}")
    comparison, pin = store(
        "comparison", report="bad" if attack == "memory" else reader.meta.PINS["12"]
    )
    forecast, prediction = store(
        "forecast",
        seal="bad" if attack == "seal" else archive.PLAN,
        comparison="bad" if attack == "comparison" else pin,
    )
    args = SimpleNamespace(
        gaps=forecast,
        trusted_gaps=prediction,
        review=forecast,
        trusted_review=prediction,
        forecast=forecast,
        trusted_forecast=prediction,
        comparison=comparison,
        trusted_comparison=pin,
        trusted_seal=archive.PLAN,
    )
    monkeypatch.setattr(review, "paths", lambda root: args)
    reason = "FORECAST_LOOP_COMPARISON" if attack == "resealed" else "I23_PAPER_LINEAGE"
    with pytest.raises(ValueError, match=reason):
        reader.replay_paper(tmp_path, {}, {})


def proposal():
    claim = dict(
        session="history",
        candidate="a" * 64,
        baseline="b" * 64,
        question="c" * 64,
        costs={name + "_model": gap.digest(name) for name in ("fee", "slippage", "funding")},
        currency="USD",
        horizon=dict(forecast_seconds=60),
        dataset="d" * 64,
    )
    plan = dict(
        claim=gap.digest(claim),
        candidate=claim["candidate"],
        baseline=claim["baseline"],
        question=claim["question"],
        costs=claim["costs"].copy(),
        currency="USD",
        metric="TURN_MINUS_CLOSE_NET_QUOTE",
        horizon_seconds=60,
        role="PAPER_5",
        session="fresh",
        dataset="e" * 64,
        parameters="f" * 64,
        version="1" * 64,
        instrument="TEST",
        selection_ns=1,
        session_start_ns=3,
        max_lag_ns=5_000_000_000,
    )
    forecast = dict(
        plan=plan,
        side="SHORT",
        decision="turn",
        nominal="100",
        training_end_ns=2,
        observed_ns=3,
        freeze_ns=4,
        fill_ns=5,
        expected="-0.1",
    )
    target = 60_000_000_005
    receipt = dict(
        loaded=deepcopy(plan),
        forecast=gap.digest(forecast),
        side="SHORT",
        decision="turn",
        nominal="100",
        fill_ns=5,
        target_ns=target,
        book_ns=target,
        known_ns=target + 1,
        first_eligible_book=True,
        status="MEASURED",
        training_used=False,
        holdout=True,
        turn_net="1.02",
        close_net="1",
    )
    return claim, forecast, receipt


def match(c, f, r):
    return gap.follow_up(
        c,
        f,
        r,
        trusted_plan=gap.digest(f["plan"]),
        trusted_forecast=gap.digest(f),
        trusted_receipt=gap.digest(r),
    )


def test_waiting_and_matching_do_not_promote_or_train():
    c, f, r = proposal()
    assert gap.follow_up(c, None, None)["delta"] is None
    assert match(c, f, None)["status"].startswith("WAITING")
    result = match(c, f, r)
    body = result["body"]
    assert gap.digest(body) == result["sha256"]
    assert body["status"] == "MATCHED_CONTRACT_ONLY" and body["threshold"] is None
    assert body["delta"] == "0.12" and body["observed"] == "0.02"
    assert (
        body["authority"] == "NONE"
        and not body["training_allowed"]
        and not body["automatic_cost_update"]
    )


@pytest.mark.parametrize(
    "key",
    [
        "candidate",
        "baseline",
        "question",
        "metric",
        "costs",
        "currency",
        "role",
        "session",
        "instrument",
        "version",
        "dataset",
        "parameters",
        "horizon_seconds",
        "max_lag_ns",
    ],
)
def test_mismatched_loaded_plan(key):
    c, f, r = proposal()
    r["loaded"][key] = "other"
    with pytest.raises(ValueError, match="RECEIPT"):
        match(c, f, r)


@pytest.mark.parametrize(
    "key,value",
    [
        ("side", "LONG"),
        ("nominal", "200"),
        ("fill_ns", 6),
        ("decision", "wrong"),
        ("holdout", False),
        ("training_used", True),
        ("first_eligible_book", False),
        ("status", "NO_FILL"),
        ("status", "OPEN"),
        ("status", "BLOCKED"),
        ("status", "DATA_GAP"),
        ("target_ns", 6),
        ("known_ns", 7),
        ("book_ns", 60_000_000_004),
        ("turn_net", "NaN"),
        ("close_net", "Infinity"),
    ],
)
def test_bad_event_even_with_new_digest(key, value):
    c, f, r = proposal()
    r[key] = value
    with pytest.raises(ValueError):
        match(c, f, r)


@pytest.mark.parametrize(
    "key,value",
    [
        ("candidate", "other"),
        ("session", "history"),
        ("dataset", "d" * 64),
        ("metric", "CANDIDATE_MINUS_BASELINE"),
        ("role", "SHADOW_4"),
        ("role", "LIVE"),
        ("role", "PAPER_2"),
        ("role", "TESTNET_3"),
        ("horizon_seconds", 30),
        ("currency", "USDT"),
        ("selection_ns", 3),
        ("costs", {}),
    ],
)
def test_wrong_semantics_even_when_both_agree(key, value):
    c, f, r = proposal()
    f["plan"][key] = value
    r.update(loaded=deepcopy(f["plan"]), forecast=gap.digest(f))
    with pytest.raises(ValueError, match="PLAN"):
        match(c, f, r)


@pytest.mark.parametrize(
    "key,value",
    [
        ("training_end_ns", 3),
        ("freeze_ns", 5),
        ("observed_ns", 1),
        ("expected", "NaN"),
        ("nominal", "0"),
    ],
)
def test_leakage_and_invalid_values(key, value):
    c, f, r = proposal()
    f[key] = value
    with pytest.raises(ValueError):
        match(c, f, r)


def test_lag_boundary_and_stale_anchor():
    c, f, r = proposal()
    r["book_ns"] = r["known_ns"] = r["target_ns"] + f["plan"]["max_lag_ns"]
    assert match(c, f, r)["body"]["delta"] == "0.12"
    r["book_ns"] += 1
    r["known_ns"] += 1
    with pytest.raises(ValueError, match="RECEIPT"):
        match(c, f, r)
    c, f, r = proposal()
    trusted = gap.digest(r)
    r["turn_net"] = "99"
    with pytest.raises(ValueError, match="RECEIPT"):
        gap.follow_up(
            c,
            f,
            r,
            trusted_plan=gap.digest(f["plan"]),
            trusted_forecast=gap.digest(f),
            trusted_receipt=trusted,
        )
    with pytest.raises(ValueError, match="ORPHAN"):
        gap.follow_up(c, None, r)


def settlement(side):
    row = dict(old=str(-side), target=str(side), mark="100", decision="start", deadline=90)
    end = dict(mark="110", observed=80, decision="end", deadline=90)

    def leg(key, q, px):
        fee = abs(q) * px * D(".01")
        return dict(
            decision=key,
            side="BUY" if q > 0 else "SELL",
            change=str(q),
            levels=[[str(px), str(abs(q))]],
            turnover=str(px * abs(q)),
            fee=str(fee),
            net=str(-px * q - fee),
        )

    legs = dict(
        turn=leg("start", 2 * side, 100 + side),
        turn_end=leg("end", -side, 110 - side),
        close=leg("start", side, 100 + side),
    )
    u = D(legs["turn"]["net"]) + D(legs["turn_end"]["net"])
    s = D(legs["close"]["net"])
    w = dict(
        legs=legs,
        flows=dict(U=str(u), S=str(s)),
        turn_minus_exit=str(u - s),
        end="end",
        known_at=80,
    )
    return row, end, w, D(1), D(".01")


@pytest.mark.parametrize("side", [1, -1])
def test_execution_and_fees_once_and_side_correct(side):
    actual = gap.components(*settlement(side))
    assert actual == dict(mark=10 * side, execution=-2, fees=D("-2.10"), funding=0)
    expected = sum(actual.values()) / D(3) * 2
    parts = gap.breakdown([(actual, D(3))], D(2), expected, actual)
    assert D(parts["delta"]) == sum(actual.values()) - expected
    assert parts["causal_attribution"] == "UNRESOLVED"


@pytest.mark.parametrize(
    "field", ["fee", "turnover", "net", "change", "decision", "side", "levels", "deadline", "flows"]
)
def test_reject_tampered_book_or_unresolved_funding(field):
    args = settlement(-1)
    if field == "deadline":
        args[1]["deadline"] = 80
    elif field == "flows":
        args[2]["flows"]["S"] = "0"
    else:
        args[2]["legs"]["turn"][field] = [] if field == "levels" else "0"
    with pytest.raises(ValueError):
        gap.components(*args)


def spread_case(reject):
    experiment = "trial"
    symbol = "ETH-USDT-SWAP"
    # Observed 1 bps against 5. Equality at 4 passes. A tolerance of 3 rejects.
    limit = 3 if reject else 4
    contract = dict(native=symbol, kind="SWAP", tolerance_bps=limit)
    plan = dict(
        experiment_id=experiment,
        identity_digest="id",
        memory_digest="memory",
        scheduled_contract=contract,
        metric=quote.METRIC,
        source=quote.URL,
        registered="1970-01-01T00:00:01Z",
        model_half_spread_bps=5,
        tolerance_bps=limit,
    )
    proof = dict(
        plan=plan,
        received="1970-01-01T00:00:02Z",
        response_utf8=json.dumps(
            dict(
                code="0",
                data=[
                    dict(instId=symbol, instType="SWAP", ts="1001", bidPx="99.99", askPx="100.01")
                ],
            )
        ),
    )
    disposition = "REJECTED_REALITY_GAP" if reject else "WITHIN_THRESHOLD"
    row = dict(
        name="spread",
        unit="bps",
        expected=5,
        observed=1,
        delta=-4,
        abs_delta=4,
        threshold=limit,
        status="EXCEEDS_THRESHOLD" if reject else "WITHIN_THRESHOLD",
    )
    record = dict(
        experiment_id=experiment,
        experiment_identity=dict(identity_digest="id"),
        research_quote_evidence=proof,
        dimension_results=[row],
        created_at=proof["received"],
        metric_definitions=quote.METRIC,
        threshold_policy_digest=quote.evidence_digest(plan),
        evidence_refs=[
            dict(ref="observation.json", digest=quote.evidence_digest(proof)),
            dict(ref=experiment, digest="memory"),
        ],
        overall_disposition=disposition,
        observed_surface="RESEARCH_PUBLIC_QUOTE",
        reality_gap_record_id="gap",
        failed_gate="REALITY_GAP_GATE" if reject else None,
    )
    failures = (
        {
            "failure": dict(
                failure_record_id="failure",
                experiment_id=experiment,
                failed_gate="REALITY_GAP_GATE",
                failure_class=disposition,
            )
        }
        if reject
        else {}
    )
    sr = dict(
        artifact="artifact",
        gap_id="gap",
        proof_digest=quote.evidence_digest(proof),
        contract=contract,
        registered=plan["registered"],
        received=proof["received"],
        expected_bps=5,
        observed_bps=1,
        disposition=disposition,
        failure_ids=list(failures),
    )
    choice = dict(
        experiment_id=experiment,
        duplicate=dict(assessment=dict(matching_failure_record_ids=list(failures))),
        status="REJECTED_DUPLICATE_WITHOUT_RETEST" if reject else "ALREADY_MEASURED",
    )
    case = dict(
        measurements=[dict(artifact_id="artifact", experiment_id=experiment)],
        follow_up=dict(spread=sr, delta_bps=-4, choices=[choice], search="search", meta="meta"),
    )
    return record, case, failures, symbol


@pytest.mark.parametrize("reject", [False, True])
def test_archive_quote_threshold_and_signed_delta(reject):
    result = gap.spread(*spread_case(reject))
    assert result["dimension"]["delta"] == -4 and not result["automatic_cost_update"]
    assert bool(result["source"]["failure_ids"]) is reject
    assert result["scope"] == "QUOTED_HALF_SPREAD_ONLY"


def test_reject_wrong_failure_and_changed_delta():
    args = spread_case(True)
    args[2]["failure"]["experiment_id"] = "other"
    with pytest.raises(ValueError, match="FAILURE"):
        gap.spread(*args)
    args[0]["dimension_results"][0]["delta"] = 4
    with pytest.raises(ValueError, match="DISPOSITION"):
        gap.spread(*args)


def paired_input():
    row, end, w, unit, rate = settlement(1)
    row.update(book_sha256="first", stamp=10)
    end.update(book_sha256="last")
    w.update(status="MEASURED", book_time=70, lag_seconds=0, receipt=80, target_time=70)
    measure = dict(
        currency="USD", session="paper", instrument="test", unit=str(unit), fee_rate=str(rate)
    )
    info = dict(
        currency="USD",
        session="paper",
        instrument="test",
        packet="p",
        decision="start",
        side="LONG",
        observed=9,
    )
    model = dict(
        frozen_at=9, packet="p", currency="USD", training_known_at=8, expected_net_quote="-1"
    )
    entry = gap.sealed(dict(entry=info, horizon_seconds=60, models=dict(base=dict(forecast=model))))
    case = dict(
        freeze=entry["sha256"],
        observed=9,
        fill=10,
        decision="start",
        parents=["prior"],
        nominal="100",
        side="LONG",
        estimate="-1",
        choice="CLOSE",
        reached=False,
        window="MEASURED",
        known=80,
        reason="ISOLATED_WINDOW_ONLY",
        delta="-5.90",
        turn_minus_close=w["turn_minus_exit"],
    )
    training = dict(
        prior=dict(
            known=8,
            actual=dict(mark=D(1), execution=D(-1), fees=D(-1), funding=D(0)),
            size=D(100),
            side="LONG",
        )
    )
    return (
        case,
        entry,
        w,
        row,
        {"end": end},
        training,
        measure,
        dict(primary_seconds=60, book_lag_max_seconds=5),
    )


def test_paired_counterfactual_forecast_error_is_not_policy_value():
    result = gap.paired(*paired_input())
    assert result["path_reached"] is False
    assert D(result["observed"]) == D("5.90")
    assert D(result["candidate_minus_baseline"]) == D("-5.90")
    assert D(result["delta"]) == D("6.90")
    assert D(result["parts"]["fees"]["delta"]) == D("-1.10")


@pytest.mark.parametrize("reason", ["LATE", "END", "DEPTH", "FUNDING_UNRESOLVED"])
def test_missing_outcome_never_imputed_or_used_as_parent(reason):
    args = paired_input()
    args[0].update(window=reason, reason=reason, delta=None)
    args[2]["status"] = reason
    result = gap.paired(*args)
    assert result["expected"] == "-1" and result["observed"] is None and result["delta"] is None
    assert list(args[5]) == ["prior"]


def test_observation_without_forecast_cannot_acquire_a_retrospective_gap():
    args = paired_input()
    args[1]["body"]["models"]["base"]["forecast"] = None
    args[1]["sha256"] = gap.digest(args[1]["body"])
    args[0].update(
        freeze=args[1]["sha256"],
        reason="NO_FORECAST",
        choice=None,
        estimate=None,
        parents=[],
        delta=None,
    )
    result = gap.paired(*args)
    assert result["expected"] is result["delta"] is None and result["observed"] is not None
    assert "start" in args[5]


@pytest.mark.parametrize(
    "change",
    ["currency", "session", "instrument", "side", "freeze", "packet", "known", "lag", "window"],
)
def test_bad_pair_cannot_reach_the_breakdown(change):
    args = paired_input()
    if change in args[6]:
        args[6][change] = "wrong"
    elif change == "packet":
        args[1]["body"]["entry"]["packet"] = "different"
    elif change == "known":
        args[5]["prior"]["known"] = 9
    elif change == "lag":
        args[2]["lag_seconds"] = 6
    else:
        args[0][change] = "different"
    with pytest.raises(ValueError):
        gap.paired(*args)
