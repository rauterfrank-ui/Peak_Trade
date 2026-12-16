"""Chronological rejection follow-up on original non-live decision owners."""

from copy import deepcopy
from decimal import Decimal as D
import json

import pytest

from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1
from src.ops.instrument_card_stream_v1 import InstrumentCardStreamV1, paper_budget_source_v1
from src.ops.slot_entry_followup_v1 import FIELD, _Tracker, _measure, digest
from tests.ops.test_zkp_lane1_paper_opening_v1 import REPO, _market, UP_PAPER_SLOT


def _paper(root):
    host = ZkpPaperEntryV1(
        root=root,
        repo=REPO,
        revision="f" * 40,
        duration=7200,
        initial_market=_market(slot=UP_PAPER_SLOT),
        slot=UP_PAPER_SLOT,
        resume_flat=root.exists(),
    )
    cards = InstrumentCardStreamV1(
        root=root,
        bound=host.bound,
        lane_id=host.slot.lane_id,
        source_mode="PAPER",
        session_id=root.name,
        budget_source=paper_budget_source_v1(lambda: host),
    )

    def tick(i, direction=1):
        m = _market(i, slot=host.slot, direction=direction)
        now = m.observed_unix + 0.01
        version = cards.update_v1(m, now=now)["version"]
        with cards.observe_v1():
            result = host.step_v1(m, clock=lambda: now, paper_card=(cards, version))
        cards.complete_v1(result)
        path = root / "decisions" / f"{int(m.market_event_unix * 1000)}.json"
        stored = json.loads(path.read_bytes())
        assert host.accounting.position is None and not (root / "opening-plan.json").exists()
        assert stored == result
        return stored, path

    return tick


@pytest.mark.parametrize("direction", [1, -1])
def test_real_paper_restart_durable_readback_and_first_future_book(tmp_path, direction):
    root = tmp_path.resolve() / "flat"
    tick = _paper(root)
    for i in [0, 1]:
        assert FIELD not in tick(i, direction)[0]
    start, path = tick(2, direction)
    original = path.read_bytes()
    registration = start[FIELD]
    receipt = start["entry_review"]["entry_economics"]
    c = receipt["body"]["comparison"]
    assert registration["body"]["registered"] == receipt["sha256"]
    assert registration["body"]["open_windows"] == len(c["windows"])
    assert not registration["body"]["results"]
    before = tick(3, direction)[0]
    assert before[FIELD]["body"]["previous"] == registration["sha256"]
    assert not before[FIELD]["body"]["results"]

    tick = _paper(root)
    later = tick(33, direction)[0]
    follow = later[FIELD]["body"]
    assert digest(follow) == later[FIELD]["sha256"]
    assert (
        follow["authority"] == "NONE"
        and not follow["training_target"]
        and not follow["simulated_fill"]
    )
    assert follow["previous"] == before[FIELD]["sha256"]
    (result,) = follow["results"]
    assert result["source"] == receipt["sha256"]
    assert result["cycle"] == start["cycle_id"] and result["minutes"] == 1
    assert result["prior_mean_quote"] == c["windows"][0]["net_quote"]
    assert result["target"] == receipt["body"]["observed_unix"] + 60
    assert result["status"] == "AFTER_TARGET" and result["book_lag_s"] == pytest.approx(1.79)
    assert D(result["net_quote"]) == D(result["book_net_after_fees"]) > 0
    assert result["exit_side"] == ("SELL" if direction == 1 else "BUY")
    end_market = _market(33, slot=UP_PAPER_SLOT, direction=direction)
    exit_turnover = end_market.book.execution_v1(result["exit_side"], D(c["quantity_contracts"]))[
        1
    ] * D(c["inputs"]["unit"])
    assert D(result["exit_quote"]) == exit_turnover
    opening = D(c["entry_turnover_quote"])
    assert D(result["net_quote"]) == direction * (exit_turnover - opening) - (
        opening + exit_turnover
    ) * D(c["inputs"]["fee"])
    following = _paper(root)(34, direction)[0]
    (second,) = following[FIELD]["body"]["results"]
    assert second["source"] == before[FIELD]["body"]["registered"]
    assert original == path.read_bytes()

    rows = [start, before, later, following]
    for fault in ("price", "scope", "gap", "order", "changed_mean", "duplicate"):
        broken = deepcopy(rows)
        if fault == "price":
            body = broken[2][FIELD]["body"]
            body["results"][0]["net_quote"] = "123456"
            broken[2][FIELD]["sha256"] = digest(body)
        elif fault == "scope":
            broken[1]["entry_review"]["lane_id"] = "LANE_3"
        elif fault == "gap":
            del broken[1]
        elif fault == "order":
            broken[0], broken[1] = broken[1], broken[0]
        elif fault == "duplicate":
            broken.append(broken[-1])
        else:
            broken[0]["entry_review"]["entry_economics"]["body"]["comparison"]["windows"][0][
                "net_quote"
            ] = "1"
        with pytest.raises(ValueError):
            _Tracker("PAPER", root.name).restore(broken)


def test_damaged_history_cannot_change_paper_veto(tmp_path):
    root = tmp_path.resolve() / "flat"
    tick = _paper(root)
    for i in range(3):
        start, path = tick(i)
    assert FIELD in start
    path.write_text("{")
    later, _ = _paper(root)(33)
    assert later["decision_outcome"] == "blocked"
    assert later[FIELD] == dict(status="UNPROVEN_CHAIN", authority="NONE")
    assert path.read_text() == "{"


@pytest.mark.parametrize("fixed", [True, False])
@pytest.mark.parametrize("short", [True, False])
def test_ranked_shadow_replay_overlapping_rejections_and_changed_funding(
    tmp_path, monkeypatch, short, fixed
):
    from tests.ops import test_ranked_shadow_first_purchase_v1 as ranked

    scope = next(s for s in ranked.RANKED_SWAP_SCOPES if s.base == "UP")
    row = dict(
        ranked._perp(scope.native_id, base="UP", ct_val="2"),
        maxMktSz="1000",
        lotSz="0.1",
        minSz="0.2",
    )
    cfg, assignment = ranked.ranked_config(tmp_path, monkeypatch, row, scope)
    begin = ranked.OBSERVED_UNIX
    observe, cycles, state, t, move = ranked.prepare_ranked_entry(
        tmp_path, cfg, assignment, row, short=short, start=begin, price=D(2)
    )
    read = t.get_json

    def quote(path, query):
        response = read(path, query)
        if fixed and path.endswith("/funding-rate"):
            response.payload["data"][0]["fundingTime"] = str(int((begin + 3600) * 1000))
            response.body = json.dumps(response.payload).encode()
        return response

    t.get_json = quote
    for j, offset in enumerate([0, 0.2, 0.4, 0.6, 0.8, 1, 59, 61, 62]):
        t.now = begin + offset
        t.mark = D(2) + (-1 if short else 1) * j * move
        if j == 7:
            state._slot_followup = None
        assert observe(j).bridge_cycle
    assert state.venue_flat and not state.fill_ledger
    due = [
        c
        for c in cycles[:7]
        if c["decision_outcome"] == "blocked"
        and c["instrument_card_entry_review"]["observed_unix"] + 60 <= begin + 61
    ]
    assert all(FIELD not in c for c in cycles if c["decision_outcome"] in ("observe", "no_action"))
    assert [c["cycle_index"] for c in due] == ([3, 4, 5] if short else [4, 5])
    end = cycles[7][FIELD]["body"]
    results = end["results"]
    assert len(cycles[8][FIELD]["body"]["results"]) == 1
    assert [r["source"] for r in results] == [c[FIELD]["body"]["registered"] for c in due]
    assert results[0]["side"] == ("SELL" if short else "BUY")
    assert D(results[0]["quantity_contracts"]) == D("0.2")
    if fixed:
        assert all(
            r["status"] == "AFTER_TARGET"
            and D(r["net_quote"]) > 0
            and r["versus_flat"] == "MISSED_GAIN"
            for r in results
        )
        for r in results:
            assert D(r["net_quote"]) == D(r["gross_quote"]) - D(r["cost_quote"])
            assert D(r["net_quote"]) <= D(r["book_net_after_fees"])
    else:
        assert all(
            r["status"] == "FUNDING_OR_EXPIRY_UNRESOLVED" and r["net_quote"] is None
            for r in results
        )
    restored = _Tracker("RANKED_SHADOW", state.session_id)
    restored.restore(json.loads(json.dumps(cycles)))
    assert restored.remaining == cycles[-1][FIELD]["body"]["open_windows"]


def test_regular_shadow(tmp_path):
    from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
        prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
    )
    from trading.master_v2.canonical_volatility_productive_runtime_cmc_typed_binding_v1 import (
        CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1,
    )
    from tests.ops.test_soph_shadow_capital_risk_binding_v1 import _regular_card_tick

    from tests.ops.test_instrument_card_stream_v1 import SOPH, HardenedBridgeSessionStateV2, bound
    from src.ops.instrument_card_stream_v1 import shadow_budget_source_v1

    state = HardenedBridgeSessionStateV2(
        instrument_id=SOPH.instrument_id, venue_instrument_id=SOPH.native_id
    )
    source = shadow_budget_source_v1(state, repo=REPO)
    for seq, i in enumerate((0, 1, 2, 3, 4, 34, 35), 1):
        price = D("0.03349") + seq * D("0.00001")
        m = _market(i, slot=SOPH, price=D(price), depth=10000)
        if i == 0:
            g17 = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
                evidence_store_root=tmp_path,
                bound_instrument=bound(m),
                mark_candles_payload=m.g17_payload,
                receive_or_capture_timestamp=m.g17_acquired_at,
            )
            state.typed_volatility_cmc_binding_host = (
                CanonicalVolatilityProductiveRuntimeCmcTypedBindingHostV1(producer=g17.producer)
            )
        outcome = _regular_card_tick(state, m, source(market=m, now=m.observed_unix), sequence=seq)
        assert outcome.ok and outcome.bridge_cycle
    results = outcome.bridge_cycle[FIELD]["body"]["results"]
    assert len(results) == 1 and results[0]["versus_flat"] == "AVOIDED_LOSS"
    assert results[0]["source"] == state.cycle_ledger[4][FIELD]["body"]["registered"]
    assert state.venue_flat and not state.fill_ledger


@pytest.mark.parametrize("side", ["BUY", "SELL"])
@pytest.mark.parametrize(
    "fault", ["exact", "even", "loss", "depth", "mark", "deadline", "contract", "quote", "floor"]
)
def test_accounting_uses_opposite_depth_once_and_preserves_unknown(side, fault):
    sign = 1 if side == "BUY" else -1
    case = dict(
        source="ref",
        cycle="original",
        side=side,
        start=100,
        deadline=180,
        contract="native",
        quote="USDT",
        qty="3",
        unit="2",
        fee="0.001",
        slip="0",
        mark="10",
        opening=str(60 + sign * 6),
        entry_fee=str(D(60 + sign * 6) / 1000),
        entry_slip="6",
        means=("12",),
    )
    price = 10 + sign * 4
    point = dict(
        mark=str(price),
        book_time=160,
        event=160,
        observed=161,
        deadline=180,
        contract="native",
        quote="USDT",
    )
    if fault == "deadline":
        point["observed"] = 180
    if fault == "mark":
        point["event"] = 159
    if fault in ("contract", "quote"):
        point[fault] = "foreign"
    if fault == "floor":
        case.update(slip="0.3", entry_slip="18")
    if fault in ("loss", "even"):
        price = 10 + sign * (3 if fault == "even" else 2)
        point["mark"] = str(price)
        if fault == "even":
            case.update(fee="0", entry_fee="0")
    count = D(1) if fault == "depth" else D(2)
    if fault == "even":
        count = D(3)
    book = PaperBookV1(
        ((D(price - 1), D(1)), (D(price - 2), count)), ((D(price + 1), D(1)), (D(price + 2), count))
    )
    if fault == "even":
        book = PaperBookV1(((D(price - 2), D(3)),), ((D(price + 2), D(3)),))
    result = _measure(case, 1, 160, point, book)
    missing = {
        "mark": "MARK_BEFORE_TARGET",
        "deadline": "FUNDING_OR_EXPIRY_UNRESOLVED",
        "contract": "CONTRACT_CHANGED",
        "quote": "CONTRACT_CHANGED",
        "depth": "EXIT_DEPTH_MISSING",
    }
    if fault in missing:
        assert result["status"] == missing[fault] and result["net_quote"] is None
        assert "versus_flat" not in result
        return
    assert result["status"] == "AT_TARGET"
    if fault == "even":
        assert D(result["net_quote"]) == 0 and result["versus_flat"] == "EVEN"
        return
    exit_quote = 6 * price - sign * 10
    assert D(result["exit_quote"]) == exit_quote
    assert D(result["exit_fee"]) == D(exit_quote) / 1000
    expected = sign * (exit_quote - D(case["opening"])) - (exit_quote + D(case["opening"])) / 1000
    assert D(result["book_net_after_fees"]) == expected
    if fault == "floor":
        assert D(result["exit_slippage"]) == 6 * price * D("0.3")
        expected -= 12 + 6 * price * D("0.3") - 10
    assert D(result["net_quote"]) == expected
    if fault == "loss":
        assert result["versus_flat"] == "AVOIDED_LOSS" and expected < 0


def test_missed_intervals_are_separate_from_exact_targets(tmp_path):
    root = tmp_path.resolve() / "flat"
    tick = _paper(root)
    for i in range(3):
        start, _ = tick(i)
    row, _ = tick(64)
    body = row[FIELD]["body"]
    a, b = body["results"]
    assert a["source"] == b["source"] == start[FIELD]["body"]["registered"]
    assert a["minutes"] == 1 and b["minutes"] == 2
    assert a["known_at"] == b["known_at"] == body["point"]["observed"]
    assert a["book_lag_s"] == b["book_lag_s"] + 60
    assert a["status"] == b["status"] == "AFTER_TARGET"
    assert a["book_net_after_fees"] == b["book_net_after_fees"]
    assert (
        body["open_windows"]
        == start[FIELD]["body"]["open_windows"]
        + len(row["entry_review"]["entry_economics"]["body"]["comparison"]["windows"])
        - 2
    )


def test_wrong_decision_and_foreign_session_cannot_open_an_observation(tmp_path):
    root = tmp_path.resolve() / "flat"
    tick = _paper(root)
    for i in range(3):
        start, _ = tick(i)
    seen = start[FIELD]["body"]["point"]
    tracker = _Tracker("PAPER", root.name)
    assert tracker.advance(dict(start, decision_outcome="observe"), seen, None) is None
    assert tracker.advance(dict(start, reason="OTHER_VETO"), seen, None) is None
    assert tracker.remaining == 0
    with pytest.raises(ValueError):
        _Tracker("PAPER", "foreign").restore([start])
    with pytest.raises(ValueError):
        tracker.advance(dict(start, fill={"id": "foreign"}), seen, None)
