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
    if slot == 2:
        returns = packet["account_returns"]
        assert returns["lane"] == slot
        assert returns["executable"]["status"] == "UNAVAILABLE"
        assert Decimal(returns["closed_prefix"]["net_quote"]) == sum(
            Decimal(m["simulated_net_pnl"]) for m in measurements
        )
        assert returns["closed_prefix"]["time_adjusted"]["status"] == "OBSERVED"
    else:
        assert "account_returns" not in packet
        assert all("account_after" not in e["execution"] for e in packet["episodes"])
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
    if slot == 5:
        assert "paper_slot2_capital_v1" not in reader.archive.opening
        assert all(
            "paper_slot2_capital_v1" not in rec for _, _, rec in reader.archive.closed().values()
        )
    return row, returned


def check_paper2_capital(root, row, returned, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_capital_v1 import FIELD

    profile = b.source._read(root / "paper-profile.json")
    row["initial_selection"] = profile["ranked_config"]["n5_source"]["selection_digest"]
    history = b.Slot2CapitalHistory()
    source = b._paper(root, 2, row, returned, history)
    assert source["account_returns"]["bound_capital_hours"]["reason"] == "NO_RESERVATION_HISTORY"
    run = SimpleNamespace(
        sha=profile["repository_sha"],
        session=lambda i: root.name if i == 2 else "foreign",
        identity=lambda: "offline",
        attempt=1,
    )
    identity = dict(
        branch_id=b.BRANCH,
        run=run.identity(),
        slot=2,
        session=root.name,
        purpose=b.ROLES[2],
        surface=b.SURFACES[2],
        contract_version=4,
    )
    packet = dict(
        identity=identity,
        authority="NONE",
        instrument=row["instrument"],
        native=row["native"],
        revision=run.sha,
        source=source,
        returned_at=returned,
        initial_selection=row["initial_selection"],
    )
    parent = dict(key=b.digest(identity), packet=packet, content_digest=b.digest(packet))
    child = history.child(parent, run)["packet"]
    assert child["right_censored"] and child["currency"] == profile["contract"]["quote_currency"]
    events = child["events"]
    archive = history.archive
    chain = archive.closed()
    assert len(events) == len(chain) + 1
    assert events[0]["reason"] == "RESERVE" and events[0]["prior_id"] is None
    assert events[-1]["after"] != "0" and events[-1] == child["last_checkpoint"]
    total = Decimal(0)
    previous = archive.opening["fill"]
    for index, (_, _, booking) in enumerate(chain.values()):
        current, successor = events[index : index + 2]
        assert successor["reason"] == "REPLACE"
        assert successor["before"] == current["after"]
        assert successor["prior_id"] == current["active_id"] != successor["active_id"]
        assert successor["previous"] == current["event_digest"]
        assert successor["fill"] == booking["fill"]["fill_id"]
        amount = Decimal(current["after"])
        qty = (
            Decimal(previous["quantity"])
            if not index
            else abs(Decimal(last_plan["target_contracts"]))
        )
        assert amount == (
            Decimal(previous["mark_price"])
            * qty
            * Decimal(profile["contract"]["contract_size"])
            * Decimal(profile["contract"]["initial_margin_rate"])
        )
        total += amount * (
            Decimal(str(booking["fill"]["event_time_unix"]))
            - Decimal(str(previous["event_time_unix"]))
        )
        previous, last_plan = booking["fill"], booking["plan"]
    assert Decimal(child["simulated_bound_capital_hours"]) == total / 3600
    assert Decimal(child["occupied_seconds"]) == Decimal(events[-1]["effective_at"]) - Decimal(
        events[0]["effective_at"]
    )

    with monkeypatch.context() as mp:
        mp.delitem(archive.opening, FIELD)
        assert (
            b._capital_result(history, parent, run, False, slot=2)["reason"]
            == "NO_RESERVATION_HISTORY"
        )
    for field in ("after", "effective_at", "previous", "lane", "active_id", None):
        with monkeypatch.context() as mp:
            broken = deepcopy(chain)
            last = list(broken.values())[-1][2]
            if field:
                last[FIELD][field] = "foreign"
            else:
                del last[FIELD]
            mp.setattr(archive, "closed", lambda: broken)
            assert b._capital_result(history, parent, run, False, slot=2)["status"] == "UNAVAILABLE"

    wrong = dict(packet, identity=dict(identity, slot=5))
    with pytest.raises(ValueError, match="PARENT"):
        history.child(
            dict(
                parent,
                packet=wrong,
                key=b.digest(wrong["identity"]),
                content_digest=b.digest(wrong),
            ),
            run,
        )
    with monkeypatch.context() as mp:
        state = tmp_path.resolve() / "b-offline"
        mp.setattr(b, "STATE", state)
        mp.setattr(b, "SOURCE", state / "scheduled-test-slots-v1")
        mp.setattr(b, "STORE", state / "scheduled-slot-economics-v1")
        assert (
            not b._capital_result(history, parent, run, False, slot=2)["persisted"]
            and not state.exists()
        )
        assert b._capital_result(history, parent, run, True, slot=2)["status"] == "UNAVAILABLE"
        b._publish(parent, run, 2)
        folder = b.STORE / root.name
        path = folder / (parent["key"] + ".json")
        before = path.read_bytes()
        result = b._capital_result(history, parent, run, True, slot=2)
        assert result["persisted"], result
        target = folder / "capital-v1" / (result["key"] + ".json")
        assert json.loads(target.read_bytes())["packet"] == child
        fresh = b.Slot2CapitalHistory()
        assert b._paper(root, 2, row, returned, fresh) == source
        assert b._capital_result(fresh, parent, run, True, slot=2) == result
        target.write_text("{}")
        assert b._capital_result(history, parent, run, True, slot=2)["status"] == "UNAVAILABLE"
        assert path.read_bytes() == before
