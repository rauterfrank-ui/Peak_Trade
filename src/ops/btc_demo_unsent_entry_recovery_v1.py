"""Cancel a bound, demonstrably unsent Demo entry; never resend its decision."""

from datetime import datetime, timezone
from decimal import Decimal

from src.ops import btc_demo_lane3_v2 as demo
from src.ops.btc_demo_entry_financial_inputs_v1 import build_btc_demo_capital_inputs_v1
from src.ops.full_core_live_path_composition_root_v1.final_order_envelope_v1 import (
    FinalOrderEnvelopeV1,
    assert_envelope_unmodified_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_actual_venue_post_owner_go_durable_consume_v1 import (
    load_durable_post_owner_go_consume_v1,
)
from src.ops.full_core_live_path_composition_root_v1.external_effect_permit_durable_consume_v1 import (
    load_external_effect_durable_consume_v1,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    FreshPretradeGetTransportResultV1,
)
from src.ops.portfolio_capital_reservation_budget_v1.contract_v1 import (
    ReleaseReasonV1,
    ReservationStateV1,
)
from src.ops.portfolio_capital_reservation_budget_v1.host_v1 import (
    collect_host_account_observation_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.recovery_v1 import (
    reconcile_durable_budget_startup_v1,
)
from src.ops.full_core_live_path_composition_root_v1.pretrade_acquisition_v1 import (
    NUMERIC_EQUITY_TTL_SECONDS,
)


def cancel_unsent_entry_v1(runtime, links):
    owner = runtime.owner
    if len(links) != 1:
        raise ValueError("BTC_DEMO_UNSENT_SINGLE_PLAN_REQUIRED")
    rid, link = next(iter(links.items()))
    if (
        link["phase"] != "PLAN_BOUND"
        or link["identity"] is not None
        or link["reconciliation"] is not None
    ):
        raise ValueError("BTC_DEMO_UNSENT_PLAN_UNPROVEN")
    if runtime.post_owner.registration != runtime.registration:
        raise ValueError("BTC_DEMO_UNSENT_SESSION_CHANGED")
    envelope = FinalOrderEnvelopeV1(**link["envelope"])
    assert_envelope_unmodified_v1(envelope)
    if envelope.reduce_only or envelope.instrument_id != runtime.registration.native_id:
        raise ValueError("BTC_DEMO_UNSENT_ENTRY_SCOPE_CHANGED")
    attempt = runtime.root / "testnet-state/LANE_3/entry-submit" / envelope.envelope_digest
    if (
        attempt.resolve() != attempt
        or load_durable_post_owner_go_consume_v1(store_root=attempt)["present"]
        or load_external_effect_durable_consume_v1(store_root=attempt)["present"]
    ):
        raise ValueError("BTC_DEMO_ENTER_CONSUMPTION_UNCERTAIN")

    # The checkpointed claim store serializes revocation against consumption.
    # A crash after revocation leaves the old grant unusable and the hold intact.
    runtime.post_owner.revoke_unclaimed_entry_v1(envelope)
    inventory = collect_host_account_observation_v1(
        private_rest_fetch=runtime.inventory,
        instrument_ids_by_native_id={demo._NATIVE: runtime.bound.instrument_id},
        session_id=runtime.registration.session_id,
        clock=runtime.clock,
        expected_account=runtime.registration.account_identity,
    )
    facts = runtime.inventory.inspect_futures_financial_gets_v1(
        inventory, read_count=runtime.inventory.transport.read_count
    )
    if inventory.observed.positions or facts.gets["/api/v5/account/positions"]["payload"]["data"]:
        raise ValueError("BTC_DEMO_UNSENT_FLAT_ACCOUNT_REQUIRED")
    rows = {
        name: FreshPretradeGetTransportResultV1(**facts.gets[path])
        for name, path in (
            ("balance", "/api/v5/account/balance"),
            ("account", "/api/v5/account/config"),
        )
    }
    now = datetime.fromtimestamp(runtime.clock(), timezone.utc).isoformat()
    _, capital, _, _ = build_btc_demo_capital_inputs_v1(
        rows,
        account=inventory.account,
        epoch=now,
        now=now,
        config=demo._only(rows["account"].payload),
        minimum_available=Decimal(0),
    )
    with owner._lock:
        if owner.execution_links_v1(active_only=True) != links:
            raise ValueError("BTC_DEMO_UNSENT_PLAN_CHANGED")
        recovery = reconcile_durable_budget_startup_v1(
            owner,
            output=capital,
            observed=inventory.observed,
            lane_bindings={"LANE_3": runtime.bound},
            reconciliation_state_root=runtime.root / "testnet-state/budget-owner/reconciliation",
            session_id=runtime.registration.session_id,
            repository_sha=runtime.config["repository_sha"],
            now_unix=runtime.clock(),
            capital_max_age_seconds=NUMERIC_EQUITY_TTL_SECONDS,
        )
        if recovery.disposition.value != "ADMITTED":
            raise ValueError("BTC_DEMO_UNSENT_RECOVERY_DENIED:" + ",".join(recovery.reason_codes))
        # No send is authorized here. Re-admitting the expired order's prices
        # would make cancellation impossible precisely when recovery is needed.
        owner.require_bounded_demo_risk_window_v1()
        hold = owner._by_key[owner._by_id[rid]]
        if hold.state.value != "COMMITTED" or str(hold.slot_id) != "LANE_3":
            raise ValueError("BTC_DEMO_UNSENT_COMMITTED_HOLD_REQUIRED")
        result = owner._release_locked_public(
            rid,
            reason=ReleaseReasonV1.VERIFIED_UNSENT_DEMO_ENTRY,
            terminal=ReservationStateV1.RELEASED,
        )
        if result.disposition.value != "ADMITTED":
            raise ValueError("BTC_DEMO_UNSENT_RELEASE_DENIED")
    return {
        "status": "UNSENT_ENTRY_CANCELLED",
        "reservation_id": rid,
        "envelope_digest": envelope.envelope_digest,
    }
