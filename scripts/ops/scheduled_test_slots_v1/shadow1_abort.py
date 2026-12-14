"""Explicit Shadow 1 abort readback. Never start, resume, or admit a session."""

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

from . import host
from .__main__ import checked_run, github
from .journal import DURATION, Journal, require
from .shadow_evidence import shadow_evidence

FINAL = "SHADOW1_ABORT_VERIFIED"


def _evidence(root, run, binding, approval, updated):
    cfg = binding["config"]
    require(review._read(root.with_suffix(".json")) == cfg, "SHADOW1_SEED_CHANGED")
    path = review._regular(root / "LANE_1/slot.json")
    host.verify_profile(path, cfg)
    prepared = host.read_ranked_run_slot_v1(review._read(path))
    require(prepared.independent_shadow_session == root.name, "SHADOW1_PROFILE_CHANGED")
    evidence = shadow_evidence(root, 1)
    manifest = review._regular(evidence / "evidence_manifest.sha256")
    raw = manifest.read_bytes()
    checked = verify_wallclock_evidence_bundle_v1(evidence_root=evidence)
    require(
        checked.verified
        and checked.result == RESULT_ABORT_VERIFIED
        and checked.verdict == "ABORT"
        and checked.incomplete
        and not checked.blockers,
        "SHADOW1_ABORT_NOT_VERIFIED",
    )
    pins = {
        name: digest for digest, name in (line.split("  ", 1) for line in raw.decode().splitlines())
    }

    def pinned(name):
        data = review._regular(evidence / name).read_bytes()
        require(sha256(data).hexdigest() == pins.get(name), "SHADOW1_UNBOUND_EVIDENCE")
        return data

    session = json.loads(pinned("session_manifest.json"))
    assignment = session["n5_assignment"]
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
        and session["session_id"]
        == assignment["independent_shadow_session"]
        == prereg.session_id
        == root.name
        and session["lane_id"] == assignment["lane_id"] == "LANE_1"
        and session["canonical_instrument_id"]
        == assignment["canonical_instrument_id"]
        == cfg["canonical_instrument_id"]
        and session["venue_instrument_id"]
        == assignment["venue_native_id"]
        == cfg["native_instrument_id"],
        "SHADOW1_ABORT_IDENTITY",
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
        "SHADOW1_ABORT_CONTRADICTION",
    )
    return sha256(raw).hexdigest()


def _record(queue, run, row, digest):
    # No generic transition to FINAL. Only this verified lane may relinquish the index.
    with queue.transaction() as db:
        current = queue._verify(db, run)[1]
        history = [
            dict(e)
            for e in db.execute(
                "SELECT state,reason,at FROM events WHERE run=? AND slot=1 ORDER BY rowid",
                (run.id,),
            )
        ]
        require(
            dict(current, events=history) == row and current["state"] == "UNCERTAIN",
            "SHADOW1_ABORT_CONFLICT",
        )
        now = time.time()
        require(now >= current["updated"], "SHADOW1_CLOCK_REGRESSION")
        reason = "ABORT_MANIFEST_SHA256=" + digest
        cursor = db.execute(
            "UPDATE jobs SET state=?,reason=?,updated=? WHERE run=? AND slot=1 AND state='UNCERTAIN'",
            (FINAL, reason, now, run.id),
        )
        require(cursor.rowcount == 1, "SHADOW1_ABORT_CONFLICT")
        db.execute("INSERT INTO events VALUES(?,1,?,?,?)", (run.id, FINAL, reason, now))


def resolve(queue, run, approval, *, confirm=None):
    root = queue.root / run.session(1)
    with ExitStack() as stack:
        for path in (queue.root / "slot-1.lock", root / "Steuerung" / root.name / "start.lock"):
            lock = stack.enter_context(review._regular(path).open("rb"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows, deadline = review._snapshot(queue, run)
        row = rows[1]
        require(row["state"] in ("UNCERTAIN", FINAL), "SHADOW1_NOT_PENDING")
        original = row
        if row["state"] == FINAL:
            last = row["events"][-1]
            prior = row["events"][-2]
            require(
                last == dict(state=FINAL, reason=row["reason"], at=row["updated"])
                and prior["state"] == "UNCERTAIN"
                and prior["at"] <= last["at"] <= time.time(),
                "SHADOW1_ABORT_HISTORY",
            )
            original = dict(
                row,
                state=prior["state"],
                updated=prior["at"],
                reason=prior["reason"],
                events=row["events"][:-1],
            )
        binding = review._binding(queue.root.parent, run, 1, original, deadline, approval)
        digest = _evidence(root, run, binding, approval, original["updated"])
        require(confirm is None or confirm == digest, "SHADOW1_ABORT_DIGEST_CHANGED")
        if row["state"] == FINAL:
            require(row["reason"] == "ABORT_MANIFEST_SHA256=" + digest, "SHADOW1_ABORT_HISTORY")
        elif confirm is not None:
            _record(queue, run, row, digest)
            after = queue.job(run, 1)
            require(
                after["state"] == FINAL and after["reason"] == "ABORT_MANIFEST_SHA256=" + digest,
                "SHADOW1_ABORT_READBACK",
            )
        return dict(
            session=root.name,
            source_sha=run.sha,
            manifest_sha256=digest,
            state=FINAL if confirm is not None else row["state"],
            authority="NONE",
        )


def main():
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
    print(json.dumps(resolve(Journal(args.root), run, approval, confirm=args.confirm_manifest)))


if __name__ == "__main__":
    main()
