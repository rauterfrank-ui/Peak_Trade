"""Read the N5 assignment and Cap24 selection for an isolated Shadow entry."""

import json
from datetime import datetime
from decimal import Decimal, DecimalException
from hashlib import sha256
from pathlib import Path

from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    require_i17_shadow_instrument_v1,
)
from src.ops.ranked_slot_run_source_v1 import (
    read_ranked_run_slot_v1,
    read_shadow_entry_admission_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.constants_v1 import (
    BINDING_RESULT_FILENAME,
    CAPABILITY_ID,
    EVIDENCE_FILENAME,
    MANIFEST_FILENAME,
    OWNER,
    SCHEMA_VERSION,
)
from src.ops.soph_slot_cap24_v1 import _active_binding


def inspect_ranked_shadow_entry_selection_v1(config_path, *, now, session_id=None, assignment=None):
    config = json.loads(Path(config_path).read_bytes())
    current, admission = _selection_context(config, session_id, assignment)
    return _inspect(config, now, current, admission)


def _selection_context(config, session_id, assignment):
    current = read_ranked_run_slot_v1(config)
    if current.global_assignment:
        instrument = current.instrument
        if current.lane_id not in ("LANE_1", "LANE_4") or instrument.instrument_type not in (
            "SWAP",
            "FUTURES",
        ):
            raise ValueError("SHADOW_ENTRY_SESSION_SCOPE_MISMATCH")
        identity = (
            current.lane_id,
            instrument.canonical_instrument_id,
            instrument.venue_native_inst_id,
        )
    else:
        scope = require_i17_shadow_instrument_v1((config["native_instrument_id"],))
        if scope.instrument_type != "SWAP":
            raise ValueError("SHADOW_ENTRY_SESSION_SCOPE_MISMATCH")
        identity = (scope.lane_id, scope.canonical_id, scope.native_id)
    if (
        (config["lane"], config["canonical_instrument_id"], config["native_instrument_id"])
        != identity
        or config["surface"] != "SHADOW"
        or not config["session_id"]
        or (session_id is not None and config["session_id"] != session_id)
    ):
        raise ValueError("SHADOW_ENTRY_SESSION_SCOPE_MISMATCH")
    if assignment is not None and (
        assignment.reference() != current.reference()
        or assignment.prepared_slot4_session != current.prepared_slot4_session
    ):
        raise ValueError("SHADOW_ENTRY_N5_ASSIGNMENT_CHANGED")
    return current, read_shadow_entry_admission_v1(config, current)


def ranked_selection_not_yet_observed_v1(current, admission, now):
    selected_at = [
        datetime.fromisoformat(slot.selection.selected_at_wall_time.replace("Z", "+00:00"))
        for slot in (current, admission)
    ]
    return any(timestamp.timestamp() > now for timestamp in selected_at)


def _inspect(config, now, current, admission, *, include_bound=False):
    ref = current.reference()
    blockers = []
    try:
        admission.require_current_v1(now)
    except ValueError as exc:
        blockers.append(str(exc))
    source = config.get("shadow_cap24")
    result = dict(
        session_id=config["session_id"],
        n5_assignment=ref,
        entry_admission=admission.reference(),
        cap24_evidence_sha256=None,
        blockers=blockers,
    )
    if source is None:
        blockers.append("SHADOW_ENTRY_CAP24_MISSING")
        return result
    try:
        root = Path(source["root"])
        if not root.is_absolute() or root != root.resolve():
            raise ValueError("SHADOW_ENTRY_CAP24_ROOT")
        manifest = (root / MANIFEST_FILENAME).read_bytes()
        files = {k: (root / k).read_bytes() for k in (EVIDENCE_FILENAME, BINDING_RESULT_FILENAME)}
        hashes = {k: sha256(v).hexdigest() for k, v in files.items()}
        if (
            set(manifest.decode().splitlines())
            != {f"{digest}  {name}" for name, digest in hashes.items()}
            or hashes[EVIDENCE_FILENAME] != source["evidence_sha256"]
            or manifest != (root / MANIFEST_FILENAME).read_bytes()
        ):
            raise ValueError("SHADOW_ENTRY_CAP24_MANIFEST_MISMATCH")
        evidence, receipt = (
            json.loads(files[k]) for k in (EVIDENCE_FILENAME, BINDING_RESULT_FILENAME)
        )
        gate = receipt["gate"]
        if (
            canonical_digest_v1(receipt) != source["result_digest"]
            or (receipt["session_id"], receipt["lane"], receipt["n5_assignment"])
            != (config["session_id"], current.lane_id, ref)
            or receipt.get("entry_admission", ref) != admission.reference()
            or gate["evidence"] != evidence
            or (
                evidence["owner"],
                evidence["capability_id"],
                evidence["schema_version"],
                evidence["repository_sha"],
            )
            != (OWNER, CAPABILITY_ID, SCHEMA_VERSION, admission.selection.repository_sha)
            or not all(gate[k] is True for k in ("ok", "alpha_enabled", "new_alpha_allowed"))
            or gate["hard_stop"] is not False
        ):
            raise ValueError("SHADOW_ENTRY_CAP24_SCOPE_MISMATCH")
        bound = _active_binding(gate, evidence)
        if (bound.selected_future_count, bound.max_positions_effective) != (1, 1):
            raise ValueError("SHADOW_ENTRY_SINGLE_POSITION_REQUIRED")
        admission.require_binding_v1(bound)
        result["cap24_evidence_sha256"] = hashes[EVIDENCE_FILENAME]
        if include_bound:
            result["bound"] = bound
    except (OSError, KeyError, TypeError, ValueError) as exc:
        blockers.append(f"SHADOW_ENTRY_CAP24_INVALID:{exc}")
    return result


def observe_ranked_shadow_positions_v1(state, assignment, *, session_id, now):
    """Read the Shadow owner's base quantities and express positions in native contracts."""
    if (state.session_id, state.instrument_id, state.venue_instrument_id) != (
        session_id,
        assignment.instrument.canonical_instrument_id,
        assignment.instrument.venue_native_inst_id,
    ):
        raise ValueError("SHADOW_PORTFOLIO_SCOPE_MISMATCH")
    return ranked_shadow_positions_from_snapshot_v1(
        state.portfolio.snapshot(),
        assignment,
        session_id=session_id,
        now=now,
        entry_budget=getattr(state, "ranked_confirmed_entry_budget", None),
    )


def ranked_shadow_positions_from_snapshot_v1(
    snapshot, assignment, *, session_id, now, entry_budget=None
):
    from src.ops.productive_reconciliation_runtime_binding_v1 import (
        PortfolioTruthSnapshotV1,
        PositionTruthV1,
    )

    instrument = assignment.instrument
    if getattr(assignment, "global_assignment", False):
        if assignment.lane_id not in ("LANE_1", "LANE_4") or instrument.instrument_type not in (
            "SWAP",
            "FUTURES",
        ):
            raise ValueError("SHADOW_PORTFOLIO_SCOPE_MISMATCH")
    else:
        scope = require_i17_shadow_instrument_v1((instrument.venue_native_inst_id,))
        if (
            assignment.lane_id != scope.lane_id
            or instrument.canonical_instrument_id != scope.canonical_id
            or scope.instrument_type != "SWAP"
        ):
            raise ValueError("SHADOW_PORTFOLIO_SCOPE_MISMATCH")
    if snapshot["orders_submitted"] is not False or snapshot["broker_writes"] is not False:
        raise ValueError("SHADOW_PORTFOLIO_ORIGINAL_REQUIRED")
    rows = snapshot["state"]["positions"]
    if not isinstance(rows, dict):
        raise ValueError("SHADOW_PORTFOLIO_POSITIONS_REQUIRED")
    source = f"SHADOW:{session_id}:{assignment.lane_id}:{canonical_digest_v1(snapshot)}"
    positions = []
    for name, row in rows.items():
        if (name, row["instrument_id"], instrument.contract_value_currency) != (
            instrument.canonical_instrument_id,
            instrument.canonical_instrument_id,
            instrument.base_currency,
        ):
            raise ValueError("SHADOW_POSITION_INSTRUMENT_OR_UNIT_MISMATCH")
        try:
            size, lot, base = map(
                Decimal, (instrument.contract_value, instrument.lot_size, row["quantity"])
            )
            if getattr(assignment, "global_assignment", False) and base:
                if (
                    not entry_budget
                    or entry_budget["n5_assignment"] != assignment.reference()
                    or entry_budget["session_id"] != session_id
                ):
                    raise ValueError("SHADOW_POSITION_NATIVE_CONTRACT_BINDING_MISSING")
                size = Decimal(entry_budget["base_per_contract"])
            if not all(n.is_finite() for n in (size, lot, base)) or min(size, lot) <= 0:
                raise ValueError("SHADOW_POSITION_CONTRACT_UNIT")
            if base % (size * lot):
                raise ValueError("SHADOW_POSITION_OFF_NATIVE_GRID")
            positions.append(
                PositionTruthV1.from_signed(
                    instrument_id=name,
                    signed_quantity=base / size,
                    source_id=source,
                    event_time_unix=now,
                    wall_time_unix=now,
                )
            )
        except DecimalException as exc:
            raise ValueError("SHADOW_POSITION_CONTRACT_UNIT") from exc
    return PortfolioTruthSnapshotV1(
        positions=tuple(positions),
        source_id=source,
        event_time_unix=now,
        wall_time_unix=now,
    )


def resolve_ranked_shadow_entry_selection_v1(
    config_path, *, session_id, assignment, state, market, decision_id, clock, reconciliation_root
):
    """Check the actual analytical position before Cap24. This grants no sizing or fill."""
    from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
        _fresh,
        _one,
    )
    from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
        classify_live_mark_price_freshness_v1,
    )
    from src.ops.single_selected_future_runtime_binding_v1.binding_gate_v1 import (
        run_single_selected_future_runtime_binding_gate_v1,
    )
    from src.ops.single_selected_future_runtime_binding_v1.persistence_v1 import (
        persist_binding_evidence_atomic_v1,
    )

    config = json.loads(Path(config_path).read_bytes())
    now = clock()
    current, admission = _selection_context(config, session_id, assignment)
    result = _inspect(config, now, current, admission)
    if ranked_selection_not_yet_observed_v1(current, admission, now):
        return dict(result, blockers=["SHADOW_ENTRY_SELECTION_NOT_YET_OBSERVED"]), None
    if result["blockers"] and result["blockers"] != ["SHADOW_ENTRY_CAP24_MISSING"]:
        return result, None
    observed = observe_ranked_shadow_positions_v1(state, admission, session_id=session_id, now=now)
    if any(p.signed_quantity != 0 for p in observed.positions):
        return dict(result, blockers=["SHADOW_FIRST_PURCHASE_REQUIRES_FLAT_SLOT"]), None
    if not result["blockers"]:
        return dict(result, shadow_cap24=config["shadow_cap24"], configured_cap24=True), admission
    source = config.get("shadow_entry_admission") or config["n5_source"]
    native = admission.instrument.venue_native_inst_id
    response = market.source_observations["mark"]
    row = _one(response.payload, native)
    original = (market.receipt_path.parent / "mark.json").read_bytes()
    mark_receipt = json.loads(market.receipt_path.read_bytes())["mark"]
    checksum = sha256(original).hexdigest()
    from src.ops.ranked_shadow_ws_v1 import Push, MARK, current_stream, verify_push

    if isinstance(response, Push):
        stream = current_stream()
        source_ok = (
            stream is not None
            and stream.matches(assignment, session_id)
            and stream.bound.session == session_id
            and assignment.reference() == mark_receipt["assignment"]
            and stream.receipt(response) == mark_receipt
            and response.received == market.mark_acquired_unix
            and verify_push(
                mark_receipt, original, MARK, native, session_id, lane=assignment.lane_id
            )
            == row
        )
    else:
        source_ok = (
            response.status == 200
            and response.payload.get("code") == "0"
            and (response.path, mark_receipt)
            == (
                "/api/v5/public/mark-price",
                dict(
                    path=response.path,
                    query={"instId": native, "instType": admission.instrument.instrument_type},
                    sha256=checksum,
                    received_at_unix=market.mark_acquired_unix,
                ),
            )
        )
    if (
        not decision_id
        or (market.canonical_id, market.native_id) != (state.instrument_id, native)
        or original != response.body
        or json.loads(original) != response.payload
        or not source_ok
        or row.get("instType") != admission.instrument.instrument_type
        or float(row["markPx"]) != market.mark
        or not market.mark > 0
        or int(row["ts"]) / 1000 != market.market_event_unix
        or checksum != market.source_hashes["mark"]
        or admission.selection_root is None
    ):
        raise ValueError("SHADOW_ENTRY_ORIGINAL_MARK_REQUIRED")
    _fresh(row, market.mark_acquired_unix, now, classify_live_mark_price_freshness_v1)
    root = market.receipt_path.parent / "cap24"
    root.mkdir(exist_ok=False)
    gate = run_single_selected_future_runtime_binding_gate_v1(
        selection_state_root=admission.selection_root,
        ranking_state_root=Path(source["ranking_root"]),
        universe_state_root=Path(source["universe_root"]),
        repository_sha=admission.selection.repository_sha,
        session_id=session_id,
        now_unix=now,
        reconciliation_state_root=reconciliation_root,
        observed_portfolio=observed,
        expected_selection_integrity_digest=admission.selection.integrity_digest,
        mark_price_by_native_id={native: row["markPx"]},
    )
    evidence = gate.evidence.to_dict()
    if not current.global_assignment and native == "PIEVERSE-USDT-SWAP":
        from src.ops.ranked_shadow_slot4_rotation_v1 import retain_slot4_observation_v1

        retain_slot4_observation_v1(state, current, observed, "entry")
    receipt = dict(
        session_id=session_id,
        lane=assignment.lane_id,
        decision_id=decision_id,
        n5_assignment=assignment.reference(),
        entry_admission=admission.reference(),
        observed_portfolio=observed.to_dict(),
        mark_sha256=market.source_hashes["mark"],
        gate=gate.to_dict(),
    )
    persist_binding_evidence_atomic_v1(evidence_root=root, evidence=evidence, result=receipt)
    pointer = dict(
        root=str(root),
        evidence_sha256=sha256((root / EVIDENCE_FILENAME).read_bytes()).hexdigest(),
        result_digest=canonical_digest_v1(receipt),
    )
    if json.loads(Path(config_path).read_bytes()) != config:
        raise ValueError("SHADOW_ENTRY_CONFIG_CHANGED")
    if not gate.ok or not gate.alpha_enabled or gate.hard_stop:
        return dict(
            result,
            blockers=list(gate.blockers) or ["SHADOW_ENTRY_CAP24_DENIED"],
            shadow_cap24=pointer,
        ), None
    current, admission = _selection_context(config, session_id, assignment)
    checked = _inspect(dict(config, shadow_cap24=pointer), clock(), current, admission)
    return dict(checked, shadow_cap24=pointer), (None if checked["blockers"] else admission)


def read_ranked_entry_bound_v1(path, assignment, admission, selection, now):
    """Read the validated bound object from the same Cap24 bytes used by the gate."""
    config = json.loads(Path(path).read_bytes())
    current, selected = _selection_context(config, selection["session_id"], assignment)
    pointer = selection["shadow_cap24"]
    if (
        selected != admission
        or selection["n5_assignment"] != current.reference()
        or selection["entry_admission"] != selected.reference()
        or config.get("shadow_cap24") != (pointer if selection.get("configured_cap24") else None)
    ):
        raise ValueError("SHADOW_FIRST_PURCHASE_SELECTION_CHANGED")
    checked = _inspect(
        dict(config, shadow_cap24=pointer), now, current, selected, include_bound=True
    )
    if (
        checked["blockers"]
        or checked["cap24_evidence_sha256"] != selection["cap24_evidence_sha256"]
    ):
        raise ValueError("SHADOW_FIRST_PURCHASE_CAP24_CHANGED")
    return checked["bound"]
