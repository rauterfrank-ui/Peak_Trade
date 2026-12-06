"""Nominate an unoccupied contract for the Slot 3 Demo preparation. No order authority."""

from dataclasses import dataclass
from src.ops.slot3_demo_minimum_lot_v1 import inspect_minimum_lot_v1
from datetime import datetime

from src.ops.governed_productive_instrument_metadata_authority_producer_v1.current_productive_okx_instruments_row_producer_v1 import (
    produce_current_productive_instrument_quantity_constraints_from_okx_row_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest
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


from src.ops.productive_futures_ranking_producer_v1.models_v1 import RankedCandidateV1


@dataclass(frozen=True)
class Slot3DemoNominationV1:
    candidate: RankedCandidateV1
    contract: dict
    minimum_lot: dict
    account_identity: str
    ranking_digest: str
    manual_native_id: str | None = None


def _demo_terms(instrument, row, observed, config):
    """Match the listed product; source all executable quantity terms from the Demo row."""
    if (
        config.get("settleCcy") != "USDC"
        or not isinstance(config.get("settleCcyList"), list)
        or "USDC" not in config["settleCcyList"]
        or row.get("settleCcy") != "USDC"
        or row.get("state") != "live"
        or row.get("ctType") != "linear"
        or row.get("ctMult") != "1"
        or instrument.venue_native_inst_id != row.get("instId")
        or instrument.instrument_type != row.get("instType")
        or instrument.contract_type.partition("_")[0] != "linear"
        or instrument.base_currency != row.get("ctValCcy")
        or instrument.quote_currency != "USD"
        or row.get("uly") != f"{instrument.base_currency}-USD"
    ):
        return None
    if row["instType"] == "FUTURES":
        family = f"{instrument.base_currency}-USD_UM"
        if row.get("ruleType") == "xperp":
            family += "_XPERP"
        if not instrument.expiry_time or row.get("instFamily") != family:
            return None
        expiry = datetime.fromisoformat(instrument.expiry_time.replace("Z", "+00:00"))
        if (
            row["instId"] != f"{family}-{expiry:%y%m%d}"
            or row.get("expTime") != str(int(expiry.timestamp()) * 1000)
            or expiry <= observed
            or row.get("ruleType") not in {"normal", "xperp"}
        ):
            return None
    result = produce_current_productive_instrument_quantity_constraints_from_okx_row_v1(
        venue_native_id=row["instId"],
        bound_instrument_id=instrument.canonical_instrument_id,
        instruments_payload={"data": [row]},
        observed_at_as_of=observed.isoformat(),
    )
    if not result.produced:
        return None
    constraints = result.constraints
    return dict(
        native_id=row["instId"],
        canonical_id=instrument.canonical_instrument_id,
        settlement_currency=row["settleCcy"],
        contract_value_currency=row["ctValCcy"],
        contract_value=str(constraints.contract_multiplier),
        lot_size=str(constraints.lot_size),
        minimum_contracts=str(constraints.minimum_quantity),
        tick_size=str(constraints.tick_size),
        rule_type=row.get("ruleType"),
        expiry=row.get("expTime"),
        account_row_digest=digest(row),
        metadata_version=result.instrument_metadata_version,
        observed_at=observed.isoformat(),
    )


def nominate_slot3_demo_contract_v1(
    *,
    ranking,
    universe,
    features,
    occupied,
    reads,
    account,
    market_get,
    policy,
    manual_native_id=None,
):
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
        response, observed = observations.read("/api/v5/account/instruments", instType=kind)
        for row in response["data"]:
            key = kind, row["instId"]
            if row["instType"] != kind or key in available:
                raise ValueError("SLOT3_DEMO_ACCOUNT_CATALOG_AMBIGUOUS")
            available[key] = row, observed
    instruments = {i.canonical_instrument_id: i for i in universe.instruments if i.eligibility}
    for candidate in full.ranked:
        if manual_native_id is not None and candidate.venue_native_id != manual_native_id:
            continue
        if candidate.canonical_instrument_id in occupied:
            continue
        instrument = instruments[candidate.canonical_instrument_id]
        item = available.get((instrument.instrument_type, candidate.venue_native_id))
        if item:
            terms = _demo_terms(instrument, *item, config)
            if terms is not None:
                minimum = inspect_minimum_lot_v1(
                    terms=terms, row=item[0], get=market_get, policy=policy
                )
                if minimum is not None:
                    return Slot3DemoNominationV1(
                        candidate,
                        terms,
                        minimum,
                        account,
                        ranking.integrity_digest,
                        manual_native_id,
                    )
    if manual_native_id is not None:
        raise ValueError("SLOT3_DEMO_REQUESTED_CONTRACT_NOT_ELIGIBLE")
    raise ValueError("SLOT3_DEMO_NO_ACCOUNT_INSTRUMENT_IN_FULL_RANKING")
