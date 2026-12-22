"""Real I33 journal and Step 26 accounting, synthetic clocks, books and guard evidence."""

from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal as D

import pytest

from src.experiments import double_play_first_outcome_v1 as outcome
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_comparison_lock_v1 as orders
from tests.ops import test_double_play_test_recovery_v1 as old
from tests.ops.test_double_play_paper_pair_v1 import CONTRACT

NS = 10**9


@pytest.fixture(scope="module")
def bundle():
    with pytest.MonkeyPatch.context() as patch:
        return old.source(patch, old.proof.__wrapped__(), 100)


@pytest.fixture
def trial(monkeypatch, bundle):
    with contextmanager(old.trial.__wrapped__)(monkeypatch, [bundle]) as t:
        t.switch()
        yield t


def market(n, t, mark, qty="5"):
    return dict(
        sequence=n,
        source=digest(["book", n]),
        mark=str(mark),
        book_time=t,
        known=t,
        book=dict(bids=[[str(mark - 1), qty]], asks=[[str(mark + 1), qty]]),
    )


def event(n=4, t=612, mark=105):
    return dict(market=market(n, t, mark), interruption=None)


def setup(t, *, net="-0.4", deadline=650, short=False, alter=None, registered=True, worker=False):
    issue = orders.issue

    def planned(pair, r):
        if registered:
            r["plan"] = outcome.plan(r["pair"], r["approval"], r["data"])
        return issue(pair, r)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(orders, "issue", planned)
        x = t.candidate_input(530)
    packet = x["case"]["packet"]
    packet["funding_deadline"] = deadline
    x["forecast"].update(packet=orders.lock.owner.digest(packet), expected_net_quote=net)
    prior = "-1" if short else "1"
    target = "1" if short else "-1"
    guards = {}
    for role in ("OPEN", "TURN", "CLOSE"):
        guards[role] = dict(
            source=digest(["risk", role]),
            decision="OPEN" if role == "OPEN" else "x",
            position="0" if role == "OPEN" else prior,
            target={"OPEN": prior, "TURN": target, "CLOSE": "0"}[role],
            known=545 if role == "OPEN" else 550,
            expires=546 if role == "OPEN" else 552,
            allowed=True,
        )
    source = outcome.guard_source(
        x["case"],
        x["load"]["sha256"],
        guards=guards,
        opening=market(1, 545, 100),
        opened_at=546,
        exit_book=market(2, 550, 110),
        old=prior,
        target=target,
        distance="15",
        counter="16",
    )
    x["guard"]["known"] = 550 * NS
    if alter:
        alter(source["body"], x)
        source = sealed(source["body"])
    x["guard"]["source"] = source["sha256"]
    original = sealed(x)
    if worker:
        cmd = sealed(dict(head=t.head, kind="READ", input=original, guard=t.guard(551)))
        out = old.worker(t, 551, cmd)
        t.head = out["head"]
    else:
        out = t.send(551, "READ", input=original)
    assert out["decision"] and t.body["stage"] == "OBSERVED"
    terms = t.bundles[0]["study"]["body"]["spec"]["terms"]
    tape = dict(
        observation=t.head,
        input=original["sha256"],
        session="test-530",
        decision="x",
        instrument="TEST",
        currency="USD",
        events=[event(3, 570, 108), event()],
        completed_ns=620 * NS,
    )
    t.clock[0] = 621
    return dict(
        root=t.path,
        expected=t.head,
        observation=t.head,
        original=original,
        source=source,
        contract=CONTRACT,
        profile=terms["profile"],
        costs=terms["costs"],
        followup=sealed(tape),
        trusted_followup=digest(tape),
        as_of_ns=621 * NS,
    )


def retry(args):
    a = deepcopy(args)
    tape = a["followup"]["body"]
    a.update(followup=sealed(tape), trusted_followup=digest(tape))
    return outcome.measure(**a)["body"]


@pytest.mark.parametrize(
    "net,action,effect",
    [("-0.4", "CLOSE", "-2.785"), ("0", "CLOSE", "-2.785"), ("0.4", "TURN", "0")],
)
def test_cash_reconciliation_and_learning_reference(trial, net, action, effect):
    args = setup(trial, net=net)
    before = trial.body
    saved = outcome.measure(**args)
    r = outcome.verify(saved, trusted=saved["sha256"], **args)
    assert r["action"] == action and r["baseline"] == "TURN"
    assert r["status"] == "MEASURED" and r["currency"] == "USD"
    assert r["source"] == before["result"]["decision"]["candidate_source"]
    assert r["learning_a"] == before["result"]["learning_a"]["sha256"]
    assert r["target_ns"] == 612 * NS and r["fill_ns"] == 552 * NS
    m = r["measurement"]
    assert D(m["turn_minus_close"]) == D("2.785")
    assert D(m["fee_difference"]) == D(".215")
    assert D(m["absolute_error"]) == abs(D(net) - D("2.785"))
    assert D(m["candidate_minus_baseline"]) == D(effect)
    assert D(m["baseline_terminal"]) == D("110.575")
    assert D(m["candidate_terminal"]) == D("110.575") + D(effect)
    assert before == trial.body and r["quality"] == "UNRESOLVED" and r["authority"] == "NONE"
    assert not r["training_allowed"] and not r["trainable"] and not r["productive_apply_authorized"]
    assert r["independent_improvement"] is None and r["order_effect"] == "NONE"


def test_consume_after_worker_restart_and_after_read_permission_expired(trial):
    args = setup(trial, worker=True)
    tape = args["followup"]["body"]
    tape["events"][-1]["market"]["known"] = 619
    r = retry(args)
    assert r["book_ns"] == 612 * NS and r["received_ns"] == 619 * NS and r["known_ns"] == 620 * NS
    assert args["original"]["body"]["load"]["body"]["expires_ns"] < r["known_ns"]
    assert trial.body["stage"] == "OBSERVED" and r["status"] == "MEASURED"


def test_identical_choice_opposite_outcomes_first_book_only(trial):
    args = setup(trial)
    first = retry(args)
    tape = args["followup"]["body"]
    tape["events"][-1] = event(mark=115)
    tape["events"].append(event(5, 613, 105))
    second = retry(args)
    assert first["source"] == second["source"] and first["learning_a"] == second["learning_a"]
    assert second["action"] == first["action"] == "CLOSE"
    assert D(second["measurement"]["turn_minus_close"]) == D("-7.225")
    assert D(second["measurement"]["candidate_minus_baseline"]) == D("7.225")
    assert first["quality"] == second["quality"] == "UNRESOLVED"


def test_original_short_and_multilevel_execution(trial):
    def two_levels(p, x):
        p["exit"]["book"]["asks"] = [["111", "1"], ["112", "1"]]

    args = setup(trial, short=True, alter=two_levels)
    r = retry(args)
    turn, close = (r["alternatives"][k] for k in ("TURN", "CLOSE"))
    assert turn["execution"]["levels"] == [["111", "1"], ["112", "1"]]
    assert close["execution"]["levels"] == [["111", "1"]]
    assert D(turn["after"]["position"]) == 1 and D(close["after"]["position"]) == 0
    assert D(r["measurement"]["turn_minus_close"]) == D("104") - D("112") - D(".216")
    assert D(r["measurement"]["candidate_minus_baseline"]) == D("8.216")


@pytest.mark.parametrize(
    "deadline,expected",
    [(580, "FUNDING_UNRESOLVED"), (612, "FUNDING_UNRESOLVED"), (612.000000001, "MEASURED")],
)
def test_original_funding_cut_and_one_nanosecond(trial, deadline, expected):
    r = retry(setup(trial, deadline=deadline))
    assert r["status"] == expected
    assert (r["measurement"] is None) == (expected != "MEASURED")


@pytest.mark.parametrize(
    "at,status",
    [(611.999999999, "END"), (612, "MEASURED"), (617, "MEASURED"), (617.000000001, "LATE")],
)
def test_endpoint_is_measured_from_fill_not_forecast(trial, at, status):
    args = setup(trial)
    args["followup"]["body"]["events"][-1] = event(t=at)
    r = retry(args)
    assert r["status"] == status
    assert (r["known_ns"] is None) == (r["measurement"] is None) == (status != "MEASURED")


@pytest.mark.parametrize("reason", ["TURN", "PROTECTION", "GAP", "WAIT", "END", "LATE", "ADVERSE"])
def test_censoring_never_creates_a_zero_return(trial, reason):
    args = setup(trial)
    tape = args["followup"]["body"]
    if reason in ("TURN", "PROTECTION", "GAP"):
        tape["events"][0]["interruption"] = reason
    elif reason in ("WAIT", "END"):
        tape["events"].pop()
        if reason == "WAIT":
            tape["completed_ns"] = 611 * NS
    elif reason == "LATE":
        tape["events"][-1] = event(t=618)
    elif reason == "ADVERSE":
        tape["events"][0] = event(3, 570, 125)
    r = retry(args)
    assert r["status"] == ("PROTECTION" if reason == "ADVERSE" else reason)
    assert r["measurement"] is r["known_ns"] is None


@pytest.mark.parametrize("role", ["OPEN", "TURN", "CLOSE"])
def test_specific_protection_refusal_beats_common_allow(trial, role):
    args = setup(trial, alter=lambda p, x: p["guards"][role].update(allowed=False))
    r = retry(args)
    assert r["status"] == "BLOCKED" and r["measurement"] is None


@pytest.mark.parametrize(
    "which,status",
    [("open", "NO_FILL"), ("turn", "NO_FILL"), ("capital", "BLOCKED"), ("expired", "EXPIRED")],
)
def test_no_execution_no_economic_credit(trial, which, status):
    def change(p, x):
        if which == "open":
            p.update(old="6")
            p["guards"]["OPEN"].update(target="6")
            for role in ["TURN", "CLOSE"]:
                p["guards"][role]["position"] = "6"
        elif which == "turn":
            p["exit"]["book"]["bids"] = [["109", "1"]]
        elif which == "expired":
            x["guard"]["expires"] = 552 * NS - 1
        else:
            p.update(target="-12")
            p["guards"]["TURN"]["target"] = "-12"
            p["exit"]["book"]["bids"] = [["109", "20"]]

    r = retry(setup(trial, alter=change))
    assert r["status"] == status and r["measurement"] is None


def test_reversal_requires_depth_for_the_terminal_reduction(trial):
    def twice(p, x):
        p["target"] = "-2"
        p["guards"]["TURN"]["target"] = "-2"

    args = setup(trial, alter=twice)
    args["followup"]["body"]["events"][-1]["market"]["book"]["asks"] = [["106", "1"]]
    r = retry(args)
    assert r["status"] == "DEPTH" and r["measurement"] is None


def test_rollback_before_goal_and_stale_parent(trial):
    args = setup(trial)
    trial.stop()
    trial.clock[0] = 621
    with pytest.raises(ValueError, match="HEAD"):
        retry(args)
    args["expected"] = trial.head
    r = retry(args)
    assert r["status"] == "INTERRUPTED" and r["measurement"] is None
    assert trial.body["stage"] == "STOP"


def test_rollback_after_measurement_preserves_original_readback(trial):
    args = setup(trial)
    saved = outcome.measure(**args)
    trial.stop(570)
    trial.clock[0] = 625
    args.update(as_of_ns=625 * NS, expected=trial.head, rollback=trial.cmd)
    assert outcome.verify(saved, trusted=saved["sha256"], **args) == saved["body"]
    assert trial.body["stage"] == "STOP"


@pytest.mark.parametrize(
    "key", ["observation", "input", "session", "instrument", "decision", "currency"]
)
def test_swapped_provenance_even_if_resealed(trial, key):
    args = setup(trial)
    args["followup"]["body"][key] = digest("other")
    with pytest.raises(ValueError, match="TAPE"):
        retry(args)


@pytest.mark.parametrize(
    "key",
    [
        "load",
        "case",
        "target",
        "distance",
        "counter",
        "duplicate",
        "clock",
        "guard",
        "position",
        "expiry",
    ],
)
def test_invalid_prefix_already_bound_before_read(trial, key):
    def alter(p, x):
        if key in ("load", "case"):
            p[key] = digest("other")
        elif key in ("target", "distance", "counter"):
            p[key] = "0"
        elif key == "duplicate":
            p["exit"]["source"] = p["opening"]["source"]
        elif key == "clock":
            p["opened_at"] = 551
        elif key == "guard":
            p["guards"]["TURN"]["known"] = 551
        elif key == "position":
            p["guards"]["TURN"]["position"] = "2"
        else:
            p["guards"]["CLOSE"]["expires"] = 551

    args = setup(trial, alter=alter)
    with pytest.raises(ValueError, match="PREFIX|QUANTITY|PROTECTION"):
        retry(args)


@pytest.mark.parametrize(
    "attack",
    [
        "duplicate",
        "missing",
        "future",
        "reordered",
        "before_fill",
        "receipt",
        "nan",
        "cross",
        "extra",
        "tick",
        "time",
        "unknown",
        "bool",
    ],
)
def test_invalid_tape(trial, attack):
    args = setup(trial)
    tape = args["followup"]["body"]
    a, b = [e["market"] for e in tape["events"]]
    if attack == "duplicate":
        b["source"] = a["source"]
    elif attack == "missing":
        b["sequence"] += 1
    elif attack == "future":
        b["known"] = 621
    elif attack == "reordered":
        b["book_time"] = 569
    elif attack == "before_fill":
        a["book_time"] = 551
    elif attack == "receipt":
        b["known"] = 611
    elif attack == "nan":
        b["mark"] = "NaN"
    elif attack == "cross":
        b["book"]["bids"][0][0] = "107"
    elif attack == "extra":
        tape["profit"] = "9"
    elif attack == "tick":
        b["book"]["bids"][0][0] = "103.5"
    elif attack == "time":
        args["as_of_ns"] = 622 * NS
    elif attack == "unknown":
        args["as_of_ns"] = 620 * NS - 1
    else:
        b["sequence"] = True
    with pytest.raises(ValueError):
        retry(args)


@pytest.mark.parametrize(
    "attack",
    [
        "order",
        "source",
        "followup",
        "observation",
        "profile",
        "contract",
        "costs",
        "plan",
        "readback",
    ],
)
def test_original_seals_and_no_retroactive_registration(trial, attack):
    from dataclasses import replace

    args = setup(trial, registered=attack != "plan")
    if attack == "order":
        body = args["original"]["body"]
        body["forecast"]["expected_net_quote"] = "3"
        args["original"] = sealed(body)
    elif attack == "source":
        args["source"]["body"]["target"] = "-2"
        args["source"] = sealed(args["source"]["body"])
    elif attack == "followup":
        args["trusted_followup"] = digest("different")
    elif attack == "observation":
        args["observation"] = trial.body["previous"]
    elif attack == "contract":
        args["contract"] = replace(CONTRACT, contract_size=D(10))
    elif attack == "profile":
        args["profile"]["capital"] = "1000"
    elif attack == "costs":
        args["costs"]["taker"] = "0"
    elif attack == "readback":
        r = retry(args)
        r["measurement"]["candidate_minus_baseline"] = "42"
        with pytest.raises(ValueError, match="READBACK"):
            outcome.verify(sealed(r), trusted=digest(r), **args)
        return
    with pytest.raises(ValueError):
        outcome.measure(**args)


def test_invalid_tail_cannot_hide_earlier_alternative(trial):
    args = setup(trial)
    args["followup"]["body"]["events"].append(event(5, 611, 95))
    with pytest.raises(ValueError, match="SEQUENCE"):
        retry(args)


def test_intervening_margin_failure_blocks_end_value_even_after_recovery(trial):
    args = setup(trial, alter=lambda p, x: p.update(counter="300", distance="300"))
    args["followup"]["body"]["events"][0] = event(3, 570, 250)
    r = retry(args)
    assert r["status"] == "MAINTENANCE" and r["measurement"] is None


@pytest.mark.parametrize("price", [215, 250])
def test_unconfirmed_end_no_margin_release(trial, price):
    args = setup(trial)
    args["followup"]["body"]["events"][-1] = event(mark=price)
    r = retry(args)
    assert r["status"] == "MAINTENANCE" and r["measurement"] is None
    assert "valuation" not in r["alternatives"]["TURN"]


def test_inconsistent_fill_economics_rejected(trial, monkeypatch):
    args = setup(trial)
    snapshot = outcome.paper.snapshot

    def changed(account):
        r = snapshot(account)
        if r["fills"] == 3:
            r["fees"] = "0"
        return r

    monkeypatch.setattr(outcome.paper, "snapshot", changed)
    with pytest.raises(ValueError, match="RECONCILIATION"):
        retry(args)


def test_legacy_observation_has_no_retroactive_market_proof(trial):
    x = trial.candidate_input(530)
    original = sealed(x)
    out = trial.send(551, "READ", input=original)
    assert out["decision"]["first"]["action"] == "CLOSE"
    with pytest.raises(ValueError, match="I34_PLAN"):
        outcome.measure(
            trial.path,
            expected=trial.head,
            observation=trial.head,
            original=original,
            source=None,
            contract=CONTRACT,
            profile={},
            costs={},
            followup=None,
            trusted_followup=None,
            as_of_ns=621 * NS,
        )


@pytest.mark.parametrize(
    "offset,status", [(-1, "INTERRUPTED"), (0, "INTERRUPTED"), (1, "MEASURED")]
)
def test_incident_known_before_end_reported_later(trial, offset, status):
    args = setup(trial)
    trial.send(
        623,
        "ROLLBACK",
        incident=dict(
            head=trial.body["history"][-1]["sha256"],
            reason="LOSS",
            evidence=digest("loss"),
            known_ns=612 * NS + offset,
        ),
    )
    args.update(as_of_ns=623 * NS, expected=trial.head)
    assert retry(args)["status"] == "INTERRUPTED"
    args["rollback"] = trial.cmd
    r = retry(args)
    assert r["status"] == status
    assert (r["measurement"] is None) == (status != "MEASURED")
    wrong = deepcopy(trial.cmd["body"])
    wrong["incident"]["known_ns"] += 1
    args["rollback"] = sealed(wrong)
    with pytest.raises(ValueError, match="SEAL"):
        retry(args)


@pytest.mark.parametrize("mark,delta", [(115, "7.225"), (105, "-2.785")])
def test_followup_bound_loss_restores_next_read(monkeypatch, bundle, mark, delta):
    """Inject a relative loss in the disposable rehearsal, with separate recovery approval."""
    with contextmanager(old.trial.__wrapped__)(monkeypatch, [bundle]) as t:
        permit = t.review()
        assert t.body["proposal"]["body"]["action"] == "PROPOSE"
        original = t.body["history"][-1]
        assert original["body"]["first"]["action"] == "TURN"
        # This fixture's permit covers the full follow-up. No expiry-triggered fallback.
        permit["expires_ns"] = 680 * NS
        t.send(524, "SWITCH", permit=permit)
        args = setup(t)
        read = t.body["result"]["decision"]
        assert read["changed"] and read["first"]["action"] == "CLOSE"
        tape = args["followup"]["body"]
        tape["events"][-1] = event(mark=mark)
        args.update(followup=sealed(tape), trusted_followup=digest(tape))
        saved = outcome.measure(**args)
        r = outcome.verify(saved, trusted=saved["sha256"], **args)
        assert r["status"] == "MEASURED" and r["authority"] == "NONE"
        assert not r["training_allowed"] and r["independent_improvement"] is None
        effect = D(r["measurement"]["candidate_minus_baseline"])
        assert effect == D(delta)
        if effect >= 0:
            assert t.body["stage"] == "OBSERVED"
            return
        # The test supplies the incident. A single pair confers no authority.
        incident = dict(
            head=t.body["history"][-1]["sha256"],
            reason="LOSS",
            evidence=saved["sha256"],
            known_ns=621 * NS,
        )
        t.send(623, "ROLLBACK", incident=incident)
        assert t.body["stage"] == "STOP" and t.body["history"][-1]["body"]["blocked"]
        assert t.body["history"][-1]["body"]["restored"] == original["sha256"]
        args.update(expected=t.head, rollback=t.cmd, as_of_ns=624 * NS)
        t.clock[0] = 624
        assert outcome.verify(saved, trusted=saved["sha256"], **args) == r
        with pytest.raises(ValueError, match="STAGE"):
            t.send(625, "RESUME")
        t.send(626, "AUTHORIZE", release=t.release(572))
        t.send(627, "RESUME")
        assert t.body["result"]["status"] == "WAIT_FOR_COOLDOWN"
        t.send(629, "RESUME")
        y = t.read(632)["decision"]
        assert t.body["stage"] == "RESTORED" and not y["changed"]
        assert y["first"]["action"] == "TURN"
        assert y["first"]["arm"] == original["body"]["first"]["arm"] == read["original_arm"]
