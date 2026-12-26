"""Prospective Paper forecasts for development observations four and five.

The signed schedule and the collection order pin the same frozen comparison.
Only the observation reader uses these versions. The entry model remains absent.
"""

from copy import deepcopy
import os
from pathlib import Path
import time

from scripts.ops import offline_flat_originals_v1 as originals, offline_paper_study_v1 as study
from scripts.ops.offline_flat_originals_v1 import checked, digest, require, retain, workspace
from . import archive, feedback, progression


def _history(plan, label, refs, anchors):
    rows = []
    last = plan["target"]["registered"]
    parent = None
    for i, ref in enumerate(refs):
        previous = progression._preview(Path(ref["preview"]), ref["pin"], anchors, i)
        report = checked(Path(previous["series"]) / "review.json", ref["review"])
        slot = report["slots"][label]
        learning = slot["learning"]
        row = learning["row"]
        require(
            slot["plan"] == digest(plan)
            and previous["batch"]["opens"] > last
            and learning["status"] == "MEASURED"
            and learning["trained"] is False
            and row["session"] == plan["development"][i]
            and previous["batch"]["opens"] <= row["start"] < row["known"] <= previous["review_at"],
            "DEVELOPMENT",
        )
        if i == 3:
            parent = learning.get("forecast")
            require(
                type(parent) is dict
                and parent.get("action") == "OBSERVE"
                and study.is_digest_v1(parent.get("pair")),
                "PARENT",
            )
        rows.append(row)
        last = previous["review_at"]
    return rows, last, parent


def _folder(root):
    workspace(root)
    return root / "forecasts"


def _valid(folder, pin, body):
    require(
        not os.path.lexists(folder / (pin + ".revoked"))
        and not any(os.path.lexists(p) for p in body["revocations"]),
        "REVOKED",
    )


def request(preview_pin, review):
    """A distinct signature for fitting, independent of the transition approval."""
    return _request(preview_pin, digest(review), review["refs"])


def _request(preview_pin, review_pin, refs):
    return dict(
        schema="paper.observation_training.v1",
        preview=preview_pin,
        review=review_pin,
        refs=deepcopy(refs),
        lanes=[2, 5],
        reader="OBSERVE",
        automatic_followup=False,
        authority="NONE",
    )


def _read(root, plan, name, anchors, pin, *, review=None):
    """Cold read. Never fit a missing version or search for the latest model."""
    require(name in plan["development"][3:] and study.is_digest_v1(pin), "FORECAST_SCOPE")
    folder = _folder(root)
    workspace(folder)
    body = checked(folder / (name + ".json"), pin)
    decision = body["assessment"]
    lane = body["lane"]
    refs = body["refs"]
    n = len(refs)
    require(
        body["schema"] == "paper.observation_pair.v1"
        and n in (3, 4)
        and len(plan["development"]) == 5
        and lane in ("2", "5")
        and name == plan["development"][n]
        and decision["action"] == "OBSERVE"
        and decision["arm"] == "wait"
        and decision["automatic_followup"] is False
        and decision["authority"] == "NONE"
        and body["plan"] == digest(plan)
        and body["authority"] == "NONE"
        and body["reader"] == "OBSERVE"
        and body["keys"] == digest(anchors)
        and decision["predecessor"] == refs[-1]
        and decision["observations"][lane]["next_session"] == name
        and decision["observations"][lane]["archive"] == str(root)
        and decision["observations"][lane]["plan"] == digest(plan)
        and (review is None or digest(review) == body["review"]),
        "FORECAST_SCOPE",
    )
    study._signed(anchors, body["signatures"], ("mandate", "reviewer"), decision)
    study._signed(
        anchors,
        body["training"],
        ("mandate", "reviewer"),
        _request(decision["preview"], body["review"], refs),
    )
    rows, latest, parent = _history(plan, lane, refs, anchors)
    require(
        decision["observations"][lane]["row"] == rows[-1]
        and study._time(body["available"])
        and latest <= decision["at"] <= body["available"] < decision["batch"]["opens"]
        and body["parent"] == (parent["pair"] if parent else None)
        and len(body["versions"]) == 2,
        "AVAILABILITY",
    )
    pair = []
    for version, inputs in zip(body["versions"], (rows[:-1], rows), strict=True):
        require(study.is_digest_v1(version), "MODEL")
        model = originals.study.load(folder / (version + ".model"), version)
        originals.verify_estimates(plan["target"], inputs, model)
        pair.append(model)
    if parent:
        require(
            parent["versions"][-1] == pair[0]["version"]
            and parent["session"] == rows[-1]["session"],
            "PARENT",
        )
        earlier, _ = _read(root, plan, rows[-1]["session"], anchors, parent["pair"])
        require(
            earlier["refs"] == refs[:-1] and earlier["versions"] == parent["versions"], "PARENT"
        )
    _valid(folder, pin, body)
    return body, pair


@study.accounting_decimal_context_v1()
def prepare(preview, pin, *, anchors, review, signatures, before_publish=None):
    """Freeze both pairs from reviewed PUBLIC originals before the next opening.

    Require a separate training signature over the reviewed transition. No scheduling or activation.
    An interrupted write may resume from identical models before publication only.
    """
    anchors, review, signatures = deepcopy((anchors, review, signatures))
    require(
        type(signatures) is dict
        and type(review) is dict
        and set(review) == {"refs", "prior", "at", "signatures"}
        and type(review["signatures"]) is dict
        and len(review["refs"]) in (3, 4),
        "FORECAST_PHASE",
    )
    study._signed(anchors, signatures, ("mandate", "reviewer"), request(pin, review))
    with originals.verify_existing():
        decision, revoked = progression._assess(preview=preview, pin=pin, anchors=anchors, **review)
    trust = progression._preview(preview, pin, anchors, len(review["refs"]))
    require(len(trust["calendar"]["development"]) == 5, "FORECAST_PHASE")
    pins = {}
    for lane, obs in decision["observations"].items():
        name = obs["next_session"]
        root = Path(obs["archive"])
        plan = checked(root / "plan.json", obs["plan"])
        folder = _folder(root)
        if before_publish is not None:
            before_publish()
        folder.mkdir(mode=0o700, exist_ok=True)
        workspace(folder)
        rows, latest, parent = _history(plan, lane, review["refs"], anchors)
        require(latest <= decision["at"] and rows[-1] == obs["row"], "DEVELOPMENT")
        if parent:
            prior, _ = _read(root, plan, rows[-1]["session"], anchors, parent["pair"])
            require(
                prior["refs"] == review["refs"][:-1] and prior["versions"] == parent["versions"],
                "PARENT",
            )
        path = folder / (name + ".json")
        if os.path.lexists(path):
            previous = originals.study.read_v1(path)
            _read(root, plan, name, anchors, digest(previous), review=review)
            ready = previous["available"]
            versions = previous["versions"]
        else:
            versions = []
            for inputs in (rows[:-1], rows):
                model = originals.study.fit(plan["target"], inputs)
                versions.append(originals.save_estimate(folder, plan["target"], inputs, model))
            ready = time.time()
        body = dict(
            schema="paper.observation_pair.v1",
            reader="OBSERVE",
            authority="NONE",
            lane=lane,
            keys=digest(anchors),
            plan=obs["plan"],
            assessment=decision,
            signatures=review["signatures"],
            training=signatures,
            refs=review["refs"],
            review=digest(review),
            versions=versions,
            parent=parent["pair"] if parent else None,
            available=ready,
            revocations=[str(p) for p in revoked],
        )
        progression._unused(trust)
        archive._check_stopped(revoked)
        _valid(folder, digest(body), body)
        require(decision["at"] <= ready <= time.time() < trust["batch"]["opens"], "AVAILABILITY")
        if before_publish is not None:
            before_publish()
        pins[lane] = retain(path, body)
    require(schedule(trust, pin, review, decision["observations"]) == pins, "FORECAST_CHANGED")
    progression._unused(trust)
    archive._check_stopped(revoked)
    require(decision["at"] <= time.time() < trust["batch"]["opens"], "AVAILABILITY")
    return pins


def schedule(trust, preview, review, observations):
    pins = {}
    for lane, obs in observations.items():
        root = Path(obs["archive"])
        plan = checked(root / "plan.json", obs["plan"])
        name = obs["next_session"]
        folder = _folder(root)
        workspace(folder)
        body = originals.study.read_v1(folder / (name + ".json"))
        pin = digest(body)
        stored, _ = _read(root, plan, name, trust["keys"], pin, review=review)
        require(
            stored == body
            and body["available"] <= time.time()
            and body["assessment"]["preview"] == preview
            and body["assessment"]["batch"] == trust["batch"]
            and body["refs"] == review["refs"]
            and body["lane"] == lane,
            "FORECAST_CHANGED",
        )
        pins[lane] = pin
    return pins


def _models(root, plan, release, first):
    o = release.order
    name = o["session"]
    pin = o["observation_pair"]
    body, pair = _read(root, plan, name, release.keys, pin)
    require(
        o["source"] == "PUBLIC"
        and o["arm"] == "wait"
        and o["development"] is None
        and o.get("model") is None
        and o.get("lineage") is None
        and o["lane"] == "LANE_" + body["lane"]
        and o["batch"] == body["assessment"]["batch"]
        and body["available"]
        < o["batch"]["opens"]
        <= o["issued"]
        < min(first.market.market_event_unix, first.market.book_event_unix)
        and first.reviewed < plan["target"]["holdout"],
        "FORECAST_ORDER",
    )
    return pair


@study.accounting_decimal_context_v1()
def consume(root, plan, release, first, session):
    """Consume both previous estimates at the first input, before any outcome."""
    require(session is not None, "FORECAST_SESSION")
    pair = _models(root, plan, release, first)
    name = release.order["session"]
    predictions = feedback._forecast(plan, name, first, pair, session=session)
    feedback.check_forecast(plan, first.evidence(), pair, predictions)
    require(_models(root, plan, release, first) == pair, "FORECAST_CHANGED")
    return predictions


def verify_input(root, plan, release, first, folder, certificate):
    """Reconstruct the signed input linkage through the verified host result chain."""
    o = release.order
    pair = _models(root, plan, release, first)
    cert = checked(folder / "host.json", certificate)
    closure = checked(folder / "closure-request.json", cert["request"])
    result = checked(folder / f"{closure['sequences'][0]}.result", closure["results"][0])
    original = checked(folder / f"{closure['sequences'][0]}.input", result["input"])
    predictions = original["predictions"]
    require(original["model"] == digest(None), "OBSERVATION_ONLY")
    feedback.check_forecast(plan, first.evidence(), pair, predictions)
    return dict(
        pair=o["observation_pair"],
        session=o["session"],
        input=result["input"],
        versions=[p["model"] for p in predictions],
        gross=[p["gross"] for p in predictions],
        cost=predictions[0]["card"]["body"]["roundtrip_fraction"],
        net=[p["net_fraction"] for p in predictions],
        above_cost=[p["above_cost"] for p in predictions],
        action="OBSERVE",
        authority="NONE",
    )
