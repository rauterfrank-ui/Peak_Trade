"""Numerical readback of isolated Paper estimates and their prior forecasts."""

import pytest

from tests.ops.test_paper_feedback_v1 import feedback, originals, register, samples


@pytest.mark.parametrize("lane", [2, 5])
@pytest.mark.parametrize(
    "change", ["gross", "net", "threshold", "version", "order", "missing", "prior", "action"]
)
def test_verify_previous_forecasts_before_next_packet(tmp_path, lane, change):
    key, grant, feed = register(tmp_path, lane)
    parent = None
    for i, name in enumerate("01AB"):
        g = grant(name, arm="wait")
        parent = feedback.advance(tmp_path, key, name, g, feed(g, samples(lane, i)), parent=parent)
    folder = tmp_path / "feedback"
    path = folder / "B.forecast"
    step = originals.checked(folder / "B.step", parent)
    frozen = originals.checked(path, step["forecast"])
    pair = frozen["predictions"]
    assert len(pair) == 2
    latest = pair[-1]
    if change == "gross":
        latest["gross"] = 0.0
    elif change == "net":
        latest["net_fraction"] = 0.0
    elif change == "threshold":
        latest["above_cost"] = not latest["above_cost"]
    elif change == "version":
        latest["model"] = step["model"]
    elif change == "order":
        pair.reverse()
    elif change == "missing":
        pair.pop()
    elif change == "action":
        frozen["action"] = "ENTER"
    else:
        frozen["prior_end"] = frozen["reviewed"]
    # Repackage a changed summary, without touching any signed source packet.
    path.unlink()
    step["forecast"] = originals.retain(path, frozen)
    (folder / "B.step").unlink()
    parent = originals.retain(folder / "B.step", step)
    with pytest.raises(ValueError, match="FORECAST"):
        feedback.advance(tmp_path, key, "C", grant("C", arm="wait"), [], parent=parent)
    assert not (folder / "C.forecast").exists()


@pytest.mark.parametrize("lane", [2, 5])
@pytest.mark.parametrize("direction", [1, -1])
def test_shared_fit_error_cannot_validate_itself(tmp_path, monkeypatch, lane, direction):
    key, _, _ = register(tmp_path, lane, direction)
    tapes = {name: samples(lane, i, direction) for i, name in enumerate("01ABC")}
    anchors = {k: originals.tape_key(k, v) for k, v in tapes.items()}
    monkeypatch.setattr(originals.study, "fmean", lambda returns: 0.0)
    with pytest.raises(ValueError, match="ESTIMATE"):
        originals.develop(tmp_path, key, tapes, anchors=anchors)
    assert not (tmp_path / "development.json").exists()
    assert not list(tmp_path.glob("*.model"))


@pytest.mark.parametrize("side", ["BUY", "SELL"])
def test_identical_mean_is_not_a_forecast_change(side):
    from scripts.ops.paper_evidence_v1 import comparison

    target = originals.study.register("instrument", "native", side, 1, 1, 400, 3)
    rows = [
        dict(
            start=10 + 80 * i,
            end=70 + 80 * i,
            known=72 + 80 * i,
            first=8.0,
            last=9.0,
            plan=originals.digest(target),
            session=str(i),
            source=originals.digest(i),
        )
        for i in range(3)
    ]
    before = originals.study.fit(target, rows[:-1])
    after = originals.study.fit(target, rows)
    originals.verify_estimates(target, rows, after)
    assert before["version"] != after["version"]
    change = comparison._model_change(before, after)
    assert change["gross_delta"] == 0 and not change["gross_changed"]
    assert change["after_gross"] == (0.125 if side == "BUY" else -0.125)
    for field, value in (
        ("parent", "0" * 64),
        ("count", 42),
        ("standard_error", 0.5),
        ("known", 399),
        ("gross", 0.0),
    ):
        steps = after["versions"][:-1] + [dict(after["versions"][-1], **{field: value})]
        with pytest.raises(ValueError, match="ESTIMATE"):
            originals.verify_estimates(
                target, rows, dict(after, versions=steps, version=originals.digest(steps[-1]))
            )
    duplicated = [*rows[:-1], dict(rows[-1], session=rows[0]["session"])]
    with pytest.raises(ValueError, match="ESTIMATE"):
        originals.verify_estimates(target, duplicated, after)


def test_model_reopened_with_wrong_stored_estimate(tmp_path, monkeypatch):
    key, _, _ = register(tmp_path, 2)
    tapes = {name: samples(2, i) for i, name in enumerate("01ABC")}
    anchors = {k: originals.tape_key(k, v) for k, v in tapes.items()}
    dev = originals.develop(tmp_path, key, tapes, anchors=anchors)
    load = originals.study.load

    def drift(*args):
        model = load(*args)
        model["versions"][-1]["gross"] = 0.0
        return model

    monkeypatch.setattr(originals.study, "load", drift)
    with pytest.raises(ValueError, match="ESTIMATE"):
        originals.models(tmp_path, key, dev)


def test_wrong_save_readback_cannot_publish(tmp_path, monkeypatch):
    key, _, _ = register(tmp_path, 5)
    tapes = {name: samples(5, i) for i, name in enumerate("01ABC")}
    anchors = {k: originals.tape_key(k, v) for k, v in tapes.items()}
    save = originals.study.save
    with monkeypatch.context() as patch:
        patch.setattr(originals.study, "save", lambda *args: dict(save(*args), version="f" * 64))
        with pytest.raises(ValueError, match="ESTIMATE_READBACK"):
            originals.develop(tmp_path, key, tapes, anchors=anchors)
    assert not (tmp_path / "development.json").exists()
    assert len(list(tmp_path.glob("*.model"))) == 1
    dev = originals.develop(tmp_path, key, tapes, anchors=anchors)
    assert len(list(tmp_path.glob("*.model"))) == 2
    assert originals.models(tmp_path, key, dev)[1]["versions"][-1]["count"] == 5
