from dataclasses import replace
from decimal import Decimal as D
import pytest

from scripts.ops import offline_flat_originals_v1 as originals, offline_flat_paper_v1 as paper
from tests.ops import test_zkp_lane1_paper_opening_v1 as fixture


def sample(step, direction=1, **kwargs):
    market = fixture._market(step, slot=fixture.UP_PAPER_SLOT, direction=direction, **kwargs)
    return originals.Sample(market, market.observed_unix + 0.05, market.observed_unix + 0.06)


def setup(root, direction=1, limit="100", lag=3):
    training = {}
    for i, rate in enumerate(["0.03", "0.02", "-0.1"]):
        start = i * 36
        first = sample(start, price=D(".2"))
        last = sample(start + 31, price=D(".2") * (1 + direction * D(rate)))
        training[f"train{i}"] = [first, last]
    plan = originals.register(
        first.market,
        revision="f" * 40,
        side="BUY" if direction == 1 else "SELL",
        minutes=1,
        registered=fixture.C1,
        holdout=fixture.C1 + 280,
        max_lag=lag,
        limit=D(limit),
        development=list(training),
        comparison=["a", "b"],
        replication=["c", "d"],
        minimum_delta=D("0"),
        max_drawdown=D(1),
        uncertainty=D(2),
    )
    key = originals.retain(root / "plan.json", plan)
    anchors = {k: originals.tape_key(k, v) for k, v in training.items()}
    return key, training, anchors


def holdout(offset=112, direction=1):
    return [
        sample(
            offset + i, direction=direction, price=D(".2032") + direction * D(".0018") * min(2, i)
        )
        for i in [0, 1, 2, 3, 33]
    ]


def run(root, key, dev, name, tape):
    return paper.replay(root, key, dev, name, tape, trusted=originals.tape_key(name, tape))


@pytest.mark.parametrize("direction", [1, -1])
def test_loop(tmp_path, direction):
    key, training, anchors = setup(tmp_path, direction)
    dev = originals.develop(tmp_path, key, training, anchors=anchors)
    tape = holdout(direction=direction)
    result = run(tmp_path, key, dev, "a", tape)
    arms = originals.checked(tmp_path / "a" / "result.json", result)["arms"]
    assert D(arms["before"]["net"]) < 0, arms
    assert (
        arms["before"]["opportunities"][0]["opportunity"]["net_quote"]
        == arms["after"]["opportunities"][0]["opportunity"]["net_quote"]
    )
    assert arms["after"]["portfolio"]["fill_count"] == 0
    assert D(arms["after"]["net"]) == D(arms["wait"]["net"]) == 0
    assert run(tmp_path, key, dev, "a", tape) == result


def test_calendar_and_readback(tmp_path):
    key, training, anchors = setup(tmp_path)
    sessions = dict(training, **{name: holdout(112 + i * 40) for i, name in enumerate("abcd")})
    anchors = {k: originals.tape_key(k, v) for k, v in sessions.items()}
    stamp = paper.compare(tmp_path, key, sessions, anchors=anchors)
    verdict = originals.checked(tmp_path / "comparison.json", stamp)
    dev, results = verdict["development"], verdict["results"]
    assert not verdict["proposal_only"]
    for phase in verdict["phases"].values():
        assert phase["reasons"] == ["wait:MARGIN"]
        assert D(phase["stats"]["before"]["mean"]) > 0
    with pytest.raises(ValueError, match="INVENTORY"):
        paper.evaluate(tmp_path, key, dev, dict(results, x="extra"))
    (tmp_path / "a" / "1.account").write_text("{}")
    with pytest.raises(ValueError):
        paper.evaluate(tmp_path, key, dev, results)


def test_quarantine(tmp_path):
    key, training, anchors = setup(tmp_path)
    dev = originals.develop(tmp_path, key, training, anchors=anchors)
    assert originals.develop(tmp_path, key, training, anchors=anchors) == dev
    with pytest.raises(ValueError, match="ORIGINAL"):
        originals.develop(tmp_path, key, training, anchors=dict(anchors, train0="0" * 64))
    with pytest.raises(ValueError, match="INVENTORY"):
        originals.develop(tmp_path, key, {}, anchors=anchors)
    with pytest.raises(ValueError, match="HOLDOUT"):
        run(tmp_path, key, dev, "train0", holdout())
    with pytest.raises(ValueError, match="HOLDOUT"):
        run(tmp_path, key, dev, "a", training["train0"])
    m = training["train0"][0]
    with pytest.raises(ValueError, match="TIME"):
        replace(m, booked=m.reviewed - 0.01).verify(originals.checked(tmp_path / "plan.json", key))
    with pytest.raises(ValueError, match="TRANSFORMED"):
        replace(m, market=replace(m.market, mark=D(999))).verify(
            originals.checked(tmp_path / "plan.json", key)
        )


def test_unmeasured(tmp_path):
    key, training, anchors = setup(tmp_path, lag=0)
    with pytest.raises(ValueError, match="COLD_START"):
        originals.develop(tmp_path, key, training, anchors=anchors)
    assert originals.study.read_v1(tmp_path / "train0.observation")["row"] is None


def test_quantity_and_unfinished(tmp_path):
    key, training, anchors = setup(tmp_path, limit="2")
    dev = originals.develop(tmp_path, key, training, anchors=anchors)
    run(tmp_path, key, dev, "a", holdout())
    row = originals.study.read_v1(tmp_path / "a" / "2.decision")["arms"]["before"]
    assert row["blocked"] == ["QUANTITY_RECHECK_REQUIRED"] and row["fill"] is None


def test_interrupted_after_decision(tmp_path, monkeypatch):
    key, training, anchors = setup(tmp_path)
    dev = originals.develop(tmp_path, key, training, anchors=anchors)
    tape = holdout()[:-1]
    persist = paper.retain

    def cut(path, value):
        if path.name == "2.account":
            raise InterruptedError
        return persist(path, value)

    with monkeypatch.context() as m:
        m.setattr(paper, "retain", cut)
        with pytest.raises(InterruptedError):
            run(tmp_path, key, dev, "a", tape)
    result = run(tmp_path, key, dev, "a", tape)
    arm = originals.checked(tmp_path / "a" / "result.json", result)["arms"]["before"]
    assert arm["problem"] == "OPEN" and arm["net"] is None and arm["portfolio"]["fill_count"] == 1


def test_reentry(tmp_path):
    key, training, anchors = setup(tmp_path)
    dev = originals.develop(tmp_path, key, training, anchors=anchors)
    tape = holdout() + holdout(offset=152)
    result = run(tmp_path, key, dev, "a", tape)
    arm = originals.checked(tmp_path / "a" / "result.json", result)["arms"]["before"]
    assert arm["portfolio"]["fill_count"] == 4 and len(arm["opportunities"]) == 2
    assert arm["net"] is not None and not arm["pending"]


@pytest.mark.usefixtures("n1_path_reservation")
def test_separate_turn_review(tmp_path, monkeypatch):
    from tests.ops import test_offline_neural_paper_v1 as neural

    lab = neural.lab.__wrapped__(tmp_path, monkeypatch)
    a = lab.build()
    f = a.freeze()
    with pytest.raises(ValueError):
        paper.turn_report(a.open_trial(), a.tape, trusted=a.tape["sha256"], decisions=["0" * 64])
    a.settle()
    report = paper.turn_report(
        a.open_trial(), a.tape, trusted=a.tape["sha256"], decisions=[f["sha256"]]
    )
    assert report["accounts"]["network"]["actions"][1] == "CLOSE"
    assert report["accounts"][neural.frame.METHOD]["actions"][1] == "TURN"
    assert D(report["delta"]) < 0 and report["next_method"] == neural.frame.METHOD


def test_late_is_not_zero(tmp_path):
    key, training, anchors = setup(tmp_path)
    dev = originals.develop(tmp_path, key, training, anchors=anchors)
    tape = holdout()[:-1] + [sample(146, price=D(".2068"))]
    result = run(tmp_path, key, dev, "a", tape)
    arm = originals.checked(tmp_path / "a" / "result.json", result)["arms"]["before"]
    assert arm["problem"] == "LATE" and arm["net"] is None
    assert arm["opportunities"][0]["opportunity"] is None


def test_tampered_training_or_tape_stops(tmp_path):
    key, training, anchors = setup(tmp_path)
    dev = originals.develop(tmp_path, key, training, anchors=anchors)
    with pytest.raises(ValueError, match="HOLDOUT"):
        paper.replay(tmp_path, key, dev, "a", holdout(), trusted=anchors["train0"])
    (tmp_path / "train1.observation").write_text("{}")
    with pytest.raises(ValueError):
        run(tmp_path, key, dev, "a", holdout())


def test_overlapping_training(tmp_path):
    key, training, anchors = setup(tmp_path)
    training["train1"] = training["train0"]
    anchors["train1"] = originals.tape_key("train1", training["train1"])
    with pytest.raises(ValueError, match="OVERLAP"):
        originals.develop(tmp_path, key, training, anchors=anchors)


def test_separate_threshold_and_fee_accounting(tmp_path):
    key, training, anchors = setup(tmp_path)
    dev = originals.develop(tmp_path, key, training, anchors=anchors)
    tape = holdout()
    result = run(tmp_path, key, dev, "a", tape)
    book = originals.checked(tmp_path / "a" / "result.json", result)["arms"]["before"]
    assert book["measured"] == 1 and book["longest_loss_run"] == 1
    assert D(book["peak_initial_margin"]) > 0
    before, after = [
        originals.study.read_v1(tmp_path / "a" / f"{i}.decision")["arms"]["before"]["fill"]
        for i in [2, 4]
    ]
    # Sum executed book levels directly. VWAP may be a recurring decimal.
    turnover = tape[-1].market.book.execution_v1("SELL", D(before["quantity"]))[1]
    assert D(after["notional"]) == turnover * tape[0].market.native_contract.contract_size
    assert D(book["net"]) == D(after["notional"]) - D(before["notional"]) - D(before["fee"]) - D(
        after["fee"]
    )


def test_synthetic_improvement_only_proposes(tmp_path):
    key, training, _ = setup(tmp_path)
    for i, close in enumerate([".198", ".198", ".22"]):
        training[f"train{i}"][-1] = sample(36 * i + 31, price=D(close))
    for i, name in enumerate("abcd"):
        offset = 112 + i * 40
        training[name] = holdout(offset)[:-1] + [
            sample(offset + 33, price=D(".2088") + i * D(".0001"))
        ]
    anchors = {k: originals.tape_key(k, v) for k, v in training.items()}
    key = paper.compare(tmp_path, key, training, anchors=anchors)
    verdict = originals.checked(tmp_path / "comparison.json", key)
    assert verdict["authority"] == "NONE"
    assert verdict["proposal_only"] and verdict["quote"] == "USD"
    assert all(D(p["stats"]["wait"]["lower"]) > 0 for p in verdict["phases"].values())
