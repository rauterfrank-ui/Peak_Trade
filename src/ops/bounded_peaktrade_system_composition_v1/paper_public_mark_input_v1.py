"""Public mark-price push admission for one isolated Paper input stream."""

from dataclasses import replace
from datetime import datetime, timezone

from src.ops.full_core_live_path_composition_root_v1.current_productive_canonical_price_provenance_v1 import (
    build_cmc_mark_provenance_from_okx_mark_price_payload_v1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.event_pipeline_v1 import (
    EventSequenceStateV1,
    process_public_events_v1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_best_bid_ask_freshness_v1,
    classify_live_mark_price_freshness_v1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.facts_v1 import fact_digest
from src.ops.peak_trade_public_market_data_runtime_v1.ws_channel_normalizers_v1 import (
    normalize_ticker_row_to_mark_price_fact_v1,
)

from .paper_market_liquidity_v1 import _fresh, validate_public_paper_sources_v1
from .zkp_paper_market_v1 import zkp_public_queries_v1


class PaperPublicMarkInputV1:
    """One instance per public subscription and Paper session. No execution ports."""

    def __init__(self, *, slot, session, binding_digest):
        if not session or not binding_digest:
            raise ValueError("PAPER_WS_SESSION_BINDING_REQUIRED")
        self.slot = slot
        self.session = session
        self.ref = dict(
            venue="okx_eea",
            canonical_instrument_id=slot.instrument_id,
            venue_native_id=slot.native_id,
            instrument_type=slot.instrument_type,
            settlement_asset=slot.settlement_currency,
            mapping_provenance_digest=binding_digest,
        )
        self.sequence = EventSequenceStateV1()

    def receive(self, message, *, received_ns):
        if (
            not isinstance(message, dict)
            or set(message) != {"arg", "data"}
            or message.get("arg") != {"channel": "mark-price", "instId": self.slot.native_id}
            or not isinstance(message.get("data"), list)
            or not message["data"]
            or type(received_ns) is not int
            or received_ns <= 0
        ):
            raise ValueError("PAPER_WS_MARK_SUBSCRIPTION_OR_RECEIPT_INVALID")
        captured = datetime.fromtimestamp(received_ns / 1_000_000_000, timezone.utc).isoformat()
        facts = []
        # Validate all rows before advancing the stream cursor for this frame.
        for row in message["data"]:
            if not isinstance(row, dict) or row.get("instType") != self.slot.instrument_type:
                raise ValueError("PAPER_WS_FUTURE_REQUIRED")
            facts.append(
                normalize_ticker_row_to_mark_price_fact_v1(
                    row, instrument_ref=self.ref, captured_at=captured, session_id=self.session
                )
            )
        envelopes, _, _ = process_public_events_v1(events=[message], state=self.sequence)
        observed = []
        for fact, envelope in zip(facts, envelopes, strict=True):
            quality = replace(
                fact.quality,
                duplicate=envelope.duplicate,
                corrected=envelope.corrected,
                out_of_order=envelope.out_of_order,
            )
            observed.append((replace(fact, quality=quality), envelope))
        return observed

    def check_context(self, fact, envelope, *, context, now, record_input=None, slot3_ws=None):
        """Check an already bound REST context at use and the unchanged WS row at the Core seam."""
        receipt = self.checked_ws_input(fact, envelope, context=context, now=now)
        if slot3_ws is None and record_input is not None:
            record_input(receipt)
        # Preserve the original wire format. The offline Slot 3 observation
        # terminates here and never grants admission to a productive cycle.
        prices = build_cmc_mark_provenance_from_okx_mark_price_payload_v1(
            mark_price_payload=envelope.payload,
            venue_native_id=self.slot.native_id,
            index_from_index_tickers=context.index_payload,
            index_acquired_at_utc=context.index_acquired_at,
            mark_acquired_at_utc=fact.timestamps.captured_at,
        )
        if slot3_ws is None:
            return prices.require_current_mark_clock_v1(observed_unix=now)
        from src.ops.slot3_public_mark_v1 import Slot3MarkStreamV1

        if type(slot3_ws) is not Slot3MarkStreamV1:
            raise ValueError("SLOT3_WS_OWNER_REQUIRED")
        event = slot3_ws.verify_clock(self, fact, envelope, context, now, prices)
        if record_input is not None:
            record_input(dict(receipt, slot3_ws=slot3_ws.evidence(), authority="NONE"))
        return event

    def checked_ws_input(self, fact, envelope, *, context, now, previous_minute=False):
        """Return the checked WS evidence for Paper consumers."""
        candle_age_limit = 120 if previous_minute else 60
        if envelope.duplicate or envelope.corrected or envelope.out_of_order:
            raise ValueError("PAPER_WS_DUPLICATE_CORRECTION_OR_REORDER")
        if (
            fact.instrument.venue_native_id != self.slot.native_id
            or fact.instrument.canonical_instrument_id != self.slot.instrument_id
            or fact.instrument.mapping_provenance_digest != self.ref["mapping_provenance_digest"]
            or fact.provenance.session_id != self.session
            or fact.provenance.transport != "ws"
            or fact.provenance.endpoint_or_channel != "mark-price"
            or set(envelope.payload) != {"arg", "data"}
            or envelope.payload["arg"] != {"channel": "mark-price", "instId": self.slot.native_id}
            or len(envelope.payload["data"]) != 1
            or fact_digest(envelope.payload["data"][0]) != fact.provenance.raw_payload_digest
            or envelope.payload["data"][0].get("markPx") != fact.mark_px
            or envelope.event_ts_ms != fact.timestamps.venue_event_time_ms
        ):
            raise ValueError("PAPER_WS_MARK_BINDING_MISMATCH")
        received = datetime.fromisoformat(fact.timestamps.captured_at).timestamp()
        event = envelope.event_ts_ms / 1000
        for age in (received - event, now - received, now - event):
            verdict = classify_live_mark_price_freshness_v1(age_seconds=age)
            if not verdict.publishable:
                raise ValueError(f"PAPER_WS_MARK_CLOCK:{verdict.reason}")
        if context is None:
            raise ValueError("PAPER_WS_CONTEXT_MISSING")
        if context.slot != self.slot or context.observed_unix > received:
            raise ValueError("PAPER_WS_CONTEXT_BINDING_OR_TIME_MISMATCH")
        queries = zkp_public_queries_v1(context.policy.adv_days, slot=self.slot)
        del queries["mark"]
        inputs = {k: context.source_observations[k] for k in queries}
        payloads, captures, hashes = validate_public_paper_sources_v1(
            inputs, queries=queries, observed_unix=now
        )
        for name in ("book", "index", "usdc-index", "ticker", "open-interest"):
            classify = (
                classify_live_best_bid_ask_freshness_v1
                if name == "book"
                else classify_live_mark_price_freshness_v1
            )
            _fresh(payloads[name]["data"][0], captures[name], now, classify)
        if not 0 <= event - (context.g17_c1_open_unix + 60) < candle_age_limit:
            raise ValueError("PAPER_WS_FINALIZED_CONTEXT_MINUTE_MISMATCH")
        if now >= context.trade_deadline or (
            not self.slot.delivery_future and now < context.previous_funding_unix
        ):
            raise ValueError("PAPER_WS_FUNDING_WINDOW_EXPIRED")
        return dict(
            mode="PAPER",
            lane=self.slot.lane_id,
            fact=fact.to_dict(),
            mark_row=dict(envelope.payload["data"][0]),
            context_observed_unix=context.observed_unix,
            checked_at_unix=now,
            context_sources={
                name: {
                    "sha256": hashes[name],
                    "acquired_at_utc": inputs[name].acquired_at_utc,
                }
                for name in inputs
            },
        )
