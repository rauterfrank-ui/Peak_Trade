"""Prospective Paper-2 capacity on the pinned daily calendar. No reservation or approval."""

import re
from pathlib import Path

from scripts.ops.scheduled_test_slots_v1.journal import DURATION, RECEIVER_MAX_AGE_S, WORKFLOW
from src.experiments.double_play_comparison_lock_v1 import digest, stamp, pin
from . import trainingsplan, erhebung
from .entwicklung import NS, contract
from .entwicklungsakte import check

DAY = 86400 * NS


def daily_offset():
    source = (Path(__file__).resolve().parents[3] / WORKFLOW).read_text()
    rows = [line.strip() for line in source.splitlines() if "cron:" in line]
    check(len(rows) == 1, "DAILY_CALENDAR")
    match = re.fullmatch(r'- cron: "(\d+) (\d+) \* \* \*"', rows[0])
    check(match and int(match[1]) < 60 and int(match[2]) < 24, "DAILY_CALENDAR")
    return (int(match[2]) * 3600 + int(match[1]) * 60) * NS


def basis(plan, sources):
    check(set(sources) == {"metadata", "contract", "request", "rule"}, "PLANNING_SOURCES")
    spec, terms, request, rule = (sources[k] for k in ("metadata", "contract", "request", "rule"))
    contract(spec)
    check(
        plan["metadata"] == digest(spec) == terms["spec"]
        and plan["contract"] == digest(terms) == request["contract"] == rule["contract"]
        and plan["instrument"]["native"]
        == terms["instrument"]
        == request["instrument"]
        == spec["symbol"]
        and terms["currency"] == spec["quote_currency"] == request["currency"]
        and plan["policy"] == trainingsplan.research.policy_id(request)
        and request["embargo_ns"] == plan["embargo_ns"]
        and plan["revision"] == rule["revision"]
        and plan["planning"]["rule"] == digest(rule),
        "PLANNING_SOURCES",
    )


def forecast(plan, cfg, account, revision):
    """Count nominal starts. Extra early and gap deliveries can exhaust a cumulative order."""
    trainingsplan.validate(plan, cfg)
    erhebung.instruments(cfg["instruments"])
    check("planning" in plan, "PLANNING_REQUIRED")
    opts = plan["planning"]
    counts = {
        "network_both",
        "network_loss",
        "network_skip",
        "reference_loss",
        "reference_skip",
        "delay_ns",
    }
    check(
        set(opts) == counts | {"stable_until_ns", "rule"}
        and all(type(opts[k]) is int and opts[k] >= 0 for k in counts)
        and opts["network_both"] <= 3
        and pin(opts["rule"])
        and opts["delay_ns"] < RECEIVER_MAX_AGE_S * NS
        and stamp(opts["stable_until_ns"])
        and opts["stable_until_ns"] >= cfg["end_ns"]
        and revision == cfg["revision"],
        "PLANNING_ASSUMPTIONS",
    )
    check(
        account["collection"] == digest(cfg)
        and account["authority"] == "NONE"
        and pin(account["journal"])
        and stamp(account["remaining"])
        and stamp(cfg["max_sessions"])
        and account["remaining"] <= cfg["max_sessions"]
        and stamp(cfg["reserve_ns"]),
        "PLANNING_ACCOUNT",
    )
    offset = daily_offset()

    def before(at):
        return (at - 1 - offset) // DAY

    start, boundary = cfg["start_ns"], plan["train_start_ns"]
    runtime = DURATION * NS + opts["delay_ns"]
    latest = cfg["end_ns"] - runtime - cfg["reserve_ns"]
    # Whole first cohort, strict end reserve, inclusive network_end.
    network = max(0, before(min(plan["network_end_ns"] - runtime + 1, latest)) - before(start))
    reference = max(0, before(latest) - before(boundary))
    earlier = max(0, before(min(boundary, latest)) - before(start))
    required_net = 6 - opts["network_both"] + opts["network_loss"]
    required_ref = 2 + opts["reference_loss"]
    need = earlier + required_ref
    reasons = []
    if network < required_net + opts["network_skip"]:
        reasons.append("NETWORK_WINDOW")
    if reference < required_ref + opts["reference_skip"]:
        reasons.append("REFERENCE_WINDOW")
    if account["remaining"] < max(need, required_net + required_ref):
        reasons.append("REMAINING_LIMIT")
    return dict(
        order=digest(cfg),
        journal=account["journal"],
        revision=revision,
        remaining=account["remaining"],
        collection_capacity=min(account["remaining"], max(0, before(latest) - before(start))),
        comparison_possible=not reasons,
        network=network,
        reference=reference,
        outside=earlier - network,
        minimum_remaining=max(need, required_net + required_ref),
        reasons=reasons,
        authority="NONE",
        scope="PLANNING_ONLY",
    )


def require_fit(plan, cfg, account, revision, sources):
    result = forecast(plan, cfg, account, revision)
    check(not result["reasons"], "PLANNING_" + "_".join(result["reasons"]))
    basis(plan, sources)
    return result
