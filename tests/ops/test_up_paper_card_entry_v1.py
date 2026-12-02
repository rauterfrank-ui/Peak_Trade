"""Offline checks for the card consumed by the flat UP Paper entry."""

from decimal import Decimal
import json
import socket

import pytest

from src.ops.instrument_card_stream_v1 import InstrumentCardStreamV1, paper_budget_source_v1
from src.ops.master_v2_card_precheck_v1 import review_entry_cards_v1
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1
from tests.ops.test_zkp_lane1_paper_opening_v1 import REPO, _market, UP_PAPER_SLOT


@pytest.mark.parametrize("direction", [1, -1])
def test_up_deferral_keeps_mark_and_clears_confirmation(tmp_path, direction, monkeypatch):
    def offline(*args):
        pytest.fail("Offline Paper fixture opened a connection")

    monkeypatch.setattr(socket.socket, "connect", offline)
    root = tmp_path.resolve() / "up-paper"
    slot = UP_PAPER_SLOT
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
            depth=1000,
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
    assert tick(i + 3)["status"] == "FIRST_FILL_BOOKED"


@pytest.mark.usefixtures("n1_path_reservation")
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
