"""I10. Historical robustness, pair rejection and isolated switch effects only."""

from collections import Counter
from dataclasses import replace
from decimal import Decimal as D

from src.experiments import double_play_regime_v1 as regime
from src.experiments import double_play_robustness_v1 as owner
from src.experiments import double_play_split_v1 as split
from src.experiments.double_play_comparison_lock_v1 import digest, read, sealed
from src.ops.gates.risk_gate import resolve_kill_switch_limit_from_state_file
from trading.master_v2 import killswitch_boundary_offline_replay_binding_adapter_v0 as switch


def require(ok, reason):
    if not ok:
        raise ValueError("I10_" + reason)


def shares(counts, test):
    """Report every failing stratum, even though SL04 returns the first failure."""
    policy = owner.sl04.canonical_robustness_policy_v1()
    threshold = policy["regime_min_share"]
    require(counts and all(type(n) is int and n > 0 for n in counts.values()), "COUNTS")
    total = sum(counts.values())
    groups = {k: dict(n=n, share=n / total, below=n / total < threshold) for k, n in counts.items()}
    breached = [k for k, v in groups.items() if v["below"]]
    require(
        test["test_id"] == "REGIME_STRESS"
        and (
            (
                not breached
                and test["status"] == "PASS"
                and test["details"] == dict(regime_count=len(groups))
            )
            or (
                breached
                and test["status"] == "FAIL"
                and test["failure_class"] == "REJECTED_REGIME_CONCENTRATION"
                and test["details"] == dict(regime=breached[0], share=groups[breached[0]]["share"])
            )
        ),
        "REGIME",
    )
    return dict(minimum=threshold, denominator=total, groups=groups, breached=breached)


def audit_arm(arm, path, contexts):
    sl = arm["sl04"]
    owner.sl04.validate_canonical_robustness_evidence_v1(sl)
    obs = arm["observations"]
    details = arm["details"]
    require(
        obs["measurement"] == digest(details)
        and obs["path"] == digest(path)
        and obs["role"] == path["role"]
        and sl["single_metric_promotion"] is False
        and arm["checks"] == owner.checks(sl["test_results"]),
        "ARM",
    )
    counts = Counter()
    for i, point in enumerate(details["checkpoints"]):
        pre = contexts[i]["context"]
        event = path["events"][i]
        held = i == 0 or D(path["events"][i - 1]["account"]["position"]) != 0
        group = pre["regime_pre"] if held else "FLAT"
        require(
            point["regime"] == group
            and point["index"] == event["index"] == i
            and point["observed"] == event["observed"]
            and point["position"] == event["account"]["position"],
            "BEFORE",
        )
        counts[group] += 1
    require(
        len(path["events"]) == details["covered"] == sum(counts.values())
        and details["planned"] == len(contexts)
        and counts == {k: v["sample_size"] for k, v in obs["regime_stress"]["regimes"].items()},
        "EXPOSURE",
    )
    tests = {t["test_id"]: t for t in sl["test_results"]}
    return dict(
        role=path["role"],
        experiment=sl["experiment_id"],
        evidence=digest(sl),
        metrics=details["activity"],
        net=details["net"],
        fees=details["fees"],
        turnover=details["turnover"],
        status=sl["aggregate_status"],
        regime=shares(counts, tests["REGIME_STRESS"]),
        checks=[dict(**c, result=tests[c["test_id"]]) for c in arm["checks"]],
        other=[t for k, t in tests.items() if k not in {c["test_id"] for c in arm["checks"]}],
    )


def no_rank(proof, review):
    comparison = proof["comparison"]
    central = comparison["sl05"]
    owner.sl05.validate_canonical_comparison_result_v1(central)
    match = review["match"]
    verdicts = review["judgements"]
    require(
        comparison["decision"] == "COMPARISON_REJECTED"
        and comparison["ranking"] is None
        and match["ranking"] is match["scores"] is None
        and match["swapped"] is False
        and match["status"]
        == (
            "INSUFFICIENT_EVIDENCE"
            if central["overall_comparability"] == owner.sl05.OVERALL_COMPARABLE
            else "REJECTED_COMPARABILITY"
        )
        and match["exclusions"] == comparison["reasons"]
        and comparison["reasons"]
        and central["comparison_identity"] == match["pair"]["comparison_identity"]
        and match["champion"]
        == central["left_experiment_id"]
        == proof["arms"]["baseline"]["sl04"]["experiment_id"]
        and match["challenger"]
        == central["right_experiment_id"]
        == proof["arms"]["candidate"]["sl04"]["experiment_id"]
        and verdicts["mechanism"]["economic_status"] == "BLOCKED"
        and review["productive_apply_authorized"] is False,
        "RANK",
    )
    return dict(
        comparability=central["overall_comparability"],
        status=match["status"],
        reasons=match["exclusions"],
        judgements=verdicts,
        ranking=None,
        swapped=False,
    )


def session(proof, review, context, account):
    require(
        proof["session"]
        == review["claim"]["session"]
        == context["session"]
        == account["binding"]["session"],
        "SESSION",
    )
    contexts = [read(row, row["sha256"]) for row in context["rows"]]
    require(all(r["kill_switch"] == regime.protection(r["key"], None) for r in contexts), "SWITCH")
    history = proof["history"]
    grids = [v["row"] for v in history["records"] if "row" in v]
    owner.check_walk(history["replay"], grids)
    walk = history["replay"]["body"]
    arms = {
        role: audit_arm(proof["arms"][role], account["paths"][role], contexts)
        for role in ("baseline", "candidate")
    }
    return dict(
        session=proof["session"],
        currency=context["currency"],
        instrument=context["instrument"],
        arms=arms,
        decision=no_rank(proof, review),
        walk=dict(
            trace=walk["trace"],
            windows=len(walk["windows"]),
            no_return=[r["parent"] for r in history["records"] if "row" not in r],
        ),
        context=Counter(r["context"]["regime_pre"] for r in contexts),
        protection=Counter(r["kill_switch"]["quality"] for r in contexts),
        cases=[
            dict(
                key=r["key"],
                decision=r["context"]["decision"],
                at=r["context"]["decision_time"],
                pre=r["context"]["regime_pre"],
                market=r["context"]["market_regime"],
                signal=r["context"]["switch"],
                observed_gates=r["context"]["gates"],
                protection=r["kill_switch"],
                source=digest(r),
            )
            for r in contexts
        ],
        signals=sum(r["context"]["switch"] for r in contexts),
    )


def boundary(state_file, outcome, *, positioned):
    """Read an isolated copy. The Master boundary alone is not enforcement."""
    active = resolve_kill_switch_limit_from_state_file(str(state_file))
    require(type(active) is bool, "FILEGATE")
    base = switch.KillSwitchBoundaryOfflineReplayContextV0()
    side = switch.SideState.KILL_ALL if active else base.side_state
    mode = switch.derive_killswitch_boundary_mode_v0(
        safety_mode=base.safety_mode,
        side_state=side,
        trading_gate=base.trading_gate,
        safety_exit_signal=base.safety_exit_signal,
        hard_risk_reduction_signal=base.hard_risk_reduction_signal,
        safety_decision_allowed=base.safety_decision_allowed,
    )
    ctx = replace(
        base,
        boundary_mode=mode,
        side_state=side,
        killswitch_active=active,
        position_state=switch.PositionState.OPEN_FULL
        if positioned
        else switch.PositionState.FLAT_RECONCILED,
    )
    result = switch.evaluate_offline_killswitch_boundary_v0(ctx, decision_outcome=outcome)
    require(
        result.order_effect == "NONE"
        and result.runtime_authority_effect == "NONE"
        and result.block_new_entry is active
        and result.reduce_to_flat_boundary_only is active,
        "BOUNDARY",
    )
    return dict(
        block=result.block_new_entry,
        reduce=result.reduce_to_flat_boundary_only,
        response=result.semantic_digest,
        mode=result.boundary_mode,
        action=outcome,
    )


def probe(ctx, mode, state_file, prior_file):
    """Price a matched intervention on I06 copies. The source books are Paper in both runs."""
    require(mode in ("PAPER", "SHADOW"), "MODE")
    first = ctx["points"][0]
    turn = next(p for p in ctx["points"] if p.switched)
    require(
        first.stamp < turn.observed <= turn.stamp < first.deadline
        and first.old == turn.old
        and first.old * turn.target < 0
        and first.fee == turn.fee
        and first.unit == turn.unit,
        "BOOK",
    )
    terms = dict(
        mode=mode,
        end=turn.stamp,
        capital=str(ctx["initial"]),
        taker=str(first.fee),
        canonical_instrument=ctx["binding"]["native"],
    )
    flat = split.Ledger(terms, ctx["contract"])
    flat.mark(first)
    before = flat.snapshot()
    entry = "enter_long" if first.old > 0 else "enter_short"
    opposite = "enter_short" if first.old > 0 else "enter_long"
    start = boundary(state_file, entry, positioned=False)
    open_book = replace(first, old=D(0))
    key = digest([mode, first.source, turn.source])

    def submit(ledger, gate, p, quantity, label):
        if gate["block"]:
            return ledger, None
        return ledger.apply(p, quantity, digest([key, label]))

    initial, opening = submit(flat, start, open_book, first.old, "start")
    require(opening is None and initial.snapshot() == before, "ENTRY")
    # Independent second scenario starts with the exposure already established.
    prior = boundary(prior_file, entry, positioned=False)
    require(not prior["block"], "PRIOR")
    opened, fill = submit(flat, prior, open_book, first.old, "prior")
    opened.mark(turn)
    held = opened.snapshot()
    gate = boundary(state_file, opposite, positioned=True)
    still, sent = submit(opened, gate, turn, turn.target - first.old, "reverse")
    require(sent is None and still.snapshot() == held, "REVERSE")
    cancel = boundary(state_file, "cancel_pending", positioned=True)
    require(held["fills"] == 1 and cancel["block"], "CANCEL")
    exit_gate = boundary(state_file, "exit", positioned=True)
    require(exit_gate["reduce"], "EXIT")
    closed, receipt = opened.apply(turn, -turn.old, digest([key, "reduce"]))
    end = closed.snapshot()
    require(
        receipt["reduce_only"]
        and end["fills"] == 2
        and D(end["position"]) == D(end["margin"]) == 0
        and D(end["free"]) == D(end["equity"])
        and opened.snapshot() == held,
        "RECONCILE",
    )
    reentry = boundary(state_file, opposite, positioned=False)
    final, extra = submit(closed, reentry, replace(turn, old=D(0)), turn.target, "opposite")
    require(extra is None and final.snapshot() == end, "REENTRY")
    return dict(
        scope="ISOLATED_PAPER_BOOKS",
        ledger=mode,
        terms=terms,
        source=key,
        opening_book=first.source,
        exit_book=turn.source,
        initial=before,
        entry=start,
        prior_gate=prior,
        prior_fill=fill,
        held=held,
        reversal=gate,
        cancel=cancel,
        cancellation="NO_PENDING_ORDER",
        exit=exit_gate,
        reduce_fill=receipt,
        after=end,
        reentry=reentry,
        actual_slot_effect=None,
        quality="UNRESOLVED",
        damage=None,
        authority="NONE",
    )


def learning_receipts(sessions, shadow):
    """Deduplicate by actual source and purpose. No simulated fill becomes a label."""
    rows = {}

    def add(key, record):
        index = digest(key)
        packet = sealed(
            dict(
                key=key,
                evidence=record,
                role="ARCHIVE_DIAGNOSTIC",
                recipient="LEARNING_A",
                trainable=False,
                authority="NONE",
                independent_reference=None,
                quality="UNRESOLVED",
                damage=None,
            )
        )
        require(rows.setdefault(index, packet) == packet, "CONFLICT")

    for session in sessions:
        for record in session["cases"]:
            add([session["session"], record["key"]], record)
    for event in shadow:
        add([event["session"], "TERMINAL"], event)
    return sealed(rows)


def read_learning(packet, trusted):
    """Check all learning A entries against the separately trusted review before use."""
    report = read(packet, trusted)
    require(
        report["scope"] == "ARCHIVE_DIAGNOSTIC"
        and report["authority"] == "NONE"
        and report["training_allowed"] is report["productive_apply_authorized"] is False,
        "AUTHORITY",
    )
    expected = learning_receipts(report["sessions"], report["shadow_history"])
    require(digest(report["learning_a"]) == digest(expected), "RECEIPTS")
    return read(report["learning_a"], expected["sha256"])


def assess_protection(
    receipt,
    trusted,
    *,
    response,
    response_pin,
    reference,
    reference_pin,
    block=None,
    block_pin=None,
    impact=None,
    impact_pin=None,
):
    """Adjudicate a separately authenticated response only at its own decision time."""
    from datetime import datetime, timezone

    row = read(receipt, trusted)
    event = row["evidence"]
    require(
        row["recipient"] == "LEARNING_A"
        and row["role"] == "ARCHIVE_DIAGNOSTIC"
        and row["trainable"] is False
        and row["authority"] == "NONE"
        and "at" in event
        and event["key"] == row["key"][1]
        and event["protection"]["key"] == event["key"],
        "DECISION",
    )
    instant = datetime.fromisoformat(event["at"])
    require(instant.tzinfo is not None, "CLOCK")
    diff = instant - datetime(1970, 1, 1, tzinfo=timezone.utc)
    at = diff // datetime.resolution
    key = event["key"]
    require(response is not None and (impact is None or reference is not None), "REFERENCE")
    verdict = regime.protection(
        key,
        at,
        response=response,
        reference=reference,
        trusted_response=response_pin,
        trusted_reference=reference_pin,
    )
    return regime.intervention(
        verdict, key, block=block, impact=impact, trusted_block=block_pin, trusted_impact=impact_pin
    )
