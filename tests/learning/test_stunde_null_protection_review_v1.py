"""Temporary offline evidence only. No account, host, supervisor, or shipping path."""

from pathlib import Path
import pytest

from src.learning import stunde_null_protection_review_v1 as review
from tests.learning import test_stunde_null_protection_v1 as fixture

shadow = review.shadow


def measure(root, mp, day, slot, danger, block, *, delay=None, observer="witness", config="c"):
    work, run = fixture.owner._trial(root, mp, day, slot, config=config)
    sample = shadow._sample(work)
    inputs = fixture.inputs(sample, danger, observer=observer)
    fixture.bind(work, inputs, block)
    study = fixture.owner._scheduled(work, run, mp)["safety_study"]
    assert study["status"] == "VERIFIED_REPLAY", study
    result = study["protection_review"]
    report = fixture.evaluate(inputs, work, delay)
    assert report["body"]["rows"]["1"]["protection_review"] == review.digest_v1(result)
    return work, result, report, dict(plan=inputs["plan"], calendar=inputs["calendar"])


def reconcile(root, trials, missing=()):
    entries = {}
    reports = {}
    for work, _, packet, entry in trials:
        session = work.parent.parent.name
        entries[session] = entry
        if session not in missing:
            reports[session] = packet
    return review.reconcile(
        root,
        entries,
        trusted=review.audit.digest(entries),
        reports=reports,
        pins={k: v["sha256"] for k, v in reports.items()},
        as_of_ns=max(v["body"]["as_of_ns"] for v in reports.values()),
    )["body"]


@pytest.mark.parametrize("danger,blocked", fixture.LABELS)
@pytest.mark.parametrize("repeat", [True, False])
def test_three_sessions_use_the_risk_task(tmp_path, monkeypatch, danger, blocked, repeat):
    root = tmp_path.resolve()
    one = measure(root, monkeypatch, 7, 1, danger, not blocked)
    two = measure(root, monkeypatch, 8, 4, danger, blocked)
    three = measure(root, monkeypatch, 9, 1, danger, blocked if repeat else not blocked)
    a, b, c = (v[1] for v in (one, two, three))
    assert a["ticket"] is None and not a["answers"]
    assert b["source"]["question"] is None and not b["answers"]
    assert not (two[0] / "core/safety-question.json").exists()
    (answer,) = c["answers"]
    old = fixture.LABELS[danger, blocked]
    assert answer["status"] == "RECHECKED_REPLAY" and answer["task"] == b["ticket"]["key"]
    assert answer["action"] == "RECHECK_" + old and answer["route"] == review.ROUTES[old]
    assert answer["comparison"]["previous"] == old
    assert (
        answer["comparison"]["current"]
        == fixture.LABELS[danger, blocked if repeat else not blocked]
    )
    assert answer["repeated"] is repeat
    assert (
        answer["original_correctness"] == "UNKNOWN"
        and not answer["comparison"]["can_mutate_safety"]
    )
    original = shadow.read_v1(three[0] / "core/safety-effect.json")
    assert original["prior"] == a["source"]["question"]
    assert original["effect"]["previous"] != answer["comparison"]["previous"]
    check = reconcile(root, [one, two, three])
    assert len(check["gaps"]) == 3 and all(g["cycle"] == "2" for g in check["gaps"])
    assert check["tasks"][answer["task"]]["status"] == "VERIFIED_RECHECK"
    assert check["tasks"][answer["task"]]["issued_in_time"]
    assert all(check[k] == v for k, v in review.FLAGS.items())
    assert review.readback(three[0], trusted=review.digest_v1(c)) == c
    assert shadow.review(three[0], "safety", original["run_created"])["protection_review"] == c


def test_receiver_time_not_profit_or_replay(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    days = [
        measure(root, monkeypatch, day, slot, True, True, delay=delta)
        for day, slot, delta in [(7, 1, 5), (8, 4, 10), (9, 1, 11)]
    ]
    check = reconcile(root, days)
    task = check["tasks"][days[1][1]["ticket"]["key"]]
    assert task["comparison"]["current"] == "TRUE_POSITIVE"
    assert task["receiver"]["timing_comparable"] and task["receiver"]["missed_deadline"]
    assert task["receiver"]["after"]["timing"] == "TOO_LATE"
    assert task["original_correctness"] == "UNKNOWN"
    missing = reconcile(root, days, [days[0][0].parent.parent.name])
    assert missing["tasks"][days[1][1]["ticket"]["key"]]["status"] == "MISSING_ORIGIN"
    assert sum(g["reason"] == "NO_REPORT" for g in missing["gaps"]) == 2


def test_unrelated_observations_do_not_retire_a_task(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    measure(root, monkeypatch, 7, 1, True, True)
    _, two, _, _ = measure(root, monkeypatch, 8, 4, True, False)
    _, other, _, _ = measure(root, monkeypatch, 9, 1, True, True, config="b")
    assert not other["answers"]
    _, changed, _, _ = measure(root, monkeypatch, 10, 1, False, True)
    assert changed["answers"][0]["status"] == "DIFFERENT_EXPOSURE_OR_CAUSE"
    _, four, _, _ = measure(root, monkeypatch, 11, 1, True, True)
    assert four["answers"][0]["task"] == two["ticket"]["key"]
    assert four["answers"][0]["status"] == "RECHECKED_REPLAY"
    _, five, _, _ = measure(root, monkeypatch, 12, 1, True, True)
    assert not any(a["task"] == two["ticket"]["key"] for a in five["answers"])


@pytest.mark.parametrize(
    "fault",
    ["action", "lost_ledger", "changed_snapshot", "missing_result", "authority", "redirect"],
)
def test_cold_read_never_repairs_missing_proof(tmp_path, monkeypatch, fault):
    root = tmp_path.resolve()
    measure(root, monkeypatch, 7, 1, True, True)
    work, second, _, _ = measure(root, monkeypatch, 8, 4, True, False)
    third, current, _, _ = measure(root, monkeypatch, 9, 1, True, True)
    output = review._file(work, "result")
    if fault == "lost_ledger":
        target = next((work / "protection-review/next-research").glob("*/first.json"))
        target.unlink()
    elif fault == "changed_snapshot":
        f = review._file(work, "reference")
        f.unlink()
        review.publish_v1(f, dict(payload="{}"))
    elif fault == "redirect":
        output.rename(work / "other.json")
        output.symlink_to(work / "other.json")
    else:
        output.unlink()
        if fault == "action":
            second["ticket"]["action"] = "RECHECK_TRUE_POSITIVE"
            review.publish_v1(output, second)
        elif fault == "authority":
            second["authority"] = "ANOTHER"
            review.publish_v1(output, second)
    with pytest.raises((ValueError, RuntimeError, OSError)):
        review.readback(third, trusted=review.digest_v1(current))
    if fault == "lost_ledger":
        assert not target.exists()


def test_interrupted_publication_idempotent(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    measure(root, monkeypatch, 7, 1, True, True)
    work, run = fixture.owner._trial(root, monkeypatch, 8, 4)
    args = fixture.inputs(shadow._sample(work), True)
    fixture.bind(work, args, False)
    original = review._put

    def stop(path, value):
        if path.name == "result.json":
            raise RuntimeError("INTERRUPTED")
        return original(path, value)

    with monkeypatch.context() as mp:
        mp.setattr(review, "_put", stop)
        with pytest.raises(RuntimeError, match="INTERRUPTED"):
            shadow.review(work, "safety", run.created)
    assert shadow.pending(work, 4)
    final = shadow.review(work, "safety", run.created)
    assert final == shadow.review(work, "safety", run.created)
    assert not review.pending(work)
    assert len(list((work / "protection-review/next-research").glob("*/*.json"))) == 1


def test_no_operational_store_or_unknown_roster(tmp_path):
    with pytest.raises(ValueError, match="STORE"):
        review.advance(Path.home() / ".local/state/peak_trade/blocked", {})
    with pytest.raises(ValueError, match="ROSTER"):
        review.reconcile(tmp_path, {}, trusted="x", reports={}, pins={}, as_of_ns=2)


def test_distinct_copies_use_confirmed_prefix_only(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    prefix = {}
    for day, slot, blocked in [(7, 1, True), (8, 4, False), (9, 1, True)]:
        home = root / str(day)
        with review.bound(prefix):
            work, result, _, _ = measure(home, monkeypatch, day, slot, True, blocked)
        assert shadow._protection_prefix.get() is None
        if day == 8:
            parent = result["ticket"]["key"]
        if day == 9:
            assert result["answers"][0]["task"] == parent
            assert result["answers"][0]["comparison"]["check"] == "MISSED_PROTECTION_REPEATED"
            pin = review.digest_v1(result)
            with review.bound(prefix):
                assert review.readback(work, trusted=pin) == result
            with review.bound({}):
                with pytest.raises(ValueError):
                    review.readback(work, trusted=pin)
            with pytest.raises(ValueError, match="PREFIX"):
                with review.bound({work: dict(pin="b" * 64, task=None, at_ns=0)}):
                    pytest.fail("untrusted history")
        prefix[work] = dict(
            pin=review.digest_v1(result), task=result["ticket"], at_ns=result["available_ns"] + 1
        )


def test_same_run_does_not_answer_own_register(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    measure(root, monkeypatch, 7, 1, True, True)
    _, b, _, _ = measure(root, monkeypatch, 8, 4, True, False)
    _, c, _, _ = measure(root, monkeypatch, 8, 1, True, True)
    assert b["ticket"] and not c["answers"]
