"""02c. Offline reader eligibility. No scheduling, persistence or execution authority."""

import re
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp
from src.learning import stunde_null_v1 as start, stunde_null_market_v1 as market

VERSION = "stunde_null_readers.v1"
NS = market.replies.NS
SLOTS = (1, 2, 4, 5)
SCOPE = frozenset(
    "slot surface instrument native producer config horizon git_sha strategy target currency".split()
)


def _require(ok, reason):
    if not ok:
        raise ValueError("READER_" + reason)


def _scope(scope):
    slot = scope["slot"]
    _require(
        stamp(slot)
        and slot in SLOTS
        and set(scope) == SCOPE
        and all(
            isinstance(scope[k], str) and scope[k].strip() for k in SCOPE - {"slot", "currency"}
        )
        and all(pin(scope[k]) for k in ("producer", "config", "strategy"))
        and start._revision(scope["git_sha"]),
        "SCOPE",
    )
    shadow = slot in (1, 4)
    _require(
        (scope["surface"], scope["target"], scope["horizon"])
        == (
            ("SHADOW", "O4_CONFIRMED_DIRECTION_CORRECT", "N_BARS")
            if shadow
            else (
                "PAPER_EXCHANGE",
                "PAPER_CLOSED_EPISODE_NET_POSITIVE",
                "SIMULATED_POSITION_LIFECYCLE",
            )
        )
        and (
            scope["currency"] is None
            if shadow
            else isinstance(scope["currency"], str) and scope["currency"].strip()
        ),
        "TARGET",
    )
    return slot


def source(plan, *, store):
    """Project an already reconstructed original forward plan without its outcome."""
    _require(
        plan["schema"] == "scheduled_core_forward_test.v1"
        and plan["authority"] == "NONE"
        and plan["productive_apply_authorized"] is False
        and plan["action"] == "HOLD",
        "PLAN",
    )
    s = plan["sample"]
    slot = _scope(s["scope"])
    session, case = s["case"].split("/")
    _require(
        re.fullmatch(rf"scheduled-[1-9][0-9]*-s{slot}", session)
        and pin(case)
        and isinstance(store, str)
        and store.strip()
        and pin(s["learning_digest"])
        and all(
            isinstance(s[k], str) and s[k].strip() for k in ("source", "decision", "experiment")
        ),
        "CASE",
    )
    decision, known, created, frozen = map(
        market._ns, (s["decision_at"], s["known_at"], s["created_at"], plan["frozen_at"])
    )
    _require(0 < decision <= known and min(created, frozen) > 0, "CLOCK")
    return dict(
        store=store,
        session=session,
        scope=dict(s["scope"]),
        decision_ns=decision,
        available_ns=max(known, created, frozen),
        plan=digest(plan),
        **{k: s[k] for k in ("learning_digest", "source", "decision", "experiment")},
    )


def _difference(a, b):
    if a["store"] != b["store"]:
        return "STORE"
    if a["session"] == b["session"]:
        return "SESSION"
    x, y = a["scope"], b["scope"]
    if x["slot"] != y["slot"]:
        return "SLOT"
    if (x["instrument"], x["native"]) != (y["instrument"], y["native"]):
        return "INSTRUMENT"
    if x["git_sha"] != y["git_sha"]:
        return "REVISION"
    if x != y:
        return "CONTRACT"
    return None


def prior(a, b):
    """Directed historical comparison. No inference from mere membership."""
    _scope(a["scope"])
    _scope(b["scope"])
    reason = _difference(a, b)
    if reason:
        return reason
    _require(stamp(a["available_ns"]) and stamp(b["decision_ns"]), "CLOCK")
    if a["available_ns"] >= b["decision_ns"]:
        return "LATE"
    if any(a[k] == b[k] for k in ("source", "decision", "experiment", "learning_digest")):
        return "DUPLICATE"
    return "CANDIDATE"


def host_window(*, slot, earliest_ns, deadline_ns, valid_from_ns, valid_until_ns):
    """Inclusive ns bounds for the requested host check, not a reservation."""
    _require(
        stamp(slot)
        and slot in SLOTS
        and all(stamp(t) for t in (earliest_ns, deadline_ns, valid_from_ns, valid_until_ns))
        and valid_from_ns <= valid_until_ns,
        "WINDOW",
    )
    # Only the scheduled Shadow companion has a 90-second preparation margin.
    reserve = 90 * NS if slot in (1, 4) else 0
    horizon = start.journal.DURATION * NS if slot == 4 else 0
    lo = max(earliest_ns, valid_from_ns)
    hi = min(deadline_ns - reserve - 1, valid_until_ns - reserve - horizon)
    reason = "DEADLINE" if lo + reserve >= deadline_ns else "VALIDITY" if hi < lo else None
    return dict(first_ns=lo, last_ns=hi, block=reason)


def next_core(plan, *, store, plan_pin, calendar, calendar_pin, as_of_ns):
    """Before choosing a slot, intersect only previously registered reader windows.

    valid_* describe proposed selection coverage. fresh_until_ns is the caller's
    explicit inclusive evidence bound. Missing coverage cannot authorize reuse.
    """
    _require(stamp(as_of_ns) and digest(plan) == plan_pin, "PARENT")
    a = source(plan, store=store)
    body = read(calendar, calendar_pin)
    _require(
        body["schema"] == VERSION
        and body["authority"] == "NONE"
        and body["parent"] == plan_pin
        and body["store"] == store
        and stamp(body["known_ns"])
        and a["available_ns"] <= body["known_ns"] <= as_of_ns,
        "CALENDAR",
    )
    checks = {}
    duties = set()
    for offer in body["readers"]:
        slot = _scope(offer["scope"])
        session = offer["session"]
        _require(
            stamp(offer["run"])
            and session == f"scheduled-{offer['run']}-s{slot}"
            and offer["role"] == start.journal.ROLES[slot]
            and pin(offer["obligation"])
            and stamp(offer["start_ns"])
            and stamp(offer["end_ns"])
            and offer["start_ns"] <= offer["end_ns"]
            and offer["reader_revision"] == offer["scope"]["git_sha"]
            and session not in checks
            and offer["obligation"] not in duties,
            "ADDRESS",
        )
        duties.add(offer["obligation"])
        reason = _difference(a, offer)
        receipt = dict(obligation=offer["obligation"], block=reason)
        checks[session] = receipt
        if reason:
            continue
        if not stamp(offer["fresh_until_ns"]):
            receipt["block"] = "FRESHNESS_UNKNOWN"
            continue
        w = host_window(
            slot=slot,
            earliest_ns=max(offer["start_ns"], as_of_ns + 1),
            deadline_ns=offer["deadline_ns"],
            valid_from_ns=offer["valid_from_ns"],
            valid_until_ns=offer["valid_until_ns"],
        )
        end = min(w["last_ns"], offer["end_ns"], offer["fresh_until_ns"])
        if w["block"] or w["first_ns"] > end:
            receipt["block"] = w["block"] or (
                "STALE" if offer["fresh_until_ns"] < w["first_ns"] else "CLOSED"
            )
        else:
            receipt.update(first_ns=w["first_ns"], last_ns=end)
    first = min((v["first_ns"] for v in checks.values() if not v["block"]), default=None)
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            parent=plan_pin,
            calendar=calendar_pin,
            as_of_ns=as_of_ns,
            checks=checks,
            status="WINDOW_ONLY" if first else "NO_WINDOW",
            earliest=sorted(k for k, v in checks.items() if first and v.get("first_ns") == first),
        )
    )


def observation(question, *, parent, request, canonical, selection, trace, trace_pin, as_of_ns):
    """A pinned 02a readback can answer a market question, never a CORE session."""
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.market_ols_next_forecast_v1 import (
        _target_contract,
    )

    q = question
    _require(
        start._revision(parent["revision"])
        and pin(selection)
        and q["session"] == f"scheduled-{parent['source']['run']}-s{parent['slot']}"
        and stamp(as_of_ns)
        and market.replies._contract(q, parent, as_of_ns) == market.replies.MARKET
        and pin(q["obligation"])
        and q["obligation"] == parent["obligation"]
        and q["selection"] == selection
        and digest_v1(request) == q["origin"]
        and request["price_family"] == "MARK_PRICE"
        and request["expected_price_basis_kind"] == "O4_BAR_CLOSE_FINALIZED"
        and request["source_kind"] == "RECORDED_PUBLIC_MD"
        and request["o4_interval_id"] == "PT1H"
        and request["n_bars"] == 2
        and market._ns(request["horizon_start_time_utc"]) == q["start_ns"]
        and request["max_end_age_seconds"] == q["ttl_s"],
        "QUESTION",
    )
    identity = request["market_identity"]
    _require(
        identity["instrument_ref"] == canonical
        and identity["native_instrument_ref"] == q["native"]
        and identity["dataset_generation"] == "scheduled.mark.v1." + parent["revision"],
        "MARKET",
    )
    end = q["end_ns"]
    expires = end + q["ttl_s"] * NS
    result = dict(
        schema=VERSION,
        authority="NONE",
        question=market.replies.question_id(q),
        contract=digest_v1(_target_contract(request)),
        first_ns=end,
        last_ns=expires,
        status="OPEN" if as_of_ns <= expires else "MISSING",
        proof=None,
    )
    if trace is None:
        _require(trace_pin is None, "MISSING")
        return sealed(result)
    t = read(trace, trace_pin)
    reply = t["answer"]
    _require(
        t["schema"] == market.VERSION
        and t["register"] == start.REGISTER
        and t["authority"] == "NONE"
        and t["kind"] == "O4"
        and t["field"] == "MARK_PRICE"
        and t["native"] == q["native"]
        and t["session"] == q["session"]
        and t["selection"] == selection
        and t["end_ns"] == end
        and reply["question"] == result["question"]
        and reply["origin"] == q["origin"]
        and reply["stage"] == "O4"
        and reply["readable"] is True
        and pin(reply["proof"])
        and stamp(reply["known_ns"])
        and end <= market._ns(t["last"]["capture"]) <= reply["known_ns"] <= min(as_of_ns, expires),
        "REPLY",
    )
    return sealed(
        dict(result, status="MARKET_ONLY", proof=reply["proof"], known_ns=reply["known_ns"])
    )


def project(raw, report, *, report_pin):
    """Bind the complete local replay to the four register entries owned by 02c."""
    b = read(report, report_pin)
    _require(
        b["schema"] == VERSION
        and b["register"] == start.REGISTER
        and b["authority"] == "NONE"
        and pin(b["delivery"])
        and len(b["orders"]) == 20
        and len(set(b["orders"])) == 20
        and all(pin(v) for v in b["orders"])
        and pin(b["pairs"])
        and pin(b["questions"]),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "02c" else None)
        for k, v in start.routes(raw).items()
    }
