"""Offline assessment of one proposed continuation of a Paper development series.

No queue entry, service registration, study enrollment or instrument selection.
The original operator path remains restricted to the first development key.
"""

from copy import deepcopy
import os
from pathlib import Path
import time

from scripts.ops import offline_flat_originals_v1 as originals, offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import checked, digest, require, workspace
from scripts.ops.scheduled_test_slots_v1 import manual
from . import archive, calendar, handover, maintenance, registration


def _preview(folder, pin, anchors, index):
    workspace(folder)
    packet = checked(folder / "preview.json", pin)
    trust = packet["trust"]
    require(
        trust["keys"] == anchors
        and trust["preview"] == str(folder)
        and packet["authority"] == "NONE"
        and packet["release"]
        == calendar.item(trust, handover.markers(trust)["paper-evidence.json"]),
        "PREVIEW",
    )
    batch = calendar.verify(trust)
    keys = trust["calendar"]["development"]
    require(index < len(keys) and batch["key"] == keys[index], "PHASE")
    return trust


def _unused(trust):
    require(
        all(not any(Path(trust[k]).iterdir()) for k in ("series", "supervisor")),
        "OCCUPIED",
    )
    _unused_sessions(trust)


def _available(trust, registered):
    if registered is None:
        return _unused(trust)
    root = Path(trust["supervisor"])
    require(not any(Path(trust["series"]).iterdir()), "OCCUPIED")
    require({p.name for p in root.iterdir()} <= {"schedule.json", "service.plist"}, "OCCUPIED")
    checked(root / "schedule.json", registered)
    _unused_sessions(trust)


def _unused_sessions(trust):
    batch = trust["batch"]
    receiver = manual.BASE / "receiver"
    for slot in batch["slots"]:
        name = f"scheduled-{batch['run']}-s{slot}"
        require(
            not os.path.lexists(receiver / name)
            and not os.path.lexists(manual.host.profile_path(receiver / name).parents[1]),
            "SESSION_EXISTS",
        )
        for entry in trust["candidates"].get(str(slot), ()):
            source = Path(entry["archive"])
            require(
                not os.path.lexists(source / "requests" / name)
                and not os.path.lexists(source / (name + ".start"))
                and not os.path.lexists(source / (name + ".observation")),
                "SESSION_EXISTS",
            )
    with manual._reader(manual.Journal(receiver)) as db:
        require(
            not db.execute("SELECT 1 FROM runs WHERE id=?", (batch["run"],)).fetchone()
            and not db.execute(
                "SELECT 1 FROM manual_requests_v1 WHERE request_key=? OR run=?",
                (batch["key"], batch["run"]),
            ).fetchone(),
            "REUSED",
        )
        manual._check_idle(db, manual._owner(db), batch["opens"])


def _observations(ref, current, successor, index, anchors, revoked, parent):
    root = Path(current["series"])
    report = checked(root / "review.json", ref["review"])
    observations = {}
    for lane in (2, 5):
        label = str(lane)
        plan = report["slots"][label]["plan"]
        previous = parent["observations"][label] if parent else None
        prior_end = previous["end"] if previous else None
        trust, source, _, link, end = archive._read(ref, anchors, lane, plan, index, prior_end)
        require(trust == current and end <= current["review_at"], "REVIEW")
        study._check_development(source, {"history": [link]}, anchors)
        entry = next(e for e in current["candidates"][label] if e["plan"] == plan)
        require(
            entry in successor["candidates"][label]
            and (
                not previous
                or (
                    previous["plan"] == plan
                    and previous["archive"] == str(source)
                    and previous["next_session"] == link["session"]
                )
            ),
            "CONTINUITY",
        )
        revoked.append(root / (link["order"] + ".revoked"))
        observations[label] = dict(
            plan=plan,
            archive=str(source),
            session=link["session"],
            end=end,
            export=digest(link),
            decision=link["decision"],
            row=link["row"],
            next_session=f"scheduled-{successor['batch']['run']}-s{label}",
        )
    return observations


def _assess(refs, preview, pin, anchors, prior, at, signatures, *, registered=None):
    refs, anchors, prior, signatures = deepcopy((refs, anchors, prior, signatures))
    require(
        type(refs) is list
        and refs
        and type(prior) is list
        and len(prior) == len(refs) - 1
        and all(set(ref) == {"preview", "pin", "review"} for ref in refs),
        "HISTORY",
    )
    maintenance.stopped()
    target = _preview(preview, pin, anchors, len(refs))
    require(study._time(at) and at <= time.time() < target["batch"]["opens"], "WINDOW")
    _available(target, registered)
    current = _preview(Path(refs[0]["preview"]), refs[0]["pin"], anchors, 0)
    parent = None
    revoked = []
    for index, ref in enumerate(refs):
        if index < len(prior):
            following = refs[index + 1]
            successor = _preview(Path(following["preview"]), following["pin"], anchors, index + 1)
            next_pin = following["pin"]
            assessment = prior[index]
            moment, approvals = assessment["at"], assessment["signatures"]
        else:
            successor, next_pin, moment, approvals = target, pin, at, signatures
        require(
            all(
                current[k] == successor[k]
                for k in ("calendar", "revision", "package", "checkout", "receiver_sha256")
            )
            and study._time(moment)
            and current["review_at"] <= moment < successor["batch"]["opens"],
            "SUCCESSION",
        )
        observations = _observations(ref, current, successor, index, anchors, revoked, parent)
        body = dict(
            schema="paper.next_development_review.v1",
            predecessor=ref,
            parent=digest(parent) if parent else None,
            at=moment,
            observations=observations,
            preview=next_pin,
            batch=successor["batch"],
            action="OBSERVE",
            arm="wait",
            authority="NONE",
            automatic_followup=False,
        )
        if index < len(prior) or signatures is not None:
            require(type(approvals) is dict, "SIGNATURES")
            study._signed(anchors, approvals, ("mandate", "reviewer"), body)
        revoked.append(Path(current["series"]) / (digest(body) + ".revoked"))
        parent, current = body, successor

    for ref in refs:
        previous = checked(Path(ref["preview"]) / "preview.json", ref["pin"])["trust"]
        checked(Path(previous["series"]) / "review.json", ref["review"])
    require(_preview(preview, pin, anchors, len(refs)) == target, "CHANGED")
    _available(target, registered)
    archive._check_stopped(revoked)
    require(at <= time.time() < target["batch"]["opens"], "WINDOW")
    return body, revoked


@study.accounting_decimal_context_v1()
def propose(refs, preview, pin, *, anchors, prior, at):
    """Build the unsigned subject of a separate mandate and reviewer decision.

    refs are the chronological archive references completed so far. prior
    holds one {at, signatures} decision per earlier transition. The signers
    attest the review time. It is not an independent time-stamping service.
    """
    with originals.verify_existing():
        body, _ = _assess(refs, preview, pin, anchors, prior, at, None)
    return body


@study.accounting_decimal_context_v1()
def verify(refs, preview, pin, *, anchors, prior, at, signatures):
    """Reconstruct every signed predecessor and return only a planning receipt."""
    require(type(signatures) is dict, "SIGNATURES")
    with originals.verify_existing():
        body, _ = _assess(refs, preview, pin, anchors, prior, at, signatures)
    return dict(
        assessment=digest(body),
        preview=pin,
        status="REVIEWED_FOR_PLANNING",
        authority="NONE",
        automatic_followup=False,
    )


def _selections(trust, decision, sources):
    """Inspect one coherent publication without choosing, reserving or replacing a slot."""
    # Only the reserved id and revision feed the existing selector. No journal entry.
    batch = trust["batch"]
    projected = manual.Run(batch["run"], trust["revision"], batch["opens"], 1)
    result = {}
    for lane in (2, 5):
        expected = decision["observations"][str(lane)]
        session = expected["next_session"]
        require(projected.session(lane) == session, "SELECTION_SESSION")
        config = manual.host.selection(projected, lane, sources)
        assignment, entry = registration.prospective(trust, lane, config, time.time())
        require(
            entry["plan"] == expected["plan"] and entry["archive"] == expected["archive"],
            "SELECTION_PLAN",
        )
        assignment.require_current_v1(trust["batch"]["opens"])
        result[str(lane)] = dict(
            session=session,
            plan=entry["plan"],
            config=digest(config),
            assignment=assignment.reference(),
            selected_at=assignment.selection.selected_at_wall_time,
            valid_until=assignment.selection.valid_until,
        )
    left, right = (result[k]["assignment"] for k in ("2", "5"))
    require(
        all(
            left[k] == right[k]
            for k in (
                "transition_id",
                "universe_snapshot_id",
                "ranking_snapshot_id",
                "ranking_digest",
            )
        )
        and left["canonical_instrument_id"] != right["canonical_instrument_id"],
        "SELECTION_PUBLICATION",
    )
    return result


@study.accounting_decimal_context_v1()
def _handover(*args, **kwargs):
    with maintenance.locked() as guard:
        body, selection, _, _ = _checked_handover(guard, *args, registered=None, **kwargs)
    return body, selection


def _checked_handover(
    guard,
    preview,
    pin,
    anchors,
    review,
    issued,
    endorsement,
    sources,
    *,
    directory,
    confirmation,
    controller,
    journal_pin,
    registered=None,
):
    """Check a planning decision and the paused installation under the maintenance locks."""
    anchors, review, endorsement = deepcopy((anchors, review, endorsement))
    require(
        type(review) is dict
        and set(review) == {"refs", "prior", "at", "signatures"}
        and type(review["refs"]) is list
        and review["refs"]
        and type(review["signatures"]) is dict
        and study._time(review["at"])
        and study._time(issued)
        and review["at"] <= issued <= time.time(),
        "HANDOVER_REVIEW",
    )
    refs = review["refs"]
    ctl = maintenance.ctl
    with originals.verify_existing():
        trust = _preview(preview, pin, anchors, len(refs))
        require(
            Path(trust["checkout"]) == Path.cwd()
            and not os.path.lexists(ctl.directory / "transaction.json")
            and issued < trust["batch"]["opens"],
            "HANDOVER_SCOPE",
        )
        if registered is None:
            maintenance._rollback_guard(journal_pin)
        else:
            # This timer may itself be loaded. Recheck its exact schedule and journal.
            require(handover.journal() == journal_pin, "JOURNAL_CHANGED")
        release = checked(preview / "preview.json", pin)["release"]
        accepted = handover._installed(
            trust, release, directory, confirmation, controller, journal_pin
        )
        # Check the series after the remote revision lookup, not against a cached receipt.
        decision, revoked = _assess(
            preview=preview, pin=pin, anchors=anchors, registered=registered, **review
        )
        body = dict(
            schema="paper.paused_followup_handover.v1",
            issued=issued,
            assessment=digest(decision),
            review=digest(review),
            preview=pin,
            batch=trust["batch"],
            guard=handover.timers(trust),
            directory=str(directory),
            controller=str(controller),
            accepted=accepted,
            action="OBSERVE",
            arm="wait",
            authority="NONE",
            automatic_followup=False,
        )
        if endorsement is not None:
            study._signed(anchors, endorsement, ("mandate", "reviewer"), body)
        selection = _selections(trust, decision, sources) if sources is not None else None
        # Re-read after the potentially slow package and main checks.
        require(
            handover.acceptance(directory, confirmation, controller, journal_pin) == accepted
            and not os.path.lexists(ctl.directory / "transaction.json")
            and _preview(preview, pin, anchors, len(refs)) == trust,
            "HANDOVER_CHANGED",
        )
        if selection is not None:
            require(_selections(trust, decision, sources) == selection, "SELECTION_CHANGED")
        _available(trust, registered)
        if registered is None:
            maintenance._rollback_guard(journal_pin)
        else:
            # This timer may itself be loaded. Recheck its exact schedule and journal.
            require(handover.journal() == journal_pin, "JOURNAL_CHANGED")
        guard()
        revoked.append(Path(trust["preview"]) / (digest(body) + ".revoked"))
        archive._check_stopped(revoked)
    require(issued <= time.time() < trust["batch"]["opens"], "HANDOVER_WINDOW")
    return body, selection, revoked, decision["observations"]


def handover_request(preview, pin, *, anchors, review, issued, **installation):
    """Unsigned request for separate review of this exact paused installation.

    review carries refs, prior, at and signatures from the planning step.
    The attested issue time must be inside the paused review window.
    """
    body, _ = _handover(preview, pin, anchors, review, issued, None, None, **installation)
    return body


def verify_handover(preview, pin, *, anchors, review, issued, endorsement, **installation):
    """Return an inert review receipt. It is not a schedule or a service handoff."""
    require(type(endorsement) is dict, "HANDOVER_SIGNATURES")
    body, _ = _handover(preview, pin, anchors, review, issued, endorsement, None, **installation)
    return dict(
        status="PAUSED_HANDOVER_REVIEWED",
        handover=digest(body),
        assessment=body["assessment"],
        preview=pin,
        authority="NONE",
        automatic_followup=False,
    )


def verify_selection(
    preview, pin, *, anchors, review, issued, endorsement, sources, **installation
):
    """Compare the paused, endorsed plans to current N5 originals for both Paper slots.

    The observation is separate from the signatures on the handover. The receiver
    must still read N5 again at dispatch. No profile, request or permission is issued.
    """
    require(type(endorsement) is dict, "HANDOVER_SIGNATURES")
    sources = _sources(sources)
    body, selection = _handover(
        preview, pin, anchors, review, issued, endorsement, sources, **installation
    )
    return dict(
        status="PAUSED_SELECTION_MATCHED",
        handover=digest(body),
        assessment=body["assessment"],
        preview=pin,
        slots=selection,
        authority="NONE",
        automatic_followup=False,
    )


def _sources(sources):
    sources = deepcopy(sources)
    receiver = manual.BASE / "receiver"
    require(
        type(sources) is dict
        and set(sources) == {"topology_root", "ranking_root", "universe_root"}
        and all(
            isinstance(p, Path)
            and p.resolve() == p
            and p.is_dir()
            and not p.is_relative_to(receiver)
            and not receiver.is_relative_to(p)
            for p in sources.values()
        ),
        "SELECTION_SOURCES",
    )
    return sources
