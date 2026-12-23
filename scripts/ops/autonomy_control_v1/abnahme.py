"""Plan and reconcile one operational study. No permits or model credits."""

from collections import Counter
from decimal import Decimal
from pathlib import Path

from scripts.ops.scheduled_test_slots_v1.journal import DURATION, require
from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence
from src.experiments.double_play_comparison_lock_v1 import digest, read, stamp
from . import eignung, quelle, ressourcen, termine

NS = 10**9


def plan(c, observed):
    """The registered study fixes the calendar, methods, thresholds and budgets."""
    cfg, p = c.cfg, c.p
    r = p["request"]
    limits = p["originals"]
    q = eignung.policy(cfg)
    schedule = termine.calendar(p, cfg["operations"], timeout=cfg["timeout"])
    require(schedule == c.schedule and digest(p) == c.key, "STUDY_PLAN_BINDING")
    count = len(r["windows"])
    uncertainty = limits["measurement"]["uncertainty_ns"]
    horizon = q["horizon_seconds"]
    require(
        horizon * NS + limits["timing"]["shadow_commit"] + 2 * uncertainty < DURATION * NS,
        "STUDY_PLAN_HORIZON",
    )
    return dict(
        schema="study.plan.v1",
        study=c.key,
        revision=cfg["revision"],
        instrument=r["instrument"],
        currency=r["currency"],
        phases=sorted(r["regimes"]),
        issued_ns=r["issued_ns"],
        until_ns=r["expiry_ns"],
        embargo_ns=r["embargo_ns"],
        measurement_from_ns=cfg["measurement_from_ns"],
        calendar=digest([p["calendar"], r["windows"], schedule]),
        windows=count,
        slot_seconds=count * 2 * DURATION,
        benchmark_seconds=2 * DURATION,
        maximum_span_ns=r["expiry_ns"] - r["issued_ns"],
        minimum_turn_cells=len(r["regimes"]) * 2,
        possible_full_direction_coverage=count >= len(r["regimes"]) * 2,
        economic_design=digest([r["design"], r["economics"]]),
        clock_uncertainty_ns=uncertainty,
        observed_ns=observed,
        guard_ns=limits["timing"]["guard_ns"],
        measurement=digest(limits["measurement"]),
        criterion=q,
        max_evidence_bytes=limits["shadow_bytes"],
        packet_bytes=limits["packet_bytes"],
        capture_bytes=limits["capture_bytes"],
        captures=limits["captures"],
        reserved_bytes=ressourcen.proposal(c)[2]["bytes"],
        max_followup_blocks=cfg.get("max_blocks"),
        max_followup_slot_seconds=cfg.get("max_blocks", 0) * 2 * DURATION,
        authority="NONE",
    )


def basis(c, task, record):
    """The forecast fixes the exact two GET timestamps before starting Shadow."""
    q = eignung.policy(c.cfg)
    horizon = record["order"]["body"]["pair"]["compatibility"]["horizon_seconds"]
    target = record["prediction"]["body"]["target_ns"]
    start = target - horizon * NS
    bounds = c.p["originals"]
    margin = bounds["measurement"]["uncertainty_ns"]
    require(
        stamp(horizon)
        and horizon == q["horizon_seconds"]
        and stamp(target)
        and target % 1000000 == 0
        and task["start_ns"] + bounds["timing"]["shadow_commit"] + margin < start
        and target + margin < task["end_ns"],
        "STUDY_PLAN_TICKS",
    )
    return start, target


def primary(context, window):
    """Direction of the primary TURN target, as in training.forecast. Never the held side."""
    report = read(context["report"], window["report"])
    pair = report.get("primary")
    cov = report.get("execution_coverage") or {}
    if not pair or pair["status"] != "MEASURED" or not cov.get("changed"):
        return None
    n = cov["reached"]
    events = [e for e in context["tape"]["body"]["events"] if e["kind"] == "EXIT"]
    require(
        stamp(n)
        and n == cov["filled"]
        and n <= len(events)
        and events[n - 1]["decision"] == pair["decision"]
        and window["regime"] == context["regime"],
        "STUDY_PRIMARY_JOIN",
    )
    target = Decimal(events[n - 1]["target"])
    require(target.is_finite() and target != 0, "STUDY_PRIMARY_TARGET")
    side = "LONG" if target > 0 else "SHORT"
    require(window.get("side") in (None, side), "STUDY_PRIMARY_DIRECTION")
    return dict(side=side, decision=pair["decision"], index=n - 1, report=window["report"])


def journal(c, head, windows):
    committed, review = {}, {}
    with quelle.study.store.reader(c.root) as db:
        last = None
        for _, raw, last in quelle.study.store.journal_rows(db, c.key):
            state = quelle.m.market.decode(raw)["state"]
            step = state["step"]
            if step not in ("SHADOW_OUTCOME", "REVIEW"):
                continue
            i = state["block"]
            ctx = state["context"]
            if step == "SHADOW_OUTCOME":
                packet = ctx["commit"]["body"]["record"]
                rec = read(packet, packet["sha256"])
                require(i not in committed, "STUDY_DUPLICATE_DECISION")
                committed[i] = (rec["session"], rec["decision"])
            elif windows[i]["status"] == "REVIEWED":
                require(i not in review, "STUDY_DUPLICATE_REVIEW")
                review[i] = primary(ctx, windows[i])
        require(last == head, "STUDY_BALANCE_HEAD")
    return committed, review


def opportunity(receiver, slot, limit):
    """Find an EXIT even when its supplier receipt was lost. Missing data stays unknown."""
    attempts = [x for x in slot["attempts"] if not x["expired_unused"]]
    require(len(attempts) <= 1, "STUDY_MULTIPLE_STARTS")
    if not attempts:
        if slot["status"] in ("EXPIRED_UNSTARTED", "REJECTED_BEFORE_BIND"):
            return dict(status=slot["status"])
        return dict(status=slot["delivery"] if not slot["attempts"] else "EXPIRED_UNUSED")
    a = attempts[0]
    if not eignung.entered(a):
        return dict(status="NOT_STARTED", reason=a["reason"])
    session = a["session"]
    require(
        session and Path(session).name == session and session not in (".", ".."), "STUDY_SESSION"
    )
    seen = dict(session=session, reason=a["reason"])
    try:
        root = shadow_evidence(receiver / session, 4)
        files = eignung.inventory(root)
        require(files["bytes"] <= limit, "STUDY_ARCHIVE_SIZE")
        seen["archive"] = digest(files)
        try:
            ref, _ = quelle.m.supplier.first_exit(root, limit, session)
        except FileNotFoundError as error:
            if str(error) != "Waiting for first exit":
                raise
            if a["state"] in ("RETURNED", "RECONCILED") and a["reason"] == "SHADOW_BUNDLE_VERIFIED":
                path = root / eignung.LEDGERS[0]
                with path.open("rb") as stream:
                    stream.seek(-1, 2)
                    if stream.read() == b"\n":
                        return dict(seen, status="NO_EXIT")
            raise
        return dict(seen, status="EXIT", decision=ref)
    except (OSError, ValueError, TypeError, LookupError, ArithmeticError) as error:
        return dict(seen, status="UNKNOWN", error=type(error).__name__)


def balance(c, head, windows, receipts, slots):
    committed, review = journal(c, head, windows)
    require(len(slots) == 2 * len(windows), "STUDY_DENOMINATOR")
    rows = []
    for i, (w, items) in enumerate(zip(windows, receipts, strict=True)):
        shadow, paper = slots[2 * i : 2 * i + 2]
        require(
            w["block"] == shadow["block"] == paper["block"] == i
            and (shadow["slot"], paper["slot"]) == (4, 5),
            "STUDY_BALANCE_ORDER",
        )
        event = opportunity(c.directory.receiver, shadow, c.p["originals"]["shadow_bytes"])
        if len(items) >= 2:
            require(
                event["status"] == "EXIT"
                and committed.get(i) == (event["session"], event["decision"]),
                "STUDY_EXIT_JOIN",
            )
        require(
            (i in committed) == (len(items) >= 2) and (i in review) == (len(items) == 7),
            "STUDY_RECEIPT_JOIN",
        )
        rows.append(
            dict(
                block=i,
                opportunity=event,
                confirmed=len(items) >= 2,
                supplied=len(items) >= 5,
                reviewed=len(items) == 7,
                credited=w.get("credited", False),
                paper=paper["delivery"],
                status=w["status"],
                reason=w.get("reason"),
                diagnosis=w.get("diagnosis"),
                regime=w.get("regime"),
                primary=review.get(i),
            )
        )
    return summarize(rows, c.p["request"]["regimes"])


def summarize(rows, phases):
    cells = Counter()
    for row in rows:
        if row["primary"] and row["credited"]:
            cells[row["regime"], row["primary"]["side"]] += 1
    counts = [
        dict(regime=r, side=s, blocks=cells[r, s])
        for r in sorted(phases)
        for s in ("LONG", "SHORT")
    ]
    return dict(
        schema="study.balance.v1",
        windows=rows,
        opportunities=sum(x["opportunity"]["status"] == "EXIT" for x in rows),
        unknown=sum(x["opportunity"]["status"] == "UNKNOWN" for x in rows),
        unconfirmed=[
            x["block"] for x in rows if x["opportunity"]["status"] == "EXIT" and not x["confirmed"]
        ],
        pairs=sum(x["reviewed"] for x in rows),
        credited=sum(x["credited"] for x in rows),
        turn_targets=counts,
        missing=[x for x in counts if not x["blocks"]],
        authority="NONE",
    )
