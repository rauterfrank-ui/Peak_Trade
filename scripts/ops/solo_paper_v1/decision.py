"""Consume a reviewed solo development result in one isolated ranked Paper comparison."""

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
import os
from pathlib import Path
import time
from typing import Callable

from scripts.ops import offline_flat_originals_v1 as originals
from scripts.ops import offline_paper_study_v1 as study, offline_solo_roles_v1 as roles
from scripts.ops.offline_flat_originals_v1 import checked, digest, retain, study as files, workspace
from scripts.ops.paper_evidence_v1 import archive, comparison, maintenance
from scripts.ops.scheduled_test_slots_v1 import manual
from . import training
from .common import require


@dataclass(frozen=True)
class Decision:
    training_roster: dict
    preview: str
    result: str
    session: str
    roster: dict
    snapshot: Callable
    mandate_sign: Callable
    producer_sign: Callable
    reviewer_sign: Callable


def plan(source, preview, result, session):
    """Commit to the entire training receipt and a reserved session, never a caller's model."""
    return digest(
        dict(
            schema="solo.decision.v1",
            source=source,
            preview=preview,
            result=result,
            session=session,
            authority="NONE",
        )
    )


def _source(root, case, roster, profile, pins, revoked):
    """Check both original approvals and model pairs. No training or missing-file repair."""
    workspace(root)
    result = checked(root / "result.json", case.result)
    require(
        result["status"] == "DEVELOPMENT_READY"
        and set(result["pairs"]) == set(training.LANES)
        and digest(
            dict(
                status="DEVELOPMENT_READY",
                pairs=result["pairs"],
                intent=result["intent"],
                automatic_followup=False,
                authority="NONE",
            )
        )
        == case.result,
        "DEVELOPMENT_RESULT",
    )
    intent = checked(root / "intent.json", result["intent"])
    refs = intent["refs"]
    require(
        intent["profile"] == profile
        and intent["authority"] == "NONE"
        and refs[-1]["pin"] == case.preview
        and roster["plan"] == training.plan(case.preview, refs[:-1], [], None),
        "TRAINING_LINK",
    )
    series = training._scope(refs, [], None, roster, root)
    require(
        type(intent["at"]) is int and series[-1]["review_at"] <= intent["at"] < roster["expires"],
        "TRAINING_TIME",
    )
    pins[root / "result.json"] = case.result
    pins[root / "intent.json"] = result["intent"]
    revoked.append(root / (case.result + ".revoked"))
    for ref, trust in zip(refs, series, strict=True):
        folder = Path(trust["series"])
        pins[folder / "review.json"] = ref["review"]
        pins[Path(ref["preview"]) / "preview.json"] = ref["pin"]
        revoked.extend(
            (folder / "excluded.json", Path(trust["supervisor"]) / "recovery-blocked.json")
        )
    selected = []
    for label in training.LANES:
        folder = root / ("lane-" + label)
        key = result["pairs"][label]
        pair = checked(folder / "result.json", key)
        request = archive.request(folder, int(label), pair["request"]["plan"], refs)
        approval = files.read_v1(root / (label + ".approval"))
        require(
            approval["intent"] == result["intent"] and pair["request"] == request,
            "TRAINING_APPROVAL",
        )
        pins[root / (label + ".approval")] = digest(approval)
        pins[folder / "request.json"] = digest(
            dict(body=request, signatures=approval["signatures"])
        )
        pins[folder / "result.json"] = key
        pins[folder / "plan.json"] = request["plan"]
        pins[folder / "development.json"] = pair["development"]
        revoked.append(folder / (key + ".revoked"))
        design, before, after, latest, withdrawals = archive.read_pair(
            folder, key, anchors=roster["keys"]
        )
        revoked.extend(withdrawals)
        for model in (before, after):
            pins[folder / (model["version"] + ".model")] = digest(model)
        if case.session in design["comparison"] + design["replication"]:
            selected.append((folder, key, design, after, latest))
    require(len(selected) == 1, "DECISION_SESSION")
    return selected[0], intent["at"]


def _sign(case, role, subject, guard):
    keys = case.roster["keys"].copy()
    signatures = {}
    for name in (role, "reviewer"):
        sign = getattr(case, name + "_sign")
        signatures[name] = deepcopy(sign(dict(deepcopy(subject), role=name)))
        guard()
        study._signed(keys, signatures, tuple(signatures), subject)
    return signatures


@contextmanager
def _locked(case, *, create):
    require(
        type(case) is Decision
        and not originals._verify_existing.get()
        and originals._draft.get() is None,
        "DECISION",
    )
    old, source = roles.validated(case.training_roster)
    roster, active = roles.validated(case.roster)
    require(
        study.is_digest_v1(case.preview)
        and study.is_digest_v1(case.result)
        and roster["plan"] == plan(source, case.preview, case.result, case.session)
        and all(roster[k] == old[k] for k in ("owner", "revision", "programs", "keys")),
        "DECISION_PROFILE",
    )
    base = manual.BASE.parent
    workspace(base)
    root = base / ("training-" + case.preview)
    target = base / ("decision-" + digest(case.session))
    with maintenance.locked(root / "result.json") as locks:
        pins = {}
        revoked = []
        previous = 0

        def guard():
            nonlocal previous
            now = roles._check(roster, active, case.snapshot())
            require(
                roles.fingerprint(case.roster) == active
                and roles.fingerprint(case.training_roster) == source,
                "DECISION_CHANGED",
            )
            wall = time.time()
            require(previous <= wall and now <= wall < roster["expires"], "DECISION_CLOCK")
            previous = wall
            locks()
            archive._check_stopped(revoked)
            for path, key in pins.items():
                checked(path, key)
            return wall

        guard()
        (folder, key, design, after, latest), trained = _source(
            root, case, old, source, pins, revoked
        )
        now = guard()
        require(
            trained <= now and latest <= now and after["versions"][-1]["known"] < now,
            "DECISION_TIME",
        )
        if create:
            target.mkdir(mode=0o700, exist_ok=True)
        workspace(target)
        path = target / "availability.json"
        evidence = target / "inputs.json"
        done = target / "decision.json"
        flags = [os.path.lexists(p) for p in (path, evidence, done)]
        require(flags == sorted(flags, reverse=True), "DECISION_GAP")
        stored = files.read_v1(path) if flags[0] or not create else None
        start = now if stored is None else stored["note"]["available"]
        note = comparison.availability(key, case.session, start, roster["expires"])
        revoked.append(folder / (digest(note) + ".revoked"))
        require(
            study._time(start) and max(roster["starts"], trained) <= start <= now, "DECISION_TIME"
        )
        guard()
        if stored is None:
            signatures = _sign(case, "mandate", note, guard)
            ready = guard()
        else:
            signatures, ready = stored["signatures"], stored["ready"]
            study._signed(roster["keys"], signatures, ("mandate", "reviewer"), note)
            require(study._time(ready) and start <= ready <= now, "DECISION_TIME")
        body = dict(
            profile=active,
            training=case.result,
            note=note,
            signatures=signatures,
            ready=ready,
            authority="NONE",
        )
        binding = dict(schema="solo.pair_ready.v1", availability=digest(body), authority="NONE")
        if stored is None:
            body["approval"] = _sign(case, "mandate", binding, guard)
            retain(path, body)
        else:
            body["approval"] = stored["approval"]
            study._signed(roster["keys"], body["approval"], ("mandate", "reviewer"), binding)
        pins[path] = digest(body)
        guard()
        yield body, folder, design, after, latest, evidence, done, pins, guard
        guard()


@study.accounting_decimal_context_v1()
def prepare(case):
    """Freeze availability before accepting the independent Paper input stream."""
    with _locked(case, create=True) as state:
        body, *_ = state
        return digest(body)


@study.accounting_decimal_context_v1()
def consume(case, availability, profile, samples):
    """Reopen the frozen pair, attest the ranked inputs and preserve the original decision."""
    profile, samples = deepcopy(profile), tuple(samples)
    with _locked(case, create=False) as state:
        body, folder, design, after, latest, evidence, done, pins, guard = state
        require(digest(body) == availability, "DECISION_LINK")
        note = body["note"]
        keys = case.roster["keys"].copy()
        comparison.validate_entry(design, after, latest, note, profile, samples)
        first = samples[0].market
        require(
            body["ready"] < min(first.market_event_unix, first.book_event_unix)
            and samples[-1].booked <= guard(),
            "DECISION_WINDOW",
        )
        subject = comparison.evidence(note, profile, samples)
        if os.path.lexists(evidence):
            proofs = files.read_v1(evidence)["signatures"]
            study._signed(keys, proofs, ("producer", "reviewer"), subject)
        else:
            proofs = _sign(case, "producer", subject, guard)
        require(subject == comparison.evidence(note, profile, samples), "DECISION_CHANGED")
        pins[evidence] = retain(
            evidence,
            dict(availability=availability, inputs=subject, signatures=proofs, authority="NONE"),
        )
        guard()
        decision = comparison.compare(
            folder,
            note,
            profile,
            samples,
            anchors=keys,
            signatures=body["signatures"],
            evidence_signatures=proofs,
        )
        guard()
        # A replay can have new attempt receipts. Never replace the original trace.
        previous = files.read_v1(done) if os.path.lexists(done) else None
        original = decision if previous is None else previous["decision"]
        require(
            comparison._decision_key(original) == comparison._decision_key(decision),
            "DECISION_DRIFT",
        )
        receipt = dict(
            schema="solo.paper_decision.v1",
            inputs=pins[evidence],
            decision=digest(original),
            profile=body["profile"],
            authority="NONE",
            automatic_followup=False,
        )
        if previous is None:
            signatures = _sign(case, "producer", receipt, guard)
        else:
            signatures = previous["signatures"]
            study._signed(keys, signatures, ("producer", "reviewer"), receipt)
        guard()
        pins[done] = retain(done, dict(receipt=receipt, signatures=signatures, decision=original))
        return pins[done]


def run(case, receive):
    """One offline handover. The provider only supplies the profile and ordered observations."""
    pin = prepare(case)
    profile, samples = receive(case.session)
    return consume(case, pin, profile, samples)


def after_review(training_case, current, *, authorize, receive):
    """Continue a final four-slot review without manually exporting either model."""
    require(training_case.successor is None, "FINAL_ONLY")
    source = roles.fingerprint(training_case.roster)
    preview = current["pin"]
    result = training.advance(training_case, current)
    case = authorize(result)
    require(
        type(case) is Decision
        and case.preview == preview
        and case.result == result
        and roles.fingerprint(case.training_roster) == source,
        "DECISION_HANDOVER",
    )
    return run(case, receive)
