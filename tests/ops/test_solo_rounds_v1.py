"""Non-operating ranked Paper generations with synthetic points and disposable role keys."""

from dataclasses import replace
from decimal import Decimal
import pytest

from scripts.ops.solo_paper_v1 import rounds as r
from tests.ops import test_solo_effect_v1 as v

a, c, e = v.a, v.c, v.e
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def scenario(root, mp, count=2):
    y = v.scenario(root, mp)
    first = y.names["trial-1"]
    y.tapes[first] = replace(y.tapes[first], later=())
    start = y.case.roster["starts"]
    expiry = start + (9 * count + 9) * 360
    y.effect = replace(y.effect, roster=dict(y.effect.roster, expires=expiry))
    y.active = r.roles.fingerprint(y.effect.roster)
    y.directory = y.target / "rounds"
    y.inputs = {}
    y.requested = []
    y.approval = None
    y.cutoffs = tuple(start + (8 + 9 * i) * 360 for i in range(count))

    def authorize(pin):
        if not y.approval:
            roster = dict(y.effect.roster, starts=y.clock.now, plan=r.plan(pin, y.cutoffs))
            y.approval = r.Series(
                roster,
                y.cutoffs,
                lambda: replace(
                    y.effect.snapshot(), active_pin=r.roles.fingerprint(roster), plan=roster["plan"]
                ),
                y.effect.mandate_sign,
                y.effect.producer_sign,
                y.effect.reviewer_sign,
            )
        return y.approval

    def opening(name):
        y.requested.append(name)
        if name not in y.inputs:
            record = e.files.read_v1(y.directory / "000000.json")["value"]
            ((number, label),) = [
                (i, k)
                for i, sched in enumerate(record["sessions"], 1)
                for k, n in sched.items()
                if n == name
            ]
            key = r.reservation(y.approval.roster["plan"], number, label)
            schedule = c.schedule()
            schedule["comparison"][0] = key
            order = list(record["sessions"][number - 1])
            phases = [
                "development",
                "comparison-0",
                "comparison-1",
                "replication-0",
                "replication-1",
                *e.adoption.CALENDAR,
            ]
            assert set(phases) == set(order)
            at = start + (7 + (number - 1) * 9 + phases.index(label)) * 360
            folder = root / name
            folder.mkdir(mode=0o700)
            with mp.context() as patch:
                patch.setattr(c.ranked.originals, "OBSERVED_UNIX", float(at))
                patch.setattr(c.ranked.originals, "SOURCE_EVENT", str((at - 1) * 1000))
                patch.setattr(c, "schedule", lambda: schedule)
                if label == "development":
                    capture = c.ranked.markets._observations

                    def prices(step, *args, **kw):
                        if step >= 6:
                            kw["price"] = Decimal(".038" if number == 1 else ".030")
                        return capture(step, *args, **kw)

                    patch.setattr(c.ranked.markets, "_observations", prices)
                _, actual, profile, rows = c.ranked_entry(
                    folder, patch, 2, False, 1, "comparison", count=2 if label == "readback" else 36
                )
            assert actual == name
            n = 2 if label in ("development", "readback") else 6
            y.inputs[name] = e.Tape(profile, tuple(rows[:n]), tuple(rows[n:]))
        tape = y.inputs[name]
        y.clock.now = max(y.clock.now, int(tape.prefix[-1].booked) + 1)
        return tape.profile, tape.prefix

    def later(name, pin):
        row = sorted(y.directory.glob("*.json"))
        assert any(
            e.files.read_v1(path)["body"]["stage"] == "decision"
            and a.digest(e.files.read_v1(path)) == pin
            for path in reversed(row)
        )
        points = y.inputs[name].later
        y.clock.now = max(y.clock.now, int(points[-1].booked) + 1)
        return points

    y.args = dict(authorize=authorize, entry=opening, followup=later)
    return y


def run(y):
    return r.run(y.effect, y.reviews, y.receive, **y.args)


def packets(y, stage):
    return [
        p["value"]
        for path in sorted(y.directory.glob("*.json"))
        if (p := e.files.read_v1(path))["body"]["stage"] == stage
    ]


def test_three_rounds(tmp_path, monkeypatch):
    y = scenario(tmp_path, monkeypatch, count=3)
    pin = run(y)
    result = a.checked(sorted(y.directory.glob("*.json"))[-1], pin)["value"]
    assert result["authority"] == "NONE" and result["automatic_followup"] is False
    keep, rollback, third = result["results"]
    assert keep["outcome"] == "KEEP_IN_TEST"
    assert rollback["outcome"] == "ROLLBACK"
    assert keep["candidate"] == rollback["previous"] == result["selected"]
    assert rollback["reader"]["model"] == result["selected"]
    assert keep["previous"] != result["selected"] != rollback["candidate"]
    assert third["previous"] == keep["candidate"] and third["outcome"] == "ROLLBACK"
    assert third["reader"]["model"] == keep["candidate"]
    assert len(set(y.requested)) == len(y.requested) == 20
    models = packets(y, "models")
    observations = packets(y, "observation")
    assert len(models) == len(observations) == 3
    assert [m["change"]["before_count"] for m in models] == [2, 3, 3]
    assert [m["change"]["after_count"] for m in models] == [3, 4, 4]
    assert [p["reader"]["model"] for p in observations] == [
        keep["previous"],
        keep["candidate"],
        keep["candidate"],
    ]
    chosen = e.files.load(y.directory / (keep["candidate"] + ".model"), keep["candidate"])
    assert chosen["versions"][-1]["gross"] == keep["reader"]["gross"] > 0
    assert observations[0]["reader"]["gross"] < 0
    for i, record in enumerate(models):
        before, after = [
            e.files.load(y.directory / (record[k] + ".model"), record[k])
            for k in ("reference", "candidate")
        ]
        assert after["versions"][-1]["parent"] == before["version"]
        assert after["rows"][:-1] == before["rows"]
        assert after["rows"][-1] == observations[i]["original"]["row"]
        assert all(row["known"] < y.cutoffs[i] for row in after["rows"])
        if i:
            assert before["sessions"] == chosen["sessions"]
            assert before["versions"][-1]["gross"] == chosen["versions"][-1]["gross"]
            assert (
                before["versions"][-1]["standard_error"] == chosen["versions"][-1]["standard_error"]
            )
    assert models[1]["change"]["session"] not in after["sessions"]
    assert len(packets(y, "mandate")) == 1
    assert len(packets(y, "proposal")) == 3


def test_replay_and_unfinished_trial(tmp_path, monkeypatch):
    y = scenario(tmp_path, monkeypatch, count=1)
    later = y.args["followup"]

    def incomplete(name, pin):
        if name == packets(y, "series")[0]["sessions"][0]["trial-1"]:
            return ()
        return later(name, pin)

    y.args["followup"] = incomplete
    pin = run(y)
    (choice,) = packets(y, "choice")
    assert choice["outcome"] == "ROLLBACK" and choice["skipped"] == ["trial-2"]
    assert choice["sessions"]["trial-1"]["arms"]["after"]["net"] is None
    (outcome,) = packets(y, "result")
    assert outcome["reader"]["model"] == outcome["previous"]
    before = v.z.u.w.chain.snapshot(y.x.root)
    y.effect = v.z.cold(y.effect)
    y.approval = v.z.cold(y.approval)
    assert run(y) == pin
    assert v.z.u.w.chain.snapshot(y.x.root) == before
    (y.target / "result.json").unlink()
    with pytest.raises(ValueError, match="EFFECT_GAP"):
        run(y)
    assert not (y.target / "result.json").exists()


@pytest.mark.parametrize("cutoffs", [(), (0,), (-1,), (2, 2), (4, 2), (True,), [4], (1.0,)])
def test_bad_calendar(cutoffs):
    with pytest.raises(ValueError, match="ROUND_PLAN"):
        r.plan("a" * 64, cutoffs)


def test_training_requires_first_mature_point(tmp_path, monkeypatch):
    _, name, profile, rows = c.ranked_entry(
        tmp_path, monkeypatch, 2, False, 1, "comparison", count=36
    )
    slot = rows[0].market.slot
    target = e.files.register(
        slot.instrument_id, slot.native_id, "BUY", 1, rows[0].reviewed - 10, rows[-1].booked + 1, 5
    )
    design = dict(target=target, development=[name])
    tape = e.Tape(profile, tuple(rows[:2]), tuple(rows[2:]))
    receipt, timing = r._observation(design, name, tape)
    index = timing["observation"]["index"] + 1
    assert receipt["row"]["known"] == rows[index].reviewed
    assert rows[index + 1].reviewed <= timing["latest"]
    with pytest.raises(ValueError, match="ROUND_POLL_GAP"):
        r._observation(design, name, replace(tape, later=tuple(rows[2:index] + rows[index + 1 :])))
    with pytest.raises(ValueError, match="ROUND_UNMEASURED"):
        r._observation(design, name, replace(tape, later=()))
    with pytest.raises(ValueError, match="SPLIT"):
        r._observation(dict(design, target=dict(target, holdout=rows[-1].booked)), name, tape)


@pytest.fixture
def journal(tmp_path):
    from types import SimpleNamespace
    from tests.ops import test_offline_solo_roles_v1 as roles

    secret = {k: roles.SigningKey.generate() for k in roles.ROLES}
    roster = roles.make_record(
        {k: bytes(v.verify_key).hex() for k, v in secret.items()}, {k: a.digest(k) for k in secret}
    )
    state = roles.current(roster)
    seed = SimpleNamespace(target=tmp_path, at=100, pin="a" * 64, revoked=[], wall=110)
    seed.guard = lambda: seed.wall

    def sign(body):
        return a._signed(body, secret[body["role"]])

    case = r.Series(roster, (150,), lambda: state, sign, sign, sign)

    def reopen(order=case):
        return r._Journal(seed, order, *r.roles.validated(order.roster))

    return seed, case, reopen


def test_chain_rejects_gaps_and_changed_input(journal):
    _, case, open_log = journal
    log = open_log()
    initial = log.seal("series", dict(n=1), "mandate")
    log.seal("round", dict(n=1), "mandate")
    cold = v.z.cold(case)
    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        open_log(cold).seal("series", dict(n=2), "mandate")
    assert open_log(cold).seal("series", dict(n=1), "mandate") == initial
    first = log.root / "000000.json"
    first.unlink()
    with pytest.raises(ValueError, match="ROUND_GAP"):
        open_log(cold).seal("series", dict(n=1), "mandate")
    assert not first.exists()


@pytest.mark.parametrize("reason", ["WITHDRAWN", "ROUND_CLOCK", "ROUND_CHANGED"])
def test_stop_before_next_signature(journal, reason):
    seed, case, open_log = journal
    log = open_log()
    log.seal("series", dict(n=1), "mandate")
    if reason == "WITHDRAWN":
        log = open_log(replace(case, snapshot=lambda: replace(case.snapshot(), active_pin=None)))
    elif reason == "ROUND_CLOCK":
        seed.wall -= 1
    else:
        (log.root / "000000.json").write_text("{}")
    with pytest.raises(ValueError, match=reason):
        log.guard()
    assert not (log.root / "000001.json").exists()


def test_invalid_reviewer_cannot_commit(journal):
    _, case, open_log = journal
    log = open_log(replace(case, reviewer_sign=lambda _: {}))
    with pytest.raises(ValueError, match="SIGNATURE_UNPROVEN"):
        log.seal("series", dict(n=1), "mandate")
    assert not list(log.root.iterdir())
