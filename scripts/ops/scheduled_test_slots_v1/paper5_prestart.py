"""Explicit Paper 5 scheduler recovery for a proven pre-session funding rejection."""

import argparse
from contextlib import ExitStack
from datetime import datetime
from decimal import Decimal
import fcntl
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import time

from scripts.ops import prepare_scheduled_learning_v1 as review
from scripts.ops import run_zkp_lane1_paper_v1 as paper
from src.ops.bounded_peaktrade_system_composition_v1.paper_account_opening_v1 import (
    read_paper_account_opening_v1,
    read_paper_opening_receipt_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_funding_v1 import (
    Slot5FundingReader,
)
from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_funding_v1 import FundingGet
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    FreshPretradeGetTransportResultV1,
)
from src.ops.productive_reconciliation_runtime_binding_v1.models_v1 import (
    ProductiveReconciliationEvidenceV1,
)
from src.ops.productive_reconciliation_runtime_binding_v1.persistence_v1 import (
    read_verified_portfolio_v1,
    snapshot_from_payload,
    verify_manifest,
)
from src.ops.ranked_slot_run_source_v1 import read_paper_entry_admission_v1
from src.ops.single_selected_future_runtime_binding_v1.constants_v1 import BINDING_RESULT_FILENAME

from . import host
from .__main__ import checked_run, github
from .journal import Journal, REPO, encode, require

FINAL = "PAPER5_PRESTART_REJECTION_VERIFIED"
REJECTION = "ZKP_PAPER_FUNDING_CLOCK_OR_BOUNDS_INVALID"
PREFIX = "PAPER5_STALE_FUNDING_PROOF_SHA256="
# The historical start created an empty reader. Never infer that behavior for
# a revised starter that can import preparation receipts.
REFERENCE = "7bd503af7151fc44303e1b415f9826b0d9dc31f6"


def _source(run):
    base = "src/ops/bounded_peaktrade_system_composition_v1/"
    paths = [
        "scripts/ops/slot5_paper_v1.py",
        "scripts/ops/run_zkp_lane1_paper_v1.py",
        *(
            base + name + "_v1.py"
            for name in (
                "zkp_paper_market",
                "paper_market_liquidity",
                "slot5_paper_funding",
                "slot2_paper_funding",
            )
        ),
    ]
    result = subprocess.run(["git", "diff", "--quiet", REFERENCE, run.sha, "--", *paths], cwd=REPO)
    require(result.returncode == 0, "PAPER5_UNREVIEWED_START_PATH")


def _absent(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise ValueError("PAPER5_SESSION_OR_LINK_PRESENT")


def _inventory(root):
    # Also reject unexpected files, hard links and redirected directories.
    _absent(root)
    files = {}

    def visit(path):
        require(path.resolve() == path, "PAPER5_REDIRECTED_SOURCE")
        if path.is_dir():
            files[str(path)] = None
            for child in path.iterdir():
                visit(child)
        else:
            files[str(path)] = sha256(review._regular(path).read_bytes()).hexdigest()

    for suffix in ("-entry", "-inputs"):
        visit(root.with_name(root.name + suffix))
    return files


def _capture(folder, label, slot, policy, start, end):
    records = review._read(folder / "receipts.json")
    queries = paper.zkp_public_queries_v1(policy.adv_days, slot=slot)
    require(
        records.keys() == queries.keys()
        and {p.name for p in folder.iterdir()}
        == {"receipts.json", *(k + ".json" for k in queries)},
        "PAPER5_INPUT_SET",
    )
    receipts, bodies = {}, {}
    last = start
    for name in queries:
        meta = records[name]
        path = review._regular(folder / (name + ".json"))
        body = path.read_bytes()
        received = datetime.fromisoformat(meta["acquired_at_utc"].replace("Z", "+00:00"))
        require(
            received.utcoffset() is not None
            and last <= received.timestamp() <= end
            and meta.pop("file") == str(path)
            and meta["pretrade_decision_id"] == f"{label}:{name}"
            and meta["transport_class"] == "FULL_CORE_PRODUCTIVE_READ_ONLY_GET_V1"
            and meta["data_safety_source_kind"] == "real"
            and meta["body_sha256"] == sha256(body).hexdigest(),
            "PAPER5_INPUT_BINDING",
        )
        last = received.timestamp()
        bodies[name] = body
        receipts[name] = FreshPretradeGetTransportResultV1(**meta, payload=json.loads(body))
    return receipts, bodies, last


def _replay(receipts, bodies, slot, policy, session, first, last):
    # The precise instant of admission was not persisted. The age test is
    # invariant over the entire interval: it uses the receipt's own clock.
    current = FundingGet(receipts["funding"], bodies["funding"])
    require(current.received - current.event_ms / 1000 > 180, "PAPER5_STALE_FUNDING_UNPROVEN")
    for now in (first, last):
        reader = Slot5FundingReader(session, slot)
        try:
            paper.bind_zkp_paper_market_v1(
                receipts,
                policy=policy,
                observed_unix=now,
                slot=slot,
                original_bodies=bodies,
                funding_reader=reader,
            )
        except ValueError as exc:
            if str(exc) != REJECTION:
                raise
        else:
            raise ValueError("PAPER5_START_REJECTION_UNPROVEN")


def _verify(root, run, row, binding):
    profile = host.profile_path(root)
    entry = profile.parent
    cfg = review._read(profile)
    require(
        host.verify_profile(profile, binding["config"]) == binding["profile_digest"]
        and cfg["independent_slot5_session"] == cfg["session_id"] == root.name,
        "PAPER5_PROFILE_CHANGED",
    )
    original, slot = host.read_ranked_paper_slot_v1(cfg)
    require(slot.lane_id == "LANE_5" and not slot.delivery_future, "PAPER5_SWAP_REQUIRED")
    admission = read_paper_entry_admission_v1(cfg, original)
    cap = entry / "cap24" / "LANE_5"
    bound = paper._read_cap24_binding(cap, entry_repository_sha=admission.selection.repository_sha)
    admission.require_binding_v1(bound)
    admission.require_current_v1(row["updated"])
    paper._verify_renewed_paper_cap24(cfg, cap, original, admission, bound)
    receipt = cfg["paper_account_opening"]
    folder = Path(receipt["market_dir"])
    require(
        receipt == review._read(entry / "paper-opening-source.json")
        and receipt["path"] == str(entry / "paper-opening.json")
        and folder.parent == entry
        and folder.name.startswith("opening-market-"),
        "PAPER5_OPENING_PATH",
    )

    def exact(directory, names):
        require({p.name for p in directory.iterdir()} == set(names), "PAPER5_UNEXPECTED_ARCHIVE")

    exact(entry.parent, [root.name])
    exact(
        entry,
        [
            "prepare-entry.lock",
            profile.name,
            folder.name,
            "paper-opening.json",
            "paper-opening-source.json",
            "cap24",
            "reconciliation",
        ],
    )
    for name in ("cap24", "reconciliation"):
        exact(entry / name, ["LANE_5"])
    exact(cap, ["MANIFEST.sha256", BINDING_RESULT_FILENAME, paper.EVIDENCE_FILENAME])
    exact(
        entry / "reconciliation" / "LANE_5",
        [
            "MANIFEST.sha256",
            "productive_portfolio_state_v1.json",
            "productive_reconciliation_evidence_v1.json",
        ],
    )
    opened = read_paper_opening_receipt_v1(cfg)
    at = opened["observed_at_unix"]
    start = row["events"][-3]["at"]
    require(start <= at <= binding["dispatch_at"], "PAPER5_OPENING_CLOCK")
    policy = paper.load_paper_liquidity_policy_v1(paper.REPO)
    receipts, bodies, _ = _capture(
        folder,
        root.name + "-opening-" + folder.name.removeprefix("opening-market-"),
        slot,
        policy,
        start,
        at,
    )
    market = paper.bind_zkp_paper_market_v1(
        receipts, policy=policy, observed_unix=at, slot=slot, original_bodies=bodies
    )
    account = read_paper_account_opening_v1(cfg, market)["portfolio"]
    recon = entry / "reconciliation" / "LANE_5"
    ledger, _ = read_verified_portfolio_v1(run.sha, recon)
    evidence = ProductiveReconciliationEvidenceV1(
        **review._read(recon / "productive_reconciliation_evidence_v1.json")
    )
    # The persisted evidence predates verify-after-write. Cap24 binds the
    # returned digest, including the manifest check and reloaded portfolio.
    require(
        evidence.verification_result == {}
        and evidence.post_state_digest == ledger.digest()
        and evidence.repository_sha == run.sha
        and evidence.alpha_enabled is True
        and evidence.hard_stop is False,
        "PAPER5_RECONCILIATION_CHANGED",
    )
    evidence.verification_result = dict(
        ok=True,
        crashed_before_verify=False,
        verification=verify_manifest(recon),
        post_state_digest=evidence.post_state_digest,
        evidence_digest=evidence.digest(),
        reloaded_digest=ledger.digest(),
    )
    result = review._read(cap / BINDING_RESULT_FILENAME)
    require(
        evidence.digest() == result["gate"]["reconciliation_result"]["evidence_digest"]
        and evidence.observed_state_digest
        == snapshot_from_payload(result["observed_portfolio"]).digest()
        and evidence.classification == "MATCH"
        and not ledger.positions
        and ledger.cash == Decimal(account["initial_equity"]) == Decimal(account["equity"])
        and not account["positions"]
        and not account["fill_count"]
        and not account["applied_fill_ids"],
        "PAPER5_OPENING_NOT_RECONCILED",
    )
    receipts, bodies, last = _capture(
        root.with_name(root.name + "-inputs"),
        root.name + ":0",
        slot,
        policy,
        row["events"][-2]["at"],
        row["updated"],
    )
    _replay(receipts, bodies, slot, policy, root.name, last, row["updated"])


def _original(row):
    require(row["state"] in ("UNCERTAIN", FINAL), "PAPER5_NOT_PENDING")
    if row["state"] == FINAL:
        require(len(row["events"]) >= 4, "PAPER5_HISTORY_CHANGED")
        prev, last = row["events"][-2:]
        require(
            last == dict(state=FINAL, reason=row["reason"], at=row["updated"])
            and prev["at"] <= last["at"] <= time.time(),
            "PAPER5_HISTORY_CHANGED",
        )
        row = dict(
            row,
            state=prev["state"],
            reason=prev["reason"],
            updated=prev["at"],
            events=row["events"][:-1],
        )
    states = [e["state"] for e in row["events"]]
    require(
        row["state"] == "UNCERTAIN"
        and row["reason"] == "SLOT_5_EXIT_2"
        and states[-3:] == ["PREPARING", "STARTING", "UNCERTAIN"]
        and all(s == "QUEUED" for s in states[:-3]),
        "PAPER5_NOT_INITIAL_START",
    )
    return row


def _record(queue, run, row, root, files, digest):
    with queue.transaction() as db:
        current = queue._verify(db, run)[5]
        history = [
            dict(e)
            for e in db.execute(
                "SELECT state,reason,at FROM events WHERE run=? AND slot=5 ORDER BY rowid",
                (run.id,),
            )
        ]
        require(
            dict(current, events=history) == row and current["state"] == "UNCERTAIN",
            "PAPER5_JOB_CONFLICT",
        )
        require(_inventory(root) == files, "PAPER5_SOURCES_CHANGED")
        now = time.time()
        require(now >= current["updated"], "PAPER5_CLOCK_REGRESSION")
        reason = PREFIX + digest
        cursor = db.execute(
            "UPDATE jobs SET state=?,reason=?,updated=? WHERE run=? AND slot=5 AND state='UNCERTAIN'",
            (FINAL, reason, now, run.id),
        )
        require(cursor.rowcount == 1, "PAPER5_JOB_CONFLICT")
        db.execute("INSERT INTO events VALUES(?,5,?,?,?)", (run.id, FINAL, reason, now))
        _absent(root)


def resolve(queue, run, approval, *, confirm=None):
    root = queue.root / run.session(5)
    with ExitStack() as stack:
        for path in (
            queue.root / "slot-5.lock",
            host.profile_path(root).parent / "prepare-entry.lock",
        ):
            lock = stack.enter_context(review._regular(path).open("rb"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows, deadline = review._snapshot(queue, run)
        row = rows[5]
        original = _original(row)
        binding = review._binding(queue.root.parent, run, 5, original, deadline, approval)
        _source(run)
        files = _inventory(root)
        _verify(root, run, original, binding)
        require(files == _inventory(root), "PAPER5_SOURCES_CHANGED")
        digest = sha256(
            encode(
                dict(source=run.identity(), job=original, files=files, rejection=REJECTION)
            ).encode()
        ).hexdigest()
        require(confirm is None or confirm == digest, "PAPER5_PROOF_CHANGED")
        if row["state"] == FINAL:
            require(row["reason"] == PREFIX + digest, "PAPER5_HISTORY_CHANGED")
        elif confirm is not None:
            _record(queue, run, row, root, files, digest)
            after = queue.job(run, 5)
            require(
                after["state"] == FINAL and after["reason"] == PREFIX + digest, "PAPER5_READBACK"
            )
        return dict(
            session=root.name,
            source_sha=run.sha,
            proof_sha256=digest,
            reproduced=REJECTION,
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
    parser.add_argument("--confirm-proof")
    args = parser.parse_args()
    host.clean_revision(args.approved_sha)
    require(github("branches/main")["commit"]["sha"] == args.approved_sha, "MAIN_REVISION_MISMATCH")
    run = checked_run(args.run_id, args.source_sha)
    approval = host.LocalApproval(args.operator, args.freigabe_identitaet)
    print(json.dumps(resolve(Journal(args.root), run, approval, confirm=args.confirm_proof)))


if __name__ == "__main__":
    main()
