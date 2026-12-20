"""Probe Branch B from sealed native Paper host fixtures. No scheduled admission."""

from copy import deepcopy
from decimal import Decimal
import json
from types import SimpleNamespace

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
    returns = packet["account_returns"]
    assert returns["lane"] == slot
    assert returns["executable"]["status"] == "UNAVAILABLE"
    assert Decimal(returns["closed_prefix"]["net_quote"]) == sum(
        Decimal(m["simulated_net_pnl"]) for m in measurements
    )
    assert returns["closed_prefix"]["time_adjusted"]["status"] == "OBSERVED"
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
    assert e["entry"]["price_source"] == "BOOK_EXACT_VWAP"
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
    damaged = deepcopy(original)
    damaged["opening_book_v1"]["body"] += " "
    with pytest.raises(ValueError, match="B_PAPER_OPENING_BOOK_MISMATCH"):
        _paper_price(reader.archive.slot, damaged, fill, first=True)
    with pytest.raises(ValueError, match="B_PAPER_OPENING_VWAP_MISMATCH"):
        _paper_price(reader.archive.slot, original, dict(fill, fill_price="999"), first=True)
    legacy = deepcopy(original)
    del legacy["opening_book_v1"]
    historical = dict(fill, fill_price=legacy["liquidity"]["open_price_usdt"])
    assert (
        _paper_price(reader.archive.slot, legacy, historical, first=True)[0] == "BOOK_TICK_ROUNDED"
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
    peer_field = f"paper_slot{7 - slot}_capital_v1"
    assert peer_field not in reader.archive.opening
    assert all(peer_field not in rec for _, _, rec in reader.archive.closed().values())
    return row, returned


def check_capital_receipt_order(parent, history, run, slot, monkeypatch):
    """Use the same original history with a delayed parent and a separate receipt store."""
    state = b.STATE.parent / "delayed-parent"
    known = parent["packet"]["returned_at"] + 2
    with monkeypatch.context() as mp:
        mp.setattr(b, "STATE", state)
        mp.setattr(b, "SOURCE", state / "scheduled-test-slots-v1")
        mp.setattr(b, "STORE", state / "scheduled-slot-economics-v1")
        mp.setattr(b, "time", SimpleNamespace(time=lambda: now))
        mp.setattr(run, "attempt", 2)
        now = known
        b._publish(parent, run, slot)
        folder = b.STORE / run.session(slot)
        path = folder / (parent["key"] + ".json")
        before = path.read_bytes()
        target = folder / "capital-v1" / (history.child(parent, run)["key"] + ".json")

        def publish():
            return b._capital_result(history, parent, run, True, slot=slot)

        # The source has returned, but knowledge would predate the parent.
        now = known - 0.5
        blocked = publish()
        assert blocked["status"] == "UNAVAILABLE" and not blocked["persisted"]
        assert not target.exists()
        now = known + 1
        run.attempt = 1
        assert publish()["reason"] == "B_CAPITAL_PARENT_READBACK_CONFLICT"
        assert not target.exists()
        run.attempt = 3
        delayed = publish()
        assert delayed["persisted"] and delayed["known_at_unix"] == now
        original = target.read_bytes()
        receipt = json.loads(original)
        assert receipt["first_attempt_seen"] == 3
        run.attempt = 4
        assert publish() == delayed and target.read_bytes() == original

        # Only the claimed attempt changes. The packet and the clocks still match.
        receipt["first_attempt_seen"] = 1
        receipt.pop("receipt_digest")
        receipt["receipt_digest"] = b.digest(receipt)
        target.write_text(json.dumps(receipt))
        changed = target.read_bytes()
        for attempt in (2, 4):
            run.attempt = attempt
            invalid = publish()
            assert invalid["status"] == "UNAVAILABLE" and not invalid["persisted"]
            assert invalid["reason"] == "B_READBACK_CONFLICT"
            assert target.read_bytes() == changed and path.read_bytes() == before


def check_paper_capital(root, row, returned, monkeypatch, tmp_path, slot):
    reader = {2: b.Slot2CapitalHistory, 5: b.Slot5CapitalHistory}[slot]
    field_name = reader.field

    profile = b.source._read(root / "paper-profile.json")
    row["initial_selection"] = profile["ranked_config"]["n5_source"]["selection_digest"]
    history = reader()
    source = b._paper(root, slot, row, returned, history)
    assert source["account_returns"]["bound_capital_hours"]["reason"] == "NO_RESERVATION_HISTORY"
    run = SimpleNamespace(
        sha=profile["repository_sha"],
        session=lambda i: root.name if i == slot else "foreign",
        identity=lambda: "offline",
        attempt=1,
    )
    identity = dict(
        branch_id=b.BRANCH,
        run=run.identity(),
        slot=slot,
        session=root.name,
        purpose=b.ROLES[slot],
        surface=b.SURFACES[slot],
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
    if slot == 5:
        from src.ops.bounded_peaktrade_system_composition_v1.slot5_paper_capital_v1 import (
            RULE_FIELD,
            RULE_DIGEST,
        )

        assert profile[RULE_FIELD] == child["identity"]["profile_digest"] == RULE_DIGEST
        assert all(e["rule_digest"] == RULE_DIGEST and e["lane"] == "LANE_5" for e in events)
        for changed in ("rule", "session", "missing"):
            with monkeypatch.context() as mp:
                if changed == "missing":
                    mp.delitem(archive.profile, RULE_FIELD)
                elif changed == "rule":
                    mp.setitem(archive.profile, RULE_FIELD, "foreign")
                else:
                    mp.setitem(
                        archive.profile["ranked_config"], "independent_slot5_session", "foreign"
                    )
                original_read = archive.read
                mp.setattr(
                    archive,
                    "read",
                    lambda path: (
                        archive.profile if path == "paper-profile.json" else original_read(path)
                    ),
                )
                with pytest.raises(ValueError, match="B_SLOT5_FROZEN_RULE"):
                    history.child(parent, run)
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
        mp.delitem(archive.opening, field_name)
        assert (
            b._capital_result(history, parent, run, False, slot=slot)["reason"]
            == "NO_RESERVATION_HISTORY"
        )
    damage = ["after", "effective_at", "previous", "lane", "active_id", None]
    if slot == 5:
        damage.extend(["rule_digest", "foreign_receipt"])
    for field in damage:
        with monkeypatch.context() as mp:
            broken = deepcopy(chain)
            last = list(broken.values())[-1][2]
            if field == "foreign_receipt":
                last["paper_slot2_capital_v1"] = deepcopy(last[field_name])
            elif field:
                last[field_name][field] = "foreign"
            else:
                del last[field_name]
            mp.setattr(archive, "closed", lambda: broken)
            assert (
                b._capital_result(history, parent, run, False, slot=slot)["status"] == "UNAVAILABLE"
            )

    wrong = dict(packet, identity=dict(identity, slot=7 - slot))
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
            not b._capital_result(history, parent, run, False, slot=slot)["persisted"]
            and not state.exists()
        )
        assert b._capital_result(history, parent, run, True, slot=slot)["status"] == "UNAVAILABLE"
        check_capital_receipt_order(parent, history, run, slot, mp)
        b._publish(parent, run, slot)
        folder = b.STORE / root.name
        path = folder / (parent["key"] + ".json")
        before = path.read_bytes()
        result = b._capital_result(history, parent, run, True, slot=slot)
        assert result["persisted"], result
        target = folder / "capital-v1" / (result["key"] + ".json")
        assert json.loads(target.read_bytes())["packet"] == child
        fresh = reader()
        assert b._paper(root, slot, row, returned, fresh) == source
        assert b._capital_result(fresh, parent, run, True, slot=slot) == result
        target.write_text("{}")
        assert b._capital_result(history, parent, run, True, slot=slot)["status"] == "UNAVAILABLE"
        assert path.read_bytes() == before
