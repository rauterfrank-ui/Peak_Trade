"""Replay a flat ETH research entry from archived OKX Mark updates, in arrival order."""

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
from src.experiments.eth_mark_core_evidence_v1 import store_core
from src.ops.decision_config_ownership_and_consumer_closure_v1.canonical_values_v1 import (
    canonical_confirmation_epochs_v1,
    canonical_decision_config_digest_v1,
)
from src.ops.first_entry_mark_clock_v2 import run_first_entry_mark_cycle_v2
from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
    prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_reconciliation_admission_v1 import (
    build_explicit_non_productive_bounded_harness_master_v2_reconciliation_admission_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1


def replay_eth_mark_entry_v1(packet, *, experiment_id, core_folder=None):
    if not experiment_id or packet["experiment_id"] != experiment_id:
        raise ValueError("ETH research capture experiment mismatch")
    bound = BoundInstrumentV1(**packet["bound"])
    if bound.venue_native_id != "ETH-USDT-SWAP" or not packet["events"]:
        raise ValueError("ETH research entry requires a bound ETH swap and recorded Mark events")
    source = digest_v1(packet)
    admission = build_explicit_non_productive_bounded_harness_master_v2_reconciliation_admission_v1(
        bound_instrument_id=bound.instrument_id,
        session_id=packet["experiment_id"],
        repository_sha=packet["repository_sha"],
    )
    decisions = []
    previous_clock = None
    previous_history = None
    with TemporaryDirectory(prefix="eth-research-mark-entry-") as folder:
        root = Path(folder)
        for event in packet["events"]:
            tick = event["mark_acquired_at_utc"]
            acquired = datetime.fromisoformat(tick.replace("Z", "+00:00"))
            clock = event["observed_unix"]
            if (
                acquired.tzinfo is None
                or acquired.timestamp() > clock
                or (previous_clock is not None and clock < previous_clock)
            ):
                raise ValueError("ETH research capture clocks are inconsistent")
            previous_clock = clock
            history = event["mark_candles_payload"]
            if any(int(row[0]) + 60_000 > acquired.timestamp() * 1000 for row in history["data"]):
                raise ValueError("ETH research Mark history contains a future close")
            history_digest = digest_v1(history)
            if history_digest != previous_history:
                join = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
                    evidence_store_root=root / "g17",
                    bound_instrument=bound,
                    mark_candles_payload=history,
                    receive_or_capture_timestamp=str(round(acquired.timestamp() * 1000)),
                )
                if join.fail_closed or join.producer is None:
                    raise ValueError(
                        f"ETH research volatility context unavailable: {join.reason_code}"
                    )
                previous_history = history_digest
            result = run_first_entry_mark_cycle_v2(
                offline_state_root=root,
                bound=bound,
                venue_flat=True,
                reconciliation=admission,
                g17_producer=join.producer,
                cycle_id=event["cycle_id"],
                observed_unix=clock,
                mark_acquired_at_utc=tick,
                index_acquired_at_utc=event.get("index_acquired_at_utc", ""),
                mark_price_payload=event["mark_price_payload"],
                candles_payload=event["candles_payload"],
                index_tickers_payload=event["index_tickers_payload"],
                bid_px=event["bid_px"],
                ask_px=event["ask_px"],
                volume=event["volume"],
                open_interest=event["open_interest"],
                funding_rate=event["funding_rate"],
            )
            cycle = result.cycle
            replay = cycle.replay if cycle else None
            evidence = replay.evidence if replay else None
            context = replay.intermediate.market_context if replay and replay.intermediate else None
            decisions.append(
                dict(
                    observation_digest=digest_v1(event),
                    venue_mark_time=result.mark_event_unix,
                    received=tick,
                    evaluated_unix=clock,
                    status=result.status,
                    core_mark_price=context.mark_price if context else None,
                    core_decision_time=context.decision_time if context else None,
                    decision_id=evidence.decision_id if evidence else None,
                    outcome=cycle.decision_outcome if cycle else None,
                    bull_assessment=evidence.bull_assessment_ref if evidence else None,
                    bear_assessment=evidence.bear_assessment_ref if evidence else None,
                    reasons=list(cycle.fail_reasons) if cycle else [],
                )
            )
            if core_folder is not None and evidence is not None:
                row = decisions[-1]
                row["core_digest"] = store_core(
                    core_folder, result, row, event, experiment_id, source, len(decisions) - 1
                )
            if result.status in ("ENTRY_DECIDED", "BLOCKED"):
                break
    return dict(
        schema="eth_research_mark_entry.v1",
        experiment_id=packet["experiment_id"],
        source_digest=source,
        config_digest=canonical_decision_config_digest_v1(),
        confirmation_epochs=canonical_confirmation_epochs_v1(),
        decisions=decisions,
    )
