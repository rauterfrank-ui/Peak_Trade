"""One independently signed timer per Paper development follow-up.

Planning and paused handover receipts cannot register a timer. Only the exact
schedule (including both N5 publications) may be countersigned. No enqueue,
service activation, marker installation, training or automatic follow-up.
"""

from copy import deepcopy
import os
from pathlib import Path
import time

from scripts.ops import offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import checked, digest, require, retain, verify_existing
from . import handover, maintenance, progression


def _subject(record):
    return dict(
        schema="paper.followup_registration.v1",
        record=digest(record),
        preview=record["preflight"]["preview"],
        batch=record["trust"]["batch"],
        action="OBSERVE",
        arm="wait",
        authority="NONE",
        automatic_followup=False,
    )


def _build(
    guard,
    preview,
    pin,
    *,
    anchors,
    review,
    issued,
    endorsement,
    sources,
    directory,
    confirmation,
    controller,
    journal_pin,
    registered=None,
):
    require(type(endorsement) is dict, "HANDOVER_SIGNATURES")
    require(
        type(review) is dict
        and type(review.get("refs")) is list
        and (
            len(review["refs"]) in (1, 2)
            or (
                len(review["refs"]) in (3, 4)
                and len(checked(preview / "preview.json", pin)["trust"]["calendar"]["development"])
                == 5
            )
        ),
        "FOLLOWUP_PHASE",
    )
    sources = progression._sources(sources)
    body, slots, revoked, observations = progression._checked_handover(
        guard,
        preview,
        pin,
        anchors,
        review,
        issued,
        endorsement,
        sources,
        directory=directory,
        confirmation=confirmation,
        controller=controller,
        journal_pin=journal_pin,
        registered=registered,
    )
    trust = progression._preview(preview, pin, anchors, len(review["refs"]))
    extra = {}
    if len(review["refs"]) >= 3:
        from .walkforward import schedule

        extra["pairs"] = schedule(trust, pin, review, observations)
        for label, pair in extra["pairs"].items():
            revoked.append(Path(observations[label]["archive"]) / "forecasts" / (pair + ".revoked"))
    return dict(
        trust=trust,
        directory=str(directory),
        controller=str(controller),
        preflight=dict(
            preview=pin, accepted=body["accepted"], guard=body["guard"], authority="NONE"
        ),
        continuation=dict(
            **extra,
            review=review,
            issued=issued,
            endorsement=endorsement,
            handover=digest(body),
            sources={k: str(v) for k, v in sources.items()},
            slots=slots,
            observations=observations,
            revocations=[str(p) for p in revoked],
        ),
        authority="NONE",
    )


@study.accounting_decimal_context_v1()
def request(preview, pin, **options):
    """Produce a signing subject from the same inputs as progression.verify_selection."""
    with maintenance.locked() as guard:
        return _subject(_build(guard, preview, pin, registered=None, **deepcopy(options)))


@study.accounting_decimal_context_v1()
def register(preview, pin, *, signatures, before_publish=None, **options):
    """Publish only schedule.json, once, while both maintenance locks are held."""
    options, signatures = deepcopy((options, signatures))
    require(type(signatures) is dict, "REGISTRATION_SIGNATURES")
    with maintenance.locked() as guard:
        record = _build(guard, preview, pin, registered=None, **options)
        study._signed(options["anchors"], signatures, ("mandate", "reviewer"), _subject(record))
        trust = record["trust"]
        root = Path(trust["supervisor"])
        record["registration"] = signatures
        if before_publish is not None:
            before_publish()
        progression._unused(trust)
        maintenance._rollback_guard(options["journal_pin"])
        guard()
        _valid(record)
        require(time.time() < trust["batch"]["opens"], "HANDOVER_WINDOW")
        return retain(root / "schedule.json", record)


def verify_record(record):
    """Pure check. Recovery and emergency stop must never need live N5 or an archive."""
    trust = record["trust"]
    if trust["batch"]["key"] == trust["calendar"]["development"][0]:
        require("continuation" not in record and "registration" not in record, "FIRST_ONLY")
        return
    require(
        "continuation" in record and type(record.get("registration")) is dict, "FOLLOWUP_REQUIRED"
    )
    follow = record["continuation"]
    index = len(follow["review"]["refs"])
    require(
        (
            (index in (1, 2) and "pairs" not in follow)
            or (
                index in (3, 4)
                and len(trust["calendar"]["development"]) == 5
                and type(follow.get("pairs")) is dict
                and set(follow["pairs"]) == {"2", "5"}
                and all(study.is_digest_v1(k) for k in follow["pairs"].values())
            )
        )
        and trust["batch"]["key"] == trust["calendar"]["development"][index]
        and trust["batch"]["slots"] == [1, 2, 4, 5]
        and set(follow["slots"]) == {"2", "5"},
        "FOLLOWUP_PHASE",
    )
    unsigned = {k: v for k, v in record.items() if k != "registration"}
    study._signed(
        trust["keys"], record["registration"], ("mandate", "reviewer"), _subject(unsigned)
    )


def _valid(record):
    follow = record["continuation"]
    preview = Path(record["trust"]["preview"])
    key = digest(_subject({k: v for k, v in record.items() if k != "registration"}))
    require(
        not any(os.path.lexists(p) for p in follow["revocations"])
        and not os.path.lexists(preview / (key + ".revoked")),
        "REVOKED",
    )


@study.accounting_decimal_context_v1()
def recheck(record):
    """Before the first lease, replay the signed history under the original pins."""
    trust = record["trust"]
    proof = record["continuation"]
    check = record["preflight"]
    accepted = check["accepted"]
    with maintenance.locked() as guard:
        rebuilt = _build(
            guard,
            Path(trust["preview"]),
            check["preview"],
            anchors=trust["keys"],
            review=proof["review"],
            issued=proof["issued"],
            endorsement=proof["endorsement"],
            sources={k: Path(v) for k, v in proof["sources"].items()},
            directory=Path(record["directory"]),
            controller=Path(record["controller"]),
            confirmation=accepted["transaction"],
            journal_pin=accepted["journal"],
            registered=digest(record),
        )
        require(
            digest(dict(rebuilt, registration=record["registration"])) == digest(record),
            "PREFLIGHT_CHANGED",
        )
        _valid(record)


def current(record):
    """Revalidate before ready and handoff, while the target run must still be unused."""
    trust = record["trust"]
    follow = record["continuation"]
    for ref in follow["review"]["refs"]:
        previous = checked(Path(ref["preview"]) / "preview.json", ref["pin"])["trust"]
        series = Path(previous["series"])
        report = checked(series / "review.json", ref["review"])
        # Replay the four original claims read-only, even if a source disappeared
        # after the full cold review. Never recreate the closure or inventory.
        with verify_existing():
            require(
                handover.calendar.close(series, previous["batch"]) == report["inventory"], "HISTORY"
            )
    if "pairs" in follow:
        from .walkforward import schedule

        require(
            schedule(
                trust, record["preflight"]["preview"], follow["review"], follow["observations"]
            )
            == follow["pairs"],
            "FORECAST_CHANGED",
        )
    sources = progression._sources({k: Path(v) for k, v in follow["sources"].items()})
    selection = progression._selections(trust, follow, sources)
    require(digest(selection) == digest(follow["slots"]), "SELECTION_CHANGED")
    progression._unused_sessions(trust)
    require(handover.journal() == record["preflight"]["accepted"]["journal"], "JOURNAL_CHANGED")
    _valid(record)


def dispatch(trust, pin, *, lane=None, config=None):
    """The receiver also checks the actual N5 configuration before requesting an order."""
    from .supervisor import _schedule

    record = _schedule(Path(trust["supervisor"]), pin)
    require(record["trust"] == trust, "SCHEDULE")
    _valid(record)
    if lane is not None:
        require(
            digest(config) == record["continuation"]["slots"][str(lane)]["config"],
            "SELECTION_CHANGED",
        )
