"""Prospective research Shadow, isolated from the four slot processes.

A strategy replay requires every original minute recorded under the frozen
question. Never convert a second slot's PnL or a later downloaded day into
evidence for the candidate. No transport, funding booking or live settings.
"""

from dataclasses import replace
import json
import math
from pathlib import Path
import tempfile

import pandas as pd

from src.experiments import scheduled_contract_v1 as products
from src.experiments import scheduled_core_learning_v1 as core
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1

_require, _utc, _safe = core._require, core._utc, core._safe
MINUTE = pd.Timedelta(minutes=1)


def _clock():
    return core._z(pd.Timestamp.now(tz="UTC"))


def _plan(chain, trial, binding, stamp, *, registered, first_close, tolerance, underlying):
    from src.experiments.scheduled_research_decision_v1 import AWAITING, trial_decision

    if "_UM_XPERP-" in binding["native"]:
        product = products.slot(binding["native"])
        _require(
            product.instrument_id == binding["instrument"] and underlying == product.index_id,
            "SHADOW_PRODUCT",
        )
    question = trial["shadow_question"]
    first = _utc(first_close)
    observed = trial["holdout"]
    count = observed["observations"]
    gvef = chain["optimization_review"]["gvef"]
    _require(
        trial_decision(chain, trial, binding["instrument"])["status"] == AWAITING,
        "SHADOW_NOT_QUALIFIED",
    )
    _require(
        type(tolerance) in (float, int)
        and math.isfinite(tolerance)
        and tolerance >= 0
        and first.floor("min") == first
        and _utc(observed["end"]) < _utc(stamp) <= _utc(registered) < first - MINUTE
        and _utc(observed["end"]) - _utc(observed["start"]) == (count - 1) * MINUTE
        and isinstance(underlying, str)
        and underlying
        and (
            binding["native"].startswith(underlying + "-")
            or binding["native"].startswith(underlying + "_")
        ),
        "SHADOW_WINDOW",
    )
    return dict(
        schema="scheduled_prospective_candidate.v1",
        chain=digest_v1(chain),
        question=question,
        learning=chain["learning_digest"],
        gvef=gvef["system_receipt"],
        native=binding["native"],
        registered=registered,
        first_close=first_close,
        underlying=underlying,
        count=count,
        expected=observed["total_return"],
        tolerance=tolerance,
        authority="NONE",
    )


def register(work, *, experiment_id, first_close, tolerance):
    """No implicit tolerance. A changed plan cannot replace an earlier one."""
    from src.experiments.learning_research_chain_readback_v1 import read_learning_research_chain_v1
    from src.experiments.scheduled_learning_continuation_v1 import _sample

    sample = _sample(work)
    binding = read_v1(_safe(work.parent, "admitted.json"))["binding"]
    chain = read_v1(_safe(work, "chain.json"))
    _require(chain["learning_digest"] == sample["learning_digest"], "SHADOW_PARENT")
    (trial,) = (t for t in chain["research_panel"]["trials"] if t["experiment_id"] == experiment_id)
    _require(not trial["shadow_question"]["unresolved_before_shadow"], "SHADOW_NOT_QUALIFIED")
    # A rehashed summary cannot replace the original packets and GVEF receipts.
    _require(
        digest_v1(chain)
        == digest_v1(read_learning_research_chain_v1(work, sample["learning_digest"])),
        "SHADOW_CHAIN",
    )
    venue = read_v1(_safe(work, "market/source.json"))["venue"]
    _require(venue["instId"] == binding["native"], "SHADOW_INSTRUMENT")
    path = _safe(work, "candidate-shadow/plan.json")
    stamp = read_v1(_safe(work, "completion-clock.json"))["end"]
    plan = _plan(
        chain,
        trial,
        binding,
        stamp,
        registered=read_v1(path)["registered"] if path.exists() else _clock(),
        first_close=first_close,
        tolerance=tolerance,
        underlying=venue["uly"],
    )
    publish_v1(path, plan)
    return read_v1(path)


def _minute(plan, close, row):
    from scripts.ops import scheduled_research_market_data_v1 as public

    _require(
        row["plan"] == digest_v1(plan)
        and _utc(row["close"]) == close
        and close
        <= _utc(row["requested"])
        <= _utc(row["received"])
        <= _utc(row["recorded"])
        < close + MINUTE
        and set(row["responses"]) == set(public.SERIES),
        "SHADOW_MINUTE",
    )
    ms = (close - MINUTE).value // 1000000
    selected = {}
    dated = "_UM_XPERP-" in plan["native"]
    if dated:
        _require(plan["underlying"] == products.slot(plan["native"]).index_id, "SHADOW_PRODUCT")
    for role, reply in row["responses"].items():
        inst = plan["underlying"] if role == "index" else plan["native"]
        raw = json.loads(reply["body"])
        _require(
            reply["endpoint"] == public.SERIES[role][0]
            and reply["instId"] == inst
            and raw["code"] == "0"
            and raw["data"],
            "SHADOW_REQUEST",
        )
        if role == "funding":
            items = raw["data"]
            _require(
                all(
                    x["instId"] == inst and (not dated or x.get("instType") == "FUTURES")
                    for x in items
                )
                and len({int(x["fundingTime"]) for x in items}) == len(items),
                "SHADOW_FUNDING",
            )
            prior = [x for x in items if int(x["fundingTime"]) <= ms]
            _require(prior, "SHADOW_FUNDING_MISSING")
            selected[role] = max(prior, key=lambda x: int(x["fundingTime"]))
        else:
            matches = [x for x in raw["data"] if int(x[0]) == ms]
            _require(
                reply["bar"] == "1m"
                and len(matches) == 1
                and public.okx._candle_is_final(matches[0]),
                "SHADOW_FINAL_BAR",
            )
            selected[role] = matches[0]
    return selected


def _funding(points, close, selected):
    point = selected["funding"]
    at = int(point["fundingTime"])
    if not points:
        _require(at == (close - MINUTE).value // 1000000, "SHADOW_FUNDING_ANCHOR")
    _require(points.setdefault(at, point) == point, "SHADOW_REVISED_POINT")


def minute_prefix(base, plan, now):
    """Cold read in plan order. A hole can never be hidden by a later close."""
    directory = _safe(base, "observations")
    paths = set(directory.iterdir()) if directory.exists() else set()
    pins, funding = [], {}
    first = _utc(plan["first_close"])
    for offset in range(plan["count"]):
        close = first + offset * MINUTE
        path = _safe(base, f"observations/{close.value}.json")
        if path not in paths:
            break
        paths.remove(path)
        row = read_v1(path)
        _require(_utc(row["recorded"]) <= now, "SHADOW_FUTURE")
        _funding(funding, close, _minute(plan, close, row))
        pins.append(digest_v1(row))
    _require(not paths, "SHADOW_PREFIX")
    return pins, funding


def _expiry(base, plan, pins, now):
    close = _utc(plan["first_close"]) + len(pins) * MINUTE
    expired = len(pins) < plan["count"] and now >= close + MINUTE
    row = dict(status="EXPIRED", plan=digest_v1(plan), missing=core._z(close))
    path = _safe(base, "expired.json")
    if path.exists():
        _require(expired and read_v1(path) == row, "SHADOW_EXPIRY")
    if expired:
        _require(
            not any(_safe(base, name).exists() for name in ("ready.json", "measurement.json")),
            "SHADOW_PARTIAL_RESULT",
        )
        return row
    return None


def record_minute(work, *, close, requested, received, responses, expected_plan=None):
    """Append already received public responses during the original minute only."""
    base = _safe(work, "candidate-shadow")
    plan = read_v1(_safe(base, "plan.json"))
    _require(expected_plan is None or digest_v1(plan) == expected_plan, "SHADOW_MINUTE_BINDING")
    t = _utc(close)
    _require(
        t == t.floor("min")
        and _utc(plan["first_close"]) <= t < _utc(plan["first_close"]) + plan["count"] * MINUTE,
        "SHADOW_UNPLANNED_MINUTE",
    )
    path = _safe(base, f"observations/{t.value}.json")
    row = dict(
        plan=digest_v1(plan),
        close=close,
        requested=requested,
        received=received,
        recorded=read_v1(path)["recorded"] if path.exists() else _clock(),
        responses=responses,
    )
    selected = _minute(plan, t, row)
    _require(not _safe(base, "expired.json").exists(), "SHADOW_EXPIRED")
    pins, funding = minute_prefix(base, plan, _utc(_clock()))
    if not path.exists():
        _require(t == _utc(plan["first_close"]) + len(pins) * MINUTE, "SHADOW_PREFIX")
        _funding(funding, t, selected)
    publish_v1(path, row)
    return digest_v1(row)


def _frame(base, plan):
    from scripts.ops import run_scheduled_offline_research_v1 as owner
    from scripts.ops import scheduled_research_market_data_v1 as public

    _require(not _safe(base, "expired.json").exists(), "SHADOW_EXPIRED")
    grid = pd.date_range(_utc(plan["first_close"]), periods=plan["count"], freq="min")
    sources = {role: {} for role in public.SERIES}
    digests = []
    for close in grid:
        row = read_v1(_safe(base, f"observations/{close.value}.json"))
        selected = _minute(plan, close, row)
        digests.append(digest_v1(row))
        for role, point in selected.items():
            stamp = int(point["fundingTime"] if role == "funding" else point[0])
            _require(sources[role].setdefault(stamp, point) == point, "SHADOW_REVISED_POINT")
    if _safe(base, "delivery.json").exists():
        _require(
            read_v1(_safe(base, "tape.json"))
            == dict(plan=digest_v1(plan), tape=digest_v1(digests)),
            "SHADOW_TAPE",
        )
    # Same normalizer and first funding anchor as the scheduled research path.
    _require((grid[0] - MINUTE).value // 1000000 in sources["funding"], "SHADOW_FUNDING_ANCHOR")
    with tempfile.TemporaryDirectory() as tmp:
        for role, points in sources.items():
            (Path(tmp) / (role + "_p0000.json")).write_text(
                json.dumps(dict(code="0", data=list(points.values())))
            )
        bars, checks = owner.normalize_economic_research_bars(
            raw_dir=Path(tmp),
            start_utc=public.utc_text(grid[0] - MINUTE),
            end_utc=public.utc_text(grid[-1] - MINUTE),
        )
    bars.index = bars.index + MINUTE
    _require(checks.passed and bars.index.equals(grid), "SHADOW_GRID")
    bars["decision_time"] = bars.index
    bars["bar_interval"] = "1min"
    return (
        owner.materialize_volatility_estimate_on_bars_v1(bars).bars,
        digest_v1(digests),
        row["recorded"],
    )


def _replay(plan, bars, measurement):
    from src.experiments import canonical_native_research_measurements_v1 as owner

    q = plan["question"]
    cfg = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "config/research/github_scheduled_offline_research_v1.json"
        ).read_bytes()
    )["engine"]
    cfg["economic_evaluation_v1"]["strategy_params"] = q["parameters"]
    (holdout,) = (run for run in measurement["runs"] if run["split"] == "holdout")
    _require(
        measurement["experiment_id"] == q["experiment_id"]
        and measurement["parameters"] == q["parameters"]
        and measurement["instrument_id"] == q["instrument"]
        and measurement["source_hashes"]["config_sha256"] == digest_v1(cfg)
        and plan["expected"] == holdout["statistics"]["total_return"]["value"]
        and len(bars) == holdout["return_observations"],
        "SHADOW_VARIANT",
    )
    profile = (
        owner.load_profile_binding_from_cfg(cfg)
        if owner.dataset_admissibility_binding_requested(cfg)
        else None
    )
    wiring = owner.run_mv2_research_backtest_wiring_v1(
        bars,
        strategy_id="ma_crossover",
        cfg=cfg,
        instrument_id=q["instrument"],
        profile_binding=profile,
        step29l_instrument_admission_mode=measurement["instrument_admission_mode"],
    )
    equity = wiring.backtest_result.equity_curve
    _require(
        wiring.effective_cost_config.config_digest == holdout["cost_binding"]["config_digest"]
        and wiring.strategy_signal_provenance.to_dict()["effective_strategy_params"]
        == q["parameters"]
        and equity.index.equals(bars.index.insert(0, bars.index[0]))
        and equity.iloc[0] == holdout["equity"][0]["value"] == cfg["backtest"]["initial_cash"]
        and all(math.isfinite(x) and x > 0 for x in equity),
        "SHADOW_ENGINE",
    )
    return dict(
        observed=float((equity.iloc[-1] - equity.iloc[0]) / equity.iloc[0]),
        equity=digest_v1(list(map(float, equity))),
        signals=wiring.backtest_engine_signal_digest,
    )


def _memory(base, plan, loop, observed, *, verify):
    from src.experiments import canonical_reality_gap_store_v1 as sl
    from src.experiments.canonical_reality_gap_store_persist_v1 import CanonicalRealityGapStoreV1
    from src.experiments.campaign_reality_gap_return_v1 import persist_gap_failure_v1
    from src.experiments.canonical_failure_memory_store_v1 import CanonicalFailureMemoryStoreV1

    memory = loop["experiment_record"]
    q = plan["question"]
    _require(
        q["experiment_id"] == memory["experiment_id"]
        and q["memory"] == memory["integrity"]["content_sha256"],
        "SHADOW_MEMORY",
    )
    refs = [
        dict(kind="EXPERIMENT_RECORD", ref=q["experiment_id"], digest=q["memory"]),
        dict(kind=sl.ARTIFACT_KIND_STORE_RELATIVE_REF, ref="plan.json", digest=digest_v1(plan)),
        dict(
            kind=sl.ARTIFACT_KIND_STORE_RELATIVE_REF,
            ref="measurement.json",
            digest=digest_v1(observed),
        ),
    ]
    gap = sl.build_canonical_reality_gap_record_v1(
        sl.CanonicalRealityGapRecordRequestV1(
            experiment_identity=memory["experiment_identity"],
            experiment_id=q["experiment_id"],
            observed_surface="SHADOW",
            metric_definitions="ENGINE_PRE_FUNDING_RETURN_ON_BEGINNING_EQUITY_V1",
            threshold_policy_digest=digest_v1(plan),
            created_at=observed["known"],
            evidence_refs=refs,
            gap_dimensions=[
                sl.RealityGapDimensionV1(
                    "pnl", plan["expected"], observed["observed"], plan["tolerance"], "ratio"
                )
            ],
        )
    )
    store = CanonicalRealityGapStoreV1(_safe(base, "gaps"))
    if not verify:
        store.append(gap)
    _require(store.get(gap["reality_gap_record_id"]) == gap, "SHADOW_GAP")
    failure = persist_gap_failure_v1(base, loop, gap, refs, observed["known"], verify=verify)
    late = CanonicalFailureMemoryStoreV1(_safe(base, "failures")).get(failure) if failure else None
    return dict(
        experiment=q["experiment_id"],
        candidate_shadow_evidence=digest_v1(observed),
        plan=digest_v1(plan),
        gap=gap["reality_gap_record_id"],
        disposition=gap["overall_disposition"],
        failure=failure,
        known=observed["known"],
        next_question="INVESTIGATE_MODEL_DIVERGENCE" if failure else "REPLICATE_INDEPENDENTLY",
        funding_cashflow_proven=False,
        economic_acceptance=False,
        authority="NONE",
    ), late


def _check(work, chain, packets, *, verify):
    from src.experiments.scheduled_research_evaluation_v1 import measured_panel, use_split_windows

    base = _safe(work, "candidate-shadow")
    plan = read_v1(_safe(base, "plan.json"))
    stamp = read_v1(_safe(work, "completion-clock.json"))["end"]
    key = chain["learning_digest"]
    job = read_v1(_safe(work, f"jobs/{key}.json"))
    completed = read_v1(_safe(work, f"completed/{key}.json"))
    panel = measured_panel(packets, stamp, windows=use_split_windows(job, completed))
    _require(digest_v1(panel) == digest_v1(chain["research_panel"]), "SHADOW_PANEL")
    eid = plan["question"]["experiment_id"]
    (trial,) = (t for t in panel["trials"] if t["experiment_id"] == eid)
    binding = read_v1(_safe(work.parent, "admitted.json"))["binding"]
    venue = read_v1(_safe(work, "market/source.json"))["venue"]
    _require(
        venue["instId"] == binding["native"]
        and plan
        == _plan(
            chain,
            trial,
            binding,
            stamp,
            registered=plan["registered"],
            first_close=plan["first_close"],
            tolerance=plan["tolerance"],
            underlying=venue["uly"],
        ),
        "SHADOW_PLAN",
    )
    unit, measurement = next(
        (x.next_meta_input, m) for x, m in packets if m["experiment_id"] == eid
    )
    bars, tape, received = _frame(base, plan)
    result = _replay(plan, bars, measurement)
    path = _safe(base, "measurement.json")
    known = read_v1(path)["known"] if verify or path.exists() else _clock()
    _require(_utc(received) <= _utc(known) <= _utc(_clock()), "SHADOW_CLOCK")
    record = dict(
        **result, known=known, received=received, tape=tape, plan=digest_v1(plan), authority="NONE"
    )
    if not verify:
        publish_v1(path, record)
    _require(read_v1(path) == record, "SHADOW_RECEIPT")
    row, late = _memory(base, plan, unit.research_loop_record, record, verify=verify)
    ready = _safe(base, "ready.json")
    if not verify:
        publish_v1(ready, row)
    _require(read_v1(ready) == row, "SHADOW_RETURN")
    return row, late


def finish_if_due(work, chain):
    """Called only inside the original reverified scheduled handoff."""
    from src.experiments.canonical_native_research_session_v1 import (
        NativeResearchExecutionArchiveV1,
    )

    path = _safe(work, "candidate-shadow/plan.json")
    if not path.exists():
        return None
    plan = read_v1(path)
    if (
        _safe(path.parent, "delivery.json").exists()
        and not _safe(path.parent, "tape.json").exists()
    ):
        return None
    if _utc(_clock()) < _utc(plan["first_close"]) + MINUTE * plan["count"]:
        return None
    _require(
        chain["measurements"] and all(m.get("artifact_id") for m in chain["measurements"]),
        "SHADOW_NATIVE_ARCHIVE",
    )
    archive = NativeResearchExecutionArchiveV1(
        _safe(work, "offline-ddo-research/" + chain["learning_digest"] + "/native-archive")
    )
    packets = [archive._read_packet(m["artifact_id"]) for m in chain["measurements"]]
    return _check(work, chain, packets, verify=_safe(work, "candidate-shadow/ready.json").exists())[
        0
    ]


def advance(work, chain, *, instruction=None, trusted=None, minute=None):
    """Continue a prospective MA question from the original verified handoff.

    The caller must independently pin the exact trial, tolerance and start.
    No clock-based defaults, market fetch, fallback experiment or backfill.
    """
    base = _safe(work, "candidate-shadow")
    path = _safe(base, "plan.json")
    if instruction is None:
        _require(trusted is None and minute is None, "SHADOW_INSTRUCTION")
        if not path.exists():
            return None
    else:
        _require(
            set(instruction) == {"chain", "experiment_id", "first_close", "tolerance"}
            and digest_v1(instruction) == trusted
            and instruction["chain"]
            == digest_v1(chain)
            == digest_v1(read_v1(_safe(work, "chain.json"))),
            "SHADOW_INSTRUCTION",
        )
        # A first observation cannot retrospectively authorize its own registration.
        if minute is not None:
            _require(not _safe(base, "delivery.json").exists(), "SHADOW_BOUND_DELIVERY")
            _require(path.is_file(), "SHADOW_NOT_REGISTERED")
        plan = register(
            work,
            experiment_id=instruction["experiment_id"],
            first_close=instruction["first_close"],
            tolerance=instruction["tolerance"],
        )
        _require(plan["chain"] == instruction["chain"], "SHADOW_PARENT")
        if minute is not None:
            _require(
                set(minute) == {"plan", "close", "requested", "received", "responses"}
                and minute["plan"] == digest_v1(plan),
                "SHADOW_MINUTE_BINDING",
            )
            record_minute(
                work,
                close=minute["close"],
                requested=minute["requested"],
                received=minute["received"],
                responses=minute["responses"],
                expected_plan=minute["plan"],
            )
    plan = read_v1(path)
    _require(plan["chain"] == digest_v1(chain), "SHADOW_PARENT")
    now = _utc(_clock())
    if now >= _utc(plan["first_close"]) + MINUTE or _safe(base, "expired.json").exists():
        pins, _ = minute_prefix(base, plan, now)
        expired = _expiry(base, plan, pins, now)
        if expired:
            return dict(**expired, result=None, authority="NONE", economic_acceptance=False)
    ready = finish_if_due(work, chain)
    _require(digest_v1(read_v1(path)) == digest_v1(plan), "SHADOW_CHANGED")
    return dict(
        plan=digest_v1(plan),
        status="VERIFIED" if ready else "WAIT_FOR_ORIGINAL_MINUTES",
        result=ready,
        authority="NONE",
        economic_acceptance=False,
    )


def prior_return(work, chain, packets, units, cutoff, pinned):
    """Rebuild the complete candidate evidence for the isolated Shadow reader.

    These units belong to the Shadow archive, not the general scheduled search.
    """
    path = _safe(work, "candidate-shadow/ready.json")
    if pinned is False or (pinned is None and not path.exists()):
        return None, units
    row = read_v1(path)
    if pinned is None and _utc(row["known"]) >= cutoff:
        return None, units
    _require(_utc(row["known"]) < cutoff and (pinned is None or pinned == row), "SHADOW_PIN")
    checked, failure = _check(work, chain, packets, verify=True)
    _require(checked == row, "SHADOW_REREAD")
    from src.experiments.canonical_reality_gap_store_persist_v1 import CanonicalRealityGapStoreV1
    from src.experiments.campaign_reality_gap_return_v1 import derive_late_failure_v1

    gap = CanonicalRealityGapStoreV1(_safe(work, "candidate-shadow/gaps")).get(row["gap"])
    matches = [
        i
        for i, unit in enumerate(units)
        if unit.research_loop_record["selected_experiment_id"] == row["experiment"]
    ]
    _require(len(matches) == 1, "SHADOW_RETURN_PARENT")
    i = matches[0]
    unit = units[i]
    _require(
        gap["observed_surface"] == "SHADOW"
        and gap["reality_gap_record_id"] == row["gap"]
        and gap["created_at"] == row["known"]
        and gap["overall_disposition"] == row["disposition"]
        and derive_late_failure_v1(unit.research_loop_record, gap) == failure
        and (failure["failure_record_id"] if failure else None) == row["failure"]
        and all(g["reality_gap_record_id"] != row["gap"] for g in unit.late_gaps)
        and all(f["failure_record_id"] != row["failure"] for f in unit.late_failures),
        "SHADOW_RETURN_EVIDENCE",
    )
    paired = list(units)
    paired[i] = replace(
        unit,
        late_gaps=(*unit.late_gaps, gap),
        late_failures=(*unit.late_failures, failure) if failure else unit.late_failures,
    )
    return row, paired


def candidate_feedback(row, paired, cutoff):
    """Route one verified answer as an offline research question, never a training row."""
    from src.experiments.double_play_feedback_v1 import intake

    (unit,) = (
        u for u in paired if u.research_loop_record["selected_experiment_id"] == row["experiment"]
    )
    gap = unit.late_gaps[-1]
    rejected = gap["overall_disposition"] == "REJECTED_REALITY_GAP"
    action = "INVESTIGATE_MODEL_DIVERGENCE" if rejected else "REPLICATE_INDEPENDENTLY"
    _require(
        gap["overall_disposition"] in ("REJECTED_REALITY_GAP", "WITHIN_THRESHOLD")
        and gap["reality_gap_record_id"] == row["gap"]
        and gap["observed_surface"] == "SHADOW"
        and gap["created_at"] == row["known"]
        and row["disposition"] == gap["overall_disposition"]
        and (
            bool(unit.late_failures)
            and unit.late_failures[-1]["failure_record_id"] == row["failure"]
            if rejected
            else row["failure"] is None
        )
        and row["next_question"] == action
        and row["authority"] == "NONE"
        and row["economic_acceptance"] is row["funding_cashflow_proven"] is False
        and _utc(row["known"]) < cutoff,
        "SHADOW_RETURN_ACTION",
    )
    return intake(
        {},
        row["plan"],
        "SEARCH_DECISION",
        row["experiment"],
        _utc(row["known"]).value,
        cutoff.value,
        digest_v1(row),
        action,
    )
