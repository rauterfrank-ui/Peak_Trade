"""06b. Inspect scheduled Shadow OLS lineage and provider use without training or publication."""

import json
import re
from datetime import datetime, timedelta, timezone

from scripts.ops import scheduled_shadow_forecast_v1 as fc
from src.experiments import scheduled_shadow_feedback_v1 as feedback
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed
from src.experiments.scheduled_core_learning_v1 import _safe, _utc, _z
from src.learning import stunde_null_forecast_v1 as forecast
from src.learning import stunde_null_v1 as start
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
    independent_market_forecast_measurement_v1 as calibration,
    market_ols_next_forecast_v1 as ols,
)
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
    digest_v1 as digest,
)

VERSION = "stunde_null_ols.v1"


def _check(ok, reason):
    if not ok:
        raise ValueError("OLS_" + reason)


def _calibrated(base, job, slot):
    """The ordinary calibration reader takes a write lease. Inspect immutable files only."""
    store = _safe(base, "evidence")
    root = _safe(store, ".intelligence-integration-v1/" + digest(job))
    frozen = fc.recorded.read_frozen_market_forecast_v1(store_root=store, job_key=job)
    inputs = calibration._read(_safe(root, "measurement.json"), calibration.MARKET_INPUT_SCHEMA)
    ack = calibration._read(_safe(root, "calibration_ack.json"), calibration.MARKET_ACK_SCHEMA)
    _, ev, obs, cal, research = calibration._prepare(frozen, inputs["market_observation"])
    record = calibration._readback(store, ack)
    _check(
        job["identity_kind"] == "MARKET_ONLY_V1"
        and ack["authority"] == inputs["authority"] == "NONE"
        and digest(job) == digest(ack["job_key"]) == digest(frozen["job_key"])
        and ack["frozen_digest"] == inputs["frozen_digest"] == frozen["exact_content_digest"]
        and ack["measurement_inputs_digest"] == inputs["exact_content_digest"]
        and ack["market_observation_digest"] == obs["exact_content_digest"]
        and ack["actual_outcome_ref"] == obs["measurement"]["actual_outcome_ref"]
        and digest(record["forecast_evidence"]) == digest(ev)
        and digest(record["research_evidence"]) == digest(research)
        and digest(record["calibration_evidence"]) == digest(cal)
        and digest(ack["calibration_result"]) == digest(cal["calibration_result"])
        and ack["productive_apply_authorized"] is False
        and ack["model_training_performed"] is False,
        "TRIAD",
    )
    role = forecast._role(base, obs["request"], slot)
    _check(len(role["registered"]) == 2, "ROLE")
    return frozen, obs, ack, record


def _sample(base, sample, plan):
    job = sample["job_key"]
    frozen, obs, ack, record = _calibrated(base, job, 1)
    ctx = ols.replay_admitted_market_context_v1(frozen["context_package"])
    ev = frozen["forecast_evidence"]
    cal = record["calibration_evidence"]
    body = dict(
        job_key=job,
        context_digest=ctx["exact_content_digest"],
        context_as_of=ctx["as_of"],
        forecast_time=ev["forecast_created_at_utc"],
        frozen_digest=frozen["exact_content_digest"],
        original_triad_digest=digest(record),
        market_observation_digest=obs["exact_content_digest"],
        actual_outcome_ref=ack["actual_outcome_ref"],
        calibration_evidence_id=cal["calibration_evidence_id"],
        label_available_at=obs["evaluated_at_utc"],
        realized_log_return=obs["measurement"]["log_return"],
        original_forecast_error=ack["calibration_result"]["error"],
        features=ols._extract(ctx, plan["features"]),
    )
    _check(
        digest(dict(body, sample_id=digest(body))) == digest(sample)
        and ols._target_contract(obs["request"]) == plan["target_contract"]
        and _utc(ctx["as_of"])
        <= _utc(body["forecast_time"])
        <= _utc(obs["request"]["horizon_start_time_utc"])
        and _utc(body["label_available_at"]) <= _utc(plan["trained_as_of"]),
        "SAMPLE",
    )
    return ack["exact_content_digest"]


def _model(base, ref):
    models = _safe(base, "models")
    model = ols.read_market_ols_model_v1(model_store_root=models, model_ref=ref)
    req = model["request"]
    target = req["target_contract"]
    receipt = ols._read(
        _safe(models, ".requests/" + model["request_digest"] + "/model_receipt.json"),
        ols.REQUEST_RECEIPT_SCHEMA,
    )
    _check(
        receipt["request_digest"] == model["request_digest"]
        and receipt["model_ref"] == ref
        and receipt["authority"] == model["authority"] == "NONE"
        and model["productive_apply_authorized"] is False
        and model["distribution_calibration_proven"] is False
        and _utc(req["trained_as_of"]) <= _utc(req["available_at"])
        and req["features"]
        == ols._features(
            [
                ols.MarketOlsFeatureV1(
                    "mark", "price_o4", 0, "FinalizedPt1hO4BarFactV1", "close", target["price_unit"]
                )
            ]
        )
        and req["policy"] == ols._policy(ols.MarketOlsPolicyV1(0.25, 4, 2, 0, 2 * 86400)),
        "MODEL",
    )
    return model


def _lineage(base, model):
    req = model["request"]
    samples = req["samples"]
    val = model["validation"]
    split = val["training_rows"]
    _check(
        len(samples) >= 6
        and split == round(len(samples) * (1 - req["policy"]["validation_fraction"]))
        and len(samples) - split == val["validation_rows"] >= 2
        and val["independent_quality_proven"] is False
        and model["residual_std"] == val["heldout_residual_population_std"]
        and len({s["actual_outcome_ref"] for s in samples}) == len(samples)
        and all(
            _utc(a["label_available_at"]) <= _utc(b["context_as_of"])
            for a, b in zip(samples, samples[1:])
        ),
        "POPULATION",
    )
    root = model
    while root["request"]["parent_model_ref"] is not None:
        root = _model(base, root["request"]["parent_model_ref"])
    initial = root["request"]
    _check(len(initial["samples"]) >= 6, "BOOTSTRAP")
    for s in initial["samples"]:
        job = s["job_key"]
        reg = fc.read_v1(_safe(base, "development/" + digest(job) + ".json"))
        _check(
            reg["slot"] == 1
            and reg["job"] == job
            and reg["contract"] == initial["target_contract"]
            and _utc(s["label_available_at"])
            <= _utc(reg["admitted_at"])
            <= _utc(initial["trained_as_of"]),
            "DEVELOPMENT",
        )
    return [
        dict(
            sample=s["sample_id"],
            ack=_sample(base, s, req),
            known=s["label_available_at"],
            part="FIT" if i < split else "INTERNAL_VALIDATION",
        )
        for i, s in enumerate(samples)
    ]


def _selected(base, request, created):
    """Replay the version index at run creation, without the owner's writable leases."""
    contract = ols._target_contract(request)
    found = []
    for path in _safe(base, "versions").glob("*.json"):
        row = fc.read_v1(_safe(base, "versions/" + path.name))
        if row["contract"] != contract or _utc(row["available"]) >= created:
            continue
        model = _model(base, row["model"])
        _check(
            digest(row) == path.stem
            and row["slot"] == 1
            and model["request"]["target_contract"] == contract
            and row["digest"] == model["exact_content_digest"]
            and row["available"] == model["request"]["available_at"],
            "POINTER",
        )
        found.append((_utc(row["available"]), model))
    found.sort(key=lambda t: t[0])
    _check(len(found) < 2 or found[-2][0] < found[-1][0], "AMBIGUOUS")
    return found[-1][1] if found else None


def inspect(base, prior, *, forecast_pin):
    """Read an independently pinned 06a packet. Never use the next outcome for selection."""
    forecast.attribution._offline()
    f = read(prior, forecast_pin)
    scope = f["scope"]
    _check(
        f["schema"] == forecast.VERSION
        and f["authority"] == "NONE"
        and type(scope["slot"]) is int
        and scope["slot"] in (1, 4)
        and re.fullmatch(rf"scheduled-[0-9]+-s{scope['slot']}", scope["session"]),
        "FORECAST",
    )
    created = _utc(datetime.fromtimestamp(json.loads(scope["run"])[-1], timezone.utc))
    root = _safe(base, "sessions/" + scope["session"])
    link = fc.read_v1(_safe(root, "link.json"))
    plan = fc.read_v1(_safe(root, "plan.json"))
    request = f["request"]
    issued = _utc(f["issued"])
    _check(
        digest(link) == f["pin"]["digest"]
        and link["forecast"] == f["frozen"]
        and link["job"] == f["job"]
        and digest(plan["scope"]) == digest(scope)
        and plan["request"] == request
        and plan["exact_content_digest"] == link["plan"] == f["plan"]
        and digest({k: v for k, v in plan.items() if k != "exact_content_digest"}) == f["plan"]
        and plan["model"] == f["model"]
        and plan["baseline"] == f["baseline"]
        and created
        <= issued
        == _utc(plan["forecast_at_utc"])
        < _utc(request["horizon_start_time_utc"]),
        "BINDING",
    )
    original = fc.recorded.read_frozen_market_forecast_v1(
        store_root=_safe(base, "evidence"), job_key=f["job"]
    )
    _check(
        original["exact_content_digest"] == f["frozen"]
        and original["forecast_evidence"]["probabilistic_payload"]["mean_return"] == f["mean"],
        "FROZEN",
    )
    model = _selected(base, request, created)
    samples = _lineage(base, model) if model else []
    latest = max((_utc(s["known"]) for s in samples), default=None)
    baseline = "COLD_START"
    if model:
        policy = model["request"]["policy"]
        stale = issued - latest > timedelta(seconds=policy["max_training_evidence_age_seconds"])
        baseline = "STALE_MODEL" if stale else None
    result = dict(
        schema=VERSION,
        authority="NONE",
        forecast=forecast_pin,
        session=scope["session"],
        slot=scope["slot"],
        created=_z(created),
        issued=f["issued"],
        contract=digest(ols._target_contract(request)),
        latest=_z(latest) if latest is not None else None,
        selected=model["model_ref"] if model else None,
        samples=samples,
        model=f["model"],
        job=f["job"],
        mean=f["mean"],
        decision_consumption_proven=False,
        productive_apply_authorized=False,
        profitability_claim_allowed=False,
    )
    _check(f["baseline"] == baseline and f["mean"] == link["mean"], "CHOICE")
    if baseline:
        _check(f["model"] is None and f["mean"] == plan["prior_hour"], "BASELINE")
        return sealed(dict(result, status=baseline))
    _check(model["model_ref"] == f["model"], "CONSUMER")
    packet = ols.read_market_model_forecast_v1(
        model_store_root=_safe(base, "models"), store_root=_safe(base, "evidence"), job_key=f["job"]
    )
    frozen, provider = packet["frozen"], packet["provider"]
    ctx = ols.replay_admitted_market_context_v1(frozen["context_package"])
    values = ols._extract(ctx, model["request"]["features"])
    predicted = feedback._predict(model, values)
    _check(
        provider["model_ref"] == f["model"]
        and frozen["exact_content_digest"] == f["frozen"]
        and provider["computation"]["requested_attempt_generation"] == f["plan"]
        and ctx["exact_content_digest"] == f["context"]
        and _utc(ctx["as_of"]) == issued
        and provider["feature_values"] == values
        and provider["computed_payload"] == predicted
        and predicted["mean_return"] == f["mean"],
        "NUMBERS",
    )
    return sealed(
        dict(
            result,
            status="OLS_CONSUMED",
            provider=provider["exact_content_digest"],
            weights=model["coefficients"],
            features=values,
            sigma=predicted["std_return"],
            validation=model["validation"],
            parent=model["request"]["parent_model_ref"],
        )
    )


def compare(work, *, question_pin, effect_pin, ack_pin, as_of):
    """Check a recorded Shadow-4 answer to an earlier Shadow-1 NEXT_O4_ERROR question."""
    forecast.attribution._offline()
    effect = fc.read_v1(_safe(work, "core/market-effect.json"))
    sample = effect["sample"]
    start_at = _utc(datetime.fromtimestamp(effect["run_created"], timezone.utc))
    root = work.parents[2]
    base = _safe(root, "market-research-v1")
    _check(
        digest(effect) == effect_pin
        and effect["prior"] == question_pin
        and re.fullmatch(r"scheduled-[0-9]+-s1/[0-9a-f]{64}", effect["prior_case"])
        and effect["kind"] == "market"
        and effect["authority"] == "NONE"
        and effect["productive_apply_authorized"] is False
        and sample["scope"]["slot"] == 4
        and sample["case"] == work.parent.relative_to(root).as_posix()
        and start_at
        <= _utc(sample["decision_at"])
        <= _utc(sample["known_at"])
        <= _utc(sample["created_at"])
        <= _utc(as_of)
        <= _utc(fc._now()),
        "EFFECT",
    )
    old = _safe(root, effect["prior_case"] + "/research")
    previous = fc.read_v1(_safe(old, "core/market-question.json"))
    question = previous["question"]
    study = fc.read_v1(_safe(old, "core/market-study.json"))
    _check(
        digest(previous) == question_pin
        and previous["kind"] == "market"
        and previous["authority"] == study["authority"] == "NONE"
        and question["check"] == "NEXT_O4_ERROR"
        and question["study"] == digest(study)
        and question["baseline"] == study["parent"]
        and question["candidate"] == study["child"]
        and previous["sample"]["case"] == effect["prior_case"]
        and previous["receipt"] == digest(fc.read_v1(_safe(old, "core/market-effect.json")))
        and all(
            previous["sample"][k] != sample[k]
            for k in ("source", "decision", "experiment", "learning_digest")
        )
        and previous["sample"]["scope"] == dict(sample["scope"], slot=1)
        and old.parent.parent.name.rsplit("-", 1)[0] != work.parent.parent.name.rsplit("-", 1)[0]
        and _utc(study["evaluated"]) <= _utc(previous["frozen_at"]) < start_at,
        "QUESTION",
    )
    binding = fc.read_v1(_safe(work, "core/observation.json"))["binding"]
    key = feedback.reviews._candidate(base, binding)
    _check(
        key is not None
        and binding["decision"] == sample["decision"]
        and binding["session"] == work.parent.parent.name
        and binding["source_digest"] == sample["source"]
        and _utc(binding["measurement"]["decision_at"]) == _utc(sample["decision_at"])
        and all(binding[k] == sample["scope"][k] for k in ("instrument", "native"))
        and binding["slot"] == 4,
        "CANDIDATE",
    )
    frozen, obs, ack, _ = _calibrated(base, key, 4)
    provider = ols.read_market_model_forecast_v1(
        model_store_root=_safe(base, "models"), store_root=_safe(base, "evidence"), job_key=key
    )["provider"]
    child = _model(base, question["candidate"])
    parent = _model(base, question["baseline"])
    req = child["request"]
    target = obs["request"]
    clock = _utc(frozen["context_package"]["as_of"])
    latest = max(_utc(s["label_available_at"]) for s in req["samples"])
    _check(
        ack["exact_content_digest"] == ack_pin
        and provider["model_ref"] == child["model_ref"]
        and child["exact_content_digest"] == study["child_digest"]
        and parent["exact_content_digest"] == study["model_digest"]
        and len(req["samples"]) == len(parent["request"]["samples"]) + 1
        and _utc(previous["frozen_at"])
        < clock
        == _utc(frozen["forecast_evidence"]["forecast_created_at_utc"])
        and clock - latest <= timedelta(seconds=req["policy"]["max_training_evidence_age_seconds"])
        and req["parent_model_ref"] == question["baseline"]
        and req["samples"][-1]["job_key"] == study["job_key"]
        and req["target_contract"] == ols._target_contract(target)
        and _utc(req["available_at"]) <= _utc(previous["frozen_at"])
        and _utc(obs["evaluated_at_utc"]) <= _utc(sample["known_at"])
        and _utc(target["horizon_start_time_utc"]) == _utc(sample["decision_at"]).ceil("h"),
        "CONTROL",
    )
    sources = [_sample(base, s, req) for s in req["samples"]]
    _check(sources[-1] == study["calibration"], "STUDY_SOURCE")
    result = dict(
        status="PARALLEL_MEASUREMENT",
        forecast=frozen["exact_content_digest"],
        calibration=ack_pin,
        job_key=key,
        model=child["model_ref"],
        measurement=dict(
            **provider["computed_payload"],
            realized_log_return=obs["measurement"]["log_return"],
            error=ack["calibration_result"]["error"],
        ),
        decision_consumption_proven=False,
        trained=False,
    )
    check = feedback._market_effect(work, previous, result)
    _check(
        digest(result) == effect["evidence"]
        and digest(check) == digest(effect["effect"])
        and check["status"] in ("NUMERIC_EFFECT", "SAME_PREDICTION"),
        "COMPARISON",
    )
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            question=question_pin,
            effect=effect_pin,
            ack=ack_pin,
            parent=question["baseline"],
            child=question["candidate"],
            comparison=check,
            sources=sources,
            trained=False,
            productive_apply_authorized=False,
            profitability_claim_allowed=False,
        )
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("originals", "versions", "comparison", "tests", "n1")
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
        k: dict(v, check=report_pin if v["first_case"] == "06b" else None)
        for k, v in start.routes(raw).items()
    }
