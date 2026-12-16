"""Isolated pre-dispatch forecast, native calibration and original policy replay."""

from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import math

import pytest

from scripts.ops import scheduled_shadow_forecast_v1 as future
from scripts.ops import capture_offline_learning_mark_window_v1 as capture
from scripts.ops.scheduled_test_slots_v1.journal import Run
from src.experiments import scheduled_shadow_original_v1 as original
from src.experiments.canonical_research_prepared_execution_v1 import publish_v1, read_v1
from tests.ops.test_scheduled_core_learning_v1 import captured_decision


def _case(root, mp, day, slot=1, **change):
    at = datetime(2026, 10, day, 11, 25, 0, 123456, tzinfo=timezone.utc)
    run = Run(day, "a" * 40, int(at.timestamp()) - 120, 1)
    session = run.session(slot)
    base = root / "market-research-v1"
    folder = base / "sessions" / session
    folder.mkdir(parents=True)
    metadata = dict(instId="ETH-USDT-SWAP", instType="SWAP", settleCcy="USDT", uly="ETH-USDT")
    binding = dict(
        venue="OKX",
        canonical_instrument_id="inst-eth-usdt-perp",
        native_instrument_id=metadata["instId"],
        instrument_metadata=metadata,
    )
    raw = json.dumps(binding).encode()
    path = folder / "binding.json"
    path.write_bytes(raw)
    cfg = dict(binding, n5_source=dict(selection_digest="e" * 64))
    (folder / "selection.json").write_text(json.dumps(cfg))
    scope = future._identity(run, slot, cfg)
    mp.setattr(future, "_now", lambda: at)

    def window(output, start, stamp, first, last):
        def fetch(query):
            data = []
            for j in range(int(query["limit"])):
                tick = int(query["after"]) - (j + 1) * 60000
                price = str(first if tick < 1000 * (start.timestamp() + 3600) else last)
                data.append([str(tick), price, price, price, price, "1"])
            return 200, json.dumps(dict(code="0", data=data)).encode()

        mp.setattr(capture, "_utc_now", lambda: future._z(stamp))
        return capture.capture_public_mark_window_v1(
            output=output,
            start_utc=future._z(start),
            hours=2,
            binding_path=path,
            binding_sha256=sha256(raw).hexdigest(),
            repository_sha=run.sha,
            fetch_page=fetch,
        )

    opened = at.replace(hour=9, minute=0, second=0, microsecond=0)
    manifest = window(folder / "context", opened, at - timedelta(seconds=1), 100, 100 + day)
    pin = future._freeze(base, folder, scope, run, "USDT per ETH", manifest, opened)
    work = root / session / ("a" * 64) / "research"
    start = opened + timedelta(hours=3)
    received = start + timedelta(hours=2, seconds=4)
    window(work.parent / "o4", start, received, 100, 100 + day % 3)
    mp.setattr(future, "_now", lambda: received + timedelta(seconds=5))
    b = dict(
        session=session,
        run=run.identity(),
        slot=slot,
        instrument=scope["instrument"],
        native=scope["native"],
        initial_selection=scope["selection"],
        measurement=dict(forecast=pin),
        decision="original",
        observed_at=future._z(received),
    )
    b.update(change)
    publish_v1(
        work / "core/observation.json",
        dict(
            binding=b,
            admission="trial",
            outcome=dict(
                horizon_start=future._z(start), log_return=math.log((100 + day % 3) / 100)
            ),
        ),
    )
    sample = dict(decision="original", decision_at=future._z(at + timedelta(minutes=1)))
    return work, run, slot, dict(forecast=pin), sample


def test_freeze_measure_train_and_reopen_from_actual_archives(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    for day in range(1, 7):
        args = _case(root, monkeypatch, day)
        report = future._settle(*args)
        assert future._settle(*args) == report
        assert report["status"] == "BENCHMARK_MEASURED"
        assert not report["profitability_claim_allowed"]
        assert bool(report["initial_model"]) == (day == 6)
    saved = report["initial_model"]
    args = _case(root, monkeypatch, 7, 4)
    checked = future._settle(*args)
    assert checked["model"] == saved and checked["status"] == "OLS_MEASURED"
    assert not checked["decision_consumption_proven"]
    assert len(list((root / "market-research-v1/development").glob("*.json"))) == 6
    expired = future._settle(*_case(root, monkeypatch, 12, 4))
    assert expired["model"] is None and expired["baseline"] == "STALE_MODEL"


@pytest.mark.parametrize("fault", ["digest", "future", "wrong_decision", "rotation"])
def test_forecast_parent_conflict(tmp_path, monkeypatch, fault):
    args = _case(
        tmp_path.resolve(), monkeypatch, 1, **({"native": "OTHER"} if fault == "rotation" else {})
    )
    if fault == "digest":
        args[3]["forecast"]["digest"] = "b" * 64
    elif fault == "future":
        args[4]["decision_at"] = "2026-10-01T11:24:59Z"
    elif fault == "wrong_decision":
        args[4]["decision"] = "other"
    with pytest.raises(ValueError, match="FORECAST_DISPATCH"):
        future._settle(*args)
    assert not (args[0] / "core/prospective-market.json").exists()


def test_neutral_removes_direction_only():
    b, records, bundle, receipt = captured_decision()
    src = records[bundle.input_evidence_ref]
    inp = original.dp.reconstruct_typed_double_play_entry_exit_policy_input_v1(src)
    assert original._control(inp).decision_outcome.value == "no_action"
    assert inp.composition_result.selected_side.value == "long"
    assert original.ks.capture.current_capture_binding_v0() is None


def test_ranked_bridge_original_guard_and_mapper(tmp_path, monkeypatch):
    from tests.ops import test_ranked_shadow_first_purchase_v1 as ranked

    bridge = ranked.run_hardened_wallclock_bridge_observation_cycle_v2
    checks = []

    def observe(**kwargs):
        capture_session = original.ks.capture.DdoCaptureBindingV0(
            enabled=True, precise_host_decision_time=True
        )
        result = bridge(
            **kwargs, ddo_capture_binding=capture_session, ddo_repository_sha=ranked.REPO_SHA
        )
        row = dict(result.bridge_cycle) if result.bridge_cycle else None
        if row and row.get("canonical_market_context_typed_estimate_present"):
            records = {v["record_id"]: v for v in capture_session.captured_records}
            src = next(
                v
                for v in records.values()
                if v["schema_name"] == "double_play_entry_exit_policy_input_evidence"
            )
            decision = records[src["decision_event_ref"]]
            row["shadow_decision_timing"] = dict(
                canonical_decision_time_utc=decision["event_time_utc"]
            )
            inp, event = original._observe(
                row, src, records[src["typed_output_observation_ref"]], decision, None, None
            )
            context, guard = original._guard(row, inp, decision)
            assert guard["classification"] == "TRUE_NEGATIVE"
            assert not context.killswitch_blocked
            checks.append(event)
            with pytest.raises(ValueError, match="GUARD_SWITCH"):
                original._guard(
                    dict(row, shadow_guard_v1=dict(row["shadow_guard_v1"], switch_output="f" * 64)),
                    inp,
                    decision,
                )
        return result

    monkeypatch.setattr(ranked, "run_hardened_wallclock_bridge_observation_cycle_v2", observe)
    ranked._check_rotated_global_slot(
        tmp_path, monkeypatch, 4, "SWAP", "USDT", "USDT", base="RIVER"
    )
    assert checks


def test_full_reference_is_replayed_and_bound_only_once(tmp_path, monkeypatch):
    from dataclasses import asdict
    from tests.ops import test_scheduled_shadow_feedback_v1 as trials
    from trading.master_v2.replay_execution_safety_contract_v1 import (
        derive_replay_execution_safety_v1,
    )
    from src.experiments import scheduled_parallel_reviews_v1 as reviews

    events = []

    def record():
        result = captured_decision()
        events.append(result)
        return result

    monkeypatch.setattr(trials.original, "captured_decision", record)
    root = tmp_path.resolve()
    work, run = trials._trial(root, monkeypatch, 7, 1)
    b, records, bundle, receipt = events[0]
    src = records[bundle.input_evidence_ref]
    inp = original.dp.reconstruct_typed_double_play_entry_exit_policy_input_v1(src)
    at = src["event_time_utc"]
    session = run.session(1)
    evidence = root / session / "evidence"
    evidence.mkdir()
    action = records[bundle.observation_ref]["producer_canonical_payload"]["decision_outcome"]
    side = original.SideState.NEUTRAL_OBSERVE
    common = dict(
        safety_mode=inp.safety_mode,
        safety_exit_signal=inp.safety_exit_signal,
        trading_gate=inp.trading_gate,
        safety_decision_allowed=True,
    )
    states = dict(position_state=inp.position_state, reconciliation_state=inp.reconciliation_state)
    ctx = original.ks.SafetyKernelOfflineReplayContextV0(
        **common, **states, killswitch_blocked=False
    )
    kernel = original.ks.evaluate_offline_safety_kernel_boundary_v0(ctx, decision_outcome=action)
    args = dict(
        **common, side_state=side, hard_risk_reduction_signal=inp.hard_risk_reduction_signal
    )
    mode = original.switch.derive_killswitch_boundary_mode_v0(**args)
    result = original.switch.evaluate_offline_killswitch_boundary_v0(
        original.switch.KillSwitchBoundaryOfflineReplayContextV0(
            **args, **states, boundary_mode=mode, killswitch_active=mode.value != "normal"
        ),
        decision_outcome=action,
    )
    mapper = derive_replay_execution_safety_v1(safety_boundary=kernel, killswitch_boundary=result)
    proof = dict(
        reference=dict(
            session=session,
            cycle=1,
            instrument=b["instrument"],
            as_of=at,
            killstate=False,
            trigger="",
            warmup=True,
            regime_ok=True,
            mid=101,
            drawdown=0,
        ),
        side_state=side.value,
        kernel_output=kernel.semantic_digest,
        switch_output=result.semantic_digest,
        outcome=action,
        mapper_guard=asdict(mapper),
        authority="NONE",
    )
    row = dict(
        session_id=session,
        cycle_index=1,
        instrument_id=b["instrument"],
        canonical_market_context_typed_estimate_present=True,
        shadow_guard_v1=proof,
        ddo_capture=dict(cycle_id=src["cycle_id"], record_ids=[b["decision"]]),
        shadow_decision_timing=dict(canonical_decision_time_utc=at),
        forced_wiring=False,
        intended_action=dict(intended_side="BUY"),
        decision_outcome=action,
    )
    manifest = evidence / "evidence_manifest.sha256"
    files = {
        "bridge_cycle_ledger.jsonl": json.dumps(row),
        "ddo_ledger_v0.jsonl": "\n".join(json.dumps(dict(payload=r)) for r in records.values()),
    }
    for name, value in files.items():
        (evidence / name).write_text(value)
    manifest.write_text(
        "".join(
            sha256(value.encode()).hexdigest() + "  " + name + "\n" for name, value in files.items()
        )
    )
    item = dict(
        manifest_digest=sha256(manifest.read_bytes()).hexdigest(), decision_ref=b["decision"]
    )
    monkeypatch.setattr(original, "_now", trials.feedback._now)
    report = original.audit(work, evidence, item, run)
    assert report == original.audit(work, evidence, item, run)
    assert report["changed"] == 1 and report["guards"] == {"TRUE_NEGATIVE": 1}
    check = reviews.safety(work)
    assert check["status"] == "VERIFIED_REPLAY" and check["original_correctness"] == "UNKNOWN"
    assert trials._scheduled(work, run, monkeypatch)["safety_study"]["next_question"]
    (evidence / "bridge_cycle_ledger.jsonl").write_text(json.dumps(row) + " ")
    with pytest.raises(ValueError, match="AUDIT_SOURCE"):
        original.audit(work, evidence, item, run)


def test_filegate_preflight_preserves_stop_and_missing_state(tmp_path, monkeypatch):
    from scripts.ops.scheduled_test_slots_v1 import host
    from types import SimpleNamespace

    journal = SimpleNamespace(root=tmp_path.resolve())
    run = Run(5, "a" * 40, 100, 1)
    path = journal.root / "state.json"
    monkeypatch.delenv("PEAK_FILEGATE_AUTHORITY_ROOT", raising=False)
    monkeypatch.setenv("PEAK_KILL_SWITCH_STATE_PATH", str(path))
    assert host._state_observation() == dict(source="NO_FILE", expected=True)
    path.write_text(json.dumps(dict(state="KILLED")))

    def stop():
        raise SystemExit(2)

    monkeypatch.setattr(host, "preflight", stop)
    with pytest.raises(SystemExit):
        host._observe_preflight(journal, run, 1)
    row = json.loads((journal.root / "scheduled-5-s1-preflight.json").read_bytes())
    assert row["stable"] and row["preflight"] == "STOPPED" and row["reference"]["expected"]


def test_filter_has_only_one_observation_per_horizon(tmp_path, monkeypatch):
    args = _case(tmp_path.resolve(), monkeypatch, 1)
    report = future._settle(*args)
    work, run, slot, pins, sample = args
    event = dict(
        original="enter_short",
        at=sample["decision_at"],
        target="2026-10-01T12:00:00Z",
        decision="original",
    )
    ledger = dict(
        run=run.identity(),
        session=run.session(slot),
        admission="trial",
        events=[
            dict(event, original="hold", decision="hold"),
            event,
            dict(event, decision="again", original="enter_long"),
            dict(event, decision="late", target="2026-10-01T13:00:00Z"),
        ],
    )
    publish_v1(work / "core/original-cycles.json", ledger)
    summary = dict(status="ORIGINAL_CYCLES_VERIFIED", digest=original.digest_v1(ledger))
    comparison = future.compare(work, summary)
    assert comparison == future.compare(work, summary)
    first = comparison["first_eligible"]
    assert first["abstain"] and first["difference"] == report["realized"] > 0
    proof = read_v1(work / "core/forecast-comparison.json")
    assert len(proof["entries"]) == 2 and proof["distinct_windows"] == 1
    assert proof["entries"][1]["difference"] == 0 and proof["net_profit"] is None
    with pytest.raises(ValueError, match="COMPARISON_SOURCE"):
        future.compare(work, dict(summary, digest="0" * 64))


def test_context_archive_is_required_again_at_settlement(tmp_path, monkeypatch):
    args = _case(tmp_path.resolve(), monkeypatch, 1)
    work, run, slot, _, _ = args
    folder = work.parents[2] / "market-research-v1/sessions" / run.session(slot)
    page = folder / "context/page-00.json"
    page.write_bytes(page.read_bytes() + b" ")
    with pytest.raises(ValueError):
        future._settle(*args)
    assert not (work / "core/prospective-market.json").exists()


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        ({"killstate": True}, "PRESENT"),
        ({"drawdown": 0.25}, "PRESENT"),
        ({"warmup": False, "drawdown": 0.25}, "UNKNOWN"),
        ({"mid": 0}, "PRESENT"),
        ({"drawdown": 0.2499}, "ABSENT"),
    ],
)
def test_pre_response_reference(facts, expected):
    raw = dict(killstate=False, warmup=True, regime_ok=True, mid=101, drawdown=0)
    assert original._reference(dict(raw, **facts), original.SideState.NEUTRAL_OBSERVE) == expected
