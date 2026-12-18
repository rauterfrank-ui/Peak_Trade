"""I24. Clocks, semantic reconstruction and observed effect at research consumers."""

from dataclasses import replace
import hashlib
import json
import math
from statistics import stdev

import pytest

from scripts.ops import verify_regime_evaluation_i24_v1 as audit
from src.experiments import canonical_regime_aware_evaluation_v1 as sl
from src.experiments import canonical_research_prepared_execution_v1 as journal
from src.experiments import high_vol_research_followup_v1 as start
from src.experiments import eth_mark_second_forecast_v1 as forecast
from src.experiments import double_play_regime_v1 as paper
from tests.experiments import test_canonical_regime_aware_evaluation_v1 as fixture
from tests.experiments import test_canonical_meta_learning_v1 as meta
from tests.experiments import test_high_vol_research_followup_v1 as high
from tests.experiments.test_canonical_native_research_session_v1 import measured_session  # noqa: F401
from tests.ops import test_double_play_regime_v1 as dp

AT = "2026-08-18T00:00:00Z"
build = sl.build_canonical_regime_aware_evaluation_v1
validate = sl.validate_canonical_regime_aware_evaluation_v1
plain = sl.canonical_record_payload


def reseal(record):
    record.pop("integrity")
    record.pop("evaluation_identity")
    record["evaluation_identity"] = sl.derive_regime_aware_evaluation_identity_v1(record)
    record["integrity"] = {"content_sha256": sl.compute_content_sha256(record)}
    return record


@pytest.mark.parametrize("family", sl.REQUIRED_REGIME_FAMILIES)
def test_every_family_keeps_its_label_metrics_and_clock(family):
    samples = list(fixture._slices())
    index = next(i for i, s in enumerate(samples) if s.family == family)
    samples[index] = replace(samples[index], return_value=-0.08, fee_drag=-0.001, sample_size=17)
    record = build(fixture._request(regime_slices=samples))
    sample = next(s for s in record["regime_slices"] if s["family"] == family)
    assert (
        sample["return"] == -0.08 and sample["fee_drag"] == -0.001 and sample["sample_size"] == 17
    )
    assert sample["research_regime"] == samples[index].label
    with pytest.raises(sl.RegimeAwareEvaluationError, match="required regime families"):
        build(fixture._request(regime_slices=samples[:index] + samples[index + 1 :]))
    samples[index] = replace(samples[index], label_as_of="2026-08-17T12:00:00.000000001Z")
    with pytest.raises(sl.RegimeAwareEvaluationError, match="lookahead"):
        build(fixture._request(regime_slices=samples))


@pytest.mark.parametrize(
    "name",
    [
        "return_value",
        "sharpe",
        "drawdown",
        "turnover",
        "fee_drag",
        "slippage",
        "failure_rate",
        "sample_size",
    ],
)
@pytest.mark.parametrize("value", [None, True, math.nan])
def test_no_implicit_or_nonfinite_metrics(name, value):
    a, *rest = fixture._slices()
    with pytest.raises(sl.RegimeAwareEvaluationError):
        build(fixture._request(regime_slices=[replace(a, **{name: value}), *rest]))


@pytest.mark.parametrize("stage", sl.REQUIRED_ATTRIBUTION_STAGES)
def test_every_stage_rechecks_identity_and_time(stage):
    record = plain(build(fixture._request()))
    row = next(r for r in record["core_logic_attribution"] if r["stage"] == stage)
    row["identity_digest"] = "e" * 64
    with pytest.raises(sl.RegimeAwareEvaluationError):
        validate(reseal(record))
    stages = [
        replace(s, decision_as_of="2026-08-17T22:00:00.000000001Z") if s.stage == stage else s
        for s in fixture._attribution()
    ]
    with pytest.raises(sl.RegimeAwareEvaluationError, match="lookahead"):
        build(fixture._request(core_logic_attribution=stages))


@pytest.mark.parametrize(
    "fault",
    [
        "future",
        "quality",
        "alias",
        "rule",
        "mapping",
        "order",
        "right",
        "legacy_ref",
        "type",
        "late_slice",
    ],
)
def test_digest_alone_cannot_validate_an_evaluation(fault):
    row = plain(build(fixture._request()))
    quality = next(q for q in row["bull_bear_decision_quality"] if q["quality"] == "CORRECT")
    if fault == "future":
        quality["evaluation_as_of"] = "2026-08-17T22:00:00.000000001Z"
    if fault == "quality":
        quality["quality"] = "INCORRECT"
    if fault == "alias":
        row["regime_slices"][0]["research_regime"] = "foreign"
    if fault == "rule":
        row["mapping_contract"]["mappings"][0]["runtime_label"] = False
    if fault == "mapping":
        row["mapping_contract"]["extra"] = "silent_identity"
    if fault == "order":
        row["regime_slices"].reverse()
    if fault == "right":
        row["can_submit_order"] = True
    if fault == "legacy_ref":
        row["evidence_refs"].append(dict(row["evidence_refs"][0], ref="e" * 64))
    if fault == "type":
        row["regime_slices"][0]["return"] = 1
    if fault == "late_slice":
        row["regime_slices"][0]["decision_as_of"] = "2026-08-17T22:00:00.000000001Z"
    with pytest.raises(sl.RegimeAwareEvaluationError):
        validate(reseal(row))


@pytest.mark.parametrize("at", ["2026-02-31T12:00:00Z", "2026-08-17T21:59:59.999999999Z"])
def test_report_cannot_anticipate_quality(at):
    with pytest.raises(sl.RegimeAwareEvaluationError):
        build(fixture._request(created_at=at))


@pytest.mark.parametrize("path", ["a//b", "./x", "../x", "~/x", "C:/tmp", "a\x00b"])
def test_artifacts_stay_relative(path):
    req = fixture._request()
    with pytest.raises(sl.RegimeAwareEvaluationError):
        build(
            replace(
                req,
                evidence_refs=[
                    *req.evidence_refs,
                    dict(kind="STORE_RELATIVE", ref=path, digest="a" * 64),
                ],
            )
        )


def observe(ref, at=AT):
    return start.reference_for_start(
        ref, instrument=ref["instrument"], source_class=ref["source_class"], decision_time=at
    )


@pytest.mark.parametrize(
    "fault",
    [
        "instrument",
        "source_class",
        "requested",
        "received",
        "decision",
        "duplicate_page",
        "duplicate_key",
        "ts",
        "price",
        "open",
        "missing",
    ],
)
def test_reference_does_not_infer_missing_mark_or_clock(fault):
    ref = high.independent_reference(AT)
    item = ref["pages"][0]
    page = item["page"]
    data = json.loads(item["raw"])["data"]
    if fault == "instrument":
        ref["instrument"] = "BTC-USDT-SWAP"
    if fault == "source_class":
        ref["source_class"] = "LIVE"
    if fault in ("requested", "received"):
        page[fault] = "NaT"
    if fault == "duplicate_page":
        ref["manifest"]["pages"].append(page)
    if fault == "ts":
        data[0][0] = float(data[0][0]) + 0.5
    if fault == "price":
        data[0][4] = True
    if fault == "open":
        data[0][-1] = "0"
    if fault == "missing":
        data.pop()
    raw = json.dumps(dict(data=data, code="0"))
    if fault == "duplicate_key":
        raw = raw.replace('"data":', '"data":[],"data":')
    item["raw"] = raw
    page["sha256"] = hashlib.sha256(raw.encode()).hexdigest()
    with pytest.raises(ValueError):
        observe(ref, "NaT" if fault == "decision" else AT)


def test_one_point_uses_twenty_returns_and_latest_known_close():
    ref = high.independent_reference(AT)
    obs, reason = observe(ref)
    assert reason is None
    expected = stdev([math.log(101 / 100), math.log(100 / 101)] * 10) * math.sqrt(365 * 24 * 60)
    assert obs["annualized_volatility"] == pytest.approx(expected)
    assert obs["label"] == "high" and obs["research_label"] == "high_vol"
    assert observe(ref, "2026-08-18T00:01:00Z")[0] is not None
    assert observe(ref, "2026-08-18T00:01:00.000000001Z")[1] == "REFERENCE_STALE_AT_DECISION"
    ref["pages"][0]["page"]["received"] = "2026-08-18T00:00:00.000000001Z"
    assert observe(ref)[1] == "REFERENCE_KNOWN_AFTER_DECISION"


def test_recurrence_names_only_contributing_experiments():
    ids = [meta._identity(seed=i) for i in (61, 62, 63)]
    failures = [
        meta._failure(i, failure_class="REJECTED_REGIME_CONCENTRATION", regime="high_vol")
        for i in ids[:2]
    ]
    result = meta.build_canonical_meta_learning_v1(
        meta._request(identities=ids, failure_records=failures)
    )
    q = meta._question(result, meta.QUESTION_REGIME_RECURRING_FAILURE_MODES)
    (finding,) = q["findings"]
    assert q["comparable_sample_size"] == 3
    assert finding["occurrence_count"] == 2
    assert sorted(finding["experiment_ids"]) == sorted(f["experiment_id"] for f in failures)
    assert start.recurring_high_vol(result) is None


def test_recovery_rechecks_physical_reference(measured_session, tmp_path):
    native = high.native
    old, request, *_ = measured_session
    ctx = replace(
        old.context,
        observed_surface="UNOBSERVED",
        gap_dimensions=(),
        allow_unmeasured_reality_gap=True,
        experiment_memory_store=native.CanonicalExperimentMemoryStoreV1(tmp_path / "memory"),
        failure_memory_store=native.CanonicalFailureMemoryStoreV1(tmp_path / "failures"),
        reality_gap_store=native.CanonicalRealityGapStoreV1(tmp_path / "gaps"),
    )
    provider = replace(old, context=ctx, measurement_observer=None)
    archive = native.NativeResearchExecutionArchiveV1(tmp_path / "archive")
    units = []
    for slow in (50, 75, 100):
        space = native.SearchSpaceV1(
            "native.session.v1",
            (
                native.SearchAxisV1("fast_window", (10,)),
                native.SearchAxisV1("slow_window", (slow,)),
            ),
        )
        first = native._step(
            provider, replace(request, search_space=space, regime="high_vol"), archive
        )
        units.append(
            high.public_quote_case(
                tmp_path / str(slow), archive.get(first.artifact_id).next_meta_input
            )
        )
    provider = replace(provider, context=replace(ctx, created_at="2026-08-18T20:02:00Z"))
    ref = high.independent_reference(ctx.time_horizon["start"])

    def run():
        return native._step(
            provider,
            replace(request, created_at="2026-08-18T20:01:00Z", regime="unstratified"),
            archive,
            campaign_history=tuple(units),
            meta_created_at="2026-08-18T20:00:00Z",
            meta_policy=native.canonical_meta_learning_policy_v1(),
            regime_followup_inputs=dict(reference=ref),
        )

    item = ref["pages"][0]
    original = item["raw"]
    item["raw"] = original.replace('"101"', '"100"')
    item["page"]["sha256"] = hashlib.sha256(item["raw"].encode()).hexdigest()
    assert run().status == "HELD_OBSERVED_REGIME_OTHER"
    item["raw"] = original
    item["page"]["sha256"] = hashlib.sha256(original.encode()).hexdigest()
    result = run()
    loop = archive.get(result.artifact_id).next_meta_input.research_loop_record
    eid = loop["selected_experiment_id"]
    assert loop["robustness_evidence"]["regime"] == "high_vol"
    assert loop["experiment_record"]["regime_results"]["start_high_vol"] == 1
    path = tmp_path / "memory" / "sl08" / eid / "high-vol.json"
    original_bytes = path.read_bytes()
    path.unlink()
    with pytest.raises(journal.ResearchRecoveryError, match="REGIME_PLAN_ARCHIVE"):
        run()
    path.write_bytes(original_bytes)
    assert run().artifact_id == result.artifact_id
    body = journal.read_v1(path)
    path.unlink()
    journal.publish_v1(path, dict(body, decision_as_of=AT))
    with pytest.raises(journal.ResearchRecoveryError, match="REGIME_PLAN_ARCHIVE"):
        run()


def test_paper_clock_and_boolean_switch_are_exact():
    r = dp.row()
    with pytest.raises(ValueError, match="CLOCK"):
        paper.before(dict(r, mark_received="1970-01-01T00:01:04.000000001Z"))
    with pytest.raises(ValueError, match="ACTION"):
        paper.decision(dict(r, L10_reset=1), paper.before(r))


def test_historical_reader_allows_only_separate_code_provenance(monkeypatch):
    old = dict(source=dict(audit.paper.ORIGINAL, archive="original"), sessions=[1])
    pin = audit.digest(old)
    monkeypatch.setattr(audit.paper, "STEP19", pin)
    fresh = dict(old, source=dict(audit.paper.sources(), archive="original"))
    audit.paper.verify_replay(old, fresh, pin)
    for altered in (
        dict(fresh, sessions=[2]),
        dict(fresh, sessions=[True]),
        dict(fresh, source=dict(fresh["source"], archive="other")),
        dict(fresh, source=dict(fresh["source"], contract="unknown")),
    ):
        with pytest.raises(ValueError, match="READBACK"):
            audit.paper.verify_replay(old, altered, pin)


@pytest.mark.parametrize("bad", ["duplicate", "backward", "boolean", "float"])
def test_two_mark_forecast_needs_fresh_events(bad):
    window = forecast.ForecastWindow(
        dict(forecast_rule=forecast.RULE, experiment_id="test"), "attempt"
    )
    for ordinal, ts in enumerate(
        ["1000", {"duplicate": "1000", "backward": "999", "boolean": True, "float": 1000.5}[bad]]
    ):
        data = dict(instId="ETH-USDT-SWAP", instType="SWAP", markPx="100", ts=ts)
        raw = json.dumps(dict(arg=dict(instId=data["instId"], channel="mark-price"), data=[data]))
        if ordinal:
            with pytest.raises(ValueError):
                window.observe(ordinal, dict(raw=raw, utc=AT))
        else:
            window.observe(ordinal, dict(raw=raw, utc=AT))


def test_distinct_failure_classes_sharing_a_target_are_not_a_gap():
    identities = [meta._identity(seed=x) for x in (61, 62, 63)]
    failures = [
        meta._failure(i, failure_class=kind)
        for i in identities[:2]
        for kind in ("REJECTED_REGIME_CONCENTRATION", "REJECTED_OVERFIT")
    ]
    result = meta.build_canonical_meta_learning_v1(
        meta._request(identities, failure_records=failures)
    )
    q = meta._question(result, meta.QUESTION_REGIME_RECURRING_FAILURE_MODES)
    assert (
        len(q["research_proposals"]) == 2
        and len({p["proposal_id"] for p in q["research_proposals"]}) == 1
    )
    assert start.recurring_high_vol(result) is None


@pytest.mark.parametrize(
    "seal,verdict",
    [
        ("1970-01-01T00:00:02.999999999Z", "CORRECT"),
        ("1970-01-01T00:00:03Z", "LATE"),
        ("1970-01-01T00:00:02.000000000Z", "invalid"),
    ],
)
def test_forecast_uses_persisted_signal_clock_and_own_attempt(tmp_path, seal, verdict):
    plan = dict(forecast_rule=forecast.RULE, experiment_id="test")
    window = forecast.ForecastWindow(plan, "one")
    folder = tmp_path / "attempts" / "one"
    rows = []
    refs = []
    for i, stamp in enumerate([1000, 1500, 2000, 3000]):
        data = dict(instId="ETH-USDT-SWAP", instType="SWAP", markPx=str(100 + i), ts=str(stamp))
        raw = json.dumps(dict(arg=dict(instId=data["instId"], channel="mark-price"), data=[data]))
        utc = f"1970-01-01T00:00:{stamp // 1000:02}.{stamp % 1000:03}000001Z"
        rows.append(dict(raw=raw, utc=utc))
        event = window.observe(i, rows[-1])
        if event:
            key, body = event
            for suffix, value in [
                (".json", body),
                (".seal.json", dict(forecast=key, persisted=seal)),
            ]:
                path = folder / "forecasts" / (key + suffix)
                journal.publish_v1(path, value)
                refs.append(
                    dict(ref=path.relative_to(tmp_path).as_posix(), digest=journal.digest_v1(value))
                )
    journal.publish_v1(folder / "capture.json", dict(rows=rows))

    def read(cutoff="1970-01-01T00:00:04Z"):
        return forecast.evaluate_from_memory(
            tmp_path, tmp_path, dict(artifacts=refs, created_at=cutoff), plan, "one", []
        )

    if verdict == "invalid":
        with pytest.raises(ValueError, match="persistence"):
            read()
    else:
        (outcome,) = read()
        assert outcome["status"] == verdict
        assert outcome["core_decision_id"] is None
        assert (outcome["quality"] is None) == (verdict == "LATE")
        with pytest.raises(ValueError, match="target after SL02"):
            read("1970-01-01T00:00:03Z")
    refs.pop()
    with pytest.raises(ValueError, match="missing from SL02"):
        read()
