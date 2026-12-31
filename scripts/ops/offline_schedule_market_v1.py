"""Public N5 inputs for one private learning copy. No host start or rotation calls."""

from datetime import datetime
import gzip
import json
import subprocess

from src.experiments import scheduled_contract_v1 as products
from src.ops.governed_futures_universe_producer_v1.discovery_v1 import (
    discover_okx_eea_instruments_v1,
)
from src.ops.governed_futures_universe_producer_v1.models_v1 import compute_source_digest_v1
from scripts.ops import offline_schedule_public_v1 as handoff
from scripts.ops.shadow_slot1_single_run_v1 import selection as market
from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.persistence_v1 import (
    load_pending_selection_publication_v1,
    topology_integrity_digest_v1,
)

s, h, owner = handoff.s, handoff.h, handoff.owner
lanes, _check = handoff.public.selection, s._check


def _capture(root, revision, guard):
    """Use only the original public GET collector. Cancel on veto, including during acquisition."""
    guard()
    handoff.signals._layout(root)
    _check(not root.exists() and root.resolve() == root, "SUPPLY_CAPTURE")
    repo = s.journal.REPO
    cmd = [
        str(repo / "scripts/pt"),
        "-B",
        "-m",
        "scripts.ops.capture_five_slot_entry_market_v1",
        "--output-dir",
        str(root),
        "--expected-repository-sha",
        revision,
    ]
    with subprocess.Popen(cmd, cwd=repo) as child:
        try:
            while child.poll() is None:
                guard()
                try:
                    child.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    continue
            _check(child.returncode == 0, "SUPPLY_COLLECTOR")
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
    guard()


def _rank(root, revision, guard):
    meta = json.loads(owner.check_file(root / "market-capture.json").read_bytes())
    number = meta["final_cap21_round"]
    _check(
        meta["source"] == "PUBLIC_OKX_EEA_FUTURES_AND_SWAP"
        and meta["revision"] == revision
        and not meta["missing_collections"]
        and meta["private_gets"] == meta["orders_sent"] == meta["permits_created"] == 0
        and type(number) is int
        and number > 0,
        "SUPPLY_SCOPE",
    )
    universe = root / f"cap21-{number}"
    checked = owner.load_and_validate_universe_snapshot_v1(
        universe, expected_repository_sha=revision
    )
    _check(checked.ok, "SUPPLY_UNIVERSE")
    with gzip.open(owner.check_file(root / "economic-md-bundles.json.gz"), "rt") as stream:
        raw = json.load(stream)
    _check(set(meta["final_cap21_native_ids"]) <= raw.keys(), "SUPPLY_INCOMPLETE")
    source = market.InjectedEconomicMdPublicSourceV1(
        {
            native: market.InstrumentPublicMdBundleV1(
                venue_native_id=native,
                marks=tuple(market.RawMarkCandleV1(**m) for m in row["marks"]),
                ticker=market.RawTickerQuoteV1(**row["ticker"]) if row["ticker"] else None,
                failure_codes=tuple(row["failure_codes"]),
            )
            for native, row in raw.items()
        }
    )
    market.assert_current_productive_cap22_ranking_policy_binding_v1()
    observed = meta["final_observed_unix"]
    features = market.build_cap22_feature_production_snapshot_for_cap21_universe_only_v1(
        universe_snapshot=checked.snapshot.to_dict(),
        public_md_source=source,
        collection_started_at_unix=datetime.fromisoformat(meta["started_at_utc"]).timestamp(),
        collection_completed_at_unix=observed,
    )
    guard()
    handoff.intake.host.immutable_json_v1(root / "features.json", features.to_dict())
    result = market.run_productive_futures_ranking_producer_v1(
        state_root=root / "ranking",
        universe_state_root=universe,
        feature_production_snapshot=features,
        repository_sha=revision,
        producer_observed_at_unix=observed,
        session_id=root.name,
    )
    _check(result["ok"] and not result["hard_stop"], "SUPPLY_RANKING")
    guard()


def _members(rank, first):
    # Same nomination as 07a. A change of rank cannot choose a new subject.
    eligible = lanes.eligible_prefix_from_cap22_snapshot(rank, n_value=lanes.CAP22_TOP20_LIMIT)
    _check(len(set(eligible)) == len(eligible) >= 5, "SUPPLY_FIVE")
    order = list(eligible[:5])
    if first is not None:
        instrument = first["instrument"]
        _check(
            instrument in eligible
            and [
                c["venue_native_id"]
                for c in rank["ranked_candidates"]
                if c["canonical_instrument_id"] == instrument
            ]
            == [first["native"]],
            "SUPPLY_FIRST_INELIGIBLE",
        )
        if instrument in order:
            order[order.index(instrument)] = order[2]
        order[2] = instrument
    return order


def _publish(root, revision, first, guard):
    provenance, rank = lanes.cap22_provenance_from_snapshot_file(
        root / "ranking" / lanes.SNAPSHOT_FILENAME,
        source_relative_path="ranking/" + lanes.SNAPSHOT_FILENAME,
    )
    membership = lanes.build_membership_context_artifact_v1(
        ordered_instrument_ids=_members(rank, first),
        cap22_provenance=provenance,
        bootstrap=True,
        prior_membership_reference=None,
    )
    topology = root / "topology"
    guard()
    _check(not topology.exists(), "SUPPLY_TOPOLOGY")
    writer = lanes.DurableLaneAssignmentSingleWriterV1(lanes.checkpoint_root_for(topology))
    writer.acquire()
    try:
        now = h._now().value / handoff.cycle.NS
        options = {}
        if first is not None:
            options["selection_validity_seconds"] = market.selection_horizon(
                rank["event_time"], now, s.journal.DURATION
            )
        lanes.publish_checked_lane_selections_v1(
            membership=membership,
            ranking_snapshot=rank,
            topology_state_root_base=topology,
            writer=writer,
            repository_sha=revision,
            producer_observed_at_unix=now,
            **options,
        )
    finally:
        writer.release()
    guard()


def read_first(root, revision, at):
    """Read the actual completed LANE_3. Never infer it from ordinal rank."""
    capture = json.loads(owner.check_file(root / "market-capture.json").read_bytes())
    number = capture["final_cap21_round"]
    _check(
        type(number) is int
        and number > 0
        and capture["revision"] == revision
        and capture["source"] == "PUBLIC_OKX_EEA_FUTURES_AND_SWAP"
        and not capture["missing_collections"]
        and capture["private_gets"] == capture["orders_sent"] == capture["permits_created"] == 0
        and owner.utc(capture["started_at_utc"]) <= capture["final_observed_unix"] <= at,
        "SUPPLY_CAPTURE_SCOPE",
    )
    topo = root / "topology"
    pub = owner.load_completed_selection_publication_v1(topo)
    rev = dict(expected_repository_sha=revision)
    ranked = owner.load_and_validate_ranking_snapshot_v1(root / "ranking", **rev)
    universe = owner.load_and_validate_universe_snapshot_v1(root / f"cap21-{number}", **rev)
    selected = owner.load_and_validate_selection_v1(topo / "LANE_3", **rev)
    _check(
        pub
        and not load_pending_selection_publication_v1(topo)
        and ranked.ok
        and universe.ok
        and selected.ok,
        "SUPPLY_ORIGINALS",
    )
    rank, u, pick = ranked.snapshot, universe.snapshot, selected.selection
    slots = pub["topology"]["slots"]
    pair = pick.instrument_id, pick.venue_native_id
    _check(
        topology_integrity_digest_v1(pub["topology"]) == pub["topology_digest"]
        and [row["lane_id"] for row in slots] == [f"LANE_{k}" for k in s.journal.ALL_SLOTS]
        and len({row["canonical_instrument_id"] for row in slots if row["occupancy"] == "OCCUPIED"})
        == 5
        and slots[2]["canonical_instrument_id"] == pair[0]
        and pick.state == "SELECTED_ACTIVE"
        and pub["selection_digests"]["LANE_3"] == pick.integrity_digest
        and rank.integrity_digest
        == pick.ranking_integrity_digest
        == pub["topology"]["ranking_integrity_digest"]
        and rank.ranking_snapshot_id == pick.ranking_snapshot_id
        and rank.universe_snapshot_id == u.snapshot_id == pub["topology"]["universe_snapshot_id"]
        and (rank.universe_source_digest, rank.universe_payload_digest)
        == (u.source_digest, u.payload_digest)
        and pair[0]
        in lanes.eligible_prefix_from_cap22_snapshot(
            rank.to_dict(), n_value=lanes.CAP22_TOP20_LIMIT
        )
        and [
            i.rank
            for i in rank.ranked_candidates
            if (i.canonical_instrument_id, i.venue_native_id) == pair
            and i.eligibility_status == "ELIGIBLE"
        ]
        == [pick.selected_rank]
        and sum(
            1
            for i in u.instruments
            if i.eligibility and (i.canonical_instrument_id, i.venue_native_inst_id) == pair
        )
        == 1
        and max(
            owner.utc(v)
            for v in (
                pick.valid_from,
                pick.selected_at_wall_time,
                pick.selected_at_event_time,
                rank.event_time,
            )
        )
        <= at
        <= owner.utc(pick.valid_until),
        "SUPPLY_LANE_3",
    )
    product = products.slot(pair[1])
    _check(product.instrument_id == pair[0], "SUPPLY_PRODUCT")
    extra = {}
    if product.instrument_type == "FUTURES":
        raw = json.loads(
            owner.check_file(root / f"universe-acquisition-{number}.json").read_bytes()
        )
        discovery = discover_okx_eea_instruments_v1(
            source_payload=raw["instruments_payload"],
            mark_price_payload=raw["mark_price_payload"],
            source_event_time=raw["source_event_time"],
            venue=raw["venue"],
            source_kind=raw["source_kind"],
        )
        _check(
            discovery.ok
            and raw["ok"]
            and set(raw["methods_used"]) == {"GET"}
            and raw["host"] == "eea.okx.com"
            and raw["post_count"] == "0"
            and u.source_digest
            == compute_source_digest_v1(
                instruments=discovery.instruments,
                mark_price_supported_ids=sorted(discovery.mark_price_supported_ids),
                source_event_time=discovery.source_event_time,
                venue=discovery.venue,
            ),
            "SUPPLY_XPERP_SOURCE",
        )
        [venue] = [v for v in discovery.instruments if v["instId"] == pair[1]]
        [cap] = [v for v in u.instruments if v.canonical_instrument_id == pair[0] and v.eligibility]
        extra["xperp"] = products.selection(product, venue, cap, int(at * handoff.cycle.NS))
    return dict(
        **extra,
        instrument=pair[0],
        native=pair[1],
        ranking=rank.integrity_digest,
        topology=pub["topology_digest"],
        selections=pub["selection_digests"],
        round=number,
        universe=u.snapshot_id,
        revision=revision,
        lane="LANE_3",
        authority="NONE",
    )


def produce(root, revision, first, guard):
    _capture(root, revision, guard)
    _rank(root, revision, guard)
    _publish(root, revision, first, guard)
    actual = read_first(root, revision, h._now().value / handoff.cycle.NS)
    if first is not None:
        _check(all(first[k] == actual[k] for k in ("instrument", "native")), "SUPPLY_REPLACED")
    return actual
