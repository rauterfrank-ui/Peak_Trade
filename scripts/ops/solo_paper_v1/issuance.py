"""One automatic Paper observation grant per isolated rehearsal slot. No dispatch."""

from contextlib import closing
from copy import deepcopy
import os
from pathlib import Path
import sqlite3

from scripts.ops.autonomy_control_v1.entwicklungsakte import write
from scripts.ops.offline_flat_originals_v1 import digest, workspace
from scripts.ops.offline_paper_study_v1 import _signed
from scripts.ops.scheduled_test_slots_v1.journal import RECEIVER_MAX_AGE_S

from . import assess_request
from .common import order_for, proposed, read, request, require, roles, verify

PAIR = ("mandate", "reviewer")


def rehearsal_receiver(receiver):
    """Bind the signed preview to an inert descriptor instead of an installed program."""
    return digest(dict(schema="solo.offline_receiver.v1", root=str(receiver), authority="NONE"))


def _paths(case, inputs):
    trust, entry, req, _, _ = inputs
    series = Path(trust["series"])
    folder = Path(entry["archive"]) / "requests" / req["facts"]["session"]
    root = case.receiver.parent.parent
    workspace(root)
    require(
        trust["receiver_sha256"] == rehearsal_receiver(case.receiver)
        and trust["keys"] == case.roster["keys"]
        and all(p.is_relative_to(root) for p in (series, folder, case.preview))
        and folder.resolve(strict=True) == folder
        and (folder / "request.json").stat().st_nlink == 1,
        "ISOLATION",
    )
    return series / f"solo-issue-{case.slot}", folder


def _preparing(case, inputs, claim, folder):
    """Check the isolated pre-dispatch row. This never enqueues or simulates approval."""
    series = claim.parent
    require(
        not any(
            os.path.lexists(p)
            for p in (
                folder / "release.json",
                series / "closed.json",
                series / f"slot-{case.slot}",
                series / f"paper-order-{case.slot}.json",
                case.receiver.parent / "PAUSE",
                case.receiver.parent.parent / "scheduled-learning-v1" / "PAUSE",
            )
        ),
        "STOPPED",
    )
    db_path = case.receiver / "jobs.sqlite"
    require(db_path.resolve(strict=True) == db_path and db_path.stat().st_nlink == 1, "DATABASE")
    run = case.run
    facts = inputs[2]["facts"]
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        rows = db.execute(
            """SELECT h.root, h.max_age, r.source, r.first_attempt, r.deadline,
                      m.request_key, m.revision, m.created, j.session, j.surface, j.seconds,
                      j.state, j.binding, j.updated
               FROM host h, runs r JOIN manual_requests_v1 m ON m.run=r.id
               JOIN jobs j ON j.run=r.id WHERE r.id=? AND j.slot=?""",
            (run.id, case.slot),
        ).fetchall()
    require(
        len(rows) == 1
        and rows[0][:-1]
        == (
            str(case.receiver),
            RECEIVER_MAX_AGE_S,
            run.identity(),
            1,
            run.created + RECEIVER_MAX_AGE_S,
            inputs[0]["batch"]["key"],
            run.sha,
            run.created,
            facts["session"],
            facts["surface"],
            facts["seconds"],
            "PREPARING",
            None,
        )
        and run.created <= rows[0][-1] <= inputs[2]["requested"],
        "PREPARING",
    )


def _intent(case):
    return dict(
        schema="solo.issue.v1",
        profile=roles.fingerprint(case.roster),
        request=case.request_pin,
        session=case.run.session(case.slot),
        authority="NONE",
    )


def _approved(case, inputs, approvals, issued):
    trust, entry, req, _, _ = inputs
    subject = proposed(case, issued, *inputs)
    verify(case.roster, "REQUEST", subject, approvals, earliest=req["requested"], latest=issued)
    order = order_for(case, trust, entry, req, issued)
    require(not os.path.lexists(Path(trust["series"]) / (digest(order) + ".revoked")), "REVOKED")
    return order


def _publication(approvals, grant):
    return dict(decisions=digest(approvals), release=digest(grant), authority="NONE")


def inspect_issue(case, *, snapshot):
    """Verify an existing publication without acquiring the claim or reissuing."""
    case = deepcopy(case)
    record, pin = roles.validated(case.roster)
    now = roles._check(record, pin, snapshot())
    inputs = request(case, now)
    claim, folder = _paths(case, inputs)
    workspace(claim)
    require(read(claim / "intent.json") == _intent(case), "INTENT")
    approvals = read(claim / "decisions.json")
    grant = read(folder / "release.json")
    issued = grant["order"]["issued"]
    require(type(issued) is int and issued <= now, "ISSUED")
    order = _approved(case, inputs, approvals, issued)
    require(
        set(grant) == {"order", "signatures"} and digest(order) == digest(grant["order"]), "ORDER"
    )
    _signed(record["keys"], grant["signatures"], PAIR, order)
    require(read(claim / "publication.json") == _publication(approvals, grant), "PUBLICATION")
    require(roles._check(record, pin, snapshot()) >= now, "CLOCK")
    return dict(order=digest(order), approvals=approvals, authority="NONE")


def _clock(case, snapshot):
    record, pin = roles.validated(case.roster)
    clock = 0

    def current():
        nonlocal clock
        state = snapshot()
        now = roles._check(record, pin, state)
        require(now >= clock, "CLOCK")
        clock = now
        return state

    return current


def _claim(claim, intent):
    # Exclusive even if an earlier process died before the first signature.
    claim.mkdir(mode=0o700)
    fd = os.open(claim.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    write(claim, "intent.json", intent)


def issue_once(case, *, snapshot, mandate_sign, reviewer_sign):
    """The caller supplies the receiver's original request pin. Never retry a claimed slot."""
    case = deepcopy(case)
    current = _clock(case, snapshot)

    def ready():
        inputs = request(case, current().now)
        paths = _paths(case, inputs)
        _preparing(case, inputs, *paths)
        proposed(case, current().now, *inputs)
        return inputs, paths

    _, (claim, folder) = ready()
    _claim(claim, _intent(case))
    approvals = assess_request(
        case, snapshot=current, mandate_sign=mandate_sign, reviewer_sign=reviewer_sign
    )
    workspace(claim)
    write(claim, "decisions.json", approvals)
    issued = current().now

    def reconstruct():
        inputs, paths = ready()
        require(
            paths == (claim, folder)
            and read(claim / "intent.json") == _intent(case)
            and digest(read(claim / "decisions.json")) == digest(approvals),
            "CHANGED",
        )
        return _approved(case, inputs, approvals, issued)

    order = reconstruct()
    signatures = {}
    for role, sign in zip(PAIR, (mandate_sign, reviewer_sign), strict=True):
        proof = deepcopy(sign(dict(deepcopy(order), role=role)))
        _signed(case.roster["keys"], {role: proof}, (role,), order)
        signatures[role] = proof
        require(digest(reconstruct()) == digest(order), "CHANGED")
    grant = dict(order=order, signatures=signatures)
    write(claim, "publication.json", _publication(approvals, grant))
    require(digest(reconstruct()) == digest(order), "CHANGED")
    require(read(claim / "publication.json") == _publication(approvals, grant), "PUBLICATION")
    write(folder, "release.json", grant)
    receipt = inspect_issue(case, snapshot=current)
    require(receipt["order"] == digest(order) and receipt["approvals"] == approvals, "READBACK")
    return receipt
