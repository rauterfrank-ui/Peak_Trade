"""One real Paper decision reader with private ranked inputs, synthetic markets and test keys."""

from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from scripts.ops.solo_paper_v1 import decision as d
from tests.ops import test_paper_comparison_v1 as c, test_solo_training_v1 as u

a = u.a
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def scenario(
    tmp_path, mp, lane=2, direction=1, phase="comparison", near=False, count=6, *, automatic=False
):
    revision, name, profile, tape = c.ranked_entry(
        tmp_path, mp, lane, near, direction, phase, count=count
    )
    clock = NS(now=a.fixture.C1)
    mp.setattr(a, "START", clock.now - 86400)
    root = tmp_path / "development"
    root.mkdir(mode=0o700)
    u.isolated(root, mp)
    _, keys, refs = a.build(
        root, mp, revision=revision, market=tape[0].market, side="BUY" if direction == 1 else "SELL"
    )
    x = u.training(root, refs, keys)

    def configure(result):
        assert result["status"] == "DEVELOPMENT_READY"
        mp.setattr(a.time, "time", lambda: clock.now)
        original = x.case.roster
        source = d.roles.fingerprint(original)
        pin = a.digest(result)
        roster = dict(
            original,
            plan=d.plan(source, x.current["pin"], pin, name),
            starts=clock.now,
            expires=clock.now + 300,
        )
        active = d.roles.fingerprint(roster)
        y = NS(
            x=x,
            clock=clock,
            profile=profile,
            tape=tape,
            result=result,
            keys=keys,
            calls=[],
            active=active,
            target=root / ("decision-" + a.digest(name)),
            output=x.folder / ("lane-" + str(lane)),
        )

        def snapshot():
            return d.roles.Snapshot(
                y.active, revision, roster["plan"], roster["programs"], int(clock.now)
            )

        def signer(role):
            def sign(subject):
                assert subject["role"] == role and subject["authority"] == "NONE"
                y.calls.append((subject["schema"], role))
                return a._signed(subject, keys[role])

            return sign

        y.case = d.Decision(
            original,
            x.current["pin"],
            pin,
            name,
            roster,
            snapshot,
            signer("mandate"),
            signer("producer"),
            signer("reviewer"),
        )
        return y

    if automatic:
        state = []

        def authorize(pin):
            y = configure(a.checked(x.done, pin))
            state.append(y)
            return y.case

        pin = d.after_review(
            x.case,
            x.current,
            authorize=authorize,
            receive=lambda session: receive(state[0], session),
        )
        (y,) = state
        y.decision = pin
        return y
    return configure(u.trigger(x))


def receive(y, name):
    assert name == y.profile["session_id"]
    assert (y.target / "availability.json").exists()
    y.clock.now = int(y.tape[-1].booked) + 1
    return y.profile, y.tape


def cold(case):
    return replace(
        case, mandate_sign=pytest.fail, producer_sign=pytest.fail, reviewer_sign=pytest.fail
    )


@pytest.mark.parametrize("lane,direction,phase", [(2, 1, "comparison"), (5, -1, "replication")])
def test_decision(tmp_path, monkeypatch, lane, direction, phase):
    y = scenario(tmp_path, monkeypatch, lane, direction, phase, automatic=True)
    before = u.w.chain.snapshot(y.x.folder)
    pin = y.decision
    decision = a.checked(y.target / "decision.json", pin)["decision"]
    assert decision["authority"] == "NONE" and decision["automatic_followup"] is False
    assert decision["availability"]["result"] == y.result["pairs"][str(lane)]
    pair = a.checked(y.output / "result.json", decision["availability"]["result"])
    assert decision["versions"] == pair["versions"]
    assert decision["contrast"]["first_forecast_change"] == 1
    assert decision["contrast"]["first_action_change"]["index"] == 2
    for i, arm in enumerate(("before", "after")):
        prediction = decision["trace"][-1]["predictions"][arm]
        assert prediction["model"] == pair["versions"][i]
        assert prediction["gross"] == pair["estimates"][i]["gross"]
        assert prediction["expected_net_quote"] == prediction["gross"] * float(
            prediction["notional_quote"]
        ) - float(prediction["cost_quote"])
        assert prediction["choice"] == ("ENTER" if not i else "WAIT")
    arms = decision["arms"]
    assert arms["before"]["action"][1:3] == [
        "FIRST_FILL_BOOKED",
        "BUY" if direction == 1 else "SELL",
    ]
    assert arms["after"]["action"] == arms["wait"]["action"]
    assert arms["after"]["account"] == arms["wait"]["account"] != arms["before"]["account"]
    assert y.calls == [
        (schema, role)
        for schema, first in (
            ("paper.pair_available.v1", "mandate"),
            ("solo.pair_ready.v1", "mandate"),
            ("paper.pair_inputs.v1", "producer"),
            ("solo.paper_decision.v1", "producer"),
        )
        for role in (first, "reviewer")
    ]
    snapshot = u.w.chain.snapshot(y.target)
    assert d.run(cold(y.case), lambda name: receive(y, name)) == pin
    assert u.w.chain.snapshot(y.target) == snapshot
    assert u.w.chain.snapshot(y.x.folder) == before


def test_scope_and_missing_model(tmp_path, monkeypatch):
    y = scenario(tmp_path, monkeypatch)
    case = y.case
    with d.originals.verify_existing(), pytest.raises(ValueError, match="SOLO_DECISION"):
        d.prepare(case)
    with pytest.raises(ValueError, match="DECISION_PROFILE"):
        d.prepare(replace(case, session=y.x.trust["batch"]["key"]))
    with pytest.raises(ValueError, match="DECISION_PROFILE"):
        d.prepare(replace(case, roster=dict(case.roster, owner="7" * 64)))
    with pytest.raises(ValueError, match="FINAL_ONLY"):
        d.after_review(
            replace(y.x.case, successor={}), y.x.current, authorize=pytest.fail, receive=pytest.fail
        )
    with d.maintenance.locked(), pytest.raises(BlockingIOError):
        d.prepare(case)
    y.clock.now = case.roster["expires"]
    with pytest.raises(ValueError, match="SOLO_TIME"):
        d.prepare(case)
    y.clock.now = case.roster["starts"]
    marker = y.x.folder / (case.result + ".revoked")
    marker.touch()
    with pytest.raises(ValueError, match="REVOKED"):
        d.run(case, pytest.fail)
    marker.unlink()
    # Even loss in the other lane invalidates the combined development result.
    other = y.x.folder / "lane-5"
    pair = a.checked(other / "result.json", y.result["pairs"]["5"])
    lost = other / (pair["versions"][-1] + ".model")
    lost.unlink()
    with pytest.raises(FileNotFoundError):
        d.run(case, pytest.fail)
    assert not lost.exists() and not y.target.exists() and not y.calls


def test_time_and_recovery(tmp_path, monkeypatch):
    y = scenario(tmp_path, monkeypatch, 5, near=True)
    pin = d.prepare(y.case)
    with pytest.raises(ValueError, match="DECISION_WINDOW"):
        d.consume(y.case, pin, y.profile, y.tape)
    profile, tape = receive(y, y.case.session)
    with pytest.raises(ValueError, match="PROFILE"):
        d.consume(y.case, pin, dict(profile, session_id="other"), tape)
    assert len(y.calls) == 4

    def interrupt(subject):
        assert subject["schema"] == "solo.paper_decision.v1"
        raise InterruptedError

    def produce(subject):
        if subject["schema"] == "solo.paper_decision.v1":
            interrupt(subject)
        return y.case.producer_sign(subject)

    with pytest.raises(InterruptedError):
        d.consume(replace(y.case, producer_sign=produce), pin, profile, tape)
    assert (y.target / "inputs.json").exists() and not (y.target / "decision.json").exists()
    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        d.consume(cold(y.case), pin, profile, tape[:-1])
    receipt = d.consume(y.case, pin, profile, tape)
    assert len(y.calls) == 8
    decision = a.checked(y.target / "decision.json", receipt)["decision"]
    assert not decision["contrast"]["first_action_change"]
    assert all(not row["predictions"] for row in decision["trace"])
    assert decision["arms"]["after"]["comparison"]["blocked"] == [
        "HORIZON_CROSSES_FUNDING_OR_EXPIRY"
    ]
    (y.target / "inputs.json").unlink()
    with pytest.raises(ValueError, match="DECISION_GAP"):
        d.consume(cold(y.case), pin, profile, tape)
    assert not (y.target / "inputs.json").exists()


def test_withdrawal_and_wrong_approval(tmp_path, monkeypatch):
    y = scenario(tmp_path, monkeypatch)

    def wrong(subject):
        return y.case.mandate_sign(dict(subject, result="0" * 64))

    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        d.prepare(replace(y.case, mandate_sign=wrong))
    assert not list(y.target.iterdir())
    pin = d.prepare(y.case)

    def withdrawn(subject):
        y.active = None
        return y.case.reviewer_sign(subject)

    with pytest.raises(ValueError, match="WITHDRAWN"):
        d.consume(replace(y.case, reviewer_sign=withdrawn), pin, *receive(y, y.case.session))
    assert not (y.target / "inputs.json").exists()
    assert not (y.target / "decision.json").exists()
    y.active = d.roles.fingerprint(y.case.roster)
    ready = a.checked(y.target / "availability.json", pin)
    (y.output / (a.digest(ready["note"]) + ".revoked")).touch()
    with pytest.raises(ValueError, match="REVOKED"):
        d.consume(cold(y.case), pin, y.profile, y.tape)


def test_result_is_accepted_by_measurement(tmp_path, monkeypatch):
    y = scenario(tmp_path, monkeypatch, count=36)
    prefix, later = y.tape[:6], y.tape[6:]
    y.tape = prefix
    pin = d.run(y.case, lambda name: receive(y, name))
    decision = a.checked(y.target / "decision.json", pin)["decision"]
    ready = d.files.read_v1(y.target / "availability.json")
    evidence = d.files.read_v1(y.target / "inputs.json")
    note = ready["note"]
    keys = y.case.roster["keys"]
    # A shorter prefix need not produce a forecast, even with both models available.
    incomplete = c.compare(y.output, note, y.profile, prefix[:1], keys, y.keys)
    assert not incomplete["trace"][0]["predictions"]
    assert d.comparison._decision_key(incomplete)
    with pytest.raises(ValueError, match="PREDECESSOR"):
        d.comparison._opportunity(dict(schema="other"), None, None)

    def measure():
        return d.comparison.measure(
            y.output,
            note,
            y.profile,
            prefix,
            later,
            original=decision,
            anchors=keys,
            signatures=ready["signatures"],
            evidence_signatures=evidence["signatures"],
            followup_signatures=a.sign(
                y.keys, d.comparison.followup_evidence(decision, later), ("producer", "reviewer")
            ),
        )

    outcome = measure()
    assert outcome["status"] == "MEASURED" and outcome["training_target"] is False
    assert outcome["inputs"]["decision"] == a.digest(decision)
    for i, arm in enumerate(("before", "after")):
        assert outcome["sources"][arm]["model"] == decision["versions"][i]
    # Isolate the deadline check with an otherwise intact, verified continuation.
    market = later[-3].market
    deadline = type(market).trade_deadline.fget
    monkeypatch.setattr(
        type(market), "trade_deadline", property(lambda m: deadline(m) - (1 if m is market else 0))
    )
    result = measure()
    assert result["reason"] == "FUNDING_OR_EXPIRY_UNRESOLVED" and result["scores"] is None


def test_changed_ready_time_and_decision(tmp_path, monkeypatch):
    y = scenario(tmp_path, monkeypatch)

    def slow(subject):
        y.clock.now += 1
        return y.case.reviewer_sign(subject)

    pin = d.prepare(replace(y.case, reviewer_sign=slow))
    ready = y.target / "availability.json"
    original = a.checked(ready, pin)
    saved = ready.read_bytes()
    ready.unlink()
    changed = dict(original, ready=original["note"]["available"])
    assert changed != original
    a.retain(ready, changed)
    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        d.prepare(cold(y.case))
    ready.write_bytes(saved)
    profile, tape = receive(y, y.case.session)
    with pytest.raises(ValueError, match="DECISION_LINK"):
        d.consume(cold(y.case), "b" * 64, profile, tape)
    result = d.consume(y.case, pin, profile, tape)
    path = y.target / "decision.json"
    packet = a.checked(path, result)
    path.unlink()
    packet["decision"]["arms"]["after"]["action"][1] = "FIRST_FILL_BOOKED"
    wrong = a.retain(path, packet)
    with pytest.raises(ValueError, match="DECISION_DRIFT"):
        d.consume(cold(y.case), pin, profile, tape)
    assert a.checked(path, wrong) == packet


def test_wrong_population_and_incomplete_training(tmp_path, monkeypatch):
    y = scenario(tmp_path, monkeypatch)

    def retarget(session, pin):
        case = y.case
        plan = d.plan(d.roles.fingerprint(case.training_roster), case.preview, pin, session)
        roster = dict(case.roster, plan=plan)
        state = replace(case.snapshot(), active_pin=d.roles.fingerprint(roster), plan=plan)
        return replace(case, session=session, result=pin, roster=roster, snapshot=lambda: state)

    entry = y.x.trust["candidates"]["2"][0]
    plan = a.checked(y.output / "plan.json", entry["plan"])
    with pytest.raises(ValueError, match="DECISION_SESSION"):
        d.prepare(retarget(plan["development"][0], y.case.result))
    y.x.done.unlink()
    key = a.retain(y.x.done, dict(y.result, status="FORECAST_READY"))
    with pytest.raises(ValueError, match="DEVELOPMENT_RESULT"):
        d.prepare(retarget(y.case.session, key))
    assert not y.calls and not y.target.exists()
