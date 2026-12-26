"""One offline transition from a verified solo review to a paused successor."""

from copy import deepcopy
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import time
from typing import Callable

from scripts.ops import offline_paper_study_v1 as study, offline_solo_roles_v1 as roles
from scripts.ops.offline_flat_originals_v1 import checked, digest, retain, study as files, workspace
from scripts.ops.paper_evidence_v1 import (
    continuation,
    handover,
    maintenance,
    progression,
    supervisor,
)
from scripts.ops.scheduled_test_slots_v1 import manual

from . import settlement
from .common import require

PAIR = ("mandate", "reviewer")


@dataclass(frozen=True)
class Followup:
    roster: dict
    preview: Path
    pin: str
    sources: dict
    snapshot: Callable
    mandate_sign: Callable
    reviewer_sign: Callable


def plan(schedule, pin, sources):
    """Separate owner commitment to this transition, never inherited from observation."""
    return digest(
        dict(
            schema="solo.followup.v1",
            schedule=schedule,
            preview=pin,
            sources={k: str(v) for k, v in sources.items()},
            action="OBSERVE",
            arm="wait",
            authority="NONE",
        )
    )


def advance(root, pin, generation, followup):
    """May also be retried by the offline coordinator after the old timer exits."""
    from scripts.ops.paper_evidence_v1.service import _claim

    require(type(followup) is Followup, "FOLLOWUP")
    record = supervisor._schedule(root, pin)
    trust = record["trust"]
    require(
        settlement.rehearsal(trust)
        and generation == digest(trust)
        and Path(trust["checkout"]) == Path.cwd()
        and trust["batch"]["key"] == trust["calendar"]["development"][0],
        "PREDECESSOR",
    )
    roster, profile = roles.validated(followup.roster)
    preview, target_pin = followup.preview, followup.pin
    sources = progression._sources(followup.sources)
    require(
        roster["plan"] == plan(pin, target_pin, sources)
        and roster["keys"] == trust["keys"]
        and roster["revision"] == trust["revision"],
        "FOLLOWUP_PROFILE",
    )
    base = manual.BASE.parent
    workspace(base)
    target = progression._preview(preview, target_pin, trust["keys"], 1)
    destination = Path(target["supervisor"])
    require(
        settlement.rehearsal(target)
        and roster["starts"] <= trust["batch"]["opens"]
        and all(target[k] == trust[k] for k in ("calendar", "revision", "checkout", "package"))
        and trust["review_at"] < target["batch"]["opens"]
        and target["review_at"] < roster["expires"]
        and all(
            p.is_relative_to(base)
            for p in (root, preview, destination, Path(target["series"]), *sources.values())
        ),
        "FOLLOWUP_SCOPE",
    )
    result = root / "service-result.json"
    maintenance._file(result)
    with result.open("rb") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        receipt = files.read_v1(result)
        claim = _claim(pin, generation)
        require(
            receipt == dict(claim, status="REVIEW_CALLED", review=receipt.get("review"))
            and study.is_digest_v1(receipt["review"]),
            "REVIEW_RECEIPT",
        )
        settlement.acknowledge(record, claim, existing=receipt)
        assessment = root / "review-plan.json"
        draft = root / "review-draft.json"
        expected = digest(files.read_v1(assessment))
        journal = handover.journal()
        previous = 0

        def guard():
            nonlocal previous
            now = roles._check(roster, profile, followup.snapshot())
            require(
                previous <= now
                and trust["review_at"] <= now <= time.time() < target["batch"]["opens"],
                "FOLLOWUP_CLOCK",
            )
            previous = now
            maintenance.stopped()
            require(
                os.path.samestat(result.lstat(), os.fstat(held.fileno()))
                and not os.path.lexists(root / "recovery-blocked.json")
                and not os.path.lexists(Path(trust["series"]) / "excluded.json")
                and supervisor._schedule(root, pin) == record
                and handover.journal() == journal,
                "FOLLOWUP_CHANGED",
            )
            checked(assessment, expected)
            checked(draft, digest(dict(plan=expected, review=receipt["review"], authority="NONE")))
            checked(result, digest(receipt))
            checked(Path(trust["series"]) / "review.json", receipt["review"])
            return now

        start = guard()
        intent = root / "next-intent.json"
        schedule = destination / "schedule.json"
        done = root / "next-result.json"
        steps = [root / f"next-{name}.json" for name in ("review", "handover", "registration")]
        chain = [intent, *steps, schedule, done]
        flags = [os.path.lexists(path) for path in chain]
        require(not flags[-1] or flags[-2], "LOST_SUCCESSOR")
        require(flags == sorted(flags, reverse=True), "FOLLOWUP_GAP")
        if flags[0]:
            start = files.read_v1(intent)["at"]
        require(type(start) is int and trust["review_at"] <= start <= previous, "FOLLOWUP_CLOCK")
        context = dict(
            profile=profile, at=start, result=digest(receipt), journal=journal, authority="NONE"
        )
        seal = retain(intent, context)

        def authorize(proofs):
            guard()
            checked(intent, seal)
            for path, proof in zip(steps, proofs, strict=True):
                checked(path, digest(dict(intent=seal, signatures=proof, authority="NONE")))

        def approve(name, subject):
            path = root / ("next-" + name + ".json")
            guard()
            if os.path.lexists(path):
                proofs = files.read_v1(path)["signatures"]
            else:
                proofs = {}
                for role, sign in zip(
                    PAIR, (followup.mandate_sign, followup.reviewer_sign), strict=True
                ):
                    proofs[role] = deepcopy(sign(dict(deepcopy(subject), role=role)))
                    guard()
                    study._signed(roster["keys"], proofs, tuple(proofs), subject)
            study._signed(roster["keys"], proofs, PAIR, subject)
            retain(path, dict(intent=seal, signatures=proofs, authority="NONE"))
            return proofs

        refs = [
            dict(
                preview=trust["preview"],
                pin=record["preflight"]["preview"],
                review=receipt["review"],
            )
        ]
        args = (refs, preview, target_pin)
        anchors = trust["keys"]
        options = dict(anchors=anchors, prior=[], at=start)
        if not flags[-2]:
            subject = progression.propose(*args, **options)
            signatures = approve("review", subject)
            progression.verify(*args, **options, signatures=signatures)
            review = dict(refs=refs, prior=[], at=start, signatures=signatures)
            # Do not mistake a completed job for an unloaded launchd label.
            if _timer_present():
                return "FOLLOWUP_PENDING"
            setup = dict(
                anchors=anchors,
                review=review,
                issued=start,
                directory=Path(record["directory"]),
                confirmation=record["preflight"]["accepted"]["transaction"],
                controller=Path(record["controller"]),
                journal_pin=journal,
            )
            subject = progression.handover_request(preview, target_pin, **setup)
            setup.update(endorsement=approve("handover", subject), sources=sources)
            subject = continuation.request(preview, target_pin, **setup)
            signatures = approve("registration", subject)
            continuation.register(
                preview,
                target_pin,
                signatures=signatures,
                **setup,
                before_publish=lambda: authorize(
                    (review["signatures"], setup["endorsement"], signatures)
                ),
            )
        # Reconnect an interrupted publication without requesting fresh signatures.
        guard()
        target_schedule = digest(files.read_v1(schedule))
        successor = supervisor._schedule(destination, target_schedule)
        require(successor["trust"] == target, "FOLLOWUP_TARGET")
        link = successor["continuation"]
        require(
            link["review"]["refs"] == refs
            and link["review"]["prior"] == []
            and link["review"]["at"] == link["issued"] == start
            and link["sources"] == {k: str(v) for k, v in sources.items()}
            and successor["preflight"]["preview"] == target_pin
            and successor["preflight"]["accepted"]["journal"] == journal,
            "FOLLOWUP_LINK",
        )
        supervisor._recheck(successor)
        authorize((link["review"]["signatures"], link["endorsement"], successor["registration"]))
        checked(schedule, target_schedule)
        retain(
            done, dict(intent=seal, schedule=target_schedule, preview=target_pin, authority="NONE")
        )
        return "FOLLOWUP_REGISTERED"


def _timer_present():
    from scripts.ops.paper_evidence_v1.service import LABEL

    ctl = maintenance.ctl
    return os.path.lexists(ctl.agents / (LABEL + ".plist")) or LABEL in ctl.command(
        "launchctl", "list"
    )


def coordinate(root, pin, generation, followup, abort):
    """Independent waiting entry point. Never unload the old service or arm its successor."""
    trust = supervisor._schedule(root, pin)["trust"]
    require(settlement.rehearsal(trust) and digest(trust) == generation, "PREDECESSOR")
    target = progression._preview(followup.preview, followup.pin, trust["keys"], 1)
    deadline = target["batch"]["opens"]
    while not abort.is_set():
        left = deadline - time.time()
        if left <= 0:
            return "FOLLOWUP_EXPIRED"
        if os.path.lexists(root / "service-result.json") and not _timer_present():
            status = files.read_v1(root / "service-result.json")["status"]
            if status != "REVIEW_CALLED":
                return "FOLLOWUP_BLOCKED"
            return advance(root, pin, generation, followup)
        abort.wait(min(30, left))
    return "FOLLOWUP_CANCELLED"
