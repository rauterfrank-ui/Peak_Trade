"""06a. Read-only Shadow forecast, two final mark closes and separate MI readback."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import math

from scripts.ops import scheduled_shadow_forecast_v1 as fc
from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import (
    _read_shadow_outcome_receipt,
)
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed
from src.experiments.scheduled_core_learning_v1 import _safe, _utc, _z
from src.learning import stunde_null_attribution_v1 as attribution
from src.learning import stunde_null_v1 as start
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1 import (
    independent_market_forecast_measurement_v1 as calibration,
)
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.context_admission_v1 import (
    replay_admitted_market_context_v1,
)
from src.learning.market_intelligence_forecast_calibration_offline_stack_v1.integration_contracts_v1 import (
    digest_v1 as digest,
)

VERSION = "stunde_null_forecast.v1"
HOUR = timedelta(hours=1)


def _check(ok, reason):
    if not ok:
        raise ValueError("FORECAST_" + reason)


def _role(base, request, slot):
    """Report partial publication as a conflict. Never claim or repair an hour."""
    identity = request["market_identity"]
    t = _utc(request["horizon_start_time_utc"])
    role = "DEVELOPMENT" if slot == 1 else "VALIDATION"
    keys = []
    for i in range(2):
        bar = dict(
            instrument=identity["instrument_ref"],
            native=identity["native_instrument_ref"],
            family=request["price_family"],
            opened=_z(t + i * HOUR),
        )
        key = digest(bar)
        if _safe(base, "roles/" + key + ".json").exists():
            keys.append(key)
    if keys:
        _check(len(keys) == 2, "PARTIAL_ROLE")
        fc.cycle._bar_roles(base, [(request, role)], register=False)
    return dict(expected=role, registered=keys)


@contextmanager
def _selection(root, scope, revision):
    with fc.ranked_shadow_observation_scope_v1(_safe(root, "selection.json")) as ranked:
        if ranked is not None:
            _check(
                ranked.session == scope["session"]
                and ranked.revision == revision
                and ranked.instrument.native_id == scope["native"]
                and ranked.instrument.canonical_id == scope["instrument"]
                and ranked.instrument.lane_id == f"LANE_{scope['slot']}",
                "SELECTION",
            )
        yield


def _context(root, plan, frozen, start_at):
    context = _safe(root, "context")
    earlier = fc.read_captured_mark_archive_v1(context)
    issued = plan["forecast_at_utc"]
    req = plan["request"]
    prior = fc.recorded.measure_recorded_market_horizon_v1(
        archive=earlier,
        request=dict(req, horizon_start_time_utc=_z(start_at - 3 * HOUR), max_end_age_seconds=3600),
        evaluated_at_utc=issued,
    )
    ctx = fc.recorded.compose_recorded_market_context_v1(
        archive=earlier,
        identity=fc.recorded._recorded_target_identity(req),
        bar_open_utc=_z(start_at - 2 * HOUR),
        observed_at=issued,
        policy=fc.recorded.ContextAdmissionPolicyV1(
            "prospective-offline-benchmark", {"price_o4": 7200}, ("price_state_ref",)
        ),
    )
    (source,) = ctx["source_bindings"]
    _check(
        json.loads((context / "capture.json").read_bytes())["exact_content_digest"]
        == plan["inputs"]["capture_manifest_digest"]
        and prior["exact_content_digest"] == plan["inputs"]["previous_measurement_digest"]
        and prior["measurement"]["log_return"] == plan["prior_hour"]
        and digest(ctx)
        == digest(replay_admitted_market_context_v1(frozen["context_package"]))
        == digest(frozen["context_package"])
        and ctx["context_status"] == "VALID"
        and ctx["as_of"] == issued
        and source["role"] == "price_o4"
        and source["units"]["price"] == req["price_unit"]
        and _utc(source["event_time"]) == start_at - HOUR
        and _utc(source["event_time"]) <= _utc(source["available_at"]) <= _utc(issued),
        "CONTEXT",
    )
    return dict(
        context=ctx["exact_content_digest"],
        prior=prior["exact_content_digest"],
        prior_return=plan["prior_hour"],
        price_time=source["event_time"],
        available=source["available_at"],
    )


def forecast(base, run, slot, dispatch):
    """Read the pre-dispatch commitment from the receiver, without accessing target data."""
    attribution._offline()
    _check(type(slot) is int and slot in (1, 4), "SHADOW")
    root = _safe(base, "sessions/" + run.session(slot))
    plan = fc.read_v1(_safe(root, "plan.json"))
    link = fc.read_v1(_safe(root, "link.json"))
    cfg = json.loads(_safe(root, "selection.json").read_bytes())
    proof = dispatch["forecast"]
    scope = fc._identity(run, slot, cfg)
    _check(
        proof["status"] == "FROZEN"
        and digest(link) == proof["digest"]
        and plan["exact_content_digest"]
        == link["plan"]
        == digest({k: v for k, v in plan.items() if k != "exact_content_digest"})
        and digest(scope) == digest(plan["scope"])
        and plan["comparison"] == fc.COMPARISON,
        "PLAN",
    )
    locator = dict(store_root=_safe(base, "evidence"), job_key=link["job"])
    frozen = fc.recorded.read_frozen_market_forecast_v1(**locator)
    req = fc.recorded.recorded_market_target_from_frozen_v1(frozen)["market_request"]
    ev = frozen["forecast_evidence"]
    t = _utc(req["horizon_start_time_utc"])
    identity = fc.MarketIdentityV1(
        "scheduled.mark.v1." + run.sha, "OKX", scope["instrument"], scope["native"]
    )
    _check(
        frozen["exact_content_digest"] == link["forecast"]
        and digest(req)
        == digest(plan["request"])
        == digest(fc._request(identity, t, req["price_unit"], fc._MAX_END_AGE_SECONDS))
        and t == t.floor("h")
        and ev.get("decision_event_ref") is None
        and ev["probabilistic_payload"]["mean_return"] == link["mean"]
        and math.isfinite(link["mean"]),
        "TARGET",
    )
    issued = plan["forecast_at_utc"]
    sent = datetime.fromtimestamp(dispatch["dispatch_at"], timezone.utc)
    _check(
        _utc(ev["forecast_created_at_utc"]) == _utc(issued)
        and datetime.fromtimestamp(run.created, timezone.utc)
        <= _utc(issued)
        <= _utc(proof["sealed_at"])
        <= sent
        < t,
        "DISPATCH",
    )
    with _selection(root, scope, run.sha):
        inputs = _context(root, plan, frozen, t)
    if plan["model"] is None:
        _check(
            link["mean"] == plan["prior_hour"]
            and ev["provenance"]["successor_plan_digest"] == link["plan"],
            "BASELINE",
        )
    else:
        checked = fc.ols.read_market_model_forecast_v1(
            **locator, model_store_root=_safe(base, "models")
        )
        _check(
            checked["frozen"] == frozen
            and checked["provider"]["model_ref"] == plan["model"]
            and checked["provider"]["computed_payload"]["mean_return"] == link["mean"],
            "MODEL",
        )
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            scope=scope,
            revision=run.sha,
            request=req,
            plan=link["plan"],
            frozen=link["forecast"],
            job=link["job"],
            pin=proof,
            dispatch=_z(sent),
            issued=issued,
            baseline=plan["baseline"],
            model=plan["model"],
            mean=link["mean"],
            **inputs,
        )
    )


def _original(case, f, admission_pin, archive, as_of):
    binding = fc.read_v1(_safe(case, "first-observed.json"))
    _check(_utc(binding["known_at"]) <= _utc(as_of), "KNOWLEDGE")
    admission = fc.read_v1(_safe(case, "admitted.json"))
    _check(
        admission["authority"] == "NONE"
        and digest(admission) == admission_pin
        and digest(binding) == digest(admission["binding"]),
        "ORIGINAL",
    )
    receipt = _read_shadow_outcome_receipt(_safe(case, "outcome.json"))
    _check(
        receipt["ok"] is True
        and receipt["meaning"] == "FORWARD_MARK_PRICE_LOG_RETURN_ONLY"
        and receipt["fill_source_type"] == "NO_FILL"
        and receipt["learning_input_authorized"] is False
        and receipt["source_authenticated"] is False
        and receipt["market_archive"]
        == dict(
            repository_sha=archive.repository_sha,
            instrument_binding_sha256=archive.binding_sha256,
            request_log_sha256=archive.request_log_sha256,
            page_sha256=[
                archive.raw_sha256,
                *(page.raw_sha256 for page in archive.additional_pages),
            ],
        ),
        "ARCHIVE",
    )
    d = receipt["shadow_decision"]
    m = binding["measurement"]
    scope = f["scope"]
    req = f["request"]
    t = _utc(req["horizon_start_time_utc"])
    decision = _utc(m["decision_at"])
    _check(
        binding["authority"] == receipt["authority"] == "NONE"
        and binding["surface"] == "SHADOW"
        and binding["source_digest"] == receipt["exact_content_digest"]
        and binding["review_key"] == case.name == m["review_key"]
        and all(binding[k] == scope[k] for k in ("run", "slot", "session", "instrument", "native"))
        and binding["initial_selection"] == scope["selection"] == m["initial_selection"]
        and digest(m["forecast"]) == digest(f["pin"])
        and d["decision_event_ref"] == binding["decision"] == m["decision_ref"]
        and d["decision_semantic_digest"] == m["decision_digest"]
        and d["session_id"] == m["session"] == scope["session"]
        and d["lane_id"] == f"LANE_{scope['slot']}"
        and d["repository_sha"] == f["revision"]
        and d["canonical_instrument_id"] == scope["instrument"] == m["instrument"]
        and d["venue_instrument_id"] == scope["native"] == m["native"]
        and d["mapping_digest"] == m["mapping_digest"]
        and d["shadow_manifest_sha256"] == m["manifest_digest"],
        "DECISION",
    )
    _check(
        m["horizon"] == "N_BARS"
        and m["unit"] == "DIMENSIONLESS_LOG_RETURN"
        and m["family"] == req["price_family"]
        and m["interval"] == req["o4_interval_id"]
        and m["basis"] == req["expected_price_basis_kind"]
        and m["bars"] == req["n_bars"]
        and _utc(f["dispatch"]) <= decision == _utc(d["decision_event_time_utc"])
        and decision.ceil("h") == t == _utc(m["measurement_start"])
        and t + 2 * HOUR == _utc(binding["observed_at"]) == _utc(m["measurement_end"]),
        "WINDOW",
    )
    return binding, receipt["market_observation"]


def _observe(case, f, admission_pin, as_of):
    req = f["request"]
    t = _utc(req["horizon_start_time_utc"])
    end = t + 2 * HOUR
    archive = fc.read_captured_mark_archive_v1(_safe(case, "o4"))
    _check(archive.repository_sha == f["revision"], "REVISION")
    # Use the caller's cut to reject a not-yet-received page. A late retry
    # must still use the original knowledge clock for target freshness.
    _check(_utc(as_of) <= _utc(fc._now()), "FUTURE")
    matched = fc.recorded._received_pages(archive, as_of)
    binding, source = _original(case, f, admission_pin, archive, as_of)
    known = binding["known_at"]
    last = max(_utc(row["response_time_utc"]) for _, row in matched)
    _check(
        end <= last <= _utc(source["evaluated_at_utc"]) <= _utc(known) <= _utc(as_of), "KNOWLEDGE"
    )
    obs = fc.recorded.measure_recorded_market_horizon_v1(
        archive=archive, request=req, evaluated_at_utc=known
    )
    generation = req["market_identity"]["dataset_generation"]
    old = source["request"]["market_identity"]
    receipts = source["source_receipts"]
    measured = obs["measurement"]
    _check(
        old["dataset_generation"] == "archived-okx-mark-minute-replay-v1"
        and digest(
            dict(source["request"], market_identity=dict(old, dataset_generation=generation))
        )
        == digest(req)
        and all(r["dataset_generation"] == old["dataset_generation"] for r in receipts)
        and digest([dict(r, dataset_generation=generation) for r in receipts])
        == digest(obs["source_receipts"])
        and digest(measured) == digest(source["measurement"])
        and _utc(measured["evaluation_time_utc"]) == end,
        "RECEIPTS",
    )
    bars = []
    for i, r in enumerate(obs["source_receipts"], 1):
        bar = json.loads(r["original_bar_json"])
        close = t + i * HOUR
        _check(
            bar["finalization_state"] == "FINALIZED_BAR"
            and datetime.fromtimestamp(bar["bar_close_time"], timezone.utc)
            == close
            == _utc(measured["bar_close_times_utc"][i - 1])
            and digest(bar) == r["original_bar_sha256"]
            and _utc(r["available_at_utc"]) <= _utc(known),
            "FINAL",
        )
        bars.append(
            dict(
                close=_z(close),
                price=bar["close"],
                source=r["source_ref"],
                bar=r["original_bar_sha256"],
                available=r["available_at_utc"],
            )
        )
    first, second = bars
    calculated = math.log(float(second["price"]) / float(first["price"]))
    _check(
        [first["price"], second["price"]] == [measured["start_price"], measured["end_price"]]
        and math.isfinite(calculated)
        and calculated == measured["log_return"],
        "RETURN",
    )
    return binding, obs, bars, _z(last)


def measure(base, case, prior, *, forecast_pin, admission_pin, as_of):
    """Reconstruct the original observation. No publication or registration."""
    attribution._offline()
    f = read(prior, forecast_pin)
    _check(f["schema"] == VERSION and f["authority"] == "NONE", "SCHEMA")
    frozen = fc.recorded.read_frozen_market_forecast_v1(
        store_root=_safe(base, "evidence"), job_key=f["job"]
    )
    _check(frozen["exact_content_digest"] == f["frozen"], "FROZEN")
    root = _safe(base, "sessions/" + f["scope"]["session"])
    _check(digest(fc.read_v1(_safe(root, "link.json"))) == f["pin"]["digest"], "LINK")
    with _selection(root, f["scope"], f["revision"]):
        b, obs, bars, last = _observe(case, f, admission_pin, as_of)
    _, _, _, cal, _ = calibration._prepare(frozen, obs)
    m = obs["measurement"]
    error = cal["calibration_result"]["error"]
    _check(error == m["log_return"] - f["mean"], "ERROR")
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            forecast=forecast_pin,
            admission=admission_pin,
            job=f["job"],
            frozen=f["frozen"],
            session=b["session"],
            decision=b["decision"],
            source=b["source_digest"],
            role=_role(base, f["request"], b["slot"]),
            known=b["known_at"],
            last_page=last,
            bars=bars,
            mean=f["mean"],
            actual=m["log_return"],
            error=error,
            absolute=abs(error),
            measurement=digest(m),
            observation=obs["exact_content_digest"],
            outcome=m["actual_outcome_ref"],
            calibration=digest(cal),
            decision_consumption_proven=False,
            profitability_claim_allowed=False,
            productive_apply_authorized=False,
        )
    )


def readback(store, report, *, report_pin, ack_pin):
    """Cold inspection of existing evidence only. Do not acquire a writer lease."""
    attribution._offline()
    r = read(report, report_pin)
    job = r["job"]
    _check(
        r["schema"] == VERSION
        and r["authority"] == "NONE"
        and job["identity_kind"] == "MARKET_ONLY_V1",
        "JOB",
    )
    root = _safe(store, ".intelligence-integration-v1/" + digest(job))
    frozen = fc.recorded.read_frozen_market_forecast_v1(store_root=store, job_key=job)
    inputs = calibration._read(_safe(root, "measurement.json"), calibration.MARKET_INPUT_SCHEMA)
    ack = calibration._read(_safe(root, "calibration_ack.json"), calibration.MARKET_ACK_SCHEMA)
    obs = calibration.validate_seal_v1(inputs["market_observation"], calibration.OBSERVATION_SCHEMA)
    _check(
        ack["exact_content_digest"] == ack_pin
        and digest(ack["job_key"]) == digest(job)
        and ack["authority"] == inputs["authority"] == "NONE"
        and ack["frozen_digest"]
        == inputs["frozen_digest"]
        == r["frozen"]
        == frozen["exact_content_digest"]
        and ack["measurement_inputs_digest"] == inputs["exact_content_digest"]
        and ack["market_observation_digest"] == r["observation"] == obs["exact_content_digest"]
        and digest(obs["measurement"]) == r["measurement"]
        and ack["actual_outcome_ref"] == r["outcome"] == obs["measurement"]["actual_outcome_ref"]
        and _utc(obs["evaluated_at_utc"]) == _utc(r["known"])
        and all(
            ack[k] is False
            for k in (
                "model_training_performed",
                "productive_apply_authorized",
                "source_authenticated",
                "distribution_calibration_proven",
            )
        ),
        "ACK",
    )
    record = calibration._readback(store, ack)
    ev = frozen["forecast_evidence"]
    _check(
        digest(ev) == digest(record["forecast_evidence"])
        and ev["forecast_evidence_id"] == ack["forecast_evidence_id"]
        and digest(record["calibration_evidence"]) == r["calibration"]
        and ev["probabilistic_payload"]["mean_return"] == r["mean"]
        and r["actual"] == obs["measurement"]["log_return"]
        and ack["calibration_result"]["error"] == r["error"] == r["actual"] - r["mean"],
        "CALIBRATION",
    )
    return sealed(
        dict(
            schema=VERSION,
            authority="NONE",
            report=report_pin,
            ack=ack_pin,
            original=ack["original_record_exact_digest"],
            evidence=ack["durable_evidence_id"],
            forecast=r["frozen"],
            measurement=r["measurement"],
            error=r["error"],
            model_training_performed=False,
            productive_apply_authorized=False,
        )
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("forecasts", "targets", "calibration", "tests", "n1")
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
        k: dict(v, check=report_pin if v["first_case"] == "06a" else None)
        for k, v in start.routes(raw).items()
    }
