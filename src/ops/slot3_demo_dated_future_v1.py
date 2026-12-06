"""Periodic funding applicability for OKX linear USD-M delivery futures in Slot 3 Demo."""

from datetime import datetime, timezone
import json
import re
from urllib.parse import parse_qs, urlsplit

from src.ops.slot3_demo_ranked_binding_v1 import (
    RankedDemoBoundV1,
    validate_ranked_budget_binding_v1,
)


def delivery_identity_v1(instrument_id, native):
    if not isinstance(native, str):
        return False
    match = re.fullmatch(r"([A-Z0-9]+)-USD_UM-[0-9]{6}", native)
    return bool(
        match
        and instrument_id == f"okx_eea:linear_dated_future:{match[1]}:USD:USD:{native.lower()}"
    )


def ranked_delivery_v1(bound):
    return (
        isinstance(bound, RankedDemoBoundV1)
        and validate_ranked_budget_binding_v1(bound)
        and json.loads(bound.upstream_rank_order_witness)["contract"]["rule_type"] == "normal"
    )


def delivery_expiry_v1(row, native, as_of):
    match = re.fullmatch(r"([A-Z0-9]+)-USD_UM-([0-9]{6})", native)
    if not match or not str(row.get("expTime", "")).isdigit():
        raise ValueError("SLOT3_DEMO_DELIVERY_CONTRACT_REQUIRED")
    base, day = match.groups()
    expiry_ms = int(row["expTime"])
    expiry = datetime.fromtimestamp(expiry_ms / 1000, timezone.utc)
    if (
        row.get("instId") != native
        or row.get("instFamily") != f"{base}-USD_UM"
        or row.get("uly") != f"{base}-USD"
        or row.get("ctValCcy") != base
        or row.get("ctType") != "linear"
        or row.get("instType") != "FUTURES"
        or row.get("ruleType") != "normal"
        or row.get("state") != "live"
        or row.get("ctMult") != "1"
        or row.get("settleCcy") != "USDC"
        or expiry.strftime("%y%m%d") != day
        or expiry <= datetime.fromisoformat(as_of.replace("Z", "+00:00"))
    ):
        raise ValueError("SLOT3_DEMO_DELIVERY_CONTRACT_REQUIRED")
    return expiry_ms


def private_delivery_expiry_v1(source, row):
    native = row["instId"]
    endpoint = urlsplit(source.endpoint)
    if (
        source.transport_class != "OKX_EEA_DEMO_READ_ONLY_GET"
        or source.method != "GET"
        or source.get_performed is not True
        or source.auth_header_sent is not True
        or source.historical_reuse is not False
        or source.http_status != 200
        or source.error_class
        or source.venue_live_contact is not True
        or source.data_safety_source_kind is not None
        or endpoint.path != "/api/v5/account/instruments"
        or parse_qs(endpoint.query) != {"instType": ["FUTURES"], "instId": [native]}
        or source.payload.get("code") != "0"
        or source.payload.get("data") != [row]
    ):
        raise ValueError("SLOT3_DEMO_PRIVATE_DELIVERY_SOURCE_REQUIRED")
    return delivery_expiry_v1(row, native, source.acquired_at_utc)


def delivery_public_mark_ref_v1(bound, opening):
    """Bind public USD market facts to the ranked Demo contract and its private terms."""
    from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
        FreshPretradeGetTransportResultV1,
    )
    from src.ops.peak_trade_public_market_data_runtime_v1.facts_v1 import (
        InstrumentRefV1,
        fact_digest,
    )

    if not validate_ranked_budget_binding_v1(bound, account=opening.account_identity):
        raise ValueError("SLOT3_DEMO_RANKED_BINDING_MISMATCH")
    source = FreshPretradeGetTransportResultV1(**json.loads(opening.sources_json)["instruments"])
    (row,) = source.payload["data"]
    private_delivery_expiry_v1(source, row)
    bound.check_private_row(row)
    return InstrumentRefV1(
        canonical_instrument_id=bound.instrument_id,
        venue_native_id=bound.venue_native_id,
        venue="okx_eea",
        instrument_type="FUTURES",
        settlement_asset=bound.instrument_id.split(":")[4],
        mapping_provenance_digest=fact_digest(
            dict(
                instrument_id=bound.instrument_id,
                venue_native_id=bound.venue_native_id,
                selection_integrity_digest=bound.selection_integrity_digest,
            )
        ),
    )
