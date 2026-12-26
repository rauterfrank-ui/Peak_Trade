"""Indicative two-sided minimum-lot check for the Slot 3 Demo nomination."""

from decimal import Decimal, InvalidOperation, ROUND_CEILING
from time import time


def _positive(value):
    number = Decimal(value)
    if not number.is_finite() or number <= 0:
        raise ValueError("SLOT3_DEMO_INVALID_MARKET_VALUE")
    return number


def _price_for_lot(levels, quantity):
    remaining = quantity
    total = Decimal(0)
    for level in levels:
        price, size = map(_positive, level[:2])
        take = min(remaining, size)
        total += take * price
        remaining -= take
        if not remaining:
            return total / quantity
    return None


def _active_history(candles, now):
    from src.ops.full_core_live_path_composition_root_v1.current_productive_candidate_input_gate_v1 import (
        REQUIRED_CANDIDATE_FINALIZED_CLOSES,
        finalized_candidate_candle_history_rejection_codes_v1,
    )

    if finalized_candidate_candle_history_rejection_codes_v1({"data": candles}):
        return None
    if any(not isinstance(r, list) or len(r) != 9 or r[-1] not in ("0", "1") for r in candles):
        return None
    final = sorted((r for r in candles if r[-1] == "1"), key=lambda r: int(r[0]))
    window = final[-REQUIRED_CANDIDATE_FINALIZED_CLOSES:]
    if any(not isinstance(r[0], str) or not r[0].isascii() or not r[0].isdecimal() for r in final):
        return None
    if int(window[-1][0]) != (int(now // 60) - 1) * 60000:
        return None
    # Reject dormant series without imposing a momentum threshold or an entry side.
    traded = 0
    closes = set()
    for candle in window:
        contracts, base, quote = (Decimal(v) for v in candle[5:8])
        if (
            not all(v.is_finite() and v >= 0 for v in (contracts, base, quote))
            or (contracts == 0) != (quote == 0)
            or (not contracts and base)
        ):
            return None
        if contracts:
            traded += 1
        closes.add(_positive(candle[4]))
    if not traded or len(closes) == 1:
        return None
    return dict(
        final_minutes=len(window),
        traded_minutes=traded,
        distinct_closes=len(closes),
        last_closed_open_ms=int(window[-1][0]),
    )


def _quality(terms, row, mark_row, book, candles, adv, mark_received, book_received, now):
    from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
        PaperBookV1,
        PaperLiquiditySnapshotV1,
        _fresh,
    )
    from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
        classify_live_best_bid_ask_freshness_v1,
        classify_live_mark_price_freshness_v1,
    )
    from src.ops.slot3_demo_card_market_v1 import _demo_quote_adv, card_policy_v1
    from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest

    activity = _active_history(candles, now)
    if not activity:
        return None
    _fresh(mark_row, mark_received, now, classify_live_mark_price_freshness_v1)
    _fresh(book, book_received, now, classify_live_best_bid_ask_freshness_v1)
    tick = _positive(terms["tick_size"])
    lot = _positive(terms["lot_size"])
    policy = card_policy_v1()
    snapshot = PaperLiquiditySnapshotV1(
        minimum_contracts=_positive(terms["minimum_contracts"]),
        maximum_contracts=_positive(row["maxMktSz"]),
        lot_size=lot,
        tick_size=tick,
        contract_size=_positive(terms["contract_value"]),
        mark=_positive(mark_row["markPx"]),
        book=PaperBookV1.from_okx_v1(book, tick=tick, lot=lot),
        book_event_unix=int(book["ts"]) / 1000,
        adv_quote=_demo_quote_adv({"data": adv}, now=now, days=policy.adv_days),
        policy=policy,
        source_hashes={"book": digest(book), "adv": digest(adv)},
    )
    sides = {s: snapshot.assess_opening_liquidity_v1(side=s) for s in ("BUY", "SELL")}
    if not all(check["risk_admitted"] for check in sides.values()):
        return None
    return dict(
        **activity,
        native=terms["native_id"],
        spread_bps=sides["BUY"]["spread_bps"],
        spread_limit_bps=sides["BUY"]["spread_limit_bps"],
        observed_unix=now,
        input_digest=digest([book, mark_row, candles, adv]),
        authority="NONE",
    )


def inspect_minimum_lot_v1(*, terms, row, get, policy):
    """Use current account maxima and executable book depth on the Demo contract."""
    native = terms["native_id"]

    def fetch(path, query, private=False):
        result = get(path, query, private)
        if result.get("code") != "0":
            raise ValueError("SLOT3_DEMO_MINIMUM_LOT_SOURCE_FAILED")
        return result["data"]

    def one(path, query, private=False):
        rows = fetch(path, query, private)
        if len(rows) != 1 or rows[0].get("instId") != native:
            return None
        return rows[0]

    lot = _positive(terms["lot_size"])
    quantity = (_positive(terms["minimum_contracts"]) / lot).to_integral_value(
        rounding=ROUND_CEILING
    ) * lot
    size = one("/api/v5/account/max-size", dict(instId=native, tdMode="cross"), True)
    if (
        not size
        or min(Decimal(size[k]) for k in ("maxBuy", "maxSell")) < quantity
        or Decimal(row["maxMktSz"]) < quantity
    ):
        return None
    from src.ops.slot3_demo_card_market_v1 import adv_query_v1, card_book_query_v1, card_policy_v1

    adv = fetch(*adv_query_v1(native, card_policy_v1()))
    candles = fetch("/api/v5/market/candles", dict(instId=native, bar="1m", limit="105"))
    mark_row = one("/api/v5/public/mark-price", dict(instId=native, instType=row["instType"]))
    mark_received = time()
    if not mark_row:
        return None
    mark = _positive(mark_row["markPx"])
    base = quantity * _positive(terms["contract_value"])
    limit = min(policy.per_entry_notional_limit, policy.per_slot_reserved_notional_limit)
    if base * mark > limit:
        return None
    # OKX keys this response by the requested instrument; book rows may omit instId.
    books = fetch(*card_book_query_v1(native))
    book_received = time()
    if len(books) != 1 or books[0].get("instId", native) != native:
        return None
    book = books[0]
    try:
        quality = _quality(
            terms, row, mark_row, book, candles, adv, mark_received, book_received, time()
        )
    except (ValueError, KeyError, TypeError, IndexError, InvalidOperation, OverflowError):
        return None
    if quality is None:
        return None
    bid, ask = (_price_for_lot(book[k], quantity) for k in ("bids", "asks"))
    if bid is None or ask is None or bid > ask:
        return None
    fees = fetch(
        "/api/v5/account/trade-fee",
        dict(instType=row["instType"], instFamily=row["instFamily"]),
        True,
    )
    rates = [
        Decimal(g["taker"]) for f in fees for g in f["feeGroup"] if g["groupId"] == row["groupId"]
    ]
    if len(rates) != 1 or not rates[0].is_finite():
        raise ValueError("SLOT3_DEMO_FEE_GROUP_REQUIRED")
    fee = max(0, -rates[0])
    long_rate = short_rate = Decimal(0)
    if row["instType"] != "FUTURES" or terms["rule_type"] != "normal":
        fund = get("/api/v5/public/funding-rate", dict(instId=native), False)
        data = fund.get("data") or []
        if fund.get("code") != "0" or len(data) != 1 or data[0].get("instId") != native:
            return None
        long_rate, short_rate = (
            Decimal(data[0]["maxFundingRate"]),
            -Decimal(data[0]["minFundingRate"]),
        )
        if min(long_rate, short_rate) < 0:
            return None
    # Cover any short stop within the policy loss limit, before a concrete decision exists.
    short_basis = max(mark + policy.per_slot_test_loss_limit / base, ask)
    long_cost = base * (mark + ask * fee + max(mark, bid) * (fee + long_rate) + max(0, mark - bid))
    short_cost = base * (mark + bid * fee + short_basis * (fee + short_rate) + max(0, ask - mark))
    if max(long_cost, short_cost) > limit:
        return None
    return dict(
        selection_quality=quality,
        quantity=str(quantity),
        long_usdc=str(long_cost),
        short_upper_bound_usdc=str(short_cost),
    )
