"""SL07 read-only diagnostics. Preserve the economic question and the evidence boundary."""

from collections import Counter
from decimal import Decimal as D, localcontext
import json
import re

from src.experiments import double_play_comparison_v1 as pricing
from src.experiments import research_quote_evidence_v1 as quote
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as digest


def require(ok, reason):
    if not ok:
        raise ValueError("DOUBLE_PLAY_GAP_" + reason)


def sealed(body):
    return dict(body=body, sha256=digest(body))


def signed(expected, observed):
    with localcontext() as ctx:
        # Keep the trailing digits of the rounded forecast when subtracting cash.
        ctx.prec = (
            max(expected.adjusted(), observed.adjusted(), 0)
            - min(expected.as_tuple().exponent, observed.as_tuple().exponent, 0)
            + 2
        )
        return str(observed - expected)


def spread(record, case, failures, instrument):
    """Read the actual SL07 measurement and follow the exact experiment into search."""
    quote.validate_quote_record(record)
    proof = record["research_quote_evidence"]
    plan = proof["plan"]
    follow = case["follow_up"]
    sr = follow["spread"]
    (row,) = record["dimension_results"]
    (trial,) = [v for v in case["measurements"] if v["artifact_id"] == sr["artifact"]]
    trial_id = trial["experiment_id"]
    (choice,) = [v for v in follow["choices"] if v["experiment_id"] == trial_id]
    require(
        record["experiment_id"] == trial_id
        and record["observed_surface"] == "RESEARCH_PUBLIC_QUOTE"
        and record["reality_gap_record_id"] == sr["gap_id"]
        and sr["proof_digest"] == quote.evidence_digest(proof)
        and plan["scheduled_contract"] == sr["contract"]
        and sr["contract"]["native"] == instrument
        and sr["contract"]["tolerance_bps"] == row["threshold"]
        and sr["registered"] == plan["registered"]
        and sr["received"] == proof["received"]
        and sr["expected_bps"] == row["expected"]
        and sr["observed_bps"] == row["observed"],
        "QUOTE",
    )
    delta = row["observed"] - row["expected"]
    reject = abs(delta) > row["threshold"]
    ids = sr["failure_ids"]
    require(
        delta == row["delta"] == follow["delta_bps"]
        and abs(delta) == row["abs_delta"]
        and row["status"] == ("EXCEEDS_THRESHOLD" if reject else "WITHIN_THRESHOLD")
        and sr["disposition"]
        == record["overall_disposition"]
        == ("REJECTED_REALITY_GAP" if reject else "WITHIN_THRESHOLD")
        and len(ids) == int(reject)
        and ids == choice["duplicate"]["assessment"]["matching_failure_record_ids"]
        and choice["status"]
        == ("REJECTED_DUPLICATE_WITHOUT_RETEST" if reject else "ALREADY_MEASURED"),
        "DISPOSITION",
    )
    if reject:
        failure = failures[ids[0]]
        require(
            failure["failure_record_id"] == ids[0]
            and failure["experiment_id"] == trial_id
            and failure["failed_gate"] == record["failed_gate"] == "REALITY_GAP_GATE"
            and failure["failure_class"] == sr["disposition"],
            "FAILURE",
        )
    tick = json.loads(proof["response_utf8"])["data"][0]
    return dict(
        source=sr,
        experiment=trial,
        dimension=row,
        event_ms=tick["ts"],
        bid=tick["bidPx"],
        ask=tick["askPx"],
        meta=follow["meta"],
        search=follow["search"],
        decision=choice["status"],
        scope="QUOTED_HALF_SPREAD_ONLY",
        execution="NO_FILL",
        model="NO_SIGNAL_TEST",
        automatic_cost_update=False,
    )


def components(row, end, window, unit, rate):
    """Express TURN plus terminal liquidation minus CLOSE as signed cash effects."""
    old, target = D(row["old"]), D(row["target"])
    start_mark, end_mark = D(row["mark"]), D(end["mark"])
    require(
        old * target < 0
        and unit > 0
        and rate >= 0
        and min(start_mark, end_mark) > 0
        and end["deadline"] == row["deadline"] > window["known_at"] == end["observed"]
        and end["decision"] == window["end"],
        "SETTLEMENT",
    )
    execution = fees = D(0)
    for name, change, source, sign in (
        ("turn", target - old, row, 1),
        ("turn_end", -target, end, 1),
        ("close", -old, row, -1),
    ):
        leg = window["legs"][name]
        levels = [(D(p), D(q)) for p, q in leg["levels"]]
        amount = sum(p * q for p, q in levels) * unit
        fee = amount * rate
        cash = -amount if change > 0 else amount
        require(
            leg["decision"] == source["decision"]
            and D(leg["change"]) == change
            and leg["side"] == ("BUY" if change > 0 else "SELL")
            and all(min(p, q) > 0 for p, q in levels)
            and sum(q for _, q in levels) == abs(change)
            and amount == D(leg["turnover"])
            and fee == D(leg["fee"])
            and cash - fee == D(leg["net"]),
            "LEG",
        )
        execution += sign * (cash + change * unit * D(source["mark"]))
        fees -= sign * fee
    result = dict(
        mark=target * unit * (end_mark - start_mark), execution=execution, fees=fees, funding=D(0)
    )
    require(
        sum(result.values())
        == D(window["turn_minus_exit"])
        == D(window["flows"]["U"]) - D(window["flows"]["S"]),
        "CASH",
    )
    return result


def breakdown(parents, nominal, expected, actual):
    """Use exactly the frozen training set. Expose decimal division residue separately."""
    parts = {}
    for name, value in actual.items():
        mean = sum(v[name] / size for v, size in parents) / len(parents)
        estimate = mean * nominal
        parts[name] = dict(
            expected=str(estimate), observed=str(value), delta=signed(estimate, value)
        )
    with localcontext() as ctx:
        ctx.prec *= 3
        residual = expected - sum(D(v["expected"]) for v in parts.values())
        diff = signed(expected, sum(actual.values()))
        require(sum(D(v["delta"]) for v in parts.values()) - residual == D(diff), "DECOMPOSITION")
    return dict(
        delta=diff, parts=parts, rounding_delta=str(-residual), causal_attribution="UNRESOLVED"
    )


def paired(case, entry, window, row, by_id, training, measure, timing):
    horizon = timing["primary_seconds"]
    base = dict(
        status=case["reason"],
        expected=case.get("estimate"),
        observed=None,
        delta=None,
        path_reached=case["reached"],
        choice=case.get("choice"),
        candidate_minus_baseline=case.get("delta"),
        exit_minus_hold=case.get("exit_minus_hold"),
        side=case.get("side"),
        nominal=case.get("nominal"),
        data={
            k: v
            for k, v in window.items()
            if k
            in (
                "clock",
                "status",
                "target_time",
                "book_time",
                "receipt",
                "end",
                "lag_seconds",
                "depth_missing",
                "blocked",
            )
        },
        start_book=row["book_sha256"],
        window_digest=digest(window),
    )
    if entry is None:
        require(case["status"] == "INADMISSIBLE" and row["cohort"] != "COMMON_EXIT", "EXCLUDED")
        return base
    f = entry["body"]
    key = case["decision"]
    info = f["entry"]
    model = f["models"]["base"]["forecast"]
    require(
        entry["sha256"] == case["freeze"] == digest(f)
        and info["decision"] == key
        and all(info[k] == measure[k] for k in ("session", "currency", "instrument"))
        and info["side"] == case["side"]
        and f["horizon_seconds"] == horizon
        and info["observed"] == case["observed"] < case["fill"] == row["stamp"]
        and window["target_time"] == case["fill"] + horizon
        and case["window"] == window["status"],
        "BINDING",
    )
    parents = [training[k] for k in case["parents"]]
    nominal = D(case["nominal"])
    base.update(
        freeze=case["freeze"],
        parents=case["parents"],
        observed_at=case["observed"],
        fill=case["fill"],
    )
    if parents:
        known = max(p["known"] for p in parents)
        require(
            all(p["side"] == case["side"] for p in parents)
            and known == model["training_known_at"] < model["frozen_at"] == case["observed"]
            and model["packet"] == info["packet"]
            and model["currency"] == measure["currency"]
            and model["expected_net_quote"] == case["estimate"],
            "MODEL",
        )
        base.update(training_known_at=known)
    else:
        require(model is None and case["estimate"] is None, "MISSING")
    if window["status"] != "MEASURED":
        return base
    end = by_id[window["end"]]
    require(
        window["target_time"] <= window["book_time"] <= window["receipt"] == case["known"]
        and window["lag_seconds"] <= timing["book_lag_max_seconds"]
        and case["turn_minus_close"] == window["turn_minus_exit"],
        "OBSERVATION",
    )
    actual = components(row, end, window, D(measure["unit"]), D(measure["fee_rate"]))
    training[key] = dict(side=case["side"], known=case["known"], actual=actual, size=nominal)
    base.update(
        observed=case["turn_minus_close"],
        end_book=end["book_sha256"],
        actual={k: str(v) for k, v in actual.items()},
    )
    if parents:
        base.update(
            breakdown(
                [(p["actual"], p["size"]) for p in parents], nominal, D(case["estimate"]), actual
            )
        )
    return base


def historical(review, measure, prediction, archive, points, history, read_record, timing):
    claim = review["claim"]
    primary = timing["primary_seconds"]
    require(
        primary == claim["horizon"]["forecast_seconds"]
        and measure["session"] == claim["session"]
        and measure["currency"] == claim["currency"]
        and len(points) == len(measure["rows"]),
        "SESSION",
    )
    by_id = {r["decision"]: r for r in measure["rows"]}
    entries = {
        r["frozen"]["body"]["entry"]["decision"]: r["frozen"]
        for r in prediction["horizons"][str(primary)]["rows"]
    }
    times = [p.book_time for p in points]
    exits = [(i, r) for i, r in enumerate(measure["rows"]) if r["role"] == "EXIT"]
    records = []
    training = {}
    for case, link, (i, row) in zip(review["cases"], archive["links"], exits, strict=True):
        parent = case["historical"]["parent"]
        original = history["cases"][parent]
        key = case["decision"]
        require(
            key == link["decision"] == row["decision"] == points[i].decision
            and parent == link["research"]["parent"] == row["parent"],
            "LINEAGE",
        )
        window = pricing.window(points, times, i, primary)
        require(digest(window) == digest(row["windows"][str(primary)]), "REPRICE")
        evidence = paired(
            case, entries.pop(key, None), window, row, by_id, training, measure, timing
        )
        raw = read_record(link, original["follow_up"]["spread"]["gap_id"])
        public = spread(raw, original, history["failures"], measure["instrument"])
        records.append(
            sealed(
                dict(
                    decision=key,
                    parent=parent,
                    claim=digest(claim),
                    case=digest(case),
                    paper=evidence,
                    public_quote=public,
                )
            )
        )
    require(not entries, "COVERAGE")
    return dict(
        session=claim["session"],
        claim=claim,
        instrument=measure["instrument"],
        unit=measure["unit"],
        fee_rate=measure["fee_rate"],
        timing=timing,
        metric="TURN_MINUS_CLOSE_NET_QUOTE",
        scope="SEEN_PAPER_DIAGNOSTIC",
        threshold=None,
        failure_memory_write=False,
        future=follow_up(claim, None, None),
        cases=records,
        counts=dict(Counter(r["body"]["paper"]["status"] for r in records)),
    )


def follow_up(
    claim, forecast, receipt, *, trusted_plan=None, trusted_forecast=None, trusted_receipt=None
):
    """Check a join after upstream authentication. Never certify independence here.

    The externally pinned plan precedes the session. A second pin fixes the actual
    decision before its outcome. Neither pin may be inferred from a submitted receipt.
    """
    waiting = dict(
        status="WAITING_FOR_STEPS_25_27",
        claim=digest(claim),
        authority="NONE",
        training_allowed=False,
        automatic_cost_update=False,
        threshold=None,
        delta=None,
    )
    if forecast is None:
        require(receipt is None, "ORPHAN")
        return waiting
    plan = forecast["plan"]
    require(
        digest(plan) == trusted_plan
        and digest(forecast) == trusted_forecast
        and plan["claim"] == digest(claim)
        and plan["candidate"] == claim["candidate"]
        and plan["baseline"] == claim["baseline"]
        and plan["question"] == claim["question"]
        and plan["costs"] == claim["costs"]
        and plan["currency"] == claim["currency"]
        and plan["horizon_seconds"] == claim["horizon"]["forecast_seconds"]
        and plan["metric"] == "TURN_MINUS_CLOSE_NET_QUOTE"
        and plan["role"] == "PAPER_5"
        and plan["session"] != claim["session"]
        and plan["dataset"] != claim["dataset"]
        and plan["selection_ns"]
        < plan["session_start_ns"]
        <= forecast["observed_ns"]
        <= forecast["freeze_ns"]
        < forecast["fill_ns"]
        and forecast["training_end_ns"] < plan["session_start_ns"]
        and forecast["side"] in ("LONG", "SHORT")
        and all(
            isinstance(v, str) and v.strip()
            for v in (plan["instrument"], forecast["decision"], plan["session"])
        )
        and all(
            re.fullmatch("[a-f0-9]{64}", v)
            for v in (plan["dataset"], plan["parameters"], plan["version"])
        )
        and type(plan["horizon_seconds"]) is int
        and plan["horizon_seconds"] > 0
        and type(plan["max_lag_ns"]) is int
        and plan["max_lag_ns"] >= 0,
        "PLAN",
    )
    expected = D(forecast["expected"])
    require(
        expected.is_finite() and D(forecast["nominal"]).is_finite() and D(forecast["nominal"]) > 0,
        "VALUE",
    )
    if receipt is None:
        return dict(waiting, forecast=trusted_forecast)
    target = forecast["fill_ns"] + plan["horizon_seconds"] * 10**9
    require(
        digest(receipt) == trusted_receipt
        and receipt["forecast"] == trusted_forecast
        and digest(receipt["loaded"]) == trusted_plan
        and all(receipt[k] == forecast[k] for k in ("side", "decision", "nominal", "fill_ns"))
        and all(
            type(v) is int and v > 0
            for v in (
                plan["selection_ns"],
                plan["session_start_ns"],
                forecast["observed_ns"],
                forecast["freeze_ns"],
                forecast["fill_ns"],
                forecast["training_end_ns"],
                receipt["target_ns"],
                receipt["book_ns"],
                receipt["known_ns"],
            )
        )
        and receipt["target_ns"] == target <= receipt["book_ns"] <= target + plan["max_lag_ns"]
        and receipt["known_ns"] >= receipt["book_ns"]
        and receipt["status"] == "MEASURED"
        and receipt["training_used"] is False
        and receipt["holdout"] is True
        and receipt["first_eligible_book"] is True,
        "RECEIPT",
    )
    turn, close = D(receipt["turn_net"]), D(receipt["close_net"])
    require(turn.is_finite() and close.is_finite(), "FLOW")
    actual = D(signed(close, turn))
    return sealed(
        dict(
            waiting,
            status="MATCHED_CONTRACT_ONLY",
            forecast=trusted_forecast,
            observation=trusted_receipt,
            expected=str(expected),
            observed=str(actual),
            delta=signed(expected, actual),
        )
    )
