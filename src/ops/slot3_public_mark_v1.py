"""One public LANE_3 observation for offline Shadow and Paper. No socket or execution ports."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
from math import isfinite
import re

from src.ops import ranked_shadow_ws_v1 as shadow
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    PaperBookV1,
    _fresh,
)
from src.ops.bounded_peaktrade_system_composition_v1.paper_public_mark_input_v1 import (
    PaperPublicMarkInputV1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    RankedPaperSlotV1,
    ZkpPaperMarketV1,
    bind_zkp_paper_market_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_canonical_price_provenance_v1 import (
    INDEX_SOURCE_OKX_INDEX_TICKERS,
    MARK_SOURCE_OKX_PUBLIC_MARK_PAYLOAD,
    TEMPORAL_DERIVED_CURRENT,
    price_clock_json_v1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_mark_price_freshness_v1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.mark_price_contract_v1 import (
    PublicMarkPriceV1,
    parse_public_mark_price_response_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import canonical_json_dumps


def _require(condition, reason):
    if not condition:
        raise ValueError("SLOT3_WS_" + reason)


@dataclass(frozen=True)
class Slot3SubscriptionV1:
    """The caller pins the original assignment and the acknowledged public connection."""

    slot: RankedPaperSlotV1
    selection_digest: str
    transition_id: str
    session: str
    endpoint: str
    generation: str
    connection: str
    ack: str
    ack_received_ns: int
    ack_mono_ns: int
    request: str

    def validate(self):
        slot = self.slot
        _require(
            type(slot) is RankedPaperSlotV1
            and slot.lane_id == "LANE_3"
            and slot.instrument_type in ("SWAP", "FUTURES")
            and not slot.delivery_future
            and self.endpoint == shadow.EEA_PUBLIC_WS_BASE
            and all(
                type(x) is str and x.strip()
                for x in (
                    self.session,
                    self.connection,
                    self.selection_digest,
                    self.transition_id,
                    self.generation,
                )
            )
            and re.fullmatch("[0-9a-f]{64}", self.selection_digest)
            and re.fullmatch(r"slot3-public-[A-Za-z0-9][A-Za-z0-9_.-]*", self.session)
            and re.fullmatch("[0-9a-f]{32}", self.generation)
            and all(type(t) is int and t > 0 for t in (self.ack_received_ns, self.ack_mono_ns)),
            "SCOPE",
        )
        kind = "linear_perpetual" if slot.instrument_type == "SWAP" else "linear_dated_future"
        identity = slot.instrument_id.split(":")
        _require(
            len(identity) == 6
            and all(identity)
            and identity[:4] == ["okx_eea", kind, slot.base_currency, slot.quote_currency]
            and identity[4] == slot.quote_currency
            and identity[5] == slot.native_id.lower()
            and (
                slot.native_id == slot.index_id + "-SWAP"
                if slot.instrument_type == "SWAP"
                else re.fullmatch(re.escape(slot.index_id) + "_UM_XPERP-[0-9]{6}", slot.native_id)
            ),
            "CONTRACT",
        )
        request = shadow._decode(self.request)
        channels = {
            **{
                c: slot.native_id for c in (shadow.MARK, shadow.BOOK, shadow.TICKER, "funding-rate")
            },
            shadow.INDEX: slot.index_id,
        }
        args = request.get("args")
        _require(
            set(request) == {"id", "op", "args"}
            and request["id"] == self.generation
            and request["op"] == "subscribe"
            and type(args) is list
            and all(
                type(a) is dict
                and type(a.get("channel")) is str
                and a["channel"] in channels
                and a == shadow._arg(a["channel"], channels[a["channel"]])
                for a in args
            )
            and len({a["channel"] for a in args}) == len(args)
            and shadow._arg(shadow.MARK, slot.native_id) in args,
            "REQUEST",
        )
        ack = shadow._decode(self.ack)
        _require(
            ack.get("id") == self.generation
            and set(ack) == {"id", "event", "arg", "connId"}
            and shadow._ack(ack, shadow.MARK, slot.native_id) == self.connection,
            "ACK",
        )

    @property
    def digest(self):
        return sha256(canonical_json_dumps(asdict(self)).encode()).hexdigest()


@dataclass(frozen=True)
class Slot3MarkFrameV1:
    """Source metadata belongs to the receiving socket, never inferred from the symbol."""

    subscription_digest: str
    lane_id: str
    connection: str
    generation: str
    raw: str
    sha256: str
    received_ns: int
    mono_ns: int


@dataclass(frozen=True)
class Slot3MarketHandoffV1:
    subscription: Slot3SubscriptionV1
    frame: Slot3MarkFrameV1
    shadow_mark: PublicMarkPriceV1
    shadow_book: PaperBookV1
    paper_input: dict
    paper_book: PaperBookV1
    book_sha256: str


class Slot3MarkStreamV1:
    """Sequential consumer. A reconnect needs a new subscription and a new stream."""

    def __init__(self, subscription: Slot3SubscriptionV1):
        _require(type(subscription) is Slot3SubscriptionV1, "SUBSCRIPTION")
        subscription.validate()
        self._sub = subscription
        self._paper = PaperPublicMarkInputV1(
            slot=subscription.slot, session=subscription.session, binding_digest=subscription.digest
        )
        self._closed = False
        self._latest = None
        self._last_ns = subscription.ack_received_ns
        self._last_mono = subscription.ack_mono_ns

    def close(self):
        self._closed = True
        self._latest = None

    def _decode(self, frame):
        sub = self._sub
        _require(
            not self._closed
            and type(frame) is Slot3MarkFrameV1
            and frame.subscription_digest == sub.digest
            and frame.lane_id == sub.slot.lane_id
            and frame.connection == sub.connection
            and frame.generation == sub.generation
            and type(frame.raw) is str
            and sha256(frame.raw.encode()).hexdigest() == frame.sha256
            and type(frame.received_ns) is int
            and type(frame.mono_ns) is int
            and sub.ack_received_ns <= frame.received_ns
            and sub.ack_mono_ns < frame.mono_ns,
            "RECEIPT",
        )
        payload = shadow._decode(frame.raw)
        row = shadow._row(payload, shadow.MARK, sub.slot.native_id)
        _require(
            set(payload) == {"arg", "data"}
            and row.get("instType") == sub.slot.instrument_type
            and row.get("idxPx") in (None, "")
            and type(row["markPx"]) is str
            and isfinite(float(row["markPx"]))
            and shadow._timestamp(row) * 1_000_000 <= frame.received_ns,
            "MARK",
        )
        return payload, row

    def verify_clock(self, owner, fact, envelope, context, now, prices):
        """Validate one original WS mark and the separate index for comparison only."""
        _require(
            self._latest is not None
            and owner is self._paper
            and self._latest[1] is fact
            and self._latest[2] is envelope
            and context is self._latest[3]
            and now == self._latest[4],
            "INPUT",
        )

        frame = self._latest[0]
        payload, row = self._decode(frame)
        captured = fact.timestamps.captured_at
        _require(
            prices.venue_native_id == self._sub.slot.native_id
            and prices.mark_source == MARK_SOURCE_OKX_PUBLIC_MARK_PAYLOAD
            and prices.index_source == INDEX_SOURCE_OKX_INDEX_TICKERS
            and prices.mark_temporal_class == TEMPORAL_DERIVED_CURRENT
            and prices.mark_clock_json == price_clock_json_v1(payload, captured)
            and prices.index_clock_json
            == price_clock_json_v1(context.index_payload, context.index_acquired_at),
            "CLOCK_BINDING",
        )
        _fresh(row, frame.received_ns / 1e9, now, classify_live_mark_price_freshness_v1)
        prices.validate_against_cycle_inputs_v1(
            mark_px=float(row["markPx"]),
            index_px=float(context.index_payload["data"][0]["idxPx"]),
            venue_native_id=self._sub.slot.native_id,
        )
        prices._check_index_clock(row, now)
        return shadow._timestamp(row) / 1000

    def evidence(self):
        _require(self._latest is not None, "INACTIVE")
        return dict(
            schema="slot3.public-mark.v1",
            subscription=asdict(self._sub),
            frame=asdict(self._latest[0]),
        )

    def handoff(
        self, frame: Slot3MarkFrameV1, *, context: ZkpPaperMarketV1, now: float
    ) -> Slot3MarketHandoffV1:
        """Consume once, even if the context blocks this mark. No later backfill."""
        payload, _ = self._decode(frame)
        _require(
            frame.received_ns >= self._last_ns
            and frame.mono_ns > self._last_mono
            and type(now) in (float, int)
            and isfinite(now)
            and now >= frame.received_ns / 1e9,
            "ORDER",
        )
        self._last_ns, self._last_mono = frame.received_ns, frame.mono_ns
        ((fact, envelope),) = self._paper.receive(payload, received_ns=frame.received_ns)
        _require(
            not (envelope.duplicate or envelope.corrected or envelope.out_of_order), "SEQUENCE"
        )
        self._verify_market(context, envelope.event_ts_ms, frame.received_ns, now)
        self._latest = frame, fact, envelope, context, now
        receipts = []
        try:
            event = self._paper.check_context(
                fact,
                envelope,
                context=context,
                now=now,
                record_input=receipts.append,
                slot3_ws=self,
            )
            mark = parse_public_mark_price_response_v1(
                payload,
                expected_venue_instrument_id=self._sub.slot.native_id,
                receive_ts_unix=frame.received_ns / 1e9,
                wall_now_unix=now,
                max_stale_seconds=shadow.MAX_AGE[shadow.MARK],
            )
            _require(
                event == mark.event_ts_unix and mark.mark_px == float(fact.mark_px), "DIVERGENCE"
            )
            book = context.book
            return Slot3MarketHandoffV1(
                self._sub,
                frame,
                replace(mark, endpoint=shadow.MARK),
                PaperBookV1(book.bids[:5], book.asks[:5]),
                receipts[0],
                book,
                context.source_hashes["book"],
            )
        finally:
            self._latest = None

    def _verify_market(self, market, event_ms, received_ns, now):
        _require(
            type(market) is ZkpPaperMarketV1
            and market.slot == self._sub.slot
            and market.observed_unix <= received_ns / 1e9,
            "CONTEXT",
        )
        originals = market.original_bodies
        observations = market.source_observations
        _require(
            originals and observations and originals.keys() == observations.keys(), "ORIGINALS"
        )
        for name, receipt in observations.items():
            body = originals[name]
            _require(
                sha256(body).hexdigest() == receipt.body_sha256
                and canonical_json_dumps(json.loads(body)) == canonical_json_dumps(receipt.payload),
                "SOURCE",
            )
        # Reconstruct the previously admitted snapshot. Its REST Mark is never substituted
        # for the incoming event. Recheck companion clocks at the actual handoff below.
        rebuilt = bind_zkp_paper_market_v1(
            observations,
            policy=market.policy,
            observed_unix=market.observed_unix,
            slot=market.slot,
            original_bodies=originals,
        )
        _require(rebuilt == market, "SNAPSHOT")
        _require(market.funding_deadline is not None and now <= market.funding_deadline, "FUNDING")
        for name in ("book", "ticker", "index", "usdc-index", "open-interest", "funding"):
            _require(
                shadow._timestamp(observations[name].payload["data"][0]) <= event_ms,
                "FUTURE_SOURCE",
            )
