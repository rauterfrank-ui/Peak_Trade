"""Exercise the real offline Shadow writer, pinned B reader and immutable child readback."""

from decimal import Decimal as D
from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

from scripts.ops import admit_slot_economics_v1 as b
from tests.ops.slot_economics_execution_checks import check_capital_receipt_order


def check_shadow_history(root, manifest, kind, lane, tmp_path, monkeypatch):
    with (root / b.BRIDGE_CYCLE_LEDGER_FILENAME).open() as stream:
        cycles = [json.loads(line) for line in stream]
    reader = {1: b.Slot1CapitalHistory, 4: b.Slot4CapitalHistory}[lane]
    field_name = reader.field
    peer = 4 if lane == 1 else 1
    assert all(f"shadow_slot{peer}_capital_v1" not in c for c in cycles)
    first = next(c for c in cycles if c["canonical_market_context_typed_estimate_present"])
    clock = first["shadow_decision_timing"]
    ref = manifest["n5_assignment"]
    session = manifest["session_id"]
    row = dict(
        manifest_digest=sha256((root / "evidence_manifest.sha256").read_bytes()).hexdigest(),
        instrument=manifest["canonical_instrument_id"],
        native=manifest["venue_instrument_id"],
        mapping_digest=manifest["mapping_digest"],
        observed_selection=ref["selection_digest"],
        decision_at=clock["canonical_decision_time_utc"],
        decision_ref=first["ddo_capture"]["record_ids"][0],
        mark_event_ts_unix=clock["mark_event_ts_unix"],
        input_available_ts_unix=clock["decision_input_available_ts_unix"],
        input_digest="fixture",
        decision_digest="fixture",
    )
    returned = clock["decision_cycle_ts_unix"] + 7300
    history = reader()
    source = b._shadow_series(root, session, row, returned, lane, history)
    assert source["account_returns"]["bound_capital_hours"]["reason"] == "NO_RESERVATION_HISTORY"
    run = SimpleNamespace(
        sha="a" * 40,
        session=lambda slot: session if slot == lane else "foreign",
        identity=lambda: "offline",
        attempt=1,
    )
    identity = dict(
        branch_id=b.BRANCH,
        run=run.identity(),
        slot=lane,
        session=session,
        purpose=b.ROLES[lane],
        surface=b.SURFACES[lane],
        contract_version=5,
    )
    packet = dict(
        identity=identity,
        authority="NONE",
        instrument=row["instrument"],
        native=row["native"],
        revision=run.sha,
        source=source,
        returned_at=returned,
    )
    parent = dict(key=b.digest(identity), packet=packet, content_digest=b.digest(packet))
    child = history.child(parent, run)["packet"]
    assert child["right_censored"] and child["currency"] == ("USD" if kind == "XPERP" else "USDT")
    events = child["events"]
    assert [e["reason"] for e in events] == (
        ["RESERVE", "REPLACE"]
        if kind == "XPERP"
        else ["RESERVE", "RELEASE_CONFIRMED_EXIT", "RESERVE"]
    )
    assert events[1]["prior_id"] == events[0]["active_id"] != events[-1]["active_id"]
    assert all(D(e["envelope"]) == D(e["after"]) + D(e["free"]) for e in events)
    if kind == "SWAP":
        assert D(events[1]["after"]) == 0 and events[2]["prior_id"] is None
    else:
        assert D(events[1]["after"]) > 0
    t = [D(e["effective_at"]) for e in events]
    end = D(str(cycles[-1]["shadow_decision_timing"]["bridge_return_ts_unix"]))
    seconds = (t[1] - t[0]) + (end - t[-1])
    amounts = [
        D(
            (c.get("ranked_shadow_first_purchase") or c.get("ranked_shadow_reversal"))["sizing"][
                "decision"
            ]["post_sizing_risk"]["resulting_notional"]
        )
        for c in cycles
        if c.get("fill") and not c.get("ranked_shadow_exit")
    ]
    assert [D(events[i]["after"]) for i in (0, -1)] == amounts
    assert D(child["occupied_seconds"]) == seconds
    assert (
        D(child["simulated_bound_capital_hours"])
        == (amounts[0] * (t[1] - t[0]) + amounts[1] * (end - t[-1])) / 3600
    )
    for damage in ("missing", "amount", "time", "foreign", "duplicate"):
        broken = reader()
        if lane == 4:
            broken.bind(root, {})
        for c in cycles[:6]:
            if c["cycle_index"] == 4:
                c = dict(c)
                if damage == "missing":
                    del c[field_name]
                elif damage == "duplicate":
                    broken.observe(c, root)
                else:
                    field = {"amount": "after", "time": "effective_at", "foreign": "lane"}[damage]
                    c[field_name] = dict(
                        c[field_name], **{field: "0" if damage != "foreign" else f"LANE_{peer}"}
                    )
            broken.observe(c, root)
        assert b._capital_result(broken, parent, run, False, slot=lane)["status"] == "UNAVAILABLE"
    wrong = dict(packet, identity=dict(identity, slot=peer))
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
            not b._capital_result(history, parent, run, False, slot=lane)["persisted"]
            and not state.exists()
        )
        assert b._capital_result(history, parent, run, True, slot=lane)["status"] == "UNAVAILABLE"
        check_capital_receipt_order(parent, history, run, lane, mp)
        b._publish(parent, run, lane)
        folder = b.STORE / session
        path = folder / (parent["key"] + ".json")
        before = path.read_bytes()
        result = b._capital_result(history, parent, run, True, slot=lane)
        assert result["persisted"], result
        target = folder / "capital-v1" / (result["key"] + ".json")
        assert json.loads(target.read_bytes())["packet"] == child
        assert b._capital_result(history, parent, run, True, slot=lane) == result
        # A new reader must reconstruct exactly the same child after a retry.
        again = reader()
        if lane == 4:
            again.bind(root, {})
        for c in cycles:
            again.observe(c, root)
        assert b._capital_result(again, parent, run, True, slot=lane) == result
        # Neither the parent nor its capital child may substitute a JSON boolean
        # or float for the original scheduler attempt, even under a new digest.
        for receipt_path, first_attempt in ((path, True), (target, 1.0)):
            raw = receipt_path.read_bytes()
            receipt = json.loads(raw)
            receipt["first_attempt_seen"] = first_attempt
            receipt.pop("receipt_digest")
            receipt["receipt_digest"] = b.digest(receipt)
            receipt_path.write_text(json.dumps(receipt))
            assert (
                b._capital_result(history, parent, run, True, slot=lane)["status"] == "UNAVAILABLE"
            )
            receipt_path.write_bytes(raw)
            assert b._capital_result(history, parent, run, True, slot=lane) == result
        target.write_text("{}")
        assert b._capital_result(history, parent, run, True, slot=lane)["status"] == "UNAVAILABLE"
        assert path.read_bytes() == before
