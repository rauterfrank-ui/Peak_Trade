"""Step 25. Prospective, read-only Shadow signal comparisons. No simulated profit."""

import json
import re
from decimal import Decimal as D
from math import log, isfinite
from time import time_ns

from src.experiments import double_play_comparison_lock_v1 as lock
from src.experiments import double_play_reality_gap_v1 as gaps
from src.experiments import double_play_regime_v1 as regime
from src.experiments.double_play_comparison_lock_v1 import digest, sealed, read, pin, stamp

NS = 10**9
METRIC = "MARK_LOG_RETURN"
UNIT = "DIMENSIONLESS_LOG_RETURN"
VERSION = "double_play_shadow_signal.v1"


def require(ok, reason):
    if not ok:
        raise ValueError("SHADOW_SIGNAL_" + reason)


def ns(value):
    require(type(value) in (float, int) and isfinite(value) and value > 0, "CLOCK")
    exact = D(str(value)) * NS
    require(exact == int(exact), "PRECISION")
    return int(exact)


def number(value):
    require(isinstance(value, str) and D(value).is_finite(), "NUMBER")
    return D(value)


def scope(order, trusted_order):
    o = read(order, trusted_order)
    r = o["registration"]
    p = o["pair"]
    lock.validate_pair(p)
    require(
        o["version"] == lock.VERSION
        and o["authority"] == "NONE"
        and o["productive_apply_authorized"] is False
        and digest(r) == o["registration_id"]
        and r["pair"] == digest(p)
        and r["scope"] == "ISOLATED_COMPARISON"
        and type(r["slot"]) is int
        and r["slot"] in (1, 4)
        and lock.SLOTS[r["slot"]] == (r["mode"], r["role"])
        and p["engine"] == lock.engine(),
        "ROLE",
    )
    return o, dict(
        schema=VERSION,
        family="DOUBLE_PLAY_REOPEN",
        pair=r["pair"],
        question=p["question"],
        arms=p["arms"],
        compatibility=p["compatibility"],
        metric=METRIC,
        unit=UNIT,
    )


def series(session):
    match = re.fullmatch(r"scheduled-([0-9]+)-s[14]", session)
    return match.group(1) if match else session


def predict(
    order, *, trusted_order, target_ns, expected, model, development=None, trusted_development=None
):
    """Seal the point prediction before run creation, separately from the later cash input."""
    o, identity = scope(order, trusted_order)
    r = o["registration"]
    now = time_ns()
    require(
        pin(model)
        and stamp(target_ns)
        and o["sealed_ns"]
        <= now
        < target_ns - identity["compatibility"]["horizon_seconds"] * NS
        < target_ns
        < r["expires_ns"],
        "TARGET",
    )
    number(expected)
    parent = None
    prior = None
    if r["slot"] == 4:
        require(development is not None and pin(trusted_development), "DEVELOPMENT")
        d = read(development, trusted_development)
        require(
            d["slot"] == 1
            and d["role"] == "DEVELOPMENT"
            and d["status"] == "MEASURED"
            and d["identity"] == identity
            and d["model"] == model
            and d["data"] != r["data"]
            and d["completed_ns"] <= r["cutoff_ns"]
            and d["decision_reason"] != "NO_FORECAST"
            and d["authority"] == "NONE"
            and d["training_allowed"] is False,
            "PRIOR",
        )
        parent = d["session"]
        prior = dict(
            decision=d["decision"],
            manifest=d["manifest"],
            model=d["model"],
            reason=d["decision_reason"],
            delta=d["step18"]["delta"],
            target_ns=d["target_ns"],
        )
    else:
        require(development is trusted_development is None, "PARENT")
    return sealed(
        dict(
            identity=identity,
            slot=r["slot"],
            role=r["role"],
            data=r["data"],
            order=trusted_order,
            development=trusted_development,
            prior_session=parent,
            prior=prior,
            expected=expected,
            model=model,
            target_ns=target_ns,
            issued_ns=now,
            authority="NONE",
        )
    )


def depth(book, choices):
    """Check independent hypothetical quantities against one native snapshot. No fill."""
    if book is None:
        return None
    require(
        set(book) == {"old", "target", "asks", "bids", "unit"}
        and book["unit"] == "NATIVE_CONTRACTS",
        "BOOK",
    )
    old, target = number(book["old"]), number(book["target"])
    require(old * target < 0, "DIRECTION")
    sides = {}
    for side in ("asks", "bids"):
        levels = [(number(px), number(qty)) for px, qty in book[side]]
        require(
            levels
            and all(px > 0 and qty > 0 for px, qty in levels)
            and all(
                (a[0] < b[0] if side == "asks" else a[0] > b[0]) for a, b in zip(levels, levels[1:])
            ),
            "LEVELS",
        )
        sides[side] = levels
    require(sides["bids"][0][0] < sides["asks"][0][0], "CROSSED")
    side = "asks" if old < 0 else "bids"
    available = sum(qty for _, qty in sides[side])
    arms = {}
    for role, choice in choices.items():
        required = (
            abs(target - old) if choice == "TURN" else abs(old) if choice == "CLOSE" else None
        )
        arms[role] = dict(
            quantity=str(required) if required is not None else None,
            sufficient=available >= required if required is not None else None,
        )
    return dict(
        book=digest(book), side=side, available=str(available), unit=book["unit"], arms=arms
    )


def record(order, prediction, selection, observation, *, anchors):
    """Read both arms on one packet and commit the difference before the outcome."""
    o, identity = scope(order, anchors["order"])
    plan = read(prediction, anchors["prediction"])
    s = read(selection, anchors["selection"])
    event = read(observation, anchors["observation"])
    r = o["registration"]
    require(
        plan["identity"] == identity
        and plan["order"] == anchors["order"]
        and plan["slot"] == r["slot"]
        and plan["role"] == r["role"]
        and plan["data"] == r["data"]
        and plan["issued_ns"] < s["created_ns"]
        and (plan["prior_session"] is None or series(plan["prior_session"]) != series(s["session"]))
        and (pin(plan["development"]) if r["slot"] == 4 else plan["development"] is None),
        "PREDICTION",
    )
    bound = lock.bind(
        order, selection, trusted_order=anchors["order"], trusted_selection=anchors["selection"]
    )
    require(bound["body"]["status"] == "BOUND", "SELECTION")
    receipt = read(event["load"], anchors["load"])
    require(
        receipt["binding"] == bound["sha256"]
        and receipt["selection"] == anchors["selection"]
        and receipt["order"] == anchors["order"]
        and receipt["candidate"] == identity["arms"]["candidate"]["experiment"]
        and receipt["compatibility"] == identity["compatibility"]
        and receipt["session"] == s["session"]
        and receipt["expires_ns"] == r["expires_ns"]
        and receipt["loaded_ns"] >= s["start_ns"],
        "LOAD",
    )
    views = {
        k: lock.encode(dict(policy=json.loads(lock.policy_bytes(k)), experiment=a["experiment"]))
        for k, a in identity["arms"].items()
    }
    require(set(event) == {"load", "case", "forecast", "market", "response"}, "EVENT")
    case = event["case"]
    packet = case["packet"]
    forecast = event["forecast"]
    if plan["prior"] is not None:
        require(
            plan["prior"]["decision"] != packet["decision"]
            and plan["prior"]["target_ns"] < plan["target_ns"],
            "REUSED_INPUT",
        )
    at = ns(packet["observed"])
    cutoff = ns(case["fill_cutoff"])
    now = time_ns()
    require(
        receipt["loaded_ns"] <= at <= now < cutoff
        and cutoff + identity["compatibility"]["horizon_seconds"] * NS == plan["target_ns"]
        and plan["target_ns"] < ns(packet["funding_deadline"]),
        "WINDOW",
    )
    if forecast is not None:
        require(
            ns(forecast["training_known_at"]) <= r["cutoff_ns"]
            and ns(forecast["frozen_at"]) <= now,
            "TRAINING",
        )
    m = event["market"]
    require(
        set(m)
        == {
            "decision",
            "instrument",
            "source",
            "known_ns",
            "expires_ns",
            "book_ns",
            "mark_ns",
            "mark",
            "book",
        }
        and m["decision"] == packet["decision"]
        and m["instrument"] == packet["instrument"]
        and pin(m["source"])
        and all(stamp(m[k]) for k in ("book_ns", "mark_ns", "known_ns", "expires_ns"))
        and s["start_ns"] <= min(m["book_ns"], m["mark_ns"])
        and max(m["book_ns"], m["mark_ns"]) <= m["known_ns"] <= at
        and now <= m["expires_ns"]
        and number(m["mark"]) > 0
        and (m["book"] is None or type(m["book"]) is dict),
        "MARKET",
    )
    event_pin = digest(dict(case=case, forecast=forecast, receipt=anchors["load"]))
    result = lock.compare_event(
        views,
        event["load"],
        case,
        forecast,
        trusted_receipt=anchors["load"],
        trusted_event=event_pin,
    )
    key = digest([anchors["order"], s["session"], packet["decision"]])
    response = event["response"]
    if response is not None:
        require(response["expires"] >= now, "STALE_SWITCH")
    regime.protection(key, at, response=response, trusted_response=digest(response))
    choices = result["body"]["choices"]
    net = forecast["expected_net_quote"] if forecast is not None else None
    reason = (
        "NO_FORECAST"
        if net is None
        else "POSITIVE_NET"
        if number(net) > 0
        else "ZERO_NET"
        if number(net) == 0
        else "NEGATIVE_NET"
    )
    feasibility = depth(m["book"], choices)
    committed = time_ns()
    require(
        now <= committed < cutoff
        and committed <= m["expires_ns"]
        and (response is None or committed <= response["expires"]),
        "TOO_LATE",
    )
    return sealed(
        dict(
            identity=identity,
            order=anchors["order"],
            session=s["session"],
            data=r["data"],
            slot=r["slot"],
            role=r["role"],
            key=key,
            decision=packet["decision"],
            prediction=anchors["prediction"],
            observation=anchors["observation"],
            load=anchors["load"],
            event=result["sha256"],
            choices=choices,
            changed=choices["baseline"] != choices["candidate"] if net is not None else None,
            decision_reason=reason,
            read_net_quote=net,
            market=m,
            feasibility=feasibility,
            response=response,
            observed_ns=at,
            committed_ns=committed,
            cutoff_ns=cutoff,
            target_ns=plan["target_ns"],
            expires_ns=r["expires_ns"],
            authority="NONE",
            training_allowed=False,
        )
    )


def settle(
    recorded,
    prediction,
    outcome,
    *,
    trusted_record,
    trusted_prediction,
    trusted_outcome,
    reference=None,
    trusted_reference=None,
):
    """Read the frozen event, then return separate signal, feasibility and safety evidence."""
    rec = read(recorded, trusted_record)
    plan = read(prediction, trusted_prediction)
    x = read(outcome, trusted_outcome)
    require(
        rec["prediction"] == trusted_prediction
        and rec["identity"] == plan["identity"]
        and rec["target_ns"] == plan["target_ns"]
        and rec["order"] == plan["order"]
        and x["record"] == trusted_record
        and x["identity"] == rec["identity"]
        and x["session"] == rec["session"]
        and x["decision"] == rec["decision"]
        and x["target_ns"] == rec["target_ns"]
        and x["candidate"] == rec["identity"]["arms"]["candidate"]["experiment"]
        and x["data"] == rec["data"]
        and x["training_allowed"] is False
        and pin(x["manifest"])
        and (plan["prior"] is None or x["manifest"] != plan["prior"]["manifest"])
        and stamp(x["known_ns"])
        and stamp(x["completed_ns"])
        and rec["committed_ns"] < x["known_ns"] <= x["completed_ns"] <= time_ns(),
        "OUTCOME",
    )
    base = dict(
        record=trusted_record,
        manifest=x["manifest"],
        decision=rec["decision"],
        target_ns=rec["target_ns"],
        prediction=trusted_prediction,
        outcome=trusted_outcome,
        authority="NONE",
        training_allowed=False,
        productive_apply_authorized=False,
        role=rec["role"],
        session=rec["session"],
        slot=rec["slot"],
        data=rec["data"],
        identity=rec["identity"],
        model=plan["model"],
        known_ns=x["known_ns"],
        completed_ns=x["completed_ns"],
        decision_reason=rec["decision_reason"],
        learning_path="A",
        paper_profit=None,
    )
    if x["status"] == "ABORT":
        require(x["incomplete"] is True and x["reason"] and x.get("mark") is None, "ABORT")
        return sealed(dict(**base, status="ABORTED", reason=x["reason"], step18=None, step19=None))
    require(
        x["status"] == "PASS"
        and x["incomplete"] is False
        and x["typed"] is True
        and x["start_final"] is True
        and stamp(x["start_ns"])
        and x["start_ns"] == rec["cutoff_ns"]
        and stamp(x["start_known_ns"])
        and stamp(x["start_valid_until_ns"])
        and x["start_ns"] <= x["start_known_ns"] <= x["start_valid_until_ns"]
        and x["start_known_ns"] < rec["target_ns"]
        and number(x["start_mark"]) > 0
        and x["final"] is True
        and stamp(x["mark_ns"])
        and x["mark_ns"] == rec["target_ns"]
        and x["mark_ns"] <= x["known_ns"] <= x["valid_until_ns"]
        and x["known_ns"] < rec["expires_ns"]
        and stamp(x["valid_until_ns"])
        and number(x["mark"]) > 0,
        "MEASUREMENT",
    )
    require(
        (reference is None) == (trusted_reference is None)
        and (reference is None or rec["response"] is not None),
        "REFERENCE",
    )
    safety = regime.protection(
        rec["key"],
        rec["observed_ns"],
        response=rec["response"],
        reference=reference,
        trusted_response=digest(rec["response"]),
        trusted_reference=trusted_reference,
    )
    ratio = float(number(x["mark"]) / number(x["start_mark"]))
    require(isfinite(ratio) and ratio > 0, "RATIO")
    value = log(ratio)
    require(isfinite(value), "MARK")
    delta = gaps.signed(number(plan["expected"]), D(str(value)))
    return sealed(
        dict(
            **base,
            status="MEASURED",
            step18=dict(
                metric=METRIC,
                unit=UNIT,
                expected=plan["expected"],
                observed=str(value),
                delta=delta,
                absolute_error=str(D(delta).copy_abs()),
                changed=rec["changed"],
                feasibility=rec["feasibility"],
                start_mark=x["start_mark"],
                target_mark=x["mark"],
                automatic_cost_update=False,
            ),
            step19=safety,
        )
    )
