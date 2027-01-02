"""Stunde null — isolated first-entry decision backtest on pinned OKX ETH archives.

Run with scripts/pt -m src.backtest.stunde_null_offline_v1 ARCHIVE --capture-sha256 PIN
where PIN is the trusted capture body digest from the original attempt anchor.
No subscriptions, order adapter, learned-state updates, fills or P&L. Each archive
starts flat with a fresh cursor. Never splice across a rejected observation.
Exit 2 returns the accepted prefix and the first rejection. No successful entry
is treated as a fill. Only the standalone macOS invocation installs an OS sandbox.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.eth_okx_mark_service_v1 import plan_for, stamp, verified_packet
from src.learning.deterministic_decision_outcome_v0.capture_v0 import current_capture_binding_v0
from src.ops.decision_config_ownership_and_consumer_closure_v1.canonical_values_v1 import (
    canonical_decision_config_digest_v1,
)
from src.ops.first_entry_mark_clock_v2 import (
    ENTRY_MARK_STATE_DIRECTORY,
    LANE_ID,
    run_first_entry_mark_cycle_v2,
)
from src.ops.full_core_live_path_composition_root_v1.current_core_entry_assessment_frame_v1 import (
    read_current_core_entry_assessment_frame_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_canonical_price_provenance_v1 import (
    ProductiveCanonicalPriceProvenanceError,
    build_cmc_mark_provenance_from_okx_mark_price_payload_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
    prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_reconciliation_admission_v1 import (
    build_explicit_non_productive_bounded_harness_master_v2_reconciliation_admission_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
    load_current_productive_sidestate_confirmation_cursor_v1,
    parse_current_productive_sidestate_confirmation_cursor_v1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_best_bid_ask_freshness_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.durable_state_v1 import (
    SLOT3_TESTNET_L10_V1,
)


def _existing_configuration():
    """Only allow idempotent readback. A missing ledger must never bootstrap here."""
    from src.governance.f1_m9_productive_apply_durable_ledger_paths_v1 import (
        resolve_canonical_f1_m9_productive_apply_ledger_paths_v1,
        resolve_canonical_f1_m9_threshold_value_authorization_ledger_paths_v1,
    )
    from src.governance.f1_m9_productive_apply_ledger_v1 import find_apply_ledger_entry_v1
    from src.governance.f1_m9_productive_runtime_apply_start_artifacts_v1 import (
        load_owner_runtime_apply_start_wp_decision_v1,
    )
    from src.governance.f1_m9_threshold_value_authorization_ledger_v1 import (
        find_threshold_ledger_entry_v1,
    )

    policy = load_owner_runtime_apply_start_wp_decision_v1(
        repo_root=Path(__file__).resolve().parents[2]
    )
    a = resolve_canonical_f1_m9_productive_apply_ledger_paths_v1()
    t = resolve_canonical_f1_m9_threshold_value_authorization_ledger_paths_v1()
    if not (
        a.revocation_ledger_path.is_file()
        and t.threshold_revocation_ledger_path.is_file()
        and find_apply_ledger_entry_v1(
            apply_ledger_path=a.apply_ledger_path,
            owner_apply_authorization_record_digest=policy["authorized_owner_apply_record_digest"],
        )
        and find_threshold_ledger_entry_v1(
            threshold_ledger_path=t.threshold_ledger_path,
            threshold_value_authorization_record_digest=policy[
                "ratified_threshold_record_digest_bound"
            ],
        )
    ):
        raise ValueError("offline replay requires existing configuration records")


def _archive(root: Path, pin: str):
    plan = read_v1(root / "plan.json")
    attempt = read_v1(root / "selected.json")["attempt"]
    # Scheduled captures share the original feed. Authenticate their plan without
    # consuming any forecast, label, old decision or simulated trade as a feature.
    expected = plan_for(plan["experiment_id"], plan["repository_sha"], plan["count"])
    if "forecast_rule" in plan:
        from src.experiments.eth_mark_second_forecast_v1 import RULE

        expected["forecast_rule"] = dict(RULE)
        if "opening_reference" in plan:
            from src.experiments import eth_mark_opening_reference_v1 as opening

            expected["opening_reference"] = dict(
                rule=opening.RULE,
                source=opening.SOURCE,
                deadline=opening.window_start(plan).isoformat(),
                url=expected["context_urls"]["marks"],
            )
    if not re.fullmatch("[0-9a-f]{32}", attempt) or plan != expected:
        raise ValueError("invalid archive identity or plan")
    capture = read_v1(root / "attempts" / attempt / "capture.json")
    if digest_v1(capture) != pin:
        raise ValueError("untrusted capture")
    packet = verified_packet(root, plan, attempt)
    if packet["source_anchor"]["capture"] != pin:
        raise ValueError("capture changed during verification")
    ticker = capture["context"]["ticker"]
    quote = json.loads(ticker["raw"])["data"][0]
    quoted = quote.get("ts")
    if not isinstance(quoted, str) or not quoted.isascii() or not quoted.isdecimal():
        raise ValueError("quote requires original venue milliseconds")
    return packet, int(quoted) / 1000, stamp(ticker["received"])


def _rejection(e, native, quoted, received):
    now = e["observed_unix"]
    if e["mark_price_payload"]["data"][0].get("idxPx") not in (None, ""):
        raise ValueError("archive requires its separate index observation")
    provenance = build_cmc_mark_provenance_from_okx_mark_price_payload_v1(
        mark_price_payload=e["mark_price_payload"],
        venue_native_id=native,
        index_from_index_tickers=e["index_tickers_payload"],
        mark_acquired_at_utc=e["mark_acquired_at_utc"],
        index_acquired_at_utc=e["index_acquired_at_utc"],
    )
    try:
        provenance.require_current_mark_clock_v1(observed_unix=now)
    except ProductiveCanonicalPriceProvenanceError as exc:
        return str(exc)
    if not 0 < e["bid_px"] <= e["ask_px"] or not math.isfinite(e["ask_px"]):
        return "INVALID_QUOTE"
    for age in (received - quoted, now - received, now - quoted):
        verdict = classify_live_best_bid_ask_freshness_v1(age_seconds=age)
        if not verdict.publishable:
            return f"QUOTE:{verdict.reason}"
    return None


def _checked_replay(cycle):
    replay = cycle.replay
    ev, i = replay.evidence, replay.intermediate
    if not replay.replay_pass or not ev or not i or not cycle.outgoing_cursor:
        raise ValueError("incomplete replay")
    order = i.canonical_order_intent
    policy = i.entry_exit_decision
    if (
        ev.execution_eligible is not False
        or ev.adapter_compatible is not False
        or policy.execution_eligible is not False
        or policy.adapter_compatible is not False
        or (i.transition_decision and i.transition_decision.live_authorization_granted is not False)
        or (
            order is not None
            and (
                order.submission_authorized is not False
                or order.submission_effect != "NONE"
                or order.adapter_compatible is not False
                or order.execution_eligible is not False
            )
        )
    ):
        raise ValueError("offline authority violation")
    return ev, i, order, policy


def _decision(root, result, event, prior):
    cycle = result.cycle
    if result.status not in {"EVALUATED", "ENTRY_DECIDED"} or not cycle or not cycle.replay:
        raise ValueError(f"offline cycle rejected: {result.status}")
    ev, i, order, policy = _checked_replay(cycle)
    saved = load_current_productive_sidestate_confirmation_cursor_v1(
        root / ENTRY_MARK_STATE_DIRECTORY / LANE_ID
    )
    if not saved or digest_v1(saved) != digest_v1(cycle.outgoing_cursor.to_dict()):
        raise ValueError("cursor readback mismatch")
    cursor = parse_current_productive_sidestate_confirmation_cursor_v1(saved)
    frame = read_current_core_entry_assessment_frame_v1(cursor)
    switch = i.state_switch
    cm = i.market_context
    if not (
        frame["parent"]["decision_id"] == ev.decision_id
        and ev.decision_outcome == cycle.decision_outcome == policy.decision_outcome.value
        and cycle.cursor_restore_status == ("restored" if prior else "missing")
        and switch.previous_side_state == (prior["after"] if prior else "neutral_observe")
        and cursor.last_evaluated_trading_epoch
        == switch.trading_epoch
        == (prior["epoch"] + 1 if prior else 1)
        and cursor.side_state.value == switch.next_side_state
        and stamp(cm.market_event_time) == result.mark_event_unix
        and stamp(cm.decision_time) == event["observed_unix"]
        and cm.mark_price == float(event["mark_price_payload"]["data"][0]["markPx"])
        and cm.instrument_id == cursor.instrument_id
    ):
        raise ValueError("decision handoff mismatch")
    return dict(
        observation_digest=digest_v1(event),
        decision_id=ev.decision_id,
        epoch=switch.trading_epoch,
        event_time=cm.market_event_time,
        received=event["mark_acquired_at_utc"],
        decision_time=cm.decision_time,
        mark=cm.mark_price,
        index=cm.index_price,
        bid=cm.best_bid,
        ask=cm.best_ask,
        volatility=cm.volatility_estimate,
        scope_distance=i.effective_scope_magnitude,
        scope_anchor=i.runtime_scope_state_after.anchor_price,
        scope_event=switch.scope_event_type,
        before=switch.previous_side_state,
        after=cursor.side_state.value,
        previous_cursor=prior["cursor"] if prior else None,
        restore=cycle.cursor_restore_status,
        cursor=digest_v1(saved),
        signals=[a.signal_strength if a else None for a in (i.bull_assessment, i.bear_assessment)],
        composition=i.composition_result.composition_status.value,
        outcome=cycle.decision_outcome,
        reasons=list(ev.reason_codes),
        sizing_observed=i.capital_risk_sizing_decision is not None,
        intent_observed=order is not None,
        simulated_quantity=str(order.quantity) if order else None,
        quantity_unit=order.quantity_unit if order else None,
        submission_effect=order.submission_effect if order else "NONE",
    )


def _prepare(archive, capture_sha256):
    if current_capture_binding_v0() is not None or SLOT3_TESTNET_L10_V1.get() is not None:
        raise ValueError("ambient capture or testnet binding")
    packet, quoted, received = _archive(archive, capture_sha256)
    _existing_configuration()
    bound = BoundInstrumentV1(**packet["bound"])
    admission = build_explicit_non_productive_bounded_harness_master_v2_reconciliation_admission_v1(
        bound_instrument_id=bound.instrument_id,
        session_id=packet["experiment_id"],
        repository_sha=packet["repository_sha"],
    )
    return packet, quoted, received, bound, admission


def _history(root, bound, first):
    # verified_packet binds one history snapshot to the whole attempt.

    join = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
        evidence_store_root=root / "g17",
        bound_instrument=bound,
        mark_candles_payload=first["mark_candles_payload"],
        receive_or_capture_timestamp=str(round(first["observed_unix"] * 1000)),
    )
    if join.fail_closed or join.producer is None:
        raise ValueError(f"mark history rejected: {join.reason_code}")
    return join.producer


def _flat_step(root, bound, admission, producer, event):
    return run_first_entry_mark_cycle_v2(
        offline_state_root=root,
        bound=bound,
        reconciliation=admission,
        g17_producer=producer,
        venue_flat=True,
        cycle_id=event["cycle_id"],
        observed_unix=event["observed_unix"],
        mark_acquired_at_utc=event["mark_acquired_at_utc"],
        index_acquired_at_utc=event["index_acquired_at_utc"],
        mark_price_payload=event["mark_price_payload"],
        candles_payload=event["candles_payload"],
        index_tickers_payload=event["index_tickers_payload"],
        bid_px=event["bid_px"],
        ask_px=event["ask_px"],
        volume=event["volume"],
        open_interest=event["open_interest"],
        funding_rate=event["funding_rate"],
    )


def run_stunde_null_backtest_v1(archive: Path, *, capture_sha256: str) -> dict:
    """Replay the contiguous admissible prefix. A partial window is always explicit."""
    packet, quoted, received, bound, admission = _prepare(archive, capture_sha256)
    events = packet["events"]
    decisions = []
    stop = "END_OF_WINDOW"
    rejected = None
    with TemporaryDirectory(prefix="stunde-null-") as folder:
        root = Path(folder)
        producer = _history(root, bound, events[0])
        for event in events:
            reason = _rejection(event, bound.venue_native_id, quoted, received)
            if reason:
                stop = "INPUT_REJECTED"
                rejected = dict(
                    ordinal=len(decisions) + 1, reason=reason, observation_digest=digest_v1(event)
                )
                break
            result = _flat_step(root, bound, admission, producer, event)
            previous = decisions[-1] if decisions else None
            decisions.append(_decision(root, result, event, previous))
            if result.status == "ENTRY_DECIDED":
                stop = "ENTRY_AWAITING_FILL_EVIDENCE"
                break
    # P5 seals carry fresh UUIDs. Keep their exact readback in the hashed
    # report body and compare decision content separately across fresh runs.
    comparison = [
        {k: v for k, v in row.items() if k not in {"cursor", "previous_cursor"}}
        for row in decisions
    ]
    body = dict(
        schema="stunde_null_offline_backtest.v1",
        instrument_id=bound.instrument_id,
        capture_sha256=capture_sha256,
        source_revision=packet["repository_sha"],
        config_digest=canonical_decision_config_digest_v1(),
        observations=len(events),
        not_replayed=len(events) - len(decisions),
        stop=stop,
        rejected=rejected,
        decisions=decisions,
        decision_sequence_sha256=digest_v1(comparison),
        runtime_authorization_effect="NONE",
        economic_evidence=False,
    )
    return dict(body=body, sha256=digest_v1(body))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--capture-sha256", required=True)
    args = parser.parse_args()
    try:
        report = _standalone(args.archive, args.capture_sha256)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, f"invalid offline backtest: {exc}\n")
    print(json.dumps(report, sort_keys=True, allow_nan=False))
    return 2 if report["body"]["stop"] == "INPUT_REJECTED" else 0


def _standalone(archive, pin):
    return _isolated(run_stunde_null_backtest_v1, archive, capture_sha256=pin)


def _isolated(run, *args, **kwargs):
    # Apply the OS sandbox only to this standalone invocation, never to an importing caller.
    import sys
    import tempfile

    if sys.platform == "darwin":
        import ctypes

        with TemporaryDirectory(prefix="stunde-null-cli-") as directory:
            workspace = Path(directory).resolve()
            profile = (
                "(version 1)(deny default)(allow file-read* sysctl-read mach-lookup)"
                f'(allow file-write* (subpath {json.dumps(str(workspace))}) (literal "/dev/null"))'
            )
            error = ctypes.c_char_p()
            lib = ctypes.CDLL("/usr/lib/libsandbox.dylib")
            if lib.sandbox_init(profile.encode(), 0, ctypes.byref(error)):
                raise RuntimeError("offline isolation failed")
            tempfile.tempdir = str(workspace)
            return run(*args, **kwargs)
    return run(*args, **kwargs)


if __name__ == "__main__":
    raise SystemExit(main())
