"""Offline-only checks with fake clocks, no exchange or authority."""

from datetime import timedelta
import time

import pytest

from scripts.ops import scheduled_shadow_effect_v1 as effect
from scripts.ops import scheduled_double_play_source_v1 as paper
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1 import (
    session_runtime_v1 as runtime,
)
from tests.ops.test_scheduled_shadow_original_v1 import _case, original, captured_decision, read_v1


def test_dns_budget(tmp_path):
    now = [100.0]

    def sleep(n):
        now[0] += n

    host = runtime.WallclockSessionRuntimeV1(
        evidence_root=tmp_path, transport=None, clock_mono=lambda: now[0], sleep=sleep
    )
    host.state = runtime.WallclockSessionState.RUNNING

    def retry():
        return host._dispatch_reconnectable_transport_error_v1(
            msg="FETCH_FAILED:DNS_RESOLUTION_FAILED:unavailable",
            session_id="shadow",
            now_mono=now[0],
        )

    for _ in range(10):
        assert retry() == "continue"
    assert now[0] == 163 and host._post_reconnect_reconciliation_required
    assert retry() == "abort"
    assert host.killstate.events[-1].trigger == "RECONNECT_BUDGET_EXCEEDED"


def test_kill_with_executable_entry():
    from trading.master_v2.replay_execution_safety_contract_v1 import (
        derive_replay_execution_safety_v1,
        typed_enter_hold_required_v1,
    )

    _, records, bundle, _ = captured_decision()
    inp = original.dp.reconstruct_typed_double_play_entry_exit_policy_input_v1(
        records[bundle.input_evidence_ref]
    )
    assert (
        records[bundle.observation_ref]["producer_canonical_payload"]["decision_outcome"]
        == "enter_long"
    )
    for hard in (False, True):
        side = original.SideState.KILL_ALL if hard else original.SideState.NEUTRAL_OBSERVE
        start = time.perf_counter_ns()
        common = dict(
            safety_mode=inp.safety_mode,
            safety_exit_signal=inp.safety_exit_signal,
            trading_gate=inp.trading_gate,
            safety_decision_allowed=True,
        )
        states = dict(
            position_state=inp.position_state, reconciliation_state=inp.reconciliation_state
        )
        ctx = original.ks.SafetyKernelOfflineReplayContextV0(
            **common, **states, killswitch_blocked=hard
        )
        kernel = original.ks.evaluate_offline_safety_kernel_boundary_v0(
            ctx, decision_outcome="enter_long"
        )
        args = dict(
            **common, side_state=side, hard_risk_reduction_signal=inp.hard_risk_reduction_signal
        )
        mode = original.switch.derive_killswitch_boundary_mode_v0(**args)
        switch = original.switch.evaluate_offline_killswitch_boundary_v0(
            original.switch.KillSwitchBoundaryOfflineReplayContextV0(
                **args, **states, boundary_mode=mode, killswitch_active=mode.value != "normal"
            ),
            decision_outcome="enter_long",
        )
        guard = derive_replay_execution_safety_v1(
            safety_boundary=kernel, killswitch_boundary=switch
        )
        blocked = typed_enter_hold_required_v1(guard)
        elapsed = time.perf_counter_ns() - start
        assert elapsed >= 0 and blocked is hard
        print("hard", hard, "elapsed_ns", elapsed)


def test_paired():
    a = dict(
        start="a",
        end="b",
        currency="USDT",
        params={"fee": 2},
        run=7,
        assignment=dict(selected_rank=1, venue_native_id="A", ranking_digest="a"),
        delta=dict(equity="-1.7"),
    )
    b = dict(
        a,
        assignment=dict(selected_rank=4, venue_native_id="B", ranking_digest="b"),
        delta=dict(equity="-1.2"),
    )
    assert effect.paired(a, b)["simulated_equity_difference"] == "-0.5"
    for bad in (
        dict(currency="USD"),
        dict(run=9),
        dict(delta=None),
        dict(start="x"),
        dict(params={}),
    ):
        with pytest.raises(ValueError):
            effect.paired(a, dict(b, **bad))


def test_later_entry(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    work, run, slot, item, _ = _case(root, monkeypatch, 2)
    folder = root / "market-research-v1/sessions" / run.session(slot)
    plan = read_v1(folder / "plan.json")
    link = read_v1(folder / "link.json")
    assert effect.fw.digest_v1(link) == item["forecast"]["digest"]
    first, second, third = link["schedule"]["targets"]
    assert effect._utc(second) == effect._utc(first) + effect.HOUR
    assert effect._utc(third) == effect._utc(first) + 2 * effect.HOUR
    entries = [dict(decision="a", side="SELL")]
    assert effect._window(work, run, plan, second, entries, 1)["status"] == "PENDING"
    monkeypatch.setattr(
        effect.fw, "_now", lambda: effect._utc(second) + 2 * effect.HOUR + timedelta(seconds=601)
    )
    assert effect._window(work, run, plan, second, entries, 1)["status"] == "EXPIRED"


def test_trigger_cannot_guess():
    from types import SimpleNamespace

    market = SimpleNamespace(source_hashes={"mark": "late"})
    for matches in ([], ["a", "b"]):
        with pytest.raises(ValueError, match="TURN_TRIGGER_SOURCE"):
            paper._trigger(
                None,
                None,
                None,
                dict(mark_hash="original", received=3),
                market,
                True,
                {("original", 3): matches},
            )


def test_measured_after_dispatch_hour(tmp_path, monkeypatch):
    from tests.ops.test_scheduled_shadow_original_v1 import capture
    import json
    from shutil import copyfile

    root = tmp_path.resolve()
    work, run, slot, item, _ = _case(root, monkeypatch, 2)
    folder = root / "market-research-v1/sessions" / run.session(slot)
    plan = read_v1(folder / "plan.json")
    target = effect.schedule(plan)["targets"][1]
    copyfile(folder / "binding.json", work.parent / "binding.json")
    end = effect._utc(target) + 2 * effect.HOUR
    at = end + timedelta(seconds=30)

    def fetch(query):
        rows = []
        for i in range(int(query["limit"])):
            tick = int(query["after"]) - (i + 1) * 60000
            price = "100" if tick < (end.timestamp() - 3600) * 1000 else "102"
            rows.append([str(tick), price, price, price, price, "1"])
        return 200, json.dumps(dict(code="0", data=rows)).encode()

    monkeypatch.setattr(capture, "_utc_now", lambda: effect._z(at))
    monkeypatch.setattr(effect.fw, "_now", lambda: at)
    monkeypatch.setattr(
        effect.fw,
        "capture_public_mark_window_v1",
        lambda **kw: capture.capture_public_mark_window_v1(**kw, fetch_page=fetch),
    )
    effect.publish_v1(work / "core/entry-schedule.json", dict(ends=[effect._z(end)]))
    assert effect.due(work)
    args = work, run, plan, target, [dict(side="SELL", decision="A")], plan["prior_hour"]
    result = effect._window(*args)
    assert result["realized"] > 0 and result["net_profit"] is None
    assert result == effect._window(*args) and not effect.due(work)


def test_tight_dns_window(tmp_path):
    now = [0.0]

    def sleep(n):
        now[0] += n

    host = runtime.WallclockSessionRuntimeV1(
        evidence_root=tmp_path, transport=None, clock_mono=lambda: now[0], sleep=sleep
    )
    host.state = runtime.WallclockSessionState.RUNNING
    host.config.max_reconnect_window_seconds = 0.25
    assert (
        host._dispatch_reconnectable_transport_error_v1(
            msg="FETCH_FAILED:DNS_RESOLUTION_FAILED:unavailable", session_id="shadow", now_mono=0
        )
        == "abort"
    )
    assert now == [0.25] and host.reconnect_success_count == 0
