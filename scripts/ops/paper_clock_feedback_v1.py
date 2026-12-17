"""Non-economic delivery measurements. Never import these into trade outcomes."""

import os
from hashlib import sha256
from time import time

from scripts.ops import paper_start_clock_v1 as clk
from scripts.ops.scheduled_test_slots_v1 import paper_clock_prestart as history
from scripts.ops.scheduled_test_slots_v1.journal import Journal, encode, require
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)

read = history.review._read


def _digest(obj):
    return sha256(encode(obj).encode()).hexdigest()


def measurement(run, slot, cfg, event, outcome, reference, known):
    require(
        slot in (2, 5)
        and cfg["lane"] == f"LANE_{slot}"
        and cfg["session_id"] == run.session(slot)
        and cfg["n5_source"]["repository_sha"] == run.sha
        and cfg["authority"] == "NONE"
        and run.created <= event["known_at"] <= known <= time(),
        "CLOCK_FEEDBACK_SOURCE",
    )
    trade, mark = event["trade-candles_open_ms"], event["mark-candles_open_ms"]
    require(
        clk.rollover(event)
        and event["reason"] == clk.MISMATCH
        and event["mark_event_ms"] / 1000 <= event["mark_received"] <= event["known_at"],
        "CLOCK_FEEDBACK_CLOCK",
    )
    return dict(
        schema="paper.delivery.measurement.v1",
        revision=run.sha,
        run=run.id,
        slot=slot,
        session=run.session(slot),
        native=cfg["native_instrument_id"],
        selection=cfg["n5_source"]["selection_digest"],
        source_sha256=reference,
        reason=clk.MISMATCH,
        known_at=known,
        clock=event,
        lagging="trade-candles" if trade < mark else "mark-candles",
        candle_lag_ms=abs(mark - trade),
        trade_age_ms=event["mark_event_ms"] - trade - clk._period_ms(),
        delivery_gap_seconds=abs(event["trade-candles_received"] - event["mark-candles_received"]),
        outcome=outcome,
        authority="NONE",
        economic_sample=False,
    )


def assess(item):
    """Produce a testable technical follow-up, never an optimizer score or policy update."""
    questions = {
        "ORIGINAL_WITHOUT_REFRESH": "COMPARE_SYNCHRONIZED_RECAPTURE",
        "PAIR_VALIDATED": "CHECK_REPEATABILITY_AND_WINDOW_COST",
        "STILL_SPLIT": "INVESTIGATE_FINALIZATION_LAG",
        "NO_VERIFIED_PAIR": "REVIEW_REMAINING_BUDGET_AND_SOURCES",
    }
    return dict(
        schema="paper.delivery.review.v1",
        measurement_sha256=_digest(item),
        known_at=item["known_at"],
        lagging=item["lagging"],
        outcome=item["outcome"],
        next_question=questions[item["outcome"]],
        refresh_reason=item.get("refresh_reason"),
        elapsed_to_recheck_seconds=item.get("elapsed_to_recheck_seconds"),
        authority="NONE",
        economic_sample=False,
        trading_change=False,
        optimization_input=False,
    )


def _publish(base, store, item, *, research):
    require(
        item["slot"] in (2, 5)
        and type(item["run"]) is int
        and item["session"] == f"scheduled-{item['run']}-s{item['slot']}"
        and item["authority"] == "NONE"
        and item["economic_sample"] is False,
        "CLOCK_TECHNICAL_ONLY",
    )
    require(not any(os.path.lexists(p / "PAUSE") for p in (base, store)), "CLOCK_FEEDBACK_PAUSED")
    folder = store / "paper-clock-v1" / item["session"]
    measurement_path = folder / "measurement.json"
    assessment_path = folder / "review.json"
    require_nonlive_write_paths_v1(folder, measurement_path, assessment_path)
    if research and not measurement_path.exists():
        return dict(status="WAIT_FOR_CAPTURE", authority="NONE")
    if not research:
        immutable_json_v1(measurement_path, item)
    recorded = read(measurement_path)
    require(encode(recorded) == encode(item), "CLOCK_FEEDBACK_CHANGED")
    if not research:
        return dict(status="TECHNICAL_ONLY", measurement_sha256=_digest(recorded), authority="NONE")
    question = assess(recorded)
    immutable_json_v1(assessment_path, question)
    require(encode(read(assessment_path)) == encode(question), "CLOCK_REVIEW_CHANGED")
    return dict(status="TECHNICAL_REVIEWED", **question)


def historical(base, store, approval, run, slot, *, research):
    """Explicit readback of the two resolved cases only. Never broaden scheduled admission."""
    queue = Journal(base / "receiver")
    result = history.resolve(queue, run, slot, approval)
    require(result["state"] == history.FINAL, "CLOCK_STILL_PENDING")
    row = queue.job(run, slot)
    root = queue.root / run.session(slot)
    cfg = read(history.host.profile_path(root))
    # No exact original decision timestamp exists. Use the journal upper bound,
    # and keep the later verified transition as knowledge time for the finding.
    event = dict(
        result["evidence"],
        reason=result["reason"],
        known_at=result["evidence"]["last"],
        time_basis="EXIT_UPPER_BOUND",
    )
    item = measurement(
        run, slot, cfg, event, "ORIGINAL_WITHOUT_REFRESH", result["proof_sha256"], row["updated"]
    )
    return _publish(base, store, item, research=research)


def supplement(base, store, approval, run, slot, *, research):
    require(slot in (2, 5), "PAPER_ONLY")
    root = base / "receiver" / run.session(slot)
    side = root.with_name(root.name + "-prestart")
    if not os.path.lexists(side):
        return None
    require(side.resolve() == side and side.is_dir(), "CLOCK_REDIRECT")
    rows, deadline = history.review._snapshot(Journal(root.parent), run)
    row = rows[slot]
    if row["state"] not in ("UNCERTAIN", "RETURNED", "RECONCILED"):
        return None
    binding = history.review._binding(base, run, slot, row, deadline, approval)
    cfg = read(history.host.profile_path(root))
    require(
        history.host.verify_profile(history.host.profile_path(root), binding["config"])
        == binding["profile_digest"],
        "CLOCK_FEEDBACK_PROFILE",
    )
    event = read(side / "rejection.json")
    if event["reason"] != clk.MISMATCH:
        return None
    label = root.name + ":0"
    inputs = root.with_name(root.name + "-inputs")
    rejected = side / "rejected"
    folder = rejected if os.path.lexists(rejected) else inputs
    require(folder.resolve() == folder and folder.is_dir(), "CLOCK_PACKET_REDIRECT")
    original = clk.clocks(folder, label, original=inputs)
    require(
        event
        == dict(
            clk.diagnosis(root, cfg, folder, "PENDING", event["known_at"]),
            reason=clk.MISMATCH,
            **original,
        )
        and binding["dispatch_at"]
        <= min(event[k + "_received"] for k in ("trade-candles", "mark-candles", "mark"))
        and event["known_at"] <= row["updated"],
        "CLOCK_FEEDBACK_SCOPE",
    )
    if not clk.rollover(event):
        return None
    outcome = "NO_VERIFIED_PAIR"
    refresh = side / "refresh.json"
    result = None
    stopped = side / "stopped.json"
    if os.path.lexists(stopped):
        result = read(stopped)
        require(
            not os.path.lexists(refresh)
            and result["prior"] == event["receipts_sha256"]
            and result["authority"] == "NONE"
            and event["known_at"] <= result["known_at"] <= row["updated"],
            "CLOCK_STOP_SCOPE",
        )
    if os.path.lexists(refresh):
        result = read(refresh)
        require(
            rejected.is_dir() and event["known_at"] <= result["known_at"] <= row["updated"],
            "CLOCK_REFRESH_TIME",
        )
        reason = result["reason"]
        require(
            result["session"] == root.name
            and result["lane"] == cfg["lane"]
            and result["authority"] == "NONE"
            and result["selection"] == event["selection"]
            and result["instrument"] == event["instrument"]
            and result["revision"] == run.sha,
            "CLOCK_REFRESH_SCOPE",
        )
        if reason in (clk.MISMATCH, "PAIR_VALIDATED"):
            final = clk.clocks(inputs, label)
            require(all(result[k] == v for k, v in final.items()), "CLOCK_FEEDBACK_RECEIPTS")
            require(
                event["known_at"]
                <= min(final[k + "_received"] for k in ("trade-candles", "mark-candles", "mark"))
                and max(final[k + "_received"] for k in ("trade-candles", "mark-candles", "mark"))
                <= result["known_at"],
                "CLOCK_REFRESH_DELIVERY",
            )
            if reason == "PAIR_VALIDATED":
                _, instrument = history.host.read_ranked_paper_slot_v1(cfg)
                policy = history.paper.load_paper_liquidity_policy_v1(history.REPO)
                owner = history.two if slot == 2 else history.five
                require(
                    result["prior"] == event["receipts_sha256"]
                    and event["known_at"] <= result["observed_at"] <= result["known_at"],
                    "CLOCK_REFRESH_PARENT",
                )
                owner._replay(root, cfg, instrument, policy, result["observed_at"])
                outcome = "PAIR_VALIDATED"
            elif clk.rollover(final | {"known_at": result["known_at"]}):
                outcome = "STILL_SPLIT"
    item = measurement(
        run, slot, cfg, event, outcome, _digest([event, result, row]), row["updated"]
    )
    if result is not None:
        item["refresh_reason"] = (
            "PAIR_VALIDATED"
            if outcome == "PAIR_VALIDATED"
            else clk.safe_reason(ValueError(result["reason"]), "PAPER_CLOCK_REFRESH_REJECTED")
        )
        if os.path.lexists(refresh):
            item["elapsed_to_recheck_seconds"] = result["known_at"] - event["known_at"]
    return _publish(base, store, item, research=research)
