"""Isolated mechanism, preflight, and post-10d checks. Synthetic labels, no activation."""

from dataclasses import replace
import pytest

from src.learning import stunde_null_evaluation_v1 as e
from tests.evaluation.golden_vectors import test_bounded_required_domain_fanout_v1 as fixtures
from tests.learning import test_stunde_null_candidate_v1 as earlier
from tests.learning import test_stunde_null_meta_a_v1 as roles
from tests.learning import test_stunde_null_meta_d_v1 as prior
from tests.learning.test_stunde_null_meta_d_v1 import offline_cycle as offline_cycle
from tests.ops.test_double_play_criteria_v1 import mandate, NS
from tests.ops.test_scheduled_research_decision_v1 import case as case

dg = e.digest
sealed = e.sealed
AT = e.candidate._ns("2026-09-03T03:04:00Z")


def mechanical(tmp_path, change, sl=False):
    plan, inputs, archive = fixtures._inputs(tmp_path)
    plan = replace(plan, change_id=change)
    if sl:
        required = tuple(r for r in plan.required if r.domain == "self_learning")
        excluded = tuple(
            e.binding.DomainExclusionV1(r.domain, "SL evidence only", plan.affected_consumer_edges)
            for r in plan.required
            if r not in required
        )
        plan = replace(plan, required=required, not_required=excluded)
        inputs = {"self_learning": inputs["self_learning"]}
    key, system = e.fanout.run_required_domain_fanout_v1(
        plan=plan, inputs=inputs, archive=archive, economic_request={}
    )
    assert (
        system["mechanism_status"] == "PASS" and system["economic_quality"]["status"] == "BLOCKED"
    )
    return dict(archive=archive, plan=plan, plan_pin=system["plan_id"]), key, system


def test_reproduction(tmp_path):
    kwargs, key, system = mechanical(tmp_path, "bounded-test")
    report = e.reproduce(receipt_id=key, **kwargs)["body"]
    assert set(report["domains"]) == set(e.binding.CONTRACTS)
    assert sum(len(row["calls"]) for row in report["domains"].values()) == 20
    assert not report["economic_acceptance"] and not report["productive_apply_authorized"]
    with pytest.raises(ValueError, match="PLAN"):
        e.reproduce(receipt_id=key, **dict(kwargs, plan_pin=dg("other")))
    before = kwargs["plan"]
    for changed in (
        replace(before, required=before.required[:-1]),
        replace(before, source_tree_digest=dg("other")),
        replace(before, change_id="substituted"),
    ):
        with pytest.raises(e.binding.EvaluationBindingError):
            e.reproduce(
                kwargs["archive"],
                changed,
                key,
                plan_pin=e.binding.binding_digest_v1("plan.v1", changed.to_dict_v1()),
            )


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_precheck(case, tmp_path, monkeypatch, slot):
    proof, key, system = mechanical(tmp_path / "sl", "isolated-sl", True)
    chain, trial, _ = case
    chain["evaluation"].update(
        receipt_id=key, domain_receipt_id=system["domains"]["self_learning"]["receipt_id"]
    )
    chain["optimization_review"]["gvef"]["system_receipt"] = key
    args, req = earlier.build(case, tmp_path, monkeypatch, slot)
    p = req["preflight"]["body"]
    monkeypatch.setattr(e, "time_ns", lambda: p["frozen_ns"])
    design = e.candidate_design(
        args[2]["binding"]["native"], trial["experiment_id"], p["criteria"], p["development_ns"]
    )
    assert design["sha256"] == req["design_pin"]
    monkeypatch.setattr(e, "time_ns", lambda: p["reviewed_ns"])

    def check(q):
        return e.preflight(
            *args,
            q,
            design=design,
            design_pin=design["sha256"],
            review_pin=req["preflight_pin"],
            **proof,
        )

    result = check(req)["body"]
    assert result["slot"] == slot and result["status"] == "AWAIT_INDEPENDENT_MEASUREMENT"
    assert not result["registration_allowed"] and not result["economic_acceptance"]
    assert not (args[1] / "candidate-shadow").exists()
    with pytest.raises(ValueError, match="PINS"):
        check(dict(req, preflight_pin=dg("other")))
    with pytest.raises(ValueError, match="DESIGN"):
        e.candidate_design("TEST", trial["experiment_id"], p["criteria"], p["development_ns"])


def test_open_and_closed_plans(monkeypatch):
    s = e.start
    base = dg("baseline")
    request = mandate()
    early = s.precommit("REOPEN", baseline=base)
    assert (
        e.monetary_panel(early, trusted=early["sha256"], baseline=base)["body"]["status"]
        == "MISSING_INDEPENDENT_DESIGN"
    )
    now = [request["issued_ns"] + NS]
    for owner in (s, s.criteria.registration, e):
        monkeypatch.setattr(owner, "time_ns", lambda: now[0])
    fixed = s.precommit(
        "REOPEN",
        baseline=base,
        design=sealed(request),
        trusted=dg(request),
        development_ns=now[0] + NS,
    )

    def advance(**opts):
        return e.monetary_panel(fixed, trusted=fixed["sha256"], baseline=base, **opts)["body"]

    with pytest.raises(ValueError, match="DEVELOPMENT"):
        advance()
    now[0] += 2 * NS
    first = advance()
    assert first["status"] == "WAIT_FOR_REGISTERED_BLOCK"
    now[0] = request["windows"][0]["end_ns"]
    late = advance(previous=first["panel"], trusted_previous=first["panel"]["sha256"])
    assert late["status"] == "MISSED_WINDOW" and late["economic_acceptance"] is False


def protocol(slot, lane):
    def window(i, start):
        return dict(
            start_ns=start,
            end_ns=start + 50,
            data=dg(["window", i]),
            groups=[dg(["group", i])],
            target=dg(["target", i]),
        )

    training = [window(0, roles.AFTER)]
    controls = [window(1, AT + 300), window(2, AT + 400)]
    criteria = {k: dg(k) for k in e.FIELDS}
    criteria.update(
        corpus=dg(training), replication=dg(controls), minimum_edge=dg(["BRIER", "1", "0.1"])
    )
    return dict(
        slot=slot,
        lane=lane,
        criteria=criteria,
        metric="BRIER",
        minimum="0.1",
        unit="1",
        development_ns=roles.AFTER,
        development_end_ns=AT + 200,
        authority="NONE",
        training=training,
        controls=controls,
    )


def reserve(p):
    b = roles.bundle()
    return e.reserve(b, roles.RUN, sealed(p), bundle_pin=b["sha256"], trusted=dg(p))


@pytest.mark.parametrize(
    "fault",
    [
        "training",
        "overlap",
        "early",
        "control",
        "costs",
        "slot3",
        "late",
        "threshold",
        "unit",
        "instrument",
    ],
)
def test_split(monkeypatch, fault):
    p = protocol(1, "B")
    monkeypatch.setattr(e, "time_ns", lambda: roles.AFTER if fault == "late" else roles.BEFORE)
    controls = p["controls"]
    match fault:
        case "training":
            controls[0]["groups"] = p["training"][0]["groups"]
        case "overlap":
            controls[1]["start_ns"] = controls[0]["end_ns"] - 1
        case "early":
            controls[0]["start_ns"] = p["development_end_ns"] - 1
        case "control":
            controls[1]["target"] = controls[0]["target"]
        case "costs":
            p["criteria"].pop("costs")
        case "slot3":
            p["slot"] = 3
        case "threshold":
            p["minimum"] = "0"
        case "unit":
            p["unit"] = "USD"
        case "instrument":
            p["native"] = "substitute"
    p["criteria"]["replication"] = dg(controls)
    with pytest.raises(ValueError):
        reserve(p)


def develop(cycle, monkeypatch, slot, lane):
    root = cycle[0]
    m, choose, following, _, _ = prior.setup(cycle, monkeypatch, slot, False)
    m["order"] = [lane, "B" if lane == "C" else "C"]
    decision = choose(m)
    pin = decision["sha256"]
    p, h, kw = following(lane)
    choice = e.meta.dispatch(root, decision, p, h, trusted_decision=pin, **kw)
    f = prior.forecasts(root, choice["body"]["agenda"], m)
    e.meta.freeze(root, decision, f, trusted=dg(f), trusted_decision=pin)
    label = dict(
        target=m["target"],
        freeze=dg(f),
        value=1,
        source=dg("outcome"),
        observed_ns=m["start_ns"],
        known_ns=m["end_ns"],
        role="DEVELOPMENT",
        authority="NONE",
    )
    return e.meta.close(root, decision, label, trusted=dg(label), trusted_decision=pin)


def independent(root, lock, origin, clock, values):
    p = lock["body"]["protocol"]
    clock[0] = AT + 250
    order = e.register(root, lock, trusted=lock["sha256"], receipt_pin=origin["sha256"])
    anchor = order["sha256"]
    f = []
    obs = []
    for i, w in enumerate(p["controls"]):

        def freeze():
            probs = dict(control="0.2", with_meta="0.8")
            return e.forecast(root, lock, order, i, probs, trusted_plan=anchor, trusted=dg(probs))

        with pytest.raises(ValueError, match="PREDICTION_TIME"):
            freeze()
        clock[0] = w["start_ns"] + 1
        f.append(freeze())
        clock[0] += 1
        assert freeze() == f[-1]
        bad = dict(control="0.4", with_meta="0.8")
        with pytest.raises(ValueError, match="IMMUTABLE_CONFLICT"):
            e.forecast(root, lock, order, i, bad, trusted_plan=anchor, trusted=dg(bad))
        obs.append(
            dict(
                forecast=dg(f[-1]),
                source=dg(["source", i]),
                observed_ns=clock[0] + 20,
                known_ns=clock[0] + 25,
                value=values[i],
                training_used=False,
            )
        )
    clock[0] = AT + 500
    assert order == e.register(root, lock, trusted=lock["sha256"], receipt_pin=origin["sha256"])

    def measure(observations):
        return e.evaluate(
            root,
            lock,
            order,
            f,
            observations,
            trusted_plan=anchor,
            forecast_pin=dg(f),
            observation_pin=dg(observations),
            cutoff_ns=clock[0],
        )

    for change in (
        dict(training_used=True),
        dict(known_ns=clock[0]),
        dict(source=obs[1]["source"]),
        dict(observed_ns=f[0]["frozen_ns"]),
        dict(forecast=dg("other")),
    ):
        with pytest.raises(ValueError):
            measure([dict(obs[0], **change), obs[1]])
    with pytest.raises(ValueError):
        measure(obs[:1])
    measured = measure(obs)
    assert measure(obs) == measured
    with pytest.raises(ValueError, match="IMMUTABLE_CONFLICT"):
        measure([dict(obs[0], value=1 - obs[0]["value"]), obs[1]])
    clock[0] += 1
    return order, measured


@pytest.mark.parametrize(
    "slot,lane,values,status,action",
    [
        (1, "B", [1, 1], "CONFIRMED", "SEPARATE_TEST_REVIEW"),
        (2, "C", [0, 0], "REFUTED", "KEEP_BASELINE"),
        (1, "B", [1, 0], "CONFIRMED", "WAIT"),
    ],
)
def test_return(offline_cycle, monkeypatch, slot, lane, values, status, action):
    root = offline_cycle[0]
    clock = [roles.BEFORE]
    monkeypatch.setattr(e, "time_ns", lambda: clock[0])
    lock = reserve(protocol(slot, lane))
    origin = develop(offline_cycle, monkeypatch, slot, lane)
    order, measurement = independent(root, lock, origin, clock, values)
    proof, key, _ = mechanical(root / "proof", "stunde-null-validation:" + measurement["sha256"])
    review = dict(
        measurement=measurement["sha256"],
        uncertainty=measurement["body"]["uncertainty"],
        known_ns=clock[0],
        status=status,
        evidence=dg("independent peer"),
        gvef=key,
        authority="NONE",
    )

    def reply(v):
        return e.return_verdict(
            root,
            lock,
            order,
            measurement,
            sealed(v),
            trusted_plan=order["sha256"],
            trusted_measurement=measurement["sha256"],
            trusted_peer=dg(v),
            **proof,
        )

    with pytest.raises(ValueError, match="REVIEW"):
        reply(dict(review, known_ns=clock[0] - 1))
    with pytest.raises(ValueError, match="REVIEW"):
        reply(dict(review, measurement=dg("other")))
    result = reply(review)
    assert result == reply(review)
    out = result["body"]
    assert out["outcome"]["action"] == action and not out["training_allowed"]
    assert not out["economic_acceptance"] and not out["productive_apply_authorized"]
    opened = e.meta.returns.reopen(root, out["outcome"]["pointer"])
    (task,) = opened["questions"].values()
    assert task["parent"] == origin["body"]["key"] and "value" not in task
    assert task["action"] == "VALIDATION_" + out["status"]


def test_project_requires_separate_proofs():
    x = {k: dg(k) for k in ("originals", "roles", "reviews", "scope", "tests", "n1")}
    x["roles"] = x["scope"]
    report = sealed(dict(schema=e.VERSION, register=e.start.REGISTER, authority="NONE", **x))
    with pytest.raises(ValueError, match="REPORT"):
        e.project(b"", report, report_pin=report["sha256"])
