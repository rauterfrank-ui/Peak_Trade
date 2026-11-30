"""Prepare or dispatch a registered first entry or occupied N1 Mac service."""

import argparse
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import plistlib
import re
import sqlite3
import time

from src.governance.current_continuous_run_policy_v1 import standing_continuous_run_authorized_v1
from src.governance import f1_m9_productive_apply_durable_ledger_paths_v1 as ledger_paths
from src.governance.governed_f1_m9_productive_runtime_threshold_consumer_wiring_real_mechanical_continuation_v1 import (
    GovernedF1M9ThresholdConsumerWiringRequestV1,
    run_governed_f1_m9_productive_runtime_threshold_consumer_wiring_continuation_v1,
)
from src.ops.execution_reconciliation_proof_store_v1 import (
    find_authenticated_entry_sources_v1,
    require_booked_net_reversal_readback_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_bounded_continuous_run_owner_go_wiring_v1 import (
    load_bounded_continuous_run_owner_go_decision_v1,
    validate_bounded_continuous_run_owner_go_decision_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_double_play_reversal_v1 import (
    _read_retained_net_reversal_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_persistent_natural_enter_convergence_v1 import (
    build_s8_occupied_lane_pairs_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
    current_productive_cursor_digest_v1,
    load_current_productive_sidestate_confirmation_cursor_v1,
    parse_current_productive_sidestate_confirmation_cursor_v1,
)
from src.ops.governed_productive_account_equity_authority_producer_v1.current_productive_29p_cap24_bound_instrument_provenance_handoff_v1 import (
    inspect_selection_v1,
)
from src.ops.managed_filegate_v1 import (
    ROOT_ENV,
    ManagedFilegateV1,
    configured_filegate_writer_v1,
    managed_filegate_configured_v1,
)
from src.ops.n1_first_host_v1 import first_host_digest
from src.ops.n1_occupied_net_reversal_host_v2 import run_occupied_n1_net_reversal_host_v2
from src.ops.n1_standing_pre_external_runtime_supervisor_v1 import startup_factory_v1
from src.ops.n1_standing_pre_external_runtime_supervisor_v1.supervisor_v1 import (
    budget_owner_root_for_config_v1,
)
from src.ops.n1_standing_pre_external_runtime_supervisor_v1.unattended_v1 import (
    UnattendedHostBoundsV1,
    _filegate_revision,
    run_unattended_n1_host_v1,
    unattended_request_digest_v1,
)
from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
    read_occupied_scope_mark_snapshot_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import (
    read_budget_revision_read_only_v1,
    read_latest_budget_revision_read_only_v1,
    require_budget_head_read_only_v1,
)

SCHEMA = "n1_unattended_host_service.v2"
LABEL = "de.peaktrade.n1-host.v2"
LANE = "LANE_1"
REPO = Path(__file__).resolve().parents[2]


def _canonical_path(value):
    path = Path(value)
    if not path.is_absolute() or path != path.resolve():
        raise ValueError("N1_MAC_V2_CANONICAL_PATH_REQUIRED")
    return path


def _require_digest(value):
    if not isinstance(value, str) or re.fullmatch("[a-f0-9]{64}", value) is None:
        raise ValueError("N1_MAC_V2_DIGEST_REQUIRED")


def _filegate_authority_path(state_path, authority_root):
    root = _canonical_path(authority_root)
    projection_root = state_path.parent
    if root.is_relative_to(projection_root) or projection_root.is_relative_to(root):
        raise ValueError("N1_MAC_V2_FILEGATE_AUTHORITY_ROOT_OVERLAP")
    return root


@dataclass(frozen=True)
class OccupiedCheckpoint:
    reservation_id: str
    episode_id: str
    budget_sequence: int
    budget_head: str
    cursor_digest: str

    def validate(self):
        for value in (self.reservation_id, self.budget_head, self.cursor_digest):
            _require_digest(value)
        if not isinstance(self.episode_id, str):
            raise ValueError("N1_MAC_V2_EPISODE_REQUIRED")
        _require_digest(self.episode_id.removeprefix("simulated-accounting:"))
        if type(self.budget_sequence) is not int or self.budget_sequence < 1:
            raise ValueError("N1_MAC_V2_BUDGET_SEQUENCE_INVALID")


@dataclass(frozen=True)
class MacHostManifestV2:
    bounds: UnattendedHostBoundsV1
    state_root: Path
    runtime_config: dict
    checkpoint: OccupiedCheckpoint | None
    filegate_path: Path
    filegate_revision: str
    filegate_authority_root: Path | None = None

    def prepare_request(self, attempt, evidence):
        return startup_factory_v1.prepare_occupied_n1_request_v1(
            attempt_index=attempt,
            evidence_root=evidence,
            runtime_config=self.runtime_config,
            **({"registered_flat_start": True} if self.checkpoint is None else {}),
        )


def build_mac_host_manifest_v2(
    *,
    host_id,
    state_root,
    expires_at_unix,
    runtime_config,
    checkpoint,
    filegate_path,
    filegate_revision,
    filegate_authority_root=None,
    registered_flat_start=False,
):
    """Build explicitly bound deployment inputs without opening the prepared ports."""
    state = _canonical_path(state_root)
    if registered_flat_start:
        if checkpoint is not None or filegate_authority_root is None:
            raise ValueError("N1_MAC_V2_REGISTERED_FLAT_BINDING_REQUIRED")
    else:
        checkpoint.validate()
    _require_digest(filegate_revision)
    projection = _canonical_path(filegate_path)
    filegate = {"path": str(projection), "revision": filegate_revision}
    if filegate_authority_root is not None:
        filegate["authority_root"] = str(
            _filegate_authority_path(projection, filegate_authority_root)
        )
    prepared = startup_factory_v1._prepare_occupied_n1_request(
        attempt_index=1,
        evidence_root=state / "attempts/1",
        runtime_config=runtime_config,
        registered_flat_start=registered_flat_start,
    )
    # The service will read the projection path from its launchd environment.
    # Bind the digest to that path while leaving the builder's environment alone.
    request = prepared.request
    digest_request = replace(
        prepared,
        request={
            **request,
            "config": replace(request["config"], kill_switch_state_path=str(projection)),
        },
    )
    authorization = request["authorization"]
    bounds = UnattendedHostBoundsV1(
        host_id=host_id,
        repository_sha=request["origin_main_sha"],
        runtime_config_digest=unattended_request_digest_v1(digest_request),
        expires_at_unix=expires_at_unix,
        max_total_cycles=authorization.max_cycles_per_run,
        max_total_seconds=authorization.max_run_duration_seconds,
        wait_interval_seconds=authorization.wait_interval_seconds,
    )
    bounds.validate_v1()
    return {
        "schema": SCHEMA,
        "repository_root": str(REPO),
        "bounds": asdict(bounds),
        "state_root": str(state),
        "runtime_request_config": runtime_config,
        "checkpoint": asdict(checkpoint) if checkpoint is not None else None,
        **({"start_mode": "REGISTERED_FLAT"} if registered_flat_start else {}),
        "filegate": filegate,
    }


def load_mac_host_manifest_v2(path: Path) -> MacHostManifestV2:
    return _parse_mac_host_manifest_v2(json.loads(_canonical_path(path).read_bytes()), REPO)


def _parse_mac_host_manifest_v2(value, checkout):
    if (
        not isinstance(value, dict)
        or set(value) - {"start_mode"}
        != {
            "schema",
            "repository_root",
            "state_root",
            "bounds",
            "runtime_request_config",
            "checkpoint",
            "filegate",
        }
        or value["schema"] != SCHEMA
    ):
        raise ValueError("N1_MAC_V2_MANIFEST_INVALID")
    bounds = UnattendedHostBoundsV1(**value["bounds"])
    bounds.validate_v1()
    if _canonical_path(value["repository_root"]) != checkout:
        raise ValueError("N1_MAC_V2_CHECKOUT_MISMATCH")
    config = value["runtime_request_config"]
    if (
        not isinstance(config, dict)
        or config.get("repository_sha") != bounds.repository_sha
        or not isinstance(config.get("roots"), dict)
        or not isinstance(config.get("authorization"), dict)
    ):
        raise ValueError("N1_MAC_V2_REQUEST_REVISION_MISMATCH")
    limits = config["authorization"]
    if (bounds.max_total_cycles, bounds.max_total_seconds, bounds.wait_interval_seconds) != (
        limits.get("max_cycles_per_run"),
        limits.get("max_run_duration_seconds"),
        limits.get("wait_interval_seconds"),
    ):
        raise ValueError("N1_MAC_V2_BOUNDS_MISMATCH")
    _require_digest(bounds.runtime_config_digest)
    state_root = _canonical_path(value["state_root"])
    for name, root in config["roots"].items():
        other = _canonical_path(root)
        # The deployed checkout itself may contain the canonical F1/M9 ledgers.
        if state_root.is_relative_to(other) or other.is_relative_to(state_root):
            raise ValueError("N1_MAC_V2_STATE_ROOT_OVERLAP:" + name)
    filegate = value["filegate"]
    if not isinstance(filegate, dict) or set(filegate) not in (
        {"path", "revision"},
        {"path", "revision", "authority_root"},
    ):
        raise ValueError("N1_MAC_V2_FILEGATE_BINDING_REQUIRED")
    _require_digest(filegate["revision"])
    projection = _canonical_path(filegate["path"])
    authority = (
        _filegate_authority_path(projection, filegate["authority_root"])
        if "authority_root" in filegate
        else None
    )
    if "start_mode" in value:
        if (
            value["start_mode"] != "REGISTERED_FLAT"
            or value["checkpoint"] is not None
            or authority is None
        ):
            raise ValueError("N1_MAC_V2_REGISTERED_FLAT_BINDING_REQUIRED")
        checkpoint = None
    else:
        if not isinstance(value["checkpoint"], dict):
            raise ValueError("N1_MAC_V2_OCCUPIED_CHECKPOINT_REQUIRED")
        checkpoint = OccupiedCheckpoint(**value["checkpoint"])
        checkpoint.validate()
    return MacHostManifestV2(
        bounds,
        state_root,
        config,
        checkpoint,
        projection,
        filegate["revision"],
        authority,
    )


def _manifest_filegate_revision(manifest):
    authority = manifest.filegate_authority_root
    if authority is not None:
        if os.environ.get(ROOT_ENV) != str(authority):
            return None
    elif managed_filegate_configured_v1(manifest.filegate_path):
        return None
    return _filegate_revision(manifest.filegate_path)


def _require_cap24(config, bound, revision, *, now):
    current = inspect_selection_v1(
        productivity_root=config.cap24_productivity_root,
        repository_sha=revision,
        binding_epoch=datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    selection = current.selection
    if (
        selection.venue_native_id,
        selection.instrument_id,
        selection.selection_id,
        selection.integrity_digest,
        current.ranking.ranking_snapshot_id,
        current.ranking.integrity_digest,
        current.universe.snapshot_id,
    ) != (
        bound.venue_native_id,
        bound.instrument_id,
        bound.selection_id,
        bound.selection_integrity_digest,
        bound.ranking_snapshot_id,
        bound.ranking_integrity_digest,
        bound.universe_snapshot_id,
    ):
        raise ValueError("N1_MAC_V2_CAP24_BINDING_MISMATCH")


def _require_checkpoint(config, bound, proof_root, checkpoint, *, first_entry=False):
    owner_root = budget_owner_root_for_config_v1(config) / "owner"
    account = config.expected_account_identity
    rid = checkpoint.reservation_id
    snapshot = read_budget_revision_read_only_v1(
        owner_root,
        account_identity=account,
        sequence=checkpoint.budget_sequence,
        expected_digest=checkpoint.budget_head,
    )["state"]
    require_budget_head_read_only_v1(
        owner_root,
        account_identity=account,
        expected_digest=checkpoint.budget_head,
    )
    hold = next((row for row in snapshot["reservations"] if row["reservation_id"] == rid), None)
    if (
        hold is None
        or hold["state"] != "COMMITTED"
        or hold["slot_id"] != LANE
        or snapshot["lane_bindings"].get(LANE, {}).get("bound") != bound.to_dict()
        or hold["binding"]["bound"] != bound.to_dict()
    ):
        raise ValueError("N1_MAC_V2_STORE_HOLD_BINDING_MISMATCH")
    if (
        snapshot.get("offline_v2_opening_fills")
        or snapshot.get("slot_capital_allocation", {}).get("schema")
        != "live_slot_capital_allocation.v1"
    ):
        raise ValueError("N1_MAC_V2_ORIGINAL_LIVE_STORE_REQUIRED")
    lane_pair = build_s8_occupied_lane_pairs_v1(
        lane_state_root=config.lane_state_root, bound=bound
    )[LANE]
    cursor_root = Path(lane_pair[0].lane_state_root)
    payload = load_current_productive_sidestate_confirmation_cursor_v1(cursor_root)
    if current_productive_cursor_digest_v1(payload) != checkpoint.cursor_digest:
        raise ValueError("N1_MAC_V2_CURSOR_DIGEST_MISMATCH")
    cursor = parse_current_productive_sidestate_confirmation_cursor_v1(payload)
    scope = read_occupied_scope_mark_snapshot_v1(cursor_root)
    if (cursor.instrument_id, cursor.venue_native_id) != (
        bound.instrument_id,
        bound.venue_native_id,
    ) or (scope is not None and scope["mark"]["position_episode_id"] != checkpoint.episode_id):
        raise ValueError("N1_MAC_V2_CURSOR_EPISODE_MISMATCH")
    reversals = snapshot.get("live_net_reversal_bookings", {}).get(rid, [])
    if scope is None:
        # Before the first occupied Mark, only the original entry cursor
        # retained by the order plan can anchor the first booked position.
        link = snapshot.get("execution_links", {}).get(rid, {})
        parent = link.get("plan_origin", {}).get("core_cursor_source") or {}
        identity = link.get("identity") or {}
        if (
            reversals
            or parent.get("cursor_root") != str(cursor_root)
            or parent.get("source_cursor_digest") != checkpoint.cursor_digest
            or not parent.get("decision_id")
            or parent["decision_id"] != identity.get("canonical_decision_id")
        ):
            raise ValueError("N1_MAC_V2_CURSOR_EPISODE_MISMATCH")
        first_entry = True
    if reversals:
        if first_entry:
            raise ValueError("N1_MAC_V2_ORIGINAL_ENTRY_REQUIRED")
        last = reversals[-1]
        if (
            last["slot_id"] != LANE
            or last["reservation_id"] != rid
            or last["account"] != account
            or last["instrument_id"] != bound.instrument_id
            or last["native_id"] != bound.venue_native_id
            or last["selection_digest"] != bound.selection_integrity_digest
        ):
            raise ValueError("N1_MAC_V2_BOOKED_EPISODE_MISMATCH")
        if last["envelope_digest"] != checkpoint.episode_id:
            # Booking can commit before the next Mark publishes the successor.
            if (
                last["previous_episode_id"] != checkpoint.episode_id
                or scope["mark"].get("pending_reversal_episode_id") != checkpoint.episode_id
            ):
                raise ValueError("N1_MAC_V2_BOOKED_EPISODE_MISMATCH")
            retained, envelope = _read_retained_net_reversal_v1(lane_pair, scope)
            if (
                retained.old_reservation_id != rid
                or envelope.envelope_digest != last["envelope_digest"]
            ):
                raise ValueError("N1_MAC_V2_BOOKED_EPISODE_MISMATCH")
        require_booked_net_reversal_readback_v1(root=proof_root, booking=last)
    elif not any(
        source.identity.native_id == bound.venue_native_id
        and source.identity.execution_environment == "LIVE"
        and source.lane_binding.get("bound") == bound.to_dict()
        and source.identity.to_dict()
        == snapshot.get("execution_links", {}).get(rid, {}).get("identity")
        and source.reconciliation == snapshot["execution_links"][rid].get("reconciliation")
        and source.reconciliation.get("matched") is True
        and source.reconciliation.get("reservation_released") is False
        and source.reconciliation.get("decision", {}).get("reconciliation_complete") is True
        and (not first_entry or _confirmed_first_fill(source, bound))
        for source in find_authenticated_entry_sources_v1(
            root=proof_root,
            budget_owner_root=owner_root,
            account=account,
            reservation_id=rid,
            episode_id=checkpoint.episode_id,
        )
    ):
        raise ValueError("N1_MAC_V2_AUTHENTICATED_ENTRY_REQUIRED")
    return cursor.trading_epoch


def _confirmed_first_fill(source, bound):
    from src.ops.exit_policy_producer_binding_v1.authenticated_execution_entry_source_v1 import (
        _entry_anchors_v1,
    )

    identity = source.identity
    side = identity.selected_side.upper()
    if (
        (identity.slot_id, identity.instrument_id) != (LANE, bound.instrument_id)
        or side not in {"LONG", "SHORT"}
        or identity.decision_outcome.upper() != "ENTER_" + side
    ):
        return False
    _entry_anchors_v1(source, side=side.lower())
    return True


def _registered_attempt(manifest, request):
    writer = configured_filegate_writer_v1(manifest.filegate_path)
    if writer is None or writer.root != manifest.filegate_authority_root:
        raise ValueError("N1_MAC_V2_REGISTERED_FLAT_BINDING_REQUIRED")
    return writer.inspect_first_host_attempt_v1(
        state_root=manifest.state_root,
        bounds_digest=first_host_digest(asdict(manifest.bounds)),
        config=request["config"],
        native_id=request["bound"].venue_native_id,
        revision=manifest.filegate_revision,
    )


def _first_checkpoint(request, reservation):
    """Reconstruct from the current original stores for this attempt's reservation."""
    _require_digest(reservation)
    config, bound = request["config"], request["bound"]
    head = read_latest_budget_revision_read_only_v1(
        budget_owner_root_for_config_v1(config) / "owner",
        account_identity=config.expected_account_identity,
    )
    lane = build_s8_occupied_lane_pairs_v1(lane_state_root=config.lane_state_root, bound=bound)[
        LANE
    ][0]
    root = Path(lane.lane_state_root)
    cursor = load_current_productive_sidestate_confirmation_cursor_v1(root)
    link = head["state"].get("execution_links", {}).get(reservation, {})
    reconciliation = link.get("reconciliation") or {}
    if not reconciliation.get("matched") or cursor is None:
        return None
    checkpoint = OccupiedCheckpoint(
        reservation,
        reconciliation["identity_digest"],
        head["sequence"],
        head["digest"],
        current_productive_cursor_digest_v1(cursor),
    )
    checkpoint.validate()
    _require_checkpoint(
        config, bound, request["occupied_mark_proof_root"], checkpoint, first_entry=True
    )
    return checkpoint


def _booked_first_attempt(manifest, state, claim, request):
    if (
        state.get("first_host_claim") != claim
        or type(state.get("attempts")) is not int
        or state["attempts"] != 1
        or state.get("binding") != first_host_digest(asdict(manifest.bounds))
    ):
        raise ValueError("N1_MAC_V2_FIRST_ATTEMPT_RECEIPT_UNPROVEN")
    reservation = state.get("first_entry_reservation")
    if not reservation:
        return None
    checkpoint = _first_checkpoint(request, reservation)
    if checkpoint is None:
        return None
    path = manifest.state_root / "first_occupied_checkpoint_v2.json"
    payload = {"claim": claim, "binding": state["binding"], "checkpoint": asdict(checkpoint)}
    try:
        ManagedFilegateV1._publish_json(path, payload, create_only=True)
    except FileExistsError:
        if path.is_symlink() or json.loads(path.read_bytes()) != payload:
            raise ValueError("N1_MAC_V2_FIRST_CHECKPOINT_CHANGED")
    return asdict(checkpoint)


def preflight_mac_host_v2(manifest, *, clock=time.time):
    """Read one prospective deployment and report every available admission result."""
    blocks = {}
    now = clock()
    if now >= manifest.bounds.expires_at_unix:
        blocks["runtime_window"] = ["N1_MAC_V2_RUNTIME_WINDOW_EXPIRED"]
    approved, reasons = validate_bounded_continuous_run_owner_go_decision_v1(
        repo_root=REPO,
        baseline_origin_main_sha=manifest.bounds.repository_sha,
    )
    if not approved or not standing_continuous_run_authorized_v1(repo_root=REPO):
        blocks["owner_go"] = list(reasons or ("N1_MAC_V2_STANDING_POLICY_REQUIRED",))
    if _manifest_filegate_revision(manifest) != manifest.filegate_revision:
        blocks["filegate"] = ["N1_MAC_V2_FILEGATE_REVISION_UNPROVEN"]
    ledgers = run_governed_f1_m9_productive_runtime_threshold_consumer_wiring_continuation_v1(
        GovernedF1M9ThresholdConsumerWiringRequestV1(
            ledger_paths.resolve_canonical_f1_m9_productive_apply_ledger_paths_v1(repo_root=REPO),
            ledger_paths.resolve_canonical_f1_m9_threshold_value_authorization_ledger_paths_v1(
                repo_root=REPO
            ),
            REPO,
        )
    )
    if ledgers.status != "CONTINUATION_COMPLETE":
        blocks["f1_m9"] = list(ledgers.blocking_reasons or ("N1_MAC_V2_F1_M9_UNPROVEN",))
    cursor_epoch = None
    try:
        prepared = manifest.prepare_request(1, manifest.state_root / "attempts/1")
        if unattended_request_digest_v1(prepared) != manifest.bounds.runtime_config_digest:
            raise ValueError("N1_MAC_V2_REQUEST_DIGEST_MISMATCH")
    except (ValueError, RuntimeError, OSError) as exc:
        blocks["request"] = [str(exc)]
    else:
        request = prepared.request
        config = request["config"]
        bound = request["bound"]
        try:
            _require_cap24(config, bound, manifest.bounds.repository_sha, now=now)
        except (ValueError, RuntimeError, OSError) as exc:
            blocks["cap24"] = [str(exc)]
        try:
            if manifest.checkpoint is None:
                _registered_attempt(manifest, request)
            else:
                cursor_epoch = _require_checkpoint(
                    config, bound, request["occupied_mark_proof_root"], manifest.checkpoint
                )
        except (ValueError, KeyError, OSError, sqlite3.Error) as exc:
            blocks["checkpoint"] = [str(exc)]
    return {
        "ok": not blocks,
        "blockers": blocks,
        "cursor_epoch": cursor_epoch,
        "revision": manifest.bounds.repository_sha,
        "f1_m9": ledgers.to_dict(),
        "runtime_ports_opened": False,
        "external_effect_authorized": False,
    }


def _first_r03_context(manifest, clock):
    writer = configured_filegate_writer_v1(manifest.filegate_path)
    if (
        manifest.checkpoint is not None
        or clock() >= manifest.bounds.expires_at_unix
        or writer is None
        or writer.root != manifest.filegate_authority_root
    ):
        raise ValueError("N1_MAC_V2_REGISTERED_FLAT_BINDING_REQUIRED")
    stop = writer.inspect_stop_v1()
    registration = writer.first_host_registration_v1()
    prepared = manifest.prepare_request(1, manifest.state_root / "attempts/1")
    config = prepared.request["config"]
    bound = prepared.request["bound"]
    if (
        not registration
        or registration["registration_id"] != stop["stop_id"]
        or stop["causes"] != ["R03"]
        or stop["generation"] != 1
        or registration["bounds_digest"] != first_host_digest(asdict(manifest.bounds))
        or registration["state_root"] != str(manifest.state_root)
        or unattended_request_digest_v1(prepared) != manifest.bounds.runtime_config_digest
        or stop["scope"]["host"] != str(budget_owner_root_for_config_v1(config))
        or stop["scope"]["account"] != config.expected_account_identity
        or stop["scope"]["instruments"] != [bound.venue_native_id]
    ):
        raise ValueError("FIRST_R03_DEPLOYMENT_MISMATCH")
    return writer, stop, bound


def _first_r03_source(stop):
    from uuid import uuid4
    from src.ops.okx_eea_private_account_state_runtime_v1.k1_source_v1 import (
        FUTURES_INVENTORY_REQUEST_COUNT,
        open_k1_account_observation_source_v1,
    )

    return open_k1_account_observation_source_v1(
        expected_account_identity=stop["scope"]["account"],
        session_id=uuid4().hex,
        max_request_count=FUTURES_INVENTORY_REQUEST_COUNT,
        account_inventory_guard=True,
        inventory_inst_type="FUTURES",
    )


def _capture_first_portfolio(manifest, clock):
    from src.ops.productive_reconciliation_runtime_binding_v1.first_r03_portfolio_v1 import (
        capture_first_r03_portfolio_v1,
    )

    writer, stop, bound = _first_r03_context(manifest, clock)
    from src.ops.n1_first_r03_successor_v1 import original_portfolio_record
    from src.ops.productive_reconciliation_runtime_binding_v1.first_r03_portfolio_v1 import (
        require_first_portfolio,
    )
    from src.ops.productive_reconciliation_runtime_binding_v1.persistence_v1 import (
        read_verified_portfolio_v1,
    )

    record = original_portfolio_record(writer, manifest.bounds.repository_sha, stop)
    if record:
        with writer.first_r03_portfolio_commit_v1(stop):
            portfolio_root = Path(stop["scope"]["host"]) / "reconciliation"
            portfolio, digest = read_verified_portfolio_v1(
                record["origin_revision"], portfolio_root
            )
            evidence = require_first_portfolio(
                portfolio_root, stop, portfolio, record["origin_revision"]
            )
            if (evidence["post_state_digest"], digest) != (
                record["portfolio"],
                record["portfolio_manifest"],
            ):
                raise ValueError("FIRST_R03_SUCCESSOR_PORTFOLIO_CHANGED")
            return {"ok": True, "portfolio_digest": portfolio.digest(), "service_activated": False}
    with _first_r03_source(stop) as source:
        evidence = capture_first_r03_portfolio_v1(
            writer=writer,
            source=source,
            instrument_id=bound.instrument_id,
            repository_sha=manifest.bounds.repository_sha,
        )
    return {
        "ok": True,
        "portfolio_digest": evidence["post_state_digest"],
        "service_activated": False,
    }


def _publish_first_account(manifest, clock, proof_root, seed_path):
    from contextlib import closing
    from src.ops.managed_account_recovery_v1 import attest_managed_stopped_account_v1
    from src.ops.managed_fault_recovery_v1 import (
        _read_managed_signing_key,
        publish_managed_owner_proof_v1,
    )
    from src.ops.n1_first_host_v1 import require_initial_sources
    from src.ops.portfolio_capital_reservation_budget_v1.host_v1 import PortfolioBudgetHostV1

    if proof_root is None or seed_path is None:
        raise ValueError("FIRST_R03_ACCOUNT_PUBLISHER_INPUTS_REQUIRED")
    writer, stop, bound = _first_r03_context(manifest, clock)
    registration = writer.first_host_registration_v1()
    require_initial_sources(registration, stop["scope"])
    host_root = Path(stop["scope"]["host"])
    reserved = (
        manifest.state_root,
        Path(registration["lane_root"]),
        Path(registration["lock_root"]),
        host_root.parent,
        writer.root,
        writer.state_path.parent,
    )
    if any(proof_root.is_relative_to(path) or path.is_relative_to(proof_root) for path in reserved):
        raise ValueError("FIRST_R03_ACCOUNT_PROOF_ROOT_OVERLAP")
    key = _read_managed_signing_key(seed_path)
    with (
        _first_r03_source(stop) as source,
        closing(
            PortfolioBudgetHostV1(
                root=host_root,
                private_rest_fetch=source,
                repository_sha=manifest.bounds.repository_sha,
                session_id=source.session_id,
                expected_account_identity=stop["scope"]["account"],
                reconciliation_transport=source.transport._transport,
                execution_incident_state_path=writer.state_path,
            )
        ) as host,
    ):
        proof = attest_managed_stopped_account_v1(
            writer=writer,
            stop=stop,
            host=host,
            bindings={LANE: bound},
            transport_scope=host_root.parent,
            key=key,
        )
    with writer.first_r03_portfolio_commit_v1(stop):
        if clock() >= manifest.bounds.expires_at_unix:
            raise ValueError("FIRST_R03_DEPLOYMENT_EXPIRED")
        writer.validate_owner_publication_v1(proof=proof, stop=stop, role="ACCOUNT")
        publish_managed_owner_proof_v1(root=proof_root, proof=proof)
    return {
        "ok": True,
        "stop_id": stop["stop_id"],
        "generation": stop["generation"],
        "role": "ACCOUNT",
        "service_activated": False,
    }


def mac_host_service_v2(
    *,
    action,
    manifest_path,
    output_path=None,
    clock=time.time,
    proof_root=None,
    account_seed_path=None,
):
    manifest = load_mac_host_manifest_v2(manifest_path)
    if action == "publish-first-account":
        return _publish_first_account(manifest, clock, proof_root, account_seed_path)
    if action == "capture-first-portfolio":
        return _capture_first_portfolio(manifest, clock)
    if action == "prepare":
        if output_path is None:
            raise ValueError("N1_MAC_V2_PLIST_OUTPUT_REQUIRED")
        environment = {"PEAK_KILL_SWITCH_STATE_PATH": str(manifest.filegate_path)}
        if manifest.filegate_authority_root is not None:
            environment[ROOT_ENV] = str(manifest.filegate_authority_root)
        payload = {
            "Label": LABEL,
            "ProgramArguments": [
                str(REPO / "scripts/pt"),
                "-m",
                "src.ops.n1_mac_host_service_v2",
                "run",
                "--manifest",
                str(manifest_path),
            ],
            "WorkingDirectory": str(REPO),
            "RunAtLoad": False,
            "KeepAlive": False,
            "Umask": 0o077,
            "EnvironmentVariables": environment,
        }
        with _canonical_path(output_path).open("xb") as target:
            plistlib.dump(payload, target)
        return {"ok": True, "plist_path": str(output_path), "service_activated": False}
    if action not in {"validate", "run"}:
        raise ValueError("N1_MAC_V2_ACTION_INVALID")
    from src.ops.n1_first_r03_successor_v1 import registered_owner_scope

    with registered_owner_scope(
        manifest, REPO, load_bounded_continuous_run_owner_go_decision_v1(repo_root=REPO)
    ):
        return _validated_dispatch(action, manifest, clock)


def _validated_dispatch(action, manifest, clock):
    checks = preflight_mac_host_v2(manifest, clock=clock)
    if action == "validate" or not checks["ok"]:
        return checks
    first_request = True

    def prepare_request(attempt, evidence):
        nonlocal first_request
        if _manifest_filegate_revision(manifest) != manifest.filegate_revision:
            raise ValueError("N1_MAC_V2_FILEGATE_REVISION_UNPROVEN")
        prepared = manifest.prepare_request(attempt, evidence)
        if first_request:
            request = prepared.request
            _require_cap24(
                request["config"], request["bound"], manifest.bounds.repository_sha, now=clock()
            )
            if manifest.checkpoint is None:
                if _registered_attempt(manifest, request) is not None:
                    raise ValueError("N1_FIRST_HOST_ALREADY_CLAIMED")
            else:
                _require_checkpoint(
                    request["config"],
                    request["bound"],
                    request["occupied_mark_proof_root"],
                    manifest.checkpoint,
                )
            first_request = False
        return prepared

    if manifest.checkpoint is None:
        request = manifest.prepare_request(1, manifest.state_root / "attempts/1").request
        claim = _registered_attempt(manifest, request)
        if claim is None:
            state = run_unattended_n1_host_v1(
                bounds=manifest.bounds,
                state_root=manifest.state_root,
                request_factory=prepare_request,
                clock=clock,
            )
            claim = _registered_attempt(manifest, request)
        else:
            receipt = manifest.state_root / "host_restart_state_v1.json"
            if not receipt.is_file() or receipt.is_symlink():
                raise ValueError("N1_MAC_V2_FIRST_ATTEMPT_RECEIPT_UNPROVEN")
            state = json.loads(receipt.read_bytes())
        checkpoint = _booked_first_attempt(manifest, state, claim, request) if claim else None
        return {
            "ok": state["status"] == "COMPLETED",
            "host_state": state,
            "occupied_checkpoint": checkpoint,
            "external_effect_authorized": False,
        }
    state = run_occupied_n1_net_reversal_host_v2(
        bounds=manifest.bounds,
        state_root=manifest.state_root,
        request_factory=prepare_request,
        clock=clock,
    )
    return {
        "ok": state["status"] in {"COMPLETED", "BOUNDS_EXHAUSTED", "STOPPED"},
        "host_state": state,
        "external_effect_authorized": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=("prepare", "validate", "run", "capture-first-portfolio", "publish-first-account"),
    )
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output-path", type=Path)
    parser.add_argument("--proof-root", type=Path)
    parser.add_argument("--account-seed-path", type=Path)
    args = parser.parse_args()
    try:
        result = mac_host_service_v2(
            action=args.action,
            manifest_path=args.manifest,
            output_path=args.output_path,
            proof_root=args.proof_root,
            account_seed_path=args.account_seed_path,
        )
    except (OSError, TypeError, ValueError, RuntimeError) as exc:
        result = {"ok": False, "error": str(exc), "service_activated": False}
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 75


if __name__ == "__main__":
    raise SystemExit(main())
