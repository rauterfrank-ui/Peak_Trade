"""Indicative two-sided minimum-lot check for the Slot 3 Demo nomination."""

from decimal import Decimal, ROUND_CEILING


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
    mark_row = one("/api/v5/public/mark-price", dict(instId=native, instType=row["instType"]))
    if not mark_row:
        return None
    mark = _positive(mark_row["markPx"])
    base = quantity * _positive(terms["contract_value"])
    limit = min(policy.per_entry_notional_limit, policy.per_slot_reserved_notional_limit)
    if base * mark > limit:
        return None
    # OKX keys this response by the requested instrument; book rows may omit instId.
    books = fetch("/api/v5/market/books", dict(instId=native, sz="20"))
    if len(books) != 1 or books[0].get("instId", native) != native:
        return None
    book = books[0]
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
        quantity=str(quantity), long_usdc=str(long_cost), short_upper_bound_usdc=str(short_cost)
    )
