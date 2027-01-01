"""Shadow A only. Freeze a question after one observation and test it on a later one."""

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import math
import re

from src.experiments import scheduled_parallel_reviews_v1 as reviews
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.experiments.scheduled_core_learning_v1 import _require, _safe, _utc
from src.experiments.scheduled_learning_continuation_v1 import _sample


_protection_prefix = ContextVar("offline_shadow_protection_prefix", default=None)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _question(kind, result):
    if kind == "market":
        return dict(
            check="NEXT_O4_ERROR",
            baseline=result["parent"],
            candidate=result["child"],
            study=result["study"],
        )
    # The independent condition determines which comparison is possible.
    return dict(
        check={
            "TRUE_POSITIVE": "DETECTION_REPEATED",
            "FALSE_POSITIVE": "FALSE_ALARM_REPEATED",
            "TRUE_NEGATIVE": "CORRECT_RELEASE_REPEATED",
            "FALSE_NEGATIVE": "MISSED_PROTECTION_REPEATED",
        }[result["replay_correctness"]],
        bounds_ns=result["response_bounds_ns"],
        reference=result["reference_source"],
        condition=result["condition"],
        previous=result["replay_correctness"],
        timing=result["timing"],
        blocked=result["blocked_in_replay"],
        score=result["safety_score"],
        snapshot=result["snapshot"],
    )


def _plan(work, sample, kind, result, at):
    _require(
        sample["scope"]["slot"] == 1 and _utc(sample["created_at"]) <= _utc(at) <= _utc(_now()),
        "FOLLOW_PLAN_CLOCK",
    )
    if kind == "safety":
        _require(_utc(result["evaluated_at"]) <= _utc(at), "FOLLOW_REVIEW_CLOCK")
    else:
        _require(
            _utc(read_v1(_safe(work, "core/market-study.json"))["evaluated"]) <= _utc(at),
            "FOLLOW_MODEL_CLOCK",
        )
    receipt = read_v1(_safe(work, f"core/{kind}-effect.json"))
    _require(
        receipt["sample"] == sample
        and receipt["kind"] == kind
        and receipt["evidence"] == digest_v1(result),
        "FOLLOW_RECEIPT",
    )
    return dict(
        schema="scheduled_shadow_question.v1",
        kind=kind,
        sample=sample,
        frozen_at=at,
        receipt=digest_v1(receipt),
        evidence=digest_v1(result),
        question=_question(kind, result),
        authority="NONE",
    )


def _previous(work, sample, kind, start):
    """Select by time and scope only. Outcomes cannot select a more favorable comparison."""
    root = work.parents[2]
    name = f"core/{kind}-question.json"
    candidates = []
    prefix = _protection_prefix.get() if kind == "safety" else None
    if prefix is None:
        paths = (path.parents[1] for path in root.glob(f"scheduled-*-s1/*/research/{name}"))
    else:
        paths = (
            p
            for p, proof in prefix.items()
            if p.parent.parent.name.endswith("-s1") and proof["at_ns"] < start.value
        )
    for prior in paths:
        case = prior.parent.relative_to(prior.parents[2]).as_posix()
        if case.split("/")[0].removesuffix("-s1") == sample["case"].split("/")[0].rsplit("-", 1)[0]:
            continue
        _require(re.fullmatch(r"scheduled-[0-9]+-s1/[0-9a-f]{64}", case), "FOLLOW_CASE")
        saved = read_v1(_safe(prior, name))
        at = _utc(saved["frozen_at"])
        if at >= start or saved["sample"]["scope"] != dict(sample["scope"], slot=1):
            continue
        candidates.append((at, prior, saved))
    if not candidates:
        return None
    candidates.sort(key=lambda t: t[0])
    _require(len(candidates) == 1 or candidates[-2][0] < candidates[-1][0], "FOLLOW_AMBIGUOUS")
    _, prior, saved = candidates[-1]
    old = _sample(prior)
    _require(
        all(
            old[k] != sample[k]
            for k in ("case", "source", "decision", "experiment", "learning_digest")
        )
        and _utc(old["known_at"]) < start
        and _utc(old["decision_at"]) < start,
        "FOLLOW_DUPLICATE",
    )
    if kind == "market":
        _require(_safe(prior, "core/market-study.json").is_file(), "FOLLOW_MODEL_MISSING")
        result = reviews.market(prior, 0)
    else:
        result = reviews.safety(prior)
        _require(result["status"] == "VERIFIED_REPLAY", "FOLLOW_SAFETY_MISSING")
    _require(
        digest_v1(saved) == digest_v1(_plan(prior, old, kind, result, saved["frozen_at"])),
        "FOLLOW_PARENT",
    )
    return saved


def _safety_effect(q, result):
    if result["reference_source"] != q["reference"]:
        return dict(status="DIFFERENT_REFERENCE")
    _require(result["snapshot"] != q["snapshot"], "FOLLOW_REUSED_SNAPSHOT")
    if result["condition"] != q["condition"]:
        return dict(status="DIFFERENT_CONDITION")
    timing = result["timing"]
    return dict(
        status="REPLAY_COMPARED",
        check=q["check"],
        previous_blocked=q["blocked"],
        current_blocked=result["blocked_in_replay"],
        previous=q["previous"],
        current=result["replay_correctness"],
        same_classification=q["previous"] == result["replay_correctness"],
        contract_before=q["score"],
        contract_now=result["safety_score"],
        timing_before=q["timing"],
        timing_now=timing,
        timing_comparable=q["bounds_ns"] is not None
        and q["bounds_ns"] == result["response_bounds_ns"]
        and all(t not in (None, "UNKNOWN") for t in (q["timing"], timing)),
        original_correctness="UNKNOWN",
        can_mutate_safety=False,
    )


def _predict(model, values):
    # Same numeric input for both versions. No alternate forecast is written.
    coef = model["coefficients"]
    mean = coef["intercept"] + sum(coef[k] * v for k, v in values.items())
    _require(math.isfinite(mean), "FOLLOW_MEAN")
    return dict(mean_return=mean, std_return=model["residual_std"])


def _market_effect(work, previous, result):
    from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
        market_ols_next_forecast_v1 as ols,
    )

    base = _safe(work.parents[2], "market-research-v1")
    models = _safe(base, "models")
    q = previous["question"]
    packet = ols.read_market_model_forecast_v1(
        model_store_root=models, store_root=_safe(base, "evidence"), job_key=result["job_key"]
    )
    provider = packet["provider"]
    if provider["model_ref"] != q["candidate"]:
        return dict(status="DIFFERENT_MODEL")
    context = ols.replay_admitted_market_context_v1(packet["frozen"]["context_package"])
    if _utc(context["as_of"]) <= _utc(previous["frozen_at"]):
        return dict(status="CONTEXT_BEFORE_PLAN")
    parent, child = [
        ols.read_market_ols_model_v1(model_store_root=models, model_ref=q[k])
        for k in ("baseline", "candidate")
    ]
    _require(child["request"]["parent_model_ref"] == parent["model_ref"], "FOLLOW_LINEAGE")
    values = ols._extract(context, child["request"]["features"])
    old, new = _predict(parent, values), _predict(child, values)
    measurement = result["measurement"]
    realized = measurement["realized_log_return"]
    _require(
        provider["feature_values"] == values
        and provider["computed_payload"] == new
        and all(measurement[k] == v for k, v in new.items())
        and measurement["error"] == realized - new["mean_return"],
        "FOLLOW_NUMERIC",
    )
    request = parent["request"]
    fresh = (
        ols._elapsed_nanoseconds(
            ols._utc_order_key(context["as_of"]),
            max(ols._utc_order_key(t["label_available_at"]) for t in request["samples"]),
        )
        <= request["policy"]["max_training_evidence_age_seconds"] * 10**9
    )
    return dict(
        status="NUMERIC_EFFECT" if old != new else "SAME_PREDICTION",
        provider=provider["exact_content_digest"],
        context=context["exact_content_digest"],
        coefficients_changed=parent["coefficients"] != child["coefficients"],
        baseline=old,
        candidate=new,
        realized_log_return=realized,
        mean_delta=new["mean_return"] - old["mean_return"],
        std_delta=new["std_return"] - old["std_return"],
        baseline_fresh=fresh,
        absolute_error_reduction=abs(realized - old["mean_return"]) - abs(measurement["error"])
        if fresh
        else None,
        decision_consumption_proven=False,
    )


def review(work, kind, run_created):
    """Called under the scheduled case lock. Shadow 4 can only measure earlier plans."""
    sample = _sample(work)
    slot = sample["scope"]["slot"]
    _require(
        slot in (1, 4)
        and kind in ("market", "safety")
        and type(run_created) is int
        and run_created > 0,
        "FOLLOW_SCOPE",
    )
    start = _utc(datetime.fromtimestamp(run_created, timezone.utc))
    _require(
        re.fullmatch(rf"scheduled-[0-9]+-s{slot}/[0-9a-f]{{64}}", sample["case"]), "FOLLOW_CURRENT"
    )
    _require(
        start <= _utc(sample["decision_at"]) and _utc(sample["created_at"]) <= _utc(_now()),
        "FOLLOW_CLOCK",
    )
    if kind == "safety":
        run = json.loads(read_v1(_safe(work, "core/observation.json"))["binding"]["run"])
        _require(len(run) == 8 and run[-1] == run_created, "PROTECTION_START")
    path = _safe(work, f"core/{kind}-effect.json")
    plan_path = _safe(work, f"core/{kind}-question.json")
    if path.exists():
        saved = read_v1(path)
        _require(
            saved["run_created"] == run_created and saved["sample"] == sample, "FOLLOW_BINDING"
        )
        if kind == "market" and slot == 1:
            _require(_safe(work, "core/market-study.json").is_file(), "FOLLOW_MODEL_MISSING")
    result = reviews.market(work, run_created) if kind == "market" else reviews.safety(work)
    if result["status"] in ("NO_MATCHING_FORECAST", "NO_INDEPENDENT_REVIEW"):
        _require(not path.exists() and not plan_path.exists(), "FOLLOW_SOURCE_LOST")
        return result
    previous = _previous(work, sample, kind, start)
    if path.exists():
        _require(
            saved["prior"] == (digest_v1(previous) if previous else None), "FOLLOW_HISTORY_CHANGED"
        )
    if previous is None:
        effect = dict(status="NO_EARLIER_PLAN")
    elif kind == "safety":
        effect = _safety_effect(previous["question"], result)
    else:
        effect = _market_effect(work, previous, result)
    row = dict(
        schema="scheduled_shadow_effect.v1",
        kind=kind,
        run_created=run_created,
        sample=sample,
        evidence=digest_v1(result),
        prior=digest_v1(previous) if previous else None,
        prior_case=previous["sample"]["case"] if previous else None,
        effect=effect,
        authority="NONE",
        productive_apply_authorized=False,
    )
    publish_v1(path, row)
    _require(read_v1(path) == row, "FOLLOW_READBACK")
    next_plan = None
    if slot == 1:
        at = read_v1(plan_path)["frozen_at"] if plan_path.exists() else _now()
        plan = _plan(work, sample, kind, result, at)
        publish_v1(plan_path, plan)
        _require(read_v1(plan_path) == plan, "FOLLOW_QUESTION")
        next_plan = digest_v1(plan)
    else:
        _require(not plan_path.exists(), "FOLLOW_VALIDATION_PLAN")
    answer = dict(result, follow_up=effect, receipt=digest_v1(row), next_question=next_plan)
    if kind == "safety":
        from src.learning import stunde_null_protection_review_v1 as protection

        if protection.offline(work):
            answer["protection_review"] = protection.advance(work, row)
    return answer


def pending(work, slot):
    """Probe only. An available marker never authorizes intake on its own."""
    for kind in ("safety", "market"):
        if _safe(work, f"core/{kind}-effect.json").exists():
            if kind == "safety":
                from src.learning import stunde_null_protection_review_v1 as protection

                if protection.pending(work):
                    return True
            if slot == 1 and not _safe(work, f"core/{kind}-question.json").exists():
                return True
            continue
        if kind == "safety":
            if _safe(work, "core/safety-review.json").is_file():
                return True
            continue
        base = _safe(work.parents[2], "market-research-v1")
        if not base.is_dir():
            continue
        binding = read_v1(_safe(work, "core/observation.json"))["binding"]
        key = reviews._candidate(base, binding)
        if key is not None:
            from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
                digest_v1 as job_digest,
            )

            return _safe(
                base,
                "evidence/.intelligence-integration-v1/"
                + job_digest(key)
                + "/calibration_ack.json",
            ).is_file()
    return False
