"""Read the unique completed REST observation for a prepared Shadow 4 session."""

from hashlib import sha256
import json
from pathlib import Path
import re

from .journal import DURATION, require


def _bytes(path):
    require(
        path.resolve() == path and path.is_file() and path.stat().st_nlink == 1,
        "SLOT4_RESTART_UNSAFE_FILE",
    )
    return path.read_bytes()


def _read(path):
    return json.loads(_bytes(path))


def _exists(path):
    return path.is_symlink() or path.exists()


def independent_measurement(evidence, session, slot):
    """Read the sealed independent clock and both original booking ledgers."""
    from src.ops.independent_shadow_clock_v1 import MAXIMUM, MEASURE, SEARCH, scope

    timing = _read(evidence / "planned_actual_timestamps.json")
    if timing.get("planned_duration_seconds") != MAXIMUM:
        require(not _exists(evidence / "shadow-measurement.json"), "SHADOW_UNEXPECTED_MEASUREMENT")
        return None
    require(
        scope(session) and slot in (1, 4) and session.startswith(f"pt-s{slot}-"),
        "SHADOW_CLOCK_SCOPE",
    )
    pins = _read(evidence / "integrity_manifest.json")["digests"]

    def sealed(name):
        raw = _bytes(evidence / name)
        require(sha256(raw).hexdigest() == pins[name], "SHADOW_CLOCK_UNSEALED")
        return raw

    require(json.loads(sealed("planned_actual_timestamps.json")) == timing, "SHADOW_CLOCK_CHANGED")
    row = json.loads(sealed("shadow-measurement.json"))
    start = timing["started_wall"]
    require(
        row["session"] == session
        and row["lane"] == f"LANE_{slot}"
        and row["search_started"] == start
        and start + MAXIMUM <= timing["expires_at"]
        and row["authority"] == "NONE",
        "SHADOW_CLOCK_CHANGED",
    )
    ledger = sealed("bridge_fill_ledger.jsonl")
    require(ledger == sealed("simulated_fills.jsonl"), "SHADOW_BOOKING_CHANGED")
    if not ledger:
        require(
            row["status"] == "SEARCH_ENDED_NO_FILL"
            and row["first_booking"] is None
            and row["elapsed"] == 0
            and row["deadline"] == start + SEARCH
            and not _exists(evidence / "first-shadow-booking.json"),
            "SHADOW_UNPROVEN_SEARCH",
        )
    else:
        first = json.loads(sealed("first-shadow-booking.json"))
        require(
            first == row["first_booking"]
            and first["session"] == session
            and first["lane"] == row["lane"]
            and first["fill"] == json.loads(ledger.splitlines()[0])["fill_id"]
            and first["authority"] == "NONE"
            and first["decision"]
            and start <= first["at"] < start + SEARCH
            and row["deadline"] == first["at"] + MEASURE
            and row["elapsed"] == MEASURE
            and row["status"] == "TWO_HOURS_FROM_FILL",
            "SHADOW_FIRST_BOOKING_NOT_PROVEN",
        )
    return row


def shadow_end(evidence, session, slot):
    """Read the recorded monotonic outages from the verified observation."""
    timing = _read(evidence / "planned_actual_timestamps.json")
    from src.ops.independent_shadow_clock_v1 import MAXIMUM

    if timing.get("planned_duration_seconds") == MAXIMUM:
        row = independent_measurement(evidence, session, slot)
        require(row["status"] == "TWO_HOURS_FROM_FILL", "SHADOW_NO_MEASURED_TRADE")
        return row["deadline"]
    started = timing["started_wall"]
    end = started + DURATION
    path = evidence / "connectivity_events.jsonl"
    if not _exists(path):
        return end
    raw = _bytes(path)
    last = 0
    elapsed = DURATION
    for line in raw.splitlines():
        event = json.loads(line)
        if event.get("event") != "scheduled_shadow_resume":
            continue
        a, b = event["interrupted_mono"], event["resumed_mono"]
        elapsed += b - a
        require(
            event["session_id"] == session
            and event["lane_id"] == f"LANE_{slot}"
            and last <= a <= b
            and end <= event["session_end"] <= timing["expires_at"]
            and abs(started + elapsed - event["session_end"]) < 1e-6,
            "SHADOW_CLOCK_CHANGED",
        )
        end, last = event["session_end"], b
    if elapsed > DURATION:
        require(
            _read(evidence / "integrity_manifest.json")["digests"][path.name]
            == sha256(raw).hexdigest(),
            "SHADOW_CLOCK_UNSEALED",
        )
    return end


def _grant(folder):
    from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.authorization_artifact_v2 import (
        parse_authorization_artifact_v2,
    )
    from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.integrity_v1 import (
        verify_integrity_digest,
    )
    from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.preregistration_contract_v1 import (
        parse_preregistration_contract_v1,
    )

    pre = parse_preregistration_contract_v1(_read(folder / "prereg.json"))
    used = _read(folder / "authorization_consumption_record.json")
    grant = parse_authorization_artifact_v2(_read(folder / "authorization_artifact.json"))
    record = _read(folder / "authorization_consumption.json")
    cid = used["consumption_id"]
    require(re.fullmatch(r"cons_[0-9a-f]{24}", cid), "SLOT4_RESTART_CONSUMPTION_ID")
    audit = _read(folder / "authorization_consumptions_v1" / (cid + ".json"))
    verify_integrity_digest(audit)
    require(
        grant.state.value == record["status"] == "CONSUMED"
        and record["consumed"] is True
        and record["productive_authorization"] is True
        and record["forced_wiring_fixture"] is False
        and record["session_id"] == pre.session_id
        and record["authorization_id"] == grant.authorization_id
        and record["confirm_token_fingerprint"]
        == grant.confirm_token_fingerprint
        == used["confirm_token_fingerprint"]
        == audit["confirm_token_fingerprint"]
        and grant.integrity_digest == audit["authorization_digest_after"]
        and grant.consumption_id == audit["consumption_id"] == cid
        and grant.authorization_id == used["authorization_id"] == audit["authorization_id"]
        and grant.preregistration_id
        == audit["preregistration_id"]
        == used["session_id"]
        == pre.session_id
        and grant.preregistration_digest
        == audit["preregistration_digest"]
        == used["scope_digest"]
        == pre.scope_digest()
        and grant.repository_sha
        == audit["repository_sha"]
        == used["expected_repository_sha"]
        == pre.expected_repository_sha
        and grant.consumed_at == audit["consumed_at"] == used["consumed_at"]
        and pre.earliest_start <= grant.consumed_at < min(grant.expires_at, pre.expires_at)
        and pre.evidence_root == str(folder)
        and pre.planned_duration_seconds == used["authorized_duration_seconds"] == DURATION
        and pre.no_orders
        and pre.no_live
        and pre.no_testnet
        and not pre.fixture_non_authoritative,
        "SLOT4_RESTART_GRANT_CHANGED",
    )
    return pre, grant, audit["authorization_digest_before"]


def _check_grants(original, process, link):
    from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_preregistration_producer_v1 import (
        RESTART_COMPONENT_PREFIX,
    )

    pre, first, _ = _grant(original)
    post, second, before = _grant(process)
    deadline = min(
        pre.expires_at,
        first.consumed_at + DURATION,
        second.expires_at,
        post.expires_at,
        second.consumed_at + DURATION,
    )
    require(
        [c for c in pre.strategy_component_identities if c.startswith(RESTART_COMPONENT_PREFIX)]
        == [RESTART_COMPONENT_PREFIX + before]
        and first.confirm_token_fingerprint != second.confirm_token_fingerprint
        and first.repository_sha == second.repository_sha
        and pre.instrument_allowlist == post.instrument_allowlist
        and (pre.operator_identity, pre.approval_identity)
        == (post.operator_identity, post.approval_identity)
        and first.authorization_id != second.authorization_id == link["authorization_id"]
        and first.consumption_id != second.consumption_id == link["consumption_id"]
        and pre.session_id
        == link["original_session"]
        != post.session_id
        == link["successor_session_id"]
        and second.created_at <= first.consumed_at <= second.consumed_at < deadline
        and deadline == link["original_deadline"],
        "SLOT4_RESTART_GRANT_MISMATCH",
    )


def _continuation(root, original, process, manifest_digest):
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
        verify_wallclock_evidence_bundle_v1,
    )
    from src.ops.ranked_shadow_slot4_scope_recovery_v1 import (
        logical_cycle,
        position_prefix,
        restart_originals,
        successor_profile,
    )
    from src.ops.ranked_slot_run_source_v1 import read_ranked_run_slot_v1

    # Derive the only admissible location locally. Never follow a path supplied by a link.
    segment = process / "observation/evidence"
    require(
        not any(
            _exists(original / name)
            for name in (
                "shutdown_reason.json",
                "terminal_verdict.json",
                "integrity_manifest.json",
                "evidence_manifest.sha256",
            )
        )
        and not _bytes(original / "killstate_events.jsonl")
        and not _exists(segment / "shadow_restart_successor.json"),
        "SLOT4_RESTART_AMBIGUOUS",
    )
    link = _read(original / "shadow_restart_successor.json")
    prep = _read(original / "ranked_shadow_restart_preparation_v1.json")
    require(
        link == _read(segment / "slot4_restart_origin.json")
        and link["observation_root"] == str(segment)
        and link["original_session"] == prep["session_id"] == root.name
        and prep["schema"] == "slot4_occupied_restart_v1"
        and prep["runtime_authorization_effect"] == "NONE"
        and sha256(_bytes(original / "shadow_restart_inputs.jsonl")).hexdigest()
        == prep["inputs_sha256"],
        "SLOT4_RESTART_LINK_CHANGED",
    )
    _check_grants(original, process, link)
    timing = _read(original / "planned_actual_timestamps.json")
    resumed_timing = _read(segment / "planned_actual_timestamps.json")
    require(
        timing["started_wall"] == resumed_timing["started_wall"]
        and timing["planned_duration_seconds"]
        == resumed_timing["planned_duration_seconds"]
        == DURATION,
        "SLOT4_RESTART_CLOCK_CHANGED",
    )
    cfg = _read(root / "slot-gebunden.json")
    slot = read_ranked_run_slot_v1(cfg)
    require(
        cfg["lane"] == "LANE_4"
        and cfg["surface"] == "SHADOW"
        and cfg["authority"] == "NONE"
        and slot.prepared_slot4_session == root.name
        and slot.reference() == prep["assignment"]
        and _read(root / "successor/slot-gebunden.json")
        == successor_profile(cfg, link["successor_session_id"]),
        "SLOT4_RESTART_PROFILE_CHANGED",
    )
    for folder in (original, segment):
        session = _read(folder / "session_manifest.json")
        require(
            session["lane_id"] == "LANE_4"
            and session["session_id"] == root.name
            and session["n5_assignment"] == slot.reference()
            and session["mark_price_endpoint"] == "/api/v5/public/mark-price"
            and not any("_ws_" in key for key in session),
            "SLOT4_RESTART_REST_REQUIRED",
        )
    pins = _read(segment / "integrity_manifest.json")["digests"]
    for name, text in restart_originals(original, prep).items():
        require(
            _bytes(segment / name) == text.encode()
            and pins[name] == sha256(text.encode()).hexdigest(),
            "SLOT4_RESTART_ORIGINAL_CHANGED",
        )
    require(
        pins["slot4_restart_origin.json"]
        == sha256(_bytes(segment / "slot4_restart_origin.json")).hexdigest(),
        "SLOT4_RESTART_LINK_UNSEALED",
    )
    prefix = position_prefix(original, slot, root.name)
    require(
        all(link[k] == prep[k] == value for k, value in prefix.items()),
        "SLOT4_RESTART_PREFIX_CHANGED",
    )
    ledger = _bytes(original / "ddo_ledger_v0.jsonl")
    resumed = _bytes(segment / "ddo_ledger_v0.jsonl")
    require(len(resumed) > len(ledger) and resumed.startswith(ledger), "SLOT4_RESTART_DDO_CHANGED")
    cycles = "bridge_cycle_ledger.jsonl"
    before = _bytes(original / cycles).splitlines()
    after = _bytes(segment / cycles).splitlines()
    require(
        len(after) > len(before) == prefix["count"]
        and all(
            logical_cycle(json.loads(a)) == logical_cycle(json.loads(b))
            for a, b in zip(before, after[: len(before)], strict=True)
        ),
        "SLOT4_RESTART_CYCLES_CHANGED",
    )
    require(
        all(
            timing["started_wall"]
            <= json.loads(line)["shadow_decision_timing"]["decision_cycle_ts_unix"]
            <= link["original_deadline"]
            for line in after[len(before) :]
        ),
        "SLOT4_RESTART_DEADLINE_CHANGED",
    )
    checked = verify_wallclock_evidence_bundle_v1(
        evidence_root=segment, select_first_typed_shadow_decision=True
    )
    decision = checked.selected_shadow_decision
    digest = sha256(_bytes(segment / "evidence_manifest.sha256")).hexdigest()
    require(
        checked.verified
        and not checked.incomplete
        and checked.verdict == "PASS"
        and checked.typed_ddo_requirement_met
        and decision
        and decision["lane_id"] == "LANE_4"
        and decision["session_id"] == root.name
        and decision["n5_assignment"] == prep["assignment"]
        and decision["repository_sha"] == prep["origin"]["repository_sha"]
        and decision["shadow_manifest_sha256"] == digest
        and (manifest_digest is None or manifest_digest == digest),
        "SLOT4_RESTART_READBACK_FAILED",
    )
    return segment


def shadow_evidence(root: Path, slot: int, *, manifest_digest=None):
    require(slot in (1, 4), "SHADOW_SLOT_REQUIRED")
    state = root / "Zustand" / root.name if slot == 1 else root
    original = state / "sources/shadow" / root.name / "evidence"
    if slot == 1:
        return original
    process = root / "successor/evidence"
    require(not (root / "successor").is_symlink(), "SLOT4_RESTART_UNSAFE_ROOT")
    if not any(
        _exists(path)
        for path in (
            process,
            original / "shadow_restart_successor.json",
            original / "ranked_shadow_restart_preparation_v1.json",
        )
    ):
        return original
    return _continuation(root, original, process, manifest_digest)
