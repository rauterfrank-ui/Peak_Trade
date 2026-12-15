"""Original producer fixtures, no network, operator services or scheduled dispatch."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from tests.ops.test_admit_scheduled_learning_v1 import case as case
from scripts.ops import paper_episode_learning_handoff_v1 as paper
from scripts.ops import prepare_scheduled_learning_v1 as review
from src.experiments import scheduled_core_learning_v1 as core
from src.learning.deterministic_decision_outcome_v0.current_decision_learning_binding_v1 import (
    records_index_from_sequence_v1,
    resolve_current_double_play_decision_bundle_v1,
)
from tests.learning.test_ddo_double_play_producer_input_evidence_capture_v1 import (
    _capture_with_decorator,
    _enter_input,
    _input_records,
)


@pytest.fixture
def shadow():
    return captured_decision()


def captured_decision():
    _, capture = _capture_with_decorator(_enter_input())
    event = _input_records(capture)[0]
    records = records_index_from_sequence_v1(tuple(capture.captured_records))
    ref = event["decision_event_ref"]
    bundle = resolve_current_double_play_decision_bundle_v1(
        records_by_id=records, decision_event_ref=ref
    )
    b = dict(
        slot=1,
        surface="SHADOW",
        review_key="4" * 64,
        decision=ref,
        session="scheduled-12-s1",
        instrument=bundle.instrument_id,
        native="ETH-USDT-SWAP",
        source_digest="a" * 64,
        measurement=dict(decision_at=records[ref]["event_time_utc"]),
        observed_at="2025-09-08T18:00:02Z",
        known_at="2025-09-08T18:00:03Z",
        authority="NONE",
        provenance="d" * 64,
    )
    receipt = dict(
        shadow_decision=dict(
            decision_event_ref=ref,
            session_id=b["session"],
            canonical_instrument_id=b["instrument"],
            venue_instrument_id=b["native"],
            decision_semantic_digest=bundle.semantic_digest,
            decision_input_digest=bundle.input_digest,
        ),
        exact_content_digest=b["source_digest"],
        market_observation=dict(
            measurement=dict(
                log_return=0.005,
                n_bars=2,
                horizon_start_time_utc="2025-09-08T16:00:00Z",
                evaluation_time_utc="2025-09-08T18:00:00Z",
            )
        ),
    )
    return b, records, bundle, receipt


def store(tmp_path, shadow, *, created="2025-09-08T18:00:04Z", config="c", revision="1"):
    b = shadow[0]
    evidence = dict(
        outcome_semantic_class="SHADOW_COUNTERFACTUAL",
        evaluation_horizon="N_BARS",
        content_hash=core.digest_v1(b),
        decision_event_ref=b["decision"],
    )
    packet = dict(binding=b, learning_evidence=evidence, authority="NONE")
    case = SimpleNamespace(
        surface=b["surface"],
        decision_ref=b["decision"],
        config_hash=config * 64,
        provenance_digest=b["provenance"],
        code_sha="d" * 64,
    )
    code = core.sl01.CanonicalCodeProvenanceV1(revision * 40, "CLEAN")
    return (
        core.record_core_observation(
            tmp_path, packet, case, code, *core.shadow_observation(*shadow), now=lambda: created
        ),
        evidence,
        core.digest_v1(packet),
    )


@pytest.mark.parametrize(
    ("value", "reason"), [(0.002, "CORRECT"), (-0.02, "INCORRECT"), (0, "FLAT_MARK_WINDOW")]
)
def test_real_ddo_projection_independent_return_and_resume(tmp_path, shadow, value, reason):
    shadow[-1]["market_observation"]["measurement"]["log_return"] = value
    work = tmp_path.resolve() / shadow[0]["session"] / shadow[0]["review_key"] / "research"
    ref, evidence, admission = store(work, shadow)
    report = core.read_core_observation(work, ref, evidence, admission)
    assert report["predicted_class"] == "bull" and report["direction_status"] == reason
    assert bool(report["bull_bear_decision_quality"]) == bool(value)
    assert report["authority"] == "NONE" and report["action"] == "HOLD"
    assert report["mapping_contract"]["mapping_mode"] == "DOCUMENTED_SEPARATION"
    stages = report["core_logic_attribution"]
    assert tuple(s["stage"] for s in stages) == core.sl08.REQUIRED_ATTRIBUTION_STAGES
    assert all(s["attribution_class"] == "NOT_ATTRIBUTABLE" for s in stages)
    assert report["missing_stages"] == ["STATE_SWITCH", "ECONOMIC_OUTCOME"]
    assert len(report["missing_regime_families"]) == 10
    assert store(work, shadow) == (ref, evidence, admission)
    path = work / "core" / "intake.json"
    path.unlink()
    core.publish_v1(path, dict(report, action="APPLY"))
    with pytest.raises(ValueError, match="READBACK"):
        core.read_core_observation(work, ref, evidence, admission)
    with pytest.raises(ValueError, match="IMMUTABLE_CONFLICT"):
        store(work, shadow)


def test_no_guess_from_traded_side_or_ambiguous_assessments(shadow):
    original, _ = core.shadow_observation(*shadow)
    c = original["composition"]
    c["bull_assessment_ref"]["status"] = "candidate"
    assert core._direction(c) is None
    c["bull_assessment_ref"]["status"] = "confirmed"
    c["bear_assessment_ref"]["status"] = "confirmed"
    assert core._direction(c) is None
    c["bull_assessment_ref"]["status"] = "observe"
    assert core._direction(c) == "bear"
    c["bear_assessment_ref"]["side"] = "long"
    with pytest.raises(ValueError, match="DIRECTION_BINDING"):
        core._direction(c)


@pytest.mark.parametrize(
    "fault",
    ["future_input", "tamper", "instrument", "early_return", "unavailable", "wrong_session"],
)
def test_wrong_decision_or_time_fails_before_storage(tmp_path, shadow, fault):
    b, records, bundle, receipt = shadow
    row = records[bundle.input_evidence_ref]
    if fault == "future_input":
        row["event_time_utc"] = "2025-09-08T16:00:00.000000001Z"
    if fault == "tamper":
        row["producer_input_fields"]["composition_result"]["selected_side"] = "wrong"
    if fault == "instrument":
        b["instrument"] = "OTHER"
    if fault == "early_return":
        receipt["market_observation"]["measurement"]["horizon_start_time_utc"] = (
            "2025-09-08T15:59:59Z"
        )
    if fault == "unavailable":
        b["known_at"] = "2025-09-08T18:00:01Z"
    if fault == "wrong_session":
        b["session"] = "scheduled-11-s1"
    with pytest.raises(ValueError, match="SCHEDULED_CORE_"):
        store(tmp_path.resolve(), shadow)
    assert not list(tmp_path.iterdir())


@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize("slot", [2, 5])
def test_native_paper_archive_has_original_gates_and_keeps_funding_separate(
    tmp_path, monkeypatch, capsys, slot
):
    if slot == 2:
        from tests.ops import test_slot2_paper_v1 as host

        host.test_slot2_alone_from_published_n5_through_paper_host(
            tmp_path, monkeypatch, capsys, "funding-handoff-long"
        )
    else:
        from tests.ops import test_slot5_paper_v1 as host

        host.test_independent_slot5_booking_funding_resume_reversal(
            tmp_path, monkeypatch, capsys, -1, False, False, False
        )
    root = tmp_path.resolve() / "paper" / "ake-session"
    manifest = (root / "MANIFEST.sha256").read_bytes()
    episode = review.closed_paper_episode_ids_v1(root)[0]
    m = review.read_paper_episode_outcome_v1(
        root, episode, expected_lane_id=f"LANE_{slot}", include_decision_evidence=True
    )
    opening = m["fill_bindings"][0]
    b = dict(
        session=m["session_id"],
        decision=opening["decision_id"],
        instrument=m["instrument_id"],
        native=m["venue_native_id"],
        source_digest=m["outcome_digest"],
        measurement=dict(decision_at=opening["decision_observed_at_utc"]),
        observed_at=m["observed_at_utc"],
        known_at=m["observed_at_utc"],
    )
    original, outcome = core.paper_observation(b, m, paper)
    assert original["parent"]["decision_id"] == b["decision"]
    assert original["entry"]["decision_outcome"] == opening["decision_outcome"]
    assert outcome["funding_pnl"] == m["funding_pnl"]
    assert outcome["simulated_net_pnl"] == m["simulated_net_pnl"]
    assessment = core._assessment(
        dict(binding=b, original=original, outcome=outcome),
        dict.fromkeys([*core.sl08.STAGE_DIGEST_FIELDS.values(), "cost_model_digest"], "a" * 64),
    )
    assert assessment["bull_bear_decision_quality"] is None
    assert assessment["direction_status"] == "INDEPENDENT_MARK_WINDOW_REQUIRED"
    assert (root / "MANIFEST.sha256").read_bytes() == manifest
    changed = deepcopy(m)
    changed["simulated_net_pnl"] = "999"
    with pytest.raises(ValueError, match="ACCOUNTING"):
        core.paper_observation(b, changed, paper)


def _trial(root, event, created, **options):
    b = event[0]
    work = root / b["session"] / b["review_key"] / "research"
    result = store(work, event, created=created, **options)
    core.publish_v1(
        work.parent / "admitted.json",
        dict(binding=b, learning_evidence=result[1], authority="NONE"),
    )
    return work, result, core.read_core_observation(work, *result)


@pytest.mark.parametrize(
    "difference",
    ["match", "late", "native", "flat", "opposite", "new_revision", "new_config", "other_slot"],
)
def test_previous_trial_changes_only_the_available_information_set(
    tmp_path, monkeypatch, shadow, difference
):
    from tests.learning import test_ddo_double_play_producer_input_evidence_capture_v1 as producer

    root = tmp_path.resolve()
    if difference == "flat":
        shadow[-1]["market_observation"]["measurement"]["log_return"] = 0
    if difference == "native":
        shadow[0]["native"] = shadow[-1]["shadow_decision"]["venue_instrument_id"] = "ETH-OTHER"
    if difference == "opposite":
        shadow[-1]["market_observation"]["measurement"]["log_return"] = -0.01
    if difference == "other_slot":
        shadow[0]["slot"] = 4
        shadow[0]["session"] = shadow[-1]["shadow_decision"]["session_id"] = "scheduled-12-s4"
    w1, previous, first = _trial(
        root,
        shadow,
        "2025-09-09T16:00:00Z" if difference == "late" else "2025-09-08T19:00:00Z",
        revision="2" if difference == "new_revision" else "1",
        config="a" if difference == "new_config" else "c",
    )
    assert first["direction_history"]["hit_rate"] is None
    monkeypatch.setattr(producer, "EVENT_UNIX", producer.EVENT_UNIX + 86400)
    second = captured_decision()
    b, _, _, receipt = second
    b.update(
        session="scheduled-13-s1",
        source_digest="9" * 64,
        observed_at="2025-09-09T18:00:02Z",
        known_at="2025-09-09T18:00:03Z",
    )
    receipt["shadow_decision"]["session_id"] = b["session"]
    receipt["exact_content_digest"] = b["source_digest"]
    receipt["market_observation"]["measurement"].update(
        horizon_start_time_utc="2025-09-09T16:00:00Z", evaluation_time_utc="2025-09-09T18:00:00Z"
    )
    w2, result, report = _trial(root, second, "2025-09-09T18:01:00Z")
    history = report["direction_history"]
    assert report["direction_status"] == "CORRECT" and report["action"] == "HOLD"
    if difference in ("match", "opposite"):
        assert history["sample_size"] == 1
        assert history["hit_rate"] == int(difference == "match")
        assert history["previous"][0]["experiment_id"] == previous[0]["experiment_id"]
        path = w1 / "core" / "observation.json"
        earlier = core.read_v1(path)
        path.unlink()
        core.publish_v1(path, dict(earlier, outcome=dict(earlier["outcome"], log_return=-0.5)))
        with pytest.raises(ValueError, match="PRIOR_MEMORY"):
            core.read_core_observation(w2, *result)
    else:
        assert history["sample_size"] == 0 and history["hit_rate"] is None


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_original_is_persisted_before_ma_history_and_rechecked_on_resume(case, monkeypatch, slot):
    from tests.ops import test_scheduled_learning_research_v1 as existing

    intake = existing.intake
    row, root = existing.prepare(slot, monkeypatch)
    work = root / "research"
    calls = []

    def missing_history(*args):
        calls.append(True)
        raise ValueError("MISSING_MARKET_HISTORY")

    monkeypatch.setattr(existing.research, "_dataset", missing_history)

    def run():
        return intake._slot(existing.inputs.RUN, slot, row, research=True)[0]

    assert run()["status"] == "BLOCKED"
    data = core.read_v1(work / "core" / "observation.json")
    report = core.read_v1(work / "core" / "intake.json")
    assert data["binding"]["slot"] == slot and report["authority"] == "NONE"
    assert (
        report["status"] == "INSUFFICIENT_EVIDENCE"
        and report["direction_status"] == "NO_UNIQUE_CONFIRMED_DIRECTION"
    )
    assert not (work / "jobs").exists() and not (work / "chain.json").exists()
    before = existing.inputs.hashes(root)
    assert run()["status"] == "BLOCKED" and before == existing.inputs.hashes(root)
    path = work / "core" / "observation.json"
    path.unlink()
    core.publish_v1(path, dict(data, authority="FAKE"))
    assert run()["status"] == "BLOCKED"
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("funding", "fees", "net", "expected"),
    [
        ("-0.8", "0.3", "-0.1", "EXECUTION_COST_EFFECT"),
        ("-1.1", "0.1", "-0.2", "NOT_ATTRIBUTABLE"),
        ("0.2", "0.3", "0.9", "NOT_ATTRIBUTABLE"),
    ],
)
def test_booked_cost_effect_only_at_fixed_fills_and_funding(funding, fees, net, expected):
    at = "2026-09-01T10:00:00Z"
    b = dict(
        session="scheduled-11-s2",
        decision="decision",
        instrument="I",
        native="N",
        source_digest="a" * 64,
        measurement=dict(decision_at=at),
        observed_at="2026-09-01T11:00:00Z",
        known_at="2026-09-01T11:01:00Z",
    )
    m = dict(
        session_id=b["session"],
        instrument_id="I",
        venue_native_id="N",
        outcome_digest=b["source_digest"],
        fill_bindings=[dict(decision_id="decision", decision_observed_at_utc=at)],
        realized_pnl="1",
        fees=fees,
        funding_pnl=funding,
        currency="USD",
        slippage_already_reflected_in_fill_prices="0.5",
        simulated_net_pnl=net,
    )
    original, outcome = core.paper_observation(b, m, paper)
    assessment = core._assessment(
        dict(binding=b, original=original, outcome=outcome),
        dict.fromkeys([*core.sl08.STAGE_DIGEST_FIELDS.values(), "cost_model_digest"], "a" * 64),
    )
    *upstream, economic = assessment["core_logic_attribution"]
    assert all(r["attribution_class"] == "NOT_ATTRIBUTABLE" for r in upstream)
    assert economic["attribution_class"] == expected
    assert assessment["bull_bear_decision_quality"] is None
