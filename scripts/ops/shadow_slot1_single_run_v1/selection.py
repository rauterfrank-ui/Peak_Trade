"""Veröffentlicht genau die vorbereitete Shadow-Lane aus einer öffentlichen Marktaufnahme."""

import gzip
import json
from math import ceil
from datetime import datetime
from pathlib import Path

from scripts.ops.prepared_five_slot_run_v1 import read, require
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
    exclusive_v1,
)
from src.ops.economic_md_input_producer_v1.public_md_source_v1 import (
    InjectedEconomicMdPublicSourceV1,
    InstrumentPublicMdBundleV1,
    RawMarkCandleV1,
    RawTickerQuoteV1,
)
from src.ops.governed_futures_universe_producer_v1 import run_governed_futures_universe_producer_v1
from src.ops.governed_futures_universe_producer_v1.persistence_v1 import (
    load_and_validate_universe_snapshot_v1,
)
from src.ops.governed_productive_account_equity_authority_producer_v1.current_productive_cap21_to_cap23_productive_persistence_v1 import (
    assert_current_productive_cap22_ranking_policy_binding_v1,
    build_cap22_feature_production_snapshot_for_cap21_universe_only_v1,
)
from src.ops.productive_futures_ranking_producer_v1 import (
    run_productive_futures_ranking_producer_v1,
)
from src.ops.productive_futures_ranking_producer_v1.persistence_v1 import (
    load_and_validate_ranking_snapshot_v1,
)
from src.ops.mf_membership_context_artifact_contract_v1 import (
    cap22_provenance_from_snapshot_file,
    build_membership_context_artifact_v1,
)
from src.ops.current_mf_n5_ranking_domain_occupied_lane_cap23_n1_produce_join_v1.checked_publication_v1 import (
    publish_checked_lane_selections_v1,
)
from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.persistence_v1 import (
    checkpoint_root_for,
)
from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.single_writer_v1 import (
    DurableLaneAssignmentSingleWriterV1,
)
from src.ops.ranked_slot_run_source_v1 import current_global_run_config_v1, read_ranked_run_slot_v1


OBSERVATION_SECONDS = 120 * 60
# The start handshake, inventory and preflight precede the host's session clock.
START_WINDOW_SECONDS = 120


def selection_horizon(ranking_event, published, duration=OBSERVATION_SECONDS):
    event = datetime.fromisoformat(ranking_event.replace("Z", "+00:00")).timestamp()
    return ceil(published + START_WINDOW_SECONDS + duration) - event


def seed_record(config, assignment):
    """Retain the checked publication so a later rotation cannot erase the prepared choice."""
    require(
        assignment.global_assignment
        and assignment.lane_id == "LANE_1"
        and assignment.independent_shadow_session == config["session_id"],
        "SLOT1_SEED_SCOPE",
    )
    return dict(
        session=config["session_id"],
        source=config["n5_source"],
        assignment=assignment.reference(),
        selection=assignment.selection.to_dict(),
    )


def seed_reference(folder, config):
    from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
    from src.ops.single_selected_future_policy_v1.models_v1 import SingleSelectedFutureSelectionV1

    record = read(folder / "ausgangsauswahl.json")
    ref = record["assignment"]
    selection = SingleSelectedFutureSelectionV1.from_dict(record["selection"])
    source = config["n5_source"]
    require(
        canonical_digest_v1(record) == read(folder / "vorbereitung.json")["auswahl_digest"]
        and record["source"] == source
        and selection == selection.with_integrity_digest()
        and selection.state == "SELECTED_ACTIVE"
        and config["surface"] == "SHADOW"
        and config["authority"] == "NONE"
        and config.get("independent_shadow_cycle") is True
        and config["lane"] == ref["lane_id"] == "LANE_1"
        and config["session_id"] == ref["independent_shadow_session"] == record["session"]
        and config["native_instrument_id"] == ref["venue_native_id"] == selection.venue_native_id
        and config["canonical_instrument_id"]
        == ref["canonical_instrument_id"]
        == selection.instrument_id
        and source["repository_sha"] == selection.repository_sha
        and source["transition_id"] == ref["transition_id"]
        and source["selection_id"] == ref["selection_id"] == selection.selection_id
        and source["selection_digest"] == ref["selection_digest"] == selection.integrity_digest
        and ref["ranking_digest"] == selection.ranking_integrity_digest
        and ref["ranking_snapshot_id"] == selection.ranking_snapshot_id,
        "SLOT1_PREPARED_SELECTION_CHANGED",
    )
    return ref


def publish(folder, root, code, clock):
    config = read(folder / "slot.json")
    seed = seed_reference(folder, config)
    capture = read(root / "market-capture.json")
    require(
        folder == folder.resolve()
        and folder.name == "LANE_1"
        and root.parent == folder.parent
        and root == root.resolve(),
        "SLOT1_LOCAL_CAPTURE_REQUIRED",
    )
    revision = code.git_sha
    require(
        code.working_tree_status == "CLEAN"
        and capture["revision"] == revision
        and revision
        == read(folder / "vorbereitung.json")["producer"]["arguments"]["--expected-repository-sha"],
        "SLOT1_CURRENT_CLEAN_CAPTURE_REQUIRED",
    )
    require(
        not capture["missing_collections"]
        and not any(capture[k] for k in ("orders_sent", "private_gets", "permits_created")),
        "SLOT1_PUBLIC_CAPTURE_REQUIRED",
    )
    require_nonlive_write_paths_v1(root)
    with exclusive_v1(root / "slot1-publication.lock"):
        report = root / "zulassungspruefung.json"
        if report.exists():
            return
        _publish(root, capture, config, seed, revision, clock)


def _publish(root, capture, config, seed, revision, clock):
    from src.ops.independent_shadow_clock_v1 import planned

    duration = planned(config["session_id"])
    number = capture["final_cap21_round"]
    full = root / f"cap21-{number}"
    acquisition = read(root / f"universe-acquisition-{number}.json")
    require(
        acquisition["ok"]
        and not acquisition["failure_codes"]
        and str(acquisition["post_count"]) == "0",
        "SLOT1_UNIVERSE_REQUIRED",
    )
    native = seed["venue_native_id"]
    observed = capture["final_observed_unix"]
    checked = load_and_validate_universe_snapshot_v1(full, expected_repository_sha=revision)
    require(
        checked.ok
        and any(
            i.eligibility and i.venue_native_inst_id == native for i in checked.snapshot.instruments
        ),
        "PREPARED_INSTRUMENT_UNAVAILABLE",
    )
    with gzip.open(root / "economic-md-bundles.json.gz", "rt") as stream:
        raw = json.load(stream)
    require(set(capture["final_cap21_native_ids"]) <= raw.keys(), "SLOT1_INCOMPLETE_CAPTURE")
    source = InjectedEconomicMdPublicSourceV1(
        {
            n: InstrumentPublicMdBundleV1(
                venue_native_id=n,
                marks=tuple(RawMarkCandleV1(**m) for m in r["marks"]),
                ticker=RawTickerQuoteV1(**r["ticker"]) if r["ticker"] else None,
                failure_codes=tuple(r["failure_codes"]),
            )
            for n, r in raw.items()
        }
    )
    assert_current_productive_cap22_ranking_policy_binding_v1()

    def rank(universe, universe_root, ranking_root):
        features = build_cap22_feature_production_snapshot_for_cap21_universe_only_v1(
            universe_snapshot=universe.to_dict(),
            public_md_source=source,
            collection_started_at_unix=datetime.fromisoformat(
                capture["started_at_utc"]
            ).timestamp(),
            collection_completed_at_unix=observed,
        )
        result = run_productive_futures_ranking_producer_v1(
            state_root=ranking_root,
            universe_state_root=universe_root,
            feature_production_snapshot=features,
            repository_sha=revision,
            producer_observed_at_unix=observed,
            session_id=config["session_id"],
        )
        require(result["ok"] and not result["hard_stop"], str(result["failure_codes"]))
        loaded = load_and_validate_ranking_snapshot_v1(
            ranking_root, expected_repository_sha=revision
        )
        require(
            loaded.ok
            and loaded.snapshot.universe_snapshot_id == universe.snapshot_id
            and loaded.snapshot.universe_payload_digest == universe.payload_digest
            and loaded.snapshot.universe_source_digest == universe.source_digest,
            "SLOT1_RANKING_SOURCE_CHANGED",
        )
        return loaded.snapshot

    global_rank = rank(checked.snapshot, full, root / "slot1-global-ranking")
    pool = {native, *(c.venue_native_id for c in global_rank.ranked_candidates[:5])}

    def subset(name):
        payload = acquisition[name]
        return dict(payload, data=[r for r in payload["data"] if r["instId"] in pool])

    universe_root, ranking_root, topology = (
        root / name for name in ("slot1-cap21", "slot1-ranking", "topology")
    )
    result = run_governed_futures_universe_producer_v1(
        state_root=universe_root,
        source_payload=subset("instruments_payload"),
        mark_price_payload=subset("mark_price_payload"),
        repository_sha=revision,
        producer_observed_at_unix=observed,
        source_event_time=acquisition["source_event_time"],
        source_kind=acquisition["source_kind"],
        session_id=config["session_id"],
    )
    require(result["ok"], "SLOT1_UNIVERSE_INVALID")
    cohort = load_and_validate_universe_snapshot_v1(universe_root, expected_repository_sha=revision)
    require(cohort.ok, "SLOT1_UNIVERSE_INVALID")
    ranked = rank(cohort.snapshot, universe_root, ranking_root)
    require(
        any(
            c.eligibility_status == "ELIGIBLE"
            and c.canonical_instrument_id == seed["canonical_instrument_id"]
            for c in ranked.ranked_candidates
        ),
        "PREPARED_INSTRUMENT_UNAVAILABLE",
    )
    file = ranking_root / "productive_futures_ranking_snapshot_v1.json"
    provenance, _ = cap22_provenance_from_snapshot_file(
        file, source_relative_path=str(file.relative_to(root))
    )
    membership = build_membership_context_artifact_v1(
        ordered_instrument_ids=[seed["canonical_instrument_id"]],
        cap22_provenance=provenance,
        bootstrap=True,
        prior_membership_reference=None,
    )
    require(not topology.exists(), "SLOT1_NEW_TOPOLOGY_REQUIRED")
    writer = DurableLaneAssignmentSingleWriterV1(checkpoint_root_for(topology))
    writer.acquire()
    try:
        published = clock()
        publication = publish_checked_lane_selections_v1(
            membership=membership,
            ranking_snapshot=ranked.to_dict(),
            topology_state_root_base=topology,
            writer=writer,
            repository_sha=revision,
            producer_observed_at_unix=published,
            selection_validity_seconds=selection_horizon(ranked.event_time, published, duration),
        )
        require(set(publication.selections) == {"LANE_1"}, "SLOT1_ONLY")
    finally:
        writer.release()
    bound = current_global_run_config_v1(
        config,
        topology_root=topology,
        ranking_root=ranking_root,
        universe_root=universe_root,
        revision=revision,
    )
    assigned = read_ranked_run_slot_v1(bound)
    assigned.require_current_v1(clock())
    require(assigned.selection.venue_native_id == native, "PREPARED_INSTRUMENT_CHANGED")
    row = dict(
        status="CAP23_ACTIVE",
        session=config["session_id"],
        slot_config=bound,
        zuweisung=assigned.reference(),
        selection_root=str(assigned.selection_root),
        selection_digest=assigned.selection.integrity_digest,
    )
    immutable_json_v1(
        root / "zulassungspruefung.json",
        dict(
            scope="PREPARED_NONLIVE_TEST_COHORT",
            observation_seconds=duration,
            instrument_valid_until=assigned.selection.valid_until,
            repository_sha=revision,
            cap21_root=str(universe_root),
            cap22_root=str(ranking_root),
            global_ranking_root=str(root / "slot1-global-ranking"),
            prepared_instruments={"LANE_1": {"original": seed}},
            shadow_slots=[row],
            paper_slots=[],
        ),
    )
