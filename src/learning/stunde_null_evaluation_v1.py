"""11a. Offline evidence only. Keep the candidate gate, validation and economics distinct."""

from fractions import Fraction
from time import time_ns

from src.evaluation.golden_vectors.integration import bounded_required_domain_fanout_v1 as fanout
from src.evaluation.golden_vectors.integration import domain_result_binding_v1 as binding
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed, stamp
from src.experiments.double_play_feedback_v1 import digest
from src.learning import stunde_null_candidate_v1 as candidate
from src.learning import stunde_null_meta_d_v1 as meta
from src.learning import stunde_null_v1 as start

VERSION = "stunde_null_evaluation.v1"
LIMITS = dict(
    authority="NONE",
    registration_allowed=False,
    training_allowed=False,
    productive_apply_authorized=False,
    economic_acceptance=False,
    full_system_accepted=False,
)
FIELDS = {
    "corpus",
    "reference",
    "costs",
    "minimum_edge",
    "uncertainty",
    "risk",
    "comparison",
    "replication",
}
CONTROLS = {1: 4, 2: 5}


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_EVAL_" + reason)


def _receipt(stage, **values):
    return sealed(dict(schema=VERSION, stage=stage, **LIMITS, **values))


def reproduce(archive, plan, receipt_id, *, plan_pin):
    """Check current-generation originals and rerun every required evaluator twice."""
    meta.prior.original._offline()
    _check(
        pin(receipt_id) and binding.binding_digest_v1("plan.v1", plan.to_dict_v1()) == plan_pin,
        "PLAN",
    )
    system = fanout.read_system_evaluation_v1(archive, receipt_id, expected_plan=plan)
    domains = {}
    for req in plan.required:
        name = req.domain
        ref = system["domains"][name]
        _check(ref["status"] == "PASS" and pin(ref["receipt_id"]), "REQUIRED")
        raw = archive.get_v1("domain", ref["receipt_id"])
        context = fanout.DomainEvaluationContextV1.model_validate(raw["context"])
        calls = raw["calls"]
        _check([c["kind"] for c in calls] == ["baseline", "candidate"] * 2, "CALLS")
        results = []
        for call in calls:
            # RANK and OPT compare against the baseline held by this evaluator instance.
            if call["kind"] == "baseline":
                evaluator = fanout.EVALUATORS[name]()
            method = getattr(evaluator, "evaluate_" + call["kind"])
            value = method(context=context, replay=context.replay_trace).model_dump(
                mode="json", by_alias=True
            )
            _check(value == call["result"], "REPLAY")
            results.append(digest(value))
        _check(results[:2] == results[2:], "REPEAT")
        domains[name] = dict(
            receipt=ref["receipt_id"],
            calls=results,
            corpus=context.corpus_identity.corpus_digest,
            matrix=context.run_manifest.constraint_matrix_digest,
            numeric=[v["original_bytes_sha256"] for v in raw["numeric_evidence"]],
        )
    _check(system["mechanism_status"] == "PASS", "MECHANISM")
    return _receipt(
        "MECHANISM",
        plan=plan_pin,
        system=receipt_id,
        domains=domains,
        excluded=system["not_required"],
        economics=system["economic_quality"],
    )


def _criteria(values):
    _check(set(values) == FIELDS and all(pin(v) for v in values.values()), "CRITERIA")


def candidate_design(native, experiment, criteria, development_ns):
    """Retain this external anchor before development. Match the 09a design verbatim."""
    meta.prior.original._offline()
    now = time_ns()
    _criteria(criteria)
    _check(
        isinstance(native, str)
        and native.strip()
        and pin(experiment)
        and stamp(development_ns)
        and now < development_ns,
        "DESIGN",
    )
    return sealed(
        dict(
            schema=candidate.VERSION,
            native=native,
            experiment=experiment,
            criteria=dict(criteria),
            frozen_ns=now,
            development_ns=development_ns,
        )
    )


def preflight(
    run, work, packet, chain, request, *, design, design_pin, review_pin, archive, plan, plan_pin
):
    """Verify the independently supplied 09a review before its first receipt. Never dispatch."""
    meta.prior.original._offline()
    original = read(design, design_pin)
    _criteria(original["criteria"])
    _check(
        request["design_pin"] == design_pin
        and request["preflight_pin"] == review_pin
        and request.get("prior_plan") is None,
        "PINS",
    )
    duty = candidate.inspect(run, work, packet, chain, **request)
    review = read(request["preflight"], review_pin)
    _check(
        duty["status"] == "MISSING_FIRST_RECEIPT"
        and review["reviewed_ns"] <= time_ns() < duty["limit_ns"]
        and original["development_ns"] < review["reviewed_ns"] < duty["limit_ns"],
        "CUTOFF",
    )
    evaluation = chain["evaluation"]
    proof = reproduce(archive, plan, review["receipt"], plan_pin=plan_pin)
    domains = proof["body"]["domains"]
    _check(
        set(domains) == {"self_learning"}
        and domains["self_learning"]["receipt"] == evaluation["domain_receipt_id"]
        and proof["body"]["economics"]["status"] == evaluation["economic_status"],
        "SL_SCOPE",
    )
    return _receipt(
        "PRECHECK",
        frozen_ns=original["frozen_ns"],
        development_ns=original["development_ns"],
        design=design_pin,
        review=review_pin,
        mechanism=proof,
        question=duty["question"],
        instruction=duty["instruction"],
        slot=duty["slot"],
        native=duty["native"],
        experiment=duty["experiment"],
        reviewed_ns=review["reviewed_ns"],
        status="AWAIT_INDEPENDENT_MEASUREMENT",
    )


def monetary_panel(
    precommit, *, trusted, baseline, previous=None, trusted_previous=None, measurement=None
):
    """Only the REOPEN owner can measure the registered account panel and the cost stress."""
    meta.prior.original._offline()
    locked = start.verify_precommit(precommit, trusted=trusted, baseline=baseline)
    if locked["status"] == "MISSING_INDEPENDENT_DESIGN":
        _check(previous is trusted_previous is measurement is None, "NO_DESIGN")
        return _receipt("REOPEN", source=trusted, status=locked["status"], panel=None)
    plan = locked["proposal"]
    _check(locked["development_ns"] <= time_ns(), "DEVELOPMENT")
    panel = start.criteria.advance(
        plan,
        trusted=plan["sha256"],
        previous=previous,
        trusted_previous=trusted_previous,
        measurement=measurement,
    )
    return _receipt("REOPEN", source=trusted, status=panel["body"]["next_step"], panel=panel)


def _windows(windows, seen, after):
    _check(isinstance(windows, list) and windows, "WINDOWS")
    for w in windows:
        _check(
            set(w) == {"start_ns", "end_ns", "data", "groups", "target"}
            and stamp(w["start_ns"])
            and stamp(w["end_ns"])
            and after <= w["start_ns"] < w["end_ns"]
            and isinstance(w["groups"], list)
            and w["groups"],
            "WINDOW",
        )
        for value in [w["data"], w["target"], *w["groups"]]:
            _check(pin(value) and value not in seen, "REUSE")
            seen.add(value)
        after = w["end_ns"]
    return after


def reserve(bundle, run, protocol, *, bundle_pin, trusted):
    """Predeclare a B/C Brier comparison. The control is not a second training example."""
    meta.prior.original._offline()
    now = time_ns()
    p = read(protocol, trusted)
    _check(
        set(p)
        == {
            "slot",
            "lane",
            "criteria",
            "development_ns",
            "development_end_ns",
            "training",
            "controls",
            "metric",
            "unit",
            "minimum",
            "authority",
        }
        and p["metric"] == "BRIER"
        and p["unit"] == "1"
        and p["authority"] == "NONE"
        and type(p["slot"]) is int
        and p["slot"] in CONTROLS
        and p["lane"] in meta.READERS
        and stamp(p["development_ns"])
        and stamp(p["development_end_ns"])
        and now < p["development_ns"] < p["development_end_ns"],
        "PROTOCOL",
    )
    values = p["criteria"]
    _criteria(values)
    _check(
        isinstance(p["minimum"], str)
        and 0 <= Fraction(p["minimum"]) <= 1
        and values["minimum_edge"] == digest([p["metric"], p["unit"], p["minimum"]])
        and values["replication"] == digest(p["controls"])
        and values["corpus"] == digest(p["training"]),
        "METHOD",
    )
    seen = set()
    end = _windows(p["training"], seen, 0)
    _check(
        p["training"][0]["start_ns"] >= p["development_ns"] and end <= p["development_end_ns"],
        "TRAINING",
    )
    _windows(p["controls"], seen, p["development_end_ns"])
    source = read(bundle, bundle_pin)["shared"]["body"]["question"]["scope"]
    slot = p["slot"]
    scope = dict(source, slot=slot, surface=candidate.slots._ROLES[slot][0], git_sha=run.sha)
    roles = meta.prior._roles(bundle, bundle_pin, run, scope, now)
    return _receipt(
        "RESERVED",
        bundle=bundle_pin,
        roles=roles,
        native=source["native"],
        protocol=p,
        frozen_ns=now,
    )


def _role(lock, slot):
    (role,) = [r for r in lock["roles"] if r["slot"] == slot]
    return role


def _origin(root, lock, receipt_pin):
    """Read the actual 10d question, both earlier agendas and the registered successor."""
    result = read(meta.trials.read_v1(meta._path(root, "receipt")), receipt_pin)
    decision = result["decision"]
    source = meta.trials.read_v1(meta._path(root, decision))
    d, version, _ = meta._issued(root, source, decision)
    state = meta.returns.reopen(root, result["child"])
    task = meta.returns._pending(state, result["key"])
    p = lock["protocol"]
    m = d["mandate"]
    _check(
        lock["schema"] == VERSION
        and lock["stage"] == "RESERVED"
        and m["bundle"] == lock["bundle"]
        and d["role"] == _role(lock, p["slot"])
        and state["scope"]["native"] == lock["native"]
        and d["lane"] == p["lane"] == task["route"]
        and p["development_ns"]
        <= d["cutoff_ns"]
        < m["start_ns"]
        < m["end_ns"]
        <= p["development_end_ns"]
        and task["issued_ns"] <= p["development_end_ns"]
        and task == result["task"]
        and task["source"] == version
        and task["action"] == "NEEDS_INDEPENDENT_TEST"
        and task["parent"] == d["parents"][d["lane"]]["key"]
        and result["remaining"] == 0,
        "ORIGIN",
    )
    forbidden = set()
    for key in [version, *(v["agenda"] for v in d["parents"].values())]:

        def item(name):
            return meta.trials.read_v1(meta.store.path(root, key, name))

        frozen = item("predictions")
        label = item("settled")["label"]
        _check(label["known_ns"] < p["controls"][0]["start_ns"], "LATE")
        forbidden.update(
            [
                frozen["target"],
                label["source"],
                *[r["registration"] for r in frozen["predictions"].values()],
            ]
        )
    _windows(p["training"], forbidden, 0)
    _windows(p["controls"], forbidden, p["development_end_ns"])
    return result, task, version, forbidden


def register(root, reservation, *, trusted, receipt_pin):
    """Fix the actual version after 10d and before any control observations."""
    lock = read(reservation, trusted)
    result, task, version, excluded = _origin(root, lock, receipt_pin)
    p = lock["protocol"]
    now = time_ns()
    start_ns = p["controls"][0]["start_ns"]
    path = meta._path(root, "validation-plan")
    previous = meta.trials.read_v1(path) if path.exists() else None
    issued = previous["body"]["issued"] if previous is not None else now
    _check(
        stamp(issued) and task["issued_ns"] < issued < start_ns and issued <= now, "REGISTRATION"
    )
    plan = dict(
        role="INDEPENDENT_VALIDATION",
        loop=p["lane"],
        issued=issued,
        start=start_ns,
        development_session=_role(lock, p["slot"])["session"],
        session=_role(lock, CONTROLS[p["slot"]])["session"],
        version=version,
        parent=digest(task),
        authority="NONE",
        reservation=trusted,
        receipt=receipt_pin,
    )
    waiting = meta.trials.review(
        root,
        result["child"],
        result["key"],
        plan,
        None,
        trusted_plan=digest(plan),
        trusted_receipt=None,
    )
    _check(waiting["status"] == "WAITING_FOR_INDEPENDENT_MEASUREMENT", "WAIT")
    packet = sealed(plan)
    meta.store.save(meta._path(root, "validation-protocol"), reservation)
    meta.store.save(path, packet)
    return packet


def forecast(root, reservation, registration, index, probabilities, *, trusted_plan, trusted):
    """Fix one pair inside its own window, before the outcome is known."""
    order = read(registration, trusted_plan)
    lock = read(reservation, order["reservation"])
    windows = lock["protocol"]["controls"]
    _check(
        meta.trials.read_v1(meta._path(root, "validation-plan")) == registration
        and type(index) is int
        and 0 <= index < len(windows)
        and digest(probabilities) == trusted
        and set(probabilities) == {"control", "with_meta"}
        and all(isinstance(v, str) and 0 <= Fraction(v) <= 1 for v in probabilities.values()),
        "FORECAST",
    )
    window = windows[index]
    now = time_ns()
    path = meta._path(root, f"validation-{index}")
    frozen = meta.trials.read_v1(path)["frozen_ns"] if path.exists() else now
    _check(
        stamp(frozen) and window["start_ns"] <= frozen < window["end_ns"] and frozen <= now,
        "PREDICTION_TIME",
    )
    packet = dict(plan=trusted_plan, window=digest(window), frozen_ns=frozen, **probabilities)
    meta.store.save(path, packet)
    return packet


def _comparison(window, estimate, observation, protocol, plan_pin):
    """Recompute the paired loss from frozen probabilities. Never infer a cash return."""
    _check(
        set(estimate) == {"plan", "window", "frozen_ns", "control", "with_meta"}
        and estimate["plan"] == plan_pin
        and estimate["window"] == digest(window)
        and stamp(estimate["frozen_ns"])
        and window["start_ns"] <= estimate["frozen_ns"]
        and set(observation)
        == {"forecast", "observed_ns", "known_ns", "value", "source", "training_used"}
        and observation["forecast"] == digest(estimate)
        and observation["training_used"] is False
        and type(observation["value"]) is int
        and observation["value"] in (0, 1)
        and stamp(observation["observed_ns"])
        and stamp(observation["known_ns"])
        and estimate["frozen_ns"] < observation["observed_ns"] < window["end_ns"]
        and observation["observed_ns"] <= observation["known_ns"]
        and pin(observation["source"]),
        "PAIR",
    )

    def loss(arm):
        _check(isinstance(estimate[arm], str), "PROBABILITY")
        value = Fraction(estimate[arm])
        _check(0 <= value <= 1, "PROBABILITY")
        return (value - observation["value"]) ** 2

    delta = loss("control") - loss("with_meta")
    return dict(
        target=window["target"],
        forecast=digest(estimate),
        measurement=digest(observation),
        reduction=str(delta),
        above_minimum=delta > Fraction(protocol["minimum"]),
    )


def evaluate(
    root,
    reservation,
    registration,
    forecasts,
    observations,
    *,
    trusted_plan,
    forecast_pin,
    observation_pin,
    cutoff_ns,
):
    """A fixed panel, no optional stopping. The external reader still owns uncertainty."""
    meta.prior.original._offline()
    plan = read(registration, trusted_plan)
    _check(meta.trials.read_v1(meta._path(root, "validation-plan")) == registration, "REGISTRATION")
    lock = read(reservation, plan["reservation"])
    result, task, version, excluded = _origin(root, lock, plan["receipt"])
    p = lock["protocol"]
    _check(
        digest(forecasts) == forecast_pin
        and digest(observations) == observation_pin
        and len(forecasts) == len(observations) == len(p["controls"])
        and stamp(cutoff_ns)
        and p["controls"][-1]["end_ns"] <= cutoff_ns <= time_ns()
        and len({o["source"] for o in observations}) == len(observations)
        and all(stamp(o["known_ns"]) and o["known_ns"] < cutoff_ns for o in observations),
        "CUTOFF",
    )
    _check(
        all(o["source"] not in excluded for o in observations)
        and all(
            f == meta.trials.read_v1(meta._path(root, f"validation-{i}"))
            for i, f in enumerate(forecasts)
        ),
        "SOURCE",
    )
    rows = [
        _comparison(w, f, o, p, trusted_plan)
        for w, f, o in zip(p["controls"], forecasts, observations, strict=True)
    ]
    packet = _receipt(
        "MEASURED",
        forecast_pin=forecast_pin,
        observation_pin=observation_pin,
        frozen_ns=forecasts[0]["frozen_ns"],
        observed_ns=observations[-1]["observed_ns"],
        plan=trusted_plan,
        version=version,
        parent=digest(task),
        key=result["key"],
        cutoff_ns=cutoff_ns,
        rows=rows,
        uncertainty=p["criteria"]["uncertainty"],
    )
    meta.store.save(meta._path(root, "validation-measurement"), packet)
    return packet


def return_verdict(
    root,
    reservation,
    registration,
    measurement,
    peer,
    *,
    trusted_plan,
    trusted_measurement,
    trusted_peer,
    archive,
    plan,
    plan_pin,
):
    """Pass only a validation verdict to the existing Z08 reader, never control labels."""
    meta.prior.original._offline()
    order = read(registration, trusted_plan)
    lock = read(reservation, order["reservation"])
    result, task, version, excluded = _origin(root, lock, order["receipt"])
    measured = read(measurement, trusted_measurement)
    review = read(peer, trusted_peer)
    _check(
        meta.trials.read_v1(meta._path(root, "validation-plan")) == registration
        and meta.trials.read_v1(meta._path(root, "validation-measurement")) == measurement
        and measured["schema"] == VERSION
        and measured["stage"] == "MEASURED"
        and measured["plan"] == trusted_plan
        and measured["version"] == version
        and measured["parent"] == digest(task)
        and measured["key"] == result["key"]
        and measured["uncertainty"] == lock["protocol"]["criteria"]["uncertainty"]
        and [row["target"] for row in measured["rows"]]
        == [w["target"] for w in lock["protocol"]["controls"]]
        and set(review)
        == {"measurement", "uncertainty", "known_ns", "status", "evidence", "gvef", "authority"}
        and review["authority"] == "NONE"
        and review["measurement"] == trusted_measurement
        and review["uncertainty"] == measured["uncertainty"]
        and pin(review["evidence"])
        and stamp(review["known_ns"])
        and measured["cutoff_ns"] < review["known_ns"] <= time_ns()
        and review["status"] in ("CONFIRMED", "REFUTED", "INCONCLUSIVE")
        and "self_learning" in {r.domain for r in plan.required}
        and plan.change_id == "stunde-null-validation:" + trusted_measurement,
        "REVIEW",
    )
    proof = reproduce(archive, plan, review["gvef"], plan_pin=plan_pin)
    rows = measured["rows"]
    _check(
        all(
            row["above_minimum"]
            is (Fraction(row["reduction"]) > Fraction(lock["protocol"]["minimum"]))
            for row in rows
        ),
        "BOUNDARY",
    )
    status = review["status"]
    if (status == "CONFIRMED" and not all(row["above_minimum"] for row in rows)) or (
        status == "REFUTED" and not all(Fraction(row["reduction"]) < 0 for row in rows)
    ):
        status = "INCONCLUSIVE"
    receipt = dict(
        plan=trusted_plan,
        loaded=order,
        training_used=False,
        frozen=measured["frozen_ns"],
        observed=measured["observed_ns"],
        known=review["known_ns"],
        measurement=trusted_measurement,
        gvef=review["gvef"],
        uncertainty=review["evidence"],
        status=status,
        review=trusted_peer,
        authority="NONE",
        productive_apply_authorized=False,
    )
    outcome = meta.trials.review(
        root,
        result["child"],
        result["key"],
        order,
        receipt,
        trusted_plan=trusted_plan,
        trusted_receipt=digest(receipt),
    )
    answer = _receipt(
        "VALIDATION",
        measurement=trusted_measurement,
        peer=trusted_peer,
        mechanism=proof,
        status=status,
        outcome=outcome,
    )
    path = meta._path(root, "validation-answer")
    meta.store.save(path, answer)
    return meta.trials.read_v1(path)


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("originals", "roles", "reviews", "scope", "tests", "n1")
    _check(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "11a" else None)
        for k, v in start.routes(raw).items()
    }
