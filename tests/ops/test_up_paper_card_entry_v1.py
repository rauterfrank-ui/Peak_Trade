"""Offline checks for the card consumed by the flat UP Paper entry."""

from dataclasses import replace
from decimal import Decimal
import json
import socket
from types import SimpleNamespace

import pytest

from tests.ops._historical_slot_survival_v1 import historical_slot_scenario

from src.ops.instrument_card_stream_v1 import InstrumentCardStreamV1, paper_budget_source_v1
from src.ops.master_v2_card_precheck_v1 import review_entry_cards_v1
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import (
    ZkpPaperEntryV1,
    _slot2_opening_quantity_cap,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    RankedPaperSlotV1,
    XperpPaperSlotV1,
)
from tests.ops.test_zkp_lane1_paper_opening_v1 import REPO, _market, UP_PAPER_SLOT


@pytest.mark.parametrize(
    "slot, depth, exceeds_cost_limit",
    [
        (
            RankedPaperSlotV1(
                "LANE_2",
                "SOL-USDT-SWAP",
                "okx_eea:linear_perpetual:SOL:USDT:USDT:sol-usdt-swap",
                "SOL",
                "USDT",
                "SWAP",
            ),
            50,
            False,
        ),
        (
            RankedPaperSlotV1(
                "LANE_5",
                "SOL-USDT-310919",
                "okx_eea:linear_dated_future:SOL:USDT:USDT:sol-usdt-310919",
                "SOL",
                "USDT",
                "FUTURES",
            ),
            50,
            False,
        ),
        (UP_PAPER_SLOT, 1000, False),
        (XperpPaperSlotV1("LANE_2", "SOL", "310919"), 50, False),
        (XperpPaperSlotV1("LANE_2", "SOL", "310919"), 1000, False),
        (XperpPaperSlotV1("LANE_5", "SOL", "310919"), 1000, True),
    ],
)
@pytest.mark.parametrize("direction", [1, -1])
@historical_slot_scenario()
def test_up_deferral_keeps_mark_and_clears_confirmation(
    tmp_path, direction, slot, depth, exceeds_cost_limit, monkeypatch
):
    def offline(*args):
        pytest.fail("Offline Paper fixture opened a connection")

    monkeypatch.setattr(socket.socket, "connect", offline)
    root = tmp_path.resolve() / "up-paper"
    session = ZkpPaperEntryV1(
        root=root,
        repo=REPO,
        revision="f" * 40,
        duration=60,
        initial_market=_market(slot=slot),
        slot=slot,
    )
    cards = InstrumentCardStreamV1(
        root=root,
        bound=session.bound,
        lane_id=slot.lane_id,
        source_mode="PAPER",
        session_id=root.name,
        budget_source=paper_budget_source_v1(lambda: session),
    )
    path = session.cursor_root / "current_productive_sidestate_confirmation_cursor_v1.json"
    side = "BUY" if direction == 1 else "SELL"
    state_name = "bull_confirmation_state" if direction == 1 else "bear_confirmation_state"

    def tick(n, *, block=False, fault=None):
        market = _market(
            n,
            slot=slot,
            direction=direction,
            depth=depth,
            book_offset=Decimal(direction) * Decimal("0.0015") if block else Decimal(0),
        )
        now = market.observed_unix + 0.01
        card = cards.update_v1(market, now=now)
        review = review_entry_cards_v1({slot.lane_id: cards.entry_card_v1()}, now=now)[slot.lane_id]
        assert review["sides"][side]["eligible"] is (not block)
        version = "0" * 64 if fault == "version" else card["version"]
        if fault == "budget":
            original = cards.budget_source
            monkeypatch.setattr(
                cards,
                "budget_source",
                lambda **kw: dict(original(**kw), available_for_new_entry="0"),
            )
        times = iter([now, now, card["valid_until_unix"]] if fault == "expired" else [])
        try:
            return session.step_v1(
                market, clock=lambda: next(times, now), paper_card=(cards, version)
            )
        finally:
            if fault == "budget":
                monkeypatch.setattr(cards, "budget_source", original)

    def state():
        return json.loads(path.read_bytes())["cap61_confirmation_state"]

    for i in range(6):
        tick(i)
        if (
            state()["confirmation_side_carrier"][state_name][
                "distinct_confirmation_observation_count"
            ]
            == 1
        ):
            break
    else:
        pytest.fail("fixture did not reach the first confirmation")
    before = path.read_bytes()
    versions = cards.root / "versions"
    first_hit_card = (versions / cards.current["version"] / "market.json").read_bytes()
    for fault in ("expired", "version", "budget"):
        with pytest.raises(ValueError, match="PAPER_ENTRY_CARD"):
            tick(i + 1, fault=fault)
        assert path.read_bytes() == before
    assert tick(i + 1, block=True)["status"] == "CARD_MARKET_SIDE_NOT_RELEASED"
    assert (
        state()["confirmation_side_carrier"][state_name]["distinct_confirmation_observation_count"]
        == 0
    )
    assert (
        state()["observation_acceptance_state"]["last_accepted_observation_identity"][
            "venue_event_time"
        ]
        == _market(i + 1, slot=slot).market_event_unix
    )
    saved = path.read_bytes()
    assert tick(i + 1, block=True)["status"] == "WAITING_FOR_NEW_MARK"
    assert path.read_bytes() == saved
    version = json.loads(saved)["entry_assessment_frame"]["card_version"]
    blocked_card = versions / version / "market.json"
    original = blocked_card.read_bytes()
    blocked_card.write_bytes(first_hit_card)
    with pytest.raises(ValueError, match="PAPER_DEFERRED_CARD_MISMATCH"):
        tick(i + 2)
    assert path.read_bytes() == saved
    assert not (root / "opening-plan.json").exists()
    blocked_card.write_bytes(original)
    tick(i + 2)
    assert (
        state()["confirmation_side_carrier"][state_name]["distinct_confirmation_observation_count"]
        == 1
    )
    assert not (root / "opening-plan.json").exists()
    result = tick(i + 3)
    if exceeds_cost_limit:
        assert result["status"] == "BLOCKED"
        assert result["reason_codes"] == ["ZKP_PAPER_ENTRY_NOTIONAL_OR_COST_LIMIT"]
        assert not (root / "opening-fill.json").exists()
    else:
        assert result["status"] == "FIRST_FILL_BOOKED", result.get("reason_codes")
        if slot.lane_id == "LANE_2" and depth == 1000:
            plan = json.loads((root / "opening-plan.json").read_bytes())
            limits = plan["opening_sizing_contracts"]
            assert Decimal(result["fill"]["quantity"]) == Decimal(limits["cost_covered_cap"])
            assert Decimal(limits["cost_covered_cap"]) < Decimal(limits["before_cost_reserve"])


@pytest.mark.parametrize("fill_side", ["BUY", "SELL"])
def test_slot2_cost_cap_obeys_minimum_fractional_lot_and_loss_limit(fill_side):
    market = _market(slot=XperpPaperSlotV1("LANE_2", "SOL", "310919"))
    market = replace(market, lot_size=Decimal("0.5"), venue_minimum=Decimal("2"))
    distance = Decimal("0.001")
    stop = market.mark + (distance if fill_side == "SELL" else -distance)
    sizing = SimpleNamespace(
        protective_stop_price=stop,
        stop_distance=distance,
        scope_capital_limit=Decimal("25"),
        account_equity=Decimal("25"),
        per_trade_risk_limit=Decimal("25"),
    )
    proposed = Decimal("10")
    assert _slot2_opening_quantity_cap(market, sizing, fill_side, proposed) == proposed
    # The book has five contracts at the first level. This limit crosses
    # into the second level and requires sizing on the half-contract grid.
    sizing.scope_capital_limit = Decimal("2.24")
    assert _slot2_opening_quantity_cap(market, sizing, fill_side, proposed) == Decimal("6.5")
    sizing.per_trade_risk_limit = Decimal("0.001")
    assert _slot2_opening_quantity_cap(market, sizing, fill_side, proposed) is None
    sizing.per_trade_risk_limit = Decimal("25")
    sizing.account_equity = (
        market.minimum_order_quantity * market.native_contract.contract_size * market.mark
    )
    assert _slot2_opening_quantity_cap(market, sizing, fill_side, proposed) is None


@pytest.mark.usefixtures("n1_path_reservation")
@historical_slot_scenario()
def test_up_paper_driver_binds_first_fill_to_reviewed_market_card(tmp_path, monkeypatch):
    from scripts.ops import run_zkp_lane1_paper_v1 as driver

    root = tmp_path.resolve() / "up-driver"
    slot = UP_PAPER_SLOT
    first = _market(slot=slot, depth=1000)
    latest = first
    step = 0

    def capture(policy, *, label, output):
        nonlocal latest, step
        step += 1
        assert step < 8, "fixture did not book its first fill"
        latest = _market(step, slot=slot, depth=1000)
        return latest

    class EndAfterFill(Exception):
        pass

    def pause(seconds):
        if (root / "opening-fill.json").exists():
            raise EndAfterFill

    monkeypatch.setattr(driver, "sleep", pause)
    monkeypatch.setattr(driver, "monotonic", lambda: 0)
    monkeypatch.setattr(driver, "time", lambda: latest.observed_unix + 0.01)
    with pytest.raises(EndAfterFill):
        driver._run(
            root,
            first,
            policy=first.policy,
            duration=60,
            started_at=first.observed_unix,
            deadline=60,
            revision="f" * 40,
            capture=capture,
        )
    plan = json.loads((root / "opening-plan.json").read_bytes())
    version = plan["entry_review"]["card_version"]
    folder = root / "instrument-cards" / slot.lane_id / "versions" / version
    card = json.loads((folder / "market.json").read_bytes())["body"]
    decision = json.loads((folder / "decision.json").read_bytes())["body"]["master_v2"]["decision"]
    assert plan["entry_review"] == decision["entry_review"]
    assert card["version"] == version and card["mark_event_unix"] == plan["mark_event_unix"]
    assert decision["status"] == "FIRST_FILL_BOOKED" and decision["orders_sent"] == 0


@pytest.mark.parametrize(
    "direction,carrier", [(1, "bull_confirmation_state"), (-1, "bear_confirmation_state")]
)
@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize(
    "slot,offset,blocked_step",
    [
        pytest.param(UP_PAPER_SLOT, Decimal("0.0015"), 2, id="up"),
        pytest.param(XperpPaperSlotV1("LANE_5", "OL", "310912"), Decimal("0.00025"), 1, id="ol"),
    ],
)
@historical_slot_scenario()
def test_flat_paper_driver_resumes_deferred_mark_once(
    tmp_path, monkeypatch, direction, carrier, slot, offset, blocked_step
):
    from scripts.ops import run_zkp_lane1_paper_v1 as driver

    root = tmp_path.resolve() / f"{slot.base_currency.lower()}-before-fill"
    revision = "f" * 40

    def market(step):
        return _market(
            step,
            slot=slot,
            direction=direction,
            depth=1000,
            book_offset=Decimal(direction) * offset if step == blocked_step else Decimal(0),
        )

    first = market(0)
    inputs = root.with_name(root.name + "-inputs")
    with driver.retain_public_paper_sources_v1(inputs) as retain:
        for name, receipt in first.source_observations.items():
            retain(
                name,
                replace(receipt, pretrade_decision_id=f"{root.name}:0:{name}"),
                json.dumps(receipt.payload).encode(),
            )

    def forbid(*args, **kwargs):
        pytest.fail("unexpected capture or network connection")

    monkeypatch.setattr(socket.socket, "connect", forbid)
    cursor = (
        root
        / "flat-entry-mark-v2"
        / slot.lane_id
        / "current_productive_sidestate_confirmation_cursor_v1.json"
    )

    def count():
        state = json.loads(cursor.read_bytes())["cap61_confirmation_state"]
        return state["confirmation_side_carrier"][carrier][
            "distinct_confirmation_observation_count"
        ]

    requested = iter(range(1, blocked_step + 1))
    last = first
    now = first.observed_unix + 0.01

    result_paths = []

    def capture(policy, *, label, output):
        nonlocal last, now
        result_paths.append(output / "result.json")
        last = market(next(requested))
        now = max(now + 0.01, last.observed_unix + 0.01)
        return last

    class Interruption(Exception):
        pass

    def stop_after_reset(seconds):
        if last == first:
            return
        if last != market(blocked_step):
            assert count() == 1
        else:
            assert count() == 0
            blocked = json.loads(result_paths[-1].read_bytes())
            assert blocked["status"] == "CARD_MARKET_SIDE_NOT_RELEASED"
            assert {
                side for side, row in blocked["entry_review"]["sides"].items() if row["eligible"]
            } == {"SELL" if direction == 1 else "BUY"}
            assert (
                json.loads(cursor.read_bytes())["entry_assessment_frame"]["schema"]
                == "flat_paper_card_entry_deferred.v1"
            )
            raise Interruption

    monkeypatch.setattr(driver, "monotonic", lambda: 0)
    monkeypatch.setattr(driver, "time", lambda: now)
    monkeypatch.setattr(driver, "sleep", stop_after_reset)
    with pytest.raises(Interruption):
        driver._run(
            root,
            first,
            policy=first.policy,
            duration=60,
            started_at=first.observed_unix,
            deadline=60,
            revision=revision,
            capture=capture,
        )
    reset = cursor.read_bytes()
    originals = {
        p: p.read_bytes()
        for p in (root / "paper-profile.json", root / "window.json", root / "initial-result.json")
    }

    def resume(capture_fn, revision=revision):
        return driver._resume(
            root, policy=first.policy, revision=revision, capture=capture_fn, slot=slot
        )

    with pytest.raises(ValueError, match="ORIGINAL_FLAT_PROFILE"):
        resume(forbid, "0" * 40)
    fx_source = inputs / "usdc-index.json"
    original_fx = fx_source.read_bytes()
    fx_source.write_bytes(original_fx + b" ")
    with pytest.raises(ValueError, match="ORIGINAL_INPUT_HASH"):
        resume(forbid)
    fx_source.write_bytes(original_fx)
    cursor.unlink()
    with pytest.raises(ValueError, match="ORIGINAL_FLAT_STATE_REQUIRED"):
        resume(forbid)
    cursor.write_bytes(reset)
    plan = root / "opening-plan.json"
    plan.write_text("{}")
    with pytest.raises(ValueError, match="RECONCILIATION_REQUIRED"):
        resume(forbid)
    plan.unlink()
    assert cursor.read_bytes() == reset
    assert market(blocked_step).g17_window_digest == market(blocked_step + 2).g17_window_digest

    requested = iter([blocked_step, blocked_step + 1, blocked_step + 1, blocked_step + 2])
    hits = []

    def observe(seconds):
        if (root / "opening-fill.json").exists():
            raise Interruption
        if last == market(blocked_step):
            assert cursor.read_bytes() == reset
        elif last == market(blocked_step + 1):
            assert count() == 1
            hits.append(cursor.read_bytes())
        assert not plan.exists()

    monkeypatch.setattr(driver, "sleep", observe)
    with pytest.raises(Interruption):
        resume(capture)
    assert len(hits) == 2 and hits[0] == hits[1]
    assert [json.loads(p.read_bytes())["status"] for p in result_paths[-4:]] == [
        "WAITING_FOR_NEW_MARK",
        "EVALUATED",
        "WAITING_FOR_NEW_MARK",
        "FIRST_FILL_BOOKED",
    ]
    result = json.loads(plan.read_bytes())
    assert result["mark_event_unix"] == market(blocked_step + 2).market_event_unix
    assert result["decision_outcome"] == ("enter_long" if direction == 1 else "enter_short")
    assert (
        result["entry_review"]["card_version"]
        == json.loads((root / "instrument-cards" / slot.lane_id / "latest.json").read_bytes())[
            "body"
        ]["version"]
    )
    assert originals == {p: p.read_bytes() for p in originals}
    assert list(root.rglob(cursor.name)) == [cursor]


@pytest.mark.parametrize(
    "direction,carrier,outcome",
    [
        pytest.param(1, "bull_confirmation_state", "enter_long", id="long-long"),
        pytest.param(-1, "bear_confirmation_state", "enter_short", id="short-short"),
    ],
)
@pytest.mark.usefixtures("n1_path_reservation")
@historical_slot_scenario()
def test_ol_paper_resumes_first_hit_and_books_once(
    tmp_path, monkeypatch, direction, carrier, outcome
):
    from scripts.ops import run_zkp_lane1_paper_v1 as driver

    root = tmp_path.resolve() / "ol-first-hit"
    slot = XperpPaperSlotV1("LANE_5", "OL", "310912")
    revision = "f" * 40

    def market(step):
        return _market(
            step,
            slot=slot,
            direction=direction,
            depth=1000,
            book_offset=Decimal(direction) * Decimal("0.00025") if step == 1 else Decimal(0),
        )

    def forbid_network(*args):
        pytest.fail("unexpected network connection in offline OL restart")

    monkeypatch.setattr(socket.socket, "connect", forbid_network)
    first = market(0)
    with driver.retain_public_paper_sources_v1(root.with_name(root.name + "-inputs")) as retain:
        for name, receipt in first.source_observations.items():
            retain(
                name,
                replace(receipt, pretrade_decision_id=f"{root.name}:0:{name}"),
                json.dumps(receipt.payload).encode(),
            )

    now = first.observed_unix + 0.01
    steps = iter([1, 2])
    results = []

    class Interruption(Exception):
        pass

    def capture(policy, *, label, output):
        nonlocal now
        observation = market(next(steps))
        results.append(output / "result.json")
        now = max(now + 0.01, observation.observed_unix + 0.01)
        return observation

    def stop_after_first_hit(seconds):
        if len(results) == 2:
            raise Interruption

    monkeypatch.setattr(driver, "time", lambda: now)
    monkeypatch.setattr(driver, "monotonic", lambda: 0)
    monkeypatch.setattr(driver, "sleep", stop_after_first_hit)
    with pytest.raises(Interruption):
        driver._run(
            root,
            first,
            policy=first.policy,
            duration=60,
            started_at=first.observed_unix,
            deadline=60,
            revision=revision,
            capture=capture,
        )

    cursor = (
        root
        / "flat-entry-mark-v2"
        / slot.lane_id
        / "current_productive_sidestate_confirmation_cursor_v1.json"
    )
    first_hit = cursor.read_bytes()
    sides = json.loads(first_hit)["cap61_confirmation_state"]["confirmation_side_carrier"]
    assert sides[carrier]["distinct_confirmation_observation_count"] == 1
    assert [json.loads(p.read_bytes())["status"] for p in results] == [
        "CARD_MARKET_SIDE_NOT_RELEASED",
        "EVALUATED",
    ]
    plan, fill = root / "opening-plan.json", root / "opening-fill.json"
    assert not plan.exists() and not fill.exists()
    originals = {p: p.read_bytes() for p in (root / "window.json", root / "paper-profile.json")}

    # Replay the first hit, deliver the distinct confirmation, then replay the fill Mark.
    steps = iter([2, 3, 3])
    booked = {}

    def inspect_resume(seconds):
        if len(results) == 3:
            assert cursor.read_bytes() == first_hit
            assert not plan.exists() and not fill.exists()
        elif len(results) == 4:
            booked.update({p: p.read_bytes() for p in (plan, fill)})
        elif len(results) == 5:
            raise Interruption

    monkeypatch.setattr(driver, "sleep", inspect_resume)
    with pytest.raises(Interruption):
        driver._resume(root, policy=first.policy, revision=revision, slot=slot, capture=capture)

    assert [json.loads(p.read_bytes())["status"] for p in results[2:]] == [
        "WAITING_FOR_NEW_MARK",
        "FIRST_FILL_BOOKED",
        "WAITING_FOR_NEW_MARK",
    ]
    assert booked == {p: p.read_bytes() for p in (plan, fill)}
    assert originals == {p: p.read_bytes() for p in originals}
    assert list(root.rglob(cursor.name)) == [cursor]
    entry = json.loads(plan.read_bytes())
    assert entry["decision_outcome"] == outcome
    assert entry["mark_event_unix"] == market(3).market_event_unix
    version = entry["entry_review"]["card_version"]
    card_dir = root / "instrument-cards" / slot.lane_id / "versions" / version
    decision = json.loads((card_dir / "decision.json").read_bytes())["body"]["master_v2"][
        "decision"
    ]
    assert decision["status"] == "FIRST_FILL_BOOKED"
    assert decision["entry_review"] == entry["entry_review"]
