"""Slot 3 Demo originals adapted to the same entry-card measurements as Paper."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlencode

from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    PaperBookV1,
    PaperLiquiditySnapshotV1,
    _decimal,
    _timestamp,
    load_paper_liquidity_policy_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    RankedPaperSlotV1,
    _quote_liquidity_v1,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1
from src.ops.instrument_card_budget_assessment_v1 import assess_instrument_budget_v1
from src.ops.instrument_card_stream_v1 import market_values_v1
from src.ops.peak_trade_public_market_data_runtime_v1.constants_v1 import (
    PUBLIC_V1_BEST_BID_ASK_MAX_AGE_SECONDS,
    PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS,
)


def card_policy_v1():
    return load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[2])


def adv_query_v1(native, policy):
    return "/api/v5/market/candles", dict(
        instId=native, bar="1Dutc", limit=str(policy.adv_days + 1)
    )


def _demo_quote_adv(payload, *, now, days):
    """Average OKX volCcyQuote over the required final UTC days (USD)."""
    day_ms = 86_400_000
    midnight = int(now * 1000) // day_ms * day_ms
    required = set(range(midnight - days * day_ms, midnight, day_ms))
    volumes = {}
    for row in payload["data"]:
        if len(row) != 9 or row[8] not in {"0", "1"}:
            raise ValueError("ZKP_PAPER_ADV_CANDLE_INVALID")
        timestamp = _timestamp({"ts": row[0]})
        if row[8] != "1" or timestamp not in required:
            continue
        contracts, base, quote = map(_decimal, row[5:8])
        # OKX can report a zero base volume for a small positive turnover.
        if (
            timestamp in volumes
            or min(contracts, base, quote) < 0
            or (contracts == 0) != (quote == 0)
            or (contracts == 0 and base != 0)
        ):
            raise ValueError("ZKP_PAPER_ADV_SOURCE_UNITS_OR_IDENTITY_INVALID")
        volumes[timestamp] = quote
    if volumes.keys() != required:
        raise ValueError("ZKP_PAPER_ADV_FINALIZED_DAYS_MISSING")
    return _decimal(sum(volumes.values()) / days, positive=True)


def tier_query_v1(native):
    return "/api/v5/public/position-tiers", dict(
        instType="FUTURES", tdMode="cross", instFamily=native.rsplit("-", 1)[0]
    )


def funding_history_query_v1(native):
    return "/api/v5/public/funding-rate-history", dict(instId=native, limit="20")


# The Demo cursor also retains its original receipt names for recovery.
SOURCE_ALIASES = {
    "instrument": "contract",
    "trade-candles": "candles",
    "mark-candles": "g17",
    "open-interest": "interest",
    "usdc-index": "fx",
}


def card_book_query_v1(native):
    return "/api/v5/market/books", dict(instId=native, sz="50")


@dataclass(frozen=True)
class DemoCardMarketV1(PaperLiquiditySnapshotV1):
    slot: RankedPaperSlotV1
    native_contract: ContractMetadataV1
    observed_unix: float
    market_event_unix: float
    quote_per_usdc: Decimal
    volume_contracts: Decimal
    oi_contracts: Decimal
    funding_rate: Decimal
    funding_time_unix: float | None
    index_payload: dict
    candles_payload: dict
    g17_payload: dict

    @property
    def minimum_order_quantity(self):
        return self.minimum_contracts

    def assess_quantity_v1(self, *, side, quantity):
        return _quote_liquidity_v1("USD", super().assess_quantity_v1(side=side, quantity=quantity))


def original_v1(source):
    raw = bytes.fromhex(source["original_hex"])
    if sha256(raw).hexdigest() != source["sha256"]:
        raise ValueError("BTC_CARD_HASH_MISMATCH")
    payload = json.loads(raw)
    if payload.get("code") != "0" or not isinstance(payload.get("data"), list):
        raise ValueError("BTC_CARD_DEMO_SOURCE_MISMATCH")
    return payload


def checked_funding_frame(body, now):
    from src.ops.independent_funding_ws_v1 import DemoPush, verify_demo

    source = body["sources"]["funding"]
    raw = bytes.fromhex(source["original_hex"])
    push = DemoPush(payload=json.loads(raw), **source["demo_ws"])
    identity = dict(
        lane="LANE_3",
        surface="TESTNET",
        authority="NONE",
        kind="FUTURES",
        session=body["session_id"],
        native=body["venue_native_id"],
        canonical=body["instrument_id"],
        registration=body["registration_digest"],
    )
    if (source["endpoint"], source["sha256"], source["received"]) != (
        push.endpoint,
        push.body_sha256,
        push.acquired_at_utc,
    ):
        raise ValueError("BTC_CARD_DEMO_FUNDING_RECEIPT")
    verify_demo(push, raw, identity, body["cycle_id"], now)
    return push.payload


def card_measurements_v1(body, bound):
    sources = body["sources"]
    payloads = {
        label: checked_funding_frame(body, body["observed_unix"])
        if label == "funding" and "demo_ws" in source
        else original_v1(source)
        for label, source in sources.items()
        if label not in SOURCE_ALIASES
    }

    def row(label):
        (record,) = payloads[label]["data"]
        return record

    native = bound.venue_native_id
    policy = card_policy_v1()
    terms = row("contract")
    tick, lot, minimum, maximum, ct_val, multiplier = (
        _decimal(terms[k], positive=True)
        for k in ("tickSz", "lotSz", "minSz", "maxMktSz", "ctVal", "ctMult")
    )
    size = ct_val * multiplier
    if (
        terms["instId"] != native
        or terms["uly"] != native.split("-")[0] + "-USD"
        or minimum % lot
        or maximum < minimum
    ):
        raise ValueError("BTC_CARD_CONTRACT_MISMATCH")
    book = PaperBookV1.from_okx_v1(row("book"), tick=tick, lot=lot)
    if "adv" not in sources:
        raise ValueError("SLOT3_CARD_ADV_REQUIRED")
    path, query = adv_query_v1(native, policy)
    if sources["adv"]["endpoint"] != path + "?" + urlencode(query):
        raise ValueError("SLOT3_CARD_ADV_ENDPOINT_MISMATCH")
    for label, (path, query) in (
        ("tiers", tier_query_v1(native)),
        ("book", card_book_query_v1(native)),
    ):
        if sources[label]["endpoint"] != path + "?" + urlencode(query):
            raise ValueError("SLOT3_CARD_MARKET_ENDPOINT_MISMATCH:" + label)
    family = native.rsplit("-", 1)[0]
    (tier,) = (
        r for r in payloads["tiers"]["data"] if r["instFamily"] == family and r["tier"] == "1"
    )
    maximum = min(maximum, _decimal(tier["maxSz"], positive=True))
    if maximum < minimum:
        raise ValueError("BTC_CARD_MINIMUM_INVALID")
    now = body["observed_unix"]
    adv = _demo_quote_adv(payloads["adv"], now=now, days=policy.adv_days)
    if "delivery_contract" in sources:
        rate, funding_time = Decimal(0), None
        deadline = int(terms["expTime"]) / 1000
    else:
        path, query = funding_history_query_v1(native)
        if sources["funding-history"]["endpoint"] != path + "?" + urlencode(query):
            raise ValueError("SLOT3_CARD_FUNDING_HISTORY_ENDPOINT_MISMATCH")
        from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
            _settled_funding,
        )

        # History is an observed source. It grants no forecast or execution authority.
        _settled_funding(
            payloads["funding-history"],
            payloads["g17"],
            native_id=native,
            previous=now,
            acquired_unix=datetime.fromisoformat(
                sources["funding-history"]["received"].replace("Z", "+00:00")
            ).timestamp(),
        )
        funding = row("funding")
        rate = _decimal(funding["fundingRate"])
        funding_time = deadline = int(funding["fundingTime"]) / 1000
    for label in ("mark", "index", "book", "fx", "ticker", "interest"):
        ttl = (
            PUBLIC_V1_BEST_BID_ASK_MAX_AGE_SECONDS
            if label == "book"
            else PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS
        )
        received = datetime.fromisoformat(
            sources[label]["received"].replace("Z", "+00:00")
        ).timestamp()
        deadline = min(deadline, int(row(label)["ts"]) / 1000 + ttl, received + ttl)
    contract = ContractMetadataV1(
        native,
        size,
        tick,
        lot,
        "USD",
        _decimal(tier["imr"], positive=True),
        _decimal(tier["mmr"], positive=True),
        _decimal(tier["maxLever"], positive=True),
    )
    market = DemoCardMarketV1(
        minimum_contracts=minimum,
        maximum_contracts=maximum,
        lot_size=lot,
        tick_size=tick,
        contract_size=size,
        mark=_decimal(row("mark")["markPx"], positive=True),
        book=book,
        book_event_unix=int(row("book")["ts"]) / 1000,
        adv_quote=adv,
        policy=policy,
        source_hashes={k: s["sha256"] for k, s in sources.items()},
        slot=RankedPaperSlotV1(
            body["lane_id"], native, bound.instrument_id, terms["ctValCcy"], "USD", "FUTURES"
        ),
        native_contract=contract,
        observed_unix=now,
        market_event_unix=int(row("mark")["ts"]) / 1000,
        quote_per_usdc=_decimal(row("fx")["idxPx"], positive=True),
        volume_contracts=_decimal(row("ticker")["vol24h"]),
        oi_contracts=_decimal(row("interest")["oi"]),
        funding_rate=rate,
        funding_time_unix=funding_time,
        index_payload=payloads["index"],
        candles_payload=payloads["candles"],
        g17_payload=payloads["g17"],
    )
    values = market_values_v1(market)
    values["contract"].update(
        minimum_contracts=str(minimum),
        maximum_contracts=str(maximum),
        settlement_currency=terms["settleCcy"],
        contract_value_currency=terms["ctValCcy"],
        expiry_unix=int(terms["expTime"]) / 1000 if terms.get("expTime") else None,
    )
    available = body["budget"]["available_usdc"]
    projection = dict(
        market=values,
        valid_until_unix=deadline,
        liquidity={s: market.assess_opening_liquidity_v1(side=s) for s in ("BUY", "SELL")},
        budget_assessment={
            s: assess_instrument_budget_v1(market=market, available_usdc=available, side=s)
            for s in ("BUY", "SELL")
        },
    )
    return market, projection
