"""Non-authorizing flat-versus-wait experiment. No TURN labels or runtime apply."""

from dataclasses import asdict, replace
from datetime import datetime
from decimal import Decimal as D
from hashlib import sha256
import json
import re
from math import isfinite, sqrt
from statistics import fmean, stdev

from src.experiments.canonical_research_prepared_execution_v1 import (
    digest_v1 as digest,
    publish_v1,
    read_v1,
)
from src.experiments.slot_entry_economics_v1 import compare_entry_card_v1
from src.ops.slot_entry_followup_v1 import _measure, _observation

TARGET = "FLAT_VS_WAIT_SIMPLE_GROSS_FRACTION_V1"


def check(ok, reason):
    if not ok:
        raise ValueError("FLAT_STUDY_" + reason)


def register(instrument, native, side, minutes, at, holdout, max_lag=0):
    check(
        instrument
        and native
        and side in ("BUY", "SELL")
        and type(minutes) is int
        and type(max_lag) is int
        and 0 <= max_lag < 60
        and minutes > 0
        and 0 < at < holdout
        and isfinite(holdout),
        "PLAN",
    )
    return dict(
        target=TARGET,
        instrument=instrument,
        native=native,
        side=side,
        minutes=minutes,
        registered=at,
        holdout=holdout,
        max_lag=max_lag,
        control="WAIT",
        authority="NONE",
    )


def fit(plan, observations):
    """Expanding mean of non-overlapping directional returns, ordered by knowledge."""
    check(
        plan
        == register(
            plan["instrument"],
            plan["native"],
            plan["side"],
            plan["minutes"],
            plan["registered"],
            plan["holdout"],
            plan["max_lag"],
        ),
        "TARGET",
    )
    values = []
    sessions = set()
    seen = set()
    version = digest(plan)
    steps = []
    last = plan["registered"]
    for row in observations:
        start, known = row["start"], row["known"]
        check(
            row["plan"] == digest(plan)
            and row["session"]
            and row["source"]
            and row["source"] not in seen
            and last < start
            and start + plan["minutes"] * 60 == row["end"] <= known < plan["holdout"],
            "PARTITION",
        )
        a, b = row["first"], row["last"]
        check(all(type(x) in (float, int) and isfinite(x) and x > 0 for x in (a, b)), "MARK")
        values.append((1 if plan["side"] == "BUY" else -1) * (b - a) / a)
        sessions.add(row["session"])
        seen.add(row["source"])
        last = known
        step = dict(
            parent=version,
            receipt=digest(row),
            known=known,
            count=len(values),
            gross=fmean(values),
            standard_error=stdev(values) / sqrt(len(values)) if len(values) > 1 else None,
        )
        version = digest(step)
        steps.append(step)
    check(len(values) >= 2, "COLD_START")
    return dict(
        plan=plan, rows=observations, versions=steps, version=version, sessions=sorted(sessions)
    )


def save(path, model):
    check(fit(model["plan"], model["rows"]) == model, "LINEAGE")
    publish_v1(path, model)
    return load(path, model["version"])


def load(path, version):
    model = read_v1(path)
    check(model["version"] == version and fit(model["plan"], model["rows"]) == model, "LINEAGE")
    return model


def _unix(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    check(dt.tzinfo is not None, "CLOCK")
    return dt.timestamp()


def forecast(model, session, card, review, *, limit, now, valid_until):
    """Read-only pre-size. Recompute the exact book and stress for that many contracts."""
    plan = model["plan"]
    check(model == fit(plan, model["rows"]), "LINEAGE")
    side = plan["side"]
    check(
        session
        and session not in model["sessions"]
        and plan["holdout"] < now
        and review["observed_unix"] == now < valid_until
        and isfinite(valid_until),
        "HOLDOUT",
    )
    check(
        isinstance(review["card_version"], str)
        and re.fullmatch("[0-9a-f]{64}", review["card_version"]),
        "CARD",
    )
    check(
        review["instrument_id"] == plan["instrument"]
        and review["venue_native_id"] == plan["native"],
        "INSTRUMENT",
    )
    capacity = review["sides"][side]
    check(capacity["capacity_admitted"] and type(limit) is D and limit.is_finite(), "CAPACITY")
    qty = min(limit, D(capacity["capacity_contracts"]))
    check(qty >= D(capacity["minimum_contracts"]), "QUANTITY")
    card_result = compare_entry_card_v1(
        card, now=now, side=side, quantity_contracts=qty, horizon_minutes=plan["minutes"]
    )
    report = card_result["body"]
    x = report["inputs"]
    check(all(review.get(k) == v for k, v in report["review"].items()), "REVIEW")
    check(
        x["mode"] in ("PAPER", "RANKED_SHADOW")
        and valid_until < x["deadline"]
        and "COSTS_EXCEED_AVAILABLE_CAPITAL" not in report["reasons"],
        "FUNDS_OR_DEADLINE",
    )
    # Quote per USDC. The existing card owner checks funding, book, mark, bars and FX.
    estimate = model["versions"][-1]
    gross = estimate["gross"]
    net = gross * float(report["notional_quote"]) - float(report["total_cost_quote"])
    check(isfinite(net), "NET")
    return dict(
        schema=TARGET,
        authority="NONE",
        session=session,
        model=model["version"],
        plan=plan,
        card=card_result,
        card_version=review["card_version"],
        limit=str(limit),
        valid_until=valid_until,
        holding_seconds=plan["minutes"] * 60,
        gross=gross,
        standard_error=estimate["standard_error"],
        expected_net_quote=net,
        choice="ENTER" if net > 0 else "WAIT",
        control_net_quote=0,
    )


def bind(inp, prediction, model, card, review, *, quantity, session, at):
    """A detached replay only. Neither this function nor a positive result issues a permit."""
    from trading.master_v2.double_play_entry_exit_policy_v0 import (
        ExistingPositionSide,
        PositionState,
    )
    from src.ops.slot_entry_review_v1 import _compare

    c = inp.canonical_market_context
    check(
        inp.venue_flat
        and inp.position_state == PositionState.FLAT_RECONCILED
        and inp.existing_position_side == ExistingPositionSide.NONE
        and inp.offline_flat_evidence is None,
        "POSITION",
    )
    check(
        prediction
        == forecast(
            model,
            session,
            card,
            review,
            limit=D(prediction["limit"]),
            now=review["observed_unix"],
            valid_until=prediction["valid_until"],
        ),
        "CHANGED",
    )
    report = prediction["card"]["body"]
    x = report["inputs"]
    check(
        at == _unix(c.decision_time)
        and report["decision_unix"] <= at < prediction["valid_until"]
        and at + prediction["holding_seconds"] < x["deadline"]
        and report["event"] == _unix(c.market_event_time),
        "CLOCK",
    )
    check(type(quantity) is D and quantity == D(report["quantity_contracts"]), "QUANTITY")
    observed = {}
    _compare(inp, card, review, x["mode"], observed)
    check(observed["observed_side"] == report["side"], "DIRECTION")
    metrics = report["metric_inputs"].copy()
    check(
        x["mode"] == "PAPER"
        and report["margin_proxy_available"]
        and metrics["liquidation_buffer_ratio"] > 0,
        "MARGIN",
    )
    check(
        all(v is not None for v in metrics.values())
        and all(v is not None for v in report["cost_inputs"].values())
        and all(
            report["review"][k] for k in ("binding", "budget_digest", "book_digest", "mark_digest")
        )
        and x["contract"]
        and x["sources"]
        and x["policy"],
        "INCOMPLETE",
    )
    # Completeness covers this simulated account only. The funding horizon,
    # book, reserves and finalized contiguous marks were revalidated above.
    metrics["data_completeness_complete"] = True
    body = dict(
        target=TARGET,
        source=digest(prediction),
        parent=inp.input_digest,
        replay=inp.replay_id,
        epoch=inp.trading_epoch,
        instrument=inp.instrument_id,
        context=c.input_digest,
        decision=c.decision_time,
        side=report["side"],
        policy=asdict(inp.policies.survival),
        metrics=metrics,
        costs=dict(report["cost_inputs"], expected_gross_edge=prediction["gross"]),
    )
    raw = json.dumps(body, sort_keys=True, allow_nan=False)
    return replace(
        inp,
        input_digest=sha256(raw.encode()).hexdigest(),
        offline_flat_evidence=raw,
        regime_bull_bear_switch_evidence_path=None,
    )


def settle(prediction, anchor, later_card, later_review):
    """Strict horizon. Missing or late depth is unknown, never a zero label."""
    check(digest(prediction) == anchor and prediction["schema"] == TARGET, "PREDECESSOR")
    r = prediction["card"]["body"]
    x = r["inputs"]
    start = r["decision_unix"]
    target = start + prediction["holding_seconds"]
    check(
        x["mode"] == "PAPER"
        and later_review["instrument_id"] == r["review"]["instrument_id"]
        and later_review["lane_id"] == r["review"]["lane_id"],
        "SCOPE",
    )
    from src.ops.master_v2_card_precheck_v1 import review_entry_cards_v1

    lane = later_review["lane_id"]
    checked = review_entry_cards_v1({lane: later_card}, now=later_review["observed_unix"])[lane]
    check(
        all(later_review.get(k) == v for k, v in checked.items())
        and checked["binding"] == r["review"]["binding"],
        "FOLLOWUP_CARD",
    )
    point = _observation(later_card.market, later_review, "PAPER", None)
    check(
        target <= min(point["event"], point["book_time"])
        and max(point["event"], point["book_time"])
        <= point["observed"]
        <= target + prediction["plan"]["max_lag"],
        "UNMEASURED",
    )
    from src.ops.slot_entry_followup_v1 import digest as contract_digest

    case = dict(
        source=anchor,
        cycle=prediction["session"],
        side=r["side"],
        qty=r["quantity_contracts"],
        quote=x["quote"],
        start=start,
        means=[None] * r["horizon_minutes"],
        deadline=x["deadline"],
        contract=contract_digest(dict(contract=x["contract"])),
        unit=x["unit"],
        mark=x["mark"],
        fee=x["fee"],
        slip=x["slip"],
        opening=r["entry_turnover_quote"],
        entry_fee=r["costs_quote"]["entry_fee"],
        entry_slip=r["costs_quote"]["expected_entry_slippage"],
    )
    row = _measure(case, r["horizon_minutes"], target, point, later_card.market.book)
    check(row["status"] in ("AT_TARGET", "AFTER_TARGET"), "UNMEASURED")
    actual = float(row["net_quote"])
    return dict(
        measurement=row,
        model=prediction["model"],
        control_error=abs(actual),
        forecast_error=abs(actual - prediction["expected_net_quote"]),
        incremental_quote=actual if prediction["choice"] == "ENTER" else 0,
        authority="NONE",
        training_target=False,
    )


def replay(inp, prediction, model, card, review, **binding):
    """Call the identical numeric preview and final pure consumer, never the trading host."""
    from src.ops.full_core_live_path_composition_root_v1.current_productive_numeric_entry_admission_v1 import (
        _prepare_current_productive_numeric_entry_v1,
    )
    from trading.master_v2.integrated_offline_trading_logic_replay_v1 import (
        run_integrated_offline_trading_logic_replay_v1 as run,
    )
    from src.learning.deterministic_decision_outcome_v0.capture_v0 import (
        DdoCaptureBindingV0,
        bind_capture_session_v0,
        reset_capture_session_v0,
    )

    detached = bind(inp, prediction, model, card, review, **binding)
    candidate, preview, reasons = _prepare_current_productive_numeric_entry_v1(
        detached, replay_runner=run
    )
    check(not reasons and candidate.input_digest == detached.input_digest, "NUMERIC_OR_GATE")
    token = bind_capture_session_v0(DdoCaptureBindingV0(enabled=False))
    try:
        final = run(candidate)
    finally:
        reset_capture_session_v0(token)
    check(
        preview is not None
        and final.evidence.semantic_digest == preview.evidence.semantic_digest
        and not final.evidence.execution_eligible,
        "PREVIEW",
    )
    return final


def compare_turn(versions, ctx, event):
    """Reconsume two pinned research programs on the same later event."""
    from src.experiments.double_play_model_selection_v1 import capture
    from src.experiments.double_play_comparison_lock_v1 import digest as program_digest

    selected = []
    states = []
    for program, anchor in versions:
        check(program_digest(program) == anchor, "PROGRAM")
        answer = capture(program, ctx, event).get("selected")
        check(answer is not None, "COLD_START")
        check(answer["authority"] == "NONE", "AUTHORITY")
        selected.append(answer)
        models = program["learning"]["models"]["body"]
        side = "LONG" if D(event["target"]) > 0 else "SHORT"
        state = models["versions"][side]
        check(state["sha256"] == answer["version"], "VERSION")
        states.append(state["body"])
    before, after = selected
    check(
        states[0]["scope"] == states[1]["scope"]
        and states[1]["parent"] == before["version"]
        and states[1]["known_ns"] > states[0]["known_ns"],
        "PREDECESSOR",
    )
    check(before["version"] != after["version"] and before["method"] == after["method"], "VERSIONS")
    return dict(
        before=before, after=after, changed=before["choice"] != after["choice"], authority="NONE"
    )


def simulate(session, inp, prediction, model, card, review, *, at):
    """Use the Paper owner's actual sizing and intent checks. Apply only to a detached copy."""
    from types import SimpleNamespace
    from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1
    from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
        ProductiveFuturesAccountingSessionV1,
    )

    m = card.market
    snapshot = card.budget["original_snapshot"]
    check(
        isinstance(session, ZkpPaperEntryV1)
        and session.slot == m.slot
        and session.bound == card.bound
        and session.root.name == prediction["session"]
        and session.accounting.to_durable_dict() == snapshot["accounting"],
        "ACCOUNT",
    )
    qty = D(prediction["card"]["body"]["quantity_contracts"])
    result = replay(
        inp, prediction, model, card, review, quantity=qty, session=session.root.name, at=at
    )
    decision = result.evidence.decision_outcome
    record = dict(
        source=digest(prediction),
        decision=decision,
        replay=result.evidence.semantic_digest,
        authority="NONE",
        fill=None,
    )
    if decision not in ("enter_long", "enter_short"):
        return record
    check(
        prediction["choice"] == "ENTER"
        and (decision == "enter_long") == (prediction["plan"]["side"] == "BUY"),
        "SIDE",
    )
    checks = {side: m.assess_opening_liquidity_v1(side=side) for side in ("BUY", "SELL")}
    cycle = SimpleNamespace(cycle_id=inp.replay_id, replay=result, decision_outcome=decision)
    proposal = session._prepare_fill(cycle, m, checks, lambda: at)
    fill = proposal.get("fill")
    if fill is None:
        return dict(record, blocked=proposal["reason_codes"])
    if fill.quantity != qty:
        return dict(record, blocked=["QUANTITY_RECHECK_REQUIRED"], proposed=str(fill.quantity))
    account = ProductiveFuturesAccountingSessionV1.from_durable_dict(snapshot["accounting"])
    account.apply_fill(fill)
    check(account.position is not None, "ACCOUNTING")
    return dict(record, fill=fill.to_dict(), cursor=account.to_durable_dict())


def compare_flat(before, after, session, candidate, *, limit, at, valid_until):
    """Same information set, adjacent development versions. No in-place update or publication."""
    inp, card, review = candidate
    check(
        before["plan"] == after["plan"]
        and after["rows"][:-1] == before["rows"]
        and after["versions"][-1]["parent"] == before["version"],
        "PREDECESSOR",
    )
    results = []
    for model in (before, after):
        prediction = forecast(
            model,
            session.root.name,
            card,
            review,
            limit=limit,
            now=review["observed_unix"],
            valid_until=valid_until,
        )
        record = simulate(session, inp, prediction, model, card, review, at=at)
        results.append(dict(prediction=prediction, consumption=record))
    return dict(
        before=results[0],
        after=results[1],
        changed=results[0]["consumption"]["decision"] != results[1]["consumption"]["decision"],
        authority="NONE",
    )


def freeze_pair(directory, comparison):
    """One immutable comparison per session, plan and decision. No replaceable latest pointer."""
    before, after = (comparison[k] for k in ("before", "after"))
    a, b = (r["prediction"] for r in (before, after))
    check(
        a["model"] != b["model"]
        and a["plan"] == b["plan"]
        and a["session"] == b["session"]
        and a["card"] == b["card"]
        and a["card_version"] == b["card_version"]
        and all(digest(x["prediction"]) == x["consumption"]["source"] for x in (before, after)),
        "PAIR",
    )
    key = digest([a["plan"], a["session"], a["card_version"]])
    path = directory / (key + ".json")
    publish_v1(path, comparison)
    check(read_v1(path) == comparison, "READBACK")
    return path, digest(comparison)


def settle_pair(path, anchor, later_card, later_review):
    """Independent frozen predictions, identical subsequent book, separate fill accounting."""
    frozen = read_v1(path)
    check(digest(frozen) == anchor, "PAIR")
    scores = {}
    for arm in ("before", "after"):
        entry = frozen[arm]
        record = entry["consumption"]
        score = settle(entry["prediction"], record["source"], later_card, later_review)
        score["simulated_entry"] = record["fill"] is not None
        if record["fill"]:
            from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
                ProductiveFuturesAccountingSessionV1,
            )

            account = ProductiveFuturesAccountingSessionV1.from_durable_dict(record["cursor"])
            check(
                account.position is not None
                and account.contract == later_card.market.native_contract,
                "CURSOR",
            )
            account.mark_to_market(later_card.market.mark)
            score["next_cursor"] = account.to_durable_dict()
            score["flat_entry_eligible"] = account.position is None
        score["decision_net_quote"] = score["measurement"]["net_quote"] if record["fill"] else "0"
        scores[arm] = score
    result = dict(source=anchor, scores=scores, authority="NONE", training_target=False)
    output = path.with_suffix(".outcome.json")
    publish_v1(output, result)
    check(read_v1(output) == result, "READBACK")
    return result
