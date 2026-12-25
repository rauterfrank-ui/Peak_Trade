from dataclasses import replace
from decimal import Decimal as D
import json

import pytest

from src.experiments import flat_entry_study_v1 as study
from src.ops import slot_entry_review_v1 as owner
from tests.ops import test_slot_entry_review_v1 as fixtures


def model(review, side="BUY"):
    now = review["observed_unix"]
    plan = study.register(
        review["instrument_id"], review["venue_native_id"], side, 1, now - 2000, now - 100, 3
    )
    rows = [
        dict(
            start=t,
            end=t + 60,
            known=t + 62,
            session="train",
            plan=study.digest(plan),
            source=str(i),
            first=100,
            last=last,
        )
        for i, (t, last) in enumerate([(now - 900, 103), (now - 800, 102), (now - 700, 90)])
    ]
    return study.fit(plan, rows[:2]), study.fit(plan, rows)


def test_card_to_two_replays(tmp_path, monkeypatch):
    # Force the fixture clock to agree with the canonical decision cutoff.
    market = fixtures._market
    slot = fixtures.UP_PAPER_SLOT
    root = tmp_path.resolve() / "flat"
    session = fixtures.ZkpPaperEntryV1(
        root=root,
        repo=fixtures.REPO,
        revision="f" * 40,
        duration=60,
        initial_market=market(slot=slot),
        slot=slot,
    )
    cards = fixtures.InstrumentCardStreamV1(
        root=root,
        bound=session.bound,
        lane_id=slot.lane_id,
        source_mode="PAPER",
        session_id=root.name,
        budget_source=fixtures.paper_budget_source_v1(lambda: session),
    )
    for step in range(6):
        m = market(step, slot=slot)
        now = m.observed_unix
        version = cards.update_v1(m, now=now)["version"]
        with cards.observe_v1(), owner.collect_offline_candidates_v1() as captured:
            result = session.step_v1(m, clock=lambda: now, paper_card=(cards, version))
        cards.complete_v1(result)
        if result.get("reason"):
            break
    assert result["decision_outcome"] == "blocked"
    inp, card, review = captured[-1]
    a, b = model(review)
    versions = []
    for v in (a, b):
        path = tmp_path / (v["version"] + ".json")
        v = study.save(path, v)
        prediction = study.forecast(
            v, "flat", card, review, limit=D(12), now=now, valid_until=now + 1
        )
        binding = dict(quantity=D(12), session="flat", at=now)
        args = inp, prediction, v, card, review
        with pytest.raises(ValueError, match="QUANTITY"):
            study.bind(*args, **dict(binding, quantity=D(1)))
        bound = study.bind(*args, **binding)
        assert bound.original.trading_gate == inp.trading_gate
        for gate in (inp.trading_gate.EXIT_ONLY, inp.trading_gate.BLOCKED):
            restricted = study.replay(replace(inp, trading_gate=gate), *args[1:], **binding)
            assert restricted.evidence.decision_outcome not in ("enter_long", "enter_short")
        with pytest.raises(ValueError, match="CLOCK"):
            study.bind(*args, **dict(binding, at=now + 1))
        with pytest.raises(ValueError, match="CHANGED"):
            study.bind(inp, dict(prediction, gross=1), *args[2:], **binding)
        record = study.simulate(session, *args, at=now)
        if prediction["choice"] == "ENTER":
            assert D(record["fill"]["quantity"]) == 12 and record["cursor"]["position"]
        else:
            assert record["fill"] is None
        final = study.replay(*args, **binding)
        survival = final.intermediate.bull_survival
        assert survival is not None
        assert survival.expected_gross_edge == pytest.approx(prediction["gross"])
        versions.append((prediction["choice"], survival.status.value))
        assert not final.evidence.execution_eligible
        from trading.master_v2.integrated_offline_trading_logic_replay_v1 import (
            _survival_input_for_assessment,
        )
        from src.experiments.flat_entry_replay_v1 import resolve as resolve_offline_flat_inputs_v1

        for group, key in [
            ("costs", "expected_gross_edge"),
            ("costs", "exit_fee"),
            ("metrics", "volatility_survival_ratio"),
            ("metrics", "sequence_survival_ratio"),
            ("metrics", "drawdown_survival_ratio"),
            ("metrics", "liquidation_buffer_ratio"),
            ("metrics", "data_completeness_complete"),
        ]:
            data = json.loads(bound.offline_flat_evidence)
            del data[group][key]
            with pytest.raises(ValueError, match="EVIDENCE_CHANGED"):
                resolve_offline_flat_inputs_v1(
                    replace(bound, offline_flat_evidence=json.dumps(data)),
                    _survival_input_for_assessment(inp, final.intermediate.bull_assessment),
                )
    assert versions == [("ENTER", "pass"), ("WAIT", "fail")]
    assert session.accounting.position is None
    comparison = study.compare_flat(
        a, b, session, captured[-1], limit=D(12), at=now, valid_until=now + 1
    )
    assert comparison["changed"]
    assert comparison["before"]["consumption"]["decision"] == "enter_long"
    assert comparison["after"]["consumption"]["decision"] == "no_action"
    small = study.compare_flat(a, b, session, captured[-1], limit=D(2), at=now, valid_until=now + 1)
    assert small["before"]["consumption"]["blocked"] == ["QUANTITY_RECHECK_REQUIRED"]
    with pytest.raises(ValueError, match="PREDECESSOR"):
        study.compare_flat(b, a, session, captured[-1], limit=D(12), at=now, valid_until=now + 1)
    with pytest.raises(ValueError, match="HOLDOUT"):
        study.forecast(a, "train", card, review, limit=D(12), now=now, valid_until=now + 1)
    with pytest.raises(ValueError, match="COLD_START"):
        study.fit(a["plan"], a["rows"][:1])
    with pytest.raises(ValueError, match="PARTITION"):
        study.fit(a["plan"], a["rows"] * 2)
    prediction = comparison["before"]["prediction"]
    with pytest.raises(ValueError, match="UNMEASURED"):
        study.settle(prediction, study.digest(prediction), card, review)
    path, anchor = study.freeze_pair(tmp_path, comparison)
    assert study.freeze_pair(tmp_path, comparison) == (path, anchor)
    later = market(step + 31, slot=slot, price=m.mark)
    cards.update_v1(later, now=later.observed_unix)
    updated = cards.entry_card_v1()
    check = fixtures.review_entry_cards_v1({slot.lane_id: updated}, now=later.observed_unix)[
        slot.lane_id
    ]
    scored = study.settle(prediction, study.digest(prediction), updated, check)
    measured = scored["measurement"]
    assert D(measured["net_quote"]) == -D(measured["cost_quote"])
    assert not scored["training_target"]
    scores = study.settle_pair(path, anchor, updated, check)["scores"]
    assert scores["before"]["simulated_entry"] and not scores["after"]["simulated_entry"]
    assert not scores["before"]["flat_entry_eligible"]
    assert D(scores["before"]["decision_net_quote"]) < 0
    assert D(scores["after"]["decision_net_quote"]) == 0


def test_turn_readback(tmp_path):
    from tests.ops import test_double_play_online_learning_v1 as fx
    from src.experiments.double_play_comparison_lock_v1 import sealed

    spec = fx.signed.study.prior.paper.CONTRACT.to_dict()
    contract = dict(spec=fx.digest(spec), instrument="TEST", currency="USD", taker=".001")
    versions = []
    episode = dict(packets=[], sources=[], targets=[], group=fx.digest("train80"))
    for t, v in [(110, 2), (200, -8)]:
        p, s, y = fx.history.sample(t, v)
        p.update(
            instrument="TEST", session="scheduled-80-s2", old="1", target="-1", unit="1", mark="100"
        )
        s.update(old="1", target="-1", mark="100")
        y["side"] = "SHORT"
        for key, item in zip(("packets", "sources", "targets"), (p, s, y)):
            episode[key].append(item)
        models = fx.training.prepare([episode], contract, spec, 295 * fx.NS)
        plan, panel, rows, _ = fx.panel()
        for row in rows:
            row["models"] = models["sha256"]
        decision = fx.selection.select(plan, panel, rows, models, True)
        prior = fx.selection.proposal(fx.digest("study"), fx.digest("head"), 500 * fx.NS, decision)
        program = dict(learning=dict(models=models, predecessor=prior))
        path = tmp_path / str(t)
        study.publish_v1(path, program)
        versions.append((study.read_v1(path), fx.digest(program)))
    event = dict(
        kind="EXIT",
        decision="EXIT",
        known=510,
        mark_time=510,
        book_time=510,
        mark="110",
        target="-1",
        book=dict(bids=[["109", "1"]], asks=[["111", "1"]]),
        at=511,
        expires=512,
    )
    ctx = dict(regime="early", captures=dict(EXIT=sealed(dict(captured_ns=510 * 10**9))))
    result = study.compare_turn(versions, ctx, event)
    assert (
        result["changed"]
        and result["before"]["choice"] == "TURN"
        and result["after"]["choice"] == "CLOSE"
    )
    with pytest.raises(ValueError, match="CLOCK"):
        study.compare_turn(versions, ctx, dict(event, at=510))
    with pytest.raises(ValueError, match="PREDECESSOR"):
        study.compare_turn(versions[::-1], ctx, event)


def test_paper_diagnostic_preserves_late_row(tmp_path):
    from scripts.ops import offline_rejection_diagnosis_v1 as diagnostic
    from tests.ops.test_slot_entry_followup_v1 import _paper, FIELD

    root = tmp_path.resolve() / "manual"
    tick = _paper(root)
    rows = [tick(i)[0] for i in (0, 1, 2, 3)]
    point = rows[-1][FIELD]["body"]["point"]
    assignment = rows[-1]["entry_review"]["binding"]
    start = point["observed"] - 7200 - 0.1
    profile = json.loads((root / "paper-profile.json").read_bytes())
    window = dict(started_at=start, duration_seconds=7200)
    close = dict(status="WINDOW_ENDED_BEFORE_FIRST_FILL", orders_sent=0, permits_created=0)
    for name, value in zip(
        ("paper-profile", "window", "card-assignment", "closeout"),
        (profile, window, assignment, close),
    ):
        path = root / (name + ".json")
        if path.exists():
            assert json.loads(path.read_bytes()) == value
        else:
            path.write_text(json.dumps(value))
    params = dict(
        revision="f" * 40,
        slot=5,
        session=root.name,
        instrument=assignment["instrument_id"],
        native=assignment["venue_native_id"],
        selection=assignment["selection_integrity_digest"],
        manifest=study.digest([profile, window, assignment, close]),
        frozen=start + 7300,
    )
    result = diagnostic.diagnose(root, **params)["body"]
    assert result["outside"][0]["row"] == 4 and result["study"] is None
    for key in ("manifest", "expected_ledger", "selection"):
        with pytest.raises(ValueError):
            diagnostic.diagnose(root, **dict(params, **{key: "0" * 64}))
    for damaged in (rows[::-1], rows + rows[-1:]):
        with pytest.raises(ValueError):
            diagnostic._scan(damaged, result["scope"], start, start + 7200)
