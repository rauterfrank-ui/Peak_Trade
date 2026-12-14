"""Probe Branch B from sealed native Paper host fixtures. No scheduled admission."""

from copy import deepcopy
from decimal import Decimal
import json

import pytest

from scripts.ops import admit_slot_economics_v1 as b
from scripts.ops.slot_economics_execution_v1 import _paper_price
from src.ops.bounded_peaktrade_system_composition_v1.paper_episode_outcome_v1 import (
    paper_episode_fee_observation_v1,
)


def check_paper_execution(root, slot):
    before = (root / "MANIFEST.sha256").read_bytes()
    lane = f"LANE_{slot}"
    measurements = [
        b.source.read_paper_episode_outcome_v1(
            root, eid, expected_lane_id=lane, include_decision_evidence=True
        )
        for eid in b.source.closed_paper_episode_ids_v1(root)
    ]
    assert measurements
    first = measurements[0]
    row = dict(
        instrument=first["instrument_id"],
        native=first["venue_native_id"],
        initial_selection="fixture",
        open_successor_excluded=True,
        episodes=[],
    )
    for m in measurements:
        entry, exit_leg = m["fill_bindings"]
        row["episodes"].append(
            dict(
                episode=m["episode_id"],
                digest=m["outcome_digest"],
                currency=m["currency"],
                opening_decision=entry["decision_id"],
                closing_decision=exit_leg["decision_id"],
                decision_at=entry["decision_observed_at_utc"],
                close_at=m["observed_at_utc"],
            )
        )
    returned = b._utc(measurements[-1]["observed_at_utc"]) + 1
    packet = b._paper(root, slot, row, returned)
    assert packet == b._paper(root, slot, row, returned)
    for episode, original_episode in zip(packet["episodes"], measurements, strict=True):
        observation = paper_episode_fee_observation_v1(root, original_episode)
        costs = episode["costs"]
        assert costs["basis"]["family"] == "PAPER_CLOSED_EPISODE"
        assert costs["basis"]["clock"] == "FILL_TO_FILL"
        assert costs["basis_digest"] == b.digest(costs["basis"])
        assert Decimal(costs["basis"]["close_book_contracts"]) > Decimal(
            costs["basis"]["contracts"]
        )
        assert costs["basis"]["currency"] == observation["currency"]
        assert costs["fee_bps_on_turnover"] == observation["fee_basis_points"]
        assert costs["turnover_quote"] == observation["notional"]
        assert costs["fees_quote"] == observation["fees"]
        assert costs["funding_signed_quote"] == original_episode["funding_pnl"]
        assert (
            costs["slippage_in_fill_quote"]
            == original_episode["slippage_already_reflected_in_fill_prices"]
        )
    profile = json.loads((root / "paper-profile.json").read_bytes())
    original = json.loads((root / "opening-plan.json").read_bytes())
    fill = original["fill"]
    e = packet["episodes"][0]["execution"]
    assert e["entry"]["price_source"] == "BOOK_TICK_ROUNDED"
    assert e["entry"]["fill_price"] == fill["fill_price"]
    assert e["close"]["price_source"] == "BOOK_NET_DELTA_VWAP"
    assert e["opened_notional_quote"] == fill["notional"]
    assert Decimal(e["opened_notional_usdc"]) == Decimal(fill["notional"]) / Decimal(
        original["budget_assessment"]["usdt_per_usdc"]
    )
    contract = profile["contract"]
    mark_value = (
        Decimal(fill["mark_price"]) * Decimal(fill["quantity"]) * Decimal(contract["contract_size"])
    )
    assert Decimal(e["initial_margin_required_quote"]) == mark_value * Decimal(
        contract["initial_margin_rate"]
    )
    assert Decimal(e["position_after_entry_at_mark_quote"]) == mark_value
    assert e["closed_notional_quote"] == first["fill_bindings"][1]["notional"]
    assert packet["episodes"][0]["net"] == first["simulated_net_pnl"]
    reader = b.PaperExecutions(root, slot, row["episodes"])
    with pytest.raises(ValueError):
        b.PaperExecutions(root, 7 - slot, row["episodes"])
    with pytest.raises(ValueError, match="B_PAPER_EXECUTION_CHAIN"):
        b.PaperExecutions(root, slot, [])
    booking = reader.archive.read(f"reversals/{first['episode_id']}.json")
    assert Decimal(e["closed_notional_quote"]) < Decimal(booking["fill"]["notional"])
    if len(measurements) == 2:
        following = packet["episodes"][1]["execution"]
        assert following["entry"]["price_source"] == "BOOK_NET_DELTA_VWAP"
        assert following["entry"]["fill_id"] == e["close"]["fill_id"]
        combined = Decimal(e["closed_notional_quote"]) + Decimal(following["opened_notional_quote"])
        assert combined + Decimal(e["close_fill_rounding_residual_quote"]) == Decimal(
            booking["fill"]["notional"]
        )
    plan = deepcopy(booking["plan"])
    key = f"slot{slot}_book"
    plan[f"slot{7 - slot}_book"] = plan[key]
    with pytest.raises(ValueError, match="B_PAPER_REVERSAL_BOOK_REQUIRED"):
        _paper_price(reader.archive.slot, plan, booking["fill"], first=False)
    del plan[f"slot{7 - slot}_book"]
    plan[key]["sources"]["usdc-index"]["body"] += " "
    with pytest.raises(ValueError, match="B_PAPER_FX_DIGEST"):
        _paper_price(reader.archive.slot, plan, booking["fill"], first=False)
    assert (root / "MANIFEST.sha256").read_bytes() == before
