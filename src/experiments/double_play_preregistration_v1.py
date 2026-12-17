"""I07. Prospective, single-question comparisons. No scheduling or trading authority."""

from dataclasses import fields
from decimal import Context, localcontext
from hashlib import sha256
import json
import re
from math import isfinite
from time import time_ns

from src.experiments import double_play_comparison_lock_v1 as lock
from src.experiments import double_play_measurement_plan_v1 as historical
from src.experiments import double_play_split_v1 as split
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp
from src.experiments.double_play_shadow_signal_v1 import ns, number
from src.ops.exit_policy_producer_binding_v1.constants_v1 import FROZEN_PROFIT_PROTECTION_DISTANCE
from src.ops.exit_policy_producer_binding_v1.producers_v1 import (
    evaluate_profit_protection_producer_v1,
)

REOPEN = "REOPEN"
PROTECT = "PROFIT_PROTECTION"
QUESTIONS = (REOPEN, PROTECT)
PARTITIONS = ("train", "development", "validation", "independent")
VERSION = "double_play_preregistration.v1"
INSPECTED = ("49335646858", "49590594194", "8372691855028772")
PLAN11 = "9d5b38e162e80b278fb90b19a772ac2b16b7d7fed4e971a3966881547d778ec8"
REPORT24 = "88108b73699ec75ff04e0003c91685e5810cb711a66a86c0a45a4c9205f291d7"


def require(condition, reason):
    if not condition:
        raise ValueError("PREREGISTRATION_" + reason)


def protocol(question):
    """The control is owned by the original consumer, never fitted to outcomes."""
    require(question in QUESTIONS, "QUESTION")
    rules = historical._rules()
    if question == REOPEN:
        change = dict(
            hypothesis=historical.reopening._hypothesis(),
            variable="immediate_reopen",
            policies={role: lock.policy_bytes(role).decode() for role in lock.ROLES},
            outcome=rules["timing"],
            missing="UNSCORED_NO_FORECAST",
            evaluation="TURN_MINUS_CLOSE_AFTER_COSTS_SAME_END_BOOK",
        )
    else:
        require(FROZEN_PROFIT_PROTECTION_DISTANCE == 200.0, "CONTROL_CHANGED")
        change = dict(
            hypothesis="Does individual protection improve closing cash after costs on the same position?",
            variable="profit_protection_signal",
            policies=dict(
                baseline=dict(
                    producer="profit_lock", price_distance=FROZEN_PROFIT_PROTECTION_DISTANCE
                ),
                candidate=dict(
                    producer="individual_profit_guard", estimator="I05_CONFIRMED_LEAVE_ONE_OUT"
                ),
            ),
            outcome="FIRST_DIVERGENCE_PER_EPISODE_UNTIL_COMMON_NATIVE_EXIT_OR_CENSOR",
            missing="RETAIN_IN_COVERAGE_NO_INVENTED_CLOSE",
            evaluation="CANDIDATE_MINUS_CONTROL_SIGNED_CLOSE_CASH_NO_SUCCESSOR",
        )
    return dict(
        schema=VERSION,
        question=question,
        change=change,
        seed=rules["seed"],
        source11=PLAN11,
        source24=REPORT24,
        excluded_runs=list(INSPECTED),
        unit="CONTRACT_QUOTE_CURRENCY",
        safety="KEEP_OTHER_EXITS_RISK_AND_CAPITAL_FIXED",
        fallback="NO_CHANGE",
        dependency="BLOCK_BY_SESSION_DAY_RELATED_INSTRUMENT_AND_SIMULTANEOUS_SLOTS",
        exclusion="NO_REUSE_OR_OVERLAPPING_ENDPOINTS",
        ties="ZERO_NO_ADVANTAGE",
        verdicts=["WIN", "LOSS", "TIE", "INSUFFICIENT_EVIDENCE", "INVALID_COMPARISON"],
        inference="NO_WINNER_FROM_DIAGNOSTIC_OR_SENSITIVITY",
        unresolved=rules["unresolved"],
        authority="NONE",
        productive_apply_authorized=False,
    )


def draft(question, source):
    components = {
        f.name.removesuffix("_digest")
        for f in fields(historical.sl01.CanonicalExperimentIdentityRequestV1)
        if f.name.endswith("_digest")
        and f.name not in ("dataset_digest", "split_policy_digest", "dirty_paths_digest")
    }
    require(
        set(source) == {"revision", "environment", "components"}
        and re.fullmatch("[a-f0-9]{40}", source["revision"])
        and set(source["components"]) == components
        and source["environment"]
        and all(
            files and all(pin(h) for h in files.values()) for files in source["components"].values()
        ),
        "COMPONENTS",
    )
    return sealed(
        dict(
            protocol=protocol(question),
            source=json.loads(lock.encode(source)),
            status="WAIT_NEW_INDEPENDENT_REGISTRATION",
            independent_test_allowed=False,
            order=None,
            authority="NONE",
        )
    )


def _controls(values, expiry):
    names = historical._rules()["unresolved"]
    require(set(values) == set(names), "CRITERIA")
    for key, item in values.items():
        require(
            isinstance(item, dict) and set(item) == {"value", "basis"} and pin(item["basis"]),
            "BASIS",
        )
        value = item["value"]
        if key == "minimum_coverage":
            ok = 0 < number(value) <= 1
        elif key == "minimum_net_improvement":
            ok = number(value) >= 0
        elif key == "effective_sample_size":
            ok = number(value) > 0
        elif key in ("independent_sessions", "independent_trial_budget"):
            ok = stamp(value)
        elif key == "independent_expiry":
            ok = stamp(value) and value == expiry
        else:
            # Named contracts for uncertainty, decision boundary, risk, stress,
            # multiplicity and stopping are externally reviewed data, never code.
            ok = pin(value)
        require(ok, "CRITERION_" + key)


def _windows(request, issued_ns):
    windows = request["windows"]
    gap = request["embargo_ns"]
    require(
        set(windows) == set(PARTITIONS)
        and type(gap) is int
        and gap >= 0
        and pin(request["embargo_basis"]),
        "SPLIT",
    )
    previous = 0
    used = set()
    for name in PARTITIONS:
        w = windows[name]
        require(
            set(w) == {"start_ns", "end_ns", "data", "groups"}
            and stamp(w["start_ns"])
            and stamp(w["end_ns"])
            and w["start_ns"] < w["end_ns"]
            and (not previous or previous + gap < w["start_ns"])
            and isinstance(w["groups"], list)
            and w["groups"],
            "WINDOW",
        )
        # A group denotes the complete dependency block, not a row or a slot.
        for key in [w["data"], *w["groups"]]:
            require(pin(key) and key not in used, "REUSE")
            used.add(key)
        previous = w["end_ns"]
    require(
        all(stamp(request[k]) for k in ("completed_ns", "registered_ns", "expires_ns"))
        and windows["validation"]["end_ns"]
        <= request["completed_ns"]
        <= request["registered_ns"]
        < issued_ns
        < windows["independent"]["start_ns"]
        < previous
        <= request["expires_ns"],
        "TIME",
    )


def _identity(source, request, question):
    rules = protocol(question)
    cfg = request["contract"]
    terms = dict(
        cfg,
        fee_model=[cfg["taker"], cfg["fee_model"]],
        risk_policy=[cfg["risk_policy"], cfg["risk_budget"]],
        market_context_contract=[
            cfg[k] for k in ("instrument", "spec", "currency", "profile", "selector", "rotation")
        ],
    )
    parts = {
        name: digest(dict(files=files, terms=terms.get(name)))
        for name, files in source["components"].items()
    }
    common = dict(
        git_sha=source["revision"],
        working_tree_status=historical.sl01.WORKING_TREE_CLEAN,
        strategy_identity=VERSION + "." + question,
        environment=source["environment"],
        seed=rules["seed"],
        dataset_digest=digest(request["windows"]),
        split_policy_digest=digest(
            dict(
                windows=request["windows"],
                gap=request["embargo_ns"],
                basis=request["embargo_basis"],
            )
        ),
        parent_lineage_ref=request["predecessor"] or rules["source24"],
        **{name + "_digest": h for name, h in parts.items()},
    )
    arms = {}
    for role, policy in rules["change"]["policies"].items():
        params = dict(
            policy=policy,
            registration=digest(request),
            rules=digest(rules),
            source=digest(source),
            contract=digest(cfg),
        )
        identity = historical.memory.canonical_record_payload(
            historical.sl01.build_canonical_experiment_identity_v1(
                historical.sl01.CanonicalExperimentIdentityRequestV1(
                    **common, strategy_params=params
                )
            )
        )
        historical.sl01.validate_canonical_experiment_identity_v1(identity)
        arms[role] = dict(
            parameters=params,
            identity=identity,
            experiment=historical.memory.derive_experiment_id_v1(identity["identity_digest"]),
        )
    require(arms["baseline"]["experiment"] != arms["candidate"]["experiment"], "ARMS")
    return arms


def _build(source, r, issued_ns):
    require(
        set(r)
        == {
            "question",
            "draft",
            "contract",
            "slot",
            "windows",
            "embargo_ns",
            "embargo_basis",
            "completed_ns",
            "registered_ns",
            "expires_ns",
            "criteria",
            "predecessor",
            "trial",
            "development",
            "development_slot",
        },
        "REQUEST",
    )
    q = r["question"]
    require(r["draft"] == draft(q, source)["sha256"] and pin(r["development"]), "SOURCE")
    slot = r["slot"]
    require(
        type(slot) is int
        and slot in (4, 5)
        and type(r["development_slot"]) is int
        and (r["development_slot"], slot) in ((1, 4), (2, 5)),
        "INDEPENDENT",
    )
    c = r["contract"]
    require(
        set(c)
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
        and isinstance(c["instrument"], str)
        and c["instrument"].strip()
        and c["currency"] in ("USD", "USDT")
        and all(pin(c[k]) for k in set(c) - {"instrument", "currency", "taker"})
        and 0 <= number(c["taker"]) < 1,
        "CONTRACT",
    )
    _controls(r["criteria"], r["expires_ns"])
    _windows(r, issued_ns)
    require(
        stamp(r["trial"]) and r["trial"] <= r["criteria"]["independent_trial_budget"]["value"],
        "BUDGET",
    )
    return dict(
        schema=VERSION,
        request=r,
        issued_ns=issued_ns,
        source=source,
        arms=_identity(source, r, q),
        protocol=protocol(q),
        authority="NONE",
        training_allowed=False,
        productive_apply_authorized=False,
    )


def register(source, request, *, trusted_request, previous=None):
    """Use a fresh source reader and a digest independently approved before run creation."""
    r = read(request, trusted_request)
    snapshot = json.loads(lock.encode(source()))
    now = time_ns()
    body = _build(snapshot, r, now)
    excluded = []
    if previous is None:
        require(r["predecessor"] is None and r["trial"] == 1, "PARENT")
    else:
        before = read(previous, r["predecessor"])
        old = before["request"]
        require(
            before["schema"] == VERSION
            and old["question"] == r["question"]
            and before["protocol"]["change"]["policies"]["baseline"]
            == body["protocol"]["change"]["policies"]["baseline"]
            and old["slot"] == r["slot"]
            and old["trial"] + 1 == r["trial"]
            and old["expires_ns"] <= r["windows"]["train"]["start_ns"]
            and old["criteria"]["independent_trial_budget"]
            == r["criteria"]["independent_trial_budget"],
            "REVISION",
        )
        excluded = before["excluded"] + list(old["windows"].values())
    body["excluded"] = excluded
    _disjoint(r, excluded)
    require(now <= time_ns() < r["windows"]["independent"]["start_ns"], "TIME")
    return sealed(body)


def _disjoint(request, excluded):
    prior = {key for w in excluded for key in [w["data"], *w["groups"]]}
    for window in request["windows"].values():
        require(prior.isdisjoint([window["data"], *window["groups"]]), "REUSE")


def _load(source, order, anchor, now):
    body = read(order, anchor)
    r = body["request"]
    require(
        len(body["excluded"]) == (r["trial"] - 1) * len(PARTITIONS)
        and (r["predecessor"] is None if r["trial"] == 1 else pin(r["predecessor"])),
        "PARENT",
    )
    _disjoint(r, body["excluded"])
    require(
        digest(dict(_build(source(), r, body["issued_ns"]), excluded=body["excluded"])) == anchor,
        "READBACK",
    )
    require(body["issued_ns"] <= now < r["expires_ns"], "EXPIRED")
    return body


def bind(source, order, selection, *, trusted_order, trusted_selection):
    """Freeze the actual selector receipt and both experiment IDs before reading observations."""
    now = time_ns()
    body = _load(source, order, trusted_order, now)
    s = read(selection, trusted_selection)
    loaded = time_ns()
    require(loaded >= now, "TIME")
    return sealed(_receipt(body, trusted_order, s, loaded))


def _validate_selection(body, trusted_order, s, now):
    r = body["request"]
    w = r["windows"]["independent"]
    require(
        set(s)
        == {
            "order",
            "session",
            "created_ns",
            "selected_ns",
            "start_ns",
            "slot",
            "mode",
            "role",
            "data",
            "group",
            "contract",
        }
        and s["order"] == trusted_order
        and all(stamp(s[k]) for k in ("created_ns", "selected_ns", "start_ns"))
        and body["issued_ns"] < s["created_ns"] <= s["selected_ns"] <= s["start_ns"] <= now
        and w["start_ns"] <= s["start_ns"] <= now < w["end_ns"],
        "SELECTION_TIME",
    )
    slot = r["slot"]
    require(
        type(s["slot"]) is int
        and s["slot"] == slot
        and (s["mode"], s["role"]) == lock.SLOTS[slot]
        and re.fullmatch(rf"scheduled-[1-9][0-9]*-s{slot}", s["session"])
        and s["session"].split("-")[1] not in INSPECTED
        and s["data"] == w["data"]
        and s["group"] in w["groups"]
        and digest(s["contract"]) == digest(r["contract"]),
        "SELECTION",
    )


def review(source, order, *, trusted_order, reader):
    """Both readers rederive both identities, including all restrictions."""
    require(reader in ("OPT", "GVEF"), "READER")
    body = _load(source, order, trusted_order, time_ns())
    return sealed(dict(reader=reader, order=trusted_order, plan=body, authority="NONE"))


def _views(body):
    return {
        role: lock.encode(
            dict(policy=json.loads(item["parameters"]["policy"]), experiment=item["experiment"])
        )
        for role, item in body["arms"].items()
    }


def _receipt(body, order, selection, now):
    _validate_selection(body, order, selection, now)
    r = body["request"]
    arms = {role: item["experiment"] for role, item in body["arms"].items()}
    common = dict(
        order=order,
        selection=digest(selection),
        evidence=selection,
        session=selection["session"],
        loaded_ns=now,
        expires_ns=r["windows"]["independent"]["end_ns"],
        arms=arms,
        authority="NONE",
        training_allowed=False,
        productive_apply_authorized=False,
    )
    if r["question"] == REOPEN:
        common.update(
            candidate=arms["candidate"],
            engine=lock.engine(),
            compatibility=dict(
                r["contract"],
                horizon_seconds=body["protocol"]["change"]["outcome"]["primary_seconds"],
            ),
            loaded={role: sha256(view).hexdigest() for role, view in _views(body).items()},
        )
    return common


def _reopen(body, receipt, event, now):
    e = event["body"]
    require(set(e) == {"receipt", "case", "forecast"}, "INPUT")
    f = e["forecast"]
    case = e["case"]
    r = body["request"]
    require(ns(case["packet"]["observed"]) <= now < ns(case["fill_cutoff"]), "LATE")
    if f is not None:
        require(
            ns(f["frozen_at"]) <= now
            and any(
                r["windows"][name]["start_ns"]
                <= ns(f["training_known_at"])
                <= r["windows"][name]["end_ns"]
                for name in ("train", "development")
            ),
            "TRAINING",
        )
    # The forecast is independently pinned for this candidate before the fill.
    decision = lock.compare_event(
        _views(body),
        receipt,
        case,
        f,
        trusted_receipt=receipt["sha256"],
        trusted_event=event["sha256"],
    )
    return sealed(dict(decision["body"], training_allowed=False))


def history_binding(r):
    # The independent session is never a supplier of labels.
    return digest([lock.SLOTS[r["slot"]][0], r["contract"], r["windows"]["development"]])


def original_signal(side, price, mark):
    require(
        side in ("long", "short") and price > 0 and mark > 0 and isfinite(price) and isfinite(mark),
        "CONTROL",
    )
    return evaluate_profit_protection_producer_v1(
        has_open_position=True,
        existing_position_side=side,
        entry_price=float(price),
        mark_price=float(mark),
        profit_protection_distance=FROZEN_PROFIT_PROTECTION_DISTANCE,
    ).triggered


def _protect(r, b, e, history, contract, now):
    c = r["contract"]
    split.validate_contract_metadata_v1(contract)
    require(
        set(e)
        == {
            "receipt",
            "session",
            "episode",
            "decision",
            "evidence",
            "at",
            "known",
            "expires",
            "mark_time",
            "book_time",
            "mark",
            "book",
            "position",
            "entry_price",
            "entry_fee",
            "opened",
            "funding_due",
            "funding",
            "covered",
            "stop",
            "exit",
            "cause",
            "counter",
            "distance",
            "equity",
            "maintenance",
            "reduce_contracts",
        }
        and digest(contract.to_dict()) == c["spec"]
        and contract.symbol == c["instrument"]
        and contract.quote_currency == c["currency"]
        and contract.contract_type == "linear"
        and e["session"] == b["session"]
        and pin(e["evidence"])
        and all(isinstance(e[k], str) and e[k].strip() for k in ("episode", "decision"))
        and type(e["covered"]) is bool,
        "POSITION",
    )
    require(
        b["loaded_ns"] <= ns(e["opened"]) < ns(e["at"]) <= now <= ns(e["expires"])
        and now < ns(e["funding_due"])
        and number(e["funding"]) == 0,
        "CLOCK",
    )
    p = split.cycle.market(
        e,
        dict(session=e["session"], funding_due=e["funding_due"], taker=c["taker"]),
        contract,
        ns(e["opened"]),
    )
    price, fee, stop = map(number, (e["entry_price"], e["entry_fee"], e["stop"]))
    require(
        p.old
        and not abs(p.old) % contract.min_qty
        and price > 0
        and stop > 0
        and not p.mark % contract.tick_size
        and fee == abs(p.old) * p.unit * price * p.fee,
        "ENTRY",
    )
    maintenance = number(e["maintenance"])
    require(
        maintenance == abs(p.old) * p.unit * p.mark * contract.maintenance_margin_rate, "MARGIN"
    )
    classes = split.individual.guard.scope.ee.ExitClass
    allowed = {
        "HOLD": (classes.NONE,),
        "REDUCE": (classes.HARD_RISK_EXIT, classes.ADVERSE_SCOPE_EXIT),
        "CLOSE": (classes.STRATEGY_INVALIDATION_EXIT, classes.REVERSAL_PREPARATION_EXIT),
        "MANDATORY": (classes.SAFETY_EXIT, classes.TIME_EXIT, classes.STRATEGY_INVALIDATION_EXIT),
    }
    action = e["exit"]
    require(classes(e["cause"]) in allowed.get(action, ()), "CAUSE")
    qty = e["reduce_contracts"]
    if action == "REDUCE":
        require(0 < number(qty) <= abs(p.old) and not number(qty) % contract.min_qty, "REDUCTION")
    else:
        require(qty is None, "REDUCTION")
    if (p.mark - stop) * p.old <= 0 or number(e["equity"]) <= maintenance:
        action = "MANDATORY"
    if action != "HOLD":
        return dict(
            status="COMMON_EXIT",
            choices=dict.fromkeys(lock.ROLES, action),
            reduce_contracts=qty if action == "REDUCE" else None,
        )
    if not e["covered"]:
        return dict(status="NO_COVERAGE", choices=dict.fromkeys(lock.ROLES))
    dev = r["windows"]["development"]
    binding = history_binding(r)
    require(
        all(
            dev["start_ns"] <= row.points[0].known_ns < row.confirmed_ns <= dev["end_ns"]
            and row.points[0].binding == binding
            for row in history
        )
        and split.individual.confirmed_digest(history, ns(p.stamp)) == r["development"],
        "HISTORY",
    )
    entry = dict(contracts=str(abs(p.old)), book=dict(net=str(-p.old * p.unit * price - fee)))
    _, forecast = split._profitable(p, e["episode"], entry, history, e, e["receipt"], binding)
    if forecast["status"] == "DEPTH":
        return dict(status="DEPTH", choices=dict.fromkeys(lock.ROLES))
    old = original_signal("long" if p.old > 0 else "short", price, p.mark)
    return dict(
        status="SIGNALS_ONLY",
        choices=dict(
            baseline="CLOSE" if old else "HOLD",
            candidate="CLOSE" if forecast["protect"] else "HOLD",
        ),
        forecast=forecast,
    )


def compare(
    source,
    order,
    receipt,
    event,
    *,
    trusted_order,
    trusted_receipt,
    trusted_event,
    history=(),
    contract=None,
):
    """Verify version, role and clock before consuming one externally bound pre-outcome event."""
    now = time_ns()
    body = _load(source, order, trusted_order, now)
    r = body["request"]
    b = read(receipt, trusted_receipt)
    checked = time_ns()
    require(checked >= now, "TIME")
    now = checked
    w = r["windows"]["independent"]
    require(
        stamp(b["loaded_ns"])
        and w["start_ns"] <= b["loaded_ns"] <= now < w["end_ns"]
        and digest(_receipt(body, trusted_order, b["evidence"], b["loaded_ns"])) == trusted_receipt,
        "RECEIPT",
    )
    e = read(event, trusted_event)
    require(e["receipt"] == trusted_receipt, "EVENT")
    with localcontext(Context()):
        if r["question"] == REOPEN:
            require(not history and contract is None, "SEPARATION")
            return _reopen(body, receipt, sealed(e), now)
        require(contract is not None, "SPEC")
        return sealed(
            dict(
                receipt=trusted_receipt,
                event=trusted_event,
                **_protect(r, b, e, tuple(history), contract, now),
                authority="NONE",
                training_allowed=False,
                productive_apply_authorized=False,
            )
        )
