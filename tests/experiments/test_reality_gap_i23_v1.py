"""I23. Follow original gap inputs through the store, failure memory and next consumer."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import localcontext
import math

import pytest

from src.experiments import campaign_reality_gap_return_v1 as campaign
from src.experiments import canonical_automated_offline_research_loop_v1 as loop
from src.experiments import canonical_reality_gap_store_v1 as sl
from src.experiments import canonical_reality_gap_store_persist_v1 as disk
from src.experiments import canonical_research_prepared_execution_v1 as journal
from src.experiments import canonical_research_result_to_meta_input_v1 as binding
from src.experiments import research_public_spread_return_v1 as public
from src.experiments import research_quote_evidence_v1 as quote
from tests.experiments import test_canonical_reality_gap_store_v1 as fixture
from tests.experiments import test_canonical_automated_offline_research_loop_v1 as research
from tests.experiments import test_canonical_research_result_to_meta_input_v1 as results
from tests.experiments import test_canonical_meta_learning_v1 as meta
from tests.experiments import test_research_quote_evidence_v1 as ticker
from tests.experiments import test_high_vol_research_followup_v1 as high
from tests.experiments.test_canonical_native_research_session_v1 import measured_session  # noqa: F401
from tests.learning.test_learning_research_chain_readback_v1 import measured_chain, _reseal  # noqa: F401
from tests.learning.test_offline_ddo_research_cycle_v1 import offline_cycle  # noqa: F401

build = sl.build_canonical_reality_gap_record_v1
plain = sl.canonical_record_payload
run = loop.run_canonical_automated_offline_research_loop_v1


def seal_gap(row):
    row.pop("integrity")
    row.pop("reality_gap_record_id")
    row["reality_gap_record_id"] = sl.derive_reality_gap_record_id_v1(row)
    row["integrity"] = dict(content_sha256=sl.compute_content_sha256(row))
    return row


@pytest.mark.parametrize(
    "name,unit",
    [
        ("fee", "ratio"),
        ("slippage", "bps"),
        ("funding", "bps"),
        ("fill", "ratio"),
        ("latency", "ms"),
        ("spread", "bps"),
        ("pnl", "USD"),
    ],
)
@pytest.mark.parametrize(
    "expected,observed,reject",
    [
        (0.1, 0.4, False),
        (0.4, 0.1, False),
        (0.1, math.nextafter(0.4, 1), True),
        (math.nextafter(0.4, 1), 0.1, True),
        (0.1, 0.1, False),
    ],
)
def test_signed_gaps_have_an_inclusive_decimal_boundary(
    tmp_path, name, unit, expected, observed, reject
):
    with localcontext() as context:
        context.prec = 2
        record = build(
            fixture._request(
                gap_dimensions=[sl.RealityGapDimensionV1(name, expected, observed, 0.3, unit)]
            )
        )
    store = disk.CanonicalRealityGapStoreV1(tmp_path)
    store.append(record)
    cold = disk.CanonicalRealityGapStoreV1(tmp_path).get(record["reality_gap_record_id"])
    (row,) = cold["dimension_results"]
    assert row["unit"] == unit and row["abs_delta"] == abs(row["delta"])
    if not reject and expected != observed:
        assert row["abs_delta"] == 0.3
    assert (row["delta"] < 0) == (observed < expected)
    assert (cold["failed_gate"] == "REALITY_GAP_GATE") == reject
    assert (cold["overall_disposition"] == "REJECTED_REALITY_GAP") == reject
    if name in ("fee", "slippage", "funding"):
        assert row["identity_digest"] == cold["experiment_identity"][name + "_model_digest"]
    else:
        assert "identity_digest" not in row


@pytest.mark.parametrize(
    "args",
    [
        dict(created_at="2026-02-29T12:00:00Z"),
        dict(created_at="2026-01-01T24:00:00Z"),
        *[
            dict(gap_dimensions=[fixture._dimension(**kw)])
            for kw in [
                dict(expected=True),
                dict(observed="1"),
                dict(expected=10**400),
                dict(observed=2**53 + 1),
                dict(expected=1e308, observed=-1e308),
                dict(name="fill", observed=1.1),
                dict(name="latency", observed=-1),
                dict(name="spread", expected=-1),
            ]
        ],
        dict(gap_dimensions=[fixture._dimension(), fixture._dimension()]),
    ],
)
def test_unusable_inputs_never_form_a_gap(args):
    with pytest.raises(sl.RealityGapValidationError):
        build(fixture._request(**args))


@pytest.mark.parametrize(
    "fault", ["delta", "abs_delta", "ref", "permission", "integrity", "unexpected"]
)
def test_resealed_data_is_not_the_original_measurement(fault):
    row = plain(
        build(fixture._request(gap_dimensions=[fixture._dimension(observed=0.0, expected=0.0)]))
    )
    if fault in ("delta", "abs_delta"):
        row["dimension_results"][0][fault] = False
    elif fault == "ref":
        row["evidence_refs"].append(dict(kind="EXPERIMENT_RECORD", ref="a" * 64, digest="b" * 64))
    elif fault == "permission":
        row["nested"] = {"learning_can_submit_order": True}
    elif fault == "unexpected":
        row["productive_apply_authorized"] = True
    seal_gap(row)
    if fault == "integrity":
        row["integrity"]["extra"] = True
    with pytest.raises(sl.RealityGapValidationError):
        sl.validate_canonical_reality_gap_record_v1(row)


def test_concurrent_first_append_is_idempotent_and_canonical(tmp_path):
    record = build(fixture._request())
    key = record["reality_gap_record_id"]

    def append(_):
        return disk.CanonicalRealityGapStoreV1(tmp_path).append(record)

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert all(result == record for result in pool.map(append, range(16)))
    store = disk.CanonicalRealityGapStoreV1(tmp_path)
    assert store.list_records() == [record]
    path = tmp_path / key / disk.RECORD_FILENAME
    raw = path.read_bytes()
    path.write_bytes(b'{"created_at":"duplicate",' + raw[1:])
    with pytest.raises(sl.RealityGapValidationError, match="noncanonical"):
        store.append(record)
    assert path.read_bytes() != raw


@pytest.mark.parametrize("link", ["root", "directory", "record"])
def test_link_aliases_cannot_replace_the_owner(tmp_path, link):
    root = tmp_path / "store"
    store = disk.CanonicalRealityGapStoreV1(root)
    record = store.append(build(fixture._request()))
    key = record["reality_gap_record_id"]
    original = {"root": root, "directory": root / key, "record": root / key / disk.RECORD_FILENAME}[
        link
    ]
    other = original.rename(original.with_name(".alternate"))
    original.symlink_to(other)
    for check in (lambda: store.get(key), lambda: store.append(record), store.list_records):
        with pytest.raises(sl.RealityGapValidationError):
            check()


@pytest.mark.parametrize(
    "args",
    [
        dict(gap_dimensions=[research._dimension(threshold=-1)]),
        dict(gap_dimensions=None, allow_unmeasured_reality_gap=True),
        dict(observed_surface="UNOBSERVED"),
        dict(threshold_policy_digest="bad"),
        dict(gap_dimensions=(), allow_unmeasured_reality_gap="yes"),
    ],
)
def test_invalid_gap_leaves_all_owners_empty(tmp_path, args):
    with pytest.raises(ValueError):
        run(
            research._request(
                experiment_memory_store=research.CanonicalExperimentMemoryStoreV1(
                    tmp_path / "memory"
                ),
                reality_gap_store=disk.CanonicalRealityGapStoreV1(tmp_path / "gaps"),
                failure_memory_store=campaign.CanonicalFailureMemoryStoreV1(tmp_path / "failures"),
                **args,
            )
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "fault", ["detail", "status", "persist", "parent", "metric", "measurement", "missing"]
)
def test_readback_recomputes_gate_and_binds_parent_storage_and_identity(fault):
    source = research._request()
    if fault == "missing":
        source = replace(
            source,
            gap_dimensions=(),
            allow_unmeasured_reality_gap=True,
            observed_surface="UNOBSERVED",
        )
    row = plain(run(source))
    step = next(i for i in row["step_results"] if i["step_id"] == loop.STEP_REALITY_GAP)
    gap = row["reality_gap_record"]
    if fault in ("detail", "missing"):
        step["detail"] = "REJECTED_REALITY_GAP"
    elif fault == "status":
        step["status"] = "FAILED"
        row["overall_status"] = loop.LOOP_FAILED
    elif fault == "persist":
        row["persist"]["reality_gap_record_id"] = "b" * 64
    else:
        if fault == "parent":
            gap["evidence_refs"][0]["digest"] = "c" * 64
        elif fault == "metric":
            gap["metric_definitions"] = "other"
        else:
            gap["threshold_policy_digest"] = "f" * 64
        seal_gap(gap)
        if fault != "measurement":
            row["research_metadata"]["reality_gap_record_id"] = gap["reality_gap_record_id"]
    row.pop("integrity")
    row["loop_identity"] = loop.derive_loop_identity_v1(row)
    row["integrity"] = dict(content_sha256=sl.compute_content_sha256(row))
    with pytest.raises(ValueError, match="reality gap"):
        loop.validate_canonical_automated_offline_research_loop_v1(row)


def test_prepared_trial_cannot_change_observed_value_after_start(measured_session, tmp_path):
    provider, _, archive, *_ = measured_session
    ctx = provider.context
    step = next(journal.journal_root_v1(ctx).glob("*/prepared.json")).parent
    path = tmp_path / step.name
    journal.publish_v1(path / "started.json", journal.read_v1(step / "started.json"))
    prepared = journal.read_v1(step / "prepared.json")
    prepared["request"]["fields"]["gap_dimensions"][0]["fields"]["observed"] = 0.01
    journal.publish_v1(path / "prepared.json", prepared)
    with pytest.raises(journal.ResearchRecoveryError, match="PREPARED_GAP_CONFLICT"):
        journal.finish_prepared_v1(path, archive, ctx)
    assert not (path / "ack.json").exists()


@pytest.mark.parametrize(
    "values",
    [dict(ts=1001.8), dict(ts=True), dict(bidPx=True), dict(askPx="1_00"), dict(ts="1001.0")],
)
def test_public_quote_does_not_coerce_bad_prices_or_clocks(values):
    with pytest.raises(ValueError):
        quote.observed_bps(ticker.proof(**values))


def test_quote_has_one_book_and_precise_registration_window():
    proof = ticker.proof()
    proof["received"] = "1970-01-01T00:01:01.000000001Z"
    with pytest.raises(ValueError, match="REGISTERED_MINUTE"):
        quote.observed_bps(proof)
    proof["plan"]["registered"] = "1970-01-01T00:00:01.000000001Z"
    assert quote.observed_bps(proof) == 1
    proof["response_utf8"] = proof["response_utf8"].replace('"askPx":', '"askPx":"8","askPx":')
    with pytest.raises(ValueError, match="DUPLICATE_KEY"):
        quote.observed_bps(proof)


def test_gap_cannot_predate_its_meta_parent():
    req = meta._request()
    old = meta._gap(req.units[0].experiment_identity, created_at="2026-08-18T11:59:59.999999999Z")
    with pytest.raises(ValueError, match="parent identity or time"):
        meta.build_canonical_meta_learning_v1(replace(req, reality_gap_records=(old,)))


def test_public_gap_requires_original_memory_and_exact_failure(tmp_path):
    unit, _ = results._source()
    enriched = high.public_quote_case(tmp_path, unit, registered="2026-08-18T15:40:00Z")
    (record,) = enriched.late_gaps
    proof = plain(record["research_quote_evidence"])
    for field in ("memory_digest", "registered"):
        bad = plain(proof)
        bad["plan"][field] = "a" * 64 if field == "memory_digest" else "2026-08-18T14:00:00Z"
        with pytest.raises(ValueError, match="ORIGINAL_MEMORY"):
            public.spread_unit_v1(public.EvaluationReceiptArchiveV1(tmp_path), unit, bad)
    assert not (tmp_path / "gaps").exists()
    journal.publish_v1(tmp_path / "observation.json", proof)
    actual = public.spread_unit_v1(public.EvaluationReceiptArchiveV1(tmp_path), unit, proof)
    assert actual.late_gaps == enriched.late_gaps
    assert actual.late_failures == enriched.late_failures
    assert results._analyze([actual])["meta_learning_record"]["input_lineage"][
        "reality_gap_record_ids"
    ] == [record["reality_gap_record_id"]]
    for altered in (replace(actual, late_failures=()), replace(actual, late_gaps=())):
        with pytest.raises(
            binding.ResearchResultMetaBindingError, match="late_observation.failure"
        ):
            binding._bind_unit(altered)
    for field in ("tolerance_bps", "model_half_spread_bps"):
        mutated = plain(record)
        plan = mutated["research_quote_evidence"]["plan"]
        plan[field] = True
        mutated["threshold_policy_digest"] = journal.digest_v1(plan)
        mutated["evidence_refs"][1]["digest"] = journal.digest_v1(
            mutated["research_quote_evidence"]
        )
        with pytest.raises(sl.RealityGapValidationError, match="RESEARCH_QUOTE"):
            sl.validate_canonical_reality_gap_record_v1(seal_gap(mutated))


def _measured_pair(measured_chain):
    root, run, key = measured_chain
    archive = campaign.NativeResearchExecutionArchiveV1(run / "native-archive")
    result = journal.read_v1(run / "result.json")
    plan = dict(learning_digest=key, profiles={})
    # Synthetic owner inputs only. No venue or actual Live observation.
    dimensions = dict(
        profiles={},
        observed_surface="LIVE",
        source_data_known_at_utc="2026-01-01T00:00:00+00:00",
        metric_definitions="test_only_return_v1",
        threshold_policy_digest="a" * 64,
    )
    for role, artifact, value in [
        ("reference", result["first_artifact_id"], 0.0),
        ("candidate", result["next_artifact_id"], -0.02),
    ]:
        execution, receipt = archive._read_packet(artifact)
        plan["profiles"][role] = dict(
            packet=artifact,
            experiment_id=receipt["experiment_id"],
            parameters=dict(receipt["parameters"]),
        )
        dimensions["profiles"][role] = dict(
            packet=artifact,
            gap_dimensions=[
                dict(name="pnl", unit="ratio", expected=0.0, observed=value, threshold=0.01)
            ],
        )
    dimensions["observed_plan_digest"] = journal.digest_v1(plan)
    return root, plan, dimensions, execution.next_meta_input


def test_pair_readback_reconstructs_roles_clock_and_source(measured_chain):
    root, plan, dimensions, source = _measured_pair(measured_chain)
    with pytest.raises(ValueError, match="TEST_MODE_EVIDENCE_EXCLUDED"):
        campaign.publish_gap_return_v1(
            root, plan, dict(dimensions, schema_version="i17_reality_gap_inputs.v1")
        )
    with pytest.raises(ValueError, match="FUTURE_OBSERVATION"):
        campaign.publish_gap_return_v1(
            root, plan, dict(dimensions, source_data_known_at_utc="2099-01-01T00:00:00Z")
        )
    assert not (root / "late-observations").exists()
    token = campaign.publish_gap_return_v1(root, plan, dimensions)
    assert campaign.publish_gap_return_v1(root, plan, dimensions) == token
    base = root / "late-observations" / token

    def read():
        return campaign.with_returns_v1(source, root, [token])

    enriched = read()
    assert len(enriched.late_gaps) == len(enriched.late_failures) == 1
    for name in ("plan", "ready", "received"):
        path = base / (name + ".json")
        before = journal.read_v1(path)
        changed = plain(before)
        if name == "plan":
            changed["profiles"]["candidate"]["packet"] = "a" * 64
        elif name == "received":
            changed["at"] = "2099-01-01T00:00:00Z"
        else:
            changed["records"].pop()
        _reseal(path, changed)
        with pytest.raises(ValueError):
            read()
        _reseal(path, before)
    assert read() == enriched


@pytest.mark.parametrize("fault", ["drift", "missing_failure"])
def test_continuation_checks_bound_gap_before_measuring(measured_session, tmp_path, fault):
    from tests.experiments import test_research_preflight_recovery_v1 as recovery
    from src.experiments.canonical_native_research_session_v1 import NativeResearchSessionError

    provider, request, archive, seen = recovery._isolated(
        measured_session, tmp_path, gap=0.01 if fault == "drift" else 0.02
    )
    recovery._step(provider, request, archive)
    ctx = replace(provider.context, created_at="2026-08-19T18:00:00Z")
    if fault == "drift":
        ctx = replace(
            ctx, gap_dimensions=tuple(replace(g, observed=0.0105) for g in ctx.gap_dimensions)
        )
        error, code = journal.ResearchRecoveryError, "RESEARCH_REUSE_GAP_CONFLICT"
    else:
        (tmp_path / "failures").rename(tmp_path / "removed")
        error, code = NativeResearchSessionError, "UNPAIRED_REALITY_GAP_FAILURE"
    with pytest.raises(error, match=code):
        recovery._step(
            replace(provider, context=ctx),
            replace(request, created_at="2026-08-19T17:00:00Z"),
            archive,
        )
    assert len(seen) == 1


def test_late_gap_does_not_arrive_a_nanosecond_early(tmp_path):
    from datetime import datetime, timezone

    path = tmp_path / "late-observations" / "entry" / "ready.json"
    journal.publish_v1(
        path,
        dict(
            learning_digest="case",
            received="2026-01-01T00:00:00Z",
            available_at_utc="2026-01-01T00:00:00.000000001Z",
        ),
    )
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert not campaign.known_returns_v1(tmp_path, {"case"}, now)
    assert campaign.known_returns_v1(tmp_path, {"case"}, now.replace(microsecond=1)) == ["entry"]


@pytest.mark.parametrize("stop", ["first", "ready"])
def test_late_pair_is_eligible_only_at_first_complete_publication(
    measured_chain, monkeypatch, stop
):
    from datetime import datetime, timezone, timedelta
    from src.experiments import learning_research_chain_readback_v1 as chain

    root, plan, dimensions, source = _measured_pair(measured_chain)
    key = plan["learning_digest"]
    token = journal.digest_v1(dimensions)
    base = root / "late-observations" / token
    now = datetime(2026, 12, 26, tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return now

    monkeypatch.setattr(campaign, "datetime", Clock)

    def interrupt(*args, **kwargs):
        raise OSError("STOP")

    def publish(path, body):
        if path.name == "ready.json":
            interrupt()
        journal.publish_v1(path, body)

    with monkeypatch.context() as errors:
        if stop == "first":
            errors.setattr(campaign.CanonicalRealityGapStoreV1, "append", interrupt)
        else:
            errors.setattr(campaign, "publish_v1", publish)
        with pytest.raises(OSError, match="STOP"):
            campaign.publish_gap_return_v1(root, plan, dimensions)
    assert not (base / "ready.json").exists()
    cutoff = now + timedelta(hours=1)
    assert not campaign.known_returns_v1(root, [key], cutoff)
    now += timedelta(days=1)
    assert campaign.publish_gap_return_v1(root, plan, dimensions) == token
    assert not campaign.known_returns_v1(root, [key], cutoff)
    assert not campaign.known_returns_v1(root, [key], now - timedelta(microseconds=1))
    assert campaign.known_returns_v1(root, [key], now) == [token]
    ready = journal.read_v1(base / "ready.json")
    assert ready["received"] == journal.read_v1(base / "received.json")["at"]
    assert ready["available_at_utc"] == "2026-12-27T00:00:00Z"
    job = dict(
        history=[dict(learning_digest=key)],
        meta_digests=[key],
        gap_returns=[token],
        profile=dict(campaign_meta="2026-12-26T01:00:00Z"),
    )
    with pytest.raises(ValueError, match="GAP_RETURN_CUTOFF"):
        chain._inputs(campaign.EvaluationReceiptArchiveV1(root), job, {})
    now += timedelta(days=1)
    assert campaign.publish_gap_return_v1(root, plan, dimensions) == token
    assert journal.read_v1(base / "ready.json") == ready
    assert len(campaign.with_returns_v1(source, root, [token]).late_gaps) == 1
    bad = dict(ready, available_at_utc="2026-12-25T23:59:59Z")
    _reseal(base / "ready.json", bad)
    with pytest.raises(ValueError, match="COMPLETION_BEFORE_RECEIPT"):
        campaign.known_returns_v1(root, [key], now)
    with pytest.raises(ValueError, match="COMPLETION_BEFORE_RECEIPT"):
        campaign.with_returns_v1(source, root, [token])
    legacy = dict(ready)
    del legacy["available_at_utc"]
    _reseal(base / "ready.json", legacy)
    assert not campaign.known_returns_v1(root, [key], now)
    assert len(campaign.with_returns_v1(source, root, [token]).late_gaps) == 1
    assert campaign.publish_gap_return_v1(root, plan, dimensions) == token
    assert journal.read_v1(base / "ready.json") == legacy


def test_return_identity_distinguishes_new_tapes_from_changed_receipts(measured_chain):
    from datetime import datetime, timezone
    from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
        offline_test_intake_v1,
    )

    root, plan, dimensions, source = _measured_pair(measured_chain)
    dimensions.update(
        schema_version="i17_reality_gap_inputs.v1",
        observed_surface="SHADOW",
        observed_market_sequence_sha256="b" * 64,
        observed_receipt_digest="c" * 64,
    )
    retry = dict(dimensions, observed_receipt_digest="d" * 64, observed_measurement_digest="c" * 64)
    key = plan["learning_digest"]
    with offline_test_intake_v1("SHADOW"):
        original = campaign.publish_gap_return_v1(root, plan, dimensions)
        assert campaign.publish_gap_return_v1(root, plan, retry) == original
        with pytest.raises(ValueError, match="OBSERVATION_CONFLICT"):
            campaign.publish_gap_return_v1(
                root, plan, dict(dimensions, observed_receipt_digest="e" * 64)
            )
        assert campaign.known_returns_v1(root, [key], datetime.now(timezone.utc)) == [original]
        other = dict(
            dimensions, observed_market_sequence_sha256="f" * 64, observed_receipt_digest="a" * 64
        )
        new_key = campaign.publish_gap_return_v1(root, plan, other)
        assert original != new_key
        assert len(campaign.with_returns_v1(source, root, [original, new_key]).late_gaps) == 2

        # A previously written duplicate must not enter either a new selection
        # or a frozen list, even if its raw receipt differs.
        duplicate = journal.digest_v1(retry)
        old = root / "late-observations" / original
        copy = root / "late-observations" / duplicate
        journal.publish_v1(copy / "dimensions.json", retry)
        journal.publish_v1(copy / "ready.json", journal.read_v1(old / "ready.json"))
        with pytest.raises(ValueError, match="DUPLICATE_OBSERVATION"):
            campaign.known_returns_v1(root, [key], datetime.now(timezone.utc))
        with pytest.raises(ValueError, match="DUPLICATE_OBSERVATION"):
            campaign.with_returns_v1(source, root, [original, duplicate])
