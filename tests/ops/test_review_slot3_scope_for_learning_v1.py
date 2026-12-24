"""Offline producer and consumer, including isolation of the diagnostic handoff."""

import time
import json
import pytest
from scripts.ops import review_slot3_scope_for_learning_v1 as review
from src.ops.slot3_testnet_diagnostics_v1 import archive, schedule
from tests.ops.test_slot3_testnet_diagnostics_v1 import (
    REV,
    host,
    hashes,
    bind_session_revision as bind_session_revision,
    ranked_config as ranked_config,
    prepared as prepared,
    demo_entry as demo_entry,
    runtime_case as runtime_case,
    no_network as no_network,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)


def test_controlled_decimal_contacts(capsys):
    assert review.main(["--probe"]) == 0
    probe = json.loads(capsys.readouterr().out)
    assert probe["origin"] == "CONTROLLED" and len(probe["cases"]) == 12
    for case in probe["cases"]:
        if case["kind"] == "decimal_touch":
            assert case["geometry"]["contact"] == "TOUCH"
            assert case["disagrees"] == (not case["observation"]["switched"])
        else:
            assert case["observation"]["switched"] == (case["kind"] != "inside")
            assert not case["disagrees"]
        if case["observation"]["switched"]:
            assert case["observation"]["running_reference"] == 100.0


@pytest.mark.parametrize(
    "interrupt", ["continuous", "partial_after_timeout", "plan_bound", "queued"]
)
def test_scoped_delivery(runtime_case, monkeypatch, tmp_path, interrupt):
    host.test_two_flips_from_queued_demo_marks_and_terminal_readback(
        runtime_case, interrupt, monkeypatch
    )
    root = runtime_case[0].root
    before = hashes(root)
    home = (tmp_path / "reader").resolve()
    delivery = home / "delivery" / REV
    inbox = delivery / "inbox"
    reports = home / "reports" / REV
    staged = archive.stage(root, inbox, REV)
    assert archive.reconcile(inbox, reports, REV) == dict(sessions=1, open=0, blocked=0)
    archive.publish(
        delivery / "ready.json",
        dict(
            branch=archive.BRANCH,
            version=archive.VERSION,
            revision=REV,
            observed=int(time.time()),
            counts=dict(staged=1, waiting=0, excluded=0, blocked=0),
            inventory=schedule.inventory(inbox),
        ),
    )
    sealed = hashes(home)
    result = review.review_questions(*review._read_delivery(home, REV))
    (row,) = result["sessions"]
    assert row["counts"]["switches"] == row["counts"]["CONFIRMED"] == 2
    assert len(row["return_intervals"]) == 1
    assert (
        result["learning_a_review"]["training_cases"]
        == result["learning_a_review"]["validation_cases"]
        == 0
    )
    assert not result["learning_export"] and not result["productive_apply"]
    assert not any(
        key in json.dumps(result).lower()
        for key in ("pnl", "fees", "equity", "funding_rate", "profit", "contracts_before")
    )
    assert before == hashes(root) and sealed == hashes(home)
    data = archive.read(staged)
    from scripts.ops.offline_learning_returns_v1 import technical_observation

    observation = technical_observation(data, REV, trusted=review.digest(data))
    assert observation["technical_questions"] == row["technical_questions"]
    assert observation["source"] == row["source"]
    assert all(observation["technical_references"].values())
    with pytest.raises(ValueError, match="C_SNAPSHOT"):
        technical_observation(data, REV, trusted="0" * 64)
    data["gaps"] = ["INCOMPLETE"]
    assert review._audit(data, REV)["status"] == "OPEN_EVIDENCE"
    data["gaps"] = []
    mark = data["market"]["marks"][0]
    mark["boundary_price"] += 1
    with pytest.raises(ValueError, match="C_BOUNDARY_CHANGED"):
        review._audit(data, REV)
    data = archive.read(staged)
    order = next(x for x in data["execution"]["orders"] if x["kind"] == "reversal")
    order["contracts_after"] = order["contracts_before"]
    with pytest.raises(ValueError, match="C_WRONG_OPPOSITE_POSITION"):
        review._audit(data, REV)
    monkeypatch.setattr(review, "HOME", home)
    monkeypatch.setattr(schedule, "require_checkout", lambda _: None)
    assert review.main(["--approved-sha", REV]) == 2  # writable delivery
    monkeypatch.setattr(
        review.time, "time", lambda: archive.read(delivery / "ready.json")["observed"] + 2701
    )
    with pytest.raises(ValueError, match="C_DELIVERY_UNAVAILABLE"):
        review._read_delivery(home, REV)
    next(reports.glob("*/*.json")).unlink()
    monkeypatch.setattr(
        review.time, "time", lambda: archive.read(delivery / "ready.json")["observed"]
    )
    with pytest.raises(FileNotFoundError):
        review._read_delivery(home, REV)
