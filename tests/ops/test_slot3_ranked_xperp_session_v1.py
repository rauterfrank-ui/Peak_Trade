"""Slot 3 ranked XPERP contract through the bounded TESTNET session owners."""

from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

from src.ops.btc_demo_runtime_v1 import configured_demo_bound_v1
from tests.ops import test_btc_demo_bounded_host_v1 as bounded
from tests.ops.test_btc_demo_bounded_host_v1 import runtime_case as runtime_case
from tests.ops import test_current_usdc_xperp_financial_admission_v1 as financial
from tests.ops.test_btc_demo_entry_submit_v1 import (
    entry_send as entry_send,
    no_network as no_network,
)
from tests.ops.test_btc_testnet_original_execution_receipt_v1 import (
    original_testnet_entry as original_testnet_entry,
)
from tests.ops.test_btc_demo_session_close_v1 import (
    expired_position as expired_position,
    test_confirmed_session_close_books_cash_releases_once_and_cold_reproves as confirm_close,
)
from tests.ops._current_post_safety_fixture_v1 import (
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)
from tests.ops.test_slot3_demo_delivery_submit_v1 import ranked_entry_case
from tests.ops.test_slot3_demo_ranked_binding_v1 import prepared as prepared


@pytest.fixture
def ranked_config(prepared):
    native = "KAITO-USD_UM_XPERP-310725"
    canonical = "okx_eea:linear_dated_future:KAITO:USD:USD:" + native.lower()
    pin = prepared["fixed_pin"]
    receipt = pin["receipt"]
    receipt["candidate"].update(canonical_instrument_id=canonical, venue_native_id=native)
    receipt["contract"].update(
        native_id=native,
        canonical_id=canonical,
        contract_value="1",
        lot_size="1",
        minimum_contracts="1",
        tick_size="0.0001",
        contract_value_currency="KAITO",
        expiry="1942732800000",
        rule_type="xperp",
    )
    receipt["minimum_lot"]["quantity"] = "1"
    pin["receipt_digest"] = bounded.digest(receipt)
    policy = (
        Path(__file__).resolve().parents[2]
        / "docs/ops/specs/BOUNDED_MULTISLOT_TEST_ENTRY_BUDGET_V11.json"
    )
    return dict(
        prepared,
        schema="btc_demo_bounded_host_preparation.v1",
        testnet_root="/unused",
        entry_budget_policy_path=str(policy),
        entry_budget_policy_sha256=sha256(policy.read_bytes()).hexdigest(),
        signer_service="PeakTrade-Slot3-Demo-BTC",
        signer_fields=dict(api_key="api-key", api_secret="secret", passphrase="passphrase"),
        processing_poll_seconds=2,
        close_confirmation_timeout_seconds=120,
    )


@pytest.fixture(params=[1, -1], ids=["long", "short"])
def demo_entry(ranked_config, tmp_path, monkeypatch, request):
    terms = ranked_config["fixed_pin"]["receipt"]["contract"]
    row = dict(
        financial.instrument(asset=terms["contract_value_currency"]),
        instId=terms["native_id"],
        ctVal=terms["contract_value"],
        ruleType=terms["rule_type"],
        tickSz=terms["tick_size"],
        lotSz=terms["lot_size"],
        minSz=terms["minimum_contracts"],
        expTime=terms["expiry"],
    )
    yield from ranked_entry_case(tmp_path, monkeypatch, request.param, ranked_config, row, 16, 0.16)


@pytest.mark.parametrize("expired_position", [1], indirect=True)
def test_ranked_entry_fill_switch_close(expired_position, tmp_path, monkeypatch):
    confirm_close(expired_position, tmp_path, monkeypatch, "ack")


def test_registration_and_cold_start(ranked_config, tmp_path):
    cfg = dict(ranked_config, testnet_root=str(tmp_path / "isolated-host"))
    bound = configured_demo_bound_v1(cfg)
    now = datetime.now(timezone.utc)
    start = bounded.BtcDemoHostStartV1(
        cfg["session_id"],
        bounded.digest(cfg),
        now.isoformat(),
        (now + timedelta(seconds=60)).isoformat(),
        native_id=bound.venue_native_id,
    )
    handle = bounded.bind_already_held_k1_venue_auth_session_v1(
        api_key="fixture-key",
        api_secret="fixture-secret",
        passphrase="fixture-phrase",
        execution_environment="TESTNET",
    )
    backend = bounded.MockCurrentProductive29PIntegrityBackendV1(
        origin_main=cfg["repository_sha"], head=cfg["repository_sha"], drift=""
    )
    try:
        for attempt in range(2):
            runtime = bounded.BtcDemoRuntimeV1(
                config=cfg,
                signing_handle=handle,
                clock=now.timestamp,
                execution_integrity_backend=backend,
            )
            try:
                if attempt == 0:
                    with pytest.raises(ValueError, match="START_SCOPE_MISMATCH"):
                        runtime.start_or_recover_v1(
                            operator_start=replace(start, native_id="BTC-USD_UM_XPERP-310328")
                        )
                registration = runtime.start_or_recover_v1(operator_start=start)
                assert registration.native_id == bound.venue_native_id
                assert runtime.owner._demo_bound == bound
                if attempt == 0:
                    original = registration.digest_v1()
                else:
                    assert registration.digest_v1() == original
            finally:
                runtime.close()
        changed = deepcopy(cfg)
        pin = changed["fixed_pin"]
        pin["receipt"]["candidate"]["rank"] += 1
        pin["receipt_digest"] = bounded.digest(pin["receipt"])
        foreign = bounded.BtcDemoRuntimeV1(
            config=changed,
            signing_handle=handle,
            clock=now.timestamp,
            execution_integrity_backend=backend,
        )
        try:
            with pytest.raises(ValueError, match="PROFILE_BINDING_MISMATCH"):
                foreign.start_or_recover_v1(
                    operator_start=replace(start, prepared_config_digest=bounded.digest(changed))
                )
        finally:
            foreign.close()
    finally:
        bounded.release_k1_venue_auth_session_v1(handle)


def test_full_ranked_host_after_restart(runtime_case, ranked_config):
    runtime, start, venue = runtime_case
    registration = runtime.start_or_recover_v1(operator_start=start)
    runtime.close()
    cold = bounded.BtcDemoRuntimeV1(
        config=runtime.config,
        signing_handle=runtime.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=runtime.integrity,
        opener_factory=lambda: venue,
    )
    try:
        assert cold.start_or_recover_v1(operator_start=start) == registration
        bounded.test_full_host_first_entry_two_net_switches_and_confirmed_session_end(
            (cold, start, venue), False, False
        )
        assert (
            registration.native_id
            == ranked_config["fixed_pin"]["receipt"]["candidate"]["venue_native_id"]
        )
        assert all("BTC-USD" not in endpoint for _, endpoint in venue.calls)
        assert len(venue.orders) == 4
        assert all(row["instId"] == registration.native_id for row in venue.orders)
        assert cold.owner.active_sum_v1() == 0
    finally:
        cold.close()


def test_kaito_reported_zero_volume_to_confirmed_fill(runtime_case, monkeypatch):
    runtime, start, venue = runtime_case
    registration = runtime.start_or_recover_v1(operator_start=start)
    assert registration.native_id == "KAITO-USD_UM_XPERP-310725"
    response = venue.response
    volume_reported = False

    def demo_response(path, query):
        rows = response(path, query)
        # Recorded KAITO demo fields with a controlled directional mark series.
        if path.endswith("/ticker"):
            rows[0].update(bidPx="0.1077", askPx="0.1085")
            if volume_reported:
                rows[0]["vol24h"] = "0"
            else:
                rows[0].pop("vol24h")
        elif path.endswith("/open-interest"):
            rows[0]["oi"] = "1"
        elif path.endswith("/funding-rate"):
            rows[0]["fundingRate"] = "-0.0000262663989693"
        return rows

    monkeypatch.setattr(venue, "response", demo_response)
    with pytest.raises(ValueError, match="BTC_DEMO_MARKET_ORIGINAL_METRICS_REQUIRED"):
        runtime.step_v1()
    assert venue.post_count == 0 and runtime.owner.active_sum_v1() == 0

    volume_reported = True
    for _ in range(2):
        assert runtime.step_v1()["status"] == "WAITING_FOR_VALID_ENTRY"
        venue.clock += 2
        venue.mark += venue.direction * venue.initial_mark * Decimal("0.009375")
    assert runtime.step_v1()["status"] == "AWAITING_CONFIRMED_ENTRY"
    venue.clock += 1
    assert runtime.step_v1()["status"] == "OCCUPIED"
    assert venue.post_count == 1
    (order,) = venue.orders
    assert order["instId"] == registration.native_id
    assert order["side"] == ("buy" if venue.direction == 1 else "sell")
    assert order["state"] == "filled"
    assert Decimal(order["accFillSz"]) == Decimal(order["sz"]) > 0


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (0, 0),
        ("0.00", 0),
        ("2.5", 2.5),
        (None, None),
        ("", None),
        ("-1e-500", None),
        ("NaN", None),
        ("Infinity", None),
        ("broken", None),
    ],
)
def test_demo_ticker_volume_is_bound_to_source(raw, expected):
    from src.ops.btc_demo_runtime_v1 import _demo_ticker_fields_v1, extract_ticker_fields_v1

    native = "KAITO-USD_UM_XPERP-310725"
    payload = {"data": [{"instId": native, "bidPx": "1", "askPx": "2", "vol24h": raw}]}
    assert _demo_ticker_fields_v1(payload, native_id=native) == (1, 2, expected, None)
    assert _demo_ticker_fields_v1(payload, native_id="other")[2] is None
    if expected == 0:
        assert extract_ticker_fields_v1(payload, native_id=native)[2] is None
