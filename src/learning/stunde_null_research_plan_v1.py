"""08a. One prospective offline question per five-role case, no trial registration."""

from src.experiments import canonical_automated_offline_research_loop_v1 as loop
from src.experiments import canonical_experiment_identity_v1 as sl01
from src.experiments import canonical_experiment_memory_v1 as sl02
from src.experiments import canonical_failure_memory_v1 as sl03
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed, stamp
from src.learning import stunde_null_slot3_gaps_v1 as previous
from src.learning import stunde_null_v1 as start
from src.learning.stunde_null_attribution_v1 import _offline

VERSION = "stunde_null_research_plan.v1"
FIELDS = {
    "STRATEGY": ("strategy_params",),
    "DOUBLE_PLAY": ("double_play_logic_digest",),
    "SCOPE_TIMING": ("state_switch_logic_digest",),
    "FEATURES": ("feature_pipeline_digest",),
    "COST_EXECUTION": ("fee_model_digest", "slippage_model_digest", "funding_model_digest"),
}
LIMITS = dict(previous.LIMITS, sl12_requested=False, independent_test_allowed=False)


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_RESEARCH_" + reason)


def _at(value):
    _check(isinstance(value, str) and value.endswith("Z"), "UTC")
    return previous._ns(value)


def _identity(args):
    record = sl01.build_canonical_experiment_identity_v1(
        sl01.CanonicalExperimentIdentityRequestV1(**args)
    )
    sl01.validate_canonical_experiment_identity_v1(record)
    return loop.canonical_record_payload_v1(record)


def compare_failure(failure, *, identity, region, regime, policy_digest, hypothesis):
    """Compare using the archived label, without creating or changing an SL03 record."""
    sl03.validate_canonical_failure_memory_record_v1(failure)
    sl01.validate_canonical_experiment_identity_v1(identity)

    def fingerprint(label):
        return sl03.derive_hypothesis_fingerprint_v1(
            identity_digest=identity["identity_digest"],
            hypothesis_id=label,
            parameter_region=region,
            regime=regime,
            robustness_policy_digest=policy_digest,
            parent_lineage_ref=loop._parent_lineage_ref(identity),
        )

    previous_label = failure["hypothesis_id"]
    same = fingerprint(previous_label) == failure["hypothesis_fingerprint"]
    return dict(
        same_question=same,
        renamed=same and previous_label != hypothesis,
        canonical=fingerprint(hypothesis),
        failure=failure["failure_record_id"],
        authority="NONE",
    )


def _history(source, cutoff, candidate, label, reference):
    """Treat an SL02 hit and a validated SL03 rejection as different facts."""
    experiments = {}
    failures = {}
    for entry in source["experiments"]:
        sl02.validate_canonical_experiment_memory_record_v1(entry)
        eid = entry["experiment_id"]
        _check(eid not in experiments and _at(entry["created_at"]) <= cutoff, "MEMORY")
        experiments[eid] = entry
    _check(experiments.get(reference["experiment_id"]) == reference, "REFERENCE")
    for failure in source["failures"]:
        fid = failure["failure_record_id"]
        parent = experiments.get(failure["experiment_id"])
        _check(
            parent is not None and fid not in failures and _at(failure["created_at"]) <= cutoff,
            "FAILURE",
        )
        sl03.validate_failure_parent_v1(parent, failure)
        # A detached SL03 label must not substitute for the original SL07 observation.
        if failure["failure_class"] == "REJECTED_REALITY_GAP":
            _check(
                parent == reference
                and source["quote"]["overall_disposition"] == failure["failure_class"]
                and source["quote"]["evidence_refs"] == failure["evidence_refs"]
                and source["quote"]["created_at"] == failure["created_at"],
                "GAP_SOURCE",
            )
        failures[fid] = failure
    key = sl02.derive_experiment_id_v1(candidate["identity_digest"])
    known = experiments.get(key)
    matches = [f for f in failures.values() if f["experiment_id"] == key]
    # The canonical ID already binds parameters, costs, data and seed. Never
    # rewrite the original fingerprint or merge two different experiments.
    return dict(
        experiment=key,
        previous_label=known["hypothesis_id"] if known else None,
        different_label=bool(known and known["hypothesis_id"] != label),
        disposition=known["disposition"] if known else None,
        failures={f["failure_record_id"]: f["failure_class"] for f in matches},
        reasons={f["failure_record_id"]: f["failed_gate"] for f in matches},
        prior_ids=sorted(experiments),
        failure_ids=sorted(failures),
    )


def _question(order, history, case):
    _check(
        set(order)
        == {
            "field",
            "goal",
            "case",
            "reference",
            "variant",
            "excluded",
            "budget",
            "hypothesis",
            "family",
            "regime",
            "horizon",
            "dataset",
            "known",
            "history",
            "retest",
            "policy",
            "threshold",
            "stop",
            "native",
            "metric",
            "unit",
        },
        "ORDER",
    )
    _check(
        order["case"] == case["pin"]
        and order["native"] == case["native"]
        and order["dataset"] == case["dataset"],
        "SCOPE",
    )
    _check(
        type(order["budget"]) is int
        and order["budget"] == 1
        and order["stop"] == "AFTER_ONE_OR_BLOCK"
        and order["field"] in FIELDS,
        "BOUND",
    )
    _check(
        all(
            isinstance(order[k], str) and order[k].strip()
            for k in ("goal", "hypothesis", "family", "regime", "metric", "unit")
        ),
        "QUESTION",
    )
    _check(pin(order["threshold"]), "THRESHOLD")
    _check((order["metric"], order["unit"]) == ("sharpe", "ratio"), "SCORE_CONTRACT")
    ref = _identity(order["reference"])
    _check(ref == case["quote"]["experiment_identity"], "REFERENCE")
    variant = order["variant"]
    _check(set(variant) == set(order["reference"]), "FIELDS")
    changed = [
        key for key, value in variant.items() if digest(value) != digest(order["reference"][key])
    ]
    _check(len(changed) == 1 and changed[0] in FIELDS[order["field"]], "AXIS")
    if changed[0] == "strategy_params":
        before = order["reference"]["strategy_params"]
        after = variant["strategy_params"]
        _check(
            set(before) == set(after)
            and sum(digest(after[k]) != digest(v) for k, v in before.items()) == 1,
            "PARAMETER",
        )
    candidate = _identity(variant)
    _check(candidate["identity_digest"] != ref["identity_digest"], "NO_CHANGE")
    exclusions = order["excluded"]
    _check(
        isinstance(exclusions, list)
        and all(pin(v) for v in exclusions)
        and len(set(exclusions)) == len(exclusions)
        and ref["identity_digest"] in exclusions
        and candidate["identity_digest"] not in exclusions,
        "EXCLUDED",
    )
    horizon = order["horizon"]
    _check(
        set(horizon) == {"start", "end"}
        and _at(horizon["start"]) < _at(horizon["end"]) <= _at(order["known"]) <= case["freeze"],
        "WINDOW",
    )
    _check(
        history["as_of"] == order["history"]
        and case["cutoff"] <= _at(order["history"]) <= case["freeze"],
        "HISTORY_TIME",
    )
    _check(
        set(history) == {"as_of", "experiments", "failures", "quote"}
        and history["quote"] == case["quote"],
        "ORIGIN",
    )
    parents = [
        v for v in history["experiments"] if v["experiment_id"] == case["quote"]["experiment_id"]
    ]
    _check(len(parents) == 1, "PARENT")
    previous.sl.validate_gap_parent_v1(parents[0], case["quote"])
    _check(_at(order["known"]) <= _at(parents[0]["created_at"]), "DATA_TIME")
    _check(order["family"] == parents[0]["strategy_family"], "FAMILY")
    _check(order["metric"] in parents[0]["metrics"], "REFERENCE_METRIC")
    facts = _history(history, _at(history["as_of"]), candidate, order["hypothesis"], parents[0])
    policy = loop.selected_policy(order["policy"])
    fp = sl03.derive_hypothesis_fingerprint_v1(
        identity_digest=candidate["identity_digest"],
        hypothesis_id=order["hypothesis"],
        parameter_region=variant["strategy_params"],
        regime=order["regime"],
        robustness_policy_digest=loop.derive_robustness_policy_digest_v1(policy),
        parent_lineage_ref=variant.get("parent_lineage_ref"),
    )
    facts["comparisons"] = [
        compare_failure(
            f,
            identity=candidate,
            region=variant["strategy_params"],
            regime=order["regime"],
            policy_digest=loop.derive_robustness_policy_digest_v1(policy),
            hypothesis=order["hypothesis"],
        )
        for f in history["failures"]
        if f["failure_record_id"] in facts["failures"]
    ]
    facts["alias"] = any(v["renamed"] for v in facts["comparisons"])
    known = facts["previous_label"] is not None
    reason = order["retest"]
    if reason is not None:
        _check(known and loop._retest_reason(reason) == reason, "RETEST")
    status = "READY"
    if known and not reason:
        status = (
            "REQUIRE_EXPLICIT_RETEST_REASON"
            if any(v["same_question"] for v in facts["comparisons"])
            or facts["disposition"].startswith("REJECTED_")
            else "ALREADY_MEASURED"
        )
    return dict(
        axis=changed[0],
        status=status,
        history=facts,
        identity=candidate["identity_digest"],
        fingerprint=fp,
        reference=ref["identity_digest"],
    )


def freeze(report, order, history, *, report_pin, order_pin, history_pin, store, run):
    """Freeze known inputs before any observation of the proposed trial is supplied."""
    _offline()
    data = previous._verified(report, report_pin, store)
    roles = {}
    for slot in (3, 1, 4, 2, 5):
        role, shared = previous.public.read_role(
            data["roles"], bundle_pin=data["roles"]["sha256"], run=run, slot=slot, mode="LEARNING"
        )
        roles[str(slot)] = role
    _check(len({v["session"] for v in roles.values()}) == 5, "ROLES")
    now = start.time_ns()
    _check(stamp(now) and now > data["cutoff_ns"], "CLOCK")
    case = dict(
        pin=report_pin,
        cutoff=data["cutoff_ns"],
        freeze=now,
        native=shared["question"]["scope"]["native"],
        dataset=data["quote"]["experiment_identity"]["dataset_digest"],
        quote=data["quote"],
        roles=roles,
        run=run.identity(),
    )
    check = _question(read(order, order_pin), read(history, history_pin), case)
    return sealed(
        dict(schema=VERSION, **LIMITS, case=case, order=order_pin, history=history_pin, check=check)
    )


def _open(plan, anchor):
    _offline()
    p = read(plan, anchor)
    _check(
        p["schema"] == VERSION
        and all(p[k] is v for k, v in LIMITS.items() if isinstance(v, bool))
        and p["authority"] == "NONE",
        "PLAN",
    )
    return p


def read_role(plan, *, plan_pin, slot, run):
    p = _open(plan, plan_pin)
    c = p["case"]
    _check(type(slot) is int and str(slot) in c["roles"], "SLOT")
    role = c["roles"][str(slot)]
    _check(
        role["session"] == run.session(slot)
        and role["slot"] == slot
        and run.identity() == c["run"]
        and run.sha == c["quote"]["experiment_identity"]["git_sha"],
        "SESSION",
    )
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            role=role,
            plan=plan_pin,
            case=c["pin"],
            native=c["native"],
            question=p["order"],
            status=p["check"]["status"],
        )
    )


def evaluate(plan, order, history, measurement=None, *, plan_pin, measurement_pin=None):
    """One deterministic SL10 projection. No provider, store append or automatic retry."""
    p = _open(plan, plan_pin)
    c = p["case"]
    q = read(order, p["order"])
    before = read(history, p["history"])
    check = _question(q, before, c)
    _check(check == p["check"], "REPLAY")
    result = dict(
        schema=VERSION,
        **LIMITS,
        plan=plan_pin,
        case=c["pin"],
        question=p["order"],
        check=check,
        measurement=measurement_pin,
    )
    if measurement is None:
        _check(measurement_pin is None, "MEASUREMENT")
        status = check["status"] if check["status"] != "READY" else "MISSING_OBSERVATIONS"
        return sealed(dict(**result, status=status, trials=0))
    _check(check["status"] == "READY", "REPEAT")
    m = read(measurement, measurement_pin)
    _check(
        set(m)
        == {
            "plan",
            "reference",
            "identity",
            "dataset",
            "native",
            "created",
            "observations",
            "reference_score",
            "candidate_score",
            "metric",
            "unit",
            "observed",
        }
        and m["plan"] == plan_pin
        and m["identity"] == check["identity"]
        and m["reference"] == check["reference"]
        and all(m[k] == q[k] for k in ("native", "dataset", "metric", "unit"))
        and c["freeze"] < _at(m["observed"]) <= _at(m["created"]) <= start.time_ns(),
        "MEASUREMENT",
    )
    obs = loop.OfflineExperimentObservationsV1(**m["observations"])
    _check(
        obs.robustness_policy == q["policy"] and obs.metrics[q["metric"]] == m["candidate_score"],
        "SCORE",
    )
    reference = next(
        v for v in before["experiments"] if v["experiment_id"] == c["quote"]["experiment_id"]
    )
    _check(reference["metrics"][q["metric"]] == m["reference_score"], "REFERENCE_SCORE")
    variant = q["variant"]
    common = dict(time_horizon=q["horizon"], market_universe=(q["native"],))
    selected = loop.ResearchHypothesisCandidateV1(
        hypothesis_id=q["hypothesis"],
        identity_request=sl01.CanonicalExperimentIdentityRequestV1(**variant),
        parameter_region=variant["strategy_params"],
        regime=q["regime"],
        candidate_ref=check["identity"],
        strategy_family=q["family"],
        **common,
    )
    champion = loop.ComparisonCandidateV1(
        experiment_identity=reference["experiment_identity"],
        metric_definitions=loop.METRIC_DEFINITION_VERSION,
        robustness_suite_version=loop.ROBUSTNESS_SUITE_VERSION,
        **common,
    )
    req = loop.CanonicalAutomatedOfflineResearchLoopRequestV1(
        hypotheses=(selected,),
        selected_hypothesis_id=q["hypothesis"],
        created_at=m["created"],
        experiment_observations=obs,
        champion=champion,
        champion_score=m["reference_score"],
        challenger_score=m["candidate_score"],
        gap_dimensions=(),
        observed_surface="UNOBSERVED",
        allow_unmeasured_reality_gap=True,
        threshold_policy_digest=q["threshold"],
        retest_reason=q["retest"],
        existing_failure_records=tuple(before["failures"]),
    )
    trial = loop.run_canonical_automated_offline_research_loop_v1(req)
    _check(
        trial["selected_experiment_id"] == check["history"]["experiment"]
        and trial["experiment_record"]["hypothesis_fingerprint"] == check["fingerprint"]
        and trial["reality_gap_record"] is None
        and trial["automated_runtime_authority"] is False,
        "TRIAL",
    )
    return sealed(
        dict(
            **result,
            status=trial["overall_status"],
            trials=1,
            record=loop.canonical_record_payload_v1(trial),
        )
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("plan", "memory", "roles", "tests", "n1")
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
        k: dict(v, check=report_pin if v["first_case"] == "08a" else None)
        for k, v in start.routes(raw).items()
    }
