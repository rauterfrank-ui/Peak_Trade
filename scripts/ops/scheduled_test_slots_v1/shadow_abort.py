"""Verified Shadow abort protocol for the two fixed entry points. Never start, resume, or admit a session."""

import argparse
from contextlib import ExitStack
import fcntl
from hashlib import sha256
import json
from pathlib import Path
import time

from scripts.ops import prepare_scheduled_learning_v1 as review
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
    RESULT_ABORT_VERIFIED,
    verify_wallclock_evidence_bundle_v1,
)

from src.ops.ranked_shadow_slot4_pre_tick_v1 import CHECKPOINT, read_slot4_pre_tick_checkpoint_v1

from . import host
from .__main__ import checked_run, github
from .journal import DURATION, Journal, require
from .shadow_evidence import shadow_evidence

_FINALS = {1: "SHADOW1_ABORT_VERIFIED", 4: "SHADOW4_ABORT_VERIFIED"}


def _slot1_profile(root, cfg):
    require(review._read(root.with_suffix(".json")) == cfg, "SHADOW1_SEED_CHANGED")
    path = review._regular(root / "LANE_1/slot.json")
    host.verify_profile(path, cfg)
    prepared = host.read_ranked_run_slot_v1(review._read(path))
    require(prepared.independent_shadow_session == root.name, "SHADOW1_PROFILE_CHANGED")


def _slot4_profile(root, cfg):
    path = review._regular(root / "slot-gebunden.json")
    host.verify_profile(path, cfg)
    profile = review._read(path)
    prepared = host.read_ranked_run_slot_v1(profile)
    require(prepared.prepared_slot4_session == root.name, "SHADOW4_PROFILE_CHANGED")
    return prepared, profile["slot4_position_binding"]["assignment"]


def _original_four(root, evidence, run):
    # A REST continuation has a different authorization and evidence chain.
    # A sealed original must not release a pending or ambiguous successor.
    for path in (
        root / "successor",
        evidence / "session.lock",
        evidence.with_name("evidence.shadow-restart.lock"),
        evidence / "shadow_restart_successor.json",
        evidence / "ranked_shadow_restart_preparation_v1.json",
        evidence / "slot4_restart_origin.json",
    ):
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        raise ValueError("SHADOW4_RESTART_OR_ACTIVE")
    producer = review._read(root / "producer-gebunden.json")
    args = producer["arguments"]
    require(
        producer["module"] == "scripts.ops.run_i17_shadow_learning_companion_v1"
        and producer["mode"] == "observe"
        and args["--expected-repository-sha"] == run.sha
        and args["--ranked-slot-config"] == str(root / "slot-gebunden.json")
        and args["--evidence-root"] == str(evidence)
        and not any(k.startswith("--restart") for k in args),
        "SHADOW4_PRODUCER_CHANGED",
    )


def _evidence(root, run, binding, approval, updated, slot):
    cfg = binding["config"]
    if slot == 1:
        _slot1_profile(root, cfg)
        evidence = shadow_evidence(root, 1)
    else:
        prepared, expected = _slot4_profile(root, cfg)
        evidence = root / "sources/shadow" / root.name / "evidence"
        _original_four(root, evidence, run)
    manifest = review._regular(evidence / "evidence_manifest.sha256")
    raw = manifest.read_bytes()
    checked = verify_wallclock_evidence_bundle_v1(evidence_root=evidence)
    require(
        checked.verified
        and checked.result == RESULT_ABORT_VERIFIED
        and checked.verdict == "ABORT"
        and checked.incomplete
        and not checked.blockers,
        f"SHADOW{slot}_ABORT_NOT_VERIFIED",
    )
    pins = {
        name: digest for digest, name in (line.split("  ", 1) for line in raw.decode().splitlines())
    }

    def pinned(name):
        data = review._regular(evidence / name).read_bytes()
        require(sha256(data).hexdigest() == pins.get(name), f"SHADOW{slot}_UNBOUND_EVIDENCE")
        return data

    if slot == 4:
        pinned(CHECKPOINT)
        checkpoint = read_slot4_pre_tick_checkpoint_v1(
            evidence, prepared, root.name, expected_sha=pins[CHECKPOINT]
        )
        require(
            checkpoint["phase"] in ("OBSERVED", "FIRST_MARK")
            and checkpoint["proposed_budget_binding"] is None,
            "SHADOW4_PENDING_CHANGE",
        )
    session = json.loads(pinned("session_manifest.json"))
    assignment = session["n5_assignment"]
    if slot == 1:
        require(
            assignment["independent_shadow_session"] == root.name, f"SHADOW{slot}_ABORT_IDENTITY"
        )
    else:
        require(
            assignment == expected
            and "independent_shadow_session" not in assignment
            and all(
                assignment[k] == cfg["n5_source"][k]
                for k in ("selection_id", "selection_digest", "transition_id")
            ),
            "SHADOW4_SELECTION_CHANGED",
        )
    prereg = review.parse_preregistration_contract_v1(json.loads(pinned("prereg.json")))
    timing = json.loads(pinned("planned_actual_timestamps.json"))
    require(
        not prereg.fixture_non_authoritative
        and prereg.no_live
        and prereg.no_orders
        and prereg.no_testnet
        and prereg.operator_identity == approval.operator
        and prereg.approval_identity == approval.approval
        and Path(prereg.evidence_root) == evidence
        and prereg.expected_repository_sha == run.sha == pinned("repo_sha.txt").decode().strip()
        and timing["planned_duration_seconds"] == prereg.planned_duration_seconds == DURATION
        and binding["dispatch_at"] <= timing["started_wall"] <= updated
        and session["wallclock_session_started"] is True
        and session["session_id"] == prereg.session_id == root.name
        and session["lane_id"] == assignment["lane_id"] == f"LANE_{slot}"
        and session["canonical_instrument_id"]
        == assignment["canonical_instrument_id"]
        == cfg["canonical_instrument_id"]
        and session["venue_instrument_id"]
        == assignment["venue_native_id"]
        == cfg["native_instrument_id"],
        f"SHADOW{slot}_ABORT_IDENTITY",
    )
    terminal = json.loads(pinned("terminal_verdict.json"))
    shutdown = json.loads(pinned("shutdown_reason.json"))
    orders = json.loads(pinned("no_order_attestation.json"))
    require(
        terminal["verdict"] == "ABORT"
        and terminal["incomplete"] is True
        and shutdown["state"] == "ABORTED"
        and terminal["authority_effect"] == session["authority_effect"] == "NONE"
        and terminal["execution_class"]
        == session["execution_class"]
        == "ANALYTICAL_SIMULATION_NOT_PAPER_EXECUTION"
        and session["paper_execution"] is False
        and all(
            terminal[k] is False
            for k in (
                "paper_execution",
                "orders_submitted",
                "credentials_used",
                "economic_validity_pass",
                "promotion_pass",
            )
        )
        and orders["ok"] is True
        and orders["orders_allowed"] is False
        and orders["orders_submitted"] == orders["broker_writes_performed"] == 0
        and manifest.read_bytes() == raw,
        f"SHADOW{slot}_ABORT_CONTRADICTION",
    )
    if slot == 4:
        _original_four(root, evidence, run)
    return sha256(raw).hexdigest()


def _record(queue, run, row, digest, slot):
    final = _FINALS[slot]
    # No generic transition to final. Only this verified lane may relinquish the index.
    with queue.transaction() as db:
        current = queue._verify(db, run)[slot]
        history = [
            dict(e)
            for e in db.execute(
                "SELECT state,reason,at FROM events WHERE run=? AND slot=? ORDER BY rowid",
                (run.id, slot),
            )
        ]
        require(
            dict(current, events=history) == row and current["state"] == "UNCERTAIN",
            f"SHADOW{slot}_ABORT_CONFLICT",
        )
        if slot == 4:
            root = queue.root / run.session(4)
            evidence = root / "sources/shadow" / root.name / "evidence"
            _original_four(root, evidence, run)
            require(
                sha256(
                    review._regular(evidence / "evidence_manifest.sha256").read_bytes()
                ).hexdigest()
                == digest,
                "SHADOW4_ABORT_DIGEST_CHANGED",
            )
        now = time.time()
        require(now >= current["updated"], f"SHADOW{slot}_CLOCK_REGRESSION")
        reason = "ABORT_MANIFEST_SHA256=" + digest
        cursor = db.execute(
            "UPDATE jobs SET state=?,reason=?,updated=? WHERE run=? AND slot=? AND state='UNCERTAIN'",
            (final, reason, now, run.id, slot),
        )
        require(cursor.rowcount == 1, f"SHADOW{slot}_ABORT_CONFLICT")
        db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (run.id, slot, final, reason, now))


def resolve(queue, run, approval, *, slot, confirm=None, automatic=False):
    require(type(slot) is int and slot in _FINALS, "SHADOW_ABORT_SCOPE")
    final = _FINALS[slot]
    root = queue.root / run.session(slot)
    with ExitStack() as stack:
        locks = [queue.root / f"slot-{slot}.lock"]
        if slot == 1:
            locks.append(root / "Steuerung" / root.name / "start.lock")
        for path in locks:
            lock = stack.enter_context(review._regular(path).open("rb"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows, deadline = review._snapshot(queue, run)
        row = rows[slot]
        require(row["state"] in ("UNCERTAIN", final), f"SHADOW{slot}_NOT_PENDING")
        original = row
        if row["state"] == final:
            last = row["events"][-1]
            prior = row["events"][-2]
            require(
                last == dict(state=final, reason=row["reason"], at=row["updated"])
                and prior["state"] == "UNCERTAIN"
                and prior["at"] <= last["at"] <= time.time(),
                f"SHADOW{slot}_ABORT_HISTORY",
            )
            original = dict(
                row,
                state=prior["state"],
                updated=prior["at"],
                reason=prior["reason"],
                events=row["events"][:-1],
            )
        binding = review._binding(queue.root.parent, run, slot, original, deadline, approval)
        digest = _evidence(root, run, binding, approval, original["updated"], slot)
        if automatic:
            plan = rows.get(3)
            require(
                plan
                and slot in plan["requested"]
                and confirm is None
                and binding["local_approval"] == host.approval_digest(approval, run, slot),
                "SHADOW_AUTOMATIC_SCOPE",
            )
            host.clean_revision(run.sha)
            host._recovery_guard(queue, run, plan)
            require(
                digest == _evidence(root, run, binding, approval, original["updated"], slot),
                "SHADOW_ABORT_CHANGED",
            )
        require(confirm is None or confirm == digest, f"SHADOW{slot}_ABORT_DIGEST_CHANGED")
        if row["state"] == final:
            require(
                row["reason"] == "ABORT_MANIFEST_SHA256=" + digest, f"SHADOW{slot}_ABORT_HISTORY"
            )
        elif automatic or confirm is not None:
            _record(queue, run, row, digest, slot)
            after = queue.job(run, slot)
            require(
                after["state"] == final and after["reason"] == "ABORT_MANIFEST_SHA256=" + digest,
                f"SHADOW{slot}_ABORT_READBACK",
            )
        return dict(
            session=root.name,
            source_sha=run.sha,
            manifest_sha256=digest,
            state=final if automatic or confirm is not None else row["state"],
            authority="NONE",
        )


def main(slot):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--approved-sha", required=True)
    parser.add_argument("--operator", required=True)
    parser.add_argument("--freigabe-identitaet", required=True)
    parser.add_argument("--confirm-manifest")
    args = parser.parse_args()
    host.clean_revision(args.approved_sha)
    require(github("branches/main")["commit"]["sha"] == args.approved_sha, "MAIN_REVISION_MISMATCH")
    run = checked_run(args.run_id, args.source_sha)
    approval = host.LocalApproval(args.operator, args.freigabe_identitaet)
    print(
        json.dumps(
            resolve(Journal(args.root), run, approval, slot=slot, confirm=args.confirm_manifest)
        )
    )
