"""One fixed development request. There is deliberately no operating default path."""

import json
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from pathlib import Path

from scripts.ops import offline_solo_roles_v1 as roles
from scripts.ops.autonomy_control_v1.steuerung import private
from scripts.ops.offline_flat_originals_v1 import checked, digest, workspace
from scripts.ops.offline_paper_study_v1 import _signed, is_digest_v1
from scripts.ops.paper_evidence_v1 import calendar, registration, series
from scripts.ops.scheduled_test_slots_v1 import host
from scripts.ops.scheduled_test_slots_v1.journal import DURATION, RECEIVER_MAX_AGE_S, Run

require = roles._require


@dataclass(frozen=True)
class Case:
    roster: dict
    preview: Path
    preview_pin: str
    receiver: Path
    slot: int
    run: Run
    request_pin: str
    duration: int
    gap: float


@dataclass(frozen=True)
class Capture:
    order: str
    closure: str


def plan(preview_pin, duration, gap):
    """One precommitted observation policy for both Paper slots."""
    require(
        is_digest_v1(preview_pin)
        and type(duration) is int
        and type(gap) in (int, float)
        and isfinite(gap)
        and 0 < gap <= duration < DURATION,
        "PLAN",
    )
    return digest(
        dict(
            schema="solo.observation.v1",
            preview=preview_pin,
            duration=duration,
            gap=gap,
            authority="NONE",
        )
    )


def read(path):
    require(path.is_file() and path.stat().st_nlink == 1, "FILE")
    return json.loads(private(path))


def request(case, now):
    """Read the registered calendar and reconstruct the exact pre-dispatch facts."""
    r, lane = case.roster, case.slot
    require(
        type(lane) is int
        and lane in (2, 5)
        and type(case.run) is Run
        and r["plan"] == plan(case.preview_pin, case.duration, case.gap),
        "SCOPE",
    )
    workspace(case.preview)
    workspace(case.receiver)
    packet = checked(case.preview / "preview.json", case.preview_pin)
    trust = packet["trust"]
    batch = calendar.verify(trust)
    require(
        case.run.id == batch["run"]
        and case.run.sha == r["revision"]
        and type(case.run.created) is int,
        "RUN",
    )
    calendar.require_series_window(trust, case.run.created)
    name = f"scheduled-{batch['run']}-s{lane}"
    require(
        packet["authority"] == "NONE"
        and trust["preview"] == str(case.preview)
        and batch["key"] == trust["calendar"]["development"][0]
        and trust["revision"] == r["revision"]
        and packet["release"]
        == calendar.item(trust, json.dumps(trust, sort_keys=True, indent=2).encode())
        and r["starts"] <= batch["opens"]
        and trust["review_at"] < r["expires"],
        "CALENDAR",
    )
    profile = host.profile_path(case.receiver / name)
    cfg = read(profile)
    require(
        cfg["surface"] == "PAPER_EXCHANGE"
        and cfg["session_id"] == name
        and cfg["lane"] == f"LANE_{lane}"
        and cfg["authority"] == "NONE"
        and cfg["n5_source"]["repository_sha"] == r["revision"],
        "PROFILE",
    )
    for key in ("topology_root", "ranking_root", "universe_root"):
        workspace(Path(cfg["n5_source"][key]))
    entry = registration.selected(trust, lane, cfg)
    root = Path(entry["archive"])
    source = checked(root / "requests" / name / "request.json", case.request_pin)
    at = source["requested"]
    facts = dict(
        run=batch["run"],
        source=sha256(case.run.identity().encode()).hexdigest(),
        revision=r["revision"],
        session=name,
        slot=lane,
        surface="PAPER_EXCHANGE",
        seconds=DURATION,
        profile=host.verify_profile(profile, cfg),
        config=digest(cfg),
        assignments=digest([cfg]),
    )
    expected = dict(
        requested=at,
        facts=facts,
        plan=entry["plan"],
        journal=series.anchor(facts),
        batch=batch,
        authority="NONE",
    )
    require(
        digest(expected) == case.request_pin
        and type(at) in (float, int)
        and case.run.created <= at <= now
        and at < batch["expires"],
        "REQUEST",
    )
    assignment, selected = registration.prospective(trust, lane, cfg, at)
    require(selected == entry, "SELECTION")
    study = checked(root / "plan.json", entry["plan"])
    target = study["target"]
    require(
        study["development"][0] == name
        and case.duration >= 60 * target["minutes"] + target["max_lag"]
        and case.duration + trust["timing"]["startup"] + trust["timing"]["closeout"] < DURATION,
        "HORIZON",
    )
    return trust, entry, source, study, assignment


def order_for(case, trust, entry, req, issued):
    """The same exact observation order at issuance and capture replay."""
    batch = trust["batch"]
    return dict(
        schema="offline_paper_collection.v1",
        authority="NONE",
        source="PUBLIC",
        revision=trust["revision"],
        batch=batch,
        run=batch["run"],
        keys=digest(trust["keys"]),
        receiver_sha256=trust["receiver_sha256"],
        plan=entry["plan"],
        lane=f"LANE_{case.slot}",
        request=case.request_pin,
        journal=req["journal"],
        assignments=req["facts"]["assignments"],
        session=req["facts"]["session"],
        issued=issued,
        expires=batch["expires"],
        arm="wait",
        development=None,
        duration=case.duration,
        gap=case.gap,
    )


def proposal(case, now):
    return proposed(case, now, *request(case, now))


def proposed(case, now, trust, entry, source, study, assignment):
    timing = trust["timing"]
    require(
        now < case.run.created + RECEIVER_MAX_AGE_S
        and now + timing["startup"] + case.duration + timing["closeout"]
        < trust["batch"]["expires"],
        "EXPIRED",
    )
    assignment.require_current_v1(now)
    return dict(
        deadline=min(
            case.run.created + RECEIVER_MAX_AGE_S,
            trust["batch"]["expires"] - timing["startup"] - case.duration - timing["closeout"],
        ),
        selection_until=registration._observed(assignment.selection.valid_until),
        request=case.request_pin,
        requested=source["requested"],
        slot=case.slot,
        session=source["facts"]["session"],
        journal=source["journal"],
        study=entry["plan"],
        arm="wait",
        action="OBSERVE",
    )


def _body(pin, stage, subject, at):
    return dict(
        schema="solo.decision.v1",
        stage=stage,
        profile=pin,
        subject=digest(subject),
        at=at,
        authority="NONE",
    )


def verify(record, stage, subject, proofs, *, earliest, latest, first_only=False):
    """Check role, scope and ordering. The caller reconstructs the subject from originals."""
    first = {"REQUEST": "mandate", "CAPTURE": "producer"}[stage]
    pair = (first,) if first_only else (first, "reviewer")
    require(type(proofs) is dict and set(proofs) == set(pair), "PAIR")
    pin = roles.fingerprint(record)
    for role in pair:
        at = proofs[role]["body"]["at"]
        require(
            type(at) is int
            and earliest <= at <= latest
            and record["starts"] <= at < record["expires"],
            "SEQUENCE",
        )
        _signed(record["keys"], {role: proofs[role]}, (role,), _body(pin, stage, subject, at))
        earliest = at


def _decide(case, role, stage, reconstruct, *, snapshot, sign):
    """Reopen the originals on both sides of the external offline signature."""
    case = deepcopy(case)
    record, pin = roles.validated(case.roster)
    clock = 0

    def current():
        nonlocal clock
        now = roles._check(record, pin, snapshot())
        require(now >= clock, "CLOCK")
        clock = now
        return now

    result = reconstruct(case, current())

    def in_window():
        now = current()
        require(
            now < result["deadline"] and (stage != "REQUEST" or now <= result["selection_until"]),
            "EXPIRED",
        )
        return now

    body = _body(pin, stage, result, in_window())
    proof = deepcopy(sign(dict(body, role=role)))
    _signed(record["keys"], {role: proof}, (role,), body)
    require(digest(reconstruct(case, current())) == body["subject"], "CHANGED")
    in_window()
    return proof
