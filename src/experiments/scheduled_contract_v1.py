"""Public Schedule contracts only. An identifier routes a query, never admits a product."""

from datetime import datetime, timezone
from decimal import Decimal
import re

from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import RankedPaperSlotV1


def slot(native):
    """Use the same canonical slot, family and index as the public N5 reader."""
    match = re.fullmatch(r"([A-Z0-9_]+)-(USD_UM_XPERP-([0-9]{6})|([A-Z0-9]+)-SWAP)", native)
    if not match:
        raise ValueError("SCHEDULE_CONTRACT_NAME")
    base, _, date, quote = match.groups()
    if date:
        datetime.strptime("20" + date, "%Y%m%d")
        quote, family, kind = "USD", "linear_dated_future", "FUTURES"
    else:
        family, kind = "linear_perpetual", "SWAP"
    instrument = f"okx_eea:{family}:{base}:{quote}:{quote}:{native.lower()}"
    return RankedPaperSlotV1("LANE_3", native, instrument, base, quote, kind)


def projection(product, row, start_ns, end_ns):
    """Compare immutable venue terms, excluding volatile price/size limits and timestamps."""
    fields = (
        "instId instType instFamily ruleType uly ctType settleCcy ctValCcy "
        "ctVal ctMult minSz lotSz tickSz listTime expTime state"
    ).split()
    if not all(type(row.get(k)) is str and row[k] for k in fields):
        raise ValueError("SCHEDULE_XPERP_FIELDS")
    if not re.fullmatch(r"[0-9]{13}", row["expTime"]) or not re.fullmatch(
        r"[0-9]{1,13}", row["listTime"]
    ):
        raise ValueError("SCHEDULE_XPERP_TIME")
    expiry = int(row["expTime"])
    listed = int(row["listTime"])
    if not (
        row["instType"] == product.instrument_type == "FUTURES"
        and row["ruleType"] == "xperp"
        and row["state"] == "live"
        and row["ctType"] == "linear"
        and row["instId"] == product.native_id
        and row["instFamily"] == product.family
        and row["uly"] == product.index_id
        and row["ctValCcy"] == product.base_currency
        and row["settleCcy"] == product.settlement_currency
        and datetime.fromtimestamp(expiry // 1000, timezone.utc).strftime("%Y%m%d")
        == "20" + product.native_id[-6:]
        and 0 < listed * 1_000_000 <= start_ns <= end_ns < expiry * 1_000_000
        and all(
            re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", row[k]) and Decimal(row[k]) > 0
            for k in ("ctVal", "ctMult", "minSz", "lotSz", "tickSz")
        )
    ):
        raise ValueError("SCHEDULE_XPERP_CONTRACT")
    return {k: row[k] for k in fields}


def verify(product, pinned, start_ns, end_ns, *, observed=None):
    if product.instrument_type == "SWAP":
        if pinned is not None:
            raise ValueError("SCHEDULE_UNEXPECTED_EXPIRY")
        return
    if not isinstance(pinned, dict) or pinned != projection(
        product, pinned if observed is None else observed, start_ns, end_ns
    ):
        raise ValueError("SCHEDULE_XPERP_CHANGED")


def selection(product, venue, cap, at_ns):
    """Join the actual acquisition with its eligible Cap21 entry, including UTC expiry."""
    terms = projection(product, venue, at_ns, at_ns)
    expiry = datetime.fromisoformat(cap.expiry_time.replace("Z", "+00:00"))
    if not (
        cap.eligibility
        and cap.canonical_instrument_id == product.instrument_id
        and cap.venue_native_inst_id == product.native_id
        and cap.instrument_type == product.instrument_type
        and cap.contract_type == "linear_dated_future"
        and cap.base_currency == cap.contract_value_currency == product.base_currency
        and cap.quote_currency == cap.settlement_currency == product.settlement_currency
        and expiry.tzinfo is not None
        and expiry.timestamp() * 1000 == int(terms["expTime"])
        and all(
            Decimal(value) == Decimal(terms[key])
            for value, key in (
                (cap.contract_value, "ctVal"),
                (cap.tick_size, "tickSz"),
                (cap.minimum_order_size, "minSz"),
                (cap.lot_size, "lotSz"),
            )
        )
    ):
        raise ValueError("SCHEDULE_XPERP_UNIVERSE")
    return terms


def grid(window):
    """The existing forecast target has only a symbol and two closes."""
    return {k: window[k] for k in ("native", "start", "end")}


def check_volume(terms, candles):
    """The OHLCV volume column stays in contracts. Verify its independent base column."""
    if terms is None:
        return
    unit = Decimal(terms["ctVal"]) * Decimal(terms["ctMult"])
    for row in candles:
        if len(row) != 9:
            raise ValueError("SCHEDULE_XPERP_CANDLE")
        contracts, base = Decimal(row[5]), Decimal(row[6])
        if not (
            contracts.is_finite()
            and base.is_finite()
            and contracts >= 0
            and contracts * unit == base
        ):
            raise ValueError("SCHEDULE_XPERP_VOLUME")
