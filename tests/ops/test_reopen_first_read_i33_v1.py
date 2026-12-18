"""I33. Rehearsal only. No external process, account or model store is activated."""

from contextlib import contextmanager
from copy import deepcopy

import pytest

from src.experiments import double_play_test_recovery_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_test_recovery_v1 as old
from tests.ops import test_double_play_comparison_lock_v1 as lock_fixture

NS = 10**9


@pytest.fixture(scope="module")
def bundles():
    return old.bundles.__wrapped__(old.proof.__wrapped__())


@pytest.fixture
def trial(monkeypatch, bundles):
    with contextmanager(old.trial.__wrapped__)(monkeypatch, bundles) as t:
        yield t


def stopped(t, expected):
    s = t.body
    h = s["history"][-1]["body"]
    assert s["stage"] == "STOP" and s["proposal"] is None
    assert h["event"] == "ROLLBACK" and h["role"] == "baseline"
    assert h["restored"] == expected and h["blocked"] is True
    assert s["result"]["status"] == "READ_FAILED"
    assert s["result"]["decision"] is s["result"]["learning_a"]["body"]["decision"] is None
    assert not any(
        e["body"]["event"] == "FIRST_READ" and e["body"]["role"] == "candidate"
        for e in s["history"]
    )


@pytest.mark.parametrize(
    "attack",
    [
        "missing_model",
        "model",
        "earlier",
        "later",
        "holdout",
        "old_fixture",
        "approval",
        "selector",
        "rotation",
        "baseline",
        "candidate",
        "packet",
        "currency",
        "horizon",
        "post_fill",
        "unapproved",
    ],
)
def test_bad_provenance_never_publishes_an_action(trial, attack):
    trial.switch()
    head = trial.body["history"][-1]
    params = (
        {attack: digest(attack + "-elsewhere")}
        if attack in ("approval", "selector", "rotation")
        else {}
    )
    x = trial.candidate_input(530, **params)
    f = x["forecast"]
    if attack == "missing_model":
        del x["model"]
    elif attack == "model":
        x["model"] = digest("different")
    elif attack in ("earlier", "later", "holdout", "old_fixture"):
        f["training_known_at"] = {
            "earlier": 0.999999999,
            "later": 4.000000001,
            "holdout": 421,
            "old_fixture": 535,
        }[attack]
    elif attack in ("baseline", "candidate"):
        x["load"]["body"]["loaded"][attack] = digest("other")
        x["load"] = sealed(x["load"]["body"])
    elif attack == "packet":
        f["packet"] = digest("other")
    elif attack == "currency":
        f["currency"] = "USDT"
    elif attack == "horizon":
        f["horizon_seconds"] = 180
    elif attack == "post_fill":
        f["frozen_at"] = 552
    elif attack == "unapproved":
        x["extra"] = True
    assert trial.send(551, "READ", input=sealed(x))["decision"] is None
    stopped(trial, head["body"]["fallback"])
    duplicate = trial.submit(trial.cmd)
    assert not duplicate["fresh"] and duplicate["decision"] is None


@pytest.mark.parametrize("part", ["train", "validation", "development", "independent"])
@pytest.mark.parametrize("group", [False, True])
def test_reserved_dataset_or_group_is_not_a_fresh_market(trial, part, group):
    trial.switch()
    w = trial.bundles[0]["registrations"]["5"]["body"]["request"]["windows"][part]
    key = w["groups"][0] if group else w["data"]
    head = trial.body["history"][-1]
    x = trial.candidate_input(530, data=key)
    trial.send(551, "READ", input=sealed(x))
    stopped(trial, head["body"]["fallback"])


@pytest.mark.parametrize("net,action", [("-0.4", "CLOSE"), ("0", "CLOSE"), ("0.4", "TURN")])
@pytest.mark.parametrize("known", [1, 4])
def test_first_decision_binds_full_lineage_and_retains_no_holdout_labels(trial, net, action, known):
    trial.switch()
    before = trial.body
    switch = before["history"][-1]
    proof = before["proposal"]
    x = trial.candidate_input(530)
    x["forecast"].update(training_known_at=known, expected_net_quote=net)
    packet = sealed(x)
    out = trial.send(551, "READ", input=packet)
    d = out["decision"]
    src = d["candidate_source"]
    assert (
        src["registration"]
        == proof["body"]["registration"]
        == trial.bundles[0]["plan"]["registration"]
    )
    assert src["model"] == x["model"] == trial.bundles[0]["study"]["body"]["spec"]["model"]
    assert src["generation"] == 1 and src["proposal"] == proof["sha256"]
    assert src["permit"] == switch["body"]["permit"]
    assert (
        src["switch"]
        == switch["sha256"]
        == d["first"]["head"]
        == x["order"]["body"]["registration"]["approval"]
    )
    assert src["selection"] == x["selection"]["sha256"] and src["forecast"] == digest(x["forecast"])
    assert src["trained_ns"] == 4 * NS and src["training_known_ns"] == known * NS
    assert [src[k] for k in ("loaded_ns", "observed_ns", "frozen_ns", "cutoff_ns")] == [
        i * NS for i in (544, 550, 551, 552)
    ]
    assert d["first"]["input"] == packet["sha256"] and d["first"]["value"] == net
    assert d["first"]["action"] == action and d["original_action"] == "TURN"
    assert d["changed"] is (action == "CLOSE")
    journal = study.history(trial.path, expected=out["head"])
    row = journal[-1]["body"]
    a = row["result"]["learning_a"]["body"]
    assert row["stage"] == "OBSERVED" and a["decision"] == d
    assert (
        not a["trainable"] and a["authority"] == "NONE" and row["independent_improvement"] is None
    )
    assert set(src).isdisjoint({"observations", "outcome", "measurement", "criteria", "returns"})
    assert not trial.submit(trial.cmd)["fresh"]


def test_comparator_failure_after_candidate_read_cannot_leave_a_partial_transition(
    trial, monkeypatch
):
    trial.switch()
    fallback = trial.body["history"][-1]["body"]["fallback"]
    x = trial.candidate_input(530)
    real = study.ref.lock.decide
    seen = []

    def decide(view, receipt, role, *args, **kwargs):
        seen.append(role)
        if role == "baseline":
            raise ValueError("late baseline failure")
        return real(view, receipt, role, *args, **kwargs)

    monkeypatch.setattr(study.ref.lock, "decide", decide)
    trial.send(551, "READ", input=sealed(x))
    assert seen == ["candidate", "baseline"]
    stopped(trial, fallback)


def test_crash_between_first_read_and_commit_then_worker_retry(trial):
    trial.switch()
    previous = trial.head
    x = trial.candidate_input(530)
    cmd = sealed(dict(kind="READ", head=previous, input=sealed(x), guard=trial.guard(551)))
    old.worker(trial, 551, cmd, crash=True)
    assert trial.body["stage"] == "TRIAL" and trial.head == previous
    out = old.worker(trial, 551, cmd)
    trial.head = out["head"]
    assert out["fresh"] and out["decision"]["first"]["action"] == "CLOSE"
    again = old.worker(trial, 552, cmd)
    assert not again["fresh"] and again["receipt"] == out["receipt"] and again["decision"] is None
    assert trial.body["stage"] == "OBSERVED" and trial.body["version"] == 4


def test_old_switch_cannot_be_used_in_next_generation(trial):
    trial.switch()
    first = trial.body["history"][-1]["sha256"]
    trial.read(530, "candidate")
    trial.stop()
    trial.send(554, "AUTHORIZE", release=trial.release())
    trial.send(557, "RESUME")
    restored = trial.read(560)["decision"]
    assert restored["candidate_source"] is None
    trial.send(699, "NEXT", pair=trial.bundles[1]["pair"])
    trial.switch(700, 1)
    switch = trial.body["history"][-1]
    x = trial.candidate_input(730, approval=first)
    trial.send(751, "READ", input=sealed(x))
    assert switch["sha256"] != first and trial.body["generation"] == 2
    stopped(trial, switch["body"]["fallback"])


@pytest.mark.parametrize(
    "field",
    [
        "proposal",
        "permit",
        "model",
        "training_known_ns",
        "switch",
        "generation",
        "registration",
        "cutoff_ns",
    ],
)
def test_cold_read_rejects_resealed_different_provenance(trial, field):
    trial.switch()
    before = trial.body
    trial.read(530, "candidate")
    after = deepcopy(trial.body)
    event = after["result"]
    event["decision"]["candidate_source"][field] = {
        "generation": 2,
        "training_known_ns": 535 * NS,
        "cutoff_ns": 551 * NS,
    }.get(field, digest("wrong"))
    event["learning_a"] = sealed(dict(event["learning_a"]["body"], decision=event["decision"]))
    with pytest.raises(ValueError, match="TRIAL_READBACK"):
        study._audit_candidate(before, after)


@pytest.mark.parametrize("offset,accepted", [(-1, False), (0, True), (1, True)])
def test_post_switch_order_cutoff_changes_only_one_nanosecond(trial, monkeypatch, offset, accepted):
    trial.switch()
    head = trial.body["history"][-1]
    issue = lock_fixture.issue

    def changed(pair, registration):
        registration["cutoff_ns"] = head["body"]["time_ns"] + offset
        return issue(pair, registration)

    monkeypatch.setattr(lock_fixture, "issue", changed)
    x = trial.candidate_input(530)
    assert x["order"]["body"]["sealed_ns"] == 540 * NS
    assert x["order"]["body"]["registration"]["cutoff_ns"] == 524 * NS + offset
    result = trial.send(551, "READ", input=sealed(x))
    if accepted:
        assert result["decision"]["first"]["action"] == "CLOSE"
    else:
        stopped(trial, head["body"]["fallback"])


def test_restored_baseline_retains_exclusions_and_does_not_read_candidate(trial):
    old.recovered(trial)
    trial.send(557, "RESUME")
    restored = trial.read(560)["decision"]
    assert restored["candidate_source"] is None and restored["first"]["value"] is None
    assert set(
        trial.bundles[0]["registrations"]["5"]["body"]["request"]["windows"]["validation"]["groups"]
    ) <= set(trial.body["reserved_inputs"])
    assert trial.body["history"][-1]["body"]["role"] == "baseline"
