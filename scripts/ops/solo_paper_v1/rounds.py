"""Finite, signed Paper generations. No dispatch, scheduler, or operating model pointer."""

from dataclasses import dataclass
import os
from typing import Callable

from scripts.ops import offline_flat_originals_v1 as originals
from scripts.ops.offline_flat_originals_v1 import checked, digest, retain, study as files, workspace
from scripts.ops.paper_evidence_v1 import calendar, comparison
from . import decision, effect
from .common import require, roles

adoption = effect.adoption
study = effect.study


@dataclass(frozen=True)
class Series:
    roster: dict
    holdouts: tuple
    snapshot: Callable
    mandate_sign: Callable
    producer_sign: Callable
    reviewer_sign: Callable


def plan(seed, holdouts):
    """The first verdict and every future development cutoff precede the series."""
    require(
        study.is_digest_v1(seed)
        and type(holdouts) is tuple
        and holdouts
        and all(type(t) is int and study._time(t) for t in holdouts)
        and tuple(sorted(set(holdouts))) == holdouts,
        "ROUND_PLAN",
    )
    return digest(
        dict(schema="solo.rounds.v1", seed=seed, holdouts=list(holdouts), authority="NONE")
    )


def reservation(binding, number, label):
    return "study:" + digest([binding, number, label])[:40]


def _calendar(seed, roster, count):
    design = seed.design
    phases = ("comparison", "replication")
    used = set(design["development"] + design["comparison"] + design["replication"])
    labels = ["development"]
    for phase in phases:
        labels.extend(f"{phase}-{i}" for i in range(len(design[phase])))
    labels.extend(adoption.CALENDAR)
    schedules = []
    for number in range(1, count + 1):
        schedule = {}
        for label in labels:
            key = reservation(roster["plan"], number, label)
            name = f"scheduled-{calendar.reserved(key, roster['revision'])}-s{seed.lane}"
            require(name not in used, "ROUND_COLLISION")
            used.add(name)
            schedule[label] = name
        schedules.append(schedule)
    return schedules


class _Journal:
    """One append-only sequence for this verdict, including non-promotions."""

    def __init__(self, seed, case, roster, active):
        self.committed = {}
        self.seed = seed
        self.case = case
        self.roster = roster
        self.active = active
        self.at = max(seed.at, roster["starts"])
        self.parent = seed.pin
        self.root = seed.target / "rounds"
        self.root.mkdir(mode=0o700, exist_ok=True)
        workspace(self.root)
        self.index = 0
        self.existing = {p.name for p in self.root.iterdir() if p.suffix in (".json", ".model")}

    def guard(self):
        now = roles._check(self.roster, self.active, self.case.snapshot())
        wall = self.seed.guard()
        require(
            max(self.at, now) <= wall < self.roster["expires"]
            and roles.fingerprint(self.case.roster) == self.active,
            "ROUND_CLOCK",
        )
        require(
            all(not p.is_symlink() and p.read_bytes() == raw for p, raw in self.committed.items()),
            "ROUND_CHANGED",
        )
        return wall

    def _existing(self, path):
        present = path.name in self.existing
        require(present or not self.existing, "ROUND_GAP")
        require(os.path.lexists(path) == present, "ROUND_CHANGED")
        self.existing.discard(path.name)
        return present

    def _pin(self, path, key):
        self.committed[path] = path.read_bytes()
        self.seed.revoked.append(self.root / (key + ".revoked"))
        checked(path, key)

    def pending(self):
        path = self.root / f"{self.index:06d}.json"
        if path.name in self.existing:
            return files.read_v1(path)["value"]
        require(not self.existing, "ROUND_GAP")
        return None

    def seal(self, stage, value, role="producer"):
        path = self.root / f"{self.index:06d}.json"
        now = self.guard()
        exists = self._existing(path)
        if exists:
            stored = files.read_v1(path)
            stamp = stored["body"]["at"]
        else:
            stamp = now
        require(study._time(stamp) and self.at <= stamp <= now, "ROUND_TIME")
        body = dict(
            schema="solo.paper_round.v1",
            index=self.index,
            stage=stage,
            profile=self.active,
            parent=self.parent,
            at=stamp,
            value=digest(value),
            authority="NONE",
            automatic_followup=False,
        )
        signatures = (
            stored["signatures"] if exists else decision._sign(self.case, role, body, self.guard)
        )
        study._signed(self.roster["keys"], signatures, (role, "reviewer"), body)
        self.guard()
        packet = dict(body=body, value=value, signatures=signatures)
        self.parent = digest(packet) if exists else retain(path, packet)
        self._pin(path, self.parent)
        self.index += 1
        self.at = stamp
        self.guard()
        return self.parent

    def store(self, target, rows):
        model = files.fit(target, rows)
        version = model["version"]
        path = self.root / (version + ".model")
        self.guard()
        if self._existing(path):
            originals.verify_estimates(target, rows, model)
        else:
            require(
                originals.save_estimate(self.root, target, rows, model) == version, "ROUND_STORE"
            )
        self._pin(path, digest(model))
        self.seed.revoked.append(self.root / (version + ".revoked"))
        return files.load(path, version)


def _extend(log, design, model, observation):
    """Only the split changes. Never edit the original rows or count a rejected update."""
    target = design["target"]
    require(dict(target, holdout=model["plan"]["holdout"]) == model["plan"], "ROUND_TARGET")
    rows = [dict(row, plan=digest(target)) for row in model["rows"]]
    before = log.store(target, rows)
    fields = ("count", "known", "gross", "standard_error")
    require(
        all(
            a[k] == b[k]
            for a, b in zip(model["versions"], before["versions"], strict=True)
            for k in fields
        ),
        "ROUND_ESTIMATE",
    )
    after = log.store(target, [*rows, observation])
    change = comparison._model_change(before, after)
    log.seal(
        "models",
        dict(
            selected=model["version"],
            reference=before["version"],
            candidate=after["version"],
            change=change,
            plan=digest(design),
            authority="NONE",
        ),
    )
    return before, after


def _entry(log, name, design, binding, entry, *, minimum):
    log.seal("available", dict(session=name, binding=binding, minimum=minimum), "mandate")
    stored = log.pending()
    start = log.guard() if stored is None else stored["note"]["available"]
    require(study._time(start) and log.at <= start <= log.guard(), "ROUND_READY")
    note = comparison.availability(binding, name, start, min(start + 7200, log.roster["expires"]))
    log.seed.revoked.append(log.root / (digest(note) + ".revoked"))
    log.guard()
    profile, prefix = entry(name)
    tape = effect.Tape(profile, tuple(prefix), ())
    end = effect._check_tape(design, name, tape, max(minimum, start), log.guard())
    require(end < note["expires"], "ROUND_WINDOW")
    proof = comparison.evidence(note, profile, tape.prefix)
    log.seal("entry", dict(note=note, inputs=proof))
    require(end <= log.at, "ROUND_TIME")
    return note, tape, proof


def _later(log, design, note, tape, proof, decision_value, followup):
    name = note["session"]
    require(proof == comparison.evidence(note, tape.profile, tape.prefix), "ROUND_INPUT")
    pin = log.seal("decision", dict(session=name, decision=decision_value))
    stored = log.pending()
    ready = log.guard() if stored is None else stored["ready"]
    require(study._time(ready) and log.at <= ready <= log.guard(), "ROUND_READY")
    later = tuple(followup(name, pin))
    full = effect.Tape(tape.profile, tape.prefix, later)
    end = effect._check_tape(design, name, full, note["available"], log.guard())
    require(
        end < note["expires"]
        and proof == comparison.evidence(note, tape.profile, tape.prefix)
        and all(min(s.market.market_event_unix, s.market.book_event_unix) > ready for s in later),
        "ROUND_FOLLOWUP",
    )
    evidence = comparison.evidence(note, tape.profile, tape.prefix + later)
    log.seal("followup", dict(ready=ready, inputs=evidence))
    require(
        end <= log.at and evidence == comparison.evidence(note, tape.profile, tape.prefix + later),
        "ROUND_FOLLOWUP",
    )
    return full, evidence


def _observation(design, name, tape):
    # A missing poll must not move the label to a more favorable point within the lag.
    for index, sample in enumerate(tape.prefix + tape.later):
        require(comparison._check_capture(name, sample, index - 1) == index, "ROUND_POLL_GAP")
    rows = (tape.prefix[-1], *tape.later)
    points = [s.evidence() for s in rows]
    receipt, timing = originals.observation_from_points(design, name, points)
    require(receipt["row"] is not None, "ROUND_UNMEASURED")
    end = timing["observation"]["index"]
    require(
        all(s.market.trade_deadline == timing["deadline"] for s in rows[: end + 1]),
        "ROUND_DEADLINE",
    )
    return receipt, timing


def _development(log, design, model, entry, followup):
    name = design["development"][-1]
    note, tape, proof = _entry(
        log, name, log.seed.design, model["version"], entry, minimum=model["plan"]["holdout"]
    )
    reader = effect._probe(dict(design, target=model["plan"]), name, tape, model)
    full, _ = _later(log, design, note, tape, proof, reader, followup)
    receipt, timing = _observation(design, name, full)
    log.seal("observation", dict(original=receipt, timing=timing, reader=reader))
    return _extend(log, design, model, receipt["row"])


def _evaluate(log, design, models, name, binding, entry, followup):
    note, tape, proof = _entry(
        log, name, design, binding, entry, minimum=design["target"]["holdout"]
    )
    original, _, _ = comparison._simulate(
        design, note, tape.profile, tape.prefix, proof, *models, log.seed.revoked
    )
    stored = log.pending()
    if stored is not None:
        require(
            comparison._decision_key(original) == comparison._decision_key(stored["decision"]),
            "ROUND_REPLAY",
        )
        original = stored["decision"]
    full, evidence = _later(log, design, note, tape, proof, original, followup)
    result = effect._pair(design, models, note, full, log.seed.revoked, original)
    require(
        evidence == comparison.evidence(note, full.profile, full.prefix + full.later), "ROUND_INPUT"
    )
    return result


def _round(log, number, schedule, cutoff, model, entry, followup):
    base = log.seed.design
    design = dict(
        base,
        target=dict(base["target"], holdout=cutoff),
        development=[r["session"] for r in model["rows"]] + [schedule["development"]],
    )
    for phase in ("comparison", "replication"):
        design[phase] = [schedule[f"{phase}-{i}"] for i in range(len(base[phase]))]
    log.seal("round", dict(number=number, design=design, selected=model["version"]), "mandate")
    require(log.at < cutoff, "ROUND_CUTOFF")
    models = _development(log, design, model, entry, followup)
    binding = log.parent
    sessions = {
        name: _evaluate(log, design, models, name, binding, entry, followup)
        for name in design["comparison"] + design["replication"]
    }
    proposal = effect._proposal(design, models, sessions)
    binding = log.seal("proposal", proposal)
    order = dict(
        previous=model["version"],
        reference=models[0]["version"],
        candidate=models[1]["version"],
        quote=design["quote"],
        sessions={k: schedule[k] for k in adoption.CALENDAR},
        authority="NONE",
    )
    if proposal["proposal_only"]:
        mandate = log.seal("mandate", order, "mandate")
        trials = {}
        for label in adoption.PAIRS:
            trials[label] = _evaluate(
                log, design, models, schedule[label], mandate, entry, followup
            )
            if adoption.stop_trial(design, trials[label]["arms"]):
                break
        verdict = adoption.verdict_for(design, order, mandate, trials)
    else:
        verdict = effect._fallback(order, binding)
    choice = log.seal("choice", verdict, "mandate")
    version = verdict["selected"]
    selected = models[1] if version == models[1]["version"] else model
    require(version == selected["version"], "ROUND_SELECTION")
    name = schedule[adoption.PROBE]
    note, tape, proof = _entry(log, name, design, choice, entry, minimum=cutoff)
    reader = effect._probe(dict(design, target=selected["plan"]), name, tape, selected)
    require(proof == comparison.evidence(note, tape.profile, tape.prefix), "ROUND_INPUT")
    result = dict(
        number=number,
        previous=model["version"],
        candidate=models[1]["version"],
        choice=choice,
        outcome=verdict["outcome"],
        reader=reader,
        authority="NONE",
        training_target=False,
    )
    log.seal("result", result)
    return selected, result


@study.accounting_decimal_context_v1()
def run(first, reviews, receive, *, authorize, entry, followup):
    """Complete or replay stage eleven, then exhaust exactly one separately confirmed calendar."""
    with effect._assessment(first, reviews, receive) as seed:
        case = authorize(seed.pin)
        require(type(case) is Series, "ROUND_ORDER")
        roster, active = roles.validated(case.roster)
        require(
            roster["plan"] == plan(seed.pin, case.holdouts)
            and all(roster[k] == first.roster[k] for k in ("owner", "revision", "programs", "keys"))
            and seed.at <= roster["starts"] < case.holdouts[0]
            and case.holdouts[-1] < roster["expires"] <= first.roster["expires"],
            "ROUND_PROFILE",
        )
        schedules = _calendar(seed, roster, len(case.holdouts))
        log = _Journal(seed, case, roster, active)
        log.seal(
            "series",
            dict(seed=seed.pin, holdouts=list(case.holdouts), sessions=schedules),
            "mandate",
        )
        selected = seed.model
        results = []
        for number, (schedule, cutoff) in enumerate(zip(schedules, case.holdouts, strict=True), 1):
            selected, result = _round(log, number, schedule, cutoff, selected, entry, followup)
            results.append(result)
        pin = log.seal(
            "complete",
            dict(
                seed=seed.pin,
                results=results,
                selected=selected["version"],
                authority="NONE",
                automatic_followup=False,
            ),
        )
        require(not log.existing, "ROUND_GAP")
        return pin
