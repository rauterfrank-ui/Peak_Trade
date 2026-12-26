"""No venue contact. Use the actual ranked Demo runtime and an in-process exchange."""

from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
import json
from types import SimpleNamespace
import pytest

from src.ops import slot3_btc_trial_v1 as trial
from src.ops.btc_demo_bounded_host_v1 import digest
from src.ops.btc_demo_session_control_v1 import ENTRY_PROBE_ACTION
from src.ops.btc_demo_runtime_v1 import (
    BtcDemoRuntimeV1,
    _align_entry_histories,
    _entry_funding_fresh,
)
from tests.ops.test_slot3_ranked_xperp_session_v1 import (
    ranked_config as base_config,
    prepared as prepared,
    demo_entry as demo_entry,
    runtime_case as runtime_case,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)


@pytest.fixture
def ranked_config(base_config):
    pin = base_config["fixed_pin"]
    receipt = pin["receipt"]
    canonical = "okx_eea:linear_dated_future:BTC:USD:USD:" + trial.NATIVE.lower()
    receipt["candidate"].update(canonical_instrument_id=canonical, venue_native_id=trial.NATIVE)
    receipt["contract"].update(
        native_id=trial.NATIVE,
        canonical_id=canonical,
        contract_value_currency="BTC",
        expiry="1932451200000",
    )
    pin["receipt_digest"] = digest(receipt)
    return base_config


@pytest.mark.parametrize("lag", ["candles", "g17"])
def test_retry_one_original_only(lag):
    def bar(t):
        return SimpleNamespace(payload=dict(data=[[str(t), "1"], ["300000", "0"]]))

    rows = dict(
        mark=SimpleNamespace(payload=dict(data=[dict(ts="300010")])),
        candles=bar(240000),
        g17=bar(240000),
    )
    rows[lag] = bar(180000)
    calls = []

    def read(pair):
        calls.append(pair)
        return lag, bar(240000)

    for _ in range(2):
        _align_entry_histories(rows, {lag: "original"}, read)
    assert calls == [(lag, "original")]
    rows[lag] = bar(120000)
    _align_entry_histories(rows, {}, pytest.fail)
    assert rows[lag].payload["data"][0][0] == "120000"


def test_ws_card_margin():
    push = SimpleNamespace(received=10)
    assert _entry_funding_fresh(push, 13.999)
    for now in (9, 14, 15, 20):
        assert not _entry_funding_fresh(push, now)


def test_one_trial(runtime_case, monkeypatch):
    fx, start, venue = runtime_case
    cfg = dict(fx.config, schema="btc_demo_bounded_host_preparation.v2")
    session = cfg["session_id"]
    with pytest.raises(ValueError, match="SLOT3_BTC_TRIAL_ACTION"):
        replace(start, action=trial.ACTION, prepared_config_digest=digest(cfg)).validate_v1(
            config=cfg, now_unix=venue.clock
        )
    assert not trial.is_trial(session)
    monkeypatch.setattr(trial, "SESSION_HASH", sha256(session.encode()).hexdigest())
    monkeypatch.setattr(trial, "trial_root", lambda session: fx.root)
    pin = cfg["fixed_pin"]
    pin["receipt"]["manual_selection"] = dict(
        native_id=start.native_id, testnet_root=cfg["testnet_root"]
    )
    pin["receipt_digest"] = digest(pin["receipt"])
    operator = replace(start, action=trial.ACTION, prepared_config_digest=digest(cfg))

    def check(op):
        op.validate_v1(config=cfg, now_unix=venue.clock)

    with pytest.raises(ValueError, match="SLOT3_BTC_TRIAL_SCOPE"):
        check(replace(operator, native_id="BTC-USD_UM_XPERP-310725"))
    from src.ops.full_core_live_path_composition_root_v1 import (
        current_productive_master_v2_runtime_cycle_v1 as core,
    )

    monkeypatch.setattr(
        core,
        "run_productive_ddo_capture_to_offline_export_handoff_v1",
        lambda *a, **kw: pytest.fail("technical demo exported"),
    )
    for op in (
        replace(operator, action=ENTRY_PROBE_ACTION),
        replace(operator, execution_environment="LIVE"),
        replace(operator, lane_id="LANE_4"),
        replace(operator, session_id=session + "2"),
    ):
        with pytest.raises(ValueError):
            check(op)
    check(operator)
    original = venue.candles

    def quiet(mark=False):
        rows = original(mark)
        if not mark:
            for i, row in enumerate(rows):
                row[1:5] = [
                    str(venue.initial_mark * (1 - venue.direction * Decimal("0.00003") * i))
                ] * 4
        return rows

    venue.candles = quiet
    from tests.ops.test_slot3_demo_mark_stream_v1 import Slot3DemoMarkStreamV1, acknowledge

    class IdleStream(Slot3DemoMarkStreamV1):
        def start_v1(self):
            acknowledge(self)

        def next_v1(self, timeout):
            return None

    runtime = BtcDemoRuntimeV1(
        occupied_stream_factory=IdleStream,
        config=cfg,
        signing_handle=fx.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=fx.integrity,
        opener_factory=lambda: venue,
    )
    try:
        runtime.start_or_recover_v1(operator_start=operator)
        with pytest.raises(FileExistsError):
            trial.claim(runtime.root, operator)
        for _ in range(10):
            result = runtime.step_v1()
            if venue.post_count:
                break
            venue.clock += 1
            venue.mark += venue.direction * venue.initial_mark * Decimal("0.0003")
        p = runtime.root / "instrument-cards/LANE_3/latest.json"
        a = json.loads(p.read_bytes())["body"]["master_v2"]["prepared_input"]
        assert a["policy_versions"]["slot3_entry_profile"] == trial.PROFILE
        assert a["policies"]["directional"]["confirmation_signal_threshold"] == 0.002
        assert a["regime_id"] == "trending"
        assert venue.post_count == 1, result
        assert runtime.registration.first_booking_utc is None
        venue.clock += 1
        runtime.step_v1()
        assert runtime.registration.first_booking_source
        assert venue.post_count == 1
        assert trial.trial_bound(runtime.bound)
        from src.learning.deterministic_decision_outcome_v0.ledger_v0 import AppendOnlyDdoLedgerV0

        ledger = runtime.root / "testnet-state/LANE_3/ddo/ddo_ledger_v0.jsonl"
        assert ledger.stat().st_size > 0
        AppendOnlyDdoLedgerV0(ledger).verify_integrity()
    finally:
        runtime.close()
