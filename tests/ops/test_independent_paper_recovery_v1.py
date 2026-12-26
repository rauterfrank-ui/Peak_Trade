"""Standalone Paper only. Exercise each lane through its own real card and cursor."""

import json
from decimal import Decimal

import pytest

from scripts.ops import independent_paper_model_v1 as model
from scripts.ops import run_zkp_lane1_paper_v1 as paper
from scripts.ops.paper_evidence_v1 import host
from src.ops.ranked_slot_run_source_v1 import read_ranked_paper_slot_v1
from tests.ops.test_independent_paper_model_v1 import train
from tests.ops.test_paper_evidence_ranked_v1 import ranked_inputs

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def setup_lane(tmp_path, monkeypatch, lane, trend=1):
    root, revision, cfg, tape = ranked_inputs(tmp_path, monkeypatch, lane, 1, False, count=9)
    slot = read_ranked_paper_slot_v1(cfg)[1]
    bound = paper._read_cap24_binding(
        root.with_name(root.name + "-entry") / root.name / "cap24" / cfg["lane"],
        entry_repository_sha=revision,
    )
    session = paper.ZkpPaperEntryV1(
        root=root,
        repo=paper.REPO,
        revision=revision,
        initial_market=tape[0].market,
        duration=7200,
        slot=slot,
        ranked_config=cfg,
        entry_bound=bound,
    )
    cards = paper.InstrumentCardStreamV1(
        root=root,
        bound=bound,
        lane_id=slot.lane_id,
        source_mode="PAPER",
        session_id=root.name,
        budget_source=paper.paper_budget_source_v1(lambda: session),
        ranking_bound=bound,
    )
    owner = model.IndependentModel(session, root.name, tape[0].reviewed - 960)
    train(owner.windows, trend)
    return owner, cards, tape


def step(owner, cards, sample):
    m = host.decision_market(sample, cards.market)

    def clock():
        return sample.booked

    v = cards.update_v1(m, now=sample.reviewed)
    _, kwargs = paper._entry_arguments(None, owner.session, cards, v, True, clock)
    with cards.observe_v1():
        result = owner.step(sample.market, m, clock, kwargs, v)
    cards.complete_v1(result)
    assert model.reviews._offline.get() is None
    assert owner.session.measured_cap is None
    return result, m


@pytest.mark.parametrize("lane", [2, 5])
def test_abort_then_new_mark_and_exactly_one_fill(tmp_path, monkeypatch, lane):
    owner, cards, tape = setup_lane(tmp_path, monkeypatch, lane)
    root = owner.session.root
    original = model.affordable_limit
    failed = []

    def interrupt(*args):
        if not failed:
            failed.append(True)
            raise ValueError("FLAT_STUDY_CAPACITY")
        return original(*args)

    monkeypatch.setattr(model, "affordable_limit", interrupt)
    recovered = False
    for sample in tape:
        try:
            result, _ = step(owner, cards, sample)
        except ValueError as exc:
            assert str(exc) == "FLAT_STUDY_CAPACITY"
            cards.unavailable_v1(exc, now=sample.booked)
            (receipt,) = (root / "independent-recovery").glob("*.json")
            assert json.loads(receipt.read_bytes())["lane"] == f"LANE_{lane}"
            assert not owner.session.accounting.fill_order
            assert model.reviews._offline.get() is None
            recovered = True
            continue
        if result["status"] == "FIRST_FILL_BOOKED":
            break
    assert recovered and result["status"] == "FIRST_FILL_BOOKED"
    assert owner.session.accounting.fill_order == [result["fill"]["fill_id"]]
    assert result["orders_sent"] == result["permits_created"] == 0


@pytest.mark.parametrize("lane", [2, 5])
def test_funding_capture_and_review_are_distinct(tmp_path, monkeypatch, lane):
    from src.ops.bounded_peaktrade_system_composition_v1 import (
        slot2_paper_initial_funding_v1 as two,
        slot5_paper_opening_v1 as five,
    )

    owner, cards, tape = setup_lane(tmp_path, monkeypatch, lane)
    root = owner.session.root
    initial = tape[0]
    result, m = step(owner, cards, initial)
    assert result["observed_unix"] == initial.reviewed > initial.market.observed_unix
    proof, verify = (two, two.verify_initial) if lane == 2 else (five, five.verify_opening)
    profile = json.loads((root / "paper-profile.json").read_bytes())
    original = profile[proof.PROOF]
    result[proof.RESULT] = model.digest(original)
    final = model.initial_evidence(result, initial.market, m)
    assert final["review_observed_unix"] == initial.reviewed
    assert final["observed_unix"] == original["observed_unix"]
    path = root / "initial-result.json"
    path.write_text(json.dumps(final))
    verify(root, profile)
    path.write_text(json.dumps(result))
    with pytest.raises(ValueError, match="RESULT_CHANGED"):
        verify(root, profile)
    with pytest.raises(ValueError, match="MODEL_BINDING"):
        model.initial_evidence(dict(result, source_hashes={}), initial.market, m)


@pytest.mark.parametrize("lane", [2, 5])
def test_upper_bound_rejected_exact_smaller_quantity_rechecked(tmp_path, monkeypatch, lane):
    from tests.ops import test_zkp_lane1_paper_opening_v1 as markets

    observations = markets._observations

    def shifted(*args, **kwargs):
        if args[0] in (2, 3):
            kwargs["price"] = Decimal("0.03390" if args[0] == 2 else "0.03437")
        return observations(*args, book_offset=Decimal("0.00006"), **kwargs)

    monkeypatch.setattr(markets, "_observations", shifted)
    owner, cards, tape = setup_lane(tmp_path, monkeypatch, lane)
    reductions = []
    for sample in tape:
        result, _ = step(owner, cards, sample)
        review = result.get("entry_review", {})
        comparison = review.get("paper_comparison", {})
        if "prediction" in comparison:
            side = review["sides"]["BUY"]
            p = comparison["prediction"]
            if not side["capacity_admitted"]:
                assert side["capacity_reasons"] == ["CARD_ORDER_NOTIONAL_EXCEEDS_AVAILABLE_BUDGET"]
                assert Decimal(p["limit"]) < Decimal(side["capacity_contracts"])
                assert Decimal(p["card"]["body"]["quantity_contracts"]) <= Decimal(p["limit"])
                assert "COSTS_EXCEED_AVAILABLE_CAPITAL" not in p["card"]["body"]["reasons"]
                reductions.append(p)
        if result["status"] == "FIRST_FILL_BOOKED":
            break
    assert reductions
    assert len(owner.session.accounting.fill_order) == 1
    assert result["status"] == "FIRST_FILL_BOOKED"
    assert result["fill"]["quantity"] == reductions[-1]["card"]["body"]["quantity_contracts"]


@pytest.mark.parametrize("lane", [2, 5])
def test_no_admissible_quantity_retains_flat_decision(tmp_path, monkeypatch, lane):
    owner, cards, tape = setup_lane(tmp_path, monkeypatch, lane)
    monkeypatch.setattr(model, "affordable_limit", lambda *a: None)
    results = [step(owner, cards, s)[0] for s in tape[:5]]
    assert any(
        r.get("entry_review", {}).get("paper_comparison", {}).get("blocked")
        == ["NO_ADMISSIBLE_PAPER_QUANTITY"]
        for r in results
    )
    assert not owner.session.accounting.fill_order
    assert not (owner.session.root / "opening-plan.json").exists()
    assert not (owner.session.root / "independent-recovery").exists()


@pytest.mark.parametrize("lane", [2, 5])
@pytest.mark.parametrize("uncertainty", ["plan", "cursor"])
def test_failed_preview_cannot_overwrite_unknown_state(tmp_path, monkeypatch, lane, uncertainty):
    owner, cards, tape = setup_lane(tmp_path, monkeypatch, lane)
    root = owner.session.root
    state = owner.session.cursor_root / "current_productive_sidestate_confirmation_cursor_v1.json"

    def interrupt(*args):
        if uncertainty == "plan":
            (root / "opening-plan.json").write_text("{}")
        else:
            data = json.loads(state.read_bytes())
            data["entry_assessment_frame"]["cycle_id"] = "foreign-cycle"
            state.write_text(json.dumps(data))
        raise ValueError("FLAT_STUDY_CAPACITY")

    monkeypatch.setattr(model, "affordable_limit", interrupt)
    with pytest.raises(ValueError, match="MODEL_BINDING"):
        for sample in tape:
            step(owner, cards, sample)
    frame = json.loads(state.read_bytes())["entry_assessment_frame"]
    assert frame["status"] == "EVALUATION_NOT_COMMITTED"
    assert not owner.session.accounting.fill_order
    assert not (root / "independent-recovery").exists()
    assert model.reviews._offline.get() is None


def test_interleaved_accounts_do_not_inherit_model_fill_or_clock(tmp_path, monkeypatch):
    # Even identical session basename and symbol cannot substitute a foreign plan.
    from hashlib import sha256

    def snapshot(root):
        return {
            p.relative_to(root): sha256(p.read_bytes()).digest()
            for p in root.rglob("*")
            if p.is_file()
        }

    for name in ("two", "five"):
        (tmp_path / name).mkdir()
    two, c2, t2 = setup_lane(tmp_path / "two", monkeypatch, 2, trend=0)
    step(two, c2, t2[0])
    before = snapshot(two.session.root)
    with monkeypatch.context() as context:
        five, c5, t5 = setup_lane(tmp_path / "five", context, 5)
        assert two.session.root != five.session.root
        assert two.session.root.name == five.session.root.name
        assert two.session.slot.native_id == five.session.slot.native_id
        assert two.windows.key != five.windows.key and two.windows.ready != five.windows.ready
        assert two.session.accounting is not five.session.accounting
        saved = five.windows
        five.windows = two.windows
        with pytest.raises(ValueError, match="MODEL_BINDING"):
            five.validate(t5[0].market)
        five.windows = saved
        for sample in t5:
            result, _ = step(five, c5, sample)
            if result["status"] == "FIRST_FILL_BOOKED":
                break
        assert len(five.session.accounting.fill_order) == 1
        assert not two.session.accounting.fill_order
        assert before == snapshot(two.session.root)
        after = snapshot(five.session.root)
    step(two, c2, t2[1])
    assert not two.session.accounting.fill_order
    assert after == snapshot(five.session.root)


@pytest.mark.parametrize("lane", [2, 5])
def test_separate_cli_review_delay_and_completion(tmp_path, monkeypatch, lane):
    from scripts.ops import slot2_paper_v1, slot5_paper_v1
    from scripts.ops.scheduled_test_slots_v1 import host as receiver

    root, revision, cfg, _ = ranked_inputs(tmp_path, monkeypatch, lane, 1, False, count=0)
    cli = slot2_paper_v1 if lane == 2 else slot5_paper_v1
    now = paper.time
    monkeypatch.setattr(paper, "time", lambda: now() + 0.65)
    monkeypatch.setenv("PT_INDEPENDENT_PAPER_MODEL_SESSION", root.name)

    def stop_after_input(seconds):
        if len(list((root / "public").glob("*/result.json"))) >= 3:
            (root / "STOP").touch()

    monkeypatch.setattr(paper, "sleep", stop_after_input)
    assert cli.main(["start", "--run-root", str(root), "--duration-seconds", "7200"]) == 0
    initial = json.loads((root / "initial-result.json").read_bytes())
    assert initial["review_observed_unix"] - initial["observed_unix"] == pytest.approx(
        0.65, abs=1e-6
    )
    assert (
        receiver.read_completion(lane, root, cfg, revision, model.digest(cfg), 0)
        == "WINDOW_ENDED_BEFORE_FIRST_FILL"
    )
    assert paper.read_paper_measurement_v1(root, revision)["origin"]
