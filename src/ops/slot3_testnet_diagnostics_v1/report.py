"""C · Slot 3 Testnet. No import into decision, learning, research or trading state."""

from collections import Counter, defaultdict
from decimal import localcontext
from pathlib import Path

from src.learning.deterministic_decision_outcome_v0.capture_v0 import (
    _optional_record_id,
    _repository_code_hash_v1,
)
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import AppendOnlyDdoLedgerV0
from src.ops.btc_demo_session_control_v1 import CLOSE_CONFIRMATION_TIMEOUT_SECONDS

from .chain import bind_cycle
from .execution import execution
from .reaction import bind_order_time, switch_reactions
from .sources import Session, digest, require, token, utc
from .timeline import market

BRANCH = "SLOT3_TESTNET_DIAGNOSTICS_V1"
VERSION = 1

OBSERVATION_STAGES = frozenset(
    {
        "card_collected",
        "core_input",
        "l10_seal_read",
        "mark_review",
        "mark_view",
        "rejected_mark",
        "recovered_scope",
        "occupied_account_reacquired",
        "entry_plan_bound",
        "reversal_plan_bound",
        "order_binding",
        "post_interrupted",
        "transport_readback",
        "fills_get_received",
        "booking_readback",
        "booking_copy",
        "entry_booking_readback",
        "close_booking_readback",
    }
)


def decision_refs(s, marks):
    """The DDO owner normalizes long cycle IDs. Never join a colliding prefix."""
    if not marks:
        return
    path = s.lane / "cursor/LANE_3/ddo_learning_capture_v1.jsonl"
    if not path.exists():
        s.gaps.add("DDO_NOT_OBSERVED")
        return
    s._bytes(path)
    rows = AppendOnlyDdoLedgerV0(path).read_all()
    by_id = defaultdict(list)
    for row in rows:
        by_id[row.get("cycle_id")].append(row)
    count = Counter(_optional_record_id(m["scope_cycle"]) for m in marks)
    for m in marks:
        key = _optional_record_id(m["scope_cycle"])
        refs = by_id.get(key, [])
        if count[key] != 1 or not refs:
            s.gaps.add("DDO_CYCLE_OPEN")
            continue
        policies = [
            r
            for r in refs
            if r.get("authority_owner") == "trading.master_v2.double_play_entry_exit_policy_v0"
        ]
        if not policies:
            s.gaps.add("POLICY_DECISION_NOT_OBSERVED")
        for r in policies:
            require(r["code_sha"] == _repository_code_hash_v1(s.revision), "POLICY_REVISION")
            switches = [
                v["code"]
                for v in r["reason_codes"]
                if v["code"].startswith("l10_scope_switch_exit:")
            ]
            if m["seal"]:
                require(switches == ["l10_scope_switch_exit:" + m["seal"]], "POLICY_SEAL")
            elif not m["recorded"]["switched"]:
                require(not switches, "HOLD_WITH_SWITCH_REASON")
        m["policy_records"] = [r["record_id"] for r in policies]
        m["ddo_cycle"] = key
        m["ddo_records"] = [dict(id=r["record_id"], content_hash=r["content_hash"]) for r in refs]


def interruptions(rows):
    """Preserve reported host stops separately from price holds and order status."""
    known = {
        "HOST_OCCUPIED_MARK_EXECUTION_REVISION_CHANGED",
        "HOST_AUTHENTICATED_ENTRY_OBSERVATION_UNPROVEN",
        "ACQUISITION_STALE",
        "SLOT3_PUSH_STALE_OVER_MAX_AGE_SECONDS",
        "BTC_DEMO_NET_RECONCILIATION_REQUIRED",
        "BTC_DEMO_V3_CAPITAL_NOT_ADMITTED",
        "SLOT3_PUSH_BACKLOG_GAP",
        "SLOT3_PUSH_RECONNECT_GAP",
        "HOST_BUDGET_PRIVATE_SNAPSHOT_STALE",
    }
    results = []
    for row in rows:
        if row.get("detail"):
            parts = row["detail"].split(":")
            code = next((x for x in parts if x in known), "OTHER")
            results.append(dict(observed_utc=row["observed_at_utc"], reason=code))
    return sorted(results, key=lambda e: utc(e["observed_utc"]))


def collect(root: Path, revision: str):
    """Collect a whitelisted projection, preserving timestamps at their original resolution."""
    s = Session(root, revision)
    timeline = market(s)
    for mark in timeline["marks"]:
        bind_cycle(s, mark)
        bind_order_time(s, mark)
    decision_refs(s, timeline["marks"])
    host = s.rows(s.root / "host-events")
    losses = Counter()
    for row in host:
        require(
            all(
                row[k] == s.progress[k]
                for k in ("schema", "registration_digest", "session_id", "operator_start_digest")
            ),
            "HOST_EVENT_SCOPE",
        )
        failed = row.get("observation_losses", {})
        require(type(failed) is dict, "OBSERVATION_LOSSES")
        for key, count in failed.items():
            stage, sep, fingerprint = key.partition(":")
            require(
                stage in OBSERVATION_STAGES and type(count) is int and count > 0, "OBSERVATION_LOSS"
            )
            if stage == "reversal_plan_bound":
                s.lost_plan_observations.add(token(fingerprint))
            else:
                require(not sep, "OBSERVATION_LOSS_KEY")
            losses[stage] += count
            s.gaps.add("OBSERVATION_WRITE_FAILED_" + stage.upper())
    if s.progress not in host:
        s.gaps.add("MISSING_TERMINAL_EVENT")
    with localcontext() as ctx:
        ctx.prec = 96
        ledger = execution(s, timeline)
    if any("timing" in mark for mark in timeline["marks"]):
        ledger["switch_reactions"] = switch_reactions(s, timeline["marks"], ledger["orders"])
    end = utc(s.reg.deadline_utc)
    require(utc(s.progress["observed_at_utc"]) >= end, "EARLY_TERMINAL")
    if s.control["phase"] == "CLOSED":
        require(
            end
            <= utc(s.control["close_receipt"]["confirmed_at_utc"])
            <= end + CLOSE_CONFIRMATION_TIMEOUT_SECONDS,
            "CLOSE_CLOCK",
        )
    from src.ops.slot3_btc_trial_v1 import PROFILE, is_trial

    return dict(
        branch=BRANCH,
        version=VERSION,
        identity=s.identity,
        revision=revision,
        source_digest=s.recheck(),
        canonical=s.reg.instrument_id,
        rank=s.witness["candidate"]["rank"],
        selection_mode="MANUAL_RANKED" if "manual_selection" in s.witness else "RANKED",
        ranking_digest=s.witness["ranking_digest"],
        topology_digest=s.witness["topology_digest"],
        started_at_utc=s.reg.started_at_utc,
        deadline_utc=s.reg.deadline_utc,
        initial_usdc="25",
        duration_seconds=s.reg.duration_seconds,
        **(
            dict(
                entry_policy=PROFILE if is_trial(s.reg.session_id) else "SINGLE_SIGNAL_TESTNET",
                measurement_started_at_utc=s.reg.first_booking_utc,
                first_booking_source=s.reg.first_booking_source,
            )
            if s.reg.single_signal_probe
            else {}
        ),
        terminal=s.progress["status"],
        market=timeline,
        execution=ledger,
        host_interruptions=interruptions(host),
        **({"observation_losses": dict(losses)} if losses else {}),
        account_reacquisitions=sum(e["stage"] == "occupied_account_reacquired" for e in s.events),
        gaps=sorted(s.gaps),
        authority="NONE",
        learning_export=False,
    )


def scope_observations(marks):
    """Measure proximity on replayed inputs only. The original L10 owns the switch."""
    result = {}
    for regime in ("bull", "bear"):
        observed = [
            mark
            for mark in marks
            if mark["replay"] == "MATCH" and mark["recorded"]["regime_before"] == regime
        ]
        peak = None
        if observed:

            def relative_move(mark):
                scope = mark["recorded"]
                return scope["counter_move"] / scope["distance"]

            mark = max(observed, key=relative_move)
            scope = mark["recorded"]
            peak = dict(
                sequence=mark["sequence"],
                event_ms=mark["event_ms"],
                counter_move=scope["counter_move"],
                distance=scope["distance"],
                ratio=relative_move(mark),
            )
        result[regime] = dict(
            reviewed=len(observed),
            switches=sum(m["recorded"]["switched"] for m in observed),
            peak=peak,
        )
    return result


def summarize(snapshot):
    """Only observations count. Exchange timestamps are not a local stopwatch."""
    market_data = snapshot["market"]
    orders = snapshot["execution"]["orders"]
    marks = market_data["marks"]
    confirmed = [x for x in orders if x["confirmed"]]
    exchanges = [m["event_ms"] for m in marks]
    exclusions = Counter(row["reason"] for row in market_data.get("opening_exclusions", []))
    result = dict(
        status="OPEN" if snapshot["gaps"] else "VERIFIED",
        scope="RETAINED_EVIDENCE",
        account_reacquisitions=snapshot.get("account_reacquisitions"),
        host_stops=dict(Counter(x["reason"] for x in snapshot.get("host_interruptions", []))),
        **(
            {"observation_losses": snapshot["observation_losses"]}
            if snapshot.get("observation_losses")
            else {}
        ),
        assessed_reversals=sum("assessed" in m for m in marks),
        peak_inbox_at_dispatch=max((m["pending_at_dispatch"] for m in marks), default=None),
        pending_local_measurements=sum(m["core_to_review_ms"] is None for m in marks),
        exact_decision_time="NOT_OBSERVED",
        received_reviews=len(marks),
        rejected_marks=market_data["rejected_marks"],
        duplicate_notices=market_data["notices"].get("DUPLICATE", 0),
        observation_span_ms=exchanges[-1] - exchanges[0] if exchanges else None,
        distinct_g17_sources=len({m["g17_sha256"] for m in marks}),
        switches=market_data["switches"],
        holds=market_data["holds"],
        scope_observations=scope_observations(marks),
        tied_events=market_data["tied_events"],
        unreviewed=market_data["unreviewed"],
        exchange_intervals_ms=[b - a for a, b in zip(exchanges, exchanges[1:])],
        confirmed_reversals=sum(o["kind"] == "reversal" for o in confirmed),
        close_confirmed=any(o["kind"] == "close" for o in confirmed),
        protection_assessment="NOT_INFERRED",
        evidence_only=True,
        productive_apply=False,
    )
    if exclusions:
        result.update(before_opening=exclusions["BEFORE"], tied_with_opening=exclusions["TIED"])
    if "switch_reactions" in snapshot["execution"]:
        reactions = snapshot["execution"]["switch_reactions"]
        timed = sum(m["decision_time"] is not None for m in marks)
        if timed:
            result["exact_decision_time"] = "LOCAL_MONOTONIC" if timed == len(marks) else "PARTIAL"
        result.update(
            timed_decisions=timed,
            timed_orders=sum(r["n1_ready"] is not None for r in reactions),
            timed_reversals=sum(r["all_stages_observed"] for r in reactions),
            continuous_clock_reversals=sum(r["continuous_clock"] for r in reactions),
        )
    return result
