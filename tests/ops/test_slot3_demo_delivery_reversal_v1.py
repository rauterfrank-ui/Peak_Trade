"""Reconcile a ranked demo entry and book signed net reversals in an isolated journal."""

import pytest
from tests.ops.test_slot3_demo_delivery_submit_v1 import (
    demo_entry,
    prepared,
    entry_send,
    no_network,
    synthetic_active_post_safety_v1,
)
from tests.ops.test_btc_testnet_original_execution_receipt_v1 import original_testnet_entry
from tests.ops.test_btc_testnet_original_net_submit_v1 import (
    sealed_net_order,
    check_signed_settlement_and_recovery,
)


@pytest.mark.parametrize("scenario", ["complete", "partial", "bad-cash"])
def test_delivery_fill_to_reversal_booking(sealed_net_order, tmp_path, monkeypatch, scenario):
    world = sealed_net_order[0]
    assert world["episode"].identity.venue_native_id == "BTC-USD_UM-270326"
    check_signed_settlement_and_recovery(sealed_net_order, tmp_path, monkeypatch, scenario)


@pytest.mark.parametrize("environment,lane", [("LIVE", "LANE_3"), ("TESTNET", "LANE_2")])
def test_delivery_query_scope(environment, lane):
    from src.ops.execution_reconciliation_get_provenance_v1 import (
        resolve_reconciliation_query_options_v1,
    )

    with pytest.raises(ValueError, match="future_native_contract_identity_unknown"):
        resolve_reconciliation_query_options_v1(
            instrument_id="okx_eea:linear_dated_future:BTC:USD:USD:btc-usd_um-270326",
            native_id="BTC-USD_UM-270326",
            execution_environment=environment,
            slot_id=lane,
        )
