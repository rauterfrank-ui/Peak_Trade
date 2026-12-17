"""I04. Counterfactuals confined to the frozen scenario producer in isolated slot tests."""

from dataclasses import replace
from decimal import Decimal as D
import json

import pytest

from src.ops.slot_entry_followup_v1 import FIELD, SCENARIO, _Tracker
from src.experiments.slot_rejection_feedback_v1 import _collect
from tests.ops.test_slot_entry_review_v1 import (
    InstrumentCardStreamV1,
    REPO,
    XperpPaperSlotV1,
    ZkpPaperEntryV1,
    _market,
    paper_budget_source_v1,
)
from tests.ops import test_ranked_shadow_first_purchase_v1 as ranked
from trading.master_v2 import integrated_offline_trading_logic_replay_v1 as replay


def paper(root, lane, short):
    slot = XperpPaperSlotV1(f"LANE_{lane}", "UP" if lane == 2 else "SOL", "310919")

    def start():
        host = ZkpPaperEntryV1(
            root=root,
            repo=REPO,
            revision="f" * 40,
            duration=7200,
            initial_market=_market(slot=slot),
            slot=slot,
            resume_flat=root.exists(),
        )
        cards = InstrumentCardStreamV1(
            root=root,
            bound=host.bound,
            lane_id=slot.lane_id,
            source_mode="PAPER",
            session_id=root.name,
            budget_source=paper_budget_source_v1(lambda: host),
        )
        return host, cards

    host, cards = start()
    results = []
    for i in [0, 1, 2, 3, 33]:
        if i == 33:
            host, cards = start()
        m = _market(i, slot=slot, direction=-1 if short else 1)
        now = m.observed_unix + 0.01
        version = cards.update_v1(m, now=now)["version"]
        with cards.observe_v1():
            result = host.step_v1(m, clock=lambda: now, paper_card=(cards, version))
        cards.complete_v1(result)
        path = root / "decisions" / f"{int(m.market_event_unix * 1000)}.json"
        assert json.loads(path.read_bytes()) == result
        assert host.accounting.position is None and not (root / "opening-plan.json").exists()
        results.append(result)
    return results


def shadow(root, lane, short, monkeypatch):
    root.mkdir()
    scope = next(s for s in ranked.RANKED_SWAP_SCOPES if s.lane_id == f"LANE_{lane}")
    row = dict(
        ranked._perp(scope.native_id, base=scope.base, ct_val="2"),
        maxMktSz="1000",
        lotSz="0.1",
        minSz="0.2",
    )
    cfg, assignment = ranked.ranked_config(root, monkeypatch, row, scope)
    begin = ranked.OBSERVED_UNIX
    observe, cycles, state, t, move = ranked.prepare_ranked_entry(
        root, cfg, assignment, row, short=short, start=begin, price=D(2)
    )
    read = t.get_json

    def quote(path, query):
        response = read(path, query)
        if path.endswith("/funding-rate"):
            response.payload["data"][0]["fundingTime"] = str(int((begin + 3600) * 1000))
            response.body = json.dumps(response.payload).encode()
        return response

    t.get_json = quote
    for j, offset in enumerate([0, 0.2, 0.4, 0.6, 0.8, 1, 59, 61]):
        t.now = begin + offset
        t.mark = D(2) + (-1 if short else 1) * j * move
        if j == 7:
            state._slot_followup = None
        assert observe(j).bridge_cycle
    assert state.venue_flat and not state.fill_ledger
    _Tracker("RANKED_SHADOW", state.session_id).restore(json.loads(json.dumps(cycles)))
    return cycles


# Change precisely one input in the legacy producer. These values are test
# interventions, never thresholds or estimates for current market data.
CASES = {
    "entry_fee": (0.0005, 0.03),
    "expected_entry_slippage": (0.0002, 0.03),
    "exit_fee": (0.0005, 0.03),
    "expected_exit_slippage": (0.0002, 0.03),
    "expected_funding_cost": (0.0001, 0.03),
    "expected_gross_edge": (0.02, 0),
    "funding_cost_required": (True, False),
    "data_completeness_complete": (True, False),
    "volatility_survival_ratio": (0.8, 0.49),
    "sequence_survival_ratio": (0.8, 0.49),
    "drawdown_survival_ratio": (0.8, 0.49),
    "liquidation_buffer_ratio": (0.2, 0.09),
    "input_complete": (True, False),
    "min_net_edge": (0.001, 0.02),
    "min_volatility_survival_ratio": (0.5, 0.81),
    "min_sequence_survival_ratio": (0.5, 0.81),
    "min_drawdown_survival_ratio": (0.5, 0.81),
    "min_liquidation_buffer_ratio": (0.1, 0.21),
}


def run_case(tmp_path, lane, short, monkeypatch, field):
    root = tmp_path.resolve() / str(field) / "same"
    root.parent.mkdir()
    original = replay._survival_input_for_assessment
    epochs = []

    def changed(inp, assessment):
        s = original(inp, assessment)
        epochs.append(s.trading_epoch)
        if field is None or field.startswith("min_"):
            return s
        before, after = CASES[field]
        if field == "input_complete":
            assert s.input_complete is before
            return replace(s, input_complete=after)
        key = "cost_inputs" if hasattr(s.cost_inputs, field) else "metric_inputs"
        block = getattr(s, key)
        assert getattr(block, field) == before
        return replace(s, **{key: replace(block, **{field: after})})

    with monkeypatch.context() as mp:
        mp.setattr(replay, "_survival_input_for_assessment", changed)
        if field and field.startswith("min_"):
            evaluate = replay.evaluate_survival_assessment_v1

            def change_policy(inp, policy):
                before, after = CASES[field]
                assert getattr(policy, field) == before
                return evaluate(inp, replace(policy, **{field: after}))

            mp.setattr(replay, "evaluate_survival_assessment_v1", change_policy)
        rows = paper(root, lane, short) if lane in (2, 5) else shadow(root, lane, short, mp)
    assert epochs
    return rows


def candidate(row):
    return (row.get("entry_review") or row["instrument_card_entry_review"])["entry_economics"]


@pytest.mark.parametrize("lane", [1, 2, 4, 5])
@pytest.mark.parametrize("short", [False, True])
def test_isolated_legacy_changes(tmp_path, monkeypatch, lane, short):
    original = run_case(tmp_path, lane, short, monkeypatch, None)
    expected = observations(original)
    first = next(i for i, row in enumerate(original) if FIELD in row)
    assert first >= 2 and len(original) - first >= 3
    assert all(r["decision_outcome"] == "blocked" for r in original[first:])
    assert original[-1][FIELD]["body"]["results"]
    for field in CASES:
        rows = run_case(tmp_path, lane, short, monkeypatch, field)
        assert [candidate(r) for r in rows] == [candidate(r) for r in original], field
        assert observations(rows) == expected, field
        assert all(FIELD not in r and SCENARIO not in r for r in rows[:first])
        for r in rows[first:]:
            b = candidate(r)["body"]
            assert b["action"] == "KEEP_FLAT" and not b["productive_entry_admitted"]
            assert b["observed_side"] == ("SELL" if short else "BUY")
            assert not r.get("fill")
            if field == "funding_cost_required":
                assert r["decision_outcome"] == "blocked" and SCENARIO not in r
            else:
                assert r["decision_outcome"] == "no_action", field
                assert r[SCENARIO]["status"] == ("blocked" if field == "input_complete" else "fail")


def observations(rows):
    # Compare every registration and measurement through the learning reader.
    # Native attribution (and therefore the chain hash) may legitimately differ.
    packets = [r[FIELD]["body"] for r in rows if FIELD in r]
    scope = packets[0]["scope"]
    report = _collect(
        rows,
        scope["mode"],
        scope["session"],
        scope["lane"],
        scope["instrument"],
        scope["native"],
        started=0,
        end=packets[-1]["point"]["observed"],
    )
    assert report["counts"]["used_windows"] > 0
    return (
        [(r["cycle"], r["registered"], r["results"], r["open_windows"]) for r in packets],
        report["groups"],
        report["counts"],
    )


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_current_costs_and_margin_are_individually_effective(side):
    from src.experiments.slot_entry_economics_v1 import _entry_terms, _measure_entry
    from tests.ops.test_slot_entry_economics_v1 import _card

    card = _card()
    qty = D(2)
    now = card.market.observed_unix
    review, terms = _entry_terms(card, now, side, qty)

    def measure(**delta):
        result = _measure_entry(card, now, side, qty, 1, review, dict(terms, **delta))["body"]
        assert result["authority"] == "NONE" and result["productive_entry_admitted"] is False
        return result

    initial = measure()

    def buffer(report):
        return report["metric_inputs"]["liquidation_buffer_ratio"]

    notional = D(initial["notional_quote"])
    for changed in [measure(fee=2 * terms["fee"]), measure(slip=D("0.01"))]:
        amounts = changed["costs_quote"]
        delta = D(changed["total_cost_quote"]) - D(initial["total_cost_quote"])
        assert delta > 0 and delta == D(initial["net_quote"]) - D(changed["net_quote"])
        assert changed["gross_quote"] == initial["gross_quote"]
        assert buffer(changed) == pytest.approx(buffer(initial) - float(delta / notional))
        for leg in ("entry", "exit"):
            assert D(amounts[leg + "_fee"]) == D(
                changed["entry_turnover_quote" if leg == "entry" else "exit_proxy_quote"]
            ) * D(changed["inputs"]["fee"])
            if changed["inputs"]["slip"] != initial["inputs"]["slip"]:
                assert D(amounts["expected_" + leg + "_slippage"]) == notional * D("0.01")
    higher = measure(maintenance=2 * terms["maintenance"])
    assert D(higher["net_quote"]) == D(initial["net_quote"])
    assert buffer(higher) == pytest.approx(
        buffer(initial)
        - float(D(initial["stress_mark"]) * qty * terms["unit"] * terms["maintenance"] / notional)
    )
    missing = measure(maintenance=None)
    assert buffer(missing) is None and "MAINTENANCE_TIER_UNPROVEN" in missing["reasons"]
    assert D(measure(deadline=now + 61)["costs_quote"]["expected_funding_cost"]) == 0
    with pytest.raises(ValueError, match="HORIZON_CROSSES_FUNDING_OR_EXPIRY"):
        measure(deadline=now + 60)


@pytest.mark.parametrize("lane", [1, 2])
def test_scenario_evidence_cannot_be_substituted_or_lost(tmp_path, monkeypatch, lane):
    from scripts.ops.scheduled_rejection_feedback_v1 import _require_tracked

    rows = run_case(tmp_path, lane, True, monkeypatch, "expected_gross_edge")
    first, other = [r for r in rows if SCENARIO in r][:2]
    scope = first[FIELD]["body"]["scope"]

    def restore(row):
        _Tracker(scope["mode"], scope["session"]).restore([row])

    restore(first)
    missing = first.copy()
    del missing[FIELD]
    with pytest.raises(ValueError, match="REJECTION_MISSING"):
        _require_tracked(missing, [])
    for wrong in [
        missing,
        {k: v for k, v in first.items() if k != SCENARIO},
        dict(first, decision_outcome="observe"),
        dict(first, fill={"id": "other"}),
        {**first, SCENARIO: other[SCENARIO]},
        {**first, SCENARIO: dict(first[SCENARIO], side="BUY")},
        {**first, SCENARIO: dict(first[SCENARIO], confirmed_assessment="different")},
        {**first, SCENARIO: dict(first[SCENARIO], reasons=["explicit_hard_fail"])},
    ]:
        with pytest.raises(ValueError, match="SLOT_FOLLOWUP_BINDING_INVALID"):
            restore(wrong)


@pytest.mark.parametrize("lane", [1, 2, 4, 5])
def test_host_inputs_are_not_forecasts(tmp_path, monkeypatch, lane):
    from src.ops.full_core_live_path_composition_root_v1 import (
        current_productive_master_v2_runtime_cycle_v1 as paper_host,
    )
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2 import (
        hardening_cycle_bridge_v2 as shadow_host,
    )

    host = paper_host if lane in (2, 5) else shadow_host
    build = host.build_integrated_offline_replay_input_v1
    evaluate = host.evaluate_host_exit_policy_producers_v1
    for field in ("control", "confidence", "cooldown", "integrity", "kill"):
        seen = []

        def changed(**kw):
            reg = kw["strategy_registry"]
            (entry,) = reg.entries
            assert entry.confidence_score == 0.75 and kw["cooldown_pass"] is True
            if field == "confidence":
                kw["strategy_registry"] = replace(
                    reg, entries=(replace(entry, confidence_score=0.01),)
                )
            if field == "cooldown":
                kw["cooldown_pass"] = False
            return build(**kw)

        def safety(*args, **kw):
            assert (
                kw.get("data_integrity_trusted", True) is True and kw["killstate_active"] is False
            )
            if field == "integrity":
                kw["data_integrity_trusted"] = False
            if field == "kill":
                kw["killstate_active"] = True
            info = evaluate(*args, **kw)
            seen.append(info[-1].value)
            return info

        with monkeypatch.context() as mp:
            mp.setattr(host, "build_integrated_offline_replay_input_v1", changed)
            mp.setattr(host, "evaluate_host_exit_policy_producers_v1", safety)
            root = tmp_path.resolve() / field / "same"
            root.parent.mkdir()
            rows = paper(root, lane, True) if lane in (2, 5) else shadow(root, lane, True, mp)
        if field == "kill":
            assert set(seen) == {"blocked"}
            assert all(r["decision_outcome"] == "exit" and FIELD not in r for r in rows)
            continue
        assert set(seen) == {"entry_allowed"}
        if field == "control":
            baseline = rows
        else:
            assert [candidate(r) for r in rows] == [candidate(r) for r in baseline]
            assert observations(rows) == observations(baseline)
        if lane in (1, 4):
            assert ("cooldown_fail" in rows[-1]["reason_codes"]) == (field == "cooldown")


def test_shadow_successor_card_and_legacy_control(tmp_path, monkeypatch):
    # This is an assignment-boundary fixture, not evidence of a real rotation.
    scope = next(s for s in ranked.RANKED_SWAP_SCOPES if s.base == "CSOPSKHYNIX2L")
    row = dict(
        ranked._perp(scope.native_id, base=scope.base, ct_val="1"), tickSz="0.001", maxMktSz="1000"
    )
    original = replay._survival_input_for_assessment

    def changed(inp, assessment):
        s = original(inp, assessment)
        return replace(s, cost_inputs=replace(s.cost_inputs, expected_gross_edge=0))

    for successor in (False, True):
        for perturb in (False, True):
            root = tmp_path.resolve() / str(successor) / str(perturb)
            root.mkdir(parents=True)
            with monkeypatch.context() as mp:
                config, assignment = ranked.ranked_config(root, mp, row, scope)
                if successor:
                    assignment = replace(assignment, predecessor={"transition_id": "prior"})
                    mp.setattr(
                        ranked.selection, "read_ranked_run_slot_v1", lambda config: assignment
                    )
                if perturb:
                    mp.setattr(replay, "_survival_input_for_assessment", changed)
                rows, state, _ = ranked.exercise_ranked_entry(
                    root,
                    config,
                    assignment,
                    row,
                    short=False,
                    start=ranked.OBSERVED_UNIX,
                    price=D("1.838"),
                    move=D("0.01"),
                    initial_equity=D("10.40"),
                )
            if not successor:
                assert bool(state.fill_ledger) is not perturb
                assert all("instrument_card_entry_review" not in r and FIELD not in r for r in rows)
                continue
            assert state.venue_flat and not state.fill_ledger
            cases = [candidate(r) for r in rows if FIELD in r]
            assert cases and (SCENARIO in rows[-1]) is perturb
            if perturb:
                assert cases == baseline
            else:
                baseline = cases


def test_card_reentry_is_compared_only_after_confirmed_reduction(tmp_path, monkeypatch):
    from tests.ops._historical_slot_survival_v1 import historical_slot_scenario

    original = replay._survival_input_for_assessment

    def changed(inp, assessment):
        s = original(inp, assessment)
        # Intervene on the next flat attempt only. The existing position and
        # its reduction must have identical inputs in both branches.
        if inp.venue_flat:
            return replace(s, cost_inputs=replace(s.cost_inputs, expected_gross_edge=0))
        return s

    scope = next(s for s in ranked.RANKED_SWAP_SCOPES if s.base == "CSOPSKHYNIX2L")
    row = dict(
        ranked._perp(scope.native_id, base=scope.base, ct_val="1"), tickSz="0.001", maxMktSz="1000"
    )
    start = ranked.OBSERVED_UNIX
    for perturb in (False, True):
        root = tmp_path.resolve() / str(perturb)
        root.mkdir()
        with monkeypatch.context() as mp:
            config, assignment = ranked.ranked_config(root, mp, row, scope)
            assignment = replace(assignment, predecessor={"transition_id": "prior"})
            mp.setattr(ranked.selection, "read_ranked_run_slot_v1", lambda config: assignment)
            observe, rows, state, quotes, move = ranked.prepare_ranked_entry(
                root,
                config,
                assignment,
                row,
                short=False,
                start=start,
                price=D("1.838"),
                move=D("0.01"),
                initial_equity=D("10.40"),
            )
            # Seed a position solely in the existing historical test fixture.
            with historical_slot_scenario():
                for j in range(4):
                    quotes.now = start + 0.2 * j
                    quotes.mark = D("1.838") + move * j
                    observe(j)
            assert len(state.fill_ledger) == 1 and rows[-1]["fill"]["side"] == "BUY"
            opened = quotes.mark
            if perturb:
                mp.setattr(replay, "_survival_input_for_assessment", changed)
            for k in range(1, 12):
                quotes.now = start + 0.6 + 0.2 * k
                quotes.mark = opened - D(k) / 100
                quotes.depth = [(1, "2"), (3, "30")]
                observe(3 + k)
            assert len(state.fill_ledger) == 2 and state.venue_flat
            assert rows[6]["decision_outcome"] == "reduce" and rows[6]["fill"]["side"] == "SELL"
            assert all(FIELD not in r for r in rows[:8])
            attempts = [r for r in rows[8:] if FIELD in r]
            assert len(attempts) == 7
            assert all((SCENARIO in r) is perturb for r in attempts)
            cases = [candidate(r) for r in attempts]
            assert all(c["body"]["observed_side"] == "SELL" for c in cases)
            if perturb:
                assert cases == baseline
            else:
                baseline = cases
