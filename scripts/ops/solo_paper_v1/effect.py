"""One bounded ranked Paper verdict and one independent next read. Never install a model."""

from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from typing import Callable

from scripts.ops import offline_paper_adoption_v1 as adoption, offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import (
    Sample,
    checked,
    digest,
    retain,
    study as files,
    workspace,
)
from scripts.ops.paper_evidence_v1 import archive, calendar, comparison, maintenance
from scripts.ops.scheduled_test_slots_v1 import manual
from . import decision
from .common import require, roles


@dataclass(frozen=True)
class Tape:
    profile: dict
    prefix: tuple
    later: tuple


@dataclass(frozen=True)
class Reviewed:
    roster: dict
    pin: str
    tape: Tape


@dataclass(frozen=True)
class Effect:
    training_roster: dict
    preview: str
    result: str
    session: str
    roster: dict
    snapshot: Callable
    mandate_sign: Callable
    producer_sign: Callable
    reviewer_sign: Callable


def plan(source, preview, result, session, reviews):
    return digest(
        dict(
            schema="solo.effect.v1",
            source=source,
            preview=preview,
            result=result,
            first=session,
            reviews=[r.pin for r in reviews],
            authority="NONE",
        )
    )


def reservation(result, first, label):
    require(label in adoption.CALENDAR, "TRIAL")
    return "study:" + digest([result, first, label])[:40]


def _check_tape(design, name, tape, earliest, cutoff):
    require(
        type(tape) is Tape
        and type(tape.prefix) is tuple
        and tape.prefix
        and type(tape.later) is tuple,
        "TAPE",
    )
    rows = tape.prefix + tape.later
    require(
        all(
            type(s) is Sample
            and earliest < min(s.market.market_event_unix, s.market.book_event_unix)
            and s.booked <= cutoff
            and s.market.slot.quote_currency == design["quote"]
            for s in rows
        ),
        "EFFECT_WINDOW",
    )
    comparison._validate_ranked(design, name, tape.profile, rows)
    return rows[-1].booked


def _review(case, record, name, key, design, after, latest, folder, pins, revoked):
    """Authenticate the actual stage-ten decision, including the original attempt receipts."""
    roster, active = roles.validated(record.roster)
    require(
        all(roster[k] == case.roster[k] for k in ("owner", "revision", "programs", "keys"))
        and roster["plan"]
        == decision.plan(roles.fingerprint(case.training_roster), case.preview, case.result, name),
        "DECISION_PROFILE",
    )
    root = folder.parent.parent / ("decision-" + digest(name))
    workspace(root)
    ready, inputs, done = [root / (k + ".json") for k in ("availability", "inputs", "decision")]
    packet = checked(done, record.pin)
    original = packet["decision"]
    receipt = packet["receipt"]
    pins[done] = record.pin
    pins[inputs] = receipt["inputs"]
    evidence = checked(inputs, pins[inputs])
    pins[ready] = evidence["availability"]
    body = checked(ready, pins[ready])
    note = body["note"]
    keys = roster["keys"]
    approval = body.pop("approval")
    study._signed(
        keys,
        approval,
        ("mandate", "reviewer"),
        dict(schema="solo.pair_ready.v1", availability=digest(body), authority="NONE"),
    )
    study._signed(keys, body["signatures"], ("mandate", "reviewer"), note)
    study._signed(keys, evidence["signatures"], ("producer", "reviewer"), evidence["inputs"])
    study._signed(keys, packet["signatures"], ("producer", "reviewer"), receipt)
    tape = record.tape
    first = tape.prefix[0].market
    require(
        body["profile"] == active
        and body["authority"] == "NONE"
        and body["training"] == case.result
        and study._time(note["available"])
        and study._time(body["ready"])
        and note == comparison.availability(key, name, note["available"], roster["expires"])
        and roster["starts"]
        <= note["available"]
        <= body["ready"]
        < min(first.market_event_unix, first.book_event_unix)
        and original["availability"] == note
        and evidence["inputs"] == comparison.evidence(note, tape.profile, tape.prefix)
        and receipt
        == dict(
            schema="solo.paper_decision.v1",
            inputs=pins[inputs],
            decision=digest(original),
            profile=active,
            authority="NONE",
            automatic_followup=False,
        ),
        "DECISION_LINK",
    )
    comparison.validate_entry(design, after, latest, note, tape.profile, tape.prefix)
    revoked.extend([folder / (digest(note) + ".revoked"), root / (record.pin + ".revoked")])
    return original


def _account(arm, events, continuation, measured):
    """Follow only the actual simulated opening. Never substitute a hypothetical quote score."""
    event = events[-1]
    result = event["result"]
    fill = result.get("fill")
    prediction = study._prediction(event)
    arm.account = arm.session.accounting
    require(
        arm.account.to_durable_dict() == event["account"]
        and (arm.account.position is not None) == bool(fill),
        "OPENING",
    )
    problems = []
    if not measured:
        problems.append("UNMEASURED")
    if result["status"] == "BLOCKED" or (
        result.get("entry_review", {}).get("paper_comparison") or {}
    ).get("blocked"):
        problems.append("BLOCKED")
    if fill:
        require(
            prediction
            and prediction["choice"] == "ENTER"
            and arm.account.fill_order == [fill["fill_id"]],
            "FILL",
        )
        arm.position = dict(source=digest(event["point"]), prediction=prediction, fill=fill)
        for sample in continuation:
            source = digest(sample.evidence())
            row, closing = arm.step(sample, source)
            state = arm.apply(row, closing, sample.market, source)
            events.append(dict(account=state))
            if arm.issue or arm.position is None:
                break
        if arm.issue or arm.position is not None:
            problems.append(arm.issue or "OPEN")
    net, drawdown = study._account(events)
    return dict(
        net=None if arm.account.position else str(net),
        drawdown=str(drawdown),
        forecasts=int(prediction is not None),
        problems=problems,
        fills=len(arm.account.fill_order),
        account=digest(events[-1]["account"]),
    )


def _pair(design, models, note, tape, revoked, original=None):
    rows = tape.prefix + tape.later
    inputs = comparison.evidence(note, tape.profile, tape.prefix)
    replay, arms, runs = comparison._simulate(
        design, note, tape.profile, tape.prefix, inputs, *models, revoked
    )
    frozen = original if original is not None else replay
    key = comparison._decision_key(replay)
    require(comparison._decision_key(frozen) == key, "DECISION_DRIFT")
    outcome = dict(status="UNMEASURED", reason="NO_FORECAST", scores=None, observation=None)
    if all((replay["arms"][k]["comparison"] or {}).get("prediction") for k in ("before", "after")):
        proof = comparison.followup_evidence(frozen, tape.later)
        outcome = comparison._settle(
            frozen,
            replay,
            design,
            tape.profile,
            tape.prefix,
            tape.later,
            proof,
            revoked,
            arms["wait"].session,
        )
    continuation = rows[replay["index"] + 1 :]
    accounts = {
        k: _account(arm, runs[k], continuation, outcome["status"] == "MEASURED")
        for k, arm in arms.items()
    }
    require(accounts["wait"]["fills"] == 0 and accounts["wait"]["net"] == "0", "CONTROL")
    return dict(
        session=note["session"],
        decision=key,
        arms=accounts,
        measurement={k: outcome[k] for k in ("status", "reason", "scores", "observation")},
    )


def _probe(design, name, tape, model):
    require(not tape.later, "PROBE")
    with TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        workspace(base)
        arm = comparison.cycle.Portfolio(
            base / "reader", name, design, tape.prefix[0].market, model, selections=[tape.profile]
        )
        for i, sample in enumerate(tape.prefix):
            event = comparison._step(arm, sample, model)
            prediction = study._prediction(event)
            if prediction:
                require(
                    i == len(tape.prefix) - 1 and prediction["model"] == model["version"], "READER"
                )
                return dict(
                    session=name,
                    index=i,
                    model=prediction["model"],
                    gross=prediction["gross"],
                    choice=prediction["choice"],
                    prediction=digest(prediction),
                    action=study._action(event),
                )
    raise ValueError("SOLO_NO_READER")


def _proposal(design, models, sessions):
    phases = {
        phase: study._phase(design, phase, sessions) for phase in ("comparison", "replication")
    }
    changed = models[0]["versions"][-1]["gross"] != models[1]["versions"][-1]["gross"]
    return dict(
        phases=phases,
        sessions=sessions,
        quote=design["quote"],
        changed=changed,
        proposal_only=changed and all(not p["reasons"] for p in phases.values()),
        authority="NONE",
    )


def _fallback(order, binding):
    return dict(
        outcome="ROLLBACK",
        selected=order["previous"],
        binding=binding,
        skipped=list(adoption.PAIRS),
        authority="NONE",
        training_target=False,
    )


@study.accounting_decimal_context_v1()
def run(case, reviews, receive):
    """Assess one entire predeclared history, then obtain only the required fresh inputs."""
    with _assessment(case, reviews, receive) as result:
        return result.pin


@dataclass(frozen=True)
class _Result:
    pin: str
    target: Path
    design: dict
    lane: int
    model: dict
    at: float
    guard: Callable
    pins: dict
    revoked: list


@contextmanager
def _assessment(case, reviews, receive):
    require(
        type(case) is Effect
        and type(reviews) is tuple
        and reviews
        and all(type(r) is Reviewed for r in reviews)
        and not decision.originals._verify_existing.get()
        and decision.originals._draft.get() is None,
        "EFFECT",
    )
    old, source = roles.validated(case.training_roster)
    roster, active = roles.validated(case.roster)
    require(
        study.is_digest_v1(case.preview)
        and study.is_digest_v1(case.result)
        and all(roster[k] == old[k] for k in ("owner", "revision", "keys", "programs"))
        and roster["plan"] == plan(source, case.preview, case.result, case.session, reviews),
        "EFFECT_PROFILE",
    )
    base = manual.BASE.parent
    workspace(base)
    root = base / ("training-" + case.preview)
    with maintenance.locked(root / "result.json") as locks:
        pins = {}
        revoked = []
        previous = 0

        def guard():
            nonlocal previous
            now = roles._check(roster, active, case.snapshot())
            wall = time.time()
            require(
                previous <= wall
                and now <= wall < roster["expires"]
                and roles.fingerprint(case.roster) == active
                and roles.fingerprint(case.training_roster) == source,
                "EFFECT_CLOCK",
            )
            previous = wall
            locks()
            archive._check_stopped(revoked)
            for path, key in pins.items():
                checked(path, key)
            return wall

        guard()
        (folder, key, design, after, latest), trained = decision._source(
            root, case, old, source, pins, revoked
        )
        keys = roster["keys"]
        pair = checked(folder / "result.json", key)
        models = decision.originals.models(folder, pair["request"]["plan"], pair["development"])
        names = design["comparison"] + design["replication"]
        require(
            case.session == names[0] and len(reviews) == len(names) and trained <= guard(),
            "EFFECT_INVENTORY",
        )
        lane = pair["request"]["lane"]
        trial_names = {
            label: f"scheduled-{calendar.reserved(reservation(case.result, case.session, label), roster['revision'])}-s{lane}"
            for label in adoption.CALENDAR
        }
        require(
            len(set(trial_names.values()) - set(names + design["development"])) == len(trial_names),
            "RESERVATION",
        )
        prior = design["target"]["holdout"]
        originals = {}
        for name, record in zip(names, reviews, strict=True):
            prior = _check_tape(design, name, record.tape, prior, guard())
            originals[name] = _review(
                case, record, name, key, design, after, latest, folder, pins, revoked
            )
            require(prior < originals[name]["availability"]["expires"], "EXPIRED")
        target = base / ("effect-" + digest([case.result, lane]))
        if os.path.lexists(target / "rounds"):
            require((target / "result.json").is_file(), "EFFECT_GAP")
        target.mkdir(mode=0o700, exist_ok=True)
        workspace(target)
        parent = active
        stages = (
            "history",
            "proposal",
            "mandate",
            *adoption.PAIRS,
            "choice",
            adoption.PROBE,
            "result",
        )
        existing = {name for name in stages if os.path.lexists(target / (name + ".json"))}
        visited = set()
        stamp = prior

        def seal(stage, value, role):
            nonlocal parent, stamp
            path = target / (stage + ".json")
            now = guard()
            if stage in existing:
                stored = files.read_v1(path)
                at = stored["body"]["at"]
                signatures = stored["signatures"]
            else:
                require(not existing.difference(visited), "EFFECT_GAP")
                at = now
            require(study._time(at) and max(stamp, roster["starts"]) <= at <= now, "EFFECT_TIME")
            body = dict(
                schema="solo.paper_effect.v1",
                stage=stage,
                parent=parent,
                value=digest(value),
                at=at,
                authority="NONE",
                automatic_followup=False,
            )
            if stage not in existing:
                signatures = decision._sign(case, role, body, guard)
            study._signed(keys, signatures, (role, "reviewer"), body)
            guard()
            packet = dict(body=body, signatures=signatures, value=value)
            parent = digest(packet) if stage in existing else retain(path, packet)
            pins[path] = parent
            revoked.append(target / (parent + ".revoked"))
            visited.add(stage)
            stamp = at
            guard()
            return checked(path, parent)["value"]

        history = {
            name: comparison.followup_evidence(originals[name], record.tape.later)
            for name, record in zip(names, reviews, strict=True)
        }
        seal("history", history, "producer")
        sessions = {}
        for name, record in zip(names, reviews, strict=True):
            original = originals[name]
            sessions[name] = _pair(
                design, models, original["availability"], record.tape, revoked, original
            )
            require(
                history[name] == comparison.followup_evidence(original, record.tape.later),
                "INPUT_CHANGED",
            )
        proposal = seal("proposal", _proposal(design, models, sessions), "producer")

        def fresh(label):
            name = trial_names[label]
            now = guard()
            if label in existing:
                stored = files.read_v1(target / (label + ".json"))
                start = stored["value"]["note"]["available"]
            else:
                require(not existing.difference(visited), "EFFECT_GAP")
                start = now
            require(study._time(start) and stamp <= start <= now, "TRIAL_TIME")
            note = comparison.availability(key, name, start, min(start + 7200, roster["expires"]))
            revoked.append(folder / (digest(note) + ".revoked"))
            guard()
            tape = receive(name)
            end = _check_tape(design, name, tape, start, guard())
            require(end < note["expires"], "TRIAL_WINDOW")
            proof = comparison.evidence(note, tape.profile, tape.prefix + tape.later)
            seal(label, dict(note=note, inputs=proof, prefix=len(tape.prefix)), "producer")
            require(end <= stamp, "TRIAL_TIME")
            return tape, note, proof

        order = dict(
            previous=models[0]["version"],
            candidate=after["version"],
            sessions=trial_names,
            quote=design["quote"],
            authority="NONE",
        )
        if proposal["proposal_only"]:
            seal("mandate", order, "mandate")
            binding = parent
            trials = {}
            for label in adoption.PAIRS:
                tape, note, proof = fresh(label)
                trials[label] = _pair(design, models, note, tape, revoked)
                require(
                    proof == comparison.evidence(note, tape.profile, tape.prefix + tape.later),
                    "INPUT_CHANGED",
                )
                if adoption.stop_trial(design, trials[label]["arms"]):
                    break
            verdict = adoption.verdict_for(design, order, binding, trials)
        else:
            verdict = _fallback(order, parent)
        require(not (existing - visited).intersection(("mandate", *adoption.PAIRS)), "EFFECT_GAP")
        choice = seal("choice", verdict, "mandate")
        selection = parent
        version = choice["selected"]
        model = files.load(folder / (version + ".model"), version)
        tape, note, proof = fresh(adoption.PROBE)
        reader = _probe(design, note["session"], tape, model)
        require(proof == comparison.evidence(note, tape.profile, tape.prefix), "INPUT_CHANGED")
        seal(
            "result",
            dict(
                choice=selection,
                outcome=choice["outcome"],
                reader=reader,
                authority="NONE",
                training_target=False,
            ),
            "producer",
        )
        yield _Result(parent, target, design, lane, model, stamp, guard, pins, revoked)
        guard()


def collect(first, *, next_case, entry, followup):
    """Read the fixed calendar from training. Request later points only after a signed decision."""
    with decision._locked(first, create=True) as state:
        ready, _, design, *_ = state
        names = design["comparison"] + design["replication"]
        require(first.session == names[0], "FIRST_SESSION")
        availability = digest(ready)
    source = roles.fingerprint(first.training_roster)
    reviews = []
    current = first
    for name in names:
        if reviews:
            current = next_case(name)
            require(
                type(current) is decision.Decision
                and current.session == name
                and current.preview == first.preview
                and current.result == first.result
                and roles.fingerprint(current.training_roster) == source,
                "EFFECT_HANDOVER",
            )
            availability = decision.prepare(current)
        profile, samples = entry(name)
        prefix = tuple(samples)
        pin = decision.consume(current, availability, profile, prefix)
        later = tuple(followup(name, pin))
        reviews.append(Reviewed(current.roster, pin, Tape(profile, prefix, later)))
    return tuple(reviews)


def after_decisions(first, *, next_case, entry, followup, authorize, receive):
    """One bounded offline handover, without a caller-selected model or verdict."""
    source = roles.fingerprint(first.training_roster)
    reviews = collect(first, next_case=next_case, entry=entry, followup=followup)
    case = authorize(tuple(r.pin for r in reviews))
    require(
        type(case) is Effect
        and case.preview == first.preview
        and case.result == first.result
        and case.session == first.session
        and roles.fingerprint(case.training_roster) == source,
        "EFFECT_HANDOVER",
    )
    return run(case, reviews, receive)
