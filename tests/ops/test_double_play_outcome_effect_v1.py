"""I35. Real isolated journal and accounting, synthetic time, selection and market packets."""

from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal as D

import pytest

from src.experiments import double_play_outcome_effect_v1 as effect
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_first_outcome_v1 as previous

NS = 10**9


@pytest.fixture(scope="module")
def bundle():
    return previous.bundle.__wrapped__()


@pytest.fixture
def trial(monkeypatch, bundle, request):
    permit_expiry, load_expiry = getattr(request, "param", (1100, 1100))
    with contextmanager(previous.old.trial.__wrapped__)(monkeypatch, [bundle]) as t:
        permit = t.review()
        permit["expires_ns"] = permit_expiry * NS
        t.send(524, "SWITCH", permit=permit)
        original = previous.orders.issue

        def issue(pair, registration):
            registration["expires_ns"] = load_expiry * NS
            return original(pair, registration)

        monkeypatch.setattr(previous.orders, "issue", issue)
        yield t


def step(i, start, end):
    n = 5 + 2 * i
    at = 630 + 80 * i
    target = "1" if i % 2 == 0 else "-1"
    old = "-1" if i % 2 == 0 else "1"
    key = f"d{i + 1}"
    guards = {
        role: dict(
            source=digest([role, key]),
            known=at,
            expires=at + 2,
            allowed=True,
            position=old,
            target=qty,
            decision=key,
        )
        for role, qty in (("CLOSE", "0"), ("TURN", target))
    }
    return dict(
        decision=key,
        exit=previous.market(n, at, start),
        at=at + 2,
        trigger=at,
        old=old,
        target=target,
        guards=guards,
        counter="16",
        distance="15",
        events=[previous.event(n + 1, at + 62, end)],
        completed_ns=(at + 65) * NS,
    )


def inputs(t, *, net="0.4", deadline=1150, initial_end=105, worker=False):
    proof = previous.setup(t, net=net, deadline=deadline, worker=worker)
    t.clock[0] = 1000
    proof["as_of_ns"] = 1000 * NS
    tape = proof["followup"]["body"]
    tape["events"][-1] = previous.event(mark=initial_end)
    proof.update(followup=sealed(tape), trusted_followup=digest(tape))
    saved = previous.outcome.measure(**proof)
    continuation = {
        k: saved["body"][k]
        for k in ("observation", "session", "instrument", "currency", "horizon_seconds", "input")
    }
    continuation.update(
        first=saved["sha256"],
        steps=[
            step(i, *prices)
            for i, prices in enumerate(((105, 112), (112, 112), (115, 122), (122, 115)))
        ],
    )
    return dict(
        saved=saved,
        trusted_first=saved["sha256"],
        proof=proof,
        continuation=sealed(continuation),
        trusted_continuation=digest(continuation),
    )


def run(a):
    tape = a["continuation"]["body"]
    a.update(continuation=sealed(tape), trusted_continuation=digest(tape))
    return effect.replay(**a)["body"]


def test_reached_choice_with_and_without_first_outcome(trial):
    a = inputs(trial)
    before = trial.body
    report = effect.replay(**a)
    b = effect.verify(report, trusted=report["sha256"], **a)
    assert b["status"] == "REPLAYED" and b["first_use"] == "d2" and b["first_pair"] == "d4"
    assert b["sample"]["side"] == "SHORT" and b["sample"]["nominal"] == "110"
    assert D(b["sample"]["net_fraction"]) == D("2.785") / 110
    assert D(a["saved"]["body"]["measurement"]["candidate_minus_baseline"]) == 0
    one, two, three, four = b["steps"]
    assert one["policy"] == "PREFIX" and one["comparison"] is None
    assert one["outcome"]["body"]["measurement"]["absolute_error"] is None
    assert two["policy"] == "TURN" and not two["comparison"]["paired"]
    assert two["comparison"]["net_effect"] is None
    assert three["policy"] == "TURN" and three["comparison"] is None
    assert four["policy"] == "TURN" and four["comparison"]["choice_changed"]
    frame = four["frame"]["body"]
    assert frame["included"]["state"]["body"]["state"]["parents"] == ["x", "d2"]
    assert frame["omitted"]["state"]["body"]["state"]["parents"] == ["d2"]
    assert (
        D(frame["included"]["choice"]["estimate"])
        == (D("2.785") / 110 - D("2.224") / 112) / 2 * 122
    )
    assert D(frame["omitted"]["choice"]["estimate"]) == -D("2.224") / 112 * 122
    assert frame["omitted"]["choice"]["action"] == "CLOSE"
    assert D(four["comparison"]["net_effect"]) == D("4.763")
    assert before == trial.body
    assert b["authority"] == "NONE" and b["independent_improvement"] is None
    assert not b["training_allowed"] and not b["trainable"] and not b["productive_apply_authorized"]


def test_end_book_can_reverse_the_benefit_but_never_the_prediction(trial):
    a = inputs(trial, worker=True)
    b = run(a)
    c = deepcopy(a)
    c["continuation"]["body"]["steps"][-1]["events"] = [previous.event(12, 932, 125)]
    loss = run(c)
    assert b["steps"][:-1] == loss["steps"][:-1]
    good, bad = b["steps"][-1], loss["steps"][-1]
    assert all(good[k] == bad[k] for k in ("before", "frame", "policy", "executions", "after"))
    assert D(good["comparison"]["net_effect"]) == D("4.763")
    assert D(bad["comparison"]["net_effect"]) == D("-5.247")
    assert D(good["comparison"]["error_reduction"]) > 0 > D(bad["comparison"]["error_reduction"])
    assert (
        D(bad["comparison"]["without_equity"])
        == D(good["comparison"]["without_equity"])
        == D("114.894")
    )
    assert trial.body["stage"] == "OBSERVED"


def test_repriced_estimate_without_new_action_has_zero_effect(trial):
    a = inputs(trial)
    a["continuation"]["body"]["steps"][1]["events"] = [previous.event(8, 772, 105)]
    r = run(a)["steps"][-1]["comparison"]
    assert r["paired"] and r["estimate_changed"] and not r["choice_changed"]
    assert r["with_equity"] == r["without_equity"] and D(r["net_effect"]) == 0


def test_no_restart_from_a_closed_first_account(trial):
    a = inputs(trial, net="-0.4")
    r = run(a)
    assert r["status"] == "PAUSED" and r["steps"] == [] and r["first_use"] is None
    assert a["saved"]["body"]["alternatives"]["TURN"]["after"]["position"] == "-1"


def test_control_turn_does_not_replace_closed_candidate(trial):
    r = run(inputs(trial, initial_end=115))
    assert r["status"] == "PAUSED" and r["first_pair"] is None
    assert [s["policy"] for s in r["steps"]] == ["PREFIX", "CLOSE"]
    assert D(r["steps"][-1]["after"]["CLOSE"]["position"]) == 0


def test_position_continues_across_valuations_with_cumulative_fees(trial):
    a = inputs(trial)
    result = run(a)
    last = a["saved"]["body"]["alternatives"]["TURN"]
    for s in result["steps"]:
        assert D(last["terminal"]["position"]) == 0
        assert s["before"]["position"] == last["after"]["position"] != "0"
        assert all(s["before"][k] == last["after"][k] for k in ("fills", "fees", "realized"))
        assert D(s["executions"]["TURN"]["fill"]["quantity"]) == 2
        assert D(s["executions"]["CLOSE"]["fill"]["quantity"]) == 1
        last = dict(
            after=s["after"]["TURN"],
            terminal=s["outcome"]["body"]["alternatives"]["TURN"]["terminal"],
        )


def test_current_target_notional_scales_prior_fraction(trial):
    a = inputs(trial)
    e = a["continuation"]["body"]["steps"][-1]
    e["target"] = "-2"
    e["guards"]["TURN"]["target"] = "-2"
    d = run(a)["steps"][-1]
    assert (
        D(d["frame"]["body"]["included"]["choice"]["estimate"])
        == (D("2.785") / 110 - D("2.224") / 112) / 2 * 244
    )
    assert D(d["executions"]["TURN"]["fill"]["quantity"]) == 3
    assert D(d["comparison"]["net_effect"]) == D("9.526")


@pytest.mark.parametrize(
    "trial,reason",
    [
        ((580, 570), "EXPIRED"),
        ((632, 1100), "EXPIRED"),
        ((1100, 632), "EXPIRED"),
        ((633, 633), "EXPIRED"),
    ],
    indirect=["trial"],
)
def test_expiry_does_not_renew_after_receipt(trial, reason):
    r = run(inputs(trial))
    assert r["status"] == reason
    assert len(r["steps"]) == (
        1 if trial.body["history"][-1]["body"]["expires_ns"] == 633 * NS else 0
    )


@pytest.mark.parametrize(
    "deadline,status,count",
    [(580, "NO_MEASUREMENT", 0), (632, "FUNDING_UNRESOLVED", 0), (692, "FUNDING_UNRESOLVED", 1)],
)
def test_funding(deadline, status, count, trial):
    r = run(inputs(trial, deadline=deadline))
    assert r["status"] == status and len(r["steps"]) == count and r["first_pair"] is None


def delayed(a, when):
    proof = a["proof"]
    body = proof["followup"]["body"]
    body["completed_ns"] = when
    proof.update(followup=sealed(body), trusted_followup=digest(body))
    saved = previous.outcome.measure(**proof)
    a.update(saved=saved, trusted_first=saved["sha256"])
    a["continuation"]["body"]["first"] = saved["sha256"]


@pytest.mark.parametrize("offset,used", [(-1, True), (0, False), (1, False)])
def test_only_strictly_prior_completion_enters_the_state(trial, offset, used):
    a = inputs(trial)
    delayed(a, 710 * NS + offset)
    r = run(a)
    s = r["steps"][1]
    f = s["frame"]["body"]
    assert f["used"] is used
    assert f["included"]["choice"]["n"] == int(used)
    assert f["omitted"]["choice"]["n"] == 0
    assert s["policy"] == ("TURN" if used else "PREFIX")
    assert r["first_use"] == ("d2" if used else "d4")


def test_late_receipt_omits_named_parent_not_last_by_position(trial):
    a = inputs(trial)
    delayed(a, 860 * NS)
    r = run(a)
    f = r["steps"][-1]["frame"]["body"]
    assert f["included"]["state"]["body"]["state"]["parents"] == ["d2", "x"]
    assert f["omitted"]["state"]["body"]["state"]["parents"] == ["d2"]


def test_receipt_collision_has_no_arbitrary_order(trial):
    a = inputs(trial)
    delayed(a, 775 * NS)
    with pytest.raises(ValueError, match="AMBIGUOUS"):
        run(a)


def test_no_fallback_after_first_primary_estimate(trial):
    a = inputs(trial)
    a["continuation"]["body"]["steps"][0]["completed_ns"] = 790 * NS
    r = run(a)
    assert r["status"] == "NO_FORECAST" and len(r["steps"]) == 3
    assert r["steps"][-1]["outcome"] is None and r["steps"][-1]["policy"] == "NO_FORECAST"


@pytest.mark.parametrize(
    "reason", ["TURN", "PROTECTION", "GAP", "LATE", "END", "WAIT", "DEPTH", "MAINTENANCE"]
)
def test_censored_target_does_not_turn_into_zero_profit(trial, reason):
    a = inputs(trial)
    e = a["continuation"]["body"]["steps"][-1]
    if reason in ("TURN", "PROTECTION", "GAP"):
        e["events"][0]["interruption"] = reason
    elif reason in ("WAIT", "END"):
        e["events"] = []
        e["completed_ns"] = (937 if reason == "END" else 931) * NS
    elif reason == "LATE":
        e.update(events=[previous.event(12, 938, 115)], completed_ns=939 * NS)
    elif reason == "DEPTH":
        e["target"] = "-2"
        e["guards"]["TURN"]["target"] = "-2"
        e["events"][0]["market"]["book"]["asks"] = [["116", "1"]]
    else:
        e.update(events=[previous.event(12, 932, 300)])
    r = run(a)
    assert r["status"] == reason
    last = r["steps"][-1]
    assert last["comparison"]["paired"] and last["comparison"]["choice_changed"]
    assert last["comparison"]["net_effect"] is last["comparison"]["error_reduction"] is None
    assert last["outcome"] is None


@pytest.mark.parametrize(
    "field",
    ["input", "first", "observation", "session", "currency", "instrument", "horizon_seconds"],
)
def test_swapped_identity_even_with_new_seal(trial, field):
    a = inputs(trial)
    a["continuation"]["body"][field] = 60.0 if field == "horizon_seconds" else digest("other")
    with pytest.raises(ValueError, match="BINDING"):
        run(a)


@pytest.mark.parametrize(
    "change",
    [
        "reused",
        "missing",
        "wrong_side",
        "old",
        "target",
        "distance",
        "counter",
        "duplicate",
        "trigger",
        "book",
        "receipt",
        "premature",
        "future",
        "label",
        "precision",
        "tail",
        "forged_guard",
        "late_guard",
        "guard_quantity",
    ],
)
def test_resealed_path_does_not_override_source_contract(trial, change):
    a = inputs(trial)
    steps = a["continuation"]["body"]["steps"]
    e = steps[1]
    if change == "reused":
        e["events"][0]["market"]["source"] = steps[0]["exit"]["source"]
    elif change == "missing":
        e["exit"]["sequence"] += 1
    elif change == "wrong_side":
        e["target"] = "1"
    elif change in ("old", "target", "distance", "counter"):
        e[change] = "0"
    elif change == "duplicate":
        e["decision"] = "x"
    elif change == "trigger":
        e["trigger"] = 711
    elif change == "book":
        e["exit"]["book_time"] = 692
    elif change == "receipt":
        e["exit"]["known"] = 712
    elif change == "premature":
        e["completed_ns"] = 772 * NS - 1
    elif change == "future":
        e["completed_ns"] = 1000 * NS + 1
    elif change == "label":
        e["estimate"] = "99"
    elif change == "precision":
        e["exit"]["known"] = 710.0000000001
    elif change == "tail":
        e["events"].append(previous.event(9, 773, 114))
    elif change == "forged_guard":
        e["guards"]["CLOSE"]["decision"] = "other"
    elif change == "late_guard":
        e["guards"]["TURN"]["expires"] = 711.999999999
    else:
        e["guards"]["CLOSE"]["target"] = "-1"
    with pytest.raises(ValueError):
        run(a)


@pytest.mark.parametrize(
    "change",
    ["original", "saved", "journal", "tape", "arm", "terminal", "version", "reader", "learning"],
)
def test_input_chain_and_derived_readback(trial, change):
    a = inputs(trial)
    if change == "original":
        x = a["proof"]["original"]["body"]
        x["forecast"]["expected_net_quote"] = "0.5"
        a["proof"]["original"] = sealed(x)
    elif change == "saved":
        saved = a["saved"]["body"]
        saved["measurement"]["turn_minus_close"] = "999"
        a.update(saved=sealed(saved), trusted_first=digest(saved))
    elif change == "journal":
        a["proof"]["expected"] = trial.body["previous"]
    elif change == "tape":
        a["continuation"]["body"]["steps"][0]["exit"]["mark"] = "101"
    else:
        body = run(a)
        row = body["steps"][-1]
        if change == "arm":
            row["comparison"]["net_effect"] = "0"
        elif change == "terminal":
            row["outcome"]["body"]["measurement"]["turn_minus_close"] = "0"
        elif change == "version":
            row["frame"]["body"]["omitted"]["state"]["body"]["samples"] = []
        elif change == "learning":
            body["learning_a"] = digest("unrelated")
        else:
            body["trainable"] = True
        with pytest.raises(ValueError, match="READBACK"):
            effect.verify(sealed(body), trusted=digest(body), **a)
        return
    with pytest.raises(ValueError):
        effect.replay(**a)


@pytest.mark.parametrize(
    "offset,count,status", [(-1, 3, "INTERRUPTED"), (0, 3, "INTERRUPTED"), (1, 4, "INTERRUPTED")]
)
def test_rollback_knowledge_at_fill_beats_late_report(trial, offset, count, status):
    a = inputs(trial)
    trial.send(
        955,
        "ROLLBACK",
        incident=dict(
            head=trial.body["history"][-1]["sha256"],
            reason="LOSS",
            known_ns=872 * NS + offset,
            evidence=digest("risk"),
        ),
    )
    trial.clock[0] = 1000
    a["proof"].update(rollback=trial.cmd, expected=trial.head)
    r = run(a)
    assert len(r["steps"]) == count and r["status"] == status
    if count == 4:
        assert r["steps"][-1]["comparison"]["net_effect"] is None
    assert trial.body["stage"] == "STOP"


@pytest.mark.parametrize("reason", ["TURN", "CLOSE", "NO_FILL", "BLOCKED", "MAINTENANCE"])
def test_no_pair_without_two_confirmed_fills(trial, reason):
    a = inputs(trial)
    e = a["continuation"]["body"]["steps"][-1]
    if reason in ("TURN", "CLOSE"):
        e["guards"][reason]["allowed"] = False
    elif reason == "NO_FILL":
        e["exit"]["book"]["bids"] = [["121", "1"]]
    elif reason == "MAINTENANCE":
        e["exit"] = previous.market(11, 870, 1)
        e["exit"]["book"]["bids"] = [["1", "5"]]
    else:
        e["target"] = "-20"
        e["guards"]["TURN"]["target"] = "-20"
        e["exit"]["book"]["bids"] = [["121", "21"]]
    r = run(a)
    assert r["status"] == ("BLOCKED" if reason in ("TURN", "CLOSE") else reason)
    assert r["first_pair"] is None
    if len(r["steps"]) == 4:
        assert r["steps"][-1]["comparison"] is None and r["steps"][-1]["outcome"] is None


def test_no_later_observation_remains_open(trial):
    a = inputs(trial)
    a["continuation"]["body"]["steps"] = []
    b = run(a)
    assert b["status"] == "NO_LATER_EXIT" and b["first_use"] is b["first_pair"] is None


def test_drift_in_quote_is_rejected_even_for_same_choice(trial, monkeypatch):
    a = inputs(trial)
    original = effect.loop.feedback.read_choice

    def changed(*args):
        value = original(*args)
        if value["estimate"] is not None:
            value["estimate"] = str(D(value["estimate"]) + D(".001"))
        return value

    monkeypatch.setattr(effect.loop.feedback, "read_choice", changed)
    with pytest.raises(ValueError, match="ESTIMATE"):
        run(a)


def test_tampered_fork_cannot_be_credited(trial, monkeypatch):
    a = inputs(trial)
    compare = effect.loop.feedback.compare

    def changed(old, new, net):
        result = compare(old, new, net)
        if result["paired"] and net is not None:
            result["net_effect"] = "123"
        return result

    monkeypatch.setattr(effect.loop.feedback, "compare", changed)
    with pytest.raises(ValueError, match="ACCOUNT_EFFECT"):
        run(a)


@pytest.mark.parametrize("field", ["action", "freeze"])
def test_choice_must_refer_to_the_model_that_was_read(trial, monkeypatch, field):
    a = inputs(trial)
    original = effect.loop.feedback.read_choice

    def changed(*args):
        value = original(*args)
        if value["estimate"] is not None:
            value[field] = "CLOSE" if field == "action" else digest("other")
        return value

    monkeypatch.setattr(effect.loop.feedback, "read_choice", changed)
    with pytest.raises(ValueError, match="CONSUMPTION"):
        run(a)


def test_controlled_second_process_and_repeat_do_not_advance_the_journal(trial):
    from dataclasses import asdict
    import json
    import subprocess

    a = inputs(trial, worker=True)
    before = trial.body
    report = effect.replay(**a)
    b = deepcopy(a)
    proof = b["proof"]
    proof["root"] = str(proof["root"])
    proof["contract"] = {k: str(v) for k, v in asdict(proof["contract"]).items()}
    code = """
import sys,json
from pathlib import Path
from decimal import Decimal
from src.experiments import double_play_outcome_effect_v1 as effect
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1
a=json.load(sys.stdin)
proof=a["proof"]
proof["root"]=Path(proof["root"])
proof["contract"]=ContractMetadataV1(**{k:v if k in {"symbol","quote_currency","contract_type"} else Decimal(v) for k,v in proof["contract"].items()})
print(effect.replay(**a)["sha256"])
"""
    worker = subprocess.run(
        ["./scripts/pt", "-B", "-c", code],
        input=json.dumps(b),
        text=True,
        capture_output=True,
        timeout=60,
        check=True,
    )
    assert worker.stdout.strip().splitlines()[-1] == report["sha256"]
    assert effect.replay(**a) == report
    assert trial.body == before
