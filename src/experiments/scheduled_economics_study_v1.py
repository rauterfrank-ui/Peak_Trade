"""Fixed offline questions for A. Development and later transfer have disjoint inputs."""

from decimal import Decimal
from math import fsum, isfinite

from src.experiments import scheduled_learning_feedback_v1 as feedback
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
from src.experiments.scheduled_core_learning_v1 import _require, _utc

DEVELOPMENT = {1: 1, 4: 1, 2: 2, 5: 2}


def _shadow(binding, outcome, source, value):
    m = binding["measurement"]
    first = source["observations"][0]
    c = first["clock"]
    decision = _utc(m["decision_at"])
    event = c["mark_event_ts_unix"]
    available = c["decision_input_available_ts_unix"]
    _require(
        source["kind"] == "SHADOW_DECISION_INPUTS"
        and source["outcome"] is None
        and source["selection"] == m["observed_selection"]
        and binding["decision"] == m["decision_ref"] == source["first_decision"]
        and first["ddo_record_ids"].count(binding["decision"]) == 1
        and m["mapping_digest"] == source["mapping"]
        and m["input_digest"] == source["input_digest"]
        and m["decision_digest"] == source["semantic_digest"]
        and m["manifest_digest"] == source["manifest"]
        and decision == _utc(source["decision_at"]) == _utc(c["canonical_decision_time_utc"])
        and m["mark_event_ts_unix"] == event
        and m["mark_receive_ts_unix"] == c["mark_receive_ts_unix"]
        and m["input_available_ts_unix"] == available
        and event
        <= c["mark_receive_ts_unix"]
        <= available
        <= c["decision_cycle_ts_unix"]
        <= decision.timestamp()
        and decision <= _utc(m["measurement_start"]) == _utc(outcome["horizon_start"])
        and _utc(m["measurement_end"]) == _utc(outcome["horizon_end"])
        and outcome["n_bars"] == m["bars"] == 2
        and m["interval"] == "PT1H"
        and m["family"] == "MARK_PRICE"
        and m["basis"] == "O4_BAR_CLOSE_FINALIZED"
        and value in (0, 1, None)
        and isfinite(available - event),
        "STUDY_SHADOW",
    )
    # Age at availability, never a later cycle, fill, account return or O4 price.
    return dict(age_seconds=available - event, correct=value, mark_digest=first["mark_digest"])


def _paper(binding, outcome, source):
    m = binding["measurement"]
    matches = [row for row in source["episodes"] if row["episode"] == m["episode"]]
    _require(len(matches) == 1, "STUDY_EPISODE")
    episode = matches[0]
    opening, closing = episode["fills"]
    _require(
        source["kind"] == "SIMULATED_CLOSED_EPISODES"
        and source["open_successor_excluded"] is True
        and source["selection"] == binding["initial_selection"]
        and binding["source_digest"] == episode["source_digest"] == m["digest"]
        and opening["episode_fill_role"] == "OPEN"
        and closing["episode_fill_role"] == "CLOSE"
        and opening["fill_id"] != closing["fill_id"]
        and binding["decision"] == m["opening_decision"] == opening["decision_id"]
        and m["closing_decision"] == closing["decision_id"]
        and _utc(opening["decision_observed_at_utc"])
        == _utc(m["decision_at"])
        < _utc(m["close_at"])
        == _utc(episode["observed_at"])
        and m["currency"] == episode["currency"] == outcome["currency"]
        and outcome["realized_pnl"] == episode["realized"]
        and outcome["funding_pnl"] == episode["funding_signed"]
        and outcome["fees"] == episode["fees"]
        and outcome["slippage_already_reflected_in_fill_prices"] == episode["slippage_in_fill"]
        and outcome["simulated_net_pnl"] == episode["net"]
        and Decimal(episode["realized"])
        + Decimal(episode["funding_signed"])
        - Decimal(episode["fees"])
        == Decimal(episode["net"]),
        "STUDY_PAPER",
    )
    # These are labels only. The fill price already includes slippage.
    fields = ("episode", "realized", "funding_signed", "fees", "slippage_in_fill", "net", "costs")
    return {name: episode[name] for name in fields}


def observation(data, sample, packet):
    binding = data["binding"]
    identity = packet["identity"]
    _require(
        all(binding[k] == identity[k] for k in ("run", "slot", "session", "surface"))
        and all(binding[k] == packet[k] for k in ("instrument", "native", "initial_selection"))
        and packet["revision"] == sample["scope"]["git_sha"]
        and sample["learning_digest"] == data["learning_digest"]
        and sample["source"] == binding["source_digest"]
        and sample["decision"] == binding["decision"],
        "STUDY_JOIN",
    )
    if DEVELOPMENT[binding["slot"]] == 1:
        label = _shadow(binding, data["outcome"], packet["source"], sample["value"])
    else:
        label = _paper(binding, data["outcome"], packet["source"])
    # Transfer is across rotating contracts. Require the same implementation,
    # decision configuration, units, horizon and target. Keep the actual IDs for audit.
    scope = {k: v for k, v in sample["scope"].items() if k not in ("slot", "instrument", "native")}
    if binding["slot"] in (2, 5):
        scope["target"] = "PAPER_FEES_BPS_ON_TURNOVER"
    return dict(
        case=sample["case"],
        experiment=sample["experiment"],
        source=sample["source"],
        learning_digest=sample["learning_digest"],
        decision=sample["decision"],
        decision_at=sample["decision_at"],
        scope=scope,
        label=label,
    )


def _fee_key(row):
    costs = row["label"]["costs"]
    if costs["status"] == "UNAVAILABLE":
        return None
    basis = costs["basis"]
    _require(
        costs["status"] == "OBSERVED"
        and basis["family"] == "PAPER_CLOSED_EPISODE"
        and basis["currency"] == row["scope"]["currency"]
        and Decimal(costs["turnover_quote"]) > 0
        and Decimal(costs["fees_quote"]) == Decimal(row["label"]["fees"]) >= 0,
        "STUDY_COST",
    )
    # Only the fee component has this denominator and policy. Book slippage,
    # funding and net results remain episode-specific, including their full basis.
    return digest_v1([row["scope"], basis["settlement"], basis["fee_model"], basis["fee_rate"]])


def _fit_age(labels):
    if len({a for a, _ in labels}) < 2:
        return None
    n = len(labels)
    x = fsum(a for a, _ in labels) / n
    y = fsum(v for _, v in labels) / n
    variance = fsum((a - x) ** 2 for a, _ in labels)
    if variance == 0:
        return None
    slope = fsum((a - x) * (v - y) for a, v in labels) / variance
    _require(isfinite(slope), "STUDY_SLOPE")
    return dict(n=n, mean_age=x, baseline=y, slope=slope)


def fit(slot, batches):
    """Only development observations may produce a frozen prediction rule."""
    _require(slot in (1, 2), "STUDY_HOLDOUT_TRAINING")
    groups = {}
    seen = set()
    for batch in batches:
        _require(batch["slot"] == slot, "STUDY_TRAINING_ROLE")
        for row in batch["rows"]:
            _require(row["source"] not in seen, "STUDY_DUPLICATE")
            seen.add(row["source"])
            label = row["label"]
            if slot == 1:
                if label["correct"] is not None:
                    groups.setdefault(digest_v1(row["scope"]), []).append(
                        (label["age_seconds"], label["correct"])
                    )
            elif (key := _fee_key(row)) is not None:
                groups.setdefault(key, []).append(label["costs"])
    if slot == 1:
        return {key: model for key, pairs in groups.items() if (model := _fit_age(pairs))}
    return {
        key: dict(
            n=len(items),
            fee_bps=str(
                sum(Decimal(c["fees_quote"]) for c in items)
                * 10000
                / sum(Decimal(c["turnover_quote"]) for c in items)
            ),
        )
        for key, items in groups.items()
    }


def _age_score(row, models):
    label = row["label"]
    model = models.get(digest_v1(row["scope"]))
    if label["correct"] is None:
        return dict(status="NO_DIRECTION_TARGET")
    if not model:
        return dict(status="NO_FROZEN_AGE_MODEL")
    baseline = model["baseline"]
    p = min(1.0, max(0.0, baseline + model["slope"] * (label["age_seconds"] - model["mean_age"])))
    y = label["correct"]
    return dict(
        status="PAIRED_REPLAY",
        n=model["n"],
        baseline=baseline,
        with_age=p,
        baseline_brier=(baseline - y) ** 2,
        age_brier=(p - y) ** 2,
    )


def development_question(batch, earlier):
    """Only slot 1 can send a measured age question to A's learning researcher."""
    _require(batch["slot"] == 1, "STUDY_RESEARCH_ROLE")
    _require(
        all(x["batch"]["slot"] == 1 and x["frozen_at"] < batch["created"] for x in earlier),
        "STUDY_LATE_PLAN",
    )
    (row,) = batch["rows"]
    measurement = None
    if earlier:
        frozen = earlier[-1]
        pair = _age_score(row, frozen["models"])
        if pair["status"] == "PAIRED_REPLAY":
            measurement = dict(
                **pair,
                source_plan=digest_v1(frozen),
                observed=row["label"]["correct"],
                stage_scores=dict(mark_age_seconds=dict(brier=pair["age_brier"])),
            )
    # A missing target or a different configuration cannot consume a question.
    # Each pending question is tested on its own frozen model exactly once.
    evaluation = []
    if measurement:
        done = {
            e["plan_identity"] for parent in earlier for e in parent["representation"]["evaluation"]
        }
        for parent in earlier:
            plan = parent["representation"]["plan"]
            if (
                not plan
                or plan["plan_identity"] in done
                or parent["batch"]["rows"][0]["scope"] != row["scope"]
            ):
                continue
            feedback.plans.validate_learning_representation_research_adaptation_plan_v1(plan)
            scores = _age_score(row, parent["models"])
            _require(scores["status"] == "PAIRED_REPLAY", "STUDY_PRIOR_MODEL")
            evaluation.append(
                dict(
                    plan_identity=plan["plan_identity"],
                    status="MEASURED",
                    source_meta_evidence_id=plan["source_meta_evidence_id"],
                    source_forward=digest_v1(parent),
                    observed_experiment=row["experiment"],
                    pooled_minus_age=scores["baseline_brier"] - scores["age_brier"],
                    independent_quality_proven=False,
                    authority="NONE",
                )
            )
    sample = dict(
        scope=row["scope"],
        experiment=row["experiment"],
        case=row["case"],
        learning_digest=row["learning_digest"],
        context=dict(mark_age_seconds=row["label"]["age_seconds"]),
    )
    return feedback.representation(
        sample,
        measurement,
        evaluation,
        schema="scheduled_economics_study.v1",
        question="DOES_MARK_AGE_AT_INPUT_AVAILABILITY_REDUCE_O4_DIRECTION_BRIER_LOSS",
        pattern="MEASURED_MARK_AGE_VS_POOLED_BRIER",
    )


def score(slot, row, models):
    """Apply the pre-existing rules ex post. No fitting or picking a winner here."""
    _require(slot in (4, 5), "STUDY_VALIDATION_ROLE")
    if slot == 4:
        return _age_score(row, models)
    label = row["label"]
    key = _fee_key(row)
    if key is None:
        return dict(status="COST_ALLOCATION_UNAVAILABLE")
    if key not in models:
        return dict(status="NO_FROZEN_FEE_MODEL")
    model = models[key]
    costs = label["costs"]
    actual = Decimal(costs["fees_quote"]) * 10000 / Decimal(costs["turnover_quote"])
    return dict(
        status="FEE_REPLAY",
        n=model["n"],
        expected_bps=model["fee_bps"],
        observed_bps=str(actual),
        error_bps=str(actual - Decimal(model["fee_bps"])),
    )
