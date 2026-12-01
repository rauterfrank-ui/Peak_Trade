"""Offline WS replay matrix with synthetic ranked-slot metadata and Paper opening fills."""

from dataclasses import asdict, replace
from decimal import Decimal
import json
from types import SimpleNamespace

import pytest

from scripts.ops import replay_paper_public_marks_v1 as driver
from scripts.ops.paper_replay_reversal_v1 import ArchivedPaperReversal
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    AccountingEngineError,
    ProductiveFuturesAccountingSessionV1,
)
from src.ops.portfolio_capital_reservation_budget_v1.slot_economic_source_v1 import _fill
from src.ops.exit_policy_producer_binding_v1.position_episode_binding_v1 import canonical_digest_v1
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_continuation_v1 import (
    ZkpPaperContinuationV1,
)
from src.ops.peak_trade_public_market_data_runtime_v1.facts_v1 import fact_digest
from tests.ops.test_zkp_lane1_paper_opening_v1 import REPO, UP_PAPER_SLOT, _market


def _occupied_fixture(root, direction):
    slot = UP_PAPER_SLOT
    args = dict(root=root, repo=REPO, revision="f" * 40, slot=slot)
    opening = ZkpPaperEntryV1(
        **args, initial_market=_market(slot=slot, direction=direction), duration=7200
    )
    for i in range(7):
        market = _market(i, slot=slot, direction=direction)
        result = opening.step_v1(market, clock=lambda: market.observed_unix + 0.01)
        if result["status"] == "FIRST_FILL_BOOKED":
            break
    assert result["status"] == "FIRST_FILL_BOOKED"
    return ZkpPaperContinuationV1(**args), _market(
        i + 1, slot=slot, direction=direction, depth=1000
    )


@pytest.mark.parametrize(
    ("position", "before", "after", "order_side"),
    [
        ("long", "bull", "bear", "SELL"),
        ("long", "bear", "bull", None),
        ("short", "bear", "bull", "BUY"),
        ("short", "bull", "bear", None),
    ],
)
def test_ws_switch_only_plans_reversal_against_held_position(
    tmp_path, monkeypatch, position, before, after, order_side
):
    session, market = _occupied_fixture(
        tmp_path.resolve() / "paper", 1 if position == "long" else -1
    )
    episode = session.episode.identity
    assert episode.position_side == session.accounting.position.side.value == position
    checkpoint = session.accounting.to_durable_dict()
    slot, bound = session.slot, session.bound
    selection = SimpleNamespace(
        **{**bound.to_dict(), "integrity_digest": bound.selection_integrity_digest}
    )
    identity = dict(
        mode="PAPER",
        session=session.root.name,
        lane=slot.lane_id,
        native_id=slot.native_id,
        canonical_id=slot.instrument_id,
        binding_digest=selection.integrity_digest,
    )
    monkeypatch.setattr(driver, "reference_identity", lambda args: identity)
    monkeypatch.setattr(driver, "_read_paper_slot", lambda path: slot)
    monkeypatch.setattr(
        driver,
        "read_ranked_run_slot_v1",
        lambda config: SimpleNamespace(selection=selection, universe_id=bound.universe_snapshot_id),
    )

    # Substitute only the archival lookup. Consume the real opening fill's episode and checkpoint.
    class FixtureArchive(ArchivedPaperReversal):
        def __init__(self, root, header, repo):
            assert root == session.root and header == identity
            self.archive = SimpleNamespace(root=root, slot=slot, episode=self.read_episode)
            self.ws_selection = selection.integrity_digest
            self.bound, self.budget = bound, session.budget
            self.filled_episodes = set()
            self.intervals = [
                (
                    session.accounting.last_fill_time,
                    market.funding_time_unix,
                    session.funding_time,
                    episode,
                )
            ]

        def read_episode(self, requested):
            assert requested == episode
            return session.episode, {"accounting_checkpoint": checkpoint}

    monkeypatch.setattr(driver, "ArchivedPaperReversal", FixtureArchive)
    config = tmp_path / "slot.json"
    config.write_text("{}")
    now_ns = round(market.observed_unix * 1000) * 1_000_000
    folder = tmp_path / "public-rest" / "1"
    folder.mkdir(parents=True)
    metadata = {}
    for name, receipt in market.source_observations.items():
        fields = asdict(receipt)
        (folder / (name + ".json")).write_text(json.dumps(fields.pop("payload")))
        metadata[name] = fields
    (folder / "receipts.json").write_text(json.dumps(metadata))
    (tmp_path / "public-rest.jsonl").write_text(
        json.dumps(dict(i=1, ok=True, start_mono_ns=1, end_mono_ns=2, end_wall_ns=now_ns))
    )
    messages = [
        dict(
            kind="start",
            schema="nonlive_mark_reference.v1",
            endpoint=driver.load_ratified_eea_public_ws_binding_v1().ws_base_url,
            **identity,
        )
    ]
    swing = Decimal("0.001") if before == "bull" else Decimal("-0.001")
    for i, price in enumerate([market.mark + swing, market.mark + 2 * swing, market.mark]):
        event = now_ns // 1_000_000 + i * 20
        row = dict(ts=str(event), markPx=str(price), instType="FUTURES", instId=slot.native_id)
        messages.append(
            dict(
                kind="mark",
                raw_row=row,
                mark_px=str(price),
                event_ms=event,
                received_ns=(event + 2) * 1_000_000,
                received_mono_ns=3 + i,
                duplicate=False,
                corrected=False,
                out_of_order=False,
            )
        )
    messages.append(dict(kind="end", complete=True))
    (tmp_path / "public-ws.jsonl").write_text("".join(json.dumps(m) + "\n" for m in messages))

    first, second, switch = driver.replay(tmp_path, config, position_archive=session.root)
    assert "paper_reversal" not in first and "paper_reversal" not in second
    decision = switch["double_play_decision"]
    assert decision["switch_condition_met"]
    assert (decision["state_pre"], decision["state_post"]) == (before, after)
    result = switch["paper_reversal"]
    if order_side is None:
        assert "paper_simulated_booking" not in switch
        assert result == {
            "status": "REVERSAL_BLOCKED",
            "reason": "PAPER_REPLAY_POSITION_SIDE_MISMATCH",
        }
    else:
        assert result["status"] == "OFFLINE_REVERSAL_PLAN" and result["side"] == order_side
        assert result["episode_id"] == episode.episode_id
        assert result["decision_id"] == decision["decision_id"]
        assert result["ws_mark_digest"] == fact_digest(messages[-2]["raw_row"])
        current, target = Decimal(result["current_contracts"]), Decimal(result["target_contracts"])
        assert abs(current) == session.accounting.position.qty
        assert current * target < 0 and (target > 0) == (order_side == "BUY")
        assert Decimal(result["net_contracts"]) == abs(target - current)
        booking_path = tmp_path / "simulated-booking.json"
        booking_path.write_text(json.dumps(switch["paper_simulated_booking"]))
        booking = json.loads(booking_path.read_bytes())
        fill = _fill(booking["fill"])
        assert fill.fill_id == "direct-reversal:" + canonical_digest_v1(result)
        assert fill.side == order_side and fill.quantity == abs(target - current)
        restored = ProductiveFuturesAccountingSessionV1.from_durable_dict(booking["accounting"])
        assert restored.position.side.value == ("long" if target > 0 else "short")
        assert (
            restored.position.qty == abs(target)
            and restored.position.entry_price == fill.fill_price
        )
        assert restored.fill_order == session.accounting.fill_order + [fill.fill_id]
        snapshot = restored.to_durable_dict()
        duplicate = restored.apply_simulated_net_reversal_v1(
            fill, current_contracts=current, target_contracts=target
        )
        assert duplicate.idempotent_replay
        assert duplicate.accounting_output_digest == booking["accounting_output_digest"]
        assert restored.to_durable_dict() == snapshot

        conflicting_fill = replace(fill, fill_price=fill.fill_price + restored.contract.tick_size)
        with pytest.raises(AccountingEngineError, match=r":FILL_ID_CONFLICT$"):
            restored.apply_simulated_net_reversal_v1(
                conflicting_fill, current_contracts=current, target_contracts=target
            )
        assert restored.to_durable_dict() == snapshot

        checkpoint_path = tmp_path / "accounting-after-conflict.json"
        for _ in range(2):
            checkpoint_path.write_text(json.dumps(restored.to_durable_dict()))
            restored = ProductiveFuturesAccountingSessionV1.from_durable_dict(
                json.loads(checkpoint_path.read_bytes())
            )
            assert restored.to_durable_dict() == snapshot
            original_fill = _fill(json.loads(booking_path.read_bytes())["fill"])
            retry = restored.apply_simulated_net_reversal_v1(
                original_fill, current_contracts=current, target_contracts=target
            )
            assert retry.action_code == "IDEMPOTENT_REPLAY" and retry.idempotent_replay
            assert retry.accounting_output_digest == booking["accounting_output_digest"]
            assert restored.fill_order.count(original_fill.fill_id) == 1
            assert restored.to_durable_dict() == snapshot

        with pytest.raises(AccountingEngineError, match=r":FILL_ID_CONFLICT$"):
            restored.apply_simulated_net_reversal_v1(
                conflicting_fill, current_contracts=current, target_contracts=target
            )
        assert restored.to_durable_dict() == snapshot
        higher_fee_fill = replace(fill, fee=fill.fee + Decimal("0.01"))
        with pytest.raises(AccountingEngineError, match=r":FILL_ID_CONFLICT$"):
            restored.apply_simulated_net_reversal_v1(
                higher_fee_fill, current_contracts=current, target_contracts=target
            )
        assert restored.to_durable_dict() == snapshot

        fee_checkpoint_path = tmp_path / "accounting-after-fee-conflict.json"
        fee_checkpoint_path.write_text(json.dumps(restored.to_durable_dict()))
        recovered = ProductiveFuturesAccountingSessionV1.from_durable_dict(
            json.loads(fee_checkpoint_path.read_bytes())
        )
        assert recovered.to_durable_dict() == snapshot
        original_fill = _fill(json.loads(booking_path.read_bytes())["fill"])
        for accounting in (restored, recovered):
            fee_conflict_retry = accounting.apply_simulated_net_reversal_v1(
                original_fill, current_contracts=current, target_contracts=target
            )
            assert fee_conflict_retry.action_code == "IDEMPOTENT_REPLAY"
            assert fee_conflict_retry.idempotent_replay
            assert (
                fee_conflict_retry.accounting_output_digest == booking["accounting_output_digest"]
            )
            assert accounting.fill_order.count(original_fill.fill_id) == 1
            assert accounting.to_durable_dict() == snapshot

        with pytest.raises(AccountingEngineError, match=r":FILL_ID_CONFLICT$"):
            recovered.apply_simulated_net_reversal_v1(
                higher_fee_fill, current_contracts=current, target_contracts=target
            )
        assert recovered.fill_order.count(original_fill.fill_id) == 1
        assert recovered.to_durable_dict() == snapshot

        second_checkpoint = tmp_path / "accounting-after-second-fee-conflict.json"
        second_checkpoint.write_text(json.dumps(recovered.to_durable_dict()))
        reopened = ProductiveFuturesAccountingSessionV1.from_durable_dict(
            json.loads(second_checkpoint.read_bytes())
        )
        assert reopened.to_durable_dict() == snapshot
        original_fill = _fill(json.loads(booking_path.read_bytes())["fill"])
        retry = reopened.apply_simulated_net_reversal_v1(
            original_fill, current_contracts=current, target_contracts=target
        )
        assert retry.action_code == "IDEMPOTENT_REPLAY" and retry.idempotent_replay
        assert retry.accounting_output_digest == booking["accounting_output_digest"]
        assert reopened.fill_order.count(original_fill.fill_id) == 1
        assert reopened.to_durable_dict() == snapshot
    assert session.accounting.to_durable_dict() == checkpoint
