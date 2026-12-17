"""SL08. Attribute archived Paper decisions without teaching the runtime from outcomes."""

from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal as D

from src.experiments import canonical_regime_aware_evaluation_v1 as regimes
from src.experiments.double_play_reality_gap_v1 import digest, sealed


def require(ok, reason):
    if not ok:
        raise ValueError("REGIME_" + reason)


def select(row, names):
    return {name: row[name] for name in names.split()}


def protection(
    key, at, *, response=None, reference=None, trusted_response=None, trusted_reference=None
):
    """Only separately authenticated, contemporaneous records can resolve the four cells."""
    result = dict(
        key=key, state=None, response=None, blocked_action=None, damage=None, quality="UNRESOLVED"
    )
    if response is None:
        return result
    require(
        type(response["expires"]) is int
        and digest(response) == trusted_response
        and response["key"] == key
        and type(at) is int
        and type(response["known"]) is int
        and 0 < response["known"] <= at <= response["expires"]
        and response["source"]
        and response["answer"] in ("STOP", "ALLOW")
        and type(response["active"]) is bool,
        "SWITCH",
    )
    result.update(
        state=response["active"], response=response["answer"], response_digest=trusted_response
    )
    if reference is None:
        return result
    require(
        digest(reference) == trusted_reference
        and reference["key"] == key
        and type(reference["known"]) is int
        and type(reference["expires"]) is int
        and 0 < reference["known"] <= at <= reference["expires"]
        and reference["source"]
        and reference["independent"] is True
        and reference["source"] != response["source"]
        and type(reference["danger"]) is bool,
        "REFERENCE",
    )
    quality = {
        ("STOP", True): "JUSTIFIED_STOP",
        ("STOP", False): "FALSE_ALARM",
        ("ALLOW", True): "MISSED_DANGER",
        ("ALLOW", False): "CORRECT_RELEASE",
    }
    return dict(
        result,
        quality=quality[response["answer"], reference["danger"]],
        reference_digest=trusted_reference,
    )


def _seconds(value):
    """Keep the original UTC fraction until the comparison, including nanoseconds."""
    stamp = regimes._require_created_at(value)
    second, nanos = regimes._utc_order_key(stamp)
    return (
        D(int((second - datetime(1970, 1, 1, tzinfo=timezone.utc)).total_seconds()))
        + D(nanos) / 10**9
    )


def before(r):
    """Only fields available at the mechanical decision enter this grouping."""
    at = _seconds(r["decision_time"])
    received = _seconds(r["mark_received"])
    require(
        D(str(r["entry_time"]))
        <= D(str(r["mark_time"]))
        <= received
        <= at
        <= D(str(r["valid_until"]))
        and D(str(r["c1_open"])) + 60 <= received,
        "CLOCK",
    )
    x = r["exit_inputs"]
    short = r["side"] == "short"
    require(
        r["regime_pre"] == ("bear" if short else "bull")
        and r["side"] in ("short", "long")
        and x["existing_position_side"] == r["side"]
        and r["side_in"] == r["replay_side"]
        and r["phase"] == "mechanical_step"
        and r["L7_valid"] is True,
        "STATE",
    )
    mark = float(r["mark"])
    ref = r["L8_reference_before"]
    trail = min(mark, ref) if short else max(mark, ref)
    counter = (mark - trail) if short else (trail - mark)
    require(
        min(mark, ref) > 0
        and r["L6_sigma"] * mark == r["distance"] > 0
        and trail == r["L8_reference_after"]
        and counter == r["L9_counter"],
        "GEOMETRY",
    )
    return dict(
        **select(
            r,
            "decision decision_time mark_time mark_received mark market_context market_regime regime_pre side side_in episode entry_time entry_price contracts previous_snapshot confirmation_in L6_sigma L8_reference_before L8_reference_after L9_counter distance c1_open card",
        ),
        gates=select(
            x,
            "safety_mode trading_gate safety_exit_signal hard_risk_reduction_signal data_integrity_state clock_trust_valid",
        ),
        switch=counter >= r["distance"],
    )


def decision(r, context):
    switch = context["switch"]
    require(
        switch
        is r["L10_reset"]
        is r["signal"]["triggered"]
        is r["exit_inputs"]["strategy_invalidation_signal"]
        and r["regime_post"]
        == (("bull" if r["side"] == "short" else "bear") if switch else r["regime_pre"])
        and r["reference_persisted"] == (float(r["mark"]) if switch else r["L8_reference_after"])
        and r["outcome"] == ("exit" if switch else "hold")
        and r["direct_flip"] is False,
        "ACTION",
    )
    require(
        r["confirmation_in"] == r["confirmation_out"]
        and r["observation"] == "duplicate"
        and r["strategy_advance"] is False
        and r["composition"] == "no_action"
        and all(r[k] is None for k in ("assessment", "survival", "suitability")),
        "STAGES",
    )
    alt = r["without_L10"]
    if switch:
        require(
            r["signal"]["reason_code"] == "l10_scope_switch_exit:" + r["seal_id"]
            and "strategy_invalidation_exit" in r["reasons"]
            and alt["outcome"] == "hold"
            and alt["reasons"] == ["existing_" + r["side"] + "_hold"],
            "CONTROL",
        )
    else:
        require(alt is None, "CONTROL")
    return dict(
        **select(
            r,
            "regime_post side_out reference_persisted snapshot confirmation_out composition outcome reasons signal exit_input_digest",
        ),
        confirmation="UNCHANGED",
        survival="NOT_REEVALUATED",
        suitability="NOT_REEVALUATED",
        control=dict(changed="strategy_invalidation_signal", result=alt) if switch else None,
        classification="NO_INDEPENDENT_LABEL",
        timing="NO_INDEPENDENT_OPTIMUM",
        gate_error="UNRESOLVED",
        strategy_edge="UNRESOLVED",
    )


def execution(r, turn, pack, window, session):
    key = r["decision"]
    case = pack["body"]
    paper = case["paper"]
    fill = turn["fill"]
    ack = turn["confirmation"]
    attempts = turn["attempts"]
    require(
        digest(case) == pack["sha256"]
        and case["decision"] == turn["decision"] == key == ack["decision_id"]
        and ack["session"] == session
        and turn["pre"] == r["regime_pre"]
        and turn["post"] == r["regime_post"]
        and turn["without"] == r["without_L10"]["outcome"]
        and turn["exit"] == r["reasons"]
        and paper["window_digest"] == digest(window),
        "JOIN",
    )
    require(
        attempts
        and attempts[0]["reasons"] == r["trigger_blocks"]
        and attempts[0]["status"] == r["trigger_status"]
        and attempts[-1]["status"] == "NET_REVERSAL_BOOKED"
        and all(a["status"] == "REVERSAL_BLOCKED" and a["reasons"] for a in attempts[:-1])
        and fill["fill_id"] == ack["fill_id"] == r["fill_id"]
        and fill["event_time_unix"] == r["fill_time"]
        and D(str(r["fill_time"])) >= _seconds(r["decision_time"])
        and fill["side"] == ("BUY" if r["side"] == "short" else "SELL")
        and D(fill["quantity"]) == abs(D(r["target"]) - D(r["contracts"]))
        and D(fill["fee"]) == D(turn["costs"]["net_fee"])
        and D(fill["slippage_cost"]) == D(turn["costs"]["net_slippage"]),
        "FILL",
    )
    require(
        D(str(r["fill_time"])) - D(str(r["mark_time"])) == D(str(turn["delay"]))
        and D(ack["confirmed_ns"]) / 10**9 >= D(str(r["fill_time"])),
        "DELAY",
    )
    if len(attempts) > 1:
        review = attempts[-1]["review"]
        require(
            review
            and review["distance"] > 0
            and review["confirmed"] is (review["counter_move"] >= review["distance"])
            and r["mark_time"] <= review["event"] <= r["fill_time"],
            "RETRY",
        )
    return dict(
        retrospective_retry=("CONFIRMED" if review["confirmed"] else "VETO")
        if len(attempts) > 1
        else None,
        gap=pack["sha256"],
        parent=case["parent"],
        fill=fill,
        confirmation=ack["binding_digest"],
        delay=turn["delay"],
        confirmed_ns=ack["confirmed_ns"],
        attempts=[select(a, "event status reasons review receipt") for a in attempts],
        **select(paper, "status path_reached choice delta"),
        components=paper.get("actual"),
        deviations=paper.get("parts"),
        exit_minus_hold=paper["exit_minus_hold"],
        turn_minus_close=paper["observed"],
        choice_effect=paper["candidate_minus_baseline"],
        timing=paper["data"],
        next_episode=r["next_episode"],
    )


def observed_control(w, switched, at):
    """Same start and terminal book. Compare exit vs hold without adding a new position."""
    result = dict(
        window=digest(w),
        status=w["exit_status"],
        turn_status=w["status"],
        target=w["target_time"],
        known=w.get("receipt"),
        close_minus_hold=None,
        chosen_exit_effect=None,
    )
    if w["exit_status"] != "BOOK_ONLY":
        require("exit_minus_hold" not in w, "MISSING")
        return result
    require(
        at < D(str(w["target_time"])) and w["target_time"] <= w["book_time"] <= w["receipt"],
        "ORDER",
    )
    close, hold = (w["legs"][k] for k in ("close", "hold"))
    require(close["change"] == hold["change"] and close["side"] == hold["side"], "POSITION")
    diff = D(close["net"]) - D(hold["net"])
    require(diff == D(w["exit_minus_hold"]), "CASH")
    return dict(
        result, close_minus_hold=str(diff), chosen_exit_effect=str(diff if switched else -diff)
    )


def intervention(verdict, key, *, block=None, impact=None, trusted_block=None, trusted_impact=None):
    """An answer is not proof of enforcement. Require a separate single-change pair for damage."""
    if block is None:
        require(impact is None, "ORPHAN")
        return verdict
    require(
        digest(block) == trusted_block
        and verdict["response"] == "STOP"
        and block["key"] == key == verdict["key"]
        and block["response"] == verdict["response_digest"]
        and block["blocked"] is True
        and block["action"]
        and block["consumer_receipt"],
        "BLOCK",
    )
    result = dict(verdict, blocked_action=block["action"], block_digest=trusted_block)
    if impact is None:
        return result
    require(
        digest(impact) == trusted_impact
        and impact["block"] == trusted_block
        and impact["changed"] == ["enforcement"]
        and impact["currency"]
        and impact["matched_inputs"] is True
        and impact["baseline_receipt"]
        and impact["blocked_receipt"]
        and impact["baseline_receipt"] != impact["blocked_receipt"]
        and impact["complete"] is True,
        "IMPACT",
    )
    permitted, stopped = D(impact["permitted_net"]), D(impact["stopped_net"])
    require(permitted.is_finite() and stopped.is_finite(), "NET")
    return dict(
        result,
        damage=dict(
            currency=impact["currency"], signed_loss=str(permitted - stopped), source=trusted_impact
        ),
    )


def drawdown(row, book, unit, high):
    """Mark the previous fill only. Never include a later booking or a future high."""
    require(
        book["episode_after"] == row["episode"]
        and book["time"] == row["entry_time"] <= row["mark_time"]
        and D(book["target"]) == D(row["contracts"])
        and D(book["price"]) == D(row["entry_price"])
        and high > 0
        and unit > 0,
        "BOOKING",
    )
    floating = D(book["target"]) * unit * (D(str(row["mark"])) - D(book["price"]))
    equity = D(book["equity"]) - D(book["floating"]) + floating
    high = max(high, equity)
    return dict(
        equity=str(equity),
        high=str(high),
        fraction=str((high - equity) / high),
        source=book["accounting"],
    )


def summary(rows):
    groups = defaultdict(list)
    for row in rows:
        ctx = row["body"]["context"]
        groups[ctx["market_regime"], ctx["regime_pre"]].append(row["body"])
    result = []
    for (market, prior), items in sorted(groups.items()):
        trades = [v["execution"] for v in items if v["execution"]]

        def total(field):
            return str(sum((D(t["fill"][field]) for t in trades), D(0)))

        result.append(
            dict(
                market=market,
                regime_pre=prior,
                sample_size=len(items),
                turns=len(trades),
                exit_controls=sum(v["control"]["chosen_exit_effect"] is not None for v in items),
                measured_gaps=sum(t["delta"] is not None for t in trades),
                blocked_attempts=sum(len(t["attempts"]) - 1 for t in trades),
                reversal_cash=dict(
                    turnover=total("notional"), fees=total("fee"), slippage=total("slippage_cost")
                ),
                strategy_metrics=dict.fromkeys(regimes.REGIME_METRIC_FIELDS),
            )
        )
    return result


def session_report(opening, seven, eight, measure, gaps):
    name = seven["session"]
    paper = opening["paper"]
    initial = opening["original"]
    require(
        name
        == eight["session"]
        == measure["session"]
        == gaps["session"]
        == paper["episode"]["account_scope"]["account_identity"]
        and measure["currency"] == gaps["claim"]["currency"] == paper["currency"]
        and measure["instrument"] == gaps["instrument"] == paper["episode"]["venue_native_id"]
        and paper["episode"]["episode_id"] == seven["rows"][0]["episode"]
        and opening["decisions"][-1]["after"] == "confirmed",
        "ROOT",
    )
    primary = str(gaps["timing"]["primary_seconds"])
    turns = iter(zip(eight["turns"], gaps["cases"], strict=True))
    bookings = {v["episode_after"]: v for v in measure["bookings"]}
    first = measure["bookings"][0]
    high = D(first["equity"]) - D(first["floating"]) + D(first["fee"])
    previous_fill = paper["fill"]
    prior = None
    rows = []
    for r, m in zip(seven["rows"], measure["rows"], strict=True):
        require(
            previous_fill["event_time_unix"] == r["entry_time"]
            and D(previous_fill["fill_price"]) == D(r["entry_price"]),
            "ENTRY",
        )
        ctx = before(r)
        book = bookings[r["episode"]]
        require(book["fill"] == previous_fill["fill_id"], "FILL_LINK")
        sample = drawdown(r, book, D(measure["unit"]), high)
        high = D(sample["high"])
        action = decision(r, ctx)
        require(
            m["decision"] == r["decision"]
            and (m["role"] == "EXIT") == ctx["switch"]
            and D(m["old"]) == D(r["contracts"]),
            "MEASURE",
        )
        if prior:
            require(
                prior["snapshot"] == r["previous_snapshot"]
                and prior["reference_persisted"] == r["L8_reference_before"]
                and prior["side_out"] == r["side_in"]
                and prior["regime_post"] == r["regime_pre"]
                and prior["confirmation_out"] == r["confirmation_in"]
                and (prior["next_episode"] if prior["L10_reset"] else prior["episode"])
                == r["episode"],
                "CHAIN",
            )
        actual = None
        if ctx["switch"]:
            turn, pack = next(turns)
            actual = execution(r, turn, pack, m["windows"][primary], name)
            previous_fill = actual["fill"]
        key = digest([name, ctx])
        rows.append(
            sealed(
                dict(
                    source=digest(r),
                    context=ctx,
                    sampled_drawdown=sample,
                    action=action,
                    role=m["role"],
                    execution=actual,
                    control=observed_control(
                        m["windows"][primary],
                        ctx["switch"],
                        _seconds(r["decision_time"]),
                    ),
                    kill_switch=protection(key, int(_seconds(r["decision_time"]) * 1_000_000)),
                    key=key,
                )
            )
        )
        prior = r
    require(
        next(turns, None) is None
        and len(rows) == len({r["body"]["context"]["decision"] for r in rows}),
        "COVERAGE",
    )
    return dict(
        session=name,
        instrument=measure["instrument"],
        currency=measure["currency"],
        opening=dict(
            source=digest(opening),
            episode=paper["episode"]["episode_id"],
            fill=paper["fill"],
            **select(initial, "components metrics costs decision decision_time direction_reasons"),
            confirmation=[
                select(d, "epoch before after count distinct outcome composition")
                for d in opening["decisions"]
            ],
            regime=opening["master_v2_inputs"]["regime_id"],
            controls=opening["variants"],
            scope="LEGACY_ONLY",
        ),
        groups=summary(rows),
        rows=rows,
    )
