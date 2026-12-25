"""Signed, isolated development sessions. No operating installation or real credentials."""

from dataclasses import replace
import json
from pathlib import Path
import subprocess

import pytest

from scripts.ops.paper_evidence_v1 import feedback
from tests.ops.test_offline_paper_cycle_v1 import XperpPaperSlotV1
from tests.ops.test_offline_paper_study_v1 import D, fixture, originals, s, signed_sources


def samples(lane, index, direction=1):
    slot = XperpPaperSlotV1("LANE_2", "SOL", "310919") if lane == 2 else fixture.UP_PAPER_SLOT
    base = D(".0335") if lane == 2 else D(".2")
    delta = (
        [".0009", ".0008", "-.0034", ".0038", "-.003"]
        if lane == 2
        else [".006", ".004", "-.02", ".025", "-.03"]
    )

    def row(step, mark):
        m = fixture._market(index * 35 + step, slot=slot, price=mark, direction=direction)
        return originals.Sample(m, m.observed_unix + 0.05, m.observed_unix + 0.06)

    return [row(0, base), row(31, base + direction * D(delta[index]))]


def register(root, lane, direction=1, lag=3):
    plan = originals.register(
        samples(lane, 0, direction)[0].market,
        revision="f" * 40,
        side="BUY" if direction == 1 else "SELL",
        minutes=1,
        registered=fixture.C1,
        holdout=fixture.C1 + 480,
        max_lag=lag,
        limit=D(100),
        development=list("01ABC"),
        comparison=["x", "y"],
        replication=["z", "w"],
        minimum_delta=D(0),
        max_drawdown=D(1),
        uncertainty=D(2),
    )
    pin = originals.retain(root / "plan.json", plan)
    return pin, *signed_sources(root, pin, lane)


def run_step(root, grant, end, parent, direction=1):
    o = grant.order
    name = o["session"]
    rows = samples(int(o["lane"][-1]), "01ABC".index(name), direction)

    def feed():
        yield s.Packet(0, rows[0].market.observed_unix, rows[0])
        frozen = originals.study.read_v1(root / "feedback" / (name + ".forecast"))
        assert frozen["session"] == name and frozen["reviewed"] == rows[0].reviewed
        yield s.Packet(1, rows[1].market.observed_unix, rows[1])
        yield end

    return feedback.advance(root, o["plan"], name, grant, feed(), parent=parent)


def cold_step():
    import sys

    root, grant, end, parent, direction = json.load(sys.stdin)
    print(run_step(Path(root), s.Release(**grant), s.End(**end), parent, direction))


@pytest.mark.parametrize("lane,direction", [(2, 1), (5, 1), (2, -1), (5, -1)])
def test_feedback(tmp_path, lane, direction):
    key, grant, feed = register(tmp_path, lane, direction)
    folder = tmp_path / "feedback"
    parent = None
    steps = []
    values = []
    orders = {name: grant(name, arm="wait") for name in "01ABC"}
    for i, (name, g) in enumerate(orders.items()):
        rows = samples(lane, i, direction)
        end = list(feed(g, rows))[-1]
        if name in "BC":
            result = subprocess.run(
                [
                    "./scripts/pt",
                    "-B",
                    "-c",
                    "from tests.ops.test_paper_feedback_v1 import cold_step; cold_step()",
                ],
                input=json.dumps([str(tmp_path), vars(g), vars(end), parent, direction]),
                text=True,
                check=True,
                capture_output=True,
                cwd=feedback.paper.REPO,
            )
            pin = result.stdout.splitlines()[-1]
        else:
            pin = run_step(tmp_path, g, end, parent, direction)
        step = originals.checked(folder / (name + ".step"), pin)
        assert step["parent"] == parent and step["plan"] == key
        frozen = originals.checked(folder / (name + ".forecast"), step["forecast"])
        assert frozen["decision"] == step["link"]["decision"]
        assert frozen["prior_end"] < frozen["reviewed"] < step["link"]["row"]["known"]
        if i >= 2:
            preds = frozen["predictions"]
            latest = preds[-1]
            assert latest["model"] == steps[-1]["model"]
            assert latest["gross"] == pytest.approx(sum(values) / len(values))
            assert latest["above_cost"] is (name != "B")
            if i >= 3:
                assert preds[0]["model"] == steps[-2]["model"]
                assert preds[0]["card"] == latest["card"]
                assert preds[0]["above_cost"] != latest["above_cost"]
        values.append(
            float(direction * (rows[1].market.mark - rows[0].market.mark) / rows[0].market.mark)
        )
        if i:
            model = originals.study.load(folder / (step["model"] + ".model"), step["model"])
            assert model["versions"][-1]["gross"] == pytest.approx(sum(values) / len(values))
            assert model["versions"][-1]["count"] == len(values)
            assert model["rows"][-1] == step["link"]["row"]
        steps.append(step)
        parent = pin
    assert run_step(tmp_path, g, end, step["parent"], direction) == parent
    assert not (tmp_path / "development.json").exists()
    # The independent study owner reconstructs exactly the same two final versions.
    proof = s.develop(
        tmp_path,
        key,
        {
            name: (g, feed(g, samples(lane, i, direction)))
            for i, (name, g) in enumerate(orders.items())
        },
    )
    assert proof["versions"] == [x["model"] for x in steps[-2:]]
    assert proof["history"] == [x["link"] for x in steps]

    # Only the registered holdout may exercise the unchanged trading consumer.
    from scripts.ops import offline_paper_cycle_v1 as cycle

    slot = rows[0].market.slot
    start, move = map(D, (".0335", ".00030") if lane == 2 else (".2032", ".0018"))
    holdout = []
    for i in range(4):
        m = fixture._market(
            220 + i, slot=slot, price=start + direction * move * min(i, 2), direction=direction
        )
        holdout.append(originals.Sample(m, m.observed_unix + 0.05, m.observed_unix + 0.06))
    g = grant("x", s.digest(proof), development=proof["development"], issued=fixture.C1 + 480)
    arms = []
    for arm, expected in (("before", "FIRST_FILL_BOOKED"), ("after", "EVALUATED")):
        ref = s.drive(
            tmp_path,
            key,
            proof["development"],
            "x",
            feed(g, holdout),
            release=g,
            assignments=[],
            arm=arm,
        )
        report, events = cycle.read_cycle(tmp_path / ref["folder"], ref["result"])
        arms.append(events)
        assert report["completion"]["covered"]
        result = events[2]["result"]
        assert result["status"] == expected
        prediction = result["entry_review"]["paper_comparison"]["prediction"]
        assert prediction["model"] == steps[-2 if arm == "before" else -1]["model"]
        assert prediction["gross"] == pytest.approx(
            sum(values[:-1]) / 4 if arm == "before" else sum(values) / 5
        )
    assert s._contrast(*arms)["first_action_change"]["index"] == 2
    assert not (folder / "x.step").exists()


def test_refusals(tmp_path):
    key, grant, feed = register(tmp_path, 2)
    g = grant("0", arm="wait")
    for other, reason in [
        (replace(g, revoked_at=fixture.C1 + 80), "SEQUENCE"),
        (replace(g, receiver_revision="0" * 40), "ORDER"),
        (grant("0", arm="after"), "FEEDBACK_SCOPE"),
        (grant("0", arm="wait", assignments="a" * 64), "FEEDBACK_SCOPE"),
        (grant("0", arm="wait", lane="LANE_5"), "PACKET"),
        (grant("x", arm="wait"), "DEVELOP_ONLY"),
    ]:
        with pytest.raises(ValueError, match=reason):
            feedback.advance(
                tmp_path,
                key,
                other.order["session"],
                other,
                feed(other, samples(2, 0)),
                parent=None,
            )
    with pytest.raises(ValueError, match="MARKET"):
        # A foreign instrument cannot be substituted even with a matching lane.
        m = fixture._market(0, slot=XperpPaperSlotV1("LANE_2", "UP", "310919"), price=D(".2"))
        other = originals.Sample(m, m.observed_unix + 0.05, m.observed_unix + 0.06)
        feedback.advance(tmp_path, key, "0", g, feed(g, [other]), parent=None)
    assert not list((tmp_path / "feedback").glob("*.step"))
    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        feedback.advance(tmp_path, key, "0", g, feed(g, samples(2, 0), bad=True), parent=None)
    pin = feedback.advance(tmp_path, key, "0", g, feed(g, samples(2, 0)), parent=None)
    for wrong in [None, "b" * 64]:
        with pytest.raises(ValueError, match="PARENT|ANCHOR"):
            feedback.advance(tmp_path, key, "1", grant("1", arm="wait"), [], parent=wrong)
    with pytest.raises(ValueError, match="SPLIT"):
        other = grant("1", arm="wait")
        feedback.advance(tmp_path, key, "1", other, feed(other, samples(2, 0)), parent=pin)
    assert not (tmp_path / "feedback/1.forecast").exists()


def test_unmeasured(tmp_path):
    key, grant, feed = register(tmp_path, 5, lag=0)
    g = grant("0", arm="wait")
    with pytest.raises(ValueError, match="UNMEASURED"):
        feedback.advance(tmp_path, key, "0", g, feed(g, samples(5, 0)), parent=None)
    assert originals.study.read_v1(tmp_path / "0.observation")["row"] is None
    assert not (tmp_path / "feedback/0.step").exists()


def test_resume_before_commit(tmp_path, monkeypatch):
    key, grant, feed = register(tmp_path, 5)

    def advance(i, parent):
        name = "01ABC"[i]
        g = grant(name, arm="wait")
        return feedback.advance(tmp_path, key, name, g, feed(g, samples(5, i)), parent=parent)

    first = advance(0, None)

    def interrupt(path, value):
        if path.suffix == ".step":
            raise InterruptedError
        return s.retain(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(feedback, "retain", interrupt)
        with pytest.raises(InterruptedError):
            advance(1, first)
    folder = tmp_path / "feedback"
    assert not (folder / "1.step").exists()
    second = advance(1, first)
    assert len(list(folder.glob("*.model"))) == 1
    model = next(folder.glob("*.model"))
    model.write_text("{}")
    with pytest.raises(ValueError, match="DIGEST"):
        advance(2, second)
    assert not (folder / "A.forecast").exists()


def test_old_manual_run_stays_excluded(tmp_path, monkeypatch):
    from scripts.ops import scheduled_rejection_feedback_v1 as rejection
    from scripts.ops.autonomy_control_v1 import trainingsoriginale as training
    from scripts.ops.scheduled_test_slots_v1.journal import Run

    run = Run(7893756195912586, "f" * 40, fixture.C1, 1)
    assert run.manual
    for lane in (2, 5):
        with pytest.raises(ValueError, match="REJECTION_SOURCE"):
            rejection._local(tmp_path, run, lane, {}, None)
    monkeypatch.setattr(training.ctl, "learning", tmp_path)
    name = run.session(2)
    root = tmp_path / name
    root.mkdir()
    binding = training.turn._binding_path(tmp_path, name)
    binding.parent.mkdir()
    binding.write_text("{}")
    originals.retain(
        root / training.turn.NAME, dict(batch=dict(session=name, created=run.created, attempt=1))
    )
    with pytest.raises(ValueError, match="EMPTY_SCOPE"):
        training.no_model(name, run.sha, {}, 0)


@pytest.mark.parametrize("missing", ["start", "seed", "forecast"])
def test_missing_history_blocks_cold_read(tmp_path, missing):
    key, grant, feed = register(tmp_path, 2)
    folder = tmp_path / "feedback"
    orders = {name: grant(name, arm="wait") for name in "01ABC"}
    parent = None
    for i, name in enumerate("01AB"):
        g = orders[name]
        before = parent
        parent = feedback.advance(tmp_path, key, name, g, feed(g, samples(2, i)), parent=before)
    if missing == "forecast":
        (folder / "B.forecast").unlink()
        with pytest.raises(ValueError, match="FORECAST_MISSING"):
            feedback.advance(tmp_path, key, "B", g, feed(g, samples(2, 3)), parent=before)
        assert not (folder / "B.forecast").exists()
    elif missing == "start":
        (tmp_path / "0.start").unlink()
    else:
        version = originals.study.read_v1(folder / "1.step")["model"]
        (folder / (version + ".model")).unlink()
    with pytest.raises(FileNotFoundError):
        feedback.advance(tmp_path, key, "C", orders["C"], [], parent=parent)
    assert not (folder / "C.forecast").exists()
