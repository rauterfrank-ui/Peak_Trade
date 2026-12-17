"""Receipt-to-review tests with zero authority and independently replaced inputs."""

import json
from pathlib import Path
import pytest
from scripts.ops import paper_clock_feedback_v1 as feedback
from scripts.ops import admit_scheduled_learning_v1 as learning
from scripts.ops.scheduled_test_slots_v1.journal import Run
from tests.ops.test_paper_start_clock_v1 import packet, config


@pytest.fixture(params=[2, 5])
def case(tmp_path, request, monkeypatch):
    i = request.param
    base = tmp_path.resolve() / "host"
    store = tmp_path.resolve() / "learning"
    run = Run(91, "a" * 40, 100, 1)
    root = base / "receiver" / run.session(i)
    side = root.with_name(root.name + "-prestart")
    side.mkdir(parents=True)
    inputs = root.with_name(root.name + "-inputs")
    cfg = dict(config(i), native_instrument_id="FUT", authority="NONE", session_id=root.name)
    profile = feedback.history.host.profile_path(root)
    profile.parent.mkdir(parents=True)
    profile.write_text(json.dumps(cfg))
    binding = dict(
        config=cfg, profile_digest=feedback.history.host.canonical_digest_v1(cfg), dispatch_at=170
    )
    packet(inputs, root.name + ":0")
    event = feedback.clk.diagnosis(root, cfg, inputs, feedback.clk.MISMATCH, 183)
    (side / "rejection.json").write_text(json.dumps(event))
    row = dict(state="UNCERTAIN", updated=184)
    monkeypatch.setattr(feedback.history.review, "_snapshot", lambda *a: ({i: row}, 400))
    monkeypatch.setattr(feedback.history.review, "_binding", lambda *a: binding)

    def read(research=False):
        return feedback.supplement(base, store, None, run, i, research=research)

    from types import SimpleNamespace

    return SimpleNamespace(**locals())


def test_independent_repeatable_delivery_measurement(case):
    c = case
    assert c.read(True)["status"] == "WAIT_FOR_CAPTURE"
    assert not c.store.exists()
    assert c.read()["status"] == "TECHNICAL_ONLY"
    data = c.read(True)
    assert data["next_question"] == "REVIEW_REMAINING_BUDGET_AND_SOURCES"
    assert data["authority"] == "NONE"
    assert not data["optimization_input"] and not data["economic_sample"]
    assert c.read(True) == data
    assert {p.name for p in c.store.rglob("*.json")} == {"measurement.json", "review.json"}
    path = c.store / "paper-clock-v1" / c.root.name / "measurement.json"
    assert json.loads(path.read_bytes())["trade_age_ms"] == 62000
    path.write_text("{}")
    with pytest.raises(ValueError, match="CHANGED"):
        c.read(True)


@pytest.mark.parametrize(
    "fault", ["future", "wrong_slot", "tamper", "pause", "redirect", "outside", "pending"]
)
def test_foreign_or_unavailable_data_cannot_be_learned(case, fault):
    c = case
    if fault == "future":
        c.event["known_at"] = 185
    if fault == "wrong_slot":
        c.event["lane"] = "LANE_1"
    if fault == "outside":
        c.binding["dispatch_at"] = 183
    if fault == "pause":
        (c.base / "PAUSE").touch()
    if fault == "tamper":
        (c.inputs / "mark.json").write_text("{}")
    if fault == "redirect":
        c.store.mkdir()
        (c.store / "paper-clock-v1").symlink_to(c.base)
    if fault == "pending":
        c.row["state"] = "STARTING"
        assert c.read() is None
        return
    (c.side / "rejection.json").write_text(json.dumps(c.event))
    with pytest.raises(ValueError):
        c.read()
    assert not list(c.base.rglob("measurement.json"))


def test_repeated_failure_attached_to_delivery_only(case):
    c = case
    c.inputs.rename(c.side / "rejected")
    packet(c.inputs, c.root.name + ":0")
    path = c.inputs / "receipts.json"
    path.write_text(path.read_text().replace("03:02.100", "03:03.250"))
    repeated = feedback.clk.diagnosis(c.root, c.cfg, c.inputs, feedback.clk.MISMATCH, 183.5)
    (c.side / "refresh.json").write_text(json.dumps(repeated))
    assert c.read()["status"] == "TECHNICAL_ONLY"
    assert c.read(True)["next_question"] == "INVESTIGATE_FINALIZATION_LAG"


def test_series_preserves_rejection_and_excludes_shadow(case, monkeypatch):
    c = case
    monkeypatch.setattr(learning, "BASE", c.base)
    monkeypatch.setattr(learning, "STORE", c.store)
    monkeypatch.setattr(learning, "checked_run", lambda *args: c.run)
    report = {
        "slots": {str(n): dict(status="NO_CONFIRMED_RETURN", reason="old") for n in (1, 2, 4, 5)}
    }
    monkeypatch.setattr(learning.review, "prepare", lambda *args: report)
    results = learning._series(c.run.sha, c.run.id)
    assert [int(k) for k, v in results.items() if "market_delivery" in v[0]] == [c.i]
    assert all(
        v[0]["status"] == "NO_CONFIRMED_RETURN" and v[0]["reason"] == "old"
        for v in results.values()
    )
    assert results[str(c.i)][0]["market_delivery"]["status"] == "TECHNICAL_ONLY"
