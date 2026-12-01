"""Numerical Double Play decisions for a single archive replay, without execution ports."""

from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
    prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1
from trading.market_state.distinct_market_observation_acceptor_v1 import ObservationCandidateV1
from trading.market_state.observation_identity_v1 import InstrumentObservationKeyV1
from trading.master_v2.golden_geometry_engine_v1 import (
    compute_canonical_base_geometry_magnitude_from_mark_and_volatility_v1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.contracts_v1 import (
    RunningReferenceStateV1,
    SelectedFutureInputV1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.initialization_pipeline_v1 import (
    run_initialization_l1_through_l5_v1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.l6_dynamic_scope_generator_v1 import (
    ExplicitPassthroughDynamicScopeGeneratorV1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.running_mechanics_pipeline_v1 import (
    run_running_mechanics_l8_through_l10_v1,
)
from trading.master_v2.naked_mv2_dp_explicit_layered_core_v1.scope_pipeline_v1 import (
    run_scope_l5_through_l7_v1,
)


class PaperReplayDoublePlay:
    def __init__(self, assignment):
        selection = assignment.selection
        self.bound = BoundInstrumentV1(
            instrument_id=selection.instrument_id,
            venue_native_id=selection.venue_native_id,
            ranking_snapshot_id=selection.ranking_snapshot_id,
            ranking_integrity_digest=selection.ranking_integrity_digest,
            universe_snapshot_id=assignment.universe_id,
            selection_id=selection.selection_id,
            selection_integrity_digest=selection.integrity_digest,
            selection_state="OFFLINE_COMPONENT_REPLAY",
        )
        self.selected = SelectedFutureInputV1(
            self.bound.instrument_id,
            InstrumentObservationKeyV1("OKX", self.bound.instrument_id, self.bound.venue_native_id),
        )
        self.previous_candidate = None
        self.nullline = None
        self.window = None
        self.last_event = None

    def _volatility(self, context):
        if context.g17_window_digest != self.window:
            with TemporaryDirectory(prefix="paper-replay-g17-") as root:
                result = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
                    evidence_store_root=Path(root),
                    bound_instrument=self.bound,
                    mark_candles_payload=context.g17_payload,
                    receive_or_capture_timestamp=context.g17_acquired_at,
                )
                if result.fail_closed or not result.estimate_present:
                    raise ValueError("PAPER_REPLAY_G17_ESTIMATE_REQUIRED")
                estimate = result.producer.output_port_v1().estimate
                if (
                    estimate.fallback_used
                    or estimate.as_of_event_time.timestamp() != context.g17_c1_open_unix
                ):
                    raise ValueError("PAPER_REPLAY_G17_FINALIZED_PAIR_REQUIRED")
                self.sigma = estimate.value
                self.window = context.g17_window_digest
        return self.sigma

    def advance(self, fact, context):
        mark = float(fact.mark_px)
        event = fact.timestamps.venue_event_time_ms
        if self.last_event is not None and event <= self.last_event:
            raise ValueError("PAPER_REPLAY_EVENT_MUST_ADVANCE")
        sigma = self._volatility(context)
        if self.nullline is None:
            current = ObservationCandidateV1(
                "OKX", self.bound.instrument_id, self.bound.venue_native_id, event / 1000, mark
            )
            previous = self.previous_candidate
            self.previous_candidate = current
            self.last_event = event
            if previous is None:
                return None
            initial = run_initialization_l1_through_l5_v1(
                selected=self.selected, observation_candidates=[previous, current]
            )
            if not initial.l5_reached or initial.fail_closed:
                return None
            self.nullline = initial.nullline
            self.regime = initial.regime_state.regime
            self.reference = self.nullline.nullline_price
            return None

        distance = compute_canonical_base_geometry_magnitude_from_mark_and_volatility_v1(
            instrument_id=self.bound.instrument_id,
            mark_price=mark,
            volatility_estimate=sigma,
            observation_lineage_id=fact.provenance.raw_payload_digest,
        )
        if not distance.ok:
            raise ValueError("PAPER_REPLAY_GEOMETRY_INVALID")
        scope = run_scope_l5_through_l7_v1(
            nullline=self.nullline,
            proposed_d_t=distance.output.magnitude,
            generator=ExplicitPassthroughDynamicScopeGeneratorV1(),
        )
        if scope.fail_closed or not scope.l7_reached:
            raise ValueError("PAPER_REPLAY_SCOPE_INVALID")
        step = run_running_mechanics_l8_through_l10_v1(
            scope=scope.scope,
            regime=self.regime,
            mark_price_m_t=mark,
            running_reference=RunningReferenceStateV1(self.bound.instrument_id, self.reference),
        )
        predecessor = self.last_event
        self.reference = mark if step.r_t_reset_performed else step.r_t_post
        self.regime = step.state_post
        self.last_event = event
        return dict(previous_event_ms=predecessor, **asdict(step))
