"""I12. A reviewer-only add-on to steps 24–27. No scheduler, training or apply path."""

import re
from decimal import Context, localcontext
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from time import time_ns

from src.experiments import double_play_comparison_lock_v1 as lock
from src.experiments import double_play_decision_cycle_v1 as cycle
from src.experiments import double_play_paper_pair_v1 as paper
from src.experiments import double_play_preregistration_v1 as registration
from src.experiments import double_play_shadow_signal_v1 as shadow
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp

VERSION = "double_play_independent_study.i12.v1"
EXCLUDED = (*registration.INSPECTED, "50100783401")
LIMITS = dict(
    authority="NONE",
    training_allowed=False,
    productive_apply_authorized=False,
    registration_allowed=False,
)


def require(ok, reason):
    if not ok:
        raise ValueError("I12_" + reason)


def implementation():
    return {
        m.__name__: sha256(Path(m.__file__).read_bytes()).hexdigest()
        for m in (lock, shadow, paper, cycle, registration)
    } | {"study": sha256(Path(__file__).read_bytes()).hexdigest()}


def _state(packet, anchor, stage):
    b = read(packet, anchor)
    require(
        b["schema"] == VERSION
        and b["next"] == stage
        and type(b["next"]) is type(stage)
        and b["implementation"] == implementation()
        and all(b[k] == v for k, v in LIMITS.items()),
        "STAGE",
    )
    return b


def _window(w):
    require(
        set(w) == {"start_ns", "end_ns", "data", "groups"}
        and stamp(w["start_ns"])
        and stamp(w["end_ns"])
        and w["start_ns"] < w["end_ns"]
        and type(w["groups"]) is list
        and w["groups"]
        and all(pin(v) for v in [w["data"], *w["groups"]]),
        "WINDOW",
    )


def _separate(windows):
    seen = set()
    for w in windows:
        _window(w)
        for key in [w["data"], *w["groups"]]:
            require(key not in seen, "REUSE")
            seen.add(key)


def begin(request, *, trusted_request, judgment, trace):
    """External approval of a single research question is required before development."""
    s = read(request, trusted_request)
    require(
        set(s)
        == {
            "pair",
            "model",
            "trained_ns",
            "approval",
            "contract",
            "windows",
            "terms",
            "registered_ns",
        }
        and pin(s["approval"])
        and pin(s["model"]),
        "SPEC",
    )
    pair = s["pair"]
    lock.validate_pair(pair)
    require(pair["question"] == lock.owner.digest(lock.owner._hypothesis()), "QUESTION")
    proof = cycle.mechanism(pair, judgment, trace)
    require(proof["economic_status"] == "BLOCKED", "MECHANISM")
    c = pair["compatibility"]
    contract = s["contract"]
    terms = s["terms"]
    require(
        set(contract)
        == {
            "instrument",
            "spec",
            "currency",
            "profile",
            "fee_model",
            "slippage_model",
            "funding_model",
            "risk_policy",
            "portfolio",
            "selector",
            "rotation",
            "taker",
            "risk_budget",
        }
        and all(
            pin(v) for k, v in contract.items() if k not in ("instrument", "currency", "taker")
        ),
        "CONTRACT",
    )
    require(
        pair["engine"] == lock.engine()
        and c["horizon_seconds"]
        == registration.protocol(registration.REOPEN)["change"]["outcome"]["primary_seconds"]
        and all(c[k] == contract[k] for k in ("instrument", "currency", "spec", "profile"))
        and pin(contract["selector"])
        and pin(contract["rotation"])
        and set(terms) == {"profile", "costs", "end", "funding_due"}
        and shadow.number(terms["profile"]["capital"]) > 0
        and terms["costs"]
        == {k: contract[k] for k in ("fee_model", "slippage_model", "funding_model", "taker")}
        and digest(terms["costs"]) == c["costs"]
        and digest(terms["profile"]) == c["profile"]
        and terms["costs"]["taker"] == contract["taker"]
        and 0 <= shadow.number(contract["taker"]) < 1,
        "CONTRACT",
    )
    w = s["windows"]
    require(set(w) == {"1", "2"}, "SLOTS")
    _separate([w["1"], w["2"]])
    now = time_ns()
    require(
        stamp(s["trained_ns"])
        and stamp(s["registered_ns"])
        and s["trained_ns"] <= s["registered_ns"] < now < w["1"]["start_ns"]
        and w["2"]["start_ns"] < shadow.ns(terms["funding_due"])
        and w["1"]["end_ns"] < w["2"]["start_ns"] < shadow.ns(terms["end"]) < w["2"]["end_ns"],
        "DEVELOPMENT",
    )
    return sealed(
        dict(
            schema=VERSION,
            implementation=implementation(),
            next=1,
            spec=s,
            issued_ns=now,
            completed={},
            **LIMITS,
        )
    )


def freeze(state, orders, source, terms, *, trusted_state, trusted_orders, trusted_terms):
    """Bind BOTH independent windows and Paper terms before even the first test session."""
    b = _state(state, trusted_state, "FREEZE")
    spec = b["spec"]
    require(
        set(orders) == set(trusted_orders) == {"4", "5"}
        and digest(terms) == trusted_terms
        and terms["costs"] == spec["terms"]["costs"]
        and terms["profile"] == spec["terms"]["profile"],
        "TERMS",
    )
    snapshot = source()
    require(set(terms) == set(spec["terms"]), "TERMS")
    req = {}
    trials = {}
    for slot, dev in (("4", "1"), ("5", "2")):
        o = registration._load(lambda: snapshot, orders[slot], trusted_orders[slot], time_ns())
        require(o["issued_ns"] <= time_ns(), "ISSUED")
        r = o["request"]
        req[slot] = r
        trials[slot] = {k: v["experiment"] for k, v in o["arms"].items()}
        w = r["windows"]
        d = spec["windows"][dev]
        require(
            r["slot"] == int(slot)
            and r["question"] == registration.REOPEN
            and r["contract"] == spec["contract"]
            and r["development"] == b["completed"][dev]["result"]
            and w["train"]["start_ns"] <= spec["trained_ns"] <= w["train"]["end_ns"]
            and w["development"] == d
            and b["completed"]["2"]["accepted_ns"] < w["validation"]["start_ns"]
            and o["issued_ns"] > b["completed"]["2"]["accepted_ns"],
            "REGISTRATION",
        )
    a, z = req["4"], req["5"]
    require(
        all(
            a[k] == z[k] for k in ("trial", "criteria", "embargo_ns", "embargo_basis", "expires_ns")
        )
        and all(a["windows"][k] == z["windows"][k] for k in ("train", "validation")),
        "PROTOCOL",
    )
    w4, w5 = (r["windows"]["independent"] for r in (a, z))
    w1, w2 = spec["windows"]["1"], spec["windows"]["2"]
    _separate([a["windows"]["train"], w1, w2, a["windows"]["validation"], w4, w5])
    now = time_ns()
    gap = a["embargo_ns"]
    require(
        w1["end_ns"] + gap < w2["start_ns"]
        and now < w4["start_ns"]
        and w5["start_ns"] < shadow.ns(terms["funding_due"])
        and w4["end_ns"] + gap < w5["start_ns"] < shadow.ns(terms["end"]) < w5["end_ns"],
        "INDEPENDENT",
    )
    require(
        now >= max(orders[k]["body"]["issued_ns"] for k in orders)
        and digest(source()) == digest(snapshot),
        "SOURCE",
    )
    b.update(
        next=4,
        frozen_ns=now,
        orders=trusted_orders,
        experiments=trials,
        source=digest(snapshot),
        test_terms=terms,
        independent={"4": w4, "5": w5},
    )
    return sealed(b)


def bind_independent(state, order, selection, group, source, *, trusted_state, trusted_selection):
    """Cross-reference the fixed I07 order with the actual step 24 selector before observation."""
    s = read(selection, trusted_selection)
    slot = s["slot"]
    require(type(slot) is int and slot in (4, 5), "INDEPENDENT")
    b = _state(state, trusted_state, slot)
    snapshot = source()
    c = b["spec"]["contract"]
    require(
        digest(snapshot) == b["source"]
        and s["selector"] == c["selector"]
        and s["rotation"] == c["rotation"]
        and s["compatibility"] == b["spec"]["pair"]["compatibility"],
        "SOURCE",
    )
    registered = b["orders"][str(slot)]
    choice = {
        k: s[k]
        for k in (
            "slot",
            "session",
            "mode",
            "role",
            "created_ns",
            "selected_ns",
            "start_ns",
            "data",
        )
    }
    choice.update(group=group, contract=c, order=registered)
    receipt = registration.bind(
        lambda: snapshot,
        order,
        sealed(choice),
        trusted_order=registered,
        trusted_selection=digest(choice),
    )
    require(digest(source()) == b["source"], "SOURCE")
    return sealed(dict(study=trusted_state, selection=trusted_selection, receipt=receipt, **LIMITS))


def _independent(b, slot, anchor, selection, loaded, link, link_pin):
    if slot in (1, 2):
        require(link is link_pin is None, "UNEXPECTED_LINK")
        return
    require(link is not None and pin(link_pin), "MISSING_LINK")
    bridge = read(link, link_pin)
    packet = bridge["receipt"]
    receipt = read(packet, packet["sha256"])
    require(
        bridge["study"] == anchor
        and bridge["selection"] == selection
        and receipt["order"] == b["orders"][str(slot)]
        and receipt["arms"] == b["experiments"][str(slot)]
        and receipt["loaded_ns"] <= loaded
        and receipt["training_allowed"] is receipt["productive_apply_authorized"] is False,
        "LINK",
    )


def _check(state, anchor, slot, order, selection, anchors):
    b = _state(state, anchor, slot)
    spec = b["spec"]
    o = read(order, anchors["order"])
    s = read(selection, anchors["selection"])
    r = o["registration"]
    w = (b["independent"] if slot in (4, 5) else spec["windows"])[str(slot)]
    previous = b["completed"]
    before = max(
        [b.get("frozen_ns", b["issued_ns"]), *[v["accepted_ns"] for v in previous.values()]]
    )
    match = re.fullmatch(rf"scheduled-([1-9][0-9]*)-s{slot}", s["session"])
    require(
        match and match[1] not in EXCLUDED and all(v["run"] != match[1] for v in previous.values()),
        "SERIES",
    )
    require(
        o["pair"] == spec["pair"]
        and r["slot"] == slot
        and type(r["slot"]) is int
        and s["selector"] == spec["contract"]["selector"]
        and s["rotation"] == spec["contract"]["rotation"]
        and r["approval"] == anchor
        and r["data"] == w["data"]
        and r["scope"] == "ISOLATED_COMPARISON"
        and (r["mode"], r["role"]) == lock.SLOTS[slot],
        "BINDING",
    )
    require(
        all(stamp(r[k]) for k in ("cutoff_ns", "completed_ns", "registered_ns", "expires_ns"))
        and before
        <= r["cutoff_ns"]
        <= r["completed_ns"]
        <= r["registered_ns"]
        < o["sealed_ns"]
        < s["created_ns"]
        <= s["start_ns"]
        and w["start_ns"] <= s["start_ns"] <= time_ns() < w["end_ns"] <= r["expires_ns"],
        "CLOCK",
    )
    binding = lock.bind(
        order, selection, trusted_order=anchors["order"], trusted_selection=anchors["selection"]
    )
    require(binding["body"]["status"] == "BOUND", "SELECTION")
    return b, s


def _advance(b, selection, result, trace, ok, reason, **links):
    x = read(result, result["sha256"])
    slot = selection["slot"]
    now = time_ns()
    window = (b["independent"] if slot in (4, 5) else b["spec"]["windows"])[str(slot)]
    require(
        type(slot) is int
        and x["slot"] == slot
        and x["session"] == selection["session"]
        and x["data"] == window["data"]
        and x["role"] == lock.SLOTS[slot][1]
        and x["training_allowed"] is x["productive_apply_authorized"] is False
        and x["authority"] == "NONE"
        and selection["start_ns"] < x["completed_ns"] <= now < window["end_ns"],
        "RESULT",
    )
    b["completed"][str(slot)] = dict(
        run=x["session"].split("-")[1],
        order=selection["order"],
        result=result["sha256"],
        accepted_ns=now,
        trace=digest(trace),
        status=x["status"],
        **links,
    )
    b["next"] = {1: 2, 2: "FREEZE", 4: 5, 5: "REVIEW"}[slot] if ok else "STOP"
    evidence = sealed(
        dict(
            slot=slot,
            role=x["role"],
            session=x["session"],
            source=result["sha256"],
            path="A",
            reason=reason,
            trace=trace,
            independent_improvement=None,
            **LIMITS,
        )
    )
    b["completed"][str(slot)]["evidence"] = evidence["sha256"]
    return sealed(b), result, evidence


def commit_signal(
    state,
    order,
    selection,
    prediction,
    observation,
    *,
    trusted_state,
    anchors,
    link=None,
    link_pin=None,
):
    """Call step 25 before any target mark is accepted."""
    slot = selection["body"]["slot"]
    require(type(slot) is int and slot in (1, 4), "SHADOW")
    b, s = _check(state, trusted_state, slot, order, selection, anchors)
    p = read(prediction, anchors["prediction"])
    event = read(observation, anchors["observation"])
    _independent(
        b,
        slot,
        trusted_state,
        anchors["selection"],
        event["load"]["body"]["loaded_ns"],
        link,
        link_pin,
    )
    ref = b["completed"].get("1")
    require(
        p["model"] == b["spec"]["model"]
        and p["development"] == (ref and ref["result"])
        and p["issued_ns"] >= order["body"]["sealed_ns"]
        and (
            slot == 1
            or (p["target_ns"] > ref["target_ns"] and p["prior"]["manifest"] == ref["manifest"])
        ),
        "MODEL",
    )
    f = event["forecast"]
    if f is not None:
        require(shadow.ns(f["training_known_at"]) <= b["spec"]["trained_ns"], "TRAINING")
    recorded = shadow.record(order, prediction, selection, observation, anchors=anchors)
    return sealed(
        dict(
            study=trusted_state,
            selection=s,
            order=order,
            prediction=prediction,
            record=recorded,
            **LIMITS,
        )
    )


def settle_signal(
    state,
    commit,
    outcome,
    *,
    trusted_state,
    trusted_commit,
    trusted_outcome,
    verified_result,
    reference=None,
    trusted_reference=None,
):
    c = read(commit, trusted_commit)
    s = c["selection"]
    require(c["study"] == trusted_state and s["slot"] in (1, 4), "COMMIT")
    b = _state(state, trusted_state, s["slot"])
    rec = c["record"]
    p = c["prediction"]
    result = shadow.settle(
        rec,
        p,
        outcome,
        trusted_record=rec["sha256"],
        trusted_prediction=p["sha256"],
        trusted_outcome=trusted_outcome,
        reference=reference,
        trusted_reference=trusted_reference,
    )
    require(result["sha256"] == verified_result, "VERIFIED_SHADOW")
    x = result["body"]
    trace = cycle.signal_trace(x, rec["body"])
    reason = x.get("reason")
    if x["status"] == "MEASURED":
        feasibility = x["step18"]["feasibility"]
        if x["decision_reason"] == "NO_FORECAST":
            reason = "NO_FORECAST"
        elif not feasibility or not all(
            feasibility["arms"][role]["sufficient"] is True for role in lock.ROLES
        ):
            reason = "DEPTH"
        elif x["step19"]["state"] is not True or x["step19"]["quality"] not in (
            "JUSTIFIED_STOP",
            "CORRECT_RELEASE",
        ):
            reason = "PROTECTION"
    return _advance(
        b,
        s,
        result,
        trace,
        x["status"] == "MEASURED" and reason is None,
        reason,
        manifest=x["manifest"],
        target_ns=x["target_ns"],
    )


def _costs(body):
    """Terminal valuation can add a fee not included in the final open snapshot."""
    if body["status"] != "PAIRED":
        return None
    amounts = {}
    for role, arm in body["arms"].items():
        last = arm["events"][-1]["after"]
        terminal = arm["terminal"]
        fee = D(last["fees"]) + D(
            str(terminal["fill"]["fee"]) if terminal["kind"] == "END_VALUATION" else "0"
        )
        funding = D(last["funding"])
        net = D(arm["net"])
        amounts[role] = dict(
            fees=str(fee),
            funding=str(funding),
            before_fees_and_funding=str(net + fee - funding),
            net=str(net),
        )
    old, new = (amounts[k] for k in ("baseline", "candidate"))
    saving = D(old["fees"]) - D(new["fees"])
    funding = D(new["funding"]) - D(old["funding"])
    trading = D(new["before_fees_and_funding"]) - D(old["before_fees_and_funding"])
    require(trading + saving + funding == D(body["candidate_minus_baseline"]), "CASH")
    return dict(
        currency=body["currency"],
        arms=amounts,
        execution_included=str(trading),
        fee_saving=str(saving),
        funding_difference=str(funding),
        forecast_advantage=None,
    )


def accounts(state, inputs, *, trusted_state, anchors, contract, link=None, link_pin=None):
    slot = inputs["selection"]["body"]["slot"]
    require(type(slot) is int and slot in (2, 5), "PAPER")
    b, s = _check(state, trusted_state, slot, inputs["order"], inputs["selection"], anchors)
    spec = b["spec"]
    _independent(
        b,
        slot,
        trusted_state,
        anchors["selection"],
        inputs["load"]["body"]["loaded_ns"],
        link,
        link_pin,
    )
    terms = b["test_terms"] if slot == 5 else spec["terms"]
    completed = b["completed"]
    require(
        anchors["shadow"] == completed[str(slot - 1)]["result"]
        and anchors.get("prior") == (completed["2"]["result"] if slot == 5 else None)
        and set(inputs)
        == set(anchors)
        == ({"order", "selection", "load", "shadow", "tape"} | ({"prior"} if slot == 5 else set())),
        "PARENTS",
    )
    tape = read(inputs["tape"], anchors["tape"])
    require(tape["model"] == spec["model"], "MODEL")
    for e in tape["events"]:
        f = e.get("forecast")
        if f is not None:
            require(
                e["kind"] == "EXIT" and shadow.ns(f["training_known_at"]) <= spec["trained_ns"],
                "TRAINING",
            )
    with localcontext(Context()):
        admitted = paper._admit(
            inputs, anchors, contract, terms, development_shadow=completed["1"]["result"]
        )
        result = paper._accounts(inputs, anchors, contract, terms, admitted)
        x = result["body"]
        trace = cycle.account_trace(x)
        trace["costs"] = _costs(x)
    ok = x["status"] == "PAIRED"
    return _advance(b, s, result, trace, ok, None if ok else "INCOMPLETE")


def review(state, evidence, *, trusted_state, anchors):
    """Verification reads return packets, never feeds holdout values into development."""
    b = read(state, trusted_state)
    require(b["next"] in ("STOP", "REVIEW"), "INCOMPLETE")
    _state(state, trusted_state, b["next"])
    require(set(evidence) == set(anchors) == set(b["completed"]), "COVERAGE")
    records = {}
    for slot, item in b["completed"].items():
        r = read(evidence[slot], anchors[slot])
        require(
            anchors[slot] == item["evidence"]
            and r["slot"] == int(slot)
            and r["role"] == lock.SLOTS[int(slot)][1]
            and r["source"] == item["result"]
            and digest(r["trace"]) == item["trace"]
            and r["session"] == f"scheduled-{item['run']}-s{slot}"
            and r["path"] == "A"
            and all(r[k] == v for k, v in LIMITS.items()),
            "RETURN",
        )
        records[slot] = dict(
            receipt=anchors[slot],
            role=r["role"],
            reason=r["reason"],
            measurement=r["trace"]["step18"],
        )
    return sealed(
        dict(
            schema=VERSION,
            study=trusted_state,
            records=records,
            status="REQUIRES_INDEPENDENT_ADJUDICATION" if b["next"] == "REVIEW" else "INCOMPLETE",
            training_inputs=[],
            ranking=None,
            independent_improvement=None,
            **LIMITS,
        )
    )


def deliver(index, state, inputs, *, trusted_state, anchors, judgment, trace):
    """Route only the accepted step 25/26 result through the existing step 27 reader."""
    b = read(state, trusted_state)
    _state(state, trusted_state, b["next"])
    x = read(inputs["result"], anchors["result"])
    entry = b["completed"][str(x["slot"])]
    require(anchors["order"] == entry["order"] and anchors["result"] == entry["result"], "SOURCE")
    packet = cycle.observe(
        inputs, anchors=anchors, judgment=judgment, trace=trace, cutoff_ns=entry["accepted_ns"]
    )
    return cycle.deliver(index, packet, trusted=packet["sha256"])
