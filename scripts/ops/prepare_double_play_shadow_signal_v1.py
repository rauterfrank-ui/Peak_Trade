"""Inspect historical slot 1/4 bundles without granting access to a future comparison."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from scripts.ops.scheduled_test_slots_v1.shadow_evidence import shadow_evidence
from src.experiments.double_play_shadow_signal_v1 import digest, lock, read, require, sealed
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
    verify_wallclock_evidence_bundle_v1,
)


def raw(path):
    require(path.resolve() == path and path.is_file(), "PATH")
    return path.read_bytes()


def inspect(folder, group):
    session = folder.name
    require(
        re.fullmatch("scheduled-[0-9]+-s[14]", session) and folder.resolve() == folder, "SESSION"
    )
    slot = int(session[-1])
    profile = raw(folder / ("LANE_1/slot.json" if slot == 1 else "slot-gebunden.json"))
    cfg = json.loads(profile)
    require(
        cfg["session_id"] == session
        and cfg["lane"] == f"LANE_{slot}"
        and cfg["surface"] == "SHADOW"
        and cfg["authority"] == "NONE",
        "PROFILE",
    )
    symbol = cfg["native_instrument_id"]
    row = dict(
        session=session,
        slot=slot,
        role=lock.SLOTS[slot][1],
        instrument=symbol,
        profile_sha256=sha256(profile).hexdigest(),
        instrument_in_group=symbol in group,
        registered_comparison=False,
        trainable=False,
        measurement=None,
        safety="UNRESOLVED",
        learning_path="A",
        authority="NONE",
    )
    evidence = shadow_evidence(folder, slot)
    require(evidence.resolve() == evidence, "ROOT")
    if not evidence.exists():
        aborts = sorted((folder / "Steuerung" / session).glob("abbruch-*.json"))
        if not aborts:
            return dict(row, status="MISSING_BUNDLE", reason=None)
        require(len(aborts) == 1, "AMBIGUOUS")
        abort = raw(aborts[0])
        failure = json.loads(abort)
        require(failure["sitzung"] == session and failure["grund"], "ABORT")
        return dict(
            row, status="PRESTART_ABORT", reason=failure["grund"], source=sha256(abort).hexdigest()
        )
    manifest = evidence / "evidence_manifest.sha256"
    root = sha256(raw(manifest)).hexdigest()
    check = verify_wallclock_evidence_bundle_v1(
        evidence_root=evidence, select_first_typed_shadow_decision=True
    )
    require(check.verified, "BUNDLE")
    session_info = json.loads(raw(evidence / "session_manifest.json"))
    terminal = json.loads(raw(evidence / "terminal_verdict.json"))
    shutdown = json.loads(raw(evidence / "shutdown_reason.json"))
    timing = json.loads(raw(evidence / "planned_actual_timestamps.json"))
    require(
        session_info["session_id"] == session
        and session_info["venue_instrument_id"] == symbol
        and terminal["verdict"] == check.verdict
        and terminal["incomplete"] is check.incomplete
        and terminal["orders_submitted"] is terminal["paper_execution"] is False
        and root == sha256(raw(manifest)).hexdigest(),
        "JOIN",
    )
    switch = shutdown["killstate"]
    row.update(
        manifest=root,
        repository=raw(evidence / "repo_sha.txt").decode().strip(),
        verified=check.verified,
        verdict=check.verdict,
        incomplete=check.incomplete,
        typed=check.typed_ddo_requirement_met,
        started_wall=timing["started_wall"],
        planned_seconds=timing["planned_duration_seconds"],
        reason=switch["last_trigger"],
        switch_active=switch["active"],
        blockers=shutdown["blockers"],
        events=[
            dict(trigger=e["trigger"], detail=e["detail"], wall_ts=e["wall_ts"])
            for e in switch["events"]
        ],
    )
    if check.incomplete or check.verdict != "PASS":
        return dict(row, status="INCOMPLETE")
    return dict(
        row, status="HISTORICAL_ONLY" if check.typed_ddo_requirement_met else "NO_TYPED_DECISION"
    )


def prepare(archive, anchor, receiver):
    gate = read(archive, anchor)
    require(
        gate["schema"] == "double_play_comparison_preflight.v1"
        and gate["order"] is None
        and gate["independent_test_allowed"] is False
        and gate["status"] == "WAIT_NEW_INDEPENDENT_REGISTRATION"
        and gate["authority"] == "NONE",
        "PARENT",
    )
    pairs = [read(s["pair"], s["pair"]["sha256"]) for s in gate["sessions"]]
    for pair in pairs:
        lock.validate_pair(pair)
    group = sorted({p["compatibility"]["instrument"] for p in pairs})
    folders = sorted(receiver.glob("scheduled-*-s[14]"))
    require(group and folders and receiver.resolve() == receiver, "INVENTORY")
    rows = [inspect(f, group) for f in folders]
    require(folders == sorted(receiver.glob("scheduled-*-s[14]")), "CHANGED")
    return sealed(
        dict(
            schema="double_play_shadow_preflight.v1",
            source=anchor,
            historical_instruments=group,
            sessions=rows,
            orders=0,
            measurements=0,
            status="WAIT_FOR_REGISTERED_SHADOW_1",
            authority="NONE",
            training_allowed=False,
            productive_apply_authorized=False,
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--trusted-lock", required=True)
    args = parser.parse_args()
    receiver = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
    print(
        json.dumps(
            prepare(json.loads(raw(args.archive)), args.trusted_lock, receiver),
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    )


def verified_return(
    folder,
    recorded,
    prediction,
    outcome,
    *,
    trusted_record,
    trusted_prediction,
    trusted_outcome,
    reference=None,
    trusted_reference=None,
):
    """Match the externally authenticated mark receipt to the exact completed DDO decision."""
    from src.experiments.scheduled_core_learning_v1 import _utc

    rec = read(recorded, trusted_record)
    result = read(outcome, trusted_outcome)
    require(
        folder.resolve() == folder and folder.name == rec["session"] and rec["slot"] in (1, 4),
        "FOLDER",
    )
    evidence = shadow_evidence(folder, rec["slot"])
    require(evidence.resolve() == evidence, "PATH")
    manifest = evidence / "evidence_manifest.sha256"
    require(sha256(raw(manifest)).hexdigest() == result["manifest"], "MANIFEST")
    check = verify_wallclock_evidence_bundle_v1(
        evidence_root=evidence, select_shadow_decision_ref=rec["decision"]
    )
    require(
        check.verified
        and check.incomplete is result["incomplete"]
        and check.verdict == result["status"],
        "VERDICT",
    )
    if check.verdict == "PASS":
        d = check.selected_shadow_decision
        require(
            check.typed_ddo_requirement_met
            and d
            and d["shadow_manifest_sha256"] == result["manifest"]
            and d["decision_event_ref"] == rec["decision"]
            and d["session_id"] == rec["session"]
            and d["lane_id"] == f"LANE_{rec['slot']}"
            and d["venue_instrument_id"] == rec["identity"]["compatibility"]["instrument"]
            and _utc(d["decision_event_time_utc"]).value == rec["observed_ns"]
            and d["decision_input_digest"] == rec["market"]["source"],
            "DDO",
        )
    from src.experiments.double_play_shadow_signal_v1 import settle

    return settle(
        recorded,
        prediction,
        outcome,
        trusted_record=trusted_record,
        trusted_prediction=trusted_prediction,
        trusted_outcome=trusted_outcome,
        reference=reference,
        trusted_reference=trusted_reference,
    )


if __name__ == "__main__":
    main()
