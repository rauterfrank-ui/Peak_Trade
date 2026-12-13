"""Wallclock binding to hardened bridge v2 (no forced-wiring import).

Productive typed-volatility wiring edge:
  public mark observation
    → PT1M mark observation finalizer (session-local)
    → finalized PT1M mark sample (only on bucket close)
    → run_hardened_bridge_cycle_v2(finalized_pt1m_*)
    → CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from functools import wraps
from typing import Any, Optional, Sequence

from src.learning.deterministic_decision_outcome_v0.capture_v0 import DdoCaptureBindingV0
from src.ops.integrated_paper_shadow_observation_session_v1.market_data_policy_v1 import (
    MarketDataPolicyParamsV1,
    ObservationMarketTickV1,
    evaluate_market_data_sequence_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    EXECUTION_CLASS_ANALYTICAL,
    MARKET_TYPE_FUTURES,
    VENUE_OKX,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    requires_ranked_shadow_card_v1,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.constants_v2 import (
    CAPABILITY_ID,
    OWNER,
    REQUIRED_TICKER_PRICE_FIELD,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.hardening_cycle_bridge_v2 import (
    HardenedBridgeSessionStateV2,
    I17OfflineCandidateInputV2,
    ensure_pt1m_mark_observation_finalizer_v1,
    run_hardened_bridge_cycle_v2,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.market_data_price_basis_v2 import (
    build_explicit_mid_price_basis_v2,
)
from trading.market_state.distinct_market_observation_acceptor_v1 import (
    InstrumentObservationKeyV1,
    ObservationTransportMetadataV1,
)


@dataclass
class HardenedWallclockBridgeOutcomeV2:
    ok: bool
    bridge_cycle: Optional[dict[str, Any]] = None
    md_blockers: tuple[str, ...] = ()
    labels: dict[str, Any] = field(default_factory=dict)
    finalized_pt1m_emitted: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "md_blockers": list(self.md_blockers),
            "labels": dict(self.labels),
            "bridge_cycle": self.bridge_cycle,
            "finalized_pt1m_emitted": self.finalized_pt1m_emitted,
        }


def with_ranked_shadow_offline_replay_v1(evaluate):
    @wraps(evaluate)
    def run(**kwargs):
        journal = getattr(kwargs.get("ranked_entry"), "offline_replay", None)
        if journal is None:
            return evaluate(**kwargs)
        return journal.observe(evaluate, **kwargs)

    return run


@with_ranked_shadow_offline_replay_v1
def run_hardened_wallclock_bridge_observation_cycle_v2(
    *,
    bridge_state: HardenedBridgeSessionStateV2,
    ticks: Sequence[ObservationMarketTickV1],
    reference_price: Decimal,
    wall_now_unix: float,
    session_id: str,
    price_field: str = REQUIRED_TICKER_PRICE_FIELD,
    ddo_capture_binding: DdoCaptureBindingV0 | None = None,
    ddo_repository_sha: str | None = None,
    offline_candidate: I17OfflineCandidateInputV2 | None = None,
    ranked_swap_observation=None,
    ranked_entry=None,
    instrument_card_market: Any = None,
    instrument_card_bound: Any = None,
    instrument_card_budget: Any = None,
    instrument_card_execution_clock: Any = None,
) -> HardenedWallclockBridgeOutcomeV2:
    params = MarketDataPolicyParamsV1(
        venue=VENUE_OKX,
        market_type=MARKET_TYPE_FUTURES,
        allowed_instruments=(bridge_state.instrument_id,),
        network_allowed=False,
        wallclock_authorized_observe=True,
    )
    md = evaluate_market_data_sequence_v1(ticks, params=params, wall_now_unix=wall_now_unix)
    if not md.ok:
        return HardenedWallclockBridgeOutcomeV2(ok=False, md_blockers=tuple(md.blockers))

    mid = float(reference_price)
    event_ts = wall_now_unix
    receive_ts = wall_now_unix
    if ticks:
        mid = float(ticks[-1].mid_price)
        event_ts = float(ticks[-1].event_ts_unix)
        receive_ts = float(ticks[-1].receive_ts_unix)
    quote_market = ranked_swap_observation or instrument_card_market
    basis = build_explicit_mid_price_basis_v2(
        mid_price=mid,
        event_ts_unix=event_ts,
        receive_ts_unix=receive_ts,
        price_field=price_field,
        quote_source="ticker" if quote_market is None else "public_book",
        bid_px=None if quote_market is None else float(quote_market.book.bids[0][0]),
        ask_px=None if quote_market is None else float(quote_market.book.asks[0][0]),
    )

    # Productive typed-vol edge: finalize PT1M mark samples from distinct observations.
    # Decision cycles without a completed PT1M bucket do not invent vol observations.
    ranked_history_key = None
    if ranked_swap_observation is not None:
        if (
            ranked_swap_observation.canonical_id != ticks[-1].instrument_id
            or ranked_swap_observation.native_id != bridge_state.venue_instrument_id
        ):
            return HardenedWallclockBridgeOutcomeV2(
                ok=False, md_blockers=("RANKED_MARK_INSTRUMENT_MISMATCH",)
            )
        source_key = InstrumentObservationKeyV1(
            VENUE_OKX, ranked_swap_observation.canonical_id, ranked_swap_observation.native_id
        )
        host = bridge_state.typed_volatility_cmc_binding_host
        if (host is not None and host.producer.history.bound_instrument_key == source_key) or (
            host is None
            and ranked_entry is not None
            and bridge_state.venue_flat
            and requires_ranked_shadow_card_v1(
                ranked_swap_observation.native_id, ranked_entry, ranked_swap_observation
            )
        ):
            if (
                mid != float(ranked_swap_observation.mark)
                or event_ts != ranked_swap_observation.market_event_unix
            ):
                return HardenedWallclockBridgeOutcomeV2(
                    ok=False, md_blockers=("RANKED_MARK_OBSERVATION_BASIS_MISMATCH",)
                )
            ranked_history_key = source_key
    finalizer = ensure_pt1m_mark_observation_finalizer_v1(
        bridge_state, ranked_history_key=ranked_history_key
    )
    finalized = (
        None
        if instrument_card_market is not None
        else finalizer.observe_mark_v1(
            event_time_unix_seconds=event_ts,
            mark_price=mid,
            receive_time_unix_seconds=receive_ts,
        )
    )
    finalized_kwargs: dict[str, Any] = {}
    finalized_emitted = False
    if finalized is not None:
        finalized_emitted = True
        event_time = finalized.event_time_unix_seconds
        received = finalized.receive_time_unix_seconds
        if ranked_history_key is not None:
            # G17 indexes finalized OKX candles by bucket open. The close first
            # becomes known when the observation in the next bucket arrives.
            event_time = finalized.bucket_start_unix_seconds
            received = receive_ts
        transport = None
        if received is not None:
            transport = ObservationTransportMetadataV1(
                receive_time=float(received),
                wallclock_now=float(wall_now_unix),
            )
        finalized_kwargs = {
            "finalized_pt1m_venue": finalizer.venue,
            "finalized_pt1m_mark_price": float(finalized.mark_price),
            "finalized_pt1m_event_time_unix_seconds": float(event_time),
            "finalized_pt1m_transport": transport,
        }

    from src.ops.master_v2_card_precheck_v1 import CardEntryDeferredV1

    try:
        cycle = run_hardened_bridge_cycle_v2(
            bridge_state,
            mid_price=mid,
            event_ts_unix=wall_now_unix,
            session_id=session_id,
            price_basis=basis,
            ddo_capture_binding=ddo_capture_binding,
            ddo_repository_sha=ddo_repository_sha,
            offline_candidate=offline_candidate,
            ranked_swap_observation=ranked_swap_observation,
            ranked_entry=ranked_entry,
            instrument_card_market=instrument_card_market,
            instrument_card_bound=instrument_card_bound,
            instrument_card_budget=instrument_card_budget,
            instrument_card_execution_clock=instrument_card_execution_clock,
            **finalized_kwargs,
        )
    except CardEntryDeferredV1 as exc:
        review = exc.args[0]
        return HardenedWallclockBridgeOutcomeV2(
            ok=True,
            labels={"deferred_card": review},
            finalized_pt1m_emitted=finalized_emitted and "slot1_g17_close" in review,
        )
    if cycle.get("ranked_card_inputs") is not None:
        from src.ops.ranked_shadow_first_purchase_v1 import ranked_first_hit_evidence_v1

        first_hit = ranked_first_hit_evidence_v1(bridge_state, cycle, ticks[-1].sequence)
        if first_hit is not None:
            cycle["ranked_first_hit"] = first_hit
    labels = {
        "execution_class": EXECUTION_CLASS_ANALYTICAL,
        "paper_execution": False,
        "orders_submitted": False,
        "credentials_used": False,
        "fills_are_analytical_simulated_only": True,
        "decision_economics_bridge": CAPABILITY_ID,
        "bridge_owner": OWNER,
        "hardening_v2": True,
        "hold_stub_bypassed": True,
        "ai_layer_non_authority": True,
        "ai_layer_can_override_decisions": False,
        "typed_volatility_pt1m_finalizer_wired": True,
        "finalized_pt1m_emitted": finalized_emitted,
        "pt1m_finalizer_finalized_count": finalizer.finalized_count,
    }
    return HardenedWallclockBridgeOutcomeV2(
        ok=True,
        bridge_cycle=cycle,
        labels=labels,
        finalized_pt1m_emitted=finalized_emitted,
    )
