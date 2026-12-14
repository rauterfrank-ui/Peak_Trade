"""Isolated session stops with the original readers, test clock and fake transport."""

import json
import pytest
from tests.ops import test_integrated_paper_shadow_observation_wallclock_session_execution_v1 as w
from tests.ops.test_managed_fault_recovery_v1 import _provision
from src.ops.filegate_recovery_authority_v1 import FilegateRecoveryScopeV1
from src.ops.gates.risk_gate import kill_switch_should_block_trading


@pytest.mark.parametrize(
    "mode,cycles,trigger",
    [
        ("normal", 5, None),
        ("mark5", 5, None),
        ("mark6", 0, "MARKET_DATA_STALE"),
        ("lag", 0, "STALE_DATA"),
        ("pause", 1, "HEARTBEAT_LOSS"),
        ("pause_gap", 1, "HEARTBEAT_LOSS"),
        ("gap", 1, "DATA_GAP"),
        ("boundary", 5, None),
        ("slow_fetch", 0, "HEARTBEAT_LOSS"),
    ],
)
def test_wallclock_stop_scope(mode, cycles, trigger, tmp_path, monkeypatch):
    monkeypatch.setenv("PEAK_TRADE_O7_LIVE_OHLCV_BRIDGE_ENABLED", "0")
    monkeypatch.delenv("PEAK_KILL_SWITCH", raising=False)
    clock = w.FakeClock()
    writer, *_ = _provision(
        tmp_path,
        monkeypatch,
        FilegateRecoveryScopeV1("fixture", "SHADOW", "host", (w.ETH_I17.native_id,), "c" * 64),
        clock.time,
        {"R01", "R02"},
    )
    old = writer.read_v1()
    assert old["state"] == "ACTIVE" and not kill_switch_should_block_trading()
    prereg = w._load_wallclock_prereg()
    token = w._material()
    artifact = w._write_v2_auth(tmp_path, prereg=prereg, token=token)
    fake = w._fake_ticker_fetcher(clock=clock)

    def fetch(url, *args, **kwargs):
        status, body, headers = fake(url, *args, **kwargs)
        if mode in ("lag", "slow_fetch") and "/market/ticker" in url:
            clock.sleep(6 if mode == "lag" else 16)
        if "mark-price" in url and mode.startswith("mark"):
            doc = json.loads(body)
            row = doc["data"][0]
            row["ts"] = str(int(row["ts"]) - int(mode[-1]) * 1000)
            body = json.dumps(doc).encode()
        return status, body, headers

    def sleep(seconds):
        clock.sleep({"pause": 16, "pause_gap": 16, "boundary": 15, "gap": 11}.get(mode, seconds))

    cfg = w.WallclockRuntimeConfigV1(
        max_cycles=5,
        poll_interval_seconds=0.25,
        min_quality_window_seconds=0,
        **({"max_gap_seconds": 20} if mode in ("pause", "boundary") else {}),
    )
    rt = w.WallclockSessionRuntimeV1(
        evidence_root=tmp_path / "ev",
        transport=w.EeaPublicMdTransportV1(fetcher=fetch, sleep=clock.sleep, environ={}),
        config=cfg,
        clock_wall=clock.time,
        clock_mono=clock.monotonic,
        sleep=sleep,
        repo_root=w.REPO_ROOT,
    )
    result = rt.run(
        prereg=prereg,
        go=w._load_wallclock_go(),
        confirm_token=token,
        artifact_path=artifact,
        expected_repository_sha=w.SHA,
        fingerprint_ledger_path=tmp_path / "fp.ledger",
    )
    assert not result.orders_submitted and not result.paper_execution and result.consumed
    assert writer.read_v1() == old and not kill_switch_should_block_trading()
    assert result.cycle_count == cycles
    assert result.terminal_verdict == ("ABORT" if trigger else "PASS")
    root = tmp_path / "ev"
    shutdown = json.loads((root / "shutdown_reason.json").read_text())
    assert shutdown["killstate"] == rt.killstate.to_dict()
    assert shutdown["killstate"]["last_trigger"] == (trigger or "")
    if trigger:
        events = [
            json.loads(line) for line in (root / "killstate_events.jsonl").read_text().splitlines()
        ]
        assert events == shutdown["killstate"]["events"]
        assert [e["trigger"] for e in events] == [trigger]
        if mode == "mark6":
            assert events[0]["detail"].startswith("MARKET_DATA_STALE:")
        if trigger == "HEARTBEAT_LOSS":
            beats = (root / "heartbeat.jsonl").read_text().splitlines()
            assert len(beats) == 1
            assert events[0]["mono_ts"] - json.loads(beats[0])["mono_ts"] == 16
