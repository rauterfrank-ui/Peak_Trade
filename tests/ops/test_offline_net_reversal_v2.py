"""Exercise Slot 1 net cost binding with synthetic original market and sizing sources."""

from dataclasses import replace
from datetime import datetime
from decimal import Decimal, ROUND_HALF_EVEN
import json

import pytest

from src.governance.capital_risk_sizing_v1 import evaluate_capital_risk_sizing_v1
from src.ops.exit_policy_producer_binding_v1.position_episode_binding_v1 import (
    PositionEpisodeIdentityV1,
    PositionEpisodeScopeV1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_double_play_reversal_v1 import (
    DirectDoublePlayReversalV1,
)
from src.ops.offline_net_reversal_v2 import (
    bind_reversal_cost_v2,
    expected_reversal_fill_v2,
    require_reversal_fill_v2,
)
from src.ops.portfolio_capital_reservation_budget_v1.sizing_binding_v1 import (
    ReservationSizingBindingV1,
)
from tests.ops._opening_execution_cost_fixture_v1 import install_cost_probe
from tests.ops._wp03_supervisor_golden_harness_v1 import _run_layered_entry_supervisor_v1
from tests.ops.test_first_entry_mark_clock_v2 import no_network as no_network
from tests.ops.test_productive_futures_accounting_runtime_binding_v1 import _contract


@pytest.mark.parametrize("short", [True, False])
def test_offline_slot1_books_full_delta_at_depth_and_rechecks_sources(tmp_path, monkeypatch, short):
    # Reuse the synthetic N1 market, then size the opposite of the occupied side.
    captures, _ = install_cost_probe(monkeypatch)
    _run_layered_entry_supervisor_v1(tmp_path, short=short)
    (capture,) = captures
    args, _, snapshot = capture
    bound = args["bound_instrument"]
    binding = ReservationSizingBindingV1.from_dict_v1(
        next(iter(snapshot["state"]["sizing_bindings"].values()))
    )
    source = binding.monetary_source
    applied = replace(binding.applied_input, decision_id="l10-reversal:scope")
    decision = evaluate_capital_risk_sizing_v1(applied)
    observation = args["injected"].opening_cost_observation
    injected = replace(args["injected"], acquisition_cycle_id=observation.cycle_id)
    identity = PositionEpisodeIdentityV1(
        "LANE_1",
        bound.instrument_id,
        bound.venue_native_id,
        "episode",
        "long" if short else "short",
        PositionEpisodeScopeV1(observation.account_identity, "INTERNAL_SIMULATED_EXECUTION"),
    )
    reference = Decimal(source.native_reference_price)
    direction = 1 if short else -1
    plan = DirectDoublePlayReversalV1(
        episode=identity,
        selection_id=bound.selection_id,
        selection_digest=bound.selection_integrity_digest,
        scope_digest="scope",
        position_snapshot_digest="position",
        funding_digest="allocation",
        budget_policy_digest="policy",
        old_reservation_id="hold",
        decision_epoch=source.decision_epoch,
        reference_mark=reference,
        scope_distance=abs(reference - Decimal(source.native_protective_stop_price)),
        protective_stop=Decimal(source.native_protective_stop_price),
        slot_capital_basis_usdc=applied.scope_capital_limit,
        portfolio_slot_capital_usdc=applied.total_capital_limit,
        quote_to_usdc=applied.reference_price / reference,
        current_contracts=direction * applied.instrument.lot_size,
        target_contracts=-direction * decision.final_quantity,
        target_notional_usdc=decision.canonical_position_sizing.resulting_notional,
    )
    plan = bind_reversal_cost_v2(
        plan,
        bound=bound,
        injected=injected,
        applied=applied,
        decision=decision,
        normalization_digest=source.normalization_digest,
        equity=applied.account_equity,
    )
    contract = _contract(
        bound.venue_native_id,
        contract_size=str(applied.instrument.contract_multiplier),
        tick=str(applied.instrument.tick_size),
    )
    at = datetime.fromisoformat(plan.decision_epoch.replace("Z", "+00:00")).timestamp() + 0.1
    fill = expected_reversal_fill_v2(plan, contract, at)
    assert fill.side == ("SELL" if short else "BUY")
    assert fill.quantity == decision.final_quantity + abs(plan.current_contracts)
    assert fill.fill_price == reference - direction * Decimal("0.01")
    assert fill.fee == (fill.notional * Decimal("0.0005")).quantize(
        Decimal("0.00000001"), rounding=ROUND_HALF_EVEN
    )
    require_reversal_fill_v2(plan, contract, fill)
    for wrong in (
        replace(fill, fee=fill.fee + Decimal("0.00000001")),
        replace(fill, fill_price=reference),
        replace(fill, quantity=decision.final_quantity),
    ):
        with pytest.raises(ValueError, match="OFFLINE_REVERSAL_FILL_COST_MISMATCH"):
            require_reversal_fill_v2(plan, contract, wrong)
    with pytest.raises(ValueError, match="ACQUISITION_TIME_IN_FUTURE"):
        expected_reversal_fill_v2(plan, contract, at - 1)
    with pytest.raises(ValueError, match="ACQUISITION_STALE"):
        expected_reversal_fill_v2(plan, contract, at + 86400)
    changed = json.loads(plan.financial_receipt_json)
    raw = json.loads(changed["observation"]["sources_json"])
    raw["book"]["payload"]["data"][0]["asks"][0][0] = "1"
    changed["observation"]["sources_json"] = json.dumps(raw)
    with pytest.raises(ValueError, match="OFFLINE_REVERSAL_SOURCE_DIGEST_MISMATCH"):
        expected_reversal_fill_v2(
            replace(plan, financial_receipt_json=json.dumps(changed)), contract, at
        )
    with pytest.raises(ValueError, match="OFFLINE_REVERSAL_BOUND_COST_REQUIRED"):
        expected_reversal_fill_v2(replace(plan, financial_receipt_json=""), contract, at)
    with pytest.raises(ValueError, match="OFFLINE_REVERSAL_SIZING_SCOPE_MISMATCH"):
        expected_reversal_fill_v2(replace(plan, selection_digest="foreign"), contract, at)
    for field in ("book_vwap", "fee_quote"):
        changed = json.loads(plan.financial_receipt_json)
        changed["receipt"]["order_cost"][field] = "0"
        with pytest.raises(ValueError, match="OFFLINE_REVERSAL_COST_OR_CONTRACT_MISMATCH"):
            expected_reversal_fill_v2(
                replace(plan, financial_receipt_json=json.dumps(changed)), contract, at
            )


@pytest.mark.parametrize("direction", [1, -1])
def test_slot1_reversal_accepts_only_original_or_strictly_reloaded_checkpoint(direction):
    from src.ops.offline_first_entry_budget_v2 import _require_checkpoint_v2
    from tests.ops.test_simulated_accounting_entry_source_v1 import _history

    _, account, fills = _history(direction)
    checkpoint = account.to_durable_dict()
    reopened = type(account).from_durable_dict(checkpoint)
    assert reopened.to_durable_dict() != checkpoint
    _require_checkpoint_v2(account, checkpoint)
    _require_checkpoint_v2(reopened, checkpoint)
    reopened.cumulative_fees += Decimal("0.00000001")
    with pytest.raises(ValueError, match="DIRECT_REVERSAL_BOOKING_REPLAY_CONFLICT"):
        _require_checkpoint_v2(reopened, checkpoint)
    first = fills[0].fill_id
    account.applied_fill_results[first] = replace(
        account.applied_fill_results[first], accounting_output_digest="foreign"
    )
    with pytest.raises(ValueError, match="DIRECT_REVERSAL_BOOKING_REPLAY_CONFLICT"):
        _require_checkpoint_v2(account, checkpoint)


@pytest.mark.parametrize("direction", [1, -1])
def test_slot1_net_successor_uses_confirmed_fill_as_new_episode(tmp_path, direction):
    from types import SimpleNamespace
    from src.ops.exit_policy_producer_binding_v1.simulated_accounting_entry_source_v1 import (
        create_position_episode_from_simulated_accounting_v1,
        recover_position_episode_from_simulated_accounting_v1,
    )
    from src.ops.offline_first_entry_budget_v2 import _successor_identity_v2
    from src.ops.productive_futures_accounting_runtime_binding_v1.fill_model_v1 import (
        build_simulated_fill_v1,
    )
    from tests.ops.test_simulated_accounting_entry_source_v1 import _args, _history

    original, account, fills = _history(direction)
    identity = original
    for i, signed in enumerate((direction, -direction)):
        current = account.position.qty * signed
        target = Decimal("-0.3") * signed
        fill = build_simulated_fill_v1(
            fill_id=f"direct-reversal:{i}",
            instrument_id=identity.venue_native_id,
            side="SELL" if signed > 0 else "BUY",
            quantity=abs(target - current),
            mark_price="1020",
            contract=account.contract,
            event_time_unix=1700000240.4 + i * 0.4,
            slippage_bps="10",
            fee_rate_bps="5",
        )
        account.apply_simulated_net_reversal_v1(
            fill, current_contracts=current, target_contracts=target
        )
        fills = (*fills, fill)
        plan = SimpleNamespace(episode=identity, target_contracts=target)
        successor = _successor_identity_v2(plan, fill)
        assert successor.position_side == account.position.side.value != identity.position_side
        assert successor.episode_id not in {identity.episode_id, original.episode_id}
        opts = _args(tmp_path / str(i), successor)
        create_position_episode_from_simulated_accounting_v1(**opts, session=account, fills=fills)
        (source,) = opts.pop("source_archive_root").glob("*.json")
        restored = recover_position_episode_from_simulated_accounting_v1(**opts, source_path=source)
        assert restored.identity == successor
        assert restored.binding.entry_event_time == fill.event_time_unix
        assert Decimal(str(restored.binding.entry_price)) == fill.fill_price
        identity = successor


def test_slot1_cold_g17_requires_identical_switch_window_and_leaves_history_untouched(tmp_path):
    from src.ops.exit_policy_producer_binding_v1.simulated_accounting_entry_source_v1 import (
        _retain_payload_v1,
    )
    from src.ops.offline_net_reversal_v2 import _g17_receipt_v2, _resume_g17_v2
    from tests.ops.test_first_entry_mark_clock_v2 import CANDLE_OPEN, market_kwargs

    market = market_kwargs(tmp_path, 1)
    original = market["g17_producer"]
    estimate = original.output_port_v1().estimate
    checkpoint = original.persistence_path
    raw = checkpoint.read_bytes()
    path, _ = _retain_payload_v1(
        payload=_g17_receipt_v2("switch", original.history, estimate),
        source_archive_root=tmp_path / "offline_v2_g17",
    )
    cold = market_kwargs(tmp_path, 1)["g17_producer"]
    assert cold.output_port_v1().estimate is None
    bound = market["bound"]
    recovered = _resume_g17_v2(tmp_path, "switch", cold, bound, CANDLE_OPEN)
    assert recovered.output_port_v1().estimate == estimate
    assert cold.output_port_v1().estimate is None and checkpoint.read_bytes() == raw
    for key, candle in (("foreign", CANDLE_OPEN), ("switch", CANDLE_OPEN + 60)):
        with pytest.raises(ValueError, match="OFFLINE_REVERSAL_G17_WINDOW_MISMATCH"):
            _resume_g17_v2(tmp_path, key, cold, bound, candle)
    receipt = json.loads(path.read_bytes())
    receipt["payload"]["estimate"]["value"] = 0
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="OFFLINE_REVERSAL_G17_WINDOW_MISMATCH"):
        _resume_g17_v2(tmp_path, "switch", cold, bound, CANDLE_OPEN)
