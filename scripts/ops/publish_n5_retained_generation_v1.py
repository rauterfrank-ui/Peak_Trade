"""Publish the retained N5 occupancy once against a fresh Cap21/Cap22 generation."""

import argparse
import json
from pathlib import Path
from time import time

from src.experiments.canonical_experiment_identity_v1 import inspect_code_provenance_v1
from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.atomic_io_v1 import (
    atomic_write_json,
)
from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.persistence_v1 import (
    checkpoint_root_for,
    load_completed_selection_publication_v1,
    load_pending_selection_publication_v1,
    recover_durable_lane_assignment_v1,
    RECOVERY_MODE_RESTART,
)
from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.single_writer_v1 import (
    DurableLaneAssignmentSingleWriterV1,
)
from src.ops.current_mf_n5_isolated_lane_instance_topology_v1.constants_v1 import (
    INITIAL_ASSIGNMENT_POLICY,
    LANE_IDS,
)
from src.ops.current_mf_n5_ranking_domain_occupied_lane_cap23_n1_produce_join_v1.checked_publication_v1 import (
    publish_checked_lane_selections_v1,
)
from src.ops.governed_futures_universe_producer_v1.persistence_v1 import (
    load_and_validate_universe_snapshot_v1,
)
from src.ops.mf_membership_context_artifact_contract_v1 import (
    build_membership_context_artifact_v1,
    cap22_provenance_from_snapshot_file,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.productive_futures_ranking_producer_v1.constants_v1 import SNAPSHOT_FILENAME
from src.ops.productive_futures_ranking_producer_v1.persistence_v1 import (
    load_and_validate_ranking_snapshot_v1,
)
from src.ops.productive_futures_ranking_producer_v1.producer_v1 import _parse_event_time_unix
from src.ops.single_selected_future_policy_v1.persistence_v1 import load_and_validate_selection_v1


def _completed_occupancy(root):
    topology = recover_durable_lane_assignment_v1(
        topology_state_root_base=root, recovery_mode=RECOVERY_MODE_RESTART
    )
    receipt = load_completed_selection_publication_v1(root)
    if (
        not receipt
        or receipt["topology"] != topology.to_dict()
        or topology.initial_assignment_policy != INITIAL_ASSIGNMENT_POLICY
    ):
        raise ValueError("N5_RETAINED_GLOBAL_PUBLICATION_REQUIRED")
    selections = {}
    for slot in topology.occupied_slots():
        loaded = load_and_validate_selection_v1(Path(slot.lane_state_root))
        s = loaded.selection
        if not loaded.ok or (
            s.instrument_id,
            s.integrity_digest,
            s.ranking_snapshot_id,
            s.ranking_integrity_digest,
            s.state,
        ) != (
            slot.canonical_instrument_id,
            receipt["selection_digests"].get(slot.lane_id),
            slot.ranking_snapshot_id,
            slot.ranking_integrity_digest,
            "SELECTED_ACTIVE",
        ):
            raise ValueError("N5_RETAINED_SELECTION_MISMATCH")
        selections[slot.lane_id] = s
    if tuple(selections) != tuple(LANE_IDS[: len(selections)]) or set(selections) != set(
        receipt["selection_digests"]
    ):
        raise ValueError("N5_RETAINED_OCCUPANCY_MISMATCH")
    if load_pending_selection_publication_v1(
        root
    ) or receipt != load_completed_selection_publication_v1(root):
        raise ValueError("N5_RETAINED_PUBLICATION_CHANGED")
    return topology, receipt, selections


def publish_retained_generation(
    *, previous_topology, topology_root, ranking_root, universe_root, revision, observed
):
    previous, base, ranking, universe = (
        Path(p).resolve() for p in (previous_topology, topology_root, ranking_root, universe_root)
    )
    if any(base.is_relative_to(p) or p.is_relative_to(base) for p in (previous, ranking, universe)):
        raise ValueError("N5_RETAINED_GENERATION_ROOT_OVERLAP")
    require_nonlive_write_paths_v1(base)
    prior, receipt, incumbents = _completed_occupancy(previous)
    ranked = load_and_validate_ranking_snapshot_v1(ranking, expected_repository_sha=revision)
    governed = load_and_validate_universe_snapshot_v1(universe, expected_repository_sha=revision)
    if not ranked.ok or not governed.ok:
        raise ValueError("N5_RETAINED_SOURCE_INTEGRITY")
    r, u = ranked.snapshot, governed.snapshot
    provenance, snapshot = cap22_provenance_from_snapshot_file(
        ranking / SNAPSHOT_FILENAME,
        source_relative_path=str(Path(ranking.name) / SNAPSHOT_FILENAME),
    )
    if (
        (r.universe_snapshot_id, r.universe_source_digest, r.universe_payload_digest)
        != (u.snapshot_id, u.source_digest, u.payload_digest)
        or r.to_dict() != snapshot
        or u.snapshot_id == prior.universe_snapshot_id
    ):
        raise ValueError("N5_RETAINED_NEW_GENERATION_REQUIRED")
    fresh = _parse_event_time_unix(r.event_time)
    eligible_universe = {
        (i.canonical_instrument_id, i.venue_native_inst_id) for i in u.instruments if i.eligibility
    }
    eligible_rank = {
        (c.canonical_instrument_id, c.venue_native_id)
        for c in r.ranked_candidates
        if c.eligibility_status == "ELIGIBLE"
    }
    for selection in incumbents.values():
        old = _parse_event_time_unix(selection.ranking_event_time)
        if fresh is None or old is None or not old < fresh <= observed:
            raise ValueError("N5_RETAINED_EVENT_TIME_INVALID")
        identity = selection.instrument_id, selection.venue_native_id
        if identity not in eligible_universe or identity not in eligible_rank:
            raise ValueError("N5_RETAINED_INSTRUMENT_INELIGIBLE")
    membership = build_membership_context_artifact_v1(
        ordered_instrument_ids=[s.instrument_id for s in incumbents.values()],
        cap22_provenance=provenance,
        bootstrap=True,
        prior_membership_reference=None,
    )
    source = dict(
        previous_root=str(previous),
        previous_publication=receipt["receipt_digest"],
        membership=membership.instance_id,
        revision=revision,
        ranking_root=str(ranking),
        universe_root=str(universe),
    )
    writer = DurableLaneAssignmentSingleWriterV1(checkpoint_root_for(base))
    writer.acquire()
    try:
        path = base / "retained_generation_source.json"
        if path.exists():
            if json.loads(path.read_bytes()) != source:
                raise ValueError("N5_RETAINED_GENERATION_CONFLICT")
        else:
            if any(p != writer.state_root for p in base.iterdir()) or any(
                p != writer.lock_path and p.name != writer.lock_path.name + ".recovery_guard"
                for p in writer.state_root.iterdir()
            ):
                raise ValueError("N5_RETAINED_NEW_TOPOLOGY_REQUIRED")
            atomic_write_json(path=path, payload=source)
        pending = load_pending_selection_publication_v1(base)
        if pending and (
            pending["topology"]["membership_instance_id"] != membership.instance_id
            or pending["previous_topology_digest"] is not None
        ):
            raise ValueError("N5_RETAINED_GENERATION_CONFLICT")
        if not pending and load_completed_selection_publication_v1(base):
            topology, _, _ = _completed_occupancy(base)
            if (
                topology.membership_instance_id != membership.instance_id
                or topology.instrument_to_lane() != prior.instrument_to_lane()
            ):
                raise ValueError("N5_RETAINED_GENERATION_CONFLICT")
        else:
            publish_checked_lane_selections_v1(
                membership=membership,
                ranking_snapshot=snapshot,
                topology_state_root_base=base,
                writer=writer,
                repository_sha=revision,
                producer_observed_at_unix=observed,
            )
    finally:
        writer.release()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("previous-topology", "topology-root", "ranking-root", "universe-root"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args(argv)
    publish_retained_generation(
        **vars(args),
        revision=inspect_code_provenance_v1(Path(__file__).resolve().parents[2]).git_sha,
        observed=time(),
    )


if __name__ == "__main__":
    main()
