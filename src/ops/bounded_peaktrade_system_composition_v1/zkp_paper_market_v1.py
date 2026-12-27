"""Public OKX inputs and quantity-bound liquidity for isolated XPERP Paper slots."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from copy import deepcopy
from decimal import Decimal
from time import time

from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    validate_public_paper_sources_v1 as validate_public_paper_sources_v1,
    PaperBookV1,
    PaperLiquidityPolicyV1,
    PaperLiquiditySnapshotV1,
    _adv,
    _decimal,
    _fresh,
    _one,
    _timestamp,
    collect_public_paper_sources_v1,
    load_paper_liquidity_policy_v1 as load_paper_liquidity_policy_v1,
)

from .slot2_paper_funding_v1 import FundingAdmissionError, FundingSelection

from src.ops.full_core_live_path_composition_root_v1.current_productive_candidate_input_gate_v1 import (
    finalized_candidate_candle_history_rejection_codes_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_canonical_price_provenance_v1 import (
    build_cmc_mark_provenance_from_okx_mark_price_payload_v1,
    build_provenance_from_resolved_cmc_mark_and_index_v1,
    price_clock_json_v1,
    INDEX_SOURCE_OKX_INDEX_TICKERS,
    INDEX_SOURCE_OKX_MARK_IDX_PX,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_pt1m_mark_sample_adapter_v1 import (
    extract_full_core_g17_pt1m_mark_ingest_fields_v1,
    mark_history_get_query_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_runtime_cycle_v1 import (
    extract_finalized_candle_closes_v1,
)
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_best_bid_ask_freshness_v1,
    classify_live_mark_price_freshness_v1,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1


@dataclass(frozen=True)
class XperpPaperSlotV1:
    lane_id: str
    base_currency: str
    expiry_code: str
    quote_currency = "USD"
    settlement_currency = "USD"
    instrument_type = "FUTURES"
    delivery_future = False

    @property
    def index_id(self):
        return f"{self.base_currency}-USD"

    @property
    def family(self):
        return f"{self.index_id}_UM_XPERP"

    @property
    def native_id(self):
        return f"{self.family}-{self.expiry_code}"

    @property
    def instrument_id(self):
        return f"okx_eea:linear_dated_future:{self.base_currency}:USD:USD:{self.native_id.lower()}"


@dataclass(frozen=True)
class RankedPaperSlotV1:
    lane_id: str
    native_id: str
    instrument_id: str
    base_currency: str
    quote_currency: str
    instrument_type: str

    @property
    def settlement_currency(self):
        return self.instrument_id.split(":")[4]

    @property
    def delivery_future(self):
        return self.instrument_type == "FUTURES" and "_UM_XPERP-" not in self.native_id

    @property
    def index_id(self):
        return f"{self.base_currency}-{self.quote_currency}"

    @property
    def family(self):
        return self.native_id.rsplit("-", 1)[0]


class IndependentSlot5PaperV1(RankedPaperSlotV1):
    """Instrument from a session-scoped, independent LANE_5 preparation."""


def standalone_paper_rules_v1(slot):
    return slot.lane_id == "LANE_2" or isinstance(slot, IndependentSlot5PaperV1)


ZKP_PAPER_SLOT = XperpPaperSlotV1("LANE_1", "ZKP", "310905")
UP_PAPER_SLOT = XperpPaperSlotV1("LANE_5", "UP", "310919")
UP_PAPER_ARCHIVED_SLOT2 = XperpPaperSlotV1("LANE_2", "UP", "310919")
IRYS_PAPER_SLOT = XperpPaperSlotV1("LANE_4", "IRYS", "310530")
NATIVE_ID = ZKP_PAPER_SLOT.native_id
INSTRUMENT_ID = ZKP_PAPER_SLOT.instrument_id
FAMILY = ZKP_PAPER_SLOT.family
INDEX_ID = ZKP_PAPER_SLOT.index_id
PAPER_FEE_RATE = Decimal("0.0005")
PAPER_ALLOCATION_USDC = Decimal("25")
_TOP = classify_live_best_bid_ask_freshness_v1
_MARK = classify_live_mark_price_freshness_v1


@dataclass(frozen=True)
class ZkpPaperFundingSettlementV1:
    event_unix: float
    realized_rate: Decimal
    preceding_mark_close_quote: Decimal


def _settled_funding(
    payload, mark_candles, *, native_id, previous, acquired_unix, instrument_type="FUTURES"
):
    rows = payload["data"]
    if not isinstance(rows, list):
        raise ValueError("ZKP_PAPER_FUNDING_HISTORY_INVALID")
    candles = {}
    for row in mark_candles["data"]:
        if row[5] == "1":
            candles.setdefault(row[0], []).append(row[4])
    seen, times, settlements = set(), [], []
    for row in rows:
        stamp = _timestamp(row, "fundingTime")
        event = stamp / 1000
        if row["instId"] != native_id or row["instType"] != instrument_type or stamp in seen:
            raise ValueError("ZKP_PAPER_FUNDING_HISTORY_IDENTITY_INVALID")
        seen.add(stamp)
        if event > previous:
            continue
        times.append(event)
        raw_rate = row["realizedRate"]
        if raw_rate == "":
            continue
        if not isinstance(raw_rate, str) or event > acquired_unix:
            raise ValueError("ZKP_PAPER_FUNDING_HISTORY_UNAVAILABLE_AT_CAPTURE")
        rate = _decimal(raw_rate)
        # The public rate history does not include OKX's account assessment mark.
        # Model the boundary mark with the exact preceding finalized minute close.
        prices = candles.get(str(stamp - 60_000), [])
        if stamp % 60_000 == 0 and len(prices) == 1:
            settlements.append(
                ZkpPaperFundingSettlementV1(event, rate, _decimal(prices[0], positive=True))
            )
    return tuple(sorted(times)), tuple(sorted(settlements, key=lambda row: row.event_unix))


@dataclass(frozen=True)
class ZkpPaperMarketV1:
    observed_unix: float
    market_event_unix: float
    native_contract: ContractMetadataV1
    maximum_contracts: Decimal
    lot_size: Decimal
    candles_payload: dict
    mark_payload: dict
    index_payload: dict
    mark_acquired_at: str
    g17_payload: dict
    g17_acquired_at: str
    g17_c1_open_unix: float
    g17_window_digest: str
    mark: Decimal
    book: PaperBookV1
    book_event_unix: float
    volume_contracts: Decimal
    oi_contracts: Decimal
    funding_rate: Decimal
    funding_floor: Decimal
    funding_cap: Decimal
    funding_time_unix: float | None
    usd_per_usdc: Decimal | None
    adv_usd: Decimal | None
    policy: PaperLiquidityPolicyV1
    source_hashes: dict[str, str]
    previous_funding_unix: float | None
    funding_history_times: tuple[float, ...]
    funding_settlements: tuple[ZkpPaperFundingSettlementV1, ...]
    slot: XperpPaperSlotV1 = ZKP_PAPER_SLOT
    source_observations: dict | None = None
    original_bodies: dict[str, bytes] | None = None

    # Non-USD observations carry the rate and volume in their actual quote.
    native_quote_per_usdc: Decimal | None = None
    native_adv_quote: Decimal | None = None
    expiry_unix: float | None = None
    venue_minimum: Decimal | None = None
    funding_selection: FundingSelection | None = None

    @property
    def index_acquired_at(self):
        receipt = (self.source_observations or {}).get("index")
        if (
            receipt is None
            or receipt.payload != self.index_payload
            or self.source_hashes.get("index") != receipt.body_sha256
        ):
            raise ValueError("PAPER_INDEX_SOURCE_MISMATCH")
        return receipt.acquired_at_utc

    def index_is_current_v1(self, now):
        """Recheck the original observation at use, independent of the Mark age."""
        try:
            prices = build_paper_mark_provenance_v1(
                mark_price_payload=self.mark_payload,
                venue_native_id=self.slot.native_id,
                index_from_index_tickers=self.index_payload,
                index_acquired_at_utc=self.index_acquired_at,
                mark_acquired_at_utc=self.mark_acquired_at,
                dated_paper_contract=self.slot.delivery_future,
            )
            prices.require_current_mark_clock_v1(observed_unix=now)
        except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
            return False
        return True

    @property
    def funding_deadline(self):
        from src.ops.opening_funding_ws_v1 import FundingPush

        if self.funding_selection:
            return self.funding_selection.deadline
        receipt = (self.source_observations or {}).get("funding")
        if isinstance(receipt, FundingPush):
            return receipt.deadline
        if (
            receipt is not None
            and isinstance(self.slot, RankedPaperSlotV1)
            and not self.slot.delivery_future
        ):
            from datetime import datetime

            # A GET can still expire after admission but before the simulated fill.
            received = datetime.fromisoformat(
                receipt.acquired_at_utc.replace("Z", "+00:00")
            ).timestamp()
            return min(
                received + 15, _timestamp(_one(receipt.payload, self.slot.native_id)) / 1000 + 180
            )
        return None

    def funding_evidence(self):
        return (
            {"funding_selection": self.funding_selection.evidence()}
            if self.funding_selection
            else {}
        )

    @property
    def minimum_order_quantity(self):
        return self.native_contract.min_qty if self.venue_minimum is None else self.venue_minimum

    @property
    def trade_deadline(self):
        return self.expiry_unix if self.slot.delivery_future else self.funding_time_unix

    @property
    def cost_deadlines(self):
        dates = {"next_funding_unix": self.funding_time_unix}
        if self.slot.delivery_future:
            dates["contract_expiry_unix"] = self.expiry_unix
        return dates

    @property
    def quote_per_usdc(self):
        return (
            self.usd_per_usdc if self.slot.quote_currency == "USD" else self.native_quote_per_usdc
        )

    @property
    def adv_quote(self):
        return self.adv_usd if self.slot.quote_currency == "USD" else self.native_adv_quote

    def _liquidity_snapshot(self) -> PaperLiquiditySnapshotV1:
        return PaperLiquiditySnapshotV1(
            minimum_contracts=self.minimum_order_quantity,
            maximum_contracts=self.maximum_contracts,
            lot_size=self.lot_size,
            tick_size=self.native_contract.tick_size,
            contract_size=self.native_contract.contract_size,
            mark=self.mark,
            book=self.book,
            book_event_unix=self.book_event_unix,
            adv_quote=self.adv_quote,
            policy=self.policy,
            source_hashes=self.source_hashes,
        )

    def assess_quantity_v1(self, *, side: str, quantity: Decimal) -> dict:
        return _quote_liquidity_v1(
            self.slot.quote_currency,
            self._liquidity_snapshot().assess_quantity_v1(side=side, quantity=quantity),
        )

    def assess_opening_liquidity_v1(self, *, side: str) -> dict:
        return _quote_liquidity_v1(
            self.slot.quote_currency,
            self._liquidity_snapshot().assess_opening_liquidity_v1(side=side),
        )


def _quote_liquidity_v1(quote_currency, check):
    for field in ("open_price", "close_price", "adv"):
        check[f"{field}_{quote_currency.lower()}"] = check.pop(f"{field}_quote")
    return check


def build_paper_mark_provenance_v1(
    *,
    mark_price_payload,
    venue_native_id,
    index_from_index_tickers,
    mark_acquired_at_utc,
    index_acquired_at_utc="",
    dated_paper_contract=False,
):
    dated = re.fullmatch(r"([A-Z0-9]+-[A-Z0-9]+)-[0-9]{6}", venue_native_id)
    if not dated_paper_contract or dated is None:
        return build_cmc_mark_provenance_from_okx_mark_price_payload_v1(
            mark_price_payload=mark_price_payload,
            venue_native_id=venue_native_id,
            index_from_index_tickers=index_from_index_tickers,
            index_acquired_at_utc=index_acquired_at_utc,
            mark_acquired_at_utc=mark_acquired_at_utc,
        )
    mark = _one(mark_price_payload, venue_native_id)
    index = _one(index_from_index_tickers, dated.group(1))
    if (
        mark_price_payload.get("code") != "0"
        or index_from_index_tickers.get("code") != "0"
        or mark.get("instType") != "FUTURES"
    ):
        raise ValueError("RANKED_PAPER_DATED_MARK_OR_INDEX_INVALID")
    mark_index = mark.get("idxPx")
    if isinstance(mark_index, bool) or isinstance(index.get("idxPx"), bool):
        raise ValueError("INDEX_PX_BOOLEAN_FORBIDDEN")
    provenance = build_provenance_from_resolved_cmc_mark_and_index_v1(
        venue_native_id=venue_native_id,
        mark_px=float(_decimal(mark["markPx"], positive=True)),
        index_px=float(_decimal(mark_index or index["idxPx"], positive=True)),
        index_source=INDEX_SOURCE_OKX_MARK_IDX_PX if mark_index else INDEX_SOURCE_OKX_INDEX_TICKERS,
    )
    return replace(
        provenance,
        mark_clock_json=price_clock_json_v1(mark_price_payload, mark_acquired_at_utc),
        index_clock_json="null"
        if mark_index
        else price_clock_json_v1(index_from_index_tickers, index_acquired_at_utc),
    )


def paper_fx_source_v1(slot):
    return slot.index_id if slot.quote_currency == "USDC" else f"USDC-{slot.quote_currency}"


def paper_fx_rate_v1(slot, row):
    observed = _decimal(row["idxPx"], positive=True)
    return Decimal(1) if slot.quote_currency == "USDC" else observed


def zkp_public_queries_v1(days, *, slot=ZKP_PAPER_SLOT):
    exact = {"instType": slot.instrument_type, "instId": slot.native_id}
    queries = {
        "instrument": ("/api/v5/public/instruments", exact),
        "tiers": (
            "/api/v5/public/position-tiers",
            {"instType": slot.instrument_type, "tdMode": "cross", "instFamily": slot.family},
        ),
        "adv": (
            "/api/v5/market/candles",
            {"instId": slot.native_id, "bar": "1Dutc", "limit": str(days + 1)},
        ),
        "funding": ("/api/v5/public/funding-rate", {"instId": slot.native_id}),
        "funding-history": (
            "/api/v5/public/funding-rate-history",
            {"instId": slot.native_id, "limit": "20"},
        ),
        "trade-candles": (
            "/api/v5/market/candles",
            {"instId": slot.native_id, "bar": "1m", "limit": "105"},
        ),
        "mark-candles": (
            "/api/v5/market/history-mark-price-candles",
            mark_history_get_query_v1(venue_native_id=slot.native_id),
        ),
        "open-interest": ("/api/v5/public/open-interest", exact),
        "ticker": ("/api/v5/market/ticker", {"instId": slot.native_id}),
        "usdc-index": ("/api/v5/market/index-tickers", {"instId": paper_fx_source_v1(slot)}),
        "index": ("/api/v5/market/index-tickers", {"instId": slot.index_id}),
        "book": ("/api/v5/market/books", {"instId": slot.native_id, "sz": "50"}),
        "mark": ("/api/v5/public/mark-price", exact),
    }
    if slot.delivery_future:
        del queries["funding"], queries["funding-history"]
    return queries


def collect_zkp_paper_market_v1(
    transport,
    *,
    policy,
    capture_id,
    retain=None,
    clock=time,
    slot=ZKP_PAPER_SLOT,
    funding_reader=None,
):
    original_bodies = {}

    def retained(label, result, raw):
        original_bodies[label] = raw
        if retain is not None:
            retain(label, result, raw)

    observations = collect_public_paper_sources_v1(
        transport,
        queries=zkp_public_queries_v1(policy.adv_days, slot=slot),
        capture_id=capture_id,
        retain=retained,
        funding_reader=funding_reader,
        clock=clock,
    )
    return bind_zkp_paper_market_v1(
        observations,
        policy=policy,
        observed_unix=clock(),
        slot=slot,
        original_bodies=original_bodies,
        funding_reader=funding_reader,
    )


def bind_zkp_paper_market_v1(
    observations,
    *,
    policy,
    observed_unix,
    slot=ZKP_PAPER_SLOT,
    original_bodies=None,
    previous_market=None,
    funding_reader=None,
):
    selection = None
    if funding_reader is not None:
        if funding_reader.slot != slot:
            raise ValueError("SLOT2_FUNDING_SLOT_MISMATCH")
        selection = funding_reader.choose(observations, original_bodies, observed_unix)
        if selection:
            observations = dict(observations, funding=selection.selected.receipt)
            original_bodies = dict(original_bodies, funding=selection.selected.body)
    try:
        market = _bind_paper_market(
            observations,
            policy=policy,
            observed_unix=observed_unix,
            slot=slot,
            original_bodies=original_bodies,
            candle_age_limit=60,
            previous_market=previous_market,
        )
    except ValueError as exc:
        if selection is None:
            raise
        raise FundingAdmissionError(str(exc), selection.evidence()) from exc
    return replace(market, funding_selection=selection) if selection else market


def bind_replay_candle_pair_v1(observations, *, policy, observed_unix, slot, original_bodies=None):
    """Allow one previous finalized pair while the replay awaits the next pair."""
    return _bind_paper_market(
        observations,
        policy=policy,
        observed_unix=observed_unix,
        slot=slot,
        original_bodies=original_bodies,
        candle_age_limit=120,
    )


def _finalized_rows(payload):
    return [row for row in payload["data"] if row and row[-1] == "1"]


def _bind_paper_market(
    observations,
    *,
    policy,
    observed_unix,
    slot,
    original_bodies,
    candle_age_limit,
    previous_market=None,
):
    from src.ops.opening_funding_ws_v1 import FundingPush, check_paper, validate_sources

    push = observations.get("funding")
    extra = {}
    if isinstance(push, FundingPush):
        label = observations["mark"].pretrade_decision_id.removesuffix(":mark")
        session = label.rpartition(":")[0]
        if not original_bodies or observations["mark"].pretrade_decision_id != label + ":mark":
            raise ValueError("PAPER_WS_MARK_REQUIRED")
        extra = dict(
            body=original_bodies["funding"], expected=check_paper(push, slot, session), label=label
        )
    payloads, acquired, hashes = validate_sources(
        observations,
        **extra,
        queries=zkp_public_queries_v1(policy.adv_days, slot=slot),
        observed_unix=observed_unix,
    )

    inst = _one(payloads["instrument"], slot.native_id)
    if (
        inst["instType"],
        inst["instFamily"],
        inst["uly"],
        inst["ctType"],
        inst["ctValCcy"],
        inst["settleCcy"],
        inst["state"],
    ) != (
        slot.instrument_type,
        slot.family,
        slot.index_id,
        "linear",
        slot.base_currency,
        slot.settlement_currency,
        "live",
    ):
        raise ValueError("ZKP_PAPER_CONTRACT_SCOPE_INVALID")
    (tier,) = [
        row
        for row in payloads["tiers"]["data"]
        if row["instFamily"] == slot.family and row["tier"] == "1"
    ]
    size = _decimal(inst["ctVal"], positive=True) * _decimal(inst["ctMult"], positive=True)
    lot, minimum, tick = (
        _decimal(inst[key], positive=True) for key in ("lotSz", "minSz", "tickSz")
    )
    if lot != minimum and (
        not isinstance(slot, RankedPaperSlotV1) or minimum < lot or minimum % lot
    ):
        raise ValueError("ZKP_PAPER_ACCOUNTING_LOT_MISMATCH")
    contract = ContractMetadataV1(
        slot.native_id,
        size,
        tick,
        lot,  # The accounting owner uses this field as the native fill quantum.
        slot.quote_currency,
        _decimal(tier["imr"], positive=True),
        _decimal(tier["mmr"], positive=True),
        _decimal(tier["maxLever"], positive=True),
    )
    maximum = min(_decimal(inst["maxMktSz"], positive=True), _decimal(tier["maxSz"], positive=True))

    expiry = None
    if slot.delivery_future:
        expiry = _timestamp(inst, "expTime") / 1000
        if observed_unix >= expiry:
            raise ValueError("RANKED_PAPER_CONTRACT_EXPIRED")
        floor = rate = cap = Decimal(0)
        funding_time = previous_funding = None
    else:
        funding = _one(payloads["funding"], slot.native_id)
        floor, rate, cap = (
            _decimal(funding[key]) for key in ("minFundingRate", "fundingRate", "maxFundingRate")
        )
        funding_time = _timestamp(funding, "fundingTime") / 1000
        previous_funding = _timestamp(funding, "prevFundingTime") / 1000
        if (
            funding["instType"] != slot.instrument_type
            or funding["method"] != "current_period"
            or not floor <= min(rate, Decimal(0)) <= max(rate, Decimal(0)) <= cap
            or not previous_funding < funding_time
            or not previous_funding <= observed_unix < funding_time
            or _timestamp(funding, "nextFundingTime") / 1000 <= funding_time
            or not 0 <= acquired["funding"] - _timestamp(funding) / 1000 <= 180
        ):
            raise ValueError("ZKP_PAPER_FUNDING_CLOCK_OR_BOUNDS_INVALID")

    book = _one(payloads["book"])
    if book.get("instId", slot.native_id) != slot.native_id:
        raise ValueError("ZKP_PAPER_BOOK_IDENTITY_MISMATCH")
    _fresh(book, acquired["book"], observed_unix, _TOP)
    depth = PaperBookV1.from_okx_v1(book, tick=tick, lot=lot)
    for name, native in (
        ("index", slot.index_id),
        ("usdc-index", paper_fx_source_v1(slot)),
        ("ticker", slot.native_id),
        ("open-interest", slot.native_id),
    ):
        row = _one(payloads[name], native)
        _fresh(row, acquired[name], observed_unix, _MARK)
    fx = paper_fx_rate_v1(slot, _one(payloads["usdc-index"], paper_fx_source_v1(slot)))
    mark_payload = payloads["mark"]
    mark = _decimal(_one(mark_payload, slot.native_id)["markPx"], positive=True)
    prices = build_paper_mark_provenance_v1(
        mark_price_payload=mark_payload,
        venue_native_id=slot.native_id,
        index_from_index_tickers=payloads["index"],
        index_acquired_at_utc=observations["index"].acquired_at_utc,
        dated_paper_contract=slot.delivery_future,
        mark_acquired_at_utc=observations["mark"].acquired_at_utc,
    )
    mark_event = prices.require_current_mark_clock_v1(observed_unix=observed_unix)
    interest = _one(payloads["open-interest"])
    ticker = _one(payloads["ticker"])
    oi = _decimal(interest["oi"], positive=True)
    volume = _decimal(ticker["vol24h"], positive=True)
    if oi * size != _decimal(interest["oiCcy"]) or volume * size != _decimal(ticker["volCcy24h"]):
        raise ValueError("ZKP_PAPER_CONTRACT_VOLUME_UNITS_MISMATCH")

    candles = payloads["trade-candles"]
    if finalized_candidate_candle_history_rejection_codes_v1(candles):
        raise ValueError("ZKP_PAPER_FINALIZED_TRADE_C1_REQUIRED")
    _, c1 = extract_finalized_candle_closes_v1(candles)
    mark_candles = payloads["mark-candles"]
    g17_at = observations["mark-candles"].acquired_at_utc
    g17 = extract_full_core_g17_pt1m_mark_ingest_fields_v1(
        mark_candles,
        venue="okx_eea",
        canonical_instrument_id=slot.instrument_id,
        venue_instrument_id=slot.native_id,
        receive_or_capture_timestamp=g17_at,
    )
    has_prior_market = (
        previous_market is not None
        and previous_market.slot == slot
        and previous_market.observed_unix <= observed_unix
        and previous_market.market_event_unix <= mark_event
    )
    # At rollover the new public receipts can still confirm the preceding pair.
    # Compare finalized rows only: the open candles may already have changed.
    if (
        c1 is not None
        and 60 <= mark_event - (c1 + 60) < 120
        and has_prior_market
        and previous_market.g17_c1_open_unix == c1
        and _finalized_rows(candles) == _finalized_rows(previous_market.candles_payload)
        and _finalized_rows(mark_candles) == _finalized_rows(previous_market.g17_payload)
    ):
        candle_age_limit = 120
    if (
        c1 is None
        or c1 % 60
        or not 0 <= mark_event - (c1 + 60) < candle_age_limit
        or c1 + 60 > acquired["trade-candles"]
        or c1 + 60 > acquired["mark-candles"]
        or g17.failure_codes
        or g17.samples[-1].event_time_unix_seconds != c1
    ):
        if (
            standalone_paper_rules_v1(slot)
            and has_prior_market
            and c1 is not None
            and c1 < previous_market.g17_c1_open_unix
            and not g17.failure_codes
            and g17.samples
            and g17.samples[-1].event_time_unix_seconds == c1
        ):
            raise ValueError("SLOT2_PAPER_G17_AND_C1_MINUTE_REGRESSED")
        raise ValueError("ZKP_PAPER_G17_AND_C1_CLOCK_MISMATCH")
    funding_history_times, funding_settlements = (), ()
    if not slot.delivery_future:
        funding_history_times, funding_settlements = _settled_funding(
            payloads["funding-history"],
            mark_candles,
            native_id=slot.native_id,
            previous=previous_funding,
            instrument_type=slot.instrument_type,
            acquired_unix=acquired["funding-history"],
        )
    adv = _adv(payloads["adv"], now=observed_unix, days=policy.adv_days, contract_size=size)
    in_usd = slot.quote_currency == "USD"
    return ZkpPaperMarketV1(
        observed_unix,
        mark_event,
        contract,
        maximum,
        lot,
        candles,
        mark_payload,
        payloads["index"],
        observations["mark"].acquired_at_utc,
        mark_candles,
        g17_at,
        c1,
        canonical_digest_v1([(row.event_time_unix_seconds, row.mark_price) for row in g17.samples]),
        mark,
        depth,
        _timestamp(book) / 1000,
        volume,
        oi,
        rate,
        floor,
        cap,
        funding_time,
        fx if in_usd else None,
        adv if in_usd else None,
        policy,
        hashes,
        previous_funding,
        funding_history_times,
        funding_settlements,
        slot,
        deepcopy(dict(observations)),
        None if original_bodies is None else dict(original_bodies),
        native_quote_per_usdc=None if in_usd else fx,
        native_adv_quote=None if in_usd else adv,
        expiry_unix=expiry,
        venue_minimum=minimum if lot != minimum else None,
    )
