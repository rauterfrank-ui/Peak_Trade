"""Read-only Slot 3 Testnet nomination. Does not publish a selection or open a session."""

import argparse
import json
from pathlib import Path
from urllib.parse import urlencode

from src.ops.full_core_live_path_composition_root_v1.productive_read_only_get_transport_v1 import (
    FullCoreProductiveReadOnlyGetTransportV1,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    GET_CACHE_POLICY_DYNAMIC_REFRESH_REQUIRED,
)
from src.ops.portfolio_capital_reservation_budget_v1.test_phase_limits_v1 import (
    load_slot_entry_budget_v1,
)

from scripts.ops.run_btc_demo_bounded_host_v1 import macos_demo_signer_v1, prepare_btc_demo_host_v1
from src.ops.btc_demo_bounded_host_v1 import validate_btc_demo_host_config_v1
from src.ops.btc_demo_entry_submit_v1 import btc_demo_entry_reader_v1
from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.persistence_v1 import (
    load_completed_selection_publication_v1,
    load_pending_selection_publication_v1,
    topology_integrity_digest_v1,
)
from src.ops.governed_futures_universe_producer_v1.persistence_v1 import (
    load_and_validate_universe_snapshot_v1,
)
from src.ops.productive_futures_ranking_producer_v1.persistence_v1 import (
    load_and_validate_ranking_snapshot_v1,
)
from src.ops.slot3_testnet_candidate_v1 import nominate_slot3_demo_contract_v1
from src.ops.btc_demo_runtime_v1 import configured_demo_bound_v1
from src.ops.slot3_demo_ranked_binding_v1 import nomination_pin_v1
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest


def prepare_selected_slot3_demo_v1(*, config, candidate, revision, ranking_digest, topology_digest):
    """Compare the nomination with the exact identity accepted by the Demo host."""
    if config["repository_sha"] != revision:
        raise ValueError("SLOT3_DEMO_NOMINATION_REVISION_MISMATCH")
    bound = configured_demo_bound_v1(config)
    identity = (candidate.canonical_instrument_id, candidate.venue_native_id)
    if identity != (bound.instrument_id, bound.venue_native_id):
        return dict(
            status="SELECTED_CONTRACT_UNSUPPORTED_BY_PREPARED_HOST",
            selected_native_id=candidate.venue_native_id,
            configured_native_id=bound.venue_native_id,
        )
    pin = config["fixed_pin"]
    if "receipt" in pin and (
        pin["receipt"]["ranking_digest"] != ranking_digest
        or pin["receipt"]["topology_digest"] != topology_digest
        or pin["receipt"]["candidate"] != candidate.to_dict()
    ):
        raise ValueError("SLOT3_DEMO_PREPARATION_BINDING_CHANGED")
    host = prepare_btc_demo_host_v1(config)
    if (host["lane_id"], host["native_id"], host["repository_sha"], host["config_digest"]) != (
        "LANE_3",
        candidate.venue_native_id,
        revision,
        digest(config),
    ):
        raise ValueError("SLOT3_DEMO_PREPARATION_BINDING_CHANGED")
    binding = dict(
        lane="LANE_3",
        environment="TESTNET",
        candidate=candidate.to_dict(),
        ranking_digest=ranking_digest,
        topology_digest=topology_digest,
        repository_sha=revision,
        config_digest=host["config_digest"],
    )
    return dict(
        status=host["status"],
        host=host,
        nomination_binding=binding,
        nomination_binding_digest=digest(binding),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("topology", "ranking", "universe", "features", "demo-config"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument(
        "--prepare",
        action="store_true",
        help="Check the nomination against the original Slot 3 Demo host preparation.",
    )
    parser.add_argument(
        "--manual-native-id",
        help="Select this eligible OKX Demo contract for this Slot 3 session only.",
    )
    args = parser.parse_args()
    rank = load_and_validate_ranking_snapshot_v1(
        args.ranking, expected_repository_sha=args.revision
    )
    universe = load_and_validate_universe_snapshot_v1(
        args.universe, expected_repository_sha=args.revision
    )
    receipt = load_completed_selection_publication_v1(args.topology)
    if not (receipt and rank.ok and universe.ok) or load_pending_selection_publication_v1(
        args.topology
    ):
        raise ValueError("SLOT3_DEMO_PUBLISHED_SOURCES_REQUIRED")
    topology = receipt["topology"]
    if (
        topology_integrity_digest_v1(topology) != receipt["topology_digest"]
        or topology["ranking_integrity_digest"] != rank.snapshot.integrity_digest
        or topology["universe_snapshot_id"] != universe.snapshot.snapshot_id
    ):
        raise ValueError("SLOT3_DEMO_TOPOLOGY_MISMATCH")
    occupied = {
        s["canonical_instrument_id"]
        for s in topology["slots"]
        if s["lane_id"] != "LANE_3" and s["occupancy"] == "OCCUPIED"
    }
    from src.ops.independent_slot_occupancy_v1 import active_contracts

    busy = set(active_contracts().values())
    occupied.update(
        item.canonical_instrument_id
        for item in universe.snapshot.instruments
        if item.venue_native_inst_id.upper() in busy
    )
    config = validate_btc_demo_host_config_v1(json.loads(args.demo_config.read_bytes()))
    with macos_demo_signer_v1(config) as handle:
        reader = btc_demo_entry_reader_v1(signing_handle=handle)
        transport = FullCoreProductiveReadOnlyGetTransportV1(
            handle=handle, execution_environment="TESTNET", max_request_count=400
        )

        def market_get(path, query, private):
            result = transport.get(
                endpoint=path + "?" + urlencode(query),
                auth_required=private,
                pretrade_decision_id="slot3-demo-nomination",
                get_cache_policy=GET_CACHE_POLICY_DYNAMIC_REFRESH_REQUIRED,
            )
            return result.payload or {}

        nomination = nominate_slot3_demo_contract_v1(
            manual_native_id=args.manual_native_id,
            ranking=rank.snapshot,
            universe=universe.snapshot,
            features=json.loads(args.features.read_bytes()),
            occupied=occupied,
            reads=reader,
            market_get=market_get,
            policy=load_slot_entry_budget_v1(Path(config["entry_budget_policy_path"])),
            account=config["account_identity"],
        )
    selected = nomination.candidate
    if receipt != load_completed_selection_publication_v1(
        args.topology
    ) or load_pending_selection_publication_v1(args.topology):
        raise ValueError("SLOT3_DEMO_TOPOLOGY_CHANGED")
    result = dict(
        lane="LANE_3",
        environment="TESTNET",
        candidate=selected.to_dict(),
        demo_contract=nomination.contract,
        minimum_lot=nomination.minimum_lot,
        demo_contract_digest=digest(nomination.contract),
        ranking_digest=rank.snapshot.integrity_digest,
        ranking_event_time=rank.snapshot.event_time,
        topology_digest=receipt["topology_digest"],
        authority="NONE",
    )
    if nomination.manual_native_id is not None:
        result["manual_session_selection"] = dict(
            session=config["session_id"], native_id=nomination.manual_native_id
        )
    if args.prepare:
        config = dict(
            config,
            fixed_pin=nomination_pin_v1(
                nomination,
                ranking=rank.snapshot,
                topology_digest=result["topology_digest"],
                config=config,
            ),
        )
        result["prepared_pin"] = config["fixed_pin"]
        result["preparation"] = prepare_selected_slot3_demo_v1(
            config=config,
            candidate=selected,
            revision=args.revision,
            ranking_digest=result["ranking_digest"],
            topology_digest=result["topology_digest"],
        )
    print(json.dumps(result, indent=2))
    if args.prepare and result["preparation"]["status"] != "PREPARED_NO_START":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
