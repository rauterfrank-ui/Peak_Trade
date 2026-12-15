"""Offline reversals for ranked Slot 2 only, with independent book arithmetic."""

import json
from decimal import Decimal
from fractions import Fraction

import pytest

from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_reversal_v1 import (
    slot2_book_required_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_continuation_v1 import (
    ZkpPaperContinuationV1,
    canonical_digest_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    RankedPaperSlotV1,
    UP_PAPER_ARCHIVED_SLOT2,
)
from tests.ops.test_zkp_lane1_paper_opening_v1 import REPO, _against_position, _market


def _slot(lane):
    return RankedPaperSlotV1(
        lane,
        "AKE-USDT-SWAP",
        "okx_eea:linear_perpetual:AKE:USDT:USDT:ake-usdt-swap",
        "AKE",
        "USDT",
        "SWAP",
    )


def test_only_ranked_slot2_uses_book_receipt():
    assert not slot2_book_required_v1(UP_PAPER_ARCHIVED_SLOT2)
    for i in range(1, 6):
        assert slot2_book_required_v1(_slot(f"LANE_{i}")) == (i == 2)


@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize("favorable", [True, False])
def test_book_price_before_booking_and_recovery(tmp_path, direction, favorable):
    slot = _slot("LANE_2")
    root = tmp_path.resolve() / "slot2-book"
    args = dict(root=root, repo=REPO, revision="e" * 40, slot=slot)

    def packet(step, **kwargs):
        return _market(step, slot=slot, direction=direction, **kwargs)

    def resume():
        return ZkpPaperContinuationV1(**args, resume_slot2=True)

    def apply(host, market):
        return host.step_v1(market, clock=lambda: market.observed_unix + 0.01)

    opening = ZkpPaperEntryV1(**args, initial_market=packet(0), duration=7200)
    for step in range(7):
        first = apply(opening, packet(step))
        if first["status"] == "FIRST_FILL_BOOKED":
            break
    assert first["status"] == "FIRST_FILL_BOOKED"
    initial = first["fill"]
    initial_qty = Decimal(initial["quantity"])
    initial_market = packet(step)
    levels = initial_market.book.asks if initial["side"] == "BUY" else initial_market.book.bids
    (best_px, best_sz), (next_px, _) = levels
    assert initial_qty > best_sz
    amount = best_px * best_sz + next_px * (initial_qty - best_sz)
    assert Decimal(initial["fill_price"]) == amount / initial_qty
    assert Decimal(initial["notional"]) == amount * initial_market.native_contract.contract_size
    assert Decimal(initial["fee"]) == Decimal(initial["notional"]) / 2000
    host = resume()
    assert apply(host, packet(step + 1))["status"] == "WAIT"
    tick = Decimal("0.00001")
    offset = direction * 4 * tick if favorable else Decimal(0)
    execution = packet(
        step + 2,
        price=_against_position(host.cursor_root, direction),
        depth=1000,
        book_offset=offset,
    )
    result = apply(host, execution)
    assert result["status"] == "NET_REVERSAL_BOOKED"
    assert result["orders_sent"] == result["permits_created"] == 0
    fill = result["fill"]
    assert fill["side"] == ("SELL" if direction == 1 else "BUY")
    qty = Decimal(fill["quantity"])
    assert (
        qty == abs(Decimal(result["current_contracts"]) - Decimal(result["target_contracts"])) > 5
    )
    # The fixture has five at the best level and the rest one tick deeper.
    best = execution.mark + offset - direction * tick
    total = 5 * best + (qty - 5) * (best - direction * tick)
    unit = execution.native_contract.contract_size
    assert Decimal(fill["fill_price"]) == total / qty
    assert Fraction(total) / Fraction(qty) % Fraction(tick)
    assert Fraction(fill["notional"]) == Fraction(total) * Fraction(unit)
    assert Fraction(fill["fee"]) == Fraction(fill["notional"]) / 2000
    assert (
        Decimal(fill["slippage_cost"]) == max(0, direction * (execution.mark * qty - total)) * unit
    )
    assert (Decimal(fill["slippage_cost"]) == 0) == favorable
    path = root / "reversals" / (first["episode_id"] + ".json")
    original = path.read_bytes()
    plan = json.loads(original)["plan"]
    assert Decimal(plan["slot2_book"]["risk_price"]) == best - direction * tick
    assert plan["costs"]["net_fee"] == fill["fee"]
    assert Decimal(plan["slot2_book"]["total"]) == total
    restored = resume()
    assert restored.last_receipt == result
    assert restored.accounting.position.entry_price == total / qty
    assert apply(restored, execution)["status"] == "WAITING_FOR_NEW_MARK"
    assert len(restored.fills) == 2
    assert path.read_bytes() == original

    # Even a recomputed plan ID must not permit a different fill or an unrelated book.
    for field in ("book", "price", "fee", "clock", "missing"):
        record = json.loads(original)
        plan = record["plan"]
        if field == "book":
            plan["slot2_book"]["sources"]["book"]["body"] += " "
        elif field == "price":
            record["fill"]["fill_price"] = str(execution.mark)
        elif field == "fee":
            record["fill"]["fee"] = str(Decimal(fill["fee"]) + Decimal("0.00000001"))
        elif field == "clock":
            record["fill"]["event_time_unix"] += 6
        else:
            del plan["slot2_book"]
        record["fill"]["fill_id"] = "direct-reversal:" + canonical_digest_v1(plan)
        path.write_text(json.dumps(record))
        with pytest.raises(
            ValueError, match="SLOT2_REVERSAL_|ZKP_PAPER_REVERSAL_BOOKING_BINDING_MISMATCH"
        ):
            resume()
    path.write_bytes(original)
    assert resume().last_receipt == result
