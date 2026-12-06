"""Acquire exact decision-bound Demo originals for the occupied Slot 3 position.

No sizing, reservation, permit or order. Existing cost and quantity owners
consume these sources. Actual receipt clocks and original bodies are retained.
"""

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from hashlib import sha256
from time import monotonic_ns

from src.ops import btc_demo_lane3_v2 as demo
from src.ops.portfolio_capital_reservation_budget_v1 import entry_execution_cost_v1 as cost
from src.ops.portfolio_capital_reservation_budget_v1.native_initial_margin_v1 import (
    NativeInitialMarginObservationV1,
)
from src.ops.portfolio_capital_reservation_budget_v1.absolute_movement_cost_v1 import (
    AbsoluteMovementCostObservationV1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_enter_live_29p_join_v1 import (
    CurrentProductiveEnterLive29PInjectedGetV1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_n1_venue_quantity_limit_admission_v1 import (
    capture_n1_venue_quantity_limits_v1,
)


from src.ops.full_core_live_path_composition_root_v1.current_productive_persistent_natural_enter_convergence_v1 import (
    _OccupiedMarkReadsV1,
)


@dataclass(frozen=True)
class BtcDemoNetReversalPretradeV1:
    reads: object
    bound: object
    account: str
    clock: object
    movement_input: object

    def acquire_for_reversal_v1(self, *, decision_epoch, cycle_id, account, bound):
        from src.ops.slot3_demo_ranked_binding_v1 import validate_ranked_budget_binding_v1
        from src.ops.slot3_demo_dated_future_v1 import ranked_delivery_v1

        native = bound.venue_native_id
        if (
            account != self.account
            or bound != self.bound
            or (
                native != demo._NATIVE
                and not validate_ranked_budget_binding_v1(bound, account=account)
            )
        ):
            raise ValueError("TESTNET_REVERSAL_PRETRADE_SCOPE_MISMATCH")
        originals = {}
        rows = demo.read_btc_demo_pretrade_sources_v1(
            reads=self.reads,
            bound=bound,
            expected_uid=account,
            decision_epoch=decision_epoch,
            cycle_id=cycle_id,
            clock=self.clock,
            original_response_sink=lambda k, b: originals.__setitem__(k, b.hex()),
        )
        context = cost.canonical(dict(decision_epoch=decision_epoch, cycle_id=cycle_id))
        for key, path, query, private in (
            (
                "quantity_public",
                "/api/v5/public/instruments",
                dict(instType="FUTURES", instId=native),
                False,
            ),
            (
                "quantity_private",
                "/api/v5/account/max-size",
                dict(instId=native, tdMode="cross"),
                True,
            ),
        ):
            payload, acquired, body = self.reads.read_original_v1(path, **query)
            originals[key] = body.hex()
            rows[key] = cost.FreshPretradeGetTransportResultV1(
                get_performed=True,
                method="GET",
                endpoint=path + "?" + demo.urlencode(query),
                http_status=200,
                payload=payload,
                auth_header_sent=private,
                transport_class="OKX_EEA_DEMO_READ_ONLY_GET",
                venue_live_contact=True,
                historical_reuse=False,
                error_class="",
                body_sha256=sha256(body).hexdigest(),
                pretrade_decision_id=context,
                acquired_at_utc=acquired.isoformat(),
            )
        now = datetime.fromtimestamp(self.clock(), timezone.utc).isoformat()
        for source in rows.values():
            cost.acquisition_age_seconds_v1(
                acquired_at_utc=decision_epoch, now_utc=source.acquired_at_utc
            )
            cost.acquisition_age_seconds_v1(acquired_at_utc=source.acquired_at_utc, now_utc=now)
        base = dict(
            bound_instrument=bound,
            decision_epoch=decision_epoch,
            cycle_id=cycle_id,
            evaluated_at_utc=now,
        )
        opening = cost.EntryExecutionCostObservationV1.capture_v1(
            **base,
            account_identity=account,
            sources={k: rows[k] for k in ("account", "instruments", "fees", "book")},
        )
        native = NativeInitialMarginObservationV1.capture_v1(
            sources={k: rows[k] for k in ("balance", "leverage")},
            opening_observation=opening,
            evaluated_at_utc=now,
        )
        funding = replace(
            cost.FundingCostObservationV1.capture_v1(
                **base, source=rows["instruments" if ranked_delivery_v1(bound) else "funding"]
            ),
            btc_demo_reversal_clock_v1=True,
        )
        from src.ops.portfolio_capital_reservation_budget_v1.absolute_movement_cost_v1 import (
            EntryPublicMarkSourceV1,
        )

        movement = (
            self.movement_input.observe_v1(bound=bound, opening_observation=opening)
            if type(self.movement_input) is EntryPublicMarkSourceV1
            else AbsoluteMovementCostObservationV1.capture_v1(
                instrument_raw_input=self.movement_input,
                opening_observation=opening,
                evaluated_at_utc=now,
            )
        )
        limits = capture_n1_venue_quantity_limits_v1(
            results=dict(instruments=rows["quantity_public"], max_size=rows["quantity_private"]),
            acquisition_decision_id=context,
            account_identity=account,
            bound_instrument=bound,
            decision_epoch=decision_epoch,
            cycle_id=cycle_id,
            execution_environment="TESTNET",
        )
        # Original public movement acquisition may finish after the financial
        # observations above. The final receipt uses the actual later clock.
        now = datetime.fromtimestamp(self.clock(), timezone.utc).isoformat()
        return CurrentProductiveEnterLive29PInjectedGetV1(
            payload=rows["balance"].payload,
            get_performed=True,
            http_status=200,
            body_sha256=rows["balance"].body_sha256,
            observed_at=now,
            raw_acct_lv=demo._only(rows["account"].payload)["acctLv"],
            expected_account_identity=account,
            fresh_pretrade_get_status="TRUSTED_PRESENT",
            instruments_payload=rows["instruments"].payload,
            acquisition_decision_id=context,
            acquisition_cycle_id=cycle_id,
            opening_cost_observation=opening,
            funding_cost_observation=funding,
            native_initial_margin_observation=native,
            absolute_movement_cost_observation=movement,
            venue_quantity_limits=limits,
            testnet_original_sources_json=cost.canonical({k: asdict(v) for k, v in rows.items()}),
            testnet_original_bodies_json=cost.canonical(originals),
        )


class Slot3OccupiedReadsV1(_OccupiedMarkReadsV1):
    """Refresh Demo account proof and original 29P sources before dispatching marks."""

    lane_id = "LANE_3"

    def __init__(self, runtime, host):
        super().__init__(
            host=host,
            bound=runtime.bound,
            proof_root=runtime.proof_root,
            transport=runtime.transport,
            productivity_root=None,
        )
        self.provider = BtcDemoNetReversalPretradeV1(
            runtime.reads,
            runtime.bound,
            host.expected_account_identity,
            runtime.clock,
            runtime.movement,
        )

    def _read_pretrade(self, scope):
        started_ns = monotonic_ns()
        epoch = datetime.fromtimestamp(self.provider.clock(), timezone.utc).isoformat()
        bundle = self.provider.acquire_for_reversal_v1(
            decision_epoch=epoch, cycle_id=scope, account=self.provider.account, bound=self.bound
        )

        return replace(bundle, testnet_reversal_pretrade_provider=self), started_ns

    def require_current_v1(self, bundle, *, recovery, entry, bound):
        if (
            self.stopped.is_set()
            or self.pretrade is None
            or bundle is not self.pretrade[0]
            or self.account != (recovery, entry)
            or self.host is not recovery.host
            or self.bound != bound
        ):
            raise ValueError("TESTNET_REVERSAL_PREPARED_SCOPE_MISMATCH")

    def close(self):
        self.stopped.set()
        self.executor.shutdown(wait=True, cancel_futures=True)
