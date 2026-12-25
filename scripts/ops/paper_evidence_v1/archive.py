"""Explicit offline development from completed, independently pinned Paper reviews.

Each reference contains the absolute preview directory, its pin and the review
digest in calendar order. Only the returned result pin commits the isolated
comparison. No host lineage, operating permission or decision-time availability
is inferred from the last observation timestamp.
"""

from copy import deepcopy
from pathlib import Path
import os

from scripts.ops import offline_flat_originals_v1 as originals, offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import checked, digest, require, retain, workspace
from scripts.ops.scheduled_test_slots_v1 import manual
from . import calendar, maintenance, registration, replay, scope


def request(output, lane, plan, sessions):
    """Sign the exact ordered preview and review references, not just a plan."""
    return dict(
        schema="paper.reviewed_development.v1",
        output=str(output),
        lane=lane,
        plan=plan,
        sessions=sessions,
        automatic_followup=False,
        authority="NONE",
    )


def _read(ref, anchors, lane, plan_key, index, prior):
    preview = Path(ref["preview"])
    workspace(preview)
    trust = checked(preview / "preview.json", ref["pin"])["trust"]
    require(trust["keys"] == anchors and Path(trust["preview"]) == preview, "ANCHORS")
    batch = calendar.verify(trust)
    development = trust["calendar"]["development"]
    require(index < len(development) and batch["key"] == development[index], "PHASE")
    name = f"scheduled-{batch['run']}-s{lane}"
    root = Path(trust["series"])
    report = checked(root / "review.json", ref["review"])
    slots = report["slots"]
    result = slots[str(lane)]
    require(
        result["plan"] == plan_key
        and isinstance(result.get("learning"), dict)
        and result["learning"]["status"] == "MEASURED"
        and result["learning"]["trained"] is False
        and not result["measured_fills"]
        and not result["measured_open"],
        "MEASUREMENT",
    )
    certificates = {k: slots[k]["certificate"] for k in ("2", "5")}
    require(
        calendar.review(trust, certificates, anchors=anchors, preview_pin=ref["pin"])
        == ref["review"],
        "REVIEW",
    )
    inventory = checked(root / "inventory.json", report["inventory"])
    facts = checked(root / f"slot-{lane}" / "source.json", inventory["claims"][str(lane)])
    require(facts["slot"] == lane and facts["session"] == name, "SESSION")
    archive, release = scope.read_order(trust, facts, cold=True)
    order = release.order
    require(
        order["source"] == "PUBLIC"
        and order["plan"] == plan_key
        and order["arm"] == "wait"
        and order.get("model") is None
        and order.get("lineage") is None
        and order["assignments"] != digest([]),
        "SCOPE",
    )
    entry = next(e for e in trust["candidates"][str(lane)] if e["plan"] == plan_key)
    binding = registration.reconstruct(entry)
    account = manual.BASE / "receiver" / name
    packets = replay.packets(
        archive, release, result["certificate"], binding.slot, binding.policy, account
    )
    stream, samples, link = study.collect_one(
        archive, plan_key, name, release, packets, prior=prior
    )
    learning = result["learning"]
    require(
        (prior is None or prior < facts["dispatch"])
        and facts["dispatch"] <= stream.first
        and digest(link) == learning["export"]
        and link["row"] is not None
        and link["row"] == learning["row"]
        and link["source"] == learning["source"]
        and link["decision"] == learning["decision"],
        "ATTRIBUTION",
    )
    return trust, archive, samples, link, stream.end


@study.accounting_decimal_context_v1()
def develop(output, lane, plan_key, sessions, *, anchors, signatures):
    """Revalidate all four slots for each series, then fit one isolated Flat model pair."""
    workspace(output)
    require(
        type(lane) is int and lane in (2, 5) and type(sessions) is list and len(sessions) >= 3,
        "DESIGN",
    )
    sessions, anchors, signatures = deepcopy((sessions, anchors, signatures))
    body = request(output, lane, plan_key, sessions)
    study._signed(anchors, signatures, ("mandate", "reviewer"), body)
    history, tapes, sources = [], {}, {}
    roots = {manual.BASE, scope.ctl.learning, scope.ctl.directory}
    revoked = []
    prior = None
    with originals.verify_existing():
        for index, ref in enumerate(sessions):
            trust, archive, samples, link, prior = _read(ref, anchors, lane, plan_key, index, prior)
            if index == 0:
                source = archive
                plan = checked(source / "plan.json", plan_key)
                require(len(sessions) == len(plan["development"]), "INVENTORY")
            name = link["session"]
            require(archive == source and name == plan["development"][index], "POPULATION")
            roots.update(Path(trust[k]) for k in ("preview", "series", "supervisor", "checkout"))
            roots.update(
                Path(e["archive"]) for group in trust["candidates"].values() for e in group
            )
            history.append(link)
            revoked.append(Path(trust["series"]) / (link["order"] + ".revoked"))
            tapes[name] = samples
            sources[name] = link["source"]
        study._check_development(source, {"history": history}, anchors)
    require(
        all(
            not output.is_relative_to(r) and not r.is_relative_to(output)
            for r in map(Path.resolve, roots)
        ),
        "OVERLAP",
    )

    def check_stopped():
        maintenance.stopped()
        require(not any(os.path.lexists(p) for p in revoked), "REVOKED")

    check_stopped()
    target = output / "result.json"
    approval = dict(body=body, signatures=signatures)
    if os.path.lexists(target):
        previous = originals.study.read_v1(target)
        require(previous["request"] == body, "CONFLICT")
        checked(output / "request.json", digest(approval))
        originals.models(output, plan_key, previous["development"])
    retain(output / "request.json", approval)
    retain(output / "plan.json", plan)
    key = originals.develop(output, plan_key, tapes, anchors=sources)
    before, after = originals.models(output, plan_key, key)
    require(after["rows"] == [link["row"] for link in history], "ROWS")
    check_stopped()
    return retain(
        target,
        dict(
            request=body,
            history=history,
            development=key,
            versions=[before["version"], after["version"]],
            estimates=[m["versions"][-1] for m in (before, after)],
            authority="NONE",
            automatic_followup=False,
        ),
    )
