"""One-off verification of the two synchronized start failures on 17 Dec 2026.

This module never starts a session. Only an exact, expired historical packet
may leave UNCERTAIN. Its terminal state is ineligible for economic admission.
"""

import argparse
from contextlib import ExitStack
from datetime import datetime
import fcntl
from hashlib import sha256
import json
import math
from pathlib import Path
import subprocess
import time

from scripts.ops import paper_start_clock_v1 as clocks
from src.ops.bounded_peaktrade_system_composition_v1 import (
    slot2_paper_initial_funding_v1 as two,
    slot5_paper_opening_v1 as five,
)
from . import host, paper5_prestart as proof
from .__main__ import checked_run, github
from .journal import Journal, REPO, encode, require

review = proof.review
paper = proof.paper
SOURCE = "e876eb0ac77b9371223e46152a2f76734e7daa9f"
INCIDENT = 50100783401
FINAL = "PAPER_CLOCK_PRESTART_REJECTION_VERIFIED"
PREFIX = "CLOCK_PROOF_SHA256="


def _inventory(root):
    files = proof._inventory(root)
    folder = root.with_name(root.name + "-funding-ws")
    require(folder.is_dir() and folder.resolve() == folder, "CLOCK_WS_MISSING")
    for path in folder.rglob("*"):
        require(path.resolve() == path, "CLOCK_REDIRECT")
        files[str(path)] = (
            None if path.is_dir() else sha256(review._regular(path).read_bytes()).hexdigest()
        )
    proof._absent(root.with_name(root.name + "-prestart"))
    return files


def _digest(run, row, files):
    return sha256(
        encode(
            dict(source=run.identity(), job=row, files=files, rejection=clocks.MISMATCH)
        ).encode()
    ).hexdigest()


# Reviewed job, original events and complete input inventory. No credential material.
PINS = {
    2: "4dfc1d1a4b73be35e70cf044901a26b5528771dd17dc4ae95b80f9be96292d4d",
    5: "dc7c2fc18daa057189d7c354bb0ec39a1c322f84f279e170a260c6917923604c",
}


def _original(row, slot):
    events = row["events"]
    if row["state"] == FINAL:
        require(
            len(events) == 4
            and events[-1] == dict(state=FINAL, at=row["updated"], reason=PREFIX + PINS[slot])
            and row["reason"] == events[-1]["reason"]
            and events[-2]["at"] <= row["updated"] <= time.time(),
            "CLOCK_HISTORY_CHANGED",
        )
        row = dict(
            row,
            events=events[:-1],
            state=events[-2]["state"],
            updated=events[-2]["at"],
            reason=events[-2]["reason"],
        )
    require(
        row["slot"] == slot
        and row["state"] == "UNCERTAIN"
        and row["reason"] == f"SLOT_{slot}_EXIT_2"
        and [e["state"] for e in row["events"]] == ["PREPARING", "STARTING", "UNCERTAIN"],
        "CLOCK_NOT_INITIAL",
    )
    return row


def _verify(root, run, slot, row, binding):
    # Compare the actual replay owners to the incident tree. The wrapper now
    # captures a diagnostic, but the original market predicates must be identical.
    package = "src/ops/bounded_peaktrade_system_composition_v1/"
    owners = [
        package + name + "_v1.py"
        for name in (
            "slot2_paper_initial_funding",
            "slot5_paper_opening",
            "slot5_paper_funding",
            "paper_market_liquidity",
            "paper_funding_source",
            "zkp_paper_market",
        )
    ]
    require(
        subprocess.run(["git", "diff", "--quiet", run.sha, "--", *owners], cwd=REPO).returncode
        == 0,
        "CLOCK_REPLAY_OWNER_CHANGED",
    )
    profile = host.profile_path(root)
    cfg = review._read(profile)
    require(
        host.verify_profile(profile, binding["config"]) == binding["profile_digest"],
        "CLOCK_PROFILE_CHANGED",
    )
    original, instrument = host.read_ranked_paper_slot_v1(cfg)
    admission = proof.read_paper_entry_admission_v1(cfg, original)
    cap = profile.parent / "cap24" / instrument.lane_id
    bound = paper._read_cap24_binding(cap, entry_repository_sha=admission.selection.repository_sha)
    admission.require_binding_v1(bound)
    admission.require_current_v1(row["updated"])
    paper._verify_renewed_paper_cap24(cfg, cap, original, admission, bound)
    account = proof.read_paper_opening_receipt_v1(cfg)["portfolio"]
    recon = profile.parent / "reconciliation" / instrument.lane_id
    ledger, _ = proof.read_verified_portfolio_v1(run.sha, recon)
    require(
        not ledger.positions
        and not account["positions"]
        and not account["applied_fill_ids"]
        and not account["fill_count"]
        and ledger.cash
        == proof.Decimal(account["equity"])
        == proof.Decimal(account["initial_equity"]),
        "CLOCK_OPENING_NOT_FLAT",
    )
    folder = root.with_name(root.name + "-inputs")
    records = review._read(folder / "receipts.json")
    stamps = [
        datetime.fromisoformat(r["acquired_at_utc"].replace("Z", "+00:00")).timestamp()
        for r in records.values()
    ]
    lo = max(stamps)
    hi = row["updated"]
    require(row["events"][-2]["at"] <= min(stamps) <= lo <= hi, "CLOCK_RECEIPT_RANGE")
    policy = paper.load_paper_liquidity_policy_v1(REPO)
    replay = two if slot == 2 else five
    # The exact rejection instant was lost. Cover both endpoints and every
    # exchange-clock millisecond between them, never infer an execution time.
    times = [lo, *(x / 1000 for x in range(math.ceil(lo * 1000), math.ceil(hi * 1000))), hi]
    for at in times:
        try:
            replay._replay(root, cfg, instrument, policy, at)
        except ValueError as exc:
            if str(exc) != clocks.MISMATCH:
                raise
        else:
            raise ValueError("CLOCK_REJECTION_UNPROVEN")
    return dict(clocks.clocks(folder, root.name + ":0"), checked=len(times), first=lo, last=hi)


def _record(queue, run, slot, row, root, files, digest):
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
            current["state"] == "UNCERTAIN" and dict(current, events=history) == row,
            "CLOCK_JOB_CONFLICT",
        )
        require(
            files == _inventory(root) and digest == PINS[slot] == _digest(run, row, files),
            "CLOCK_CHANGED",
        )
        now = time.time()
        require(now >= current["updated"], "CLOCK_REGRESSION")
        reason = PREFIX + digest
        c = db.execute(
            "UPDATE jobs SET state=?,reason=?,updated=? WHERE run=? AND slot=? AND state='UNCERTAIN'",
            (FINAL, reason, now, run.id, slot),
        )
        require(c.rowcount == 1, "CLOCK_JOB_CONFLICT")
        db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (run.id, slot, FINAL, reason, now))
        proof._absent(root)


def resolve(queue, run, slot, approval, *, confirm=None):
    require(
        slot in PINS and run.id == INCIDENT and run.sha == SOURCE and run.attempt == 1,
        "CLOCK_FOREIGN_SOURCE",
    )
    root = queue.root / run.session(slot)
    with ExitStack() as stack:
        for path in (
            queue.root / f"slot-{slot}.lock",
            host.profile_path(root).parent / "prepare-entry.lock",
        ):
            lock = stack.enter_context(review._regular(path).open("rb"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows, deadline = review._snapshot(queue, run)
        original = _original(rows[slot], slot)
        require(
            time.time() > max(deadline, original["updated"] + original["seconds"]),
            "CLOCK_WINDOW_ACTIVE",
        )
        files = _inventory(root)
        digest = _digest(run, original, files)
        require(digest == PINS[slot] and confirm in (None, digest), "CLOCK_PROOF_CHANGED")
        binding = review._binding(queue.root.parent, run, slot, original, deadline, approval)
        details = _verify(root, run, slot, original, binding)
        require(files == _inventory(root), "CLOCK_INPUT_CHANGED")
        if confirm is not None and rows[slot]["state"] != FINAL:
            _record(queue, run, slot, original, root, files, digest)
            rows, _ = review._snapshot(queue, run)
            require(
                rows[slot]["state"] == FINAL and _original(rows[slot], slot) == original,
                "CLOCK_READBACK",
            )
        return dict(
            session=root.name,
            proof_sha256=digest,
            source=run.sha,
            reason=clocks.MISMATCH,
            state=rows[slot]["state"],
            evidence=details,
            authority="NONE",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--slot", type=int, choices=(2, 5), required=True)
    parser.add_argument("--approved-sha", required=True, help="Deployed main revision")
    parser.add_argument(
        "--verifier-sha", required=True, help="Exact clean incident verifier revision"
    )
    parser.add_argument("--deployment", type=Path, required=True)
    parser.add_argument("--operator", required=True)
    parser.add_argument("--freigabe-identitaet", required=True)
    parser.add_argument("--confirm-proof")
    args = parser.parse_args()
    # This one-off verifier is independent of the installed receiver. Bind
    # both clean worktrees, including the actual receiver and its idle poll.
    host.clean_revision(args.verifier_sha)
    status = review._read(args.root.parent / "status.json")
    require(
        status["state"] == "POLL_OK"
        and status["runs"] == {}
        and status["revision"] == args.approved_sha
        and 0 <= time.time() - datetime.fromisoformat(status["utc"]).timestamp() <= 180,
        "CLOCK_RECEIVER_NOT_CURRENT",
    )
    wd = subprocess.check_output(
        ["lsof", "-a", "-p", str(int(status["pid"])), "-d", "cwd", "-Fn"], text=True
    )
    require(
        args.deployment == args.deployment.resolve()
        and "n" + str(args.deployment) in wd.splitlines(),
        "CLOCK_RECEIVER_CHECKOUT",
    )

    def deployed(*cmd):
        return subprocess.check_output(["git", *cmd], cwd=args.deployment, text=True).strip()

    require(
        deployed("rev-parse", "HEAD") == args.approved_sha
        and not deployed("status", "--porcelain", "--untracked-files=all"),
        "CLOCK_DEPLOYMENT_CHANGED",
    )
    subprocess.run(
        ["git", "merge-base", "--is-ancestor", args.approved_sha, args.verifier_sha],
        cwd=REPO,
        check=True,
    )
    require(not (args.root.parent / "PAUSE").exists(), "CLOCK_RECEIVER_PAUSED")
    host.preflight()
    require(github("branches/main")["commit"]["sha"] == args.approved_sha, "MAIN_REVISION_MISMATCH")
    run = checked_run(INCIDENT, SOURCE)
    approval = host.LocalApproval(args.operator, args.freigabe_identitaet)
    print(
        json.dumps(
            resolve(Journal(args.root), run, args.slot, approval, confirm=args.confirm_proof)
        )
    )


if __name__ == "__main__":
    main()
