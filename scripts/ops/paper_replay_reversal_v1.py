"""Simulate net fills on isolated copies of sealed Paper episode checkpoints."""

from dataclasses import replace
from decimal import Decimal

from src.ops.bounded_peaktrade_system_composition_v1.xperp_paper_episode_outcome_v1 import _Archive
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_continuation_v1 import (
    PaperReversalPlannerV1,
    _BUDGET_POLICY,
    canonical_digest_v1,
    load_slot_entry_budget_v1,
    ProductiveFuturesAccountingSessionV1,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import SimulatedFillInputV1
from src.ops.ranked_slot_run_source_v1 import read_paper_entry_admission_v1, read_ranked_run_slot_v1
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1


def replay_switch_id(fact, context, step):
    return "paper-ws-replay:" + canonical_digest_v1(
        dict(
            session=fact.provenance.session_id,
            lane=context.slot.lane_id,
            selection=fact.instrument.mapping_provenance_digest,
            mark_digest=fact.provenance.raw_payload_digest,
            captured_at=fact.timestamps.captured_at,
            context_sources=context.source_hashes,
            event_ms=fact.timestamps.venue_event_time_ms,
            step=step,
        )
    )


class ArchivedPaperReversal:
    def __init__(self, root, identity, repo):
        archive = self.archive = _Archive(root, identity["lane"])
        config = archive.profile.get("ranked_config")
        if (
            not config
            or root.name != identity["session"]
            or archive.slot.instrument_id != identity["canonical_id"]
            or archive.slot.native_id != identity["native_id"]
        ):
            raise ValueError("PAPER_REPLAY_POSITION_SESSION_MISMATCH")
        assignment = read_ranked_run_slot_v1(config)
        if assignment.selection.integrity_digest != identity["binding_digest"]:
            raise ValueError("PAPER_REPLAY_POSITION_SELECTION_MISMATCH")
        self.ws_selection = assignment.selection.integrity_digest
        admission = read_paper_entry_admission_v1(config, assignment)
        self.bound = BoundInstrumentV1(**archive.profile["instrument_binding"])
        admission.require_binding_v1(self.bound)
        admission.require_current_v1(archive.opening["fill"]["event_time_unix"])
        self.budget = load_slot_entry_budget_v1(repo / _BUDGET_POLICY)
        if self.budget.to_dict_v1() != archive.profile["entry_budget"]:
            raise ValueError("PAPER_REPLAY_POSITION_BUDGET_MISMATCH")
        # Consume each archived parent at most once within this replay.
        self.filled_episodes = set()
        self.intervals = []
        window_start = archive.window["started_at"]
        window_end = window_start + archive.window["duration_seconds"]
        start = archive.opening["fill"]["event_time_unix"]
        funding = archive.read("opening-plan.json")["costs"]["next_funding_unix"]
        for episode, successor, booking in archive.closed().values():
            end = booking["fill"]["event_time_unix"]
            if not window_start <= start < end < window_end:
                raise ValueError("PAPER_REPLAY_EPISODE_TIME_MISMATCH")
            self.intervals.append((start, end, funding, episode))
            start = end
            funding = booking["plan"]["costs"]["next_funding_unix"]
        if archive.read("closeout.json")["status"] == "WINDOW_ENDED_OCCUPIED":
            self.intervals.append((start, window_end, funding, successor))

    def simulate(self, fact, context, decision):
        if (
            fact.provenance.session_id != self.archive.root.name
            or fact.provenance.transport != "ws"
            or fact.instrument.mapping_provenance_digest != self.ws_selection
            or fact.instrument.canonical_instrument_id != self.bound.instrument_id
            or context.slot != self.archive.slot
        ):
            raise ValueError("PAPER_REPLAY_POSITION_SESSION_MISMATCH")
        step = dict(decision)
        decision_id = step.pop("decision_id")
        if (
            decision_id != replay_switch_id(fact, context, step)
            or not step["switch_condition_met"]
            or step["m_t"] != float(fact.mark_px)
        ):
            raise ValueError("PAPER_REPLAY_SWITCH_BINDING_MISMATCH")
        now = context.observed_unix
        event = fact.timestamps.venue_event_time_ms / 1000
        for start, end, funding, identity in self.intervals:
            if start < step["previous_event_ms"] / 1000 < event <= now < end:
                break
        else:
            raise ValueError("PAPER_REPLAY_NO_CONTEMPORANEOUS_POSITION")
        expected = ("bear", "bull") if identity.position_side == "short" else ("bull", "bear")
        if (step["state_pre"], step["state_post"]) != expected:
            raise ValueError("PAPER_REPLAY_POSITION_SIDE_MISMATCH")
        if identity.episode_id in self.filled_episodes:
            raise ValueError("PAPER_REPLAY_EPISODE_ALREADY_REVERSED")
        if now >= funding or context.funding_time_unix != funding:
            raise ValueError("PAPER_REPLAY_POSITION_FUNDING_CHECKPOINT_REQUIRED")
        episode, source = self.archive.episode(identity)
        accounting = ProductiveFuturesAccountingSessionV1.from_durable_dict(
            source["accounting_checkpoint"]
        )
        if (
            accounting.last_fill_time != start
            or accounting.position.side.value != identity.position_side
            or accounting.contract != context.native_contract
        ):
            raise ValueError("PAPER_REPLAY_POSITION_CHECKPOINT_MISMATCH")
        mark_digest = fact.provenance.raw_payload_digest
        binding = dict(
            episode_id=identity.episode_id,
            position_source=episode.entry_source_ref,
            decision_id=decision_id,
            ws_mark_digest=mark_digest,
            session=fact.provenance.session_id,
            binding_digest=self.bound.selection_integrity_digest,
            ws_selection_digest=self.ws_selection,
        )
        sources = dict(context.source_hashes)
        sources["rest-control-mark"] = sources.pop("mark")
        sources["ws-mark"] = mark_digest
        market = replace(
            context,
            mark=Decimal(fact.mark_px),
            market_event_unix=event,
            mark_acquired_at=fact.timestamps.captured_at,
            source_hashes=sources,
        )
        planner = PaperReversalPlannerV1(accounting, self.budget, self.bound, funding)
        prepared = planner.prepare(
            market,
            lambda: now,
            identity.position_side,
            Decimal(str(step["d_t"])),
            decision_id=decision_id,
            assessment_digest=canonical_digest_v1(binding),
        )
        if "fill_terms" not in prepared:
            return dict(status="REVERSAL_BLOCKED", **binding, **prepared), None
        terms = prepared.pop("fill_terms")
        plan = dict(
            status="OFFLINE_REVERSAL_PLAN",
            **binding,
            **prepared,
            side=terms["side"],
            net_contracts=str(terms["quantity"]),
            source_hashes=market.source_hashes,
        )
        fill = SimulatedFillInputV1(fill_id="direct-reversal:" + canonical_digest_v1(plan), **terms)
        applied = accounting.apply_simulated_net_reversal_v1(
            fill,
            current_contracts=Decimal(plan["current_contracts"]),
            target_contracts=Decimal(plan["target_contracts"]),
        )
        booking = dict(
            fill=fill.to_dict(),
            accounting=accounting.to_durable_dict(),
            accounting_output_digest=applied.accounting_output_digest,
        )
        self.filled_episodes.add(identity.episode_id)
        return plan, booking
