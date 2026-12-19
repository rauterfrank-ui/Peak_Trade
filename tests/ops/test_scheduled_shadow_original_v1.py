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

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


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
        measurement=dict(forecast=pin, decision_at=future._z(at + timedelta(minutes=1))),
        decision="original",
        observed_at=future._z(start + timedelta(hours=2)),
        known_at=(received + timedelta(seconds=1)).isoformat(),
    )
    b.update(change)
    publish_v1(work.parent / "first-observed.json", b)
    publish_v1(
        work / "core/observation.json",
        dict(
            binding=b,
            admission="trial",
            outcome=dict(
                horizon_start=future._z(start),
                horizon_end=future._z(start + timedelta(hours=2)),
                log_return=math.log((100 + day % 3) / 100),
            ),
        ),
    )
    request = read_v1(folder / "plan.json")["request"]
    request["market_identity"]["dataset_generation"] = "archived-okx-mark-minute-replay-v1"
    source = future.recorded.measure_recorded_market_horizon_v1(
        archive=future.read_captured_mark_archive_v1(work.parent / "o4"),
        request=request,
        evaluated_at_utc=future._z(received),
    )
    sample = dict(
        decision="original",
        decision_at=future._z(at + timedelta(minutes=1)),
        known_at=b["known_at"],
        source_observation=source,
    )
    return work, run, slot, dict(forecast=pin), sample


@pytest.mark.parametrize("slot", [1, 4])
@pytest.mark.parametrize("waiting", [False, True])
@pytest.mark.parametrize("missing", ["context", "forecast"])
def test_frozen_measurement_retries_on_service_tick(tmp_path, monkeypatch, slot, waiting, missing):
    from scripts.ops import (
        admit_scheduled_learning_v1 as admit,
        paper_clock_feedback_v1 as clock,
        scheduled_double_play_study_v1 as turns,
        scheduled_learning_economics_v1 as economics,
        scheduled_rejection_feedback_v1 as rejected,
    )

    root = tmp_path.resolve()
    work, run, _, item, sample = _case(root, monkeypatch, 1, slot)
    item.update(review_key=work.parent.name, manifest_digest="a" * 64, status="O4_DUE_UNVERIFIED")
    key = str(slot)
    items = {str(n): dict(status="NOT_REQUESTED") for n in range(1, 6)}
    items[key] = item
    items["2"] = dict(status="CLOSED_EPISODES_FOR_REVIEW")
    if waiting:
        items["3"] = dict(status="QUEUED")
    publish_v1(work / "chain.json", dict(status="MECHANISM_PASS"))
    monkeypatch.setattr(admit, "STORE", root)
    monkeypatch.setattr(admit, "_require_current_receiver", lambda rev: None)
    monkeypatch.setattr(admit, "checked_run", lambda rid, rev: run)
    monkeypatch.setattr(
        admit.review, "prepare", lambda *args: dict(available_run_ids=[run.id], slots=items)
    )
    monkeypatch.setattr(rejected, "supplement", lambda *args: None)
    monkeypatch.setattr(clock, "supplement", lambda *args, **kw: None)

    def measure(*args):
        args[-1]["digest"] = "mock"
        return dict(status="OFFLINE_VERIFIED")

    monkeypatch.setattr(economics, "supplement", measure)
    monkeypatch.setattr(economics, "_paths", lambda *args: None)
    monkeypatch.setattr(economics, "verify_receipt", lambda *args: None)
    monkeypatch.setattr(economics, "check_snapshot", lambda *args: None)
    monkeypatch.setattr(turns, "supplement", lambda *args: dict(status="DEVELOPMENT"))
    visits = []

    def verified(r, s, source, *, research):
        assert research and r == run and source == items[str(s)]
        visits.append(s)
        return [dict(status="RESEARCH_VERIFIED", mechanism="MECHANISM_PASS")]

    def measure(r, s, source, result):
        assert (r, s) == (run, slot)
        result["prospective"] = future._settle(work, r, s, source, sample)

    monkeypatch.setattr(admit, "_slot", verified)
    monkeypatch.setattr(admit, "_original_review", measure)
    done, progress = set(), {}

    def tick():
        return admit.poll(run.sha, completed=done, progress=progress, research=True)["runs"]

    base = root / "market-research-v1"
    path = base / "sessions" / run.session(slot) / "context/capture.json"
    if missing == "forecast":
        (path,) = (base / "evidence").rglob("forecast.json")
    saved = path.rename(path.with_suffix(".missing"))
    report = work / "core/prospective-market.json"
    first = tick()[run.id][key][0]
    assert first["prospective"]["status"] == "UNAVAILABLE"
    assert not report.exists() and not done and key not in progress[run.id]
    # The second failure must not become final either. Keep the finished Paper sibling.
    assert tick()[run.id][key][0]["prospective"]["status"] == "UNAVAILABLE"
    assert not done and not report.exists()
    saved.rename(path)
    measured = tick()[run.id][key][0]["prospective"]
    assert measured["status"] == "BENCHMARK_MEASURED"
    assert measured["realized"] == sample["source_observation"]["measurement"]["log_return"]
    assert measured["authority"] == "NONE" and not measured["decision_consumption_proven"]
    assert bool(done) == (not waiting)
    if waiting:
        assert key in progress[run.id]
        items["3"]["status"] = "TESTNET_DIAGNOSTIC"
        assert tick()[run.id][key][0]["prospective"] == measured
    assert done == {run.id} and not progress and not tick()
    assert visits == [slot, 2, slot, slot]
    assert len(list((base / "development").glob("*.json"))) == int(slot == 1)
    (ack,) = (base / "evidence").rglob("calibration_ack.json")
    pinned = report.read_bytes(), ack.read_bytes()
    done.clear()
    assert tick()[run.id][key][0]["prospective"] == measured
    assert (report.read_bytes(), ack.read_bytes()) == pinned


@pytest.mark.parametrize(
    ("dispatch", "error", "retry"),
    [
        ("UNAVAILABLE", FileNotFoundError(), False),
        ("NOT_SCHEDULED_HOST", OSError(), False),
        ("FROZEN", ValueError("FORECAST_WINDOW"), False),
        ("FROZEN", ValueError("FORECAST_DISPATCH"), False),
        ("FROZEN", ValueError("SOURCE_SHA256_MISMATCH"), False),
        ("FROZEN", ValueError("PAUSED"), True),
        ("FROZEN", OSError("TEMPORARY"), True),
        ("FROZEN", ValueError("MODEL_ARTIFACT_NOT_FOUND"), True),
        ("FROZEN", ValueError("ORIGINAL_MARKET_JOB_NOT_FOUND"), True),
    ],
)
def test_forecast_retry_requires_existing_pin_and_unavailable_source(
    tmp_path, monkeypatch, dispatch, error, retry
):
    from scripts.ops import admit_scheduled_learning_v1 as admit

    def unavailable(*args):
        raise error

    monkeypatch.setattr(admit, "STORE", tmp_path.resolve())
    monkeypatch.setattr(admit, "_original_review", unavailable)
    run = Run(1, "a" * 40, 42, 1)
    item = dict(review_key="b" * 64, manifest_digest="c" * 64, forecast=dict(status=dispatch))
    row = dict(status="RESEARCH_VERIFIED", economics_study=dict(status="OFFLINE_VERIFIED"))
    admit._shadow_reviews(run, 1, item, row)
    assert row["prospective"]["status"] == "UNAVAILABLE"
    assert admit._finished("1", [row], research=True) is not retry
    assert row["economics_study"] == dict(status="OFFLINE_VERIFIED")


def test_forecast_retry_after_registration_reuses_measurement_and_model(tmp_path, monkeypatch):
    from scripts.ops import admit_scheduled_learning_v1 as admit

    root = tmp_path.resolve()
    base = root / "market-research-v1"
    monkeypatch.setattr(admit, "STORE", root)
    for day in range(1, 6):
        assert future._settle(*_case(root, monkeypatch, day))["initial_model"] is None
    work, run, slot, item, sample = _case(root, monkeypatch, 6)
    item.update(review_key=work.parent.name, manifest_digest="a" * 64)

    def settle(r, s, source, result):
        result["prospective"] = future._settle(work, r, s, source, sample)

    def review():
        row = dict(status="RESEARCH_VERIFIED", economics_study=dict(status="OFFLINE_VERIFIED"))
        admit._shadow_reviews(run, slot, item, row)
        return row

    register = future._register

    def interrupt(*args):
        register(*args)
        raise OSError("AFTER_REGISTRATION")

    monkeypatch.setattr(admit, "_original_review", settle)
    with monkeypatch.context() as mp:
        mp.setattr(future, "_register", interrupt)
        failed = review()
    assert failed["prospective"]["reason"] == "AFTER_REGISTRATION"
    assert not admit._finished("1", [failed], research=True)
    assert (work / "core/prospective-market.json").is_file()
    assert len(list((base / "versions").glob("*.json"))) == 1
    snapshot = {p: p.read_bytes() for p in root.rglob("*.json")}
    recovered = review()
    assert admit._finished("1", [recovered], research=True)
    assert {p: p.read_bytes() for p in root.rglob("*.json")} == snapshot
    validation = future._settle(*_case(root, monkeypatch, 7, 4))
    assert validation["model"] == recovered["prospective"]["initial_model"]
    assert validation["status"] == "OLS_MEASURED"
    assert len(list((base / "development").glob("*.json"))) == 6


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


@pytest.mark.parametrize(("mid", "drawdown"), [(101, 0), (0.012345678901234567, 0.0)])
def test_full_reference_is_replayed_and_bound_only_once(tmp_path, monkeypatch, mid, drawdown):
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
            mid=mid,
            drawdown=drawdown,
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
    assert original._now().endswith("Z")
    monkeypatch.setattr(original, "_now", trials.feedback._now)

    def interrupt(*args, **kwargs):
        raise RuntimeError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(original.cycle, "bind_safety_review", interrupt)
        with pytest.raises(RuntimeError, match="interrupted"):
            original.audit(work, evidence, item, run)
    assert not (work / "core/original-cycles.json").exists()
    report = original.audit(work, evidence, item, run)
    assert report == original.audit(work, evidence, item, run)
    # Resume the earlier partial state with the exact cycle file, no safety review.
    review = work / "core/safety-review.json"
    saved = review.read_bytes()
    review.unlink()
    assert report == original.audit(work, evidence, item, run)
    assert review.read_bytes() == saved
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
    ack_path = next(tmp_path.rglob("calibration_ack.json"))
    saved = ack_path.read_bytes()
    ack = json.loads(saved)
    del ack["exact_content_digest"]
    ack["calibration_result"]["error"] += 0.1
    ack_path.write_bytes(future.bytes_v1(future.seal_v1(ack)))
    with pytest.raises(ValueError, match="NUMERIC_READBACK_MISMATCH"):
        future.compare(work, summary)
    ack_path.write_bytes(saved)
    path = work / "core/prospective-market.json"
    forged = dict(read_v1(path), forecast=-report["forecast"])
    path.unlink()
    publish_v1(path, forged)
    with pytest.raises(ValueError, match="COMPARISON_CALIBRATION"):
        future.compare(work, summary)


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


def test_snapshot_is_lossless_and_preserves_old_integer_pins():
    proof = dict(reference=dict(mid=101, drawdown=0), side_state="observe")
    legacy = original.ks.canonical_json_dumps_v0(
        dict(reference=proof["reference"], side="observe", case="id")
    )
    assert original._snapshot(proof, "id") == legacy.encode()
    values = (101.0, math.nextafter(101.0, 0), 0.0, -0.0, 5e-324)
    snapshots = set()
    for value in values:
        proof["reference"]["mid"] = value
        snapshot = original._snapshot(proof, "id")
        assert proof["reference"]["mid"].hex() == value.hex()
        assert json.loads(snapshot)["reference"]["mid"] == {"binary64": value.hex()}
        snapshots.add(snapshot)
    assert len(snapshots) == len(values) and legacy.encode() not in snapshots
    for bad in (True, float("inf"), float("nan"), "101", {"binary64": (101.0).hex()}):
        proof["reference"]["mid"] = bad
        with pytest.raises(ValueError, match="GUARD_REFERENCE"):
            original._snapshot(proof, "id")


@pytest.mark.parametrize(
    ("fault", "error"),
    [
        ("early", "ARCHIVE_RESPONSE_NOT_YET_AVAILABLE"),
        ("future", "FORECAST_CLOCK"),
        ("stale", "MARKET_MEASUREMENT_STALE"),
        ("end", "FORECAST_CLOCK"),
        ("pin", "FORECAST_CLOCK"),
        ("sample", "FORECAST_CLOCK"),
        ("receipt", "FORECAST_MEASUREMENT"),
        ("price", "FORECAST_MEASUREMENT"),
        ("generation", "FORECAST_MEASUREMENT"),
    ],
)
def test_forecast_rejects_bad_cut_or_source_before_calibration(tmp_path, monkeypatch, fault, error):
    root = tmp_path.resolve()
    options = {
        "early": dict(known_at="2026-10-01T14:00:03.999999999Z"),
        "future": dict(known_at="2026-10-01T14:00:09.000000001Z"),
        "stale": dict(known_at="2026-10-01T14:10:00.000000001Z"),
        "end": dict(observed_at="2026-10-01T14:00:01Z"),
    }
    args = _case(root, monkeypatch, 1, **options.get(fault, {}))
    work, _, _, _, sample = args
    source = sample["source_observation"]
    if fault == "early":
        # A forged earlier receipt must not override the archive's response time.
        source["evaluated_at_utc"] = sample["known_at"]
    elif fault == "stale":
        monkeypatch.setattr(future, "_now", lambda: datetime(2026, 10, 2, tzinfo=timezone.utc))
    elif fault == "pin":
        path = work.parent / "first-observed.json"
        pin = read_v1(path)
        path.unlink()
        publish_v1(path, dict(pin, known_at="2026-10-01T14:00:06Z"))
    elif fault == "sample":
        sample["known_at"] = "2026-10-01T14:00:06Z"
    elif fault == "receipt":
        source["source_receipts"][0]["source_ref"] += "-foreign"
    elif fault == "generation":
        source["request"]["market_identity"]["dataset_generation"] = "foreign"
        for row in source["source_receipts"]:
            row["dataset_generation"] = "foreign"
    elif fault == "price":
        source["measurement"]["start_price"] = 111
    with pytest.raises(ValueError, match=error):
        future._settle(*args)
    assert not (work / "core/prospective-market.json").exists()
    assert not list(root.rglob("calibration_ack.json"))
    assert not list(root.rglob("measurement.json"))
    assert not (root / "market-research-v1/development").exists()
    assert not (root / "market-research-v1/roles").exists()


@pytest.mark.parametrize("suffix", ["Z", "+00:00", "-00:00"])
def test_archive_cutoff_retains_nanoseconds_and_inclusive_limits(tmp_path, monkeypatch, suffix):
    work, _, _, _, sample = _case(tmp_path.resolve(), monkeypatch, 1)
    source = sample["source_observation"]
    archive = future.read_captured_mark_archive_v1(work.parent / "o4")

    def measure(clock):
        return future.recorded.measure_recorded_market_horizon_v1(
            archive=archive, request=source["request"], evaluated_at_utc=clock
        )

    for time in ("14:00:04.000000000", "14:00:04.000000001", "14:10:00.000000000"):
        cutoff = "2026-10-01T" + time + suffix
        observation = measure(cutoff)
        assert observation["evaluated_at_utc"] == cutoff
        assert observation["measurement"] == source["measurement"]
    with pytest.raises(ValueError, match="ARCHIVE_RESPONSE_NOT_YET_AVAILABLE"):
        measure("2026-10-01T14:00:03.999999999" + suffix)
    with pytest.raises(ValueError, match="MARKET_MEASUREMENT_STALE"):
        measure("2026-10-01T14:10:00.000000001" + suffix)


def test_archive_cutoff_rejects_non_utc_and_malformed_clocks(tmp_path, monkeypatch):
    work, _, _, _, sample = _case(tmp_path.resolve(), monkeypatch, 1)
    archive = future.read_captured_mark_archive_v1(work.parent / "o4")
    for time in ("15:00:04+01:00", "14:00:04", "14:00:04.0000000001Z", "25:00:04Z"):
        with pytest.raises(ValueError, match="UTC_INSTANT_INVALID"):
            future.recorded.measure_recorded_market_horizon_v1(
                archive=archive,
                request=sample["source_observation"]["request"],
                evaluated_at_utc="2026-10-01T" + time,
            )


def test_known_at_response_boundary_and_retry_after_expiry(tmp_path, monkeypatch):
    args = _case(tmp_path.resolve(), monkeypatch, 1, known_at="2026-10-01T14:00:04Z")
    report = future._settle(*args)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*.json")}
    monkeypatch.setattr(future, "_now", lambda: datetime(2026, 10, 5, tzinfo=timezone.utc))
    assert future._settle(*args) == report
    assert {p: p.read_bytes() for p in tmp_path.rglob("*.json")} == before


def test_admitted_receipt_cannot_be_substituted(tmp_path, monkeypatch):
    from scripts.ops.run_integrated_paper_shadow_observation_wallclock_session_v1 import (
        SHADOW_OUTCOME_RECEIPT_SCHEMA,
    )
    from src.experiments import scheduled_learning_continuation_v1 as continuation

    work, run, slot, item, sample = _case(tmp_path.resolve(), monkeypatch, 2)
    receipt = dict(
        authority="NONE",
        schema_version=SHADOW_OUTCOME_RECEIPT_SCHEMA,
        market_observation=sample.pop("source_observation"),
        shadow_decision=dict(decision_event_ref=sample["decision"]),
    )
    source = future.seal_v1(receipt)
    sample["source"] = source["exact_content_digest"]
    monkeypatch.setattr(continuation, "_sample", lambda w: sample)
    path = work.parent / "outcome.json"
    path.write_bytes(
        future.bytes_v1(
            future.seal_v1(dict(receipt, shadow_decision=dict(decision_event_ref="foreign")))
        )
    )
    with pytest.raises(ValueError, match="FORECAST_RECEIPT"):
        future.settle(work, run, slot, item)
    assert not list(tmp_path.rglob("calibration_ack.json"))
    path.write_bytes(future.bytes_v1(source))
    assert future.settle(work, run, slot, item)["status"] == "BENCHMARK_MEASURED"


def test_i30_reader_refuses_redirects_and_resealed_sources(tmp_path, monkeypatch):
    from scripts.ops import verify_shadow_feedback_i30_v1 as check

    root = tmp_path.resolve()
    store = root / "store"
    monkeypatch.setattr(check, "STORE", store)
    session = check.RUN.session(1)
    case, learning, _ = check.SHADOW[session]
    path = store / session / case / "research/core/observation.json"
    publish_v1(path, dict(binding={}, learning_digest=learning))
    before = path.read_bytes()
    with pytest.raises(ValueError, match="I30_OBSERVATION"):
        check._copy(1, root / "copy")
    assert path.read_bytes() == before
    link = root / "redirect"
    link.symlink_to(path)
    with pytest.raises(ValueError, match="I30_PATH"):
        check._bytes(link)


def test_i30_classifies_only_guarded_typed_cycles(tmp_path):
    from scripts.ops import verify_shadow_feedback_i30_v1 as check

    root = tmp_path.resolve()
    name = "bridge_cycle_ledger.jsonl"
    row = dict(
        session_id="trial",
        intended_action=dict(intended_side="HOLD"),
        fill_id=None,
        forced_wiring=False,
        decision_outcome="observe",
    )
    rows = [
        dict(row, cycle_index=1, reason_codes=["warmup_required"]),
        dict(row, cycle_index=2, reason_codes=["typed_volatility_estimate_missing"]),
        dict(
            row,
            cycle_index=3,
            canonical_market_context_typed_estimate_present=True,
            shadow_guard_v1={},
        ),
    ]

    def bound():
        raw = "\n".join(map(json.dumps, rows)).encode()
        (root / name).write_bytes(raw)
        manifest = (sha256(raw).hexdigest() + "  " + name + "\n").encode()
        (root / "evidence_manifest.sha256").write_bytes(manifest)
        return dict(manifest=sha256(manifest).hexdigest(), session="trial", events=[dict(cycle=3)])

    ledger = bound()
    assert check._coverage(root, ledger) == dict(
        hold=3, typed=1, breakdown=dict(warmup=1, missing_volatility=1, observe=1)
    )
    with pytest.raises(ValueError, match="I30_COVERAGE"):
        check._coverage(root, dict(ledger, events=[dict(cycle=2)]))
    rows[0]["fill_id"] = "unexpected"
    with pytest.raises(ValueError, match="I30_ACTION"):
        check._coverage(root, bound())
    rows[0]["fill_id"] = None
    del rows[-1]["shadow_guard_v1"]
    with pytest.raises(ValueError, match="I30_GUARD_COVERAGE"):
        check._coverage(root, bound())
