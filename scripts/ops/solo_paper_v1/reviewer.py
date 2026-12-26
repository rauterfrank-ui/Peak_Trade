"""Fresh read of each source. Never invoke the producer or trust its computed totals."""

from copy import deepcopy

from scripts.ops.offline_flat_originals_v1 import checked, digest
from scripts.ops.paper_evidence_v1 import registration, replay

from . import capture as evidence
from .common import _decide, proposal, require, roles, verify


def assess(case, mandate, *, snapshot, sign):
    mandate = deepcopy(mandate)

    def review(case, now):
        result = proposal(case, now)
        verify(
            case.roster,
            "REQUEST",
            result,
            {"mandate": mandate},
            earliest=result["requested"],
            latest=now,
            first_only=True,
        )
        return result

    return _decide(case, "reviewer", "REQUEST", review, snapshot=snapshot, sign=sign)


def _rebuild(case, capture, approvals, now):
    folder, order, body, plan, entry, deadline = evidence.originals(case, capture, approvals, now)
    binding = registration.reconstruct(entry)
    previous = None
    head = link = capture.order
    points, events = [], []
    for i, pin in enumerate(body["results"]):
        event = checked(folder / f"{i}.result", pin)
        packet = checked(folder / f"{i}.packet", event["packet"])
        original = checked(folder / f"{i}.input", event["input"])
        require(
            type(packet["sequence"]) is int
            and packet["sequence"] == i
            and packet["previous"] == head
            and event["previous"] == link
            and packet["point"] is not None
            and packet["rejection"] is None,
            "CHAIN",
        )
        sample = replay.rebuild(
            packet,
            binding.slot,
            binding.policy,
            previous.market if previous else None,
            order["session"],
        )
        sample.verify(plan, previous)
        point = sample.evidence()
        require(
            point["event"] > order["issued"]
            and point["received"] == packet["received"]
            and original
            == dict(
                order=capture.order,
                model=digest(None),
                bodies=packet["bodies"],
                market={k: v for k, v in point.items() if k != "booked"},
            ),
            "ORIGINAL",
        )
        head, link, previous = event["packet"], pin, sample
        points.append(point)
        events.append(event)
    end = body["completion"]
    require(head == end["head"], "HEAD")
    start = body["start"]["wall"]
    stop = start + order["duration"]
    measured = [p["booked"] for p in points if start <= p["booked"] <= stop]
    edges = [start, *measured, stop]
    require(
        measured
        and max(b - a for a, b in zip(edges, edges[1:])) <= order["gap"]
        and stop <= end["at"]
        and body["end_mono"] - body["start"]["mono"] >= order["duration"],
        "GAP",
    )
    return evidence.statement(
        case,
        capture,
        approvals,
        folder,
        order,
        body,
        points,
        events,
        points[0]["received"],
        deadline,
    )


def confirm(case, capture, approvals, production, *, snapshot, sign):
    capture, approvals, production = deepcopy((capture, approvals, production))

    def review(case, now):
        result = _rebuild(case, capture, approvals, now)
        verify(
            case.roster,
            "CAPTURE",
            result,
            {"producer": production},
            earliest=result["end"],
            latest=now,
            first_only=True,
        )
        return result

    return _decide(case, "reviewer", "CAPTURE", review, snapshot=snapshot, sign=sign)


def readback(case, capture, approvals, proofs, *, snapshot):
    """Cold consumer. Neither a host certificate nor a trigger for the next run."""
    case, capture, approvals, proofs = deepcopy((case, capture, approvals, proofs))
    record, pin = roles.validated(case.roster)
    now = roles._check(record, pin, snapshot())
    result = _rebuild(case, capture, approvals, now)
    verify(record, "CAPTURE", result, proofs, earliest=result["end"], latest=now)
    require(now <= roles._check(record, pin, snapshot()) < result["deadline"], "CLOCK")
    return dict(
        schema="solo.review.v1",
        profile=pin,
        evidence=result,
        signatures=digest(proofs),
        authority="NONE",
        independent_custody=False,
        automatic_followup=False,
    )
