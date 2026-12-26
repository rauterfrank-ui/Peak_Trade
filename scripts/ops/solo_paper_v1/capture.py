"""Reopen the original Paper archive. No certificate, approval or model writer."""

import os
from pathlib import Path

from scripts.ops import offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import checked, digest, workspace
from scripts.ops.offline_flat_paper_v1 import Account
from scripts.ops.paper_evidence_v1 import series
from scripts.ops.scheduled_test_slots_v1.journal import DURATION

from .common import proposed, read, request, require, verify


def originals(case, capture, approvals, now):
    inputs = request(case, now)
    trust, entry, req, plan, _ = inputs
    facts = req["facts"]
    name = facts["session"]
    root = Path(entry["archive"])
    source = root / "requests" / name / "release.json"
    grant = read(source)
    o = grant["order"]
    batch = trust["batch"]
    issued = o["issued"]
    expected = dict(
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
        assignments=facts["assignments"],
        session=name,
        issued=issued,
        expires=batch["expires"],
        arm="wait",
        development=None,
        duration=case.duration,
        gap=case.gap,
    )
    require(
        digest(o) == capture.order == digest(expected)
        and type(issued) in (float, int)
        and req["requested"] <= issued <= now
        and not os.path.lexists(Path(trust["series"]) / (capture.order + ".revoked")),
        "ORDER",
    )
    study._signed(trust["keys"], grant["signatures"], ("mandate", "reviewer"), o)
    verify(
        case.roster,
        "REQUEST",
        proposed(case, issued, *inputs),
        approvals,
        earliest=req["requested"],
        latest=issued,
    )
    folder = root / "capture" / capture.order
    workspace(folder)
    checked(folder / "order.json", digest(grant))
    body = checked(folder / "closure-request.json", capture.closure)
    end = body["completion"]
    require(
        body["authority"] == "NONE"
        and body["order"] == capture.order
        and type(end["count"]) is int
        and end["count"] > 0
        and issued < end["at"] < o["expires"]
        and end["at"] <= now < trust["review_at"]
        and end == study.completion(o, end["head"], end["count"], end["at"]),
        "END",
    )
    # Reject truncation and stray results. The first rehearsal supports complete captures only.
    count = end["count"]
    names = {f.name for f in folder.iterdir() if f.suffix in (".packet", ".result", ".input")}
    require(
        count == len(names) // 3
        and names
        == {f"{n}.{suffix}" for n in range(count) for suffix in ("packet", "input", "result")}
        and digest(body["sequences"]) == digest(list(range(count)))
        and len(body["results"]) == count,
        "INVENTORY",
    )
    checked(folder / "write-start.json", digest(body["start"]))
    window = read(case.receiver / name / "window.json")
    require(
        digest(window) == digest(body["window"])
        and issued <= window["started_at"]
        and window["duration_seconds"] == DURATION,
        "WINDOW",
    )
    return folder, o, body, plan, entry, trust["review_at"]


def statement(case, capture, approvals, folder, order, body, points, events, first, deadline):
    """Compare the measurement against the canonical two-clock contract."""
    end = body["completion"]
    bookings = [p["booked"] for p in points]
    start = body["start"]
    require(
        start["result"] == body["results"][0]
        and bookings[0] <= start["wall"]
        and (len(points) == 1 or start["wall"] <= points[1]["received"]),
        "FIRST",
    )
    checked(
        folder / "decision.json",
        digest(
            dict(
                action="OBSERVE",
                order=capture.order,
                authority="NONE",
                point=points[0],
                session=order["session"],
            )
        ),
    )
    audit = series.paper_coverage(
        order, body["window"], first, start, end["at"], body["end_mono"], bookings
    )
    require(audit["covered"] and digest(audit) == digest(body["audit"]), "COVERAGE")
    for event, point in zip(events, points, strict=True):
        result = event["result"]
        account = Account.from_durable_dict(event["account"])
        require(
            result["status"] == "EVALUATED"
            and result.get("fill") is None
            and account.contract.symbol == point["native"]
            and account.realized_pnl == account.funding_pnl == account.cumulative_fees == 0
            and result.get("orders_sent", 0) == result.get("permits_created", 0) == 0
            and not account.fill_order
            and account.position is None,
            "OBSERVATION",
        )
    return dict(
        deadline=deadline,
        request=case.request_pin,
        approvals=digest(approvals),
        order=capture.order,
        closure=capture.closure,
        completion=digest(end),
        points=digest(points),
        start=start["wall"],
        end=end["at"],
        count=len(points),
        elapsed=audit["elapsed"],
    )
