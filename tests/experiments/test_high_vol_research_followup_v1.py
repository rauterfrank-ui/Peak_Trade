"""Research-only synthetic market pages and quotes through the actual execution owners."""

from dataclasses import replace
import hashlib
import json

import pandas as pd
import pytest

from src.experiments import canonical_reality_gap_store_v1 as gap
from src.experiments import research_quote_evidence_v1 as quote
from src.experiments.campaign_reality_gap_return_v1 import persist_gap_failure_v1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.high_vol_research_followup_v1 import reference_for_start
from src.experiments.canonical_regime_aware_evaluation_v1 import read_sl08_reference
from tests.experiments import test_canonical_native_research_session_v1 as native
from tests.experiments.test_canonical_native_research_session_v1 import measured_session


def independent_reference(at):
    end = pd.Timestamp(at)
    stamps = pd.date_range(end=end, periods=21, freq="min")
    rows = [
        [str(int(t.timestamp() * 1000) - 60000), "100", "102", "99", str(100 + i % 2), "1"]
        for i, t in enumerate(stamps)
    ]
    raw = json.dumps(dict(code="0", data=rows))
    page = dict(
        name="mark_p0000.json",
        path="/api/v5/market/history-mark-price-candles",
        params=dict(instId="ETH-USDT-SWAP", bar="1m"),
        sha256=hashlib.sha256(raw.encode()).hexdigest(),
        requested=at,
        received=at,
    )
    manifest = dict(
        schema="github_scheduled_okx_research_v1",
        instrument="ETH-USDT-SWAP",
        end=(end - pd.Timedelta(minutes=1)).isoformat(),
        pages=[page],
    )
    return dict(
        instrument="inst-eth-usdt-perp",
        source_class="TEST_ONLY_SYNTHETIC",
        manifest=manifest,
        pages=[dict(page=page, raw=raw)],
        end_close=at,
    )


def public_quote_case(base, unit, registered="2026-08-18T19:00:00Z"):
    loop = unit.research_loop_record
    memory = loop["experiment_record"]
    eid = memory["experiment_id"]
    plan = dict(
        metric=quote.METRIC,
        source=quote.URL,
        registered=registered,
        experiment_id=eid,
        identity_digest=memory["experiment_identity"]["identity_digest"],
        memory_digest=memory["integrity"]["content_sha256"],
        model_half_spread_bps=1,
        tolerance_bps=1,
    )
    stamp = (pd.Timestamp(registered) + pd.Timedelta(seconds=2)).isoformat().replace("+00:00", "Z")
    proof = dict(
        plan=plan,
        received=stamp,
        response_utf8=json.dumps(
            dict(
                code="0",
                data=[
                    dict(
                        instId="ETH-USDT-SWAP",
                        instType="SWAP",
                        ts=str(int(pd.Timestamp(stamp).timestamp() * 1000)),
                        bidPx="99",
                        askPx="101",
                    )
                ],
            )
        ),
    )
    refs = [
        dict(kind="EXPERIMENT_RECORD", ref=eid, digest=plan["memory_digest"]),
        dict(
            kind=gap.ARTIFACT_KIND_STORE_RELATIVE_REF,
            ref="observation.json",
            digest=digest_v1(proof),
        ),
    ]
    record = gap.build_canonical_reality_gap_record_v1(
        gap.CanonicalRealityGapRecordRequestV1(
            experiment_identity=memory["experiment_identity"],
            observed_surface=quote.SURFACE,
            metric_definitions=quote.METRIC,
            threshold_policy_digest=digest_v1(plan),
            gap_dimensions=[
                gap.RealityGapDimensionV1("spread", 1, quote.observed_bps(proof), 1, "bps")
            ],
            evidence_refs=refs,
            created_at=stamp,
            research_quote_evidence=proof,
        )
    )
    fid = persist_gap_failure_v1(base, loop, record, refs, stamp)
    failure = native.CanonicalFailureMemoryStoreV1(base / "failures").get(fid)
    return replace(unit, late_gaps=(record,), late_failures=(failure,))


def test_regime_proposal_to_start_and_sl08(tmp_path, measured_session):
    old, request, _, *_ = measured_session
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
        step = native._step(
            provider, replace(request, search_space=space, regime="high_vol"), archive
        )
        units.append(
            public_quote_case(tmp_path / str(slow), archive.get(step.artifact_id).next_meta_input)
        )
    request = replace(request, created_at="2026-08-18T20:01:00Z", regime="unstratified")
    provider = replace(provider, context=replace(ctx, created_at="2026-08-18T20:02:00Z"))
    ref = independent_reference(ctx.time_horizon["start"])

    def run(reference):
        return native._step(
            provider,
            request,
            archive,
            campaign_history=tuple(units),
            meta_created_at="2026-08-18T20:00:00Z",
            meta_policy=native.canonical_meta_learning_policy_v1(),
            regime_followup_inputs=dict(reference=reference),
        )

    assert run(None).status == "HELD_MISSING_MARK_REFERENCE"
    result = run(ref)
    assert result.status == "EXECUTED_AND_ARCHIVED"
    loop = archive.get(result.artifact_id).next_meta_input.research_loop_record
    eid = loop["selected_experiment_id"]
    body = read_sl08_reference(ctx.experiment_memory_store, eid)
    assert body["observation"]["label"] == "high"
    assert body["proposal_id"].startswith("f50236c3")
    assert result.execution.evidence["phase10_invocations"] == 1
    assert loop["reality_gap_record"] is None
    assert run(ref).artifact_id == result.artifact_id
    (receipt,) = [p for p in tmp_path.rglob("started.json") if p.parent.name == eid]
    assert read_v1(receipt)["regime_plan_digest"] == digest_v1(body)
    assert body["source_experiments"] == sorted(
        u.research_loop_record["selected_experiment_id"] for u in units
    )
    assert loop["robustness_evidence"]["aggregate_status"] == "BLOCKED"

    followup = public_quote_case(
        tmp_path / "followup",
        archive.get(result.artifact_id).next_meta_input,
        registered="2026-08-18T21:00:00Z",
    )
    returned = native.build_meta_learning_from_research_results_v1(
        [*units, followup],
        created_at="2026-08-18T22:00:00Z",
        policy=native.canonical_meta_learning_policy_v1(),
    )
    (binding,) = [b for b in returned["source_bindings"] if b["experiment_id"] == eid]
    assert list(binding["late_gap_ids"]) == [followup.late_gaps[0]["reality_gap_record_id"]]
    assert followup.late_gaps[0]["overall_disposition"] == body["predicted_disposition"]


def test_late_and_tampered_mark_pages():
    at = "2026-08-18T00:00:00Z"
    ref = independent_reference(at)
    ref["pages"][0]["page"]["received"] = "2026-08-18T00:00:02Z"
    args = dict(instrument=ref["instrument"], source_class=ref["source_class"], decision_time=at)
    assert reference_for_start(ref, **args)[1] == "REFERENCE_KNOWN_AFTER_DECISION"
    ref["pages"][0]["raw"] += " "
    with pytest.raises(ValueError, match="PAGE_MISMATCH"):
        reference_for_start(ref, **args)
