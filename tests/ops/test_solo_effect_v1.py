"""Private ranked calendars, test signers and synthetic markets. No service or transport."""

from dataclasses import replace
import pytest

from scripts.ops.solo_paper_v1 import effect as e
from tests.ops import test_solo_decision_v1 as z

a, c, d = z.a, z.c, z.d
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def scenario(root, mp, *, candidate=True, automatic=False):
    original = a.samples

    def samples(lane, index, direction=1):
        if lane == 2 and candidate:
            index = [2, 0, 3][index]
        return original(lane, index, direction)

    mp.setattr(a, "samples", samples)
    y = z.scenario(root, mp, count=36)
    case = y.case
    start = y.clock.now
    source = e.roles.fingerprint(case.training_roster)
    y.tapes = {}
    decisions = {}
    y.received = []
    y.target = y.x.root / ("effect-" + a.digest([case.result, 2]))

    def entry(number, phase, index, key=None, count=36):
        folder = root / ("entry-" + str(number))
        folder.mkdir(mode=0o700)
        with mp.context() as patch:
            patch.setattr(c.ranked.originals, "OBSERVED_UNIX", float(start + 360 * number))
            if key:
                schedule = c.schedule()
                schedule["comparison"][0] = key
                patch.setattr(c, "schedule", lambda: schedule)
            _, name, profile, tape = c.ranked_entry(
                folder, patch, 2, False, 1, phase, index=index, count=count
            )
        return name, profile, tape

    for i in range(4):
        if i:
            name, profile, tape = entry(i, "comparison" if i < 2 else "replication", i % 2)
        else:
            name, profile, tape = case.session, y.profile, y.tape
        y.clock.now = start + 360 * i
        roster = dict(
            case.roster,
            starts=y.clock.now,
            expires=y.clock.now + 300,
            plan=d.plan(source, case.preview, case.result, name),
        )

        def snapshot(roster=roster):
            return e.roles.Snapshot(
                e.roles.fingerprint(roster),
                roster["revision"],
                roster["plan"],
                roster["programs"],
                int(y.clock.now),
            )

        current = replace(case, session=name, roster=roster, snapshot=snapshot)
        values = e.Tape(profile, tuple(tape[:6]), tuple(tape[6:]))

        decisions[name] = current, values

    def next_case(name):
        current, _ = decisions[name]
        y.clock.now = current.roster["starts"]
        return current

    def opening(name):
        values = decisions[name][1]
        y.clock.now = int(values.prefix[-1].booked) + 1
        return values.profile, values.prefix

    def later(name, pin):
        values = decisions[name][1]
        path = y.x.root / ("decision-" + a.digest(name)) / "decision.json"
        assert a.checked(path, pin)["decision"]["availability"]["session"] == name
        y.clock.now = int(values.later[-1].booked) + 1
        return values.later

    def authorize(pins):
        y.reviews = tuple(
            e.Reviewed(current.roster, pin, tape)
            for (current, tape), pin in zip(decisions.values(), pins, strict=True)
        )
        y.calls.clear()
        active = dict(
            case.roster,
            starts=y.clock.now,
            expires=start + 3000,
            plan=e.plan(source, case.preview, case.result, case.session, y.reviews),
        )
        y.active = e.roles.fingerprint(active)

        def state():
            return e.roles.Snapshot(
                y.active, active["revision"], active["plan"], active["programs"], int(y.clock.now)
            )

        y.effect = e.Effect(
            case.training_roster,
            case.preview,
            case.result,
            case.session,
            active,
            state,
            case.mandate_sign,
            case.producer_sign,
            case.reviewer_sign,
        )
        return y.effect

    y.names = {}
    for i, label in enumerate(e.adoption.CALENDAR, 4):
        key = e.reservation(case.result, case.session, label)
        n = 2 if label == "readback" else 36
        name, profile, tape = entry(i, "comparison", 0, key, n)
        y.names[label] = name
        y.tapes[name] = e.Tape(profile, tuple(tape[:6]), tuple(tape[6:]))

    def get(name):
        y.received.append(name)
        tape = y.tapes[name]
        y.clock.now = max(y.clock.now, int((tape.prefix + tape.later)[-1].booked) + 1)
        return tape

    y.receive = get
    first = next_case(case.session)
    steps = dict(next_case=next_case, entry=opening, followup=later)
    if automatic:
        y.pin = e.after_decisions(first, **steps, authorize=authorize, receive=get)
    else:
        reviews = e.collect(first, **steps)
        authorize(tuple(r.pin for r in reviews))
        assert reviews == y.reviews
    return y


def read(y, pin):
    result = a.checked(y.target / "result.json", pin)["value"]
    verdict = a.checked(y.target / "choice.json", result["choice"])["value"]
    assert result["reader"]["model"] == verdict["selected"]
    assert verdict["outcome"] == result["outcome"]
    assert result["authority"] == "NONE" and result["training_target"] is False
    return verdict, result["reader"]


def test_keep(tmp_path, monkeypatch):
    y = scenario(tmp_path, monkeypatch, automatic=True)
    pin = y.pin
    verdict, reader = read(y, pin)
    assert verdict["outcome"] == "KEEP_IN_TEST"
    assert reader["choice"] == "ENTER" and reader["gross"] > 0
    assert y.received == list(y.names.values())
    proposal = d.files.read_v1(y.target / "proposal.json")["value"]
    assert proposal["proposal_only"] and not verdict["phase"]["reasons"]
    for phase in [*proposal["phases"].values(), verdict["phase"]]:
        assert len(phase["included"]) == 2 and not phase["reasons"]
        assert all(s["above_minimum"] for s in phase["stats"].values())
    for row in [*proposal["sessions"].values(), *verdict["sessions"].values()]:
        assert row["measurement"]["status"] == "MEASURED"
        assert row["arms"]["after"]["fills"] == 2
        assert a.D(row["arms"]["after"]["net"]) > 0
        assert row["arms"]["before"]["fills"] == row["arms"]["wait"]["fills"] == 0
    snapshot = z.u.w.chain.snapshot(y.x.root)
    assert e.run(z.cold(y.effect), y.reviews, y.receive) == pin
    assert z.u.w.chain.snapshot(y.x.root) == snapshot


def test_rollback_without_mandate(tmp_path, monkeypatch):
    y = scenario(tmp_path, monkeypatch, candidate=False)
    with pytest.raises(ValueError, match="EFFECT_PROFILE"):
        e.run(y.effect, y.reviews[::-1], pytest.fail)
    with pytest.raises(ValueError, match="WITHDRAWN"):
        e.run(
            replace(y.effect, snapshot=lambda: replace(y.effect.snapshot(), active_pin="")),
            y.reviews,
            pytest.fail,
        )
    assert not y.target.exists()
    pin = e.run(y.effect, y.reviews, y.receive)
    verdict, reader = read(y, pin)
    assert verdict["outcome"] == "ROLLBACK" and verdict["skipped"] == list(e.adoption.PAIRS)
    assert reader["choice"] == "ENTER" and reader["gross"] > 0
    assert y.received == [y.names["readback"]]
    assert not (y.target / "mandate.json").exists()
    proposal = a.checked(y.target / "proposal.json", verdict["binding"])["value"]
    assert not proposal["proposal_only"]
    for phase in proposal["phases"].values():
        assert "before:MARGIN" in phase["reasons"] and "wait:MARGIN" in phase["reasons"]
    last = y.reviews[-1]
    altered = replace(last, tape=replace(last.tape, later=last.tape.later[:-1]))
    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        e.run(z.cold(y.effect), (*y.reviews[:-1], altered), pytest.fail)
    (y.target / "history.json").unlink()
    with pytest.raises(ValueError, match="EFFECT_GAP"):
        e.run(z.cold(y.effect), y.reviews, pytest.fail)
    assert not (y.target / "history.json").exists()


def test_interrupted_trial_stops_early(tmp_path, monkeypatch):
    y = scenario(tmp_path, monkeypatch)
    first = y.names["trial-1"]
    y.tapes[first] = replace(y.tapes[first], later=())
    pin = e.run(y.effect, y.reviews, y.receive)
    verdict, reader = read(y, pin)
    assert verdict["outcome"] == "ROLLBACK" and verdict["skipped"] == ["trial-2"]
    assert y.received == [first, y.names["readback"]]
    assert reader["choice"] == "WAIT" and reader["gross"] < 0
    row = verdict["sessions"]["trial-1"]["arms"]["after"]
    assert row["net"] is None and row["fills"] == 1
    assert row["problems"] == ["UNMEASURED", "OPEN"]
    assert not (y.target / "trial-2.json").exists()
    (y.target / (verdict["binding"] + ".revoked")).touch()
    with pytest.raises(ValueError, match="REVOKED"):
        e.run(z.cold(y.effect), y.reviews, pytest.fail)


def test_unusable_horizon_and_invalid_window(tmp_path, monkeypatch):
    folder, note, profile, samples, anchors, _ = c.scenario(tmp_path, monkeypatch, 5, near=True)
    plan, before, after, _, revoked = e.archive.read_pair(folder, note["result"], anchors=anchors)
    tape = e.Tape(profile, tuple(samples), ())
    name = note["session"]
    for lower, upper in [
        (samples[0].market.market_event_unix, note["expires"]),
        (note["available"], samples[-2].booked),
    ]:
        with pytest.raises(ValueError, match="EFFECT_WINDOW"):
            e._check_tape(plan, name, tape, lower, upper)
    with pytest.raises(ValueError, match="NO_READER"):
        e._probe(plan, name, tape, before)
    result = e._pair(plan, (before, after), note, tape, revoked)
    assert result["measurement"]["reason"] == "NO_FORECAST"
    assert result["arms"]["after"]["problems"] == ["UNMEASURED", "BLOCKED"]
    assert e.adoption.stop_trial(plan, result["arms"])
    with pytest.raises(ValueError, match="TRIAL_ORDER"):
        e.adoption.verdict_for(plan, {}, "", {"trial-2": result})


def test_unprofitable_repeat_overrules_success():
    plan = dict(max_drawdown="1", uncertainty="1", minimum_delta="0", quote="USDT")
    order = dict(previous="old", candidate="new", quote="USDT")

    def session(net):
        def arm(value):
            return dict(net=value, drawdown="0", forecasts=1, problems=[])

        return dict(arms=dict(before=arm("0"), after=arm(net), wait=arm("0")))

    trials = {"trial-1": session("1"), "trial-2": session("-1")}
    verdict = e.adoption.verdict_for(plan, order, "mandate", trials)
    assert verdict["outcome"] == "ROLLBACK" and verdict["selected"] == "old"
    assert verdict["phase"]["included"] == list(trials)
    assert verdict["phase"]["reasons"] == ["before:MARGIN", "wait:MARGIN"]


def test_calendar_rejects_repeated_decision(tmp_path, monkeypatch):
    y = z.scenario(tmp_path, monkeypatch)
    seen = []

    def later(name, pin):
        assert (
            a.checked(y.target / "decision.json", pin)["decision"]["availability"]["session"]
            == name
        )
        seen.append(name)
        return ()

    with pytest.raises(ValueError, match="EFFECT_HANDOVER"):
        e.after_decisions(
            y.case,
            next_case=lambda _: y.case,
            entry=lambda name: z.receive(y, name),
            followup=later,
            authorize=pytest.fail,
            receive=pytest.fail,
        )
    assert seen == [y.case.session]
    assert not list(y.x.root.glob("effect-*"))
