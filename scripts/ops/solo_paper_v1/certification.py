"""One pre-review host certificate for a returned, isolated Paper observation."""

from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sqlite3

from scripts.ops.autonomy_control_v1.entwicklungsakte import write
from scripts.ops.offline_flat_originals_v1 import checked, digest, retain, study, workspace
from scripts.ops.offline_paper_study_v1 import Release, _signed
from scripts.ops.paper_evidence_v1 import audit, handover, scope, series
from scripts.ops.scheduled_test_slots_v1 import host
from scripts.ops.scheduled_test_slots_v1.journal import RECEIVER_MAX_AGE_S

from . import assess_capture, issuance, reviewer, settlement
from .capture import originals
from .common import read, require


@dataclass(frozen=True)
class _Candidate:
    claim: Path
    folder: Path
    account: Path
    release: Release
    body: dict
    approvals: dict
    intent: dict
    deadline: int


def _returned(case, trust, account, order, body, now):
    """Reconnect the exact STARTING event to its terminal row, window and closeout."""
    lane, run = case.slot, case.run
    root = Path(trust["series"])
    facts = study.read_v1(root / f"slot-{lane}" / "source.json")
    require(
        facts["slot"] == lane
        and series.anchor(facts) == order["journal"]
        and facts["paper_order"] == digest(order),
        "SOURCE",
    )
    path, expected = scope._approval(trust, facts, order)
    checked(path, digest(expected))
    db_path = case.receiver / "jobs.sqlite"
    require(db_path.resolve(strict=True) == db_path and db_path.stat().st_nlink == 1, "DATABASE")
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        row = db.execute(
            """SELECT j.* FROM jobs j JOIN runs r ON r.id=j.run
               JOIN manual_requests_v1 m ON m.run=j.run
               WHERE j.run=? AND j.slot=? AND r.source=? AND r.first_attempt=1
               AND r.deadline=? AND m.request_key=? AND m.revision=? AND m.created=?""",
            (
                run.id,
                lane,
                run.identity(),
                run.created + RECEIVER_MAX_AGE_S,
                order["batch"]["key"],
                run.sha,
                run.created,
            ),
        ).fetchone()
        require(row and row["session"] == order["session"], "SESSION")
        handover.verify_dispatch(db, run, row, facts)
    binding = json.loads(row["binding"])
    close = read(account / "closeout.json")
    require(
        facts["dispatch"] == binding["dispatch_at"]
        and facts["dispatch"] < run.created + RECEIVER_MAX_AGE_S
        and order["issued"] <= facts["dispatch"] <= body["window"]["started_at"]
        and body["completion"]["at"] <= row["updated"] <= now
        and binding["profile_digest"]
        == facts["profile"]
        == host.verify_profile(host.profile_path(account), binding["config"])
        and close["status"] == row["reason"] == "WINDOW_ENDED_BEFORE_FIRST_FILL"
        and close["orders_sent"] == close["permits_created"] == 0
        and close["authority"] == "NONE",
        "RETURN",
    )
    return dict(source=digest(facts), terminal=digest(dict(row)), closeout=digest(close))


def _candidate(case, capture, current):
    issued = issuance.inspect_issue(case, snapshot=current)
    require(issued["order"] == capture.order, "ISSUE")
    approvals = issued["approvals"]
    folder, order, body, _, _, deadline = originals(case, capture, approvals, current().now)
    require(
        set(body)
        == {
            "order",
            "completion",
            "results",
            "sequences",
            "window",
            "end_mono",
            "start",
            "audit",
            "authority",
        },
        "CLOSURE",
    )
    trust = checked(case.preview / "preview.json", case.preview_pin)["trust"]
    root = Path(trust["series"])
    checked(root / "batch.json", digest(order["batch"]))
    account = case.receiver / order["session"]
    returned = _returned(case, trust, account, order, body, current().now)
    grant = study.read_v1(folder / "order.json")
    _signed(trust["keys"], grant["signatures"], issuance.PAIR, order)
    release = Release(
        trust["keys"], order, grant["signatures"], order["journal"], case.run.sha, case.run.sha
    )
    intent = dict(
        schema="solo.certification.v1",
        profile=current().active_pin,
        issue=digest(issued),
        closure=capture.closure,
        returned=returned,
        authority="NONE",
    )
    return _Candidate(
        root / f"solo-certify-{case.slot}",
        folder,
        account,
        release,
        body,
        approvals,
        intent,
        deadline,
    )


def _review(case, capture, current, expected, proofs):
    fresh = _candidate(case, capture, current)
    workspace(fresh.claim)
    require(
        fresh == expected
        and read(fresh.claim / "intent.json") == fresh.intent
        and digest(read(fresh.claim / "decisions.json")) == digest(proofs),
        "CHANGED",
    )
    return reviewer.readback(case, capture, fresh.approvals, proofs, snapshot=current)


def _report(candidate, signatures, end_signatures):
    return audit._host_report(
        candidate.folder,
        candidate.release,
        candidate.intent["closure"],
        signatures,
        end_signatures,
        candidate.account,
    )


def _publication(report, review):
    require(
        report["points"] == review["evidence"]["points"]
        and report["order"] == review["evidence"]["order"]
        and report["host_fills"] == 0
        and not report["open_position"],
        "OBSERVATION",
    )
    return dict(certificate=digest(report), review=digest(review), authority="NONE")


def inspect_certificate(case, capture, *, snapshot):
    """Read only. Lost or incomplete publications never trigger a replacement."""
    case, capture = deepcopy((case, capture))
    publication, _ = _inspect(case, capture, issuance._clock(case, snapshot))
    return publication


def _inspect(case, capture, current):
    candidate = _candidate(case, capture, current)
    workspace(candidate.claim)
    proofs = read(candidate.claim / "decisions.json")
    review = _review(case, capture, current, candidate, proofs)
    publication = read(candidate.claim / "publication.json")
    report = checked(candidate.folder / "host.json", publication["certificate"])
    rebuilt = _report(candidate, report["signatures"], report["end_signatures"])
    require(publication == _publication(rebuilt, review), "CERTIFICATE")
    require(current().now < candidate.deadline, "EXPIRED")
    return publication, candidate


def certify_once(case, capture, *, snapshot, producer_sign, reviewer_sign):
    """Claim the slot before signing. Publish the compatible host file last."""
    case, capture = deepcopy((case, capture))
    current = issuance._clock(case, snapshot)
    candidate = _candidate(case, capture, current)
    target = candidate.folder / "host.json"
    require(not os.path.lexists(target), "EXISTS")
    issuance._claim(candidate.claim, candidate.intent)
    proofs, review = assess_capture(
        case,
        capture,
        candidate.approvals,
        snapshot=current,
        producer_sign=producer_sign,
        reviewer_sign=reviewer_sign,
    )
    workspace(candidate.claim)
    write(candidate.claim, "decisions.json", proofs)

    def recheck():
        require(_review(case, capture, current, candidate, proofs) == review, "REVIEW")
        require(not os.path.lexists(target), "EXISTS")

    recheck()
    signatures, end_signatures = {}, {}
    for role, sign in (("producer", producer_sign), ("reviewer", reviewer_sign)):
        for subject, pair in (
            (candidate.body, signatures),
            (candidate.body["completion"], end_signatures),
        ):
            try:
                proof = deepcopy(sign(dict(deepcopy(subject), role=role)))
            except (ChildProcessError, BrokenPipeError, TimeoutError):
                if role != "reviewer":
                    raise
                # One fresh transport call within the same claim. No new decision,
                # order or deadline. Revalidate before asking the reviewer again.
                recheck()
                proof = deepcopy(sign(dict(deepcopy(subject), role=role)))
            _signed(case.roster["keys"], {role: proof}, (role,), subject)
            pair[role] = proof
            recheck()
    report = _report(candidate, signatures, end_signatures)
    publication = _publication(report, review)
    write(candidate.claim, "publication.json", publication)
    recheck()
    require(read(candidate.claim / "publication.json") == publication, "PUBLICATION")
    with settlement.publication_lock(candidate.claim.parent) as excluded:
        require(not os.path.lexists(excluded), "EXCLUDED")
        require(current().now < candidate.deadline, "EXPIRED")
        retain(target, report)
    require(inspect_certificate(case, capture, snapshot=current) == publication, "READBACK")
    return publication


def inspect_pair(observations, *, snapshot):
    """Return both pins for the same preview, never a partial set or a follow-up."""
    observations = deepcopy(observations)
    require(set(observations) == {2, 5}, "PAIR")
    first = observations[2][0]
    current = issuance._clock(first, snapshot)
    verified = {}
    for lane in (2, 5):
        case, capture = observations[lane]
        require(
            case.slot == lane
            and case.run == first.run
            and case.receiver == first.receiver
            and case.preview_pin == first.preview_pin,
            "PAIR",
        )
        verified[lane] = _inspect(case, capture, issuance._clock(case, current))
    # The first archive may have changed during the second replay.
    pins = {}
    for lane, (publication, candidate) in verified.items():
        case, capture = observations[lane]
        require(_candidate(case, capture, current) == candidate, "CHANGED")
        require(read(candidate.claim / "publication.json") == publication, "PUBLICATION")
        checked(candidate.folder / "host.json", publication["certificate"])
        pins[str(lane)] = publication["certificate"]
    require(current().now < verified[2][1].deadline, "EXPIRED")
    return pins
