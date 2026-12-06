from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.ops.btc_demo_lane3_v2 import demo_pretrade_queries_v1
from src.ops.btc_demo_runtime_v1 import configured_demo_bound_v1
from src.ops.slot3_demo_ranked_binding_v1 import (
    nomination_pin_v1,
    validate_ranked_budget_binding_v1,
)

NATIVE = "BTC-USD_UM-270326"
CANONICAL = "okx_eea:linear_dated_future:BTC:USD:USD:btc-usd_um-270326"


@pytest.fixture
def prepared():
    config = dict(account_identity="111", session_id="offline", repository_sha="a" * 40)
    ranking = SimpleNamespace(
        ranking_snapshot_id="snapshot",
        universe_snapshot_id="universe",
        integrity_digest="b" * 64,
        repository_sha=config["repository_sha"],
        ranking_policy_id="ranking",
        ranking_policy_version="1",
    )
    candidate = dict(canonical_instrument_id=CANONICAL, venue_native_id=NATIVE, rank=203)
    contract = dict(
        native_id=NATIVE,
        canonical_id=CANONICAL,
        contract_value="0.0001",
        lot_size="0.1",
        minimum_contracts="0.1",
        tick_size="0.1",
        contract_value_currency="BTC",
        settlement_currency="USDC",
        expiry="1806048000000",
        rule_type="normal",
    )
    nomination = SimpleNamespace(
        manual_native_id=None,
        candidate=SimpleNamespace(to_dict=lambda: candidate),
        contract=contract,
        minimum_lot=dict(quantity="0.1"),
        account_identity="111",
        ranking_digest=ranking.integrity_digest,
    )
    config["fixed_pin"] = nomination_pin_v1(
        nomination, ranking=ranking, topology_digest="c" * 64, config=config
    )
    return config


def test_ranked_binding_follows_private_contract_into_budget_queries(prepared):
    bound = configured_demo_bound_v1(prepared)
    assert validate_ranked_budget_binding_v1(bound, account="111")
    queries = demo_pretrade_queries_v1(bound)
    assert queries["instruments"][1]["instId"] == NATIVE
    assert queries["fees"][1]["instFamily"] == "BTC-USD_UM"
    assert all(query.get("instId", NATIVE) == NATIVE for _, query in queries.values())
    private = dict(
        instId=NATIVE,
        ctVal="0.0001",
        ctValCcy="BTC",
        settleCcy="USDC",
        lotSz="0.1",
        minSz="0.1",
        tickSz="0.1",
        expTime="1806048000000",
        ruleType="normal",
    )
    bound.check_private_row(private)
    with pytest.raises(ValueError, match="CONTRACT_CHANGED"):
        bound.check_private_row(dict(private, ctVal="0.01"))
    with pytest.raises(ValueError, match="BINDING_MISMATCH"):
        validate_ranked_budget_binding_v1(bound, account="222")
    assert not validate_ranked_budget_binding_v1(
        replace(bound, venue_native_id="BTC-USD_UM-270625")
    )


@pytest.mark.parametrize(
    "field,value",
    [("session_id", "other"), ("repository_sha", "f" * 40), ("account_identity", "222")],
)
def test_ranked_pin_rejects_different_host(prepared, field, value):
    with pytest.raises(ValueError, match="BINDING_MISMATCH"):
        configured_demo_bound_v1(dict(prepared, **{field: value}))


def test_ranked_operator_start_uses_host_contract(prepared):
    from src.ops.btc_demo_bounded_host_v1 import BtcDemoHostStartV1
    from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest

    start = BtcDemoHostStartV1(
        session_id=prepared["session_id"],
        prepared_config_digest=digest(prepared),
        authorized_at_utc="2026-01-01T00:00:00Z",
        expires_at_utc="2026-01-01T00:01:00Z",
        native_id=NATIVE,
    )
    now = 1767225610
    assert configured_demo_bound_v1(prepared).venue_native_id == start.native_id
    start.validate_v1(config=prepared, now_unix=now)
    with pytest.raises(ValueError, match="BOUNDED_START_SCOPE_MISMATCH"):
        replace(start, native_id="BTC-USD_UM_XPERP-310328").validate_v1(
            config=prepared, now_unix=now
        )
    changed = dict(prepared, fixed_pin=dict(prepared["fixed_pin"], receipt_digest="0" * 64))
    with pytest.raises(ValueError, match="RANKED_BINDING_MISMATCH"):
        replace(start, prepared_config_digest=digest(changed)).validate_v1(
            config=changed, now_unix=now
        )


def test_manual_selection_stays_with_one_session_root(prepared):
    from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest

    config = dict(prepared, testnet_root="/offline/session")
    pin = config["fixed_pin"]
    assert "manual_selection" not in pin["receipt"]
    pin["receipt"]["manual_selection"] = dict(native_id=NATIVE, testnet_root=config["testnet_root"])
    pin["receipt_digest"] = digest(pin["receipt"])
    bound = configured_demo_bound_v1(config)
    assert validate_ranked_budget_binding_v1(bound, account=config["account_identity"])
    for changed in (
        dict(testnet_root="/offline/next"),
        dict(session_id="next-session"),
        dict(account_identity="another-account"),
    ):
        with pytest.raises(ValueError, match="MISMATCH"):
            configured_demo_bound_v1(dict(config, **changed))
    pin["receipt"]["manual_selection"]["native_id"] = "KAITO-USD_UM_XPERP-310725"
    pin["receipt_digest"] = digest(pin["receipt"])
    with pytest.raises(ValueError, match="MANUAL_SELECTION_MISMATCH"):
        configured_demo_bound_v1(config)
