"""Isolated I14 journal. Synthetic trials, authorizations, books and clocks."""

from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal
import pytest

from src.experiments import double_play_economic_loop_v1 as loop
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_first_outcome_v1 as original

NS = 10**9


@pytest.fixture(scope="module")
def bundle():
    return original.bundle.__wrapped__()


@pytest.fixture
def trial(monkeypatch, bundle):
    with contextmanager(original.old.trial.__wrapped__)(monkeypatch, [bundle]) as t:
        yield t


def approved(t, limit="0"):
    permit = t.review()
    permit["expires_ns"] = 1100 * NS
    t.clock[0] = 524
    return dict(
        owner=permit["owner"],
        scope=loop.SCOPE,
        head=t.head,
        permit=permit,
        registration=t.body["proposal"]["body"]["registration"],
        metric=loop.METRIC,
        currency="USD",
        loss_limit=limit,
        basis=digest("test protocol"),
        deadline_ns=1050 * NS,
    )


def start(t, limit="0"):
    order = approved(t, limit)
    request = sealed(order)
    guard = t.guard(524)
    result = loop.start(t.path, request, trusted=request["sha256"], guard=guard)
    assert (
        result["fresh"]
        and not loop.start(t.path, request, trusted=request["sha256"], guard=guard)["fresh"]
    )
    t.head = result["head"]
    assert t.body["stage"] == "TRIAL"
    return request["sha256"]


def after(t, mark=105, **kwargs):
    args = original.setup(t, **kwargs)
    tape = args["followup"]["body"]
    tape["events"][-1] = original.event(mark=mark)
    args.update(followup=sealed(tape), trusted_followup=digest(tape))
    return args


def resume(t):
    assert t.body["stage"] == "STOP"
    with pytest.raises(ValueError, match="STAGE"):
        t.send(625, "RESUME")
    t.send(626, "AUTHORIZE", release=t.release(572))
    t.send(627, "RESUME")
    assert t.body["result"]["status"] == "WAIT_FOR_COOLDOWN"
    t.send(629, "RESUME")
    read = t.read(632)["decision"]
    assert not read["changed"] and read["first"]["action"] == "TURN"
    assert t.body["stage"] == "RESTORED"
    return read


@pytest.mark.parametrize(
    "price,limit,net,action",
    [
        (105, "0", "-2.785", "ROLLBACK_LOSS"),
        (105, "2.785", "-2.785", "REVIEW_NEGATIVE_EFFECT"),
        (115, "0", "7.225", "REQUIRE_INDEPENDENT_REPLICATION"),
    ],
)
def test_net_decision(trial, price, limit, net, action):
    order = start(trial, limit)
    args = after(trial, price)
    old = trial.body["result"]["decision"]
    assert old["changed"] and old["first"]["action"] == "CLOSE"
    result = loop.settle(trial.path, trusted_order=order, proof=args)
    assert result["action"] == action
    assert loop.settle(trial.path, trusted_order=order, proof=args) == result
    ticket = result["receipt"]["body"]
    assert Decimal(ticket["delta"]) == Decimal(net)
    assert ticket["independent_improvement"] is None and not ticket["training_allowed"]
    trial.head = result["head"]
    if action == "ROLLBACK_LOSS":
        assert trial.body["result"]["status"] == "LOSS"
        assert resume(trial)["first"]["arm"] == old["original_arm"]
    else:
        assert trial.body["stage"] == "OBSERVED" and ticket["rollback"] is None


@pytest.mark.parametrize("when", ["prepared", "committed"])
def test_crash_and_retry(trial, when, monkeypatch):
    order = start(trial)
    proof = after(trial)
    submit = loop.journal.submit

    def crash(*args, **kw):
        if when == "committed":
            submit(*args, **kw)
        raise OSError("power interrupted")

    with monkeypatch.context() as mp:
        mp.setattr(loop.journal, "submit", crash)
        with pytest.raises(OSError):
            loop.settle(trial.path, trusted_order=order, proof=proof)
    trial.clock[0] = 623
    result = loop.settle(trial.path, trusted_order=order)
    trial.head = result["head"]
    assert result["action"] == "ROLLBACK_LOSS" and trial.body["stage"] == "STOP"
    assert loop.settle(trial.path, trusted_order=order, proof=proof) == result
    rows = loop.journal.history(trial.path, expected=trial.head)
    assert sum(r["body"]["stage"] == "STOP" for r in rows) == 1


@pytest.mark.parametrize(
    "field,bad",
    [
        ("loss_limit", "-1"),
        ("loss_limit", "NaN"),
        ("currency", "BTC"),
        ("owner", "other"),
        ("metric", "RETURN"),
        ("basis", None),
        ("deadline_ns", 1200 * NS),
        ("scope", "LIVE"),
        ("registration", "unbound"),
    ],
)
def test_invalid_monitor(trial, field, bad):
    order = approved(trial)
    order[field] = bad
    with pytest.raises(ValueError):
        loop.start(trial.path, sealed(order), trusted=digest(order), guard=trial.guard(524))
    assert trial.body["stage"] == "PROPOSED"


def test_no_retrospective_plan(trial):
    trial.switch()
    args = after(trial)
    with pytest.raises(ValueError, match="NO_MONITORED_SWITCH"):
        loop.settle(trial.path, trusted_order="a" * 64, proof=args)
    assert trial.body["stage"] == "OBSERVED"


@pytest.mark.parametrize("observed", [True, False])
def test_missing_outcome_expires_without_credit(trial, observed):
    order = start(trial)
    if observed:
        after(trial)
    trial.clock[0] = 625
    assert loop.settle(trial.path, trusted_order=order)["action"] == "WAIT_FOR_EVIDENCE"
    trial.clock[0] = 1050
    result = loop.settle(trial.path, trusted_order=order)
    assert result["action"] == "DEADLINE" and result["receipt"]["body"]["delta"] is None
    trial.head = result["head"]
    assert trial.body["stage"] == "STOP"


def test_missing_and_changed_end_book(trial):
    order = start(trial)
    args = after(trial)
    bad = deepcopy(args)
    bad["followup"]["body"]["events"][-1] = original.event(mark=115)
    with pytest.raises(ValueError):
        loop.settle(trial.path, trusted_order=order, proof=bad)
    result = loop.settle(trial.path, trusted_order=order, proof=args)
    bad["followup"] = sealed(bad["followup"]["body"])
    bad["trusted_followup"] = bad["followup"]["sha256"]
    with pytest.raises(ValueError, match="EVIDENCE_CHANGED"):
        loop.settle(trial.path, trusted_order=order, proof=bad)
    trial.head = result["head"]
    assert trial.body["stage"] == "STOP"


def test_expiry_after_gain_cannot_extend_trial(trial):
    order = start(trial)
    proof = after(trial, 115)
    assert (
        loop.settle(trial.path, trusted_order=order, proof=proof)["action"]
        == "REQUIRE_INDEPENDENT_REPLICATION"
    )
    trial.clock[0] = 1050
    expired = loop.settle(trial.path, trusted_order=order)
    trial.head = expired["head"]
    assert expired["action"] == "DEADLINE" and trial.body["stage"] == "STOP"
    assert loop.settle(trial.path, trusted_order=order) == expired


def test_false_permit_does_not_reserve_proposal(trial):
    plan = approved(trial)
    bad = deepcopy(plan)
    bad["permit"]["target"] = digest("different")
    with pytest.raises(ValueError, match="PERMIT"):
        loop.start(trial.path, sealed(bad), trusted=digest(bad), guard=trial.guard(524))
    assert loop.start(trial.path, sealed(plan), trusted=digest(plan), guard=trial.guard(524))[
        "fresh"
    ]


def test_resealed_instruction_cannot_execute(trial, monkeypatch):
    order = start(trial)
    proof = after(trial)

    def interrupted(*a, **kw):
        raise OSError()

    with monkeypatch.context() as mp:
        mp.setattr(loop.journal, "submit", interrupted)
        with pytest.raises(OSError):
            loop.settle(trial.path, trusted_order=order, proof=proof)
    with loop._transaction(trial.path) as (db, rows):
        key = rows[-1]["body"]["proposal"]["sha256"]
        bad = loop._get(db, key, "ASSESSMENT")["body"]
        bad["rollback"] = sealed(dict(kind="NEXT", head=digest("stale")))
        db.execute(
            "UPDATE economic_v1 SET packet=? WHERE kind='ASSESSMENT'", (loop.encode(sealed(bad)),)
        )
    with pytest.raises(ValueError, match="ALTERED"):
        loop.settle(trial.path, trusted_order=order)
    assert trial.body["stage"] == "OBSERVED"


@pytest.mark.parametrize(
    "price,delta,step",
    [(115, "4.763", "REQUIRE_RISK_COVERAGE"), (125, "-5.247", "INVESTIGATE_NET_DETERIORATION")],
)
def test_future_effect(trial, monkeypatch, price, delta, step):
    from tests.ops import test_double_play_effect_risk_v1 as rr

    order = start(trial)
    issue = original.orders.issue

    def longer(pair, registration):
        registration["expires_ns"] = 1100 * NS
        return issue(pair, registration)

    monkeypatch.setattr(original.orders, "issue", longer)
    a = rr.inputs(trial)
    rr.steps(a)[-1]["events"] = [original.event(12, 932, price)]

    def replay():
        inputs = rr.pin(a)
        return loop.follow(
            trial.path,
            trusted_order=order,
            **{k: inputs[k] for k in ("proof", "continuation", "trusted_continuation")},
        )

    result = replay()
    assert replay() == result and result["action"] == "NO_NET_GAIN"
    b = result["replay"]["body"]
    assert b["pairs"] == [
        dict(decision="d4", with_result="TURN", without_result="CLOSE", effect=delta)
    ]
    assert b["next_step"] == step and "paired_market" in b["gaps"]
    assert b["independent_improvement"] is None and not b["training_allowed"]
    rr.steps(a)[-1]["events"] = [original.event(12, 932, price + 1)]
    with pytest.raises(ValueError, match="REPLAY_CHANGED"):
        replay()
    assert trial.body["stage"] == "OBSERVED"


def tick(t, now, order_pin=None, **inputs):
    t.clock[0] = now
    event = sealed(dict(head=t.head, inputs=inputs)) if inputs else None
    r = loop.advance(
        t.path,
        expected=t.head,
        event=event,
        trusted=event and event["sha256"],
        trusted_order=order_pin,
    )
    t.head = r["head"]
    return r


def review(t, bundle):
    x = original.old.old.inputs((t.clock, None), 500, "baseline")
    assert (
        tick(t, 521, input=sealed(x), guard=t.guard(521))["decision"]["first"]["action"] == "TURN"
    )
    return tick(t, 522, bundle=bundle)["action"]


def test_rejection_and_no_reuse(trial):
    b = deepcopy(trial.bundles[0])
    check = sealed(dict(b["checks"]["costs"]["body"], status="FAIL"))
    b["checks"]["costs"] = check
    b["anchors"]["checks"]["costs"] = check["sha256"]
    assert review(trial, b) == "KEEP"
    assert trial.body["stage"] == "READY" and trial.body["proposal"] is None
    with pytest.raises(ValueError, match="REUSE"):
        tick(trial, 523, bundle=trial.bundles[0])


def test_automatic_cycle_requires_external_release(trial, monkeypatch):
    t = trial
    assert review(t, t.bundles[0]) == "PROPOSE"
    assert tick(t, 523)["action"] == "WAIT_FOR_SWITCH"
    state = t.body
    permit = dict(
        scope=loop.SCOPE,
        owner=state["owner"],
        proposal=state["proposal"]["sha256"],
        from_head=state["history"][-1]["sha256"],
        target=digest(state["pair"]["body"]["arms"]["candidate"]),
        fallback=loop.journal.ref.FALLBACK,
        issued_ns=523 * NS,
        expires_ns=1100 * NS,
    )
    monkeypatch.setattr(t, "review", lambda: permit)
    order = sealed(approved(t))
    pin = order["sha256"]
    assert tick(t, 524, pin, order=order, guard=t.guard(524))["action"] == "SWITCH"

    def read(now, kind, **kw):
        assert kind == "READ"
        return tick(t, now, pin, guard=t.guard(now), **kw)

    monkeypatch.setattr(t, "send", read)
    proof = after(t)
    old = t.body["result"]["decision"]
    assert old["changed"] and old["first"]["action"] == "CLOSE"
    r = loop.advance(t.path, expected=t.head, trusted_order=pin, evidence=dict(proof=proof))
    t.head = r["head"]
    assert r["action"] == "ROLLBACK_LOSS" and tick(t, 625)["action"] == "WAIT_FOR_AUTHORIZE"
    assert tick(t, 626, release=t.release(572))["action"] == "AUTHORIZED_WAIT"
    assert tick(t, 627, guard=t.guard(627))["action"] == "WAIT_FOR_COOLDOWN"
    assert tick(t, 629, guard=t.guard(629))["action"] == "CLEARANCE_READ"
    x = original.old.old.inputs((t.clock, None), 632, "baseline")
    new = tick(t, 653, input=sealed(x), guard=t.guard(653))["decision"]
    assert new["first"]["arm"] == old["original_arm"] and new["first"]["action"] == "TURN"
    assert t.body["stage"] == "RESTORED" and tick(t, 654)["action"] == "WAIT_FOR_NEXT"


def test_expired_before_read(trial):
    order = start(trial)
    assert tick(trial, 1050, order, input={}, guard=trial.guard(1050))["action"] == "DEADLINE"
    assert trial.body["stage"] == "STOP" and not trial.body["result"]["decision"]


@pytest.mark.parametrize("reason", ["FUNDING_UNRESOLVED", "PROTECTION", "LATE", "WAIT"])
def test_censored_or_incomplete_tape(trial, reason):
    order = start(trial)
    args = after(trial, deadline=612 if reason == "FUNDING_UNRESOLVED" else 650)
    tape = args["followup"]["body"]
    if reason == "WAIT":
        tape["events"].pop()
        tape["completed_ns"] = 611 * NS
    elif reason == "PROTECTION":
        tape["events"][0] = original.event(3, 570, 125)
    elif reason == "LATE":
        tape["events"][-1] = original.event(t=618)
    args.update(followup=sealed(tape), trusted_followup=digest(tape))
    result = loop.settle(trial.path, trusted_order=order, proof=args)
    if reason == "WAIT":
        assert result["action"] == "WAIT_FOR_EVIDENCE" and "receipt" not in result
        assert trial.body["stage"] == "OBSERVED"
    else:
        trial.head = result["head"]
        assert trial.body["stage"] == "STOP" and result["action"] == "UNVERIFIED_OUTCOME"
        receipt = result["receipt"]["body"]
        assert receipt["delta"] is None and receipt["measurement"]["body"]["status"] == reason


@pytest.mark.parametrize("when", ["prepared", "committed"])
def test_process_exit_and_cold_replay(trial, when):
    import subprocess
    import json

    order = start(trial)
    source = loop._snapshot(trial.path, after(trial))
    program = """
import sys,json,os
from pathlib import Path
from src.experiments import double_play_economic_loop_v1 as loop
root,order,proof,when=json.load(sys.stdin)
root=Path(root)
loop.CLOCK.time_ns=lambda:(621 if proof else 624)*10**9
if proof:
    real=loop.journal.submit
    def interrupt(*args,**kwargs):
        if when=="committed":
            real(*args,**kwargs)
        os._exit(73)
    loop.journal.submit=interrupt
    proof=loop._restore(root,proof,621*10**9)
print(json.dumps(loop.settle(root,trusted_order=order,proof=proof)))
"""

    def run(proof):
        return subprocess.run(
            ["./scripts/pt", "-B", "-c", program],
            input=json.dumps([str(trial.path), order, proof, when]),
            capture_output=True,
            timeout=60,
            text=True,
        )

    killed = run(source)
    assert killed.returncode == 73, killed.stderr
    recovered = run(None)
    assert recovered.returncode == 0, recovered.stderr
    result = json.loads(recovered.stdout.splitlines()[-1])
    trial.head = result["head"]
    assert trial.body["stage"] == "STOP" and result["action"] == "ROLLBACK_LOSS"
    assert resume(trial)["first"]["action"] == "TURN"


def test_wait_cannot_rewrite_already_observed_book(trial):
    order = start(trial)
    complete = after(trial)
    opened = deepcopy(complete)
    tape = opened["followup"]["body"]
    tape["events"].pop()
    tape["completed_ns"] = 611 * NS
    opened.update(followup=sealed(tape), trusted_followup=digest(tape))
    assert (
        loop.settle(trial.path, trusted_order=order, proof=opened)["action"] == "WAIT_FOR_EVIDENCE"
    )
    wrong = deepcopy(complete)
    tape = wrong["followup"]["body"]
    tape["events"][0] = original.event(3, 570, 106)
    wrong.update(followup=sealed(tape), trusted_followup=digest(tape))
    with pytest.raises(ValueError, match="PENDING"):
        loop.settle(trial.path, trusted_order=order, proof=wrong)
    assert loop.settle(trial.path, trusted_order=order, proof=complete)["action"] == "ROLLBACK_LOSS"


def test_replay_progresses_across_incomplete_observations(trial, monkeypatch):
    from tests.ops import test_double_play_effect_risk_v1 as rr

    order = start(trial)
    issue = original.orders.issue

    def longer(pair, registration):
        registration["expires_ns"] = 1100 * NS
        return issue(pair, registration)

    monkeypatch.setattr(original.orders, "issue", longer)
    a = rr.inputs(trial)
    prefix = deepcopy(a)
    rr.steps(prefix).pop()
    pending = rr.old.waiting(a)

    def advance(inputs):
        x = rr.pin(inputs)
        event = {k: x[k] for k in ("proof", "continuation", "trusted_continuation")}
        return loop.advance(trial.path, expected=trial.head, trusted_order=order, evidence=event)[
            "replay"
        ]

    first = advance(prefix)
    assert first["body"]["next_step"] == "REQUIRE_PAIRED_OBSERVATION"
    waiting = advance(pending)
    assert waiting["body"]["next_step"] == "WAIT_FOR_EVIDENCE"
    assert waiting["body"]["previous"] == first["sha256"]
    result = advance(a)
    assert result == advance(a) and result["body"]["previous"] == waiting["sha256"]
    assert result["body"]["pairs"][0]["effect"] == "4.763"
    with pytest.raises(ValueError, match="REPLAY_CHANGED"):
        advance(prefix)


def test_shared_capital_changes_effect_and_keeps_limit(monkeypatch):
    from tests.ops import test_double_play_effect_portfolio_v1 as portfolio

    bundle = portfolio.bundle.__wrapped__()
    with contextmanager(original.old.trial.__wrapped__)(monkeypatch, [bundle]) as t:
        order = start(t)
        issue = original.orders.issue

        def longer(pair, registration):
            registration["expires_ns"] = 1100 * NS
            return issue(pair, registration)

        monkeypatch.setattr(original.orders, "issue", longer)
        a = portfolio.inputs(t)

        def advance(**shared):
            inputs = {k: a[k] for k in ("proof", "continuation", "trusted_continuation")}
            return loop.advance(
                t.path, expected=t.head, trusted_order=order, evidence=dict(inputs, shared=shared)
            )

        origin = {k: a[k] for k in ("portfolio", "plan", "trusted_plan")}
        waiting = advance(trusted_head=None, origin=origin)
        assert waiting["shared_report"]["body"]["status"] == "WAIT_SHARED_STATEMENT"
        assert waiting["shared_report"]["body"]["difference"] is None
        peer = portfolio.attest(a)
        args = dict(
            trusted_head=waiting["shared_receipt"]["body"]["head"],
            statement=peer["statement"],
            trusted_statement=peer["trusted_statement"],
        )
        result = advance(**args)
        assert result == advance(**args)
        assert result["position_conflict"] and result["authority"] == "NONE"
        b = result["shared_report"]["body"]
        assert b["status"] == "DIAGNOSTIC_ONLY" and not b["allocation_applied"]
        assert b["difference"]["shared"] == "2.763"
        assert (
            b["difference"]["primary"] == result["replay"]["body"]["pairs"][0]["effect"] == "4.763"
        )
        assert Decimal(b["difference"]["interaction"]) == -2
        assert t.body["stage"] == "OBSERVED"
