"""Nominate an unoccupied contract for the Slot 3 Demo preparation. No order authority."""

from decimal import Decimal
from src.ops import btc_demo_lane3_v2 as demo
from src.ops.governed_productive_instrument_metadata_authority_producer_v1.current_productive_okx_instruments_row_producer_v1 import (
    produce_current_productive_instrument_quantity_constraints_from_okx_row_v1,
)
from src.ops.peak_trade_ranking_feature_production_v1.models_v1 import (
    RankingFeatureProductionSnapshotV1,
)
from src.ops.peak_trade_ranking_feature_production_v1.producer_v1 import (
    validate_ranking_feature_production_snapshot_v1,
)
from src.ops.productive_futures_ranking_producer_v1.ranking_v1 import (
    classify_and_rank_candidates_v1,
)


def select_slot3_demo_candidate_v1(*, ranking, universe, features, occupied, reads, account):
    features = RankingFeatureProductionSnapshotV1.from_dict(features)
    validate_ranking_feature_production_snapshot_v1(features)
    if (
        ranking.universe_snapshot_id,
        ranking.universe_source_digest,
        ranking.universe_payload_digest,
    ) != (
        universe.snapshot_id,
        universe.source_digest,
        universe.payload_digest,
    ) or ranking.authority["feature_production_digest"] != features.production_digest:
        raise ValueError("SLOT3_DEMO_RANKING_SOURCES_CHANGED")
    full = classify_and_rank_candidates_v1(
        universe.to_dict(), feature_production_snapshot=features, top_n=len(universe.instruments)
    )
    if (
        full.ranked[: len(ranking.ranked_candidates)] != ranking.ranked_candidates
        or len(full.ranked) != ranking.eligible_candidate_count
    ):
        raise ValueError("SLOT3_DEMO_FULL_RANKING_MISMATCH")
    observations = demo.BtcDemoObservationsV1(reads)
    config, _ = demo._account(observations, account)
    if config.get("posMode") != "net_mode" or "trade" not in config.get("perm", "").split(","):
        raise ValueError("SLOT3_DEMO_NET_TRADING_ACCOUNT_REQUIRED")

    available = {}
    for kind in ("FUTURES", "SWAP"):
        response, _ = observations.read("/api/v5/account/instruments", instType=kind)
        for row in response["data"]:
            key = kind, row["instId"]
            if row["instType"] != kind or key in available:
                raise ValueError("SLOT3_DEMO_ACCOUNT_CATALOG_AMBIGUOUS")
            available[key] = row
    instruments = {i.canonical_instrument_id: i for i in universe.instruments if i.eligibility}
    for candidate in full.ranked:
        if candidate.canonical_instrument_id in occupied:
            continue
        instrument = instruments[candidate.canonical_instrument_id]
        row = available.get((instrument.instrument_type, candidate.venue_native_id))
        if (
            row
            and row.get("state") == "live"
            and row.get("settleCcy") == instrument.settlement_currency
        ):
            return candidate
    raise ValueError("SLOT3_DEMO_NO_ACCOUNT_INSTRUMENT_IN_FULL_RANKING")


def read_slot3_demo_contract_v1(*, candidate, universe, reads, account):
    """Bind the ranked instrument to the account row used for native contract sizing."""
    matches = [
        item
        for item in universe.instruments
        if item.eligibility
        and item.canonical_instrument_id == candidate.canonical_instrument_id
        and item.venue_native_inst_id == candidate.venue_native_id
    ]
    if len(matches) != 1 or matches[0].instrument_type not in {"FUTURES", "SWAP"}:
        raise ValueError("SLOT3_DEMO_RANKED_INSTRUMENT_MISMATCH")
    instrument = matches[0]
    observations = demo.BtcDemoObservationsV1(reads)
    config, _ = demo._account(observations, account)
    if config.get("posMode") != "net_mode" or "trade" not in config.get("perm", "").split(","):
        raise ValueError("SLOT3_DEMO_NET_TRADING_ACCOUNT_REQUIRED")
    payload, observed = observations.read(
        "/api/v5/account/instruments",
        instType=instrument.instrument_type,
        instId=candidate.venue_native_id,
    )
    row = demo._only(payload)
    if (
        row.get("instId") != candidate.venue_native_id
        or row.get("instType") != instrument.instrument_type
        or row.get("state") != "live"
        or row.get("ctType") not in {"linear", "inverse"}
        or instrument.contract_type.partition("_")[0] != row["ctType"]
        or row.get("ctValCcy") != instrument.contract_value_currency
        or row.get("settleCcy") != instrument.settlement_currency
    ):
        raise ValueError("SLOT3_DEMO_CONTRACT_IDENTITY_CHANGED")
    result = produce_current_productive_instrument_quantity_constraints_from_okx_row_v1(
        venue_native_id=candidate.venue_native_id,
        bound_instrument_id=candidate.canonical_instrument_id,
        instruments_payload=payload,
        observed_at_as_of=observed.isoformat(),
    )
    if not result.produced or result.constraints is None:
        raise ValueError("SLOT3_DEMO_CONTRACT_METADATA_UNPROVEN:" + ",".join(result.reason_codes))
    c = result.constraints
    if (c.contract_multiplier, c.lot_size, c.minimum_quantity, c.tick_size) != (
        Decimal(instrument.contract_value),
        Decimal(instrument.lot_size),
        Decimal(instrument.minimum_order_size),
        Decimal(instrument.tick_size),
    ):
        raise ValueError("SLOT3_DEMO_CONTRACT_TERMS_CHANGED")
    return dict(
        canonical_id=c.instrument_id,
        native_id=candidate.venue_native_id,
        instrument_type=instrument.instrument_type,
        contract_kind=c.contract_kind,
        contract_value=str(c.contract_multiplier),
        contract_value_currency=row["ctValCcy"],
        settlement_currency=row["settleCcy"],
        lot_size=str(c.lot_size),
        minimum_contracts=str(c.minimum_quantity),
        tick_size=str(c.tick_size),
        metadata_version=result.instrument_metadata_version,
        observed_at=observed.isoformat(),
    )
