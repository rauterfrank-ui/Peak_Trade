"""Nominate an unoccupied contract for the Slot 3 Demo preparation. No order authority."""

from src.ops import btc_demo_lane3_v2 as demo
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
