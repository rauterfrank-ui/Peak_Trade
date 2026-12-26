"""Resolve a collision at preparation only. Never change an approved or resumed binding."""

from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import time

from src.ops import nonlive_write_paths_v1 as boundary
from src.ops.independent_slot_occupancy_v1 import active_contracts
from src.ops.ranked_slot_run_source_v1 import current_global_run_config_v1, read_ranked_run_slot_v1
from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.persistence_v1 import (
    checkpoint_root_for,
    load_completed_selection_publication_v1,
)
from src.ops.current_mf_n5_durable_lane_assignment_persistence_v1.single_writer_v1 import (
    DurableLaneAssignmentSingleWriterV1,
)
from src.ops.current_mf_n5_ranking_domain_occupied_lane_cap23_n1_produce_join_v1.checked_publication_v1 import (
    publish_checked_lane_selections_v1,
)
from src.ops.mf_membership_context_artifact_contract_v1 import (
    build_membership_context_artifact_v1,
    cap22_provenance_from_snapshot_file,
    eligible_prefix_from_cap22_snapshot,
    CAP22_TOP20_LIMIT,
)
from src.ops.productive_futures_ranking_producer_v1.constants_v1 import SNAPSHOT_FILENAME


def _seconds(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def _replacement(rank, ordered, number, running):
    """Keep uncontested nominations and assign contested lanes in lane order."""
    eligible = eligible_prefix_from_cap22_snapshot(rank, n_value=CAP22_TOP20_LIMIT)
    by_id = {
        row["canonical_instrument_id"]: row["venue_native_id"].upper()
        for row in rank["ranked_candidates"]
    }
    busy = set(running.values())
    free = [inst for inst in eligible if by_id[inst] not in busy]
    # The nominations for lanes already running elsewhere are not reservations.
    waiting = {i: inst for i, inst in enumerate(ordered, 1) if i not in running}
    reserve = iter(inst for inst in free if inst not in waiting.values())
    for slot, inst in waiting.items():
        if by_id[inst] in busy:
            candidate = next(reserve, None)
            if slot == number:
                if candidate is not None:
                    return candidate
                break
    raise ValueError("SLOT_NO_FREE_RANKED_INSTRUMENT")


def available_config(cfg, *, now=None):
    """Reuse the original Cap21/22 sources and publish a separate checked Cap23 on conflict."""
    number = int(cfg["lane"].removeprefix("LANE_"))
    running = {k: v for k, v in active_contracts().items() if k != number}
    blocked = set(running.values())
    if cfg["native_instrument_id"].upper() not in blocked:
        return cfg
    original = read_ranked_run_slot_v1(cfg)
    if not original.global_assignment or any(
        key in cfg
        for key in (
            "paper_entry_admission",
            "shadow_entry_admission",
            "slot4_position_binding",
            "paper_account_opening",
        )
    ):
        raise ValueError("SLOT_RESELECTION_REQUIRES_NEW_PREPARATION")
    now = time.time() if now is None else now
    original.require_current_v1(now)
    source = cfg["n5_source"]
    ranking = Path(source["ranking_root"])
    provenance, rank = cap22_provenance_from_snapshot_file(
        ranking / SNAPSHOT_FILENAME, source_relative_path="ranking/" + SNAPSHOT_FILENAME
    )
    if provenance.ranking_integrity_digest != original.selection.ranking_integrity_digest:
        raise ValueError("SLOT_RESELECTION_RANKING_CHANGED")
    receipt = load_completed_selection_publication_v1(Path(source["topology_root"]))
    if not receipt or receipt["transition_id"] != original.transition_id:
        raise ValueError("SLOT_RESELECTION_PUBLICATION_CHANGED")
    # Keep the original lane number and never duplicate an ID in the new topology.
    # This projection is for this starter alone. No other session is reassigned.
    ordered = [
        s["canonical_instrument_id"]
        for s in receipt["topology"]["slots"]
        if s["occupancy"] == "OCCUPIED"
    ]
    if len(ordered) < number or ordered[number - 1] != original.selection.instrument_id:
        raise ValueError("SLOT_RESELECTION_PREFIX_REQUIRED")
    chosen = _replacement(rank, ordered, number, running)
    if chosen in ordered:
        ordered[ordered.index(chosen)] = original.selection.instrument_id
    ordered[number - 1] = chosen
    membership = build_membership_context_artifact_v1(
        ordered_instrument_ids=ordered,
        cap22_provenance=provenance,
        bootstrap=True,
        prior_membership_reference=None,
    )
    # Stable on a repeat read (profile verification, expected digest). Never write
    # inside the original generation or refresh its selection expiry.
    key = sha256(json.dumps([source, number, chosen], sort_keys=True).encode()).hexdigest()
    topology = (
        boundary._account_home() / ".local/state/peak_trade/independent-slot-selections-v1" / key
    )
    boundary.require_nonlive_write_paths_v1(topology)
    writer = DurableLaneAssignmentSingleWriterV1(checkpoint_root_for(topology))
    writer.acquire()
    try:
        if load_completed_selection_publication_v1(topology) is None:
            publish_checked_lane_selections_v1(
                membership=membership,
                ranking_snapshot=rank,
                topology_state_root_base=topology,
                writer=writer,
                repository_sha=source["repository_sha"],
                producer_observed_at_unix=now,
                selection_validity_seconds=_seconds(original.selection.valid_until)
                - _seconds(rank["event_time"]),
            )
    finally:
        writer.release()
    result = current_global_run_config_v1(
        cfg,
        topology_root=topology,
        ranking_root=ranking,
        universe_root=Path(source["universe_root"]),
        revision=source["repository_sha"],
    )
    bound = read_ranked_run_slot_v1(result)
    bound.require_current_v1(now)
    if (
        bound.selection.instrument_id != chosen
        or bound.selection.ranking_integrity_digest != original.selection.ranking_integrity_digest
        or _seconds(bound.selection.valid_until) > _seconds(original.selection.valid_until)
        or result["native_instrument_id"].upper() in blocked
    ):
        raise ValueError("SLOT_RESELECTION_BINDING_CHANGED")
    return result
