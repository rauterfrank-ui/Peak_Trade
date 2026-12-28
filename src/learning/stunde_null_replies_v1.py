"""01b. Offline first missing replies. No scheduling, writes, retries or promotion."""

from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp
from src.learning import stunde_null_v1 as start

VERSION = "stunde_null_replies.v1"
NS = 10**9
# Stage, first reader, meaning of its evidence. Order is local to one question.
RESEARCH = (
    ("ADMISSION", "SL", "learning_input"),
    ("REQUEST", "SL", "research_request"),
    ("FIRST", "GVEF", "native_packet"),
    ("NEXT", "GVEF", "native_packet"),
    ("SEARCH_ONCE", "SL", "follow_up_decision"),
    ("REGISTERED", "SL", "quote_window_utc_ns"),
    ("QUOTE", "SL", "half_spread_bps"),
    ("SPREAD_RETURN", "SL", "gap_receipt"),
    ("FOLLOW_UP", "SL", "native_packet"),
    ("CHAIN", "FA", "mechanism_only"),
)
MARKET = (("O4", "INT", "mark_log_return"),)
PACKETS = {"FIRST", "NEXT", "FOLLOW_UP"}


def _require(condition, reason):
    if not condition:
        raise ValueError("REPLY_" + reason)


def question_id(question):
    """The delivery obligation already binds calendar, term, role and slot."""
    return digest([VERSION, question])


def _contract(q, parent, now):
    kind = q["kind"]
    receipt = parent["receipt"]
    _require(
        kind in ("RESEARCH", "MARKET")
        and parent["status"] == "OBSERVED"
        and receipt
        and receipt["session"] == q["session"]
        and parent["slot"] in (1, 2, 4, 5)
        and q["known_ns"] >= parent["due"] * NS
        and pin(q["origin"])
        and pin(q["selection"])
        and isinstance(q["native"], str)
        and q["native"].strip()
        and all(stamp(q[k]) for k in ("start_ns", "end_ns", "known_ns"))
        and q["start_ns"] < q["end_ns"]
        and q["known_ns"] <= now,
        "TRIGGER",
    )
    if kind == "MARKET":
        _require(
            parent["slot"] in (1, 4)
            and q["known_ns"] <= q["start_ns"]
            and q["end_ns"] - q["start_ns"] == 7200 * NS
            and stamp(q["ttl_s"]),
            "MARKET",
        )
        return MARKET
    _require(
        q["ttl_s"] is None
        and q["end_ns"] <= q["known_ns"]
        and receipt["state"] in ("RETURNED", "FINISHED"),
        "RESEARCH",
    )
    return RESEARCH


def read_o4(q, *, request, archive, selection_path, evaluated_at_utc, expected_measurement):
    """Re-read an independent frozen two-bar target with the recorded market owner."""
    from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
        offline_recorded_market_replay_v1 as market,
    )
    from src.experiments.scheduled_core_learning_v1 import _utc
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        ranked_shadow_observation_scope_v1,
    )

    at = _utc(evaluated_at_utc).value
    _require(
        q["kind"] == "MARKET"
        and digest_v1(request) == q["origin"]
        and request["market_identity"]["native_instrument_ref"] == q["native"]
        and request["price_family"] == "MARK_PRICE"
        and request["expected_price_basis_kind"] == "O4_BAR_CLOSE_FINALIZED"
        and request["n_bars"] == 2
        and request["o4_interval_id"] == "PT1H"
        and _utc(request["horizon_start_time_utc"]).value == q["start_ns"]
        and q["end_ns"] == q["start_ns"] + 7200 * NS
        and q["ttl_s"] == request["max_end_age_seconds"]
        and q["end_ns"] <= at <= q["end_ns"] + q["ttl_s"] * NS,
        "TARGET",
    )
    with ranked_shadow_observation_scope_v1(selection_path) as scope:
        _require(
            scope
            and scope.session == q["session"]
            and scope.revision == archive.repository_sha
            and scope.n5_source["selection_digest"] == q["selection"]
            and scope.instrument.native_id == q["native"]
            and scope.instrument.canonical_id == request["market_identity"]["instrument_ref"]
            and request["market_identity"]["dataset_generation"]
            == "scheduled.mark.v1." + scope.revision,
            "SELECTION",
        )
        data = market.measure_recorded_market_horizon_v1(
            archive=archive, request=request, evaluated_at_utc=evaluated_at_utc
        )
        scope.check_generation()
    measurement = data["measurement"]
    _require(
        pin(expected_measurement) and digest_v1(measurement) == expected_measurement, "MEASUREMENT"
    )
    return dict(
        question=question_id(q),
        origin=q["origin"],
        stage="O4",
        proof=expected_measurement,
        known_ns=at,
        readable=True,
    )


def _trace(q, stages, evidence, now, parent):
    key = question_id(q)
    last = q["known_ns"]
    aborted = parent["receipt"]["state"] not in ("RETURNED", "FINISHED")
    first = None
    trace = []
    registered = None
    for stage, reader, unit in stages:
        proof = evidence.get((key, stage))
        observed = proof["known_ns"] if proof else None
        due = q["known_ns"] if stage == "ADMISSION" else None
        limit = None
        inclusive = False
        if stage == "O4":
            due = q["end_ns"]
            inclusive = True
            limit = due + q["ttl_s"] * NS
        if stage == "QUOTE" and registered is not None:
            due = registered
            limit = registered + 60 * NS
        if proof and stage in ("REGISTERED", "QUOTE", "O4", "ADMISSION"):
            _require(stamp(observed), "CLOCK")
        if proof and stage == "ADMISSION":
            _require(observed == q["known_ns"], "ADMISSION_TIME")
        if observed is not None:
            _require(stamp(observed) and last <= observed <= now, "ORDER")
            last = observed
        if stage == "REGISTERED" and proof and proof["readable"]:
            registered = observed
        status = "MISSING"
        if proof:
            status = "READ" if proof["readable"] else "UNREADABLE"
            if stage == "QUOTE" and registered is not None:
                if not registered < observed < limit:
                    status = "OUTSIDE_MINUTE"
            if stage == "O4" and not due <= observed <= limit:
                status = "OUTSIDE_TARGET"
        elif stage == "QUOTE" and limit is not None:
            status = "EXPIRED" if now >= limit else "PENDING"
        elif stage == "O4":
            status = "NOT_DUE" if now < due else "EXPIRED" if now > limit else "PENDING"
        if stage == "O4" and aborted:
            status = "NO_ADMISSION_CONFIRMED"
        if first is None and status != "READ":
            first = stage
        trace.append(
            dict(
                stage=stage,
                reader=reader,
                unit=unit,
                status=status,
                due_ns=due,
                limit_ns=limit,
                inclusive=inclusive,
                answer=proof,
                reachable=first is None or first == stage,
            )
        )
    return dict(
        question=key,
        trigger=q,
        job_state=parent["receipt"]["state"],
        first=first,
        trace=trace,
        disposition="OPEN" if first else "TARGET_READ" if q["kind"] == "MARKET" else "CHAIN_READ",
        authority="NONE",
    )


def review(delivery, questions, observations, *, delivery_pin, questions_pin, observations_pin):
    """Read three independently anchored packets. No inference of duties from answers."""
    parent = read(delivery, delivery_pin)
    plan = read(questions, questions_pin)
    replies = read(observations, observations_pin)
    _require(
        parent["schema"] == start.VERSION
        and parent["register"] == start.REGISTER
        and parent["case"] == "01a"
        and parent["authority"] == "NONE"
        and stamp(parent["as_of"])
        and set(plan) == {"delivery", "questions"}
        and plan["delivery"] == delivery_pin
        and set(replies) == {"plan", "answers"}
        and replies["plan"] == questions_pin,
        "PARENTS",
    )
    now = parent["as_of"] * NS
    _require(isinstance(plan["questions"], list) and isinstance(replies["answers"], list), "ROWS")
    parents = {r["obligation"]: r for r in parent["rows"]}
    _require(len(parents) == len(parent["rows"]), "AMBIGUOUS")
    triggers = start._index(
        plan["questions"],
        "obligation kind session native selection origin start_ns end_ns known_ns ttl_s",
        "kind origin",
    )
    expected = {}
    bindings = {}
    for q in triggers.values():
        oid = q["obligation"]
        _require(pin(oid) and oid in parents, "ORPHAN")
        pair = (q["native"], q["selection"])
        _require(bindings.setdefault(oid, pair) == pair, "SELECTION")
        expected[question_id(q)] = (q, _contract(q, parents[oid], now))
    evidence = start._index(
        replies["answers"], "question origin stage proof known_ns readable", "question stage"
    )
    owners = {}
    for (key, stage), item in evidence.items():
        _require(key in expected and stage in {s[0] for s in expected[key][1]}, "ORPHAN")
        _require(item["origin"] == expected[key][0]["origin"], "ORIGIN")
        _require(parent["historical"] is True or stamp(item["known_ns"]), "CLOCK")
        proof = item["proof"]
        _require(pin(proof) and type(item["readable"]) is bool, "PROOF")
        _require(proof not in owners, "REUSED_PROOF")
        owners[proof] = (key, stage)
    cases = {
        k: _trace(q, stages, evidence, now, parents[q["obligation"]])
        for k, (q, stages) in sorted(expected.items())
    }
    return sealed(
        dict(
            schema=VERSION,
            case="01b",
            register=start.REGISTER,
            authority="NONE",
            as_of=parent["as_of"],
            parents=[delivery_pin, questions_pin, observations_pin],
            cases=cases,
            without_trigger={k: parents[k]["status"] for k in sorted(set(parents) - set(bindings))},
            unmatched_sources=parent["unmatched_sources"],
            unmatched_receipts=parent["unmatched_receipts"],
            packets={p: dict(question=k, stage=s) for p, (k, s) in owners.items() if s in PACKETS},
        )
    )


def project(raw, report, *, report_pin):
    """Retain the original path and its limits. Link the check without assigning case outcomes."""
    body = read(report, report_pin)
    _require(
        body["schema"] == VERSION
        and body["case"] == "01b"
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE",
        "REPORT",
    )
    return {
        key: dict(path, check=report_pin if path["first_case"] == "01b" else None)
        for key, path in start.routes(raw).items()
    }
