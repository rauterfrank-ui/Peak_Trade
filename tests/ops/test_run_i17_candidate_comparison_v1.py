"""The hourly MA input and the I17 decision epoch have separate clocks."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
from dataclasses import replace
from math import ceil

import pandas as pd
import pytest

from scripts.ops import run_i17_candidate_comparison_v1 as comparison
from scripts.ops import run_research_candidate_shadow_v1 as forward
from scripts.ops.primary_evidence_retention_v0 import write_manifest_sha256
from scripts.ops.run_i17_candidate_comparison_v1 import _compare, _strategy_binding
from src.backtest.strategy_signal_suitability_agreement_adapter_v1 import (
    normalize_strategy_signal_to_suitability_agreement_material_v1,
)
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
)
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    CANONICAL_INSTRUMENT_ID,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.bundle_verifier_v1 import (
    verify_wallclock_evidence_bundle_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.candidate_observation_v1 import (
    I17CandidateHostObservationV1,
    candidate_plan_component_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.eea_public_md_transport_v1 import (
    EeaPublicMdTransportV1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.session_runtime_v1 import (
    WallclockRuntimeConfigV1,
    WallclockSessionRuntimeV1,
)
from src.ops.integrated_paper_shadow_productive_authorization_issuance_and_real_network_execution_v1.productive_preregistration_producer_v1 import (
    build_productive_preregistration_dict_v1,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2 import (
    hardening_cycle_bridge_v2,
    wallclock_hardening_binding_v2,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.hardening_cycle_bridge_v2 import (
    HardenedBridgeSessionStateV2,
    I17OfflineCandidateInputV2,
    run_hardened_bridge_cycle_v2,
)
from src.strategies.registry import build_registry_snapshot
from src.strategies.suitability_registry_adapter_v1 import build_suitability_registry_from_snapshot
from tests.governance.test_canonical_order_intent_v1 import _instrument, _intent
from tests.ops.test_integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
    FakeClock,
    NOW,
    REPO_ROOT,
    SHA,
    _fake_ticker_fetcher,
    _load_wallclock_go,
    _load_wallclock_prereg,
    _material,
    _replace_cycle_rows_and_reseal,
    _write_v2_auth,
)
from trading.market_state.distinct_market_observation_acceptor_v1 import (
    InstrumentObservationKeyV1,
    ObservationCandidateV1,
    evaluate_distinct_market_observation_v1,
    initial_observation_acceptance_state_v1,
)


def _pair_and_candles():
    profiles = {}
    for role, slow, digest in (("reference", 30, "a"), ("candidate", 40, "b")):
        params = {"fast_window": 10, "slow_window": slow}
        profiles[role] = {
            "packet": digest * 64,
            "parameters": params,
            "config": {
                "economic_evaluation_v1": {
                    "strategy_id": "ma_crossover",
                    "strategy_version": "v1",
                    "strategy_params": params,
                }
            },
        }
    plan = {
        "instrument_id": CANONICAL_INSTRUMENT_ID,
        "strategy_id": "ma_crossover",
        "strategy_version": "v1",
        "profiles": profiles,
    }
    times = pd.date_range(end="2026-11-14T19:00:00Z", periods=70, freq="h")
    closes = [1800.0 + item for item in range(len(times))]
    bars = pd.DataFrame(
        {"open": closes, "high": closes, "low": closes, "close": closes, "volume": 1.0}, index=times
    )
    return plan, bars


def test_same_final_hour_prefix_binds_two_real_i17_epochs():
    plan, bars = _pair_and_candles()
    rows = []
    for sequence, time in enumerate(("2026-11-14T17:59:59+00:00", "2026-11-14T18:00:01+00:00"), 1):
        now = datetime.fromisoformat(time).timestamp()
        rows.append(
            (
                now,
                {
                    "sequence": sequence,
                    "event_ts_unix": now - 0.1,
                    "receive_ts_unix": now - 0.02,
                    "mid_price": 1800.0 + sequence,
                },
                f"original-{sequence}",
            )
        )
    now, repeated, decision_id = rows[-1]
    rows.append(
        (now + 1.0, dict(repeated, sequence=3, receive_ts_unix=now + 0.1), decision_id + "-repeat")
    )
    cycles = _compare(plan, rows, bars, identifier="1" * 64)
    assert [cycle["last_candle_close_utc"] for cycle in cycles] == [
        "2026-11-14T17:00:00+00:00",
        "2026-11-14T18:00:00+00:00",
        "2026-11-14T18:00:00+00:00",
    ]
    for epoch, cycle in enumerate(cycles, 1):
        for role, arm in cycle["arms"].items():
            material = arm["material"]
            assert material["trading_epoch"] == epoch
            assert arm["market_observation_epoch"] == min(epoch, 2)
            assert arm["market_observation_classification"] == (
                "distinct" if epoch < 3 else "transport_only_duplicate"
            )
            assert material["instrument_id"] == CANONICAL_INSTRUMENT_ID
            assert arm["artifact_digest"] == plan["profiles"][role]["packet"]
            assert "simulated_economics" not in arm
            prefix = bars.loc[: cycle["last_candle_close_utc"]]
            binding = _strategy_binding(plan, plan["profiles"][role], prefix)
            assert material["strategy_signal_digest"] == binding.provenance.strategy_signal_digest
            assert material["cycle_signal_value"] == int(binding.signals.iloc[-1])


def _capture_last(bars, requested_at, received_at):
    query = comparison._last_query(
        CANONICAL_INSTRUMENT_ID, datetime.fromisoformat(requested_at).timestamp()
    )
    rows = [
        [
            str(int((time - comparison.HOUR).timestamp()) * 1000),
            *[str(row[field]) for field in ("open", "high", "low", "close")],
            "1",
            str(row["volume"]),
            "1",
            "1",
        ]
        for time, row in bars.iterrows()
    ]
    raw = json.dumps({"code": "0", "data": rows}).encode()
    return {
        "host": comparison.PUBLIC_HTTP_HOST,
        "endpoint": comparison.LAST_ENDPOINT,
        "query": query,
        "requested_at_utc": requested_at,
        "received_at_utc": received_at,
        "raw_sha256": sha256(raw).hexdigest(),
        "raw_hex": raw.hex(),
    }


def _decision_time_inputs():
    plan, bars = _pair_and_candles()
    plan.update(
        schema_version=comparison.PLAN_SCHEMA,
        authority="NONE",
        mode="PROSPECTIVE_PUBLIC_DATA_OFFLINE_REPLAY",
        candidate_known_at_utc="2026-11-14T16:10:00+00:00",
        parent_data_known_at_utc="2026-11-14T16:00:00+00:00",
        registered_at_utc="2026-11-14T16:55:00+00:00",
        start_utc="2026-11-14T17:00:00+00:00",
        end_utc="2026-11-14T19:00:00+00:00",
    )
    bars = bars.iloc[:-1].copy()
    prices = [1900.0 - n for n in range(len(bars))]
    prices[-1] += 175.0  # Crosses MA 30, stays under MA 40.
    for field in ("open", "high", "low", "close"):
        bars[field] = prices
    rows = []
    for index, second in enumerate(("17:59:59", "18:00:01", "18:00:03"), 1):
        decided = datetime.fromisoformat(f"2026-11-14T{second}+00:00").timestamp()
        rows.append(
            (
                decided,
                {
                    "sequence": index,
                    "event_ts_unix": decided - 0.1,
                    "receive_ts_unix": decided - 0.02,
                    "mid_price": 1800.0 + index,
                },
                f"decision-{index}",
            )
        )
    archive = {
        "schema_version": comparison.DECISION_TIME_LAST_SCHEMA,
        "plan_digest": digest_v1(plan),
        "original_i17_manifest_sha256": "1" * 64,
        "captures": [
            _capture_last(bars.iloc[:-1], "2026-11-14T17:00:05+00:00", "2026-11-14T17:00:06+00:00"),
            _capture_last(bars.iloc[1:], "2026-11-14T18:00:02+00:00", "2026-11-14T18:00:03+00:00"),
        ],
    }
    return plan, rows, archive


def test_i17_preflight_uses_new_hour_only_after_receive_and_replays_same_proof(
    tmp_path, monkeypatch
):
    plan, rows, archive = _decision_time_inputs()
    monkeypatch.setattr(
        comparison, "_read_i17", lambda *_: (archive["original_i17_manifest_sha256"], rows)
    )
    received_material = []
    run_replay = hardening_cycle_bridge_v2.run_integrated_offline_trading_logic_replay_v1

    def record_replay(inputs):
        received_material.append(inputs.strategy_suitability_agreement_material)
        return run_replay(inputs)

    monkeypatch.setattr(
        hardening_cycle_bridge_v2, "run_integrated_offline_trading_logic_replay_v1", record_replay
    )
    workspace = EvaluationReceiptArchiveV1(tmp_path / "preflight")
    args = dict(
        plan=plan,
        evidence_root=tmp_path / "i17",
        code_sha="2" * 40,
        decision_time_archive=archive,
    )
    result = comparison.compare_v1(workspace, **args)
    assert result["scope"] == "I17_DECISION_TIME_OFFLINE_PREFLIGHT"
    assert result["authority"] == "NONE"
    assert result["different_strategy_states"] == 1
    first, before_receive, on_receive = result["cycles"]
    assert first["last_candle_close_utc"] == before_receive["last_candle_close_utc"]
    for cycle, capture in zip(result["cycles"], (0, 0, 1), strict=True):
        source = archive["captures"][capture]
        assert cycle["last_candle_input"] == {
            "received_at_utc": source["received_at_utc"],
            "source_capture_digest": digest_v1(source),
        }
    assert before_receive["last_candle_close_utc"] == "2026-11-14T17:00:00+00:00"
    assert on_receive["last_candle_close_utc"] == "2026-11-14T18:00:00+00:00"
    for role, expected_states in (("reference", (0, 0, 1)), ("candidate", (0, 0, 0))):
        arm_rows = [cycle["arms"][role] for cycle in result["cycles"]]
        assert all(arm["artifact_digest"] == plan["profiles"][role]["packet"] for arm in arm_rows)
        assert tuple(arm["material"]["cycle_signal_value"] for arm in arm_rows) == expected_states
        assert [arm["material"]["trading_epoch"] for arm in arm_rows] == [1, 2, 3]
    assert (
        on_receive["arms"]["reference"]["material"]["strategy_params_digest"]
        != on_receive["arms"]["candidate"]["material"]["strategy_params_digest"]
    )
    assert [material.cycle_signal_value for material in received_material] == [0, 0, 0, 0, 1, 0]
    assert [material.material_digest for material in received_material] == [
        cycle["arms"][role]["material"]["material_digest"]
        for cycle in result["cycles"]
        for role in ("reference", "candidate")
    ]
    assert comparison.compare_v1(workspace, **args, verify=True) == result


def test_i17_preflight_rejects_missing_available_input_before_first_decision():
    plan, rows, archive = _decision_time_inputs()
    archive["captures"].pop(0)
    snapshots = comparison._decision_time_last_snapshots(
        plan, rows, archive, manifest_sha=archive["original_i17_manifest_sha256"]
    )
    with pytest.raises(ValueError, match="I17_DECISION_TIME_LAST_NOT_YET_AVAILABLE"):
        _compare(plan, rows, None, identifier="1" * 64, decision_time_last=snapshots)


def test_i17_preflight_requires_profiles_bound_before_the_observed_window():
    plan, rows, archive = _decision_time_inputs()
    plan["registered_at_utc"] = plan["start_utc"]
    archive["plan_digest"] = digest_v1(plan)
    with pytest.raises(ValueError, match="I17_DECISION_TIME_WINDOW_OR_PLAN_MISMATCH"):
        comparison._decision_time_last_snapshots(
            plan, rows, archive, manifest_sha=archive["original_i17_manifest_sha256"]
        )


def test_i17_preflight_rejects_revised_finalized_warmup():
    plan, rows, archive = _decision_time_inputs()
    latest = archive["captures"][-1]
    payload = json.loads(bytes.fromhex(latest["raw_hex"]))
    payload["data"][0][1:5] = ["2000.0"] * 4
    raw = json.dumps(payload).encode()
    latest.update(raw_hex=raw.hex(), raw_sha256=sha256(raw).hexdigest())
    with pytest.raises(ValueError, match="I17_DECISION_TIME_LAST_PREFIX_CHANGED"):
        comparison._decision_time_last_snapshots(
            plan, rows, archive, manifest_sha=archive["original_i17_manifest_sha256"]
        )


def test_i17_last_capture_preserves_transport_time_and_binds_the_sealed_scope(
    tmp_path, monkeypatch
):
    plan, rows, source = _decision_time_inputs()
    evidence_root = tmp_path / "i17"
    evidence_root.mkdir()
    prereg = build_productive_preregistration_dict_v1(
        session_id="i17-capture-fixture",
        expected_repository_sha="2" * 40,
        planned_duration_seconds=7200,
        earliest_start=datetime.fromisoformat(plan["start_utc"]).timestamp(),
        expires_at=datetime.fromisoformat(plan["end_utc"]).timestamp(),
        evidence_root=str(evidence_root),
        operator_identity="fixture-operator",
        approval_identity="fixture-approval",
        confirm_token="synthetic-token",
    )
    scope = comparison.parse_preregistration_contract_v1(prereg).scope_digest()
    files = {"prereg.json": json.dumps(prereg).encode(), "scope_digest.txt": scope.encode()}
    for name, raw in files.items():
        (evidence_root / name).write_bytes(raw)
    manifest = "".join(
        f"{sha256(raw).hexdigest()}  {name}\n" for name, raw in files.items()
    ).encode()
    (evidence_root / "evidence_manifest.sha256").write_bytes(manifest)
    manifest_sha = sha256(manifest).hexdigest()
    monkeypatch.setattr(comparison, "_read_i17", lambda *_: (manifest_sha, rows))

    journal = EvaluationReceiptArchiveV1(tmp_path / "journal")
    calls = []
    for saved in source["captures"]:
        now = datetime.fromisoformat(saved["requested_at_utc"])

        def fetch(path, query):
            nonlocal now
            assert path == comparison.LAST_ENDPOINT
            assert query == saved["query"]
            calls.append(query["after"])
            now = datetime.fromisoformat(saved["received_at_utc"])
            return bytes.fromhex(saved["raw_hex"])

        args = dict(plan=plan, scope_digest=scope, fetch=fetch, clock=lambda: now)
        assert comparison.capture_decision_time_last_v1(journal, **args) == saved
        assert comparison.capture_decision_time_last_v1(journal, **args) == saved

    assert len(calls) == 2
    result = comparison.seal_decision_time_last_v1(journal, plan=plan, evidence_root=evidence_root)
    assert (
        comparison.seal_decision_time_last_v1(journal, plan=plan, evidence_root=evidence_root)
        == result
    )
    archive = comparison.read_v1(result)
    assert archive["original_i17_scope_digest"] == scope
    assert archive["original_i17_manifest_sha256"] == manifest_sha
    assert archive["plan_digest"] == digest_v1(plan)
    assert archive["captures"] == source["captures"]

    workspace = EvaluationReceiptArchiveV1(tmp_path / "comparison")
    preflight_args = dict(plan=plan, evidence_root=evidence_root, code_sha="2" * 40)
    wrong_scope = {**archive, "original_i17_scope_digest": "b" * 64}
    with pytest.raises(ValueError, match="I17_DECISION_TIME_ORIGINAL_SCOPE_MISMATCH"):
        comparison.compare_v1(workspace, **preflight_args, decision_time_archive=wrong_scope)
    assert not (workspace.root / "result.json").exists()
    proof = comparison.compare_v1(workspace, **preflight_args, decision_time_archive=archive)
    assert proof["original_i17_scope_digest"] == scope
    assert proof["different_strategy_states"] == 1


def test_i17_last_capture_rejects_receipt_after_the_planned_window(tmp_path):
    plan, _, source = _decision_time_inputs()
    now = datetime.fromisoformat(source["captures"][-1]["requested_at_utc"])
    journal = EvaluationReceiptArchiveV1(tmp_path / "journal")

    def fetch(*_):
        nonlocal now
        now = datetime.fromisoformat(plan["end_utc"])
        return bytes.fromhex(source["captures"][-1]["raw_hex"])

    with pytest.raises(ValueError, match="I17_DECISION_TIME_CAPTURE_CLOCK_INVALID"):
        comparison.capture_decision_time_last_v1(
            journal, plan=plan, scope_digest="a" * 64, fetch=fetch, clock=lambda: now
        )
    assert not list(journal.root.rglob("*.json"))


@pytest.mark.parametrize("case", ("compared", "simulated_fill", "wrong_plan", "no_initial_last"))
def test_i17_host_binds_both_profiles_to_one_observation_in_the_real_cycle(
    tmp_path, monkeypatch, capsys, case
):
    monkeypatch.delenv("PEAK_TRADE_O7_LIVE_OHLCV_BRIDGE_ENABLED", raising=False)
    plan, bars = _pair_and_candles()
    boundary = ceil(NOW / 3600) * 3600

    def utc(at):
        return datetime.fromtimestamp(at, timezone.utc)

    plan.update(
        schema_version=comparison.PLAN_SCHEMA,
        authority="NONE",
        mode="PROSPECTIVE_PUBLIC_DATA_OFFLINE_REPLAY",
        candidate_known_at_utc=utc(boundary - 4000).isoformat(),
        parent_data_known_at_utc=utc(boundary - 4100).isoformat(),
        learning_digest="a" * 64,
        public_source={"index_id": "ETH-USD"},
        instrument_binding={
            "instrument_metadata": {
                "instId": CANONICAL_INSTRUMENT_ID,
                "ctType": "linear",
                "settleCcy": "USD",
                "ctVal": "0.001",
                "ctMult": "1",
                "lotSz": "1",
                "minSz": "1",
                "tickSz": "0.01",
                "lever": "50",
            }
        },
        registered_at_utc=utc(boundary - 3900).isoformat(),
        start_utc=utc(boundary - 3600).isoformat(),
        end_utc=utc(boundary + 3600).isoformat(),
    )
    prices = [1900.0 - n for n in range(len(bars))]
    prices[-1] += 175.0
    for field in ("open", "high", "low", "close"):
        bars[field] = prices
    bars.index = pd.date_range(end=utc(boundary), periods=len(bars), freq="h")
    journal = EvaluationReceiptArchiveV1(tmp_path / "last-journal")
    anchor = _load_wallclock_prereg()
    component = candidate_plan_component_v1(plan)
    if case == "wrong_plan":
        component = candidate_plan_component_v1({**plan, "case": case})
    prereg = replace(
        anchor, strategy_component_identities=(*anchor.strategy_component_identities, component)
    )
    go = replace(_load_wallclock_go(), scope_digest=prereg.scope_digest())
    token = _material()
    artifact = _write_v2_auth(tmp_path, prereg=prereg, token=token)

    def publish_last(frame, clock):
        expected = _capture_last(
            frame, utc(clock.time()).isoformat(), utc(clock.time() + 0.0625).isoformat()
        )

        def fetch_last(path, query):
            assert path == comparison.LAST_ENDPOINT and query == expected["query"]
            clock.sleep(0.0625)
            return bytes.fromhex(expected["raw_hex"])

        return comparison.capture_decision_time_last_v1(
            journal,
            plan=plan,
            scope_digest=prereg.scope_digest(),
            fetch=fetch_last,
            clock=lambda: utc(clock.time()),
        )

    if case == "simulated_fill":
        # Exercise the real simulation and archive writer with one test-only intent.
        def cycle_with_simulated_intent(state, **kwargs):
            candidate = kwargs["offline_candidate"]
            if (
                candidate is None
                or candidate.artifact_digest != plan["profiles"]["candidate"]["packet"]
                or state.cycle_index != 0
            ):
                return run_hardened_bridge_cycle_v2(state, **kwargs)
            with monkeypatch.context() as context:
                context.setattr(
                    hardening_cycle_bridge_v2,
                    "apply_hardening_v2_downstream_new_exposure_guard_v2",
                    lambda *args, **options: {
                        "intended_side": "BUY",
                        "intended_quantity": "1",
                        "intent_action": "ENTER_LONG",
                        "safety_blocked": False,
                        "reason_codes": [],
                    },
                )
                return run_hardened_bridge_cycle_v2(state, **kwargs)

        monkeypatch.setattr(
            wallclock_hardening_binding_v2,
            "run_hardened_bridge_cycle_v2",
            cycle_with_simulated_intent,
        )

    first = None
    if case in {"compared", "simulated_fill"}:
        first = publish_last(bars.iloc[:-1], FakeClock(wall=boundary - 1))
    latest = []
    clock = FakeClock(wall=boundary + (-0.125 if case == "simulated_fill" else 0.125))
    polls = 0

    def fetch_market(url, *args):
        nonlocal polls
        assert comparison.LAST_ENDPOINT not in url
        if "/market/ticker?" in url:
            polls += 1
            if polls == 2:
                latest.append(publish_last(bars.iloc[1:], clock))
        return _fake_ticker_fetcher(str(3500 + polls), clock=clock)(url, *args)

    root = tmp_path / "host"
    transport = EeaPublicMdTransportV1(fetcher=fetch_market, sleep=clock.sleep, environ={})
    runtime = WallclockSessionRuntimeV1(
        evidence_root=root,
        transport=transport,
        config=WallclockRuntimeConfigV1(
            max_cycles=3, poll_interval_seconds=0.25, min_quality_window_seconds=0
        ),
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=clock.sleep,
        repo_root=REPO_ROOT,
        candidate_observation=I17CandidateHostObservationV1(plan=plan, journal=journal),
    )
    result = runtime.run(
        prereg=prereg,
        go=go,
        confirm_token=token,
        artifact_path=artifact,
        expected_repository_sha=SHA,
        fingerprint_ledger_path=tmp_path / "fp.ledger",
    )
    if case == "wrong_plan":
        assert result.blockers == ["I17_CANDIDATE_HOST_PREREGISTRATION_MISMATCH"]
        assert not result.consumed and not result.network_opened and transport.fetch_count == 0
        assert not root.exists()
        return
    assert result.consumed and not result.orders_submitted
    assert verify_wallclock_evidence_bundle_v1(evidence_root=root).verified
    assert len(latest) == 1
    cycles = [
        json.loads(line) for line in (root / "bridge_cycle_ledger.jsonl").read_text().splitlines()
    ]
    assert len(cycles) == 3
    pairs = [cycle["i17_candidate_comparison"] for cycle in cycles]
    assert [pair["parent_decision_id"] for pair in pairs] == [row["decision_id"] for row in cycles]
    assert {pair["plan_digest"] for pair in pairs} == {digest_v1(plan)}
    assert {pair["original_i17_scope_digest"] for pair in pairs} == {prereg.scope_digest()}
    economics_workspace = EvaluationReceiptArchiveV1(tmp_path / "economics")
    economics_args = dict(plan=plan, evidence_root=root, code_sha="3" * 40)
    if case == "no_initial_last":
        with pytest.raises(ValueError, match="I17_HOST_PAIRED_OBSERVATION_INCOMPLETE"):
            comparison.measure_host_economics_v1(economics_workspace, **economics_args)
        assert not (economics_workspace.root / "host-economics.json").exists()
        assert {pair["status"] for pair in pairs} == {"FAILED"}
        assert {pair["reason"] for pair in pairs} == {"I17_DECISION_TIME_LAST_NOT_YET_AVAILABLE"}
        return
    assert {pair["status"] for pair in pairs} == {"COMPARED"}
    assert [pair["last_candle_close_utc"] for pair in pairs] == [
        utc(boundary - 3600).isoformat(),
        utc(boundary).isoformat(),
        utc(boundary).isoformat(),
    ]
    assert [pair["last_candle_input"]["source_capture_digest"] for pair in pairs] == [
        digest_v1(first),
        digest_v1(latest[0]),
        digest_v1(latest[0]),
    ]
    assert [pair["mark_sequence"] for pair in pairs] == [
        row["shadow_decision_timing"]["market_sequence"] for row in cycles
    ]
    for cycle, pair in zip(cycles, pairs, strict=True):
        timing = cycle["shadow_decision_timing"]
        assert pair["mark_event_ts_unix"] == timing["mark_event_ts_unix"]
        assert pair["mark_receive_ts_unix"] == timing["mark_receive_ts_unix"]
        assert (
            pair["last_candle_close_utc"]
            <= pair["last_candle_input"]["received_at_utc"]
            <= pair["decision_time_utc"]
        )
        assert (
            pair["arms"]["reference"]["market_observation_epoch"]
            == (pair["arms"]["candidate"]["market_observation_epoch"])
        )
        economics = []
        for role, arm in pair["arms"].items():
            recorded = arm["simulated_economics"]
            owner = runtime.candidate_observation.pair.states[role].cycle_ledger[
                arm["material"]["trading_epoch"] - 1
            ]
            action = recorded["intended_action"]
            assert recorded["execution_class"] == owner["execution_class"]
            assert recorded["cycle_id"] == owner["cycle_id"] == action["cycle_id"]
            assert action["decision_id"] == owner["decision_id"] != pair["parent_decision_id"]
            assert action["intent_id"] == owner["intent_id"]
            fill = recorded["fill"]
            assert fill == owner["fill"]
            assert recorded["portfolio_after"] == owner["portfolio_snapshot"]["state"]
            if case == "simulated_fill" and role == "candidate":
                assert recorded["portfolio_after"]["fill_count"] == 1
                assert (
                    recorded["portfolio_after"]["positions"][CANONICAL_INSTRUMENT_ID]["quantity"]
                    == "1"
                )
                if arm["material"]["trading_epoch"] == 1:
                    assert fill["decision_id"] == action["decision_id"]
                    assert fill["intent_id"] == action["intent_id"]
                    assert fill["side"] == "BUY"
                    assert fill["quantity"] == "1"
                else:
                    assert fill is None
            else:
                assert fill is None
                assert recorded["portfolio_after"]["positions"] == {}
                assert recorded["portfolio_after"]["fill_count"] == 0
            assert recorded["portfolio_after"]["equity"] == arm["analytical_equity"]
            assert (
                recorded["portfolio_model"]["model_digest"]
                == owner["portfolio_snapshot"]["model_digest"]
            )
            assert recorded["portfolio_state_before_hash"] == owner["portfolio_state_before_hash"]
            assert recorded["portfolio_state_after_hash"] == owner["portfolio_state_after_hash"]
            economics.append(recorded)
        assert (
            economics[0]["intended_action"]["decision_id"]
            != economics[1]["intended_action"]["decision_id"]
        )
        assert economics[0]["portfolio_model"] == economics[1]["portfolio_model"]
    assert not (root / "bridge_fill_ledger.jsonl").read_bytes()
    for role, expected in (("reference", [0, 1, 1]), ("candidate", [0, 0, 0])):
        values = [pair["arms"][role]["material"] for pair in pairs]
        assert [value["cycle_signal_value"] for value in values] == expected
        assert [value["trading_epoch"] for value in values] == [1, 2, 3]

    result = comparison.measure_host_economics_v1(economics_workspace, **economics_args)
    assert result["cycle_count"] == 3
    assert result["reality_gap_status"] == "INCOMPLETE"
    assert result["economic_qualification_status"] == "BLOCKED"
    assert result["funding_semantics"] == "MODELLED_FUNDING_ONLY"
    for role, profile in result["profiles"].items():
        assert profile["initial_equity"] == "100000"
        assert profile["packet"] == plan["profiles"][role]["packet"]
        assert (
            profile["portfolio_snapshot"]["state"]
            == (pairs[-1]["arms"][role]["simulated_economics"]["portfolio_after"])
        )
    output = economics_workspace.root / "host-economics.json"
    before = output.read_bytes()
    assert (
        comparison.measure_host_economics_v1(economics_workspace, **economics_args, verify=True)
        == result
    )

    if case == "simulated_fill":
        plan_path = tmp_path / "registered-plan" / "plan.json"
        plan_path.parent.mkdir()
        comparison.publish_v1(plan_path, plan)
        config_path = tmp_path / "resolved.json"
        config_path.write_text("{}")
        # The campaign binding has its own tests. Keep the sealed original,
        # CLI dispatch, portfolio replay and receipt verification in this test.
        monkeypatch.setattr(comparison, "_pair", lambda *_: {"profiles": plan["profiles"]})
        monkeypatch.setattr(comparison, "_head", lambda: economics_args["code_sha"])
        assert (
            comparison.main(
                [
                    "--host-economics",
                    "--verify",
                    "--state",
                    str(economics_workspace.root),
                    "--pair-plan",
                    str(plan_path),
                    "--campaign-state",
                    str(tmp_path / "campaign"),
                    "--base-config",
                    str(config_path),
                    "--i17-evidence",
                    str(root),
                ]
            )
            == 0
        )
        assert json.loads(capsys.readouterr().out) == result
        native_terms_root = tmp_path / "paper-terms"
        native_terms_root.mkdir()
        (native_terms_root / "paper-profile.json").write_text(
            json.dumps(
                {
                    "schema": comparison.PAPER_PROFILE,
                    "execution_environment": comparison.SIMULATION,
                    "venue_order_transport": False,
                    "instrument_binding": {
                        "instrument_id": CANONICAL_INSTRUMENT_ID,
                        "venue_native_id": CANONICAL_INSTRUMENT_ID,
                    },
                    "contract": {
                        "symbol": CANONICAL_INSTRUMENT_ID,
                        "contract_type": "linear",
                        "contract_size": "0.001",
                        "tick_size": "0.01",
                        "min_qty": "1",
                        "quote_currency": "USD",
                        "initial_margin_rate": "0.02",
                        "maintenance_margin_rate": "0.0065",
                        "max_leverage": "50",
                    },
                }
            )
        )
        write_manifest_sha256(native_terms_root)
        native_args = dict(economics_args, paper_terms_evidence=native_terms_root)
        with pytest.raises(ValueError, match="I17_FUTURES_CONTRACT_QUANTITY_PROOF_REQUIRED"):
            comparison.measure_host_economics_v1(economics_workspace, **native_args)
        native_output = economics_workspace.root / "host-futures-accounting.json"
        assert not native_output.exists()

        pair = cycles[0]["i17_candidate_comparison"]
        candidate_record = pair["arms"]["candidate"]["simulated_economics"]
        canonical = _intent(
            sizing_overrides={
                "instrument_id": CANONICAL_INSTRUMENT_ID,
                "configured_quantity_cap": Decimal("1"),
                "instrument": _instrument(
                    instrument_id=CANONICAL_INSTRUMENT_ID,
                    contract_multiplier=Decimal("0.001"),
                    lot_size=Decimal("1"),
                    minimum_quantity=Decimal("1"),
                    minimum_notional=Decimal("0.1"),
                ),
            }
        )
        assert canonical.quantity == 1
        candidate_record["canonical_order_intent"] = {
            **hardening_cycle_bridge_v2.canonical_order_intent_to_semantic_dict(canonical),
            "semantic_digest": canonical.semantic_digest,
        }
        _replace_cycle_rows_and_reseal(root, cycles)
        native = comparison.measure_host_economics_v1(economics_workspace, **native_args)
        assert native["futures_funding_semantics"] == "EXCHANGE_EVENTS_NOT_APPLIED"
        assert native["reality_gap_status"] == "INCOMPLETE"
        assert native["futures_portfolios"]["reference"]["fill_count"] == 0
        next_candidate = native["futures_portfolios"]["candidate"]
        assert next_candidate["positions"][0]["quantity"] == "1"
        assert Decimal(next_candidate["equity"]) > Decimal("99999")
        legacy = native["profiles"]["candidate"]["portfolio_snapshot"]["state"]
        assert Decimal(legacy["equity"]) < Decimal("97000")
        ratio = Decimal(next_candidate["cumulative_fees"]) / Decimal(legacy["cumulative_fees"])
        assert abs(ratio - Decimal("0.001")) < Decimal("0.0000001")
        assert (
            comparison.measure_host_economics_v1(economics_workspace, **native_args, verify=True)
            == native
        )

        def write_funding_archive(*, include_mark, cover_start=True):
            payloads = {
                "funding": [
                    {
                        "instId": CANONICAL_INSTRUMENT_ID,
                        "instType": "FUTURES",
                        "fundingTime": str(boundary * 1000),
                        "fundingRate": "-0.02",
                        "realizedRate": "0.01",
                    },
                ],
                "mark": [],
                "last": [],
                "index": [],
            }
            if cover_start:
                payloads["funding"].append(
                    {
                        **payloads["funding"][0],
                        "fundingTime": str((boundary - 3600) * 1000),
                    }
                )
            if include_mark:
                payloads["mark"].append(
                    [
                        str((boundary - 3600) * 1000),
                        "3500",
                        "3500",
                        "3500",
                        "3500",
                        "1",
                    ]
                )
            archive = {"plan_digest": digest_v1(plan), "records": {}}
            for role, endpoint, query in forward._requests(plan):
                raw = json.dumps({"code": "0", "data": payloads[role]}).encode()
                archive["records"][role] = {
                    "endpoint": endpoint,
                    "query": query,
                    "host": forward.PUBLIC_HTTP_HOST,
                    "requested_at_utc": plan["end_utc"],
                    "received_at_utc": utc(boundary + 3601).isoformat(),
                    "raw_hex": raw.hex(),
                    "raw_sha256": sha256(raw).hexdigest(),
                }
            source = tmp_path / f"funding-{include_mark}-{cover_start}.json"
            comparison.publish_v1(source, archive)
            return source

        funded_output = economics_workspace.root / "host-futures-funding.json"
        with pytest.raises(ValueError, match="I17_FUNDING_HISTORY_DOES_NOT_COVER_WINDOW"):
            comparison.measure_host_economics_v1(
                economics_workspace,
                **native_args,
                funding_evidence=write_funding_archive(include_mark=True, cover_start=False),
            )
        with pytest.raises(ValueError, match="I17_FUNDING_FINAL_SETTLEMENT_MARK_MISSING"):
            comparison.measure_host_economics_v1(
                economics_workspace,
                **native_args,
                funding_evidence=write_funding_archive(include_mark=False),
            )
        assert not funded_output.exists()

        funded_args = dict(native_args, funding_evidence=write_funding_archive(include_mark=True))
        funded = comparison.measure_host_economics_v1(economics_workspace, **funded_args)
        (reference,) = funded["funding_bookings"]["reference"]
        (booking,) = funded["funding_bookings"]["candidate"]
        assert booking["funding_time_utc"] == utc(boundary).isoformat()
        assert booking["realized_rate"] == "0.01"
        assert booking["mark_close"] == "3500"
        assert booking["position_contracts"] == "1"
        assert booking["applied_after_fill_count"] == 1
        assert booking["last_applied_fill_id"] == candidate_record["fill"]["fill_id"]
        assert booking["currency"] == "USD"
        assert Decimal(booking["amount"]) == Decimal("-0.035")
        assert reference["position_contracts"] == reference["amount"] == "0"
        assert Decimal(funded["futures_portfolios"]["candidate"]["equity"]) == (
            Decimal(native["futures_portfolios"]["candidate"]["equity"]) - Decimal("0.035")
        )
        assert (
            comparison.measure_host_economics_v1(economics_workspace, **funded_args, verify=True)
            == funded
        )

        # This short test fixture verifies the sealed market and clock rows. The
        # complete-archive typed DDO gate is exercised separately.
        def short_fixture_market_readback(evidence_root, instrument):
            manifest, market_rows = comparison._read_i17_archive(
                evidence_root, instrument, require_typed_ddo=False
            )
            return sha256(manifest).hexdigest(), [
                (decided, tick, cycle["decision_id"]) for decided, tick, cycle in market_rows
            ]

        monkeypatch.setattr(comparison, "_read_i17", short_fixture_market_readback)
        monkeypatch.setattr(
            wallclock_hardening_binding_v2,
            "run_hardened_bridge_cycle_v2",
            run_hardened_bridge_cycle_v2,
        )
        last_archive = {
            "schema_version": comparison.DECISION_TIME_LAST_SCHEMA,
            "plan_digest": digest_v1(plan),
            "original_i17_manifest_sha256": sha256(
                (root / "evidence_manifest.sha256").read_bytes()
            ).hexdigest(),
            "original_i17_scope_digest": prereg.scope_digest(),
            "captures": [first, latest[0]],
        }
        backtest = comparison.measure_backtest_economics_v1(
            economics_workspace, **funded_args, decision_time_archive=last_archive
        )
        assert backtest["measurement_surface"] == "BACKTEST_REPLAY_FROM_MARKET_TAPE"
        assert backtest["cycle_count"] == funded["cycle_count"]
        assert backtest["funding_source_digest"] == funded["funding_source_digest"]
        assert backtest["futures_contract_digest"] == funded["futures_contract_digest"]
        assert (
            backtest["futures_measurement"]["definition"]
            == funded["futures_measurement"]["definition"]
        )
        assert backtest["futures_portfolios"]["candidate"]["fill_count"] == 0
        assert backtest["funding_bookings"]["candidate"][0]["amount"] == "0"
        assert (
            backtest["futures_measurement"]["profiles"]["candidate"]["net_return_fraction"] == "0"
        )
        assert (
            Decimal(funded["futures_measurement"]["profiles"]["candidate"]["net_return_fraction"])
            < 0
        )
        assert backtest["reality_gap_status"] == "INCOMPLETE"
        assert (
            comparison.measure_backtest_economics_v1(
                economics_workspace, **funded_args, decision_time_archive=last_archive, verify=True
            )
            == backtest
        )
        with pytest.raises(ValueError, match="I17_DECISION_TIME_ORIGINAL_SCOPE_MISMATCH"):
            comparison.measure_backtest_economics_v1(
                economics_workspace,
                **funded_args,
                decision_time_archive={**last_archive, "original_i17_scope_digest": "b" * 64},
            )

        fill = candidate_record["fill"]
        fill["fee"] = "0"
        _replace_cycle_rows_and_reseal(root, cycles)
        assert verify_wallclock_evidence_bundle_v1(evidence_root=root).verified
        with pytest.raises(ValueError, match="I17_HOST_SIMULATED_FILL_MISMATCH"):
            comparison.measure_host_economics_v1(economics_workspace, **economics_args, verify=True)
    else:
        for cycle in cycles:
            for arm in cycle["i17_candidate_comparison"]["arms"].values():
                arm.pop("simulated_economics")
        _replace_cycle_rows_and_reseal(root, cycles)
        with pytest.raises(ValueError, match="I17_HOST_SIMULATED_ECONOMICS_NOT_RECORDED"):
            comparison.measure_host_economics_v1(economics_workspace, **economics_args, verify=True)
    assert output.read_bytes() == before


@pytest.mark.parametrize(
    "failure",
    (
        "",
        "unbound_policy",
        "reused_tape",
        "window",
        "model",
        "fill_count",
        "net_return",
        "precision",
    ),
)
def test_i17_reality_gap_admits_only_prebound_comparable_receipts(tmp_path, failure):
    expected_plan, _ = _pair_and_candles()
    start = datetime(2026, 11, 14, 17, tzinfo=timezone.utc)
    end = start + timedelta(hours=2)
    expected_plan.update(
        schema_version=comparison.PLAN_SCHEMA,
        authority="NONE",
        mode="PROSPECTIVE_PUBLIC_DATA_OFFLINE_REPLAY",
        start_utc=start.isoformat(),
        end_utc=end.isoformat(),
        registered_at_utc=(start - timedelta(minutes=5)).isoformat(),
        candidate_known_at_utc=(start - timedelta(hours=1)).isoformat(),
        parent_data_known_at_utc=(start - timedelta(hours=2)).isoformat(),
    )
    observed_start = start + timedelta(days=1)
    observed_end = end + timedelta(days=1)

    def measurement(plan, start, end, *, backtest):
        raw_pins = ("a", "b", "c", "d") if backtest else ("e", "f", "1", "2")
        scope, manifest, tape, funding = (char * 64 for char in raw_pins)
        terminal_equity, net = ("100500", "0.005") if backtest else ("100400", "0.004")
        return {
            "schema_version": f"i17_{'backtest' if backtest else 'host'}_futures_funding_readback.v1",
            "measurement_surface": (
                "BACKTEST_REPLAY_FROM_MARKET_TAPE"
                if backtest
                else "SHADOW_ARCHIVE_SIMULATION_READBACK"
            ),
            "plan_digest": digest_v1(plan),
            "authority": "NONE",
            "instrument_id": plan["instrument_id"],
            "futures_funding_semantics": "OKX_HISTORY_RATE_AND_FINAL_MARK_CLOSE_APPLIED_IN_SIMULATION",
            "original_i17_scope_digest": scope,
            "original_i17_manifest_sha256": manifest,
            "original_market_sequence_sha256": tape,
            "funding_source_digest": funding,
            "code_sha": "8" * 40,
            "futures_contract_digest": "9" * 64,
            "futures_contract": {"quote_currency": "USD"},
            "futures_accounting_owner": "test-owner",
            "first_decision_utc": (start + timedelta(seconds=5)).isoformat(),
            "last_decision_utc": (end - timedelta(seconds=5)).isoformat(),
            "funding_source_known_at_utc": end.isoformat(),
            "cycle_count": 100,
            "profiles": plan["profiles"],
            "futures_portfolios": {
                role: {"initial_equity": "100000", "equity": terminal_equity, "fill_count": 2}
                for role in plan["profiles"]
            },
            "futures_measurement": {
                "definition": "NET_RETURN_ON_BEGINNING_EQUITY_V1",
                "currency": "USD",
                "initial_position": "FLAT",
                "terminal_valuation": "MARK_TO_MARKET_WITHOUT_FORCED_CLOSE",
                "profiles": {
                    role: {
                        "net_return_fraction": net,
                        "execution_model_digests": ["3" * 64],
                        "decision_config_digests": ["4" * 64],
                        "governed_parameter_seam_digests": ["5" * 64],
                    }
                    for role in plan["profiles"]
                },
            },
        }

    expected = measurement(expected_plan, start, end, backtest=True)
    registered = observed_start - timedelta(hours=1)
    policy = {
        "schema_version": "i17_reality_gap_policy.v1",
        "registered_at_utc": registered.isoformat(),
        "expected_plan_digest": digest_v1(expected_plan),
        "expected_receipt_digest": digest_v1(expected),
        "expected_window_start_utc": start.isoformat(),
        "expected_window_end_utc": end.isoformat(),
        "observed_window_start_utc": observed_start.isoformat(),
        "observed_window_end_utc": observed_end.isoformat(),
        "minimum_cycles": 100,
        "minimum_fills_per_profile": 2,
        "max_boundary_skew_seconds": "5",
        "max_abs_net_return_gap": "0.002",
    }
    observed_plan = {
        **expected_plan,
        "registered_at_utc": registered.isoformat(),
        "start_utc": observed_start.isoformat(),
        "end_utc": observed_end.isoformat(),
        "reality_gap_policy_digest": digest_v1(policy),
    }
    observed = measurement(observed_plan, observed_start, observed_end, backtest=False)
    if failure == "precision":
        observed["futures_portfolios"]["candidate"]["equity"] = "100299.99999999999999"
        observed["futures_measurement"]["profiles"]["candidate"]["net_return_fraction"] = (
            "0.0029999999999999999"
        )
    elif failure == "unbound_policy":
        policy["max_abs_net_return_gap"] = "0.003"
    elif failure == "reused_tape":
        observed["original_market_sequence_sha256"] = expected["original_market_sequence_sha256"]
    elif failure == "window":
        observed["last_decision_utc"] = (observed_end - timedelta(minutes=1)).isoformat()
    elif failure == "model":
        observed["futures_measurement"]["profiles"]["candidate"]["execution_model_digests"] = [
            "6" * 64
        ]
    elif failure == "fill_count":
        observed["futures_portfolios"]["candidate"]["fill_count"] = 0
    elif failure == "net_return":
        observed["futures_measurement"]["profiles"]["candidate"]["net_return_fraction"] = "0.006"

    root = tmp_path.resolve()
    expected_path, observed_path, policy_path = (
        root / name for name in ("expected.json", "observed.json", "policy.json")
    )
    for path, body in (
        (expected_path, expected),
        (observed_path, observed),
        (root / "expected-plan.json", expected_plan),
        (root / "observed-plan.json", observed_plan),
    ):
        publish_v1(path, body)
    policy_path.write_text(json.dumps(policy), encoding="utf-8")
    state = root / "result"
    workspace = EvaluationReceiptArchiveV1(state)
    args = dict(
        expected_plan=expected_plan,
        observed_plan=observed_plan,
        expected_path=expected_path,
        observed_path=observed_path,
        policy_path=policy_path,
    )
    if failure:
        errors = {
            "unbound_policy": "PREDECLARED_POLICY_REQUIRED",
            "reused_tape": "INDEPENDENT_OBSERVATION_REQUIRED",
            "window": "WINDOW_OR_SAMPLE_MISMATCH",
            "model": "RISK_OR_EXECUTION_MODEL_MISMATCH",
            "fill_count": "EQUITY_OR_SAMPLE_INVALID",
            "net_return": "RETURN_READBACK_MISMATCH",
            "precision": "FLOAT_REPRESENTATION_INVALID",
        }
        with pytest.raises(ValueError, match=errors[failure]):
            comparison.prepare_i17_reality_gap_input_v1(workspace, **args)
        assert not (state / "i17-reality-gap-inputs.json").exists()
        return

    result = comparison.prepare_i17_reality_gap_input_v1(workspace, **args)
    assert result["authority"] == "NONE"
    assert result["threshold_policy_digest"] == digest_v1(policy)
    assert result["expected_receipt_digest"] == digest_v1(expected)
    assert result["observed_receipt_digest"] == digest_v1(observed)
    for role, profile in result["profiles"].items():
        assert profile["packet"] == observed_plan["profiles"][role]["packet"]
        assert profile["gap_dimensions"] == [
            {
                "name": "pnl",
                "expected": 0.005,
                "observed": 0.004,
                "threshold": 0.002,
                "unit": "ratio",
            }
        ]
    assert (
        comparison.main(
            [
                "reality-gap",
                "--state",
                str(state),
                "--pair-plan",
                str(root / "observed-plan.json"),
                "--expected-plan",
                str(root / "expected-plan.json"),
                "--expected",
                str(expected_path),
                "--observed",
                str(observed_path),
                "--policy",
                str(policy_path),
                "--verify",
            ]
        )
        == 0
    )


def test_candidate_bridge_rejects_state_persistence_before_cycle(tmp_path):
    plan, bars = _pair_and_candles()
    binding = _strategy_binding(plan, plan["profiles"]["reference"], bars)
    material = normalize_strategy_signal_to_suitability_agreement_material_v1(
        binding, instrument_id=CANONICAL_INSTRUMENT_ID, trading_epoch=1, signal_index=len(bars) - 1
    )
    registry = build_suitability_registry_from_snapshot(build_registry_snapshot())
    entry = next(item for item in registry.entries if item.strategy_id == "ma_crossover")
    tick_time = datetime(2026, 11, 14, tzinfo=timezone.utc).timestamp()
    instrument_key = InstrumentObservationKeyV1(
        "okx", CANONICAL_INSTRUMENT_ID, CANONICAL_INSTRUMENT_ID
    )
    accepted = evaluate_distinct_market_observation_v1(
        initial_observation_acceptance_state_v1(bound_instrument_key=instrument_key),
        ObservationCandidateV1(
            "okx", CANONICAL_INSTRUMENT_ID, CANONICAL_INSTRUMENT_ID, tick_time, 1800.0
        ),
    )
    state = HardenedBridgeSessionStateV2(instrument_id=CANONICAL_INSTRUMENT_ID)
    state.decision_config_state_root = str(tmp_path / "runtime")
    with pytest.raises(ValueError, match="I17_CANDIDATE_REQUIRES_ISOLATED_OFFLINE_CYCLE"):
        run_hardened_bridge_cycle_v2(
            state,
            mid_price=1800.0,
            event_ts_unix=tick_time,
            session_id="candidate-test",
            offline_candidate=I17OfflineCandidateInputV2("a" * 64, entry, material, accepted),
        )
    assert state.cycle_index == 0
    assert not (tmp_path / "runtime").exists()


@pytest.mark.parametrize("registered", [True, False])
def test_gap_cli_limits_the_shadow_return_to_its_target(tmp_path, monkeypatch, registered):
    from src.experiments import campaign_reality_gap_return_v1 as gap
    from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
        offline_test_intake_v1,
        require_learning_surface_v1,
    )

    root = tmp_path.resolve()
    target = root / "research"
    plan, _ = _pair_and_candles()
    plan.update(
        schema_version=comparison.PLAN_SCHEMA,
        authority="NONE",
        mode="PROSPECTIVE_PUBLIC_DATA_OFFLINE_REPLAY",
        registered_at_utc="2026-12-01T10:00:00Z",
        candidate_known_at_utc="2026-12-01T09:00:00Z",
        parent_data_known_at_utc="2026-12-01T08:00:00Z",
        start_utc="2026-12-01T11:00:00Z",
        end_utc="2026-12-01T13:00:00Z",
        parent_revision="a" * 40,
        learning_digest="b" * 64,
        parent_dataset_sha256="c" * 64,
        gvef_receipt="d" * 64,
    )
    observed = dict(plan)
    if registered:
        observed["gap_return_campaign"] = str(target)
    forward.publish_v1(root / "pair-plan", observed)
    forward.publish_v1(root / "expected-plan", plan)
    argv = ["reality-gap"]
    for name in ("state", "expected-plan", "pair-plan", "expected", "observed", "policy"):
        argv.extend(["--" + name, str(root / name)])
    if not registered:
        argv.extend(["--campaign-state", str(target)])
    dimensions = {"observed_surface": "SHADOW"}

    def prepare(*args, **kwargs):
        with pytest.raises(ValueError, match="TEST_MODE_EVIDENCE_EXCLUDED"):
            require_learning_surface_v1("SHADOW")
        return dimensions

    monkeypatch.setattr(comparison, "prepare_i17_reality_gap_input_v1", prepare)
    seen = []

    def check(current, path, **kwargs):
        assert current == observed and path == target
        require_learning_surface_v1("SHADOW")
        seen.append("parent")

    def publish(path, current, values):
        require_learning_surface_v1("SHADOW")
        assert (path, current, values) == (target, observed, dimensions)
        seen.append("published")

    def reject(*args, **kwargs):
        raise ValueError("RESEARCH_FORWARD_PARENT_MISMATCH")

    def unexpected_write(*args, **kwargs):
        pytest.fail("A rejected parent must not reach the dimensions writer")

    with monkeypatch.context() as rejection:
        rejection.setattr(comparison, "_check_parent", reject)
        rejection.setattr(comparison, "prepare_i17_reality_gap_input_v1", unexpected_write)
        with pytest.raises(SystemExit):
            comparison.main(argv)

    monkeypatch.setattr(comparison, "_check_parent", check)
    monkeypatch.setattr(gap, "publish_gap_return_v1", publish)
    assert comparison.main(argv) == 0
    assert seen == ["parent", "published"]
    with pytest.raises(SystemExit):
        comparison.main(argv + ["--verify"])  # no durable original behind the mocked publisher
    assert seen == ["parent", "published", "parent"]
    for surface in ("PAPER_EXCHANGE", "TESTNET"):
        with offline_test_intake_v1(surface), pytest.raises(SystemExit):
            comparison.main(argv)
    if registered:
        with pytest.raises(SystemExit):
            comparison.main(argv + ["--campaign-state", str(root / "other")])
    else:
        with pytest.raises(SystemExit):
            comparison.main(argv[:-2])
    assert seen == ["parent", "published", "parent"]
    with pytest.raises(ValueError, match="TEST_MODE_EVIDENCE_EXCLUDED"):
        require_learning_surface_v1("SHADOW")


def _long_pair():
    plan, rows, archive = _decision_time_inputs()
    for role, slow in (("reference", 100), ("candidate", 75)):
        profile = plan["profiles"][role]
        profile["parameters"]["slow_window"] = slow
        profile["config"]["economic_evaluation_v1"]["strategy_params"] = profile["parameters"]
    times = pd.date_range(end=plan["start_utc"], periods=101, freq="h")
    prices = [1900.0 - i for i in range(101)]
    prices[-1] += 600
    bars = pd.DataFrame({k: prices for k in ("open", "high", "low", "close")}, index=times)
    bars["volume"] = 1.0
    archive["plan_digest"] = digest_v1(plan)
    archive["captures"] = []
    for i, frame in enumerate((bars.iloc[:-1], bars.iloc[1:]), 1):
        now = datetime.fromisoformat(plan["start_utc"]) + timedelta(seconds=i)
        capture = _capture_last(frame, now.isoformat(), now.isoformat())
        capture["query"] = comparison._last_query(
            plan["instrument_id"], frame.index[-1].timestamp()
        )
        archive["captures"].append(capture)
    return plan, rows[:1], archive


def test_ma_cross_needs_the_previous_average_at_the_first_decision(tmp_path, monkeypatch):
    plan, rows, archive = _long_pair()
    monkeypatch.setattr(comparison, "_read_i17", lambda *_: ("1" * 64, rows))
    workspace = EvaluationReceiptArchiveV1(tmp_path / "compare")
    kwargs = dict(plan=plan, evidence_root=tmp_path / "source", code_sha="2" * 40)
    first, last = archive["captures"]
    for incomplete in ([last], [first, dict(last, received_at_utc="2026-11-14T18:00:00+00:00")]):
        with pytest.raises(ValueError, match="I17_COMPARISON_MA_WARMUP_INCOMPLETE"):
            comparison.compare_v1(
                workspace, decision_time_archive=dict(archive, captures=incomplete), **kwargs
            )
        assert not (workspace.root / "result.json").exists()
    result = comparison.compare_v1(workspace, decision_time_archive=archive, **kwargs)
    assert [a["material"]["cycle_signal_value"] for a in result["cycles"][0]["arms"].values()] == [
        1,
        1,
    ]
    assert (
        comparison.compare_v1(workspace, decision_time_archive=archive, verify=True, **kwargs)
        == result
    )


def test_host_primes_both_pages_before_first_mark_for_ma100(tmp_path):
    from types import SimpleNamespace

    plan, rows, archive = _long_pair()
    journal = EvaluationReceiptArchiveV1(tmp_path / "journal")
    host = I17CandidateHostObservationV1(plan=plan, journal=journal)
    start = datetime.fromisoformat(plan["start_utc"]).timestamp()
    prereg = SimpleNamespace(
        strategy_component_identities=(candidate_plan_component_v1(plan),),
        instrument_allowlist=(plan["instrument_id"],),
        earliest_start=start,
        planned_duration_seconds=7200,
        scope_digest=lambda: "2" * 64,
        session_id="paired-ma",
    )
    host.bind(prereg, evidence_root=tmp_path / "host", repo_root=REPO_ROOT)
    now = start + 3603
    requests = []

    def fetch(path, query):
        nonlocal now
        requests.append(query)
        now += 0.125
        return SimpleNamespace(
            body=bytes.fromhex(archive["captures"][len(requests) - 1]["raw_hex"])
        )

    # The first available close is the previous finalized hour.
    host.refresh_last(transport=SimpleNamespace(get_json=fetch), clock=lambda: now)
    assert requests == [c["query"] for c in archive["captures"]]
    assert len(list(journal.root.rglob("*.json"))) == 2
    tick = comparison.ObservationMarketTickV1(
        instrument_id=plan["instrument_id"],
        venue=comparison.VENUE_OKX,
        market_type=comparison.MARKET_TYPE_FUTURES,
        sequence=1,
        event_ts_unix=now - 0.1,
        receive_ts_unix=now - 0.02,
        mono_ts=0.0,
        mid_price=1801.0,
        source="caller_supplied_offline",
    )
    result = host.observe(tick, parent_decision_id=rows[0][2], clock=lambda: now)
    assert result["status"] == "COMPARED"
    assert result["last_candle_close_utc"] == plan["start_utc"]
    assert [a["material"]["cycle_signal_value"] for a in result["arms"].values()] == [1, 1]


@pytest.mark.parametrize("slow", [100, 500])
def test_maximum_ma_history_is_contiguous_and_pinned_on_historical_replay(
    tmp_path, monkeypatch, slow
):
    plan, rows, _ = _long_pair()
    profile = plan["profiles"]["reference"]
    profile["parameters"]["slow_window"] = slow
    start = datetime.fromisoformat(plan["start_utc"])
    journal = EvaluationReceiptArchiveV1(tmp_path / "historical")
    # Pre-record consecutive public pages. No network access on either read.
    calls = []

    def fetch(path, query):
        close = datetime.fromtimestamp(int(query["after"]) / 1000, timezone.utc)
        calls.append(close)
        times = pd.date_range(end=close, periods=100, freq="h")
        prices = [1900.0 + (start - time) / comparison.HOUR for time in times]
        if close == start:
            prices[-1] += 3000
        frame = pd.DataFrame({k: prices for k in ("open", "high", "low", "close")}, index=times)
        frame["volume"] = 1.0
        return bytes.fromhex(_capture_last(frame, close.isoformat(), close.isoformat())["raw_hex"])

    last_source = comparison._last_source

    def load(*args, **kwargs):
        return last_source(*args, **kwargs, fetch=fetch)

    monkeypatch.setattr(comparison, "_last_source", load)
    monkeypatch.setattr(comparison, "_clock", lambda: start + comparison.HOUR)
    monkeypatch.setattr(comparison, "_read_i17", lambda *_: ("1" * 64, rows))
    args = dict(plan=plan, evidence_root=tmp_path / "source", code_sha="2" * 40)
    recorded = comparison.compare_v1(journal, **args, capture_last=True)
    assert recorded["cycles"][0]["arms"]["reference"]["material"]["cycle_signal_value"] == 1
    assert min(calls) == start - (slow - 99) * comparison.HOUR
    expected_count = 2 if slow == 100 else 6
    assert len(calls) == expected_count
    assert comparison.compare_v1(journal, **args, verify=True) == recorded
    assert len(calls) == expected_count
    next(journal.root.glob("last-warmup-*.json")).unlink()
    with pytest.raises(FileNotFoundError):
        comparison.compare_v1(journal, **args, verify=True)


def test_registered_warmup_excludes_the_candle_closing_at_its_open():
    plan, rows, _ = _long_pair()
    start = datetime.fromisoformat(plan["start_utc"])
    opening = start - 101 * comparison.HOUR
    plan["warmup_start_utc"] = opening.isoformat()
    times = pd.date_range(opening, start, freq="h")
    for old in (1900.0, 1840.0):
        prices = [1900.0 - i / 100 for i in range(len(times))]
        prices[0], prices[-2:] = old, [1905.0, 1905.0]
        bars = pd.DataFrame({k: prices for k in ("open", "high", "low", "close")}, index=times)
        bars["volume"] = 1.0
        # The previous close, however early it arrived, cannot replace a missing planned bar.
        with pytest.raises(ValueError, match="WARMUP_INCOMPLETE"):
            comparison._check_initial_history(plan, rows, [(start, bars.iloc[:-1], {})])
        for prior in (bars, bars.iloc[1:]):
            cycles = _compare(plan, rows[:1], prior, identifier="1" * 64)
            assert cycles[0]["arms"]["reference"]["material"]["cycle_signal_value"] == 0
    # Carry the in-plan crossing forward, including beyond a rolling 101-bar slice.
    later = bars.iloc[1:].copy()
    later.loc[start - comparison.HOUR, ["open", "high", "low", "close"]] = 1899.0
    later.loc[start + comparison.HOUR] = [1905.0] * 4 + [1.0]
    _, rows, _ = _decision_time_inputs()
    cycles = _compare(plan, rows, later, identifier="2" * 64)
    assert [c["arms"]["reference"]["material"]["cycle_signal_value"] for c in cycles] == [1, 1, 1]


def test_registered_warmup_is_required_also_for_late_first_mark():
    plan, _, archive = _long_pair()
    _, rows, _ = _decision_time_inputs()
    start = datetime.fromisoformat(plan["start_utc"])
    plan["warmup_start_utc"] = (start - 101 * comparison.HOUR).isoformat()
    snaps = comparison._validated_last_snapshots(
        plan, archive["captures"], registered=start, end=start + 2 * comparison.HOUR
    )
    at, frame, trace = snaps[-1]
    shifted = frame.shift(freq="h")
    with pytest.raises(ValueError, match="WARMUP_INCOMPLETE"):
        comparison._check_initial_history(plan, rows[2:], [(at + comparison.HOUR, shifted, trace)])


def test_registered_host_takes_the_start_close_before_the_first_mark(tmp_path):
    from types import SimpleNamespace

    plan, _, archive = _long_pair()
    start = datetime.fromisoformat(plan["start_utc"])
    plan["warmup_start_utc"] = (start - 101 * comparison.HOUR).isoformat()
    host = I17CandidateHostObservationV1(
        plan=plan, journal=EvaluationReceiptArchiveV1(tmp_path / "journal")
    )
    prereg = SimpleNamespace(
        strategy_component_identities=(candidate_plan_component_v1(plan),),
        instrument_allowlist=(plan["instrument_id"],),
        earliest_start=start.timestamp(),
        planned_duration_seconds=7200,
        scope_digest=lambda: "2" * 64,
        session_id="paired-boundary",
    )
    host.bind(prereg, evidence_root=tmp_path / "host", repo_root=REPO_ROOT)
    now = start.timestamp() + 3
    requests = []

    def fetch(path, query):
        nonlocal now
        requests.append(query)
        now += 0.125
        return SimpleNamespace(
            body=bytes.fromhex(archive["captures"][len(requests) - 1]["raw_hex"])
        )

    host.refresh_last(transport=SimpleNamespace(get_json=fetch), clock=lambda: now)
    assert requests == [c["query"] for c in archive["captures"]]
    assert host.captured_close_ms == int(start.timestamp() * 1000)
    host.refresh_last(transport=SimpleNamespace(get_json=fetch), clock=lambda: now)
    assert len(requests) == 2


def test_measurement_identity_normalizes_only_equivalent_decimal_values():
    def receipt(amount, net, fills=2):
        return {
            "futures_portfolios": {
                role: dict(initial_equity="100000", equity=amount, fill_count=fills)
                for role in ("candidate", "reference")
            },
            "futures_measurement": {
                "profiles": {
                    role: dict(net_return_fraction=net) for role in ("candidate", "reference")
                }
            },
        }

    original = receipt("100400", "0.004")
    canonical = comparison._measurement_digest(original)
    assert canonical == digest_v1(original)
    equivalent = receipt("100400.0", "0.00400")
    assert canonical == comparison._measurement_digest(equivalent)
    assert equivalent["futures_portfolios"]["candidate"]["equity"] == "100400.0"
    assert canonical != comparison._measurement_digest(receipt("100400", "0.004", fills=3))
    assert canonical != comparison._measurement_digest(receipt("100401", "0.00401"))
