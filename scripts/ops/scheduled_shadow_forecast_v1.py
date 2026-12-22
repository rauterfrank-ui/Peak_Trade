"""Prospective Shadow measurements, bound to the receiver before dispatch. No trading inputs."""

from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import math
import re
import time

from scripts.ops import scheduled_market_feedback_v1 as feedback
from scripts.ops.autonomy_control_v1.steuerung import replay_point
from scripts.ops.capture_offline_learning_mark_window_v1 import (
    capture_public_mark_window_v1,
    read_captured_mark_archive_v1,
)
from scripts.ops.run_offline_learning_mark_sequence_v1 import _freeze_benchmark
from scripts.ops.run_i17_shadow_learning_companion_v1 import _MAX_END_AGE_SECONDS
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.experiments import scheduled_learning_cycle_v1 as cycle
from src.experiments.canonical_research_prepared_execution_v1 import publish_v1, read_v1
from src.experiments.scheduled_core_learning_v1 import _safe, _utc, _z
from src.learning.deterministic_decision_outcome_v0.independent_market_horizon_v1 import (
    REQUEST_SCHEMA,
)
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
    offline_recorded_market_replay_v1 as recorded,
    market_ols_next_forecast_v1 as ols,
    independent_market_forecast_measurement_v1 as calibration,
)
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
    MarketIdentityV1,
    digest_v1,
    seal_v1,
    bytes_v1,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    durable_bytes_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    ranked_shadow_observation_scope_v1,
)
from src.research.offline_recorded_mark_horizon_source_v1 import (
    recorded_mark_price_unit_v1,
    resolve_okx_venue_instrument_mapping_v1,
)


COMPARISON = "ABSTAIN_ON_OPPOSITE_SIGN_AT_O4_ONLY"


def _now():
    return datetime.now(timezone.utc)


def _identity(run, slot, cfg):
    return dict(
        run=run.identity(),
        session=run.session(slot),
        slot=slot,
        instrument=cfg["canonical_instrument_id"],
        native=cfg["native_instrument_id"],
        selection=cfg["n5_source"]["selection_digest"],
        authority="NONE",
    )


def _request(identity, at, unit, age):
    return dict(
        schema_version=REQUEST_SCHEMA,
        market_identity=identity.payload(),
        horizon_start_time_utc=_z(at),
        n_bars=2,
        o4_interval_id="PT1H",
        price_unit=unit,
        price_family="MARK_PRICE",
        source_kind="RECORDED_PUBLIC_MD",
        max_end_age_seconds=age,
        expected_price_basis_kind="O4_BAR_CLOSE_FINALIZED",
    )


def _prior_model(base, request, cutoff):
    found = []
    for path in _safe(base, "versions").glob("*.json"):
        row = read_v1(_safe(base, "versions/" + path.name))
        if row["contract"] != ols._target_contract(request) or _utc(row["available"]) >= cutoff:
            continue
        model = ols.read_market_ols_model_v1(
            model_store_root=_safe(base, "models"), model_ref=row["model"]
        )
        plan = model["request"]
        require(
            row["slot"] == 1
            and path.stem == digest_v1(row)
            and plan["target_contract"] == row["contract"]
            and plan["available_at"] == row["available"]
            and model["exact_content_digest"] == row["digest"],
            "MODEL_POINTER",
        )
        found.append((_utc(row["available"]), model))
    found.sort(key=lambda x: x[0])
    require(len(found) < 2 or found[-2][0] < found[-1][0], "AMBIGUOUS_MODEL")
    if not found:
        return None
    model = found[-1][1]
    plan = model["request"]
    jobs = [dict(store_root=_safe(base, "evidence"), job_key=t["job_key"]) for t in plan["samples"]]
    cycle._market_roles(base, jobs, 1, register=False)
    rows, target = ols._samples(jobs, plan["features"], plan["trained_as_of"])
    require(rows == plan["samples"] and target == plan["target_contract"], "MODEL_SOURCES")
    return model


def _register(base, model):
    plan = model["request"]
    row = dict(
        slot=1,
        model=model["model_ref"],
        digest=model["exact_content_digest"],
        contract=plan["target_contract"],
        available=plan["available_at"],
    )
    path = _safe(base, "versions/" + digest_v1(row) + ".json")
    publish_v1(path, row)
    require(read_v1(path) == row, "MODEL_READBACK")


def _freeze(base, root, scope, run, unit, manifest, opened):
    archive = read_captured_mark_archive_v1(root / "context")
    identity = MarketIdentityV1(
        "scheduled.mark.v1." + run.sha, "OKX", scope["instrument"], scope["native"]
    )
    request = _request(identity, opened + timedelta(hours=3), unit, _MAX_END_AGE_SECONDS)
    model = _prior_model(base, request, _utc(datetime.fromtimestamp(run.created, timezone.utc)))
    now = _now()
    require(opened + timedelta(hours=2) <= now < opened + timedelta(hours=3), "CONTEXT_EXPIRED")
    baseline = "COLD_START"
    if model is not None:
        trained = model["request"]
        latest = max(_utc(t["label_available_at"]) for t in trained["samples"])
        if _utc(now) - latest > timedelta(
            seconds=trained["policy"]["max_training_evidence_age_seconds"]
        ):
            baseline = "STALE_MODEL"
            model = None
    at = _z(now)
    prior = recorded.measure_recorded_market_horizon_v1(
        archive=archive, request=_request(identity, opened, unit, 3600), evaluated_at_utc=at
    )
    context = recorded.compose_recorded_market_context_v1(
        archive=archive,
        identity=identity,
        bar_open_utc=_z(opened + timedelta(hours=1)),
        observed_at=at,
        policy=recorded.ContextAdmissionPolicyV1(
            "prospective-offline-benchmark", {"price_o4": 7200}, ("price_state_ref",)
        ),
    )
    require(context["context_status"] == "VALID", "INVALID_ORIGINAL_CONTEXT")
    plan = seal_v1(
        dict(
            schema_version="scheduled.mark_plan.v1",
            scope=scope,
            forecast_at_utc=at,
            request=request,
            inputs=dict(
                capture_manifest_digest=manifest["exact_content_digest"],
                previous_measurement_digest=prior["exact_content_digest"],
            ),
            prior_hour=prior["measurement"]["log_return"],
            model=model["model_ref"] if model else None,
            baseline=baseline if model is None else None,
            comparison=COMPARISON,
        )
    )
    publish_v1(_safe(root, "plan.json"), plan)
    store = _safe(base, "evidence")
    if model is None:
        # A real, prospective persistence benchmark. Never fabricate historical predictions.
        frozen = _freeze_benchmark(
            store_root=store, context=context, observation=prior, request=request, plan=plan
        )
        mean = plan["prior_hour"]
    else:
        forecast = ols.forecast_from_market_ols_model_v1(
            model_store_root=_safe(base, "models"),
            model_ref=plan["model"],
            store_root=store,
            context_package=context,
            market_request=request,
            forecast_created_at=at,
            attempt_generation=plan["exact_content_digest"],
        )
        frozen = forecast["frozen"]
        mean = forecast["provider"]["computed_payload"]["mean_return"]
    job = frozen["job_key"]
    require(
        recorded.read_frozen_market_forecast_v1(store_root=store, job_key=job) == frozen,
        "FORECAST_READBACK",
    )
    link = dict(
        plan=plan["exact_content_digest"],
        job=job,
        forecast=frozen["exact_content_digest"],
        mean=mean,
    )
    from scripts.ops.scheduled_shadow_effect_v1 import schedule

    link["schedule"] = schedule(plan)
    link["online"] = feedback.freeze(
        base,
        plan,
        archive,
        original=dict(
            mean=mean,
            sigma=frozen["forecast_evidence"]["probabilistic_payload"]["std_return"],
            receipt=link["forecast"],
        ),
    )
    path = _safe(root, "link.json")
    publish_v1(path, link)
    require(read_v1(path) == link, "FORECAST_LINK")
    return dict(status="FROZEN", digest=digest_v1(link), sealed_at=_z(_now()))


def prepare(base_path, store, run, slot, cfg):
    require(
        slot in (1, 4)
        and cfg["session_id"] == run.session(slot)
        and cfg["surface"] == "SHADOW"
        and cfg["lane"] == f"LANE_{slot}"
        and cfg["n5_source"]["repository_sha"] == run.sha
        and not (store / "PAUSE").exists()
        and not (store / "PAUSE").is_symlink(),
        "FORECAST_SCOPE",
    )
    base = _safe(store, "market-research-v1")
    root = _safe(base, "sessions/" + run.session(slot))
    require_nonlive_write_paths_v1(root)
    parent = _safe(base_path, "inputs/" + str(run.id))
    gen = json.loads(_safe(parent, "generation.json").read_bytes())
    require(
        gen["identity"] == run.identity()
        and re.fullmatch("capture-[a-f0-9]{32}", gen["folder"])
        and type(gen["round"]) is int
        and gen["selections"][cfg["lane"]] == cfg["n5_source"]["selection_digest"],
        "FORECAST_GENERATION",
    )
    inv = json.loads(
        _safe(parent, gen["folder"] + f"/universe-acquisition-{gen['round']}.json").read_bytes()
    )
    scope = _identity(run, slot, cfg)
    matches = [m for m in inv["instruments_payload"]["data"] if m["instId"] == scope["native"]]
    require(len(matches) == 1, "FORECAST_INVENTORY")
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    profile = _safe(root, "selection.json")
    durable_bytes_v1(profile, bytes_v1(cfg))
    with ranked_shadow_observation_scope_v1(profile) as ranked:
        require(
            ranked
            and ranked.session == scope["session"]
            and ranked.instrument.native_id == scope["native"]
            and ranked.instrument.canonical_id == scope["instrument"],
            "FORECAST_SELECTION",
        )
        mapping = resolve_okx_venue_instrument_mapping_v1(
            canonical_instrument_id=scope["instrument"],
            instruments_inventory=matches,
            i17_scope=ranked.instrument,
        )
        binding = dict(
            mapping.to_dict(),
            instrument_metadata=matches[0],
            native_instrument_id=scope["native"],
            lane_id=cfg["lane"],
        )
        unit = recorded_mark_price_unit_v1(
            instrument_binding=binding,
            canonical_instrument_id=scope["instrument"],
            native_instrument_id=scope["native"],
        )
        path = _safe(root, "binding.json")
        raw = bytes_v1(binding)
        durable_bytes_v1(path, raw)
        opened = _now().replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
        manifest = capture_public_mark_window_v1(
            output=_safe(root, "context"),
            start_utc=_z(opened),
            hours=2,
            binding_path=path,
            binding_sha256=sha256(raw).hexdigest(),
            repository_sha=run.sha,
        )
        ranked.check_generation()
        return _freeze(base, root, scope, run, unit, manifest, opened)


def _train(base, request, key, at):
    # Only independently calibrated, admitted Shadow 1 jobs may bootstrap the store.
    contract = ols._target_contract(request)
    row = dict(job=key, contract=contract, admitted_at=at, slot=1)
    publish_v1(_safe(base, "development/" + digest_v1(key) + ".json"), row)
    jobs = []
    for path in sorted(_safe(base, "development").glob("*.json")):
        rec = read_v1(_safe(base, "development/" + path.name))
        if rec["contract"] == contract and _utc(rec["admitted_at"]) <= _utc(at):
            require(
                rec["slot"] == 1 and path.stem == digest_v1(rec["job"]), "MODEL_DEVELOPMENT_SOURCE"
            )
            jobs.append(dict(store_root=_safe(base, "evidence"), job_key=rec["job"]))
    cycle._market_roles(base, jobs, 1, register=False)
    if len(jobs) >= 6:
        with replay_point("ols_training"):
            model = ols.train_market_ols_model_v1(
                model_store_root=_safe(base, "models"),
                evidence_jobs=jobs,
                features=[
                    ols.MarketOlsFeatureV1(
                        "mark",
                        "price_o4",
                        0,
                        "FinalizedPt1hO4BarFactV1",
                        "close",
                        request["price_unit"],
                    )
                ],
                policy=ols.MarketOlsPolicyV1(0.25, 4, 2, 0, 2 * 86400),
                trained_as_of=at,
                available_at=at,
                parent_model_ref=None,
            )
            _register(base, model)
        return model["model_ref"]
    return None


def settle(work, run, slot, item):
    from src.experiments.scheduled_learning_continuation_v1 import _sample
    from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import (
        _read_shadow_outcome_receipt,
    )

    sample = _sample(work)
    receipt = _read_shadow_outcome_receipt(_safe(work.parent, "outcome.json"))
    require(
        receipt["exact_content_digest"] == sample["source"]
        and receipt["shadow_decision"]["decision_event_ref"] == sample["decision"],
        "FORECAST_RECEIPT",
    )
    return _settle(
        work, run, slot, item, dict(sample, source_observation=receipt["market_observation"])
    )


def _settle(work, run, slot, item, sample):
    base = _safe(work.parents[2], "market-research-v1")
    root = _safe(base, "sessions/" + run.session(slot))
    link = read_v1(_safe(root, "link.json"))
    plan = read_v1(_safe(root, "plan.json"))
    cfg = json.loads(_safe(root, "selection.json").read_bytes())
    pin = item["forecast"]
    data = read_v1(_safe(work, "core/observation.json"))
    b = data["binding"]
    require(
        pin["status"] == "FROZEN"
        and digest_v1(link) == pin["digest"]
        and plan["exact_content_digest"]
        == link["plan"]
        == digest_v1({k: v for k, v in plan.items() if k != "exact_content_digest"})
        and plan["scope"]
        == _identity(run, slot, cfg)
        == dict(
            run=b["run"],
            session=b["session"],
            slot=b["slot"],
            instrument=b["instrument"],
            native=b["native"],
            selection=b["initial_selection"],
            authority="NONE",
        )
        and pin == b["measurement"]["forecast"]
        and sample["decision"] == b["decision"]
        and _utc(plan["forecast_at_utc"]) <= _utc(pin["sealed_at"]) <= _utc(sample["decision_at"]),
        "FORECAST_DISPATCH",
    )
    key = link["job"]
    store = _safe(base, "evidence")
    frozen = recorded.read_frozen_market_forecast_v1(store_root=store, job_key=key)
    request = recorded.recorded_market_target_from_frozen_v1(frozen)["market_request"]
    require(
        frozen["exact_content_digest"] == link["forecast"]
        and request == plan["request"]
        and _utc(request["horizon_start_time_utc"])
        == _utc(sample["decision_at"]).ceil("h")
        == _utc(data["outcome"]["horizon_start"])
        and _utc(frozen["forecast_evidence"]["forecast_created_at_utc"])
        == _utc(plan["forecast_at_utc"]),
        "FORECAST_WINDOW",
    )
    context = _safe(root, "context")
    earlier = read_captured_mark_archive_v1(context)
    opened = _utc(request["horizon_start_time_utc"]) - timedelta(hours=3)
    prior = recorded.measure_recorded_market_horizon_v1(
        archive=earlier,
        request=dict(request, horizon_start_time_utc=_z(opened), max_end_age_seconds=3600),
        evaluated_at_utc=plan["forecast_at_utc"],
    )
    require(
        plan["comparison"] == COMPARISON
        and json.loads((context / "capture.json").read_bytes())["exact_content_digest"]
        == plan["inputs"]["capture_manifest_digest"]
        and prior["exact_content_digest"] == plan["inputs"]["previous_measurement_digest"]
        and prior["measurement"]["log_return"] == plan["prior_hour"],
        "FORECAST_INPUTS",
    )
    locator = dict(store_root=store, job_key=key)
    if plan["model"] is not None:
        checked = ols.read_market_model_forecast_v1(
            **locator, model_store_root=_safe(base, "models")
        )
        require(
            checked["frozen"] == frozen
            and checked["provider"]["model_ref"] == plan["model"]
            and checked["provider"]["computed_payload"]["mean_return"] == link["mean"],
            "FORECAST_MODEL",
        )
    else:
        require(
            link["mean"] == plan["prior_hour"]
            and frozen["forecast_evidence"]["provenance"]["successor_plan_digest"] == link["plan"],
            "FORECAST_BENCHMARK",
        )
    # The close is the event time. The admission clock is the immutable
    # knowledge cut, even on a retry days later. The archive owner checks
    # each response against this cut and enforces the original freshness limit.
    source = sample["source_observation"]
    known = b["known_at"]
    end = _utc(data["outcome"]["horizon_end"])
    path = _safe(work, "core/prospective-market.json")
    require(
        digest_v1(read_v1(_safe(work.parent, "first-observed.json"))) == digest_v1(b)
        and sample["known_at"] == known
        and end
        == _utc(request["horizon_start_time_utc"]) + timedelta(hours=2)
        == _utc(b["observed_at"])
        and end <= _utc(source["evaluated_at_utc"]) <= _utc(known) <= _utc(_now()),
        "FORECAST_CLOCK",
    )
    capture = read_captured_mark_archive_v1(_safe(work.parent, "o4"))
    observation = recorded.measure_recorded_market_horizon_v1(
        archive=capture, request=request, evaluated_at_utc=known
    )
    # Archive and forecast name different dataset generations. Match every
    # underlying receipt, including source reference, raw bars and availability.
    identity = source["request"]["market_identity"]
    generation = request["market_identity"]["dataset_generation"]
    measured = observation["measurement"]
    realized = measured["log_return"]
    mean = link["mean"]
    require(
        capture.repository_sha == run.sha
        and identity["dataset_generation"] == "archived-okx-mark-minute-replay-v1"
        and generation == "scheduled.mark.v1." + run.sha
        and dict(source["request"], market_identity=dict(identity, dataset_generation=generation))
        == request
        and all(
            r["dataset_generation"] == identity["dataset_generation"]
            for r in source["source_receipts"]
        )
        and digest_v1([dict(r, dataset_generation=generation) for r in source["source_receipts"]])
        == digest_v1(observation["source_receipts"])
        and digest_v1(measured) == digest_v1(source["measurement"])
        and _utc(measured["evaluation_time_utc"]) == end
        and realized == data["outcome"]["log_return"]
        and math.isfinite(mean)
        and mean == frozen["forecast_evidence"]["probabilistic_payload"]["mean_return"],
        "FORECAST_MEASUREMENT",
    )
    cycle._market_roles(base, [locator], slot, register=True)
    ack = calibration.calibrate_frozen_market_forecast_v1(
        store_root=store, frozen=frozen, market_observation=observation
    )
    packet = calibration.read_independent_market_calibration_v1(**locator)
    error = packet["calibration_ack"]["calibration_result"]["error"]
    require(
        packet["frozen"] == frozen
        and packet["calibration_ack"] == ack
        and digest_v1(packet["measurement_inputs"]["market_observation"]) == digest_v1(observation)
        and error == realized - mean,
        "FORECAST_CALIBRATION",
    )
    at = read_v1(path)["evaluated"] if path.exists() else _z(_now())
    require(_utc(known) <= _utc(at) <= _utc(_now()), "FORECAST_REPORT_CLOCK")
    result = dict(
        status="OLS_MEASURED" if plan["model"] else "BENCHMARK_MEASURED",
        digest=link["forecast"],
        baseline=plan["baseline"],
        model=plan["model"],
        evaluated=at,
        forecast=mean,
        realized=realized,
        absolute_error=abs(error),
        improvement_over_zero=abs(realized) - abs(error),
        improvement_over_persistence=abs(realized - plan["prior_hour"]) - abs(error),
        decision_consumption_proven=False,
        profitability_claim_allowed=False,
        authority="NONE",
    )
    publish_v1(path, result)
    require(read_v1(path) == result, "FORECAST_REPORT")
    if "online" in link:
        result["online"] = feedback.settle(
            base,
            plan,
            link,
            result,
            known,
            slot,
            earlier,
            sigma=frozen["forecast_evidence"]["probabilistic_payload"]["std_return"],
        )
        publish_v1(_safe(work, "core/online-feedback.json"), result["online"])
    if slot == 1 and plan["model"] is None:
        result["initial_model"] = _train(base, request, key, at)
    return result


def compare(work, summary):
    """One counterfactual per O4 window, even if several entries share its label."""
    from src.experiments.canonical_research_prepared_execution_v1 import (
        digest_v1 as evidence_digest,
    )

    data = read_v1(_safe(work, "core/observation.json"))
    b = data["binding"]
    ledger = read_v1(_safe(work, "core/original-cycles.json"))
    forecast = read_v1(_safe(work, "core/prospective-market.json"))
    require(
        summary["status"] == "ORIGINAL_CYCLES_VERIFIED"
        and evidence_digest(ledger) == summary["digest"]
        and ledger["session"] == b["session"]
        and ledger["run"] == b["run"]
        and ledger["admission"] == data["admission"]
        and forecast["realized"] == data["outcome"]["log_return"],
        "COMPARISON_SOURCE",
    )
    base = _safe(work.parents[2], "market-research-v1")
    link = read_v1(_safe(base, "sessions/" + b["session"] + "/link.json"))
    require(digest_v1(link) == b["measurement"]["forecast"]["digest"], "COMPARISON_LINK")
    packet = calibration.read_independent_market_calibration_v1(
        store_root=_safe(base, "evidence"), job_key=link["job"]
    )
    observation = packet["measurement_inputs"]["market_observation"]
    require(
        forecast["digest"] == link["forecast"] == packet["frozen"]["exact_content_digest"]
        and forecast["forecast"]
        == link["mean"]
        == packet["frozen"]["forecast_evidence"]["probabilistic_payload"]["mean_return"]
        and observation["evaluated_at_utc"] == b["known_at"]
        and observation["measurement"]["log_return"] == forecast["realized"],
        "COMPARISON_CALIBRATION",
    )
    start = _utc(data["outcome"]["horizon_start"])
    pin = _utc(b["measurement"]["forecast"]["sealed_at"])
    entries = []
    for event in ledger["events"]:
        sign = {"enter_long": 1, "enter_short": -1}.get(event["original"])
        if sign is None or _utc(event["target"]) != start:
            continue
        require(
            pin <= _utc(event["at"]) <= start and _utc(event["at"]).ceil("h") == start,
            "COMPARISON_CLOCK",
        )
        veto = sign * forecast["forecast"] < 0
        score = sign * forecast["realized"]
        entries.append(
            dict(
                decision=event["decision"],
                action=event["original"],
                abstain=veto,
                signed_mark_without_filter=score,
                signed_mark_with_filter=0.0 if veto else score,
                difference=-score if veto else 0.0,
            )
        )
    result = dict(
        rule=COMPARISON,
        source=summary["digest"],
        forecast=forecast["digest"],
        first_eligible=entries[0] if entries else None,
        entries=entries,
        distinct_windows=int(bool(entries)),
        net_profit=None,
        decision_consumption_proven=False,
        authority="NONE",
    )
    path = _safe(work, "core/forecast-comparison.json")
    publish_v1(path, result)
    require(read_v1(path) == result, "COMPARISON_READBACK")
    return dict(
        digest=evidence_digest(result),
        first_eligible=result["first_eligible"],
        entries=len(entries),
    )


def _worker():
    """Only for an actual PREPARING job in the local journal. No free inventory or roots."""
    import sys
    from scripts.ops.admit_scheduled_learning_v1 import BASE, STORE, APPROVAL
    from scripts.ops.scheduled_test_slots_v1 import host
    from scripts.ops.scheduled_test_slots_v1.journal import Journal, Run
    from scripts.ops.scheduled_test_slots_v1.__main__ import checked_run

    raw = json.load(sys.stdin)
    run = Run(**raw["run"])
    slot = raw["slot"]
    require(type(slot) is int and slot in (1, 4) and type(run.id) is int, "FORECAST_JOB")
    journal = Journal(BASE / "receiver")
    job = journal.job(run, slot)
    binding = json.loads(job["binding"])
    require(
        job["state"] == "PREPARING"
        and binding["scope"] == host.SCOPE
        and binding["local_approval"] == host.approval_digest(APPROVAL, run, slot)
        and time.time() < journal.deadline(run)
        and not (BASE / "PAUSE").exists(),
        "FORECAST_APPROVAL",
    )
    host.clean_revision(run.sha)
    require(checked_run(run.id, run.sha) == run, "FORECAST_RUN")
    result = prepare(BASE, STORE, run, slot, binding["config"])
    print(json.dumps(result))


if __name__ == "__main__":
    _worker()
