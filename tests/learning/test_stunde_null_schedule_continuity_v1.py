"""Private temporary copies, synthetic clocks, no network, operator or service access."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
import pytest
from nacl.signing import SigningKey

from scripts.ops import offline_schedule_continuity_v1 as subject
from tests.learning.test_stunde_null_schedule_readiness_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    day as day,
    n1_path_reservation as n1_path_reservation,
    series as series,
    inbox as inbox,
    provision as provision,
    draft as draft,
    observer,
)

s, ctx, NS = subject.s, subject.ready.ctx, subject.NS
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def later(t, offset):
    plan = deepcopy(t.plan)
    delta = offset * s.DAY
    key = str(int(t.key) + delta)
    plan["series"]["first_open_ns"] = int(key)
    spec = plan["study"]
    for table, names in [
        (plan["windows"], ("first_close", "search_at", "second_close")),
        (spec["windows"], ("start", "end")),
    ]:
        table[key] = table.pop(t.key)
        for k in names:
            table[key][k] = ctx._iso(ctx._at(table[key][k]) + delta)
    for k in ("records", "register"):
        path = t.folder.parent / (k + key)
        path.mkdir(mode=0o700)
        spec[k] = str(path)
    native = t.chosen["native"]
    rows = spec["journal"]["funding"]
    rows[key] = rows.pop(t.key)
    opening = ctx._at(spec["windows"][key]["start"]) - s.MIN
    rows[key][native]["anchor"] = ctx._iso(opening)
    spec["qualification"]["days"] = {key: {native: observer.prior.rule_for(native, opening // NS)}}
    observer.configure(spec)
    return plan


@pytest.fixture
def pair(draft, monkeypatch):
    t = draft
    # These synthetic days exercise coordination in isolation. They have no owner approval.
    t.verify_originals = subject.qualification.verify
    monkeypatch.setattr(
        subject.qualification,
        "verify",
        lambda plan, entry, keeper, **kw: s.dg(entry["preview"]["sha256"]),
    )
    t.office, t.vault = (t.folder.parent / name for name in ("office", "vault"))
    for path in t.office, t.vault:
        path.mkdir(mode=0o700)
    t.keys = {role: SigningKey.generate() for role in ("author", "witness")}
    for row in t.spec["journal"]["keys"].values():
        row.update({role: bytes(key.verify_key).hex() for role, key in t.keys.items()})
    t.other = t.folder.parent / "later"
    t.second = later(t, 1)
    t.revision = t.plan["series"]["revision"]
    t.approval = subject.watch.execution.host.LocalApproval("fixture", "synthetic")
    t.chosen.update(
        revision=t.revision,
        lane="LANE_3",
        authority="NONE",
        round=2,
        selections=dict(LANE_3=s.dg(3)),
        ranking=s.dg("rank"),
        universe=s.dg("universe"),
    )
    snapshot = observer.prior.selected_units(t, monkeypatch)
    owner = observer.prep.market.owner
    monkeypatch.setattr(
        owner,
        "load_and_validate_universe_snapshot_v1",
        lambda *a, **kw: SimpleNamespace(ok=True, snapshot=snapshot),
    )
    pick = SimpleNamespace(
        state="SELECTED_ACTIVE",
        instrument_id=t.chosen["instrument"],
        venue_native_id=t.chosen["native"],
        integrity_digest=s.dg(3),
        ranking_integrity_digest=t.chosen["ranking"],
        selection_id=s.dg("selection"),
        ranking_snapshot_id=s.dg("snapshot"),
    )
    monkeypatch.setattr(
        owner,
        "load_and_validate_selection_v1",
        lambda *a, **kw: SimpleNamespace(ok=True, selection=pick),
    )

    def produce(root, revision, q, guard):
        assert revision == t.revision
        if t.host._get(t.key + "/manifest") is not None:
            assert q == t.chosen
        else:
            assert q is None
        guard()
        root.mkdir()
        t.count.append(root)
        return dict(t.chosen)

    monkeypatch.setattr(subject.supply.market, "produce", produce)
    monkeypatch.setattr(subject.supply.market, "read_first", lambda *a: dict(t.chosen))

    def forbidden(*args, **kwargs):
        pytest.fail("unplanned effect")

    monkeypatch.setattr(observer.prep, "HTTPSConnection", forbidden)
    monkeypatch.setattr(subject.watch.intake, "github", forbidden)

    def propose():
        entries = [
            (root, s.sealed(plan), s.dg(plan))
            for root, plan in ((t.folder, t.plan), (t.other, t.second))
        ]
        return subject.propose(t.office, t.vault, entries, revision=t.revision, operator="fixture")

    t.propose = propose
    t.packet = propose()
    t.p, t.q = (r["preview"]["body"] for r in t.packet["body"]["days"])
    t.retained = {}

    def keep(key, pin):
        assert t.retained.setdefault(key, pin) == pin

    t.keeper = SimpleNamespace(lookup=t.retained.get, keep=keep)
    t.host = subject.Programme(
        t.office, t.vault, t.packet["sha256"], lambda: t.a.day.stop, t.keeper
    )
    t.start = lambda: subject.register(
        t.packet,
        trusted=t.host.trusted,
        revision=t.revision,
        approval=t.approval,
        veto=t.host.veto,
        keeper=t.keeper,
    )
    t.step = lambda: t.host.poll("supervisor", approval=t.approval)["body"]["days"]
    t.sign = lambda role: lambda k, b: t.keys[role].sign(b).signature.hex()
    return t


def test_book_two(pair):
    t = pair
    assert not t.count
    t.start()
    assert not t.count
    t.clock.now = max(t.clock.now, t.p["start_ns"] / NS + 1)
    first, second = t.step()
    assert first["status"] in ("WAIT_SIGNAL", "WAIT_CALENDAR"), first
    assert second["status"] == "SCHEDULED"
    assert len(t.count) == 1
    t.clock.now = max(t.clock.now + 2, t.q["start_ns"] / NS + 1)
    first, second = t.step()
    assert first["status"] == "WAIT_SIGNAL", first
    assert second["status"] in ("WAIT_SIGNAL", "WAIT_CALENDAR"), second
    assert len(t.count) == 2
    t.clock.now += 2
    first, second = t.step()
    assert first["status"] == second["status"] == "WAIT_SIGNAL"
    assert not t.reads and len(t.count) == 2
    assert not t.host._occupied(t.host._plan(), int(t.key))
    for role in ("author", "witness"):
        response = t.host.poll(role, sign=t.sign(role))
        assert [row["status"] for row in response["body"]["days"]] == ["WAIT_POINT"] * 2


def begin(t):
    t.start()
    t.clock.now = max(t.clock.now, t.p["start_ns"] / NS + 1)
    first, second = t.step()
    assert first["status"] in ("WAIT_SIGNAL", "WAIT_CALENDAR"), first
    return first, second


def test_independent_first_point(pair, monkeypatch):
    t = pair
    begin(t)
    point = next(iter(observer.prior.single.schedule(t.rule)))
    t.opening = t.p["lock_before_ns"] // NS
    observer.prior.install_pages(t, monkeypatch, point)

    def poll(role):
        [row] = replace(t.host).poll(role, sign=t.sign(role), opening=int(t.key))["body"]["days"]
        return row

    assert poll("witness")["status"] == "WAIT_CONFIRMATION"
    author = poll("author")
    assert author["status"] == "WAIT_CONFIRMATION", author
    monkeypatch.setattr(
        observer.prep, "HTTPSConnection", lambda *a, **kw: pytest.fail("reacquired")
    )
    assert poll("witness")["status"] == "OBSERVED"
    assert poll("author")["status"] == "OBSERVED"
    t.clock.now = point[-1] + 121
    assert poll("author")["reason"].endswith("SINGLE_MISSED")


def test_capacity_across_copies(pair, monkeypatch):
    import sqlite3
    from contextlib import closing

    t = pair
    begin(t)
    t.clock.now = t.q["start_ns"] / NS + 2
    t.step()
    t.clock.now += 2
    assert all(x["status"] == "WAIT_SIGNAL" for x in t.step())
    base = subject.signals._layout(t.other / "copy")[0]
    db = s.journal.Journal(base / "receiver")
    assert db.db.is_relative_to(t.office.parent)
    with closing(sqlite3.connect(db.db)) as con:
        for state in ("QUEUED", "PREPARING", "STARTING", "UNCERTAIN"):
            con.execute("DELETE FROM jobs")
            con.execute(
                "INSERT INTO jobs VALUES (1,1,'held','SHADOW',7200,?,NULL,NULL,1)", (state,)
            )
            con.commit()
            t.clock.now = t.p["due_ns"] / NS + 1
            first, second = t.step()
            assert first["status"] == "WAIT_CAPACITY", first
            assert second["status"] == "WAIT_SIGNAL", second
            assert not t.reads
        con.execute("DELETE FROM jobs")
        con.commit()
    assert not t.host._occupied(t.host._plan(), int(t.key))
    t.clock.now = t.q["due_ns"] / NS - 1
    first, second = t.step()
    assert first["status"] == "MISSED_SIGNAL", first
    assert second["status"] == "WAIT_SIGNAL"
    assert first["report"] and t.step()[0] == first
    with pytest.raises(ValueError, match="DUTY_UNMEASURED"):
        t.host.readback(int(t.key))


def prefix(t, monkeypatch):
    import json

    prior = observer.prior
    t.bound = s.read_v1(t.folder / "source/manifest.json")["study"]
    [(previous, t.window)] = t.bound["days"].items()
    monkeypatch.setattr(prior.previous.prev.lab.evidence, "NOW", t.opening - 60)
    t.clock.now = t.opening - 29
    prior.previous.pages(
        t.chosen["native"],
        t.opening * NS,
        monkeypatch,
        lambda seconds: setattr(t.clock, "now", t.clock.now + seconds),
    )
    connection = observer.prep.HTTPSConnection
    old = connection.request

    def announced(self, method, uri):
        old(self, method, uri)
        if "funding-rate?" in uri:
            data = json.loads(self.raw)
            data["data"][0]["nextFundingTime"] = str((t.opening + 150) * 1000)
            self.raw = json.dumps(data).encode()

    monkeypatch.setattr(connection, "request", announced)
    return previous


def test_external_roles_to_consumer(pair, monkeypatch):
    # This boundary test supplies the synthetic parent of the study, not a real 08b.
    from pathlib import Path

    t = pair
    begin(t)
    prior = observer.prior
    t.opening = t.p["lock_before_ns"] // NS

    def poll(role):
        [row] = replace(t.host).poll(role, sign=t.sign(role), opening=int(t.key))["body"]["days"]
        assert row["status"] != "FAULT", row
        return row

    t.poll = lambda role: {t.key: poll(role)}
    prior.collect(t, monkeypatch)
    previous = prefix(t, monkeypatch)
    observer.variant(t, monkeypatch)
    key = s.dg("question")
    parent = dict(
        case=s.dg("single"),
        previous_end=previous,
        native=t.chosen["native"],
        primary=s.dg("trial"),
        result=s.dg("first"),
        roles=[dict(session=s.dg(i)) for i in ctx.SLOTS],
    )

    def receive(lock=None):
        with s.offline_copy(*(Path(x[0]) for x in t.bound["paths"])):
            return subject.supply._context(t.folder, lambda: False, t.bound)(
                key, "design" if lock is None else "observation", lock or parent
            )

    assert poll("author")["status"] == "WAIT_DESIGN"
    assert receive() is None
    for role, expected in zip(
        ("author", "witness") * 2,
        ("WAIT_REGISTER", "WAIT_AUTHOR", "SIGNED", "CONFIRMED"),
        strict=True,
    ):
        row = poll(role)
        assert row["prefix"] == row["protocol"] == expected
    lock = ctx._freeze(parent, *receive(), observer.prep.clock())
    monkeypatch.setattr(ctx.start, "time_ns", t.clock.time_ns)
    monkeypatch.setattr(observer.sync, "time", lambda: t.clock.now)
    assert receive(lock) is None
    t.clock.now = t.opening
    for phase in t.rule["phases"]:
        assert poll("author")["status"] == "WAIT_PHASE"
        t.clock.now = phase["phase_known"]
        assert poll("author")["status"] == poll("witness")["status"] == "WAIT_PHASE_CONFIRMATION"
        assert receive(lock) is None
        for i in range(t.rule["count"]):
            at = phase["start"] + t.rule["stride"] * i
            observer.snapshot(t, monkeypatch, at, i)
            assert poll("author")["status"] == "WAIT_TICK"
            monkeypatch.setattr(
                observer.prep, "HTTPSConnection", lambda *a, **kw: pytest.fail("reacquired")
            )
            t.clock.now = at
            assert poll("author")["status"] == "WAIT_TICK_CONFIRMATION"
            assert poll("witness")["status"] in ("WAIT_CAPTURE", "WAIT_PHASE", "WAIT_CLOSE")
    observer.closed_market(t, monkeypatch)
    t.clock.now = t.opening + 57700
    for role, expected in zip(
        ("author", "witness") * 3,
        ("WAIT_PUBLIC", "WAIT_REPORT", "WAIT_REGISTER", "WAIT_AUTHOR", "SIGNED", "CONFIRMED"),
        strict=True,
    ):
        t.clock.now += 1
        assert poll(role)["status"] == expected
    t.clock.now += 10
    packet, pin, bars, _ = receive(lock)
    assert s.read(packet, pin)["regime"]["failures"] == [False] * 960 and len(bars) == 960
    assert len(packet["body"]["portfolio"]["tapes"]) == 2


def test_follow_is_external_and_unique(pair):
    t = pair
    begin(t)
    proposal = s.sealed(later(t, 2))

    def offer(day, previous):
        assert day == int(t.key) + 2 * s.DAY
        request = s.sealed(
            dict(
                previous=previous,
                root=str(t.folder.parent / "third"),
                operator="fixture",
                proposal=proposal,
            )
        )
        return request, request["sha256"]

    assert t.host.follow(lambda *_: None, approval=t.approval) is False
    assert t.host.follow(offer, approval=t.approval)
    reopened = replace(t.host)
    assert len(reopened._plan()["days"]) == 3
    assert len(t.count) == 1
    assert (
        reopened.poll("supervisor", approval=t.approval)["body"]["next_day"]["open_ns"]
        == int(t.key) + 3 * s.DAY
    )
    with pytest.raises(ValueError, match="DUTY_PARENT"):
        reopened.follow(lambda *_: offer(int(t.key) + 2 * s.DAY, s.dg("old")), approval=t.approval)
    t.clock.now = t.q["development_ns"] / NS + 2 * 86400
    with pytest.raises(ValueError, match="DUTY_LATE"):
        t.host.follow(offer, approval=t.approval)


def test_wrong_programme_and_role(pair):
    t = pair
    with pytest.raises(ValueError, match="DUTY_OPERATOR"):
        subject.register(
            t.packet,
            trusted=t.host.trusted,
            revision=t.revision,
            approval=subject.watch.execution.host.LocalApproval("other", "synthetic"),
            veto=t.host.veto,
            keeper=t.keeper,
        )
    with pytest.raises(ValueError):
        subject.register(
            t.packet,
            trusted=t.host.trusted,
            revision="a" * 40,
            approval=t.approval,
            veto=t.host.veto,
            keeper=t.keeper,
        )
    assert not t.retained
    t.start()
    with pytest.raises(ValueError, match="DUTY_PIN"):
        replace(t.host, trusted=s.dg("other")).poll("author", sign=t.sign("author"))
    for role in ("author", "witness", "supervisor"):
        with pytest.raises(ValueError, match="DUTY_SIGNER"):
            t.host.poll(role, approval=t.approval, sign=t.sign("author"))
    assert not t.count


def test_recheck_before_action(pair):
    t = pair
    t.start()
    t.clock.now = max(t.clock.now, t.p["start_ns"] / NS + 1)
    from pathlib import Path

    (Path(t.spec["records"]) / "foreign").touch()
    first, second = t.step()
    assert first["status"] == "FAULT" and first["reason"].endswith("PREVIEW_REUSE")
    assert not t.count and not t.folder.exists()


def test_veto_all_roles(pair, monkeypatch):
    t = pair
    t.start()
    t.clock.now = max(t.clock.now, t.p["start_ns"] / NS + 1)
    service = subject.signals.service
    for name in service._STOPS:
        path = service._SERVICE / name / "PAUSE"
        assert path.is_relative_to(t.office.parent.parent) and "pytest-" in str(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=False)
        for role in ("author", "witness", "supervisor"):
            with pytest.raises(ValueError, match="DUTY_VETO"):
                t.host.poll(
                    role,
                    **(
                        dict(sign=t.sign(role))
                        if role != "supervisor"
                        else dict(approval=t.approval)
                    ),
                )
        path.unlink()
    with pytest.raises(ValueError, match="DUTY_VETO"):
        replace(t.host, veto=lambda: None).poll("supervisor", approval=t.approval)

    def unavailable():
        raise OSError("no veto")

    with pytest.raises(OSError):
        replace(t.host, veto=unavailable).poll("author", sign=t.sign("author"))
    monkeypatch.setattr(subject.watch.intake.host, "kill_switch_should_block_trading", lambda: True)
    with pytest.raises(ValueError, match="DUTY_VETO"):
        t.step()
    assert not t.count


def test_veto_inside_signature(pair, monkeypatch):
    t = pair
    begin(t)
    t.opening = t.p["lock_before_ns"] // NS
    point = next(iter(observer.prior.single.schedule(t.rule)))
    observer.prior.install_pages(t, monkeypatch, point)

    def sign(k, b):
        t.a.day.stop = True
        return t.sign("author")(k, b)

    with pytest.raises(ValueError, match="DUTY_VETO"):
        t.host.poll("author", sign=sign, opening=int(t.key))
    assert t.a.day.stop
    t.a.day.stop = False
    [result] = t.host.poll("author", sign=t.sign("author"), opening=int(t.key))["body"]["days"]
    assert result["reason"].endswith("SINGLE_INTERRUPTED")


def test_lost_custody_and_competing_start(pair):
    t = pair
    begin(t)
    with subject.watch.intake.exclusive_v1(t.office / (t.key + "-supervisor.lock")):
        with pytest.raises(ValueError, match="WRITER_BUSY"):
            t.step()
    del t.retained[t.key + "/manifest"]
    first, second = t.step()
    assert first["status"] == "FAULT" and first["reason"].endswith("DUTY_RECEIPT")
    assert second["status"] == "SCHEDULED" and len(t.count) == 1


def test_interrupted_first_choice(pair, monkeypatch):
    t = pair

    class Interrupted(BaseException):
        pass

    original = subject.supply.market.produce

    def interrupt(*args):
        original(*args)
        raise Interrupted

    with monkeypatch.context() as mp:
        mp.setattr(subject.supply.market, "produce", interrupt)
        with pytest.raises(Interrupted):
            begin(t)
    t.clock.now = t.q["start_ns"] / NS + 1
    first, second = t.step()
    assert first["status"] == "INTERRUPTED_SELECTION"
    assert second["status"] in ("WAIT_SIGNAL", "WAIT_CALENDAR")
    assert len(t.count) == 2 and len(set(t.count)) == 2
    assert t.step()[0] == first and len(t.count) == 2


def test_notices_and_clock(pair):
    t = pair
    begin(t)
    seen = []

    def notify(key, message):
        assert s.dg(message) == key
        seen.append(key)
        return key

    with pytest.raises(ValueError, match="DUTY_DELIVERY"):
        t.host.deliver(lambda k, m: None)
    assert replace(t.host).deliver(notify) >= 3
    assert t.host.deliver(notify) == 0 and len(set(seen)) == len(seen)
    t.clock.now = t.q["development_ns"] / NS + 86400
    # The successor's cut precedes the still outstanding first signal.
    first, second = t.step()
    assert first["status"] == "WAIT_SIGNAL" and second["status"] == "MISSED"
    waits = []

    def resume(seconds):
        assert not waits and 0 < seconds <= 60
        waits.append(seconds)
        t.clock.now = t.q["due_ns"] / NS + 86400
        return True

    event = SimpleNamespace(clear=lambda: None, wait=resume)
    report = t.host.drive(
        "supervisor", event=event, notify=notify, retry_ns=NS // 2, approval=t.approval
    )
    assert waits and report["body"]["days"][0]["status"] == "MISSED_SIGNAL"
    assert report["body"]["next_day"]["status"] == "MISSED"
    assert report["body"]["days"][1]["status"] == "MISSED"


def test_binding_across_days(pair):
    t = pair
    t.second["study"]["register"] = t.spec["records"]
    with pytest.raises(ValueError, match="DUTY_PATH"):
        t.propose()
    t.second = later(t, 3)
    with pytest.raises(ValueError, match="DUTY_SEQUENCE"):
        t.propose()
    assert not t.count


def test_reader_refuses_unmeasured_and_lost_report(pair):
    t = pair
    begin(t)
    state = t.host.poll("reader")["body"]
    assert all(row["status"] == "WAIT_REPORT" for row in state["days"])
    with pytest.raises(ValueError, match="DUTY_SIGNER"):
        t.host.poll("reader", approval=t.approval)
    t.clock.now = t.q["due_ns"] / NS + 86400
    first, second = t.step()
    assert first["status"] == "MISSED_SIGNAL" and second["status"] == "MISSED"
    assert t.host.poll("reader")["body"]["days"] == [first, second]
    assert not any(key.endswith("/readback") for key in t.retained)
    record = t.vault / t.key / "end.json"
    assert record.is_relative_to(t.office.parent)
    record.unlink()
    first, second = t.step()
    assert first["reason"].endswith("DUTY_LOST") and not record.exists()
    assert second["status"] == "MISSED"


def test_reject_cross_day_keys_and_overlap(pair):
    t = pair
    pair2 = t.second["study"]["journal"]["keys"]["protocol"]
    pair2["witness"] = bytes(t.keys["author"].verify_key).hex()
    with pytest.raises(ValueError, match="SELF_CONFIRMATION"):
        t.propose()
    days = deepcopy(t.packet["body"]["days"])
    first, second = (x["preview"]["body"] for x in days)
    first["ready_after_ns"] = second["preparation_ns"]
    with pytest.raises(ValueError, match="DUTY_OVERLAP"):
        subject._sequence(t.office, t.vault, days)


def test_late_or_invalid_first_case_does_not_replace_day(pair, monkeypatch):
    t = pair
    t.start()
    t.clock.now = t.q["start_ns"] / NS + 1
    # The first day has reached the exclusive planning cutoff.
    first, second = t.step()
    assert first["status"] == "MISSED" and second["status"] in ("WAIT_SIGNAL", "WAIT_CALENDAR")
    assert len(t.count) == 1 and t.count[0].name == str(t.q["open_ns"])
    assert t.host.follow(lambda *_: None, approval=t.approval) is False
    assert t.step()[0] == first and len(t.count) == 1


def test_preflight_timings_conflict(pair):
    t = pair
    times = t.plan["study"]["windows"][t.key]
    for k in ("start", "end"):
        times[k] = ctx._iso(ctx._at(times[k]) - 157 * s.MIN)
    opening = ctx._at(times["start"]) - s.MIN
    t.spec["journal"]["funding"][t.key][t.chosen["native"]]["anchor"] = ctx._iso(opening)
    t.spec["qualification"]["days"][t.key][t.chosen["native"]] = observer.prior.rule_for(
        t.chosen["native"], opening // NS
    )
    observer.configure(t.spec)
    with pytest.raises(ValueError, match="DUTY_CONFLICT"):
        t.propose()
    assert not t.count and not t.folder.exists()


def test_four_roles_three_separate_days(tmp_path, monkeypatch):
    _role_days(tmp_path, monkeypatch, [103, 98, 102])


def test_two_successive_effects_cold_replay(tmp_path, monkeypatch):
    _role_days(tmp_path, monkeypatch, [103, 98, 102, 98])


def test_direct_return_four_day_cold_replay(tmp_path, monkeypatch):
    from tests.learning import test_stunde_null_optimization_v1 as controlled
    from scripts.ops import offline_schedule_history_v1 as memory

    # Only the native OPT archive is represented by a controlled three-variant panel here.
    # test_stunde_null_schedule_journey_v1 exercises the actual archive reader.
    def panel(self, work, case, outcomes, archive):
        original = outcomes["roles"]["1"]["sample"]
        index = int(work.relative_to(tmp_path.resolve()).parts[0])
        scores = (2, 1, 0) if index == 1 else (0, 1, 2)
        return memory.direct.receive(*controlled.data(index + 1, original=original, scores=scores))

    monkeypatch.setattr(memory.Day, "_insight", panel)
    _role_days(tmp_path, monkeypatch, [103, 98, 102, 98], optimization=True)


def _role_days(tmp_path, monkeypatch, prices, *, optimization=False):
    from tests.learning import test_stunde_null_session_v1 as fixture
    from tests.learning import test_stunde_null_attribution_v1 as original
    from scripts.ops import offline_schedule_history_v1 as memory
    from scripts.ops import offline_schedule_research_v1 as research

    root = tmp_path.resolve()
    retained = {}
    keeper = SimpleNamespace(lookup=retained.get, keep=lambda k, p: retained.setdefault(k, p))
    owner = subject.Programme(root / "office", root / "vault", "f" * 64, lambda: False, keeper)
    owner.office.mkdir()
    owner.vault.mkdir()
    monkeypatch.setattr(subject, "now", lambda: time)
    monkeypatch.setattr(memory, "_clock", lambda: time)
    fixture.fixture_contract(monkeypatch)
    plan = dict(days=[])
    prior = None
    for i, price in enumerate(prices):
        d = fixture.day(i, monkeypatch, scheduled=True)
        run = d.run
        time = fixture.s.ns(d.clock(15))
        receiver = memory.signals._layout(root / str(i) / "copy")[0]
        receiver.mkdir(parents=True)
        booking = fixture.book(receiver, d)
        day = dict(
            open_ns=booking["open_ns"],
            due_ns=booking["due"] * NS,
            root=str(root / str(i)),
            revision=run.sha,
        )
        plan["days"].append(dict(preview=dict(body=day)))
        store = memory._store(day)
        store.mkdir(parents=True)
        setup = {
            k: (original._shadow_setup if k in (1, 4) else original._paper_setup)(
                run.session(k), k, d.clock(16)
            )
            for k in memory.SLOTS
        }
        b = setup[1][0]
        case = dict(
            run=run.identity(),
            attempt=run.attempt,
            native=b["native"],
            instrument=b["instrument"],
            selection=s.dg(i),
            authority="NONE",
        )
        folder = (
            memory.signals._layout(root / str(i) / "copy")[0]
            / "receiver"
            / "s4-roles"
            / str(run.id)
        )

        def guard():
            return None

        with memory.bind(owner, plan, day, guard):
            today = memory.core._day_history.get()
            time = day["due_ns"]
            today.reserve(receiver, booking)
            assert owner._get(today.key + "/holdout-plan") is None
            time = day["due_ns"] - 1
            if i == 2:
                with monkeypatch.context() as mp:

                    def interrupt(*args):
                        raise InterruptedError

                    mp.setattr(today, "_confirm_order", interrupt)
                    with pytest.raises(InterruptedError):
                        today.reserve(receiver, booking)
                assert owner._get(today.key + "/holdout-confirmed") is None
            today.reserve(receiver, booking)
            today.reserve(receiver, booking)
            registered = owner._get(today.key + "/holdout-plan")
            assert (registered is not None) == (i >= 2)
            time = fixture.s.ns(d.clock(15))
            fixture.signal(receiver, booking, run)
            cut = today.before(store, run, case, starting=True)
            folder.mkdir(parents=True)
            s.publish_v1(folder / "execution.json", case)
            assert all(v["full"]["n"] == i for v in cut["readers"].values())
            if prior:
                assert all(
                    cut["readers"][k]["full"] == v["model_after"] for k, v in prior["roles"].items()
                )
            with pytest.raises(ValueError, match="INSTRUMENT"):
                today.before(store, run, dict(case, native="other"), starting=True)
            with pytest.raises(ValueError, match="REBIND"):
                today.before(store, run, dict(case, selection=s.dg("other")), starting=True)
        assert memory.core._day_history.get() is None
        time = fixture.s.ns(d.clock(19))
        with memory.bind(replace(owner), plan, day, guard):
            today = memory.core._day_history.get()
            assert today.before(store, run, case, starting=False) == cut
            returns = {}
            for slot, (b, records, db, _, _) in setup.items():
                b["run"] = run.identity()
                place = store / b["session"] / b["review_key"]
                place.mkdir(parents=True)
                measure = original._shadow_measure if slot in (1, 4) else original._paper_measure
                original._deliver(place, b, records, db, measure, d.clock, price)
                packet = memory._file(place, "admitted.json")
                returns[str(slot)] = dict(
                    selected=b["review_key"],
                    decision=b["decision"],
                    evidence=packet["learning_evidence"]["content_hash"],
                )
                if slot == 1:
                    work = place / "research"
                    forward = memory._file(work, "core/forward.json")
                    assert len(forward["previous"]) == i
                    if i:
                        path = today.resolve(store, forward["previous"][-1]["case"]) / "research"
                        stamp = today.roots[forward["previous"][-1]["case"]][1]
                        assert not today.available(path, memory.core._utc(fixture.s._utc(stamp)))
                        assert today.available(path, memory.core._utc(fixture.s._utc(stamp + 1)))
            complete = dict(returns=returns)
            s.publish_v1(folder / "complete.json", complete)
            receipt = dict(complete=s.dg(complete))
            prior = today.returned(store, run, folder, receipt)
            assert today.returned(store, run, folder, receipt) == prior
            for role in prior["roles"].values():
                assert role["evaluation"]["full"]["probability"] == [None, 1.0, 0.5, 2 / 3][i]
                assert (
                    role["evaluation"]["improvement"]
                    == [None, None, -0.25, pytest.approx(0.25 - 4 / 9)][i]
                )
                assert role["model_after"]["n"] == i + 1
            for name in ("chain.json", "completion-clock.json"):
                s.publish_v1(work / name, dict(test=True))
            if optimization:
                assert all("optimization" not in prior["roles"][k] for k in ("2", "4", "5"))
                if i:
                    result = prior["roles"]["1"]["optimization"]
                    assert result["source"] == cut["optimization"]["1"]["source"]
                    if i == 3:
                        assert result["status"] == "CHANGED"
                        assert result["control"]["probability"] == 0.5
                        assert result["conditioned"]["probability"] == 0
                        assert result["improvement"] == 0.25
                    else:
                        assert result["status"] == "NO_PRIOR_MATCH"
                mark = dict(realization=s.dg(i))
                s.publish_v1(work / "s4-schedule/review-input.json", mark)
                s.publish_v1(work / "s4-schedule/realization.json", dict(sha256=s.dg(i)))
                with pytest.raises(ValueError, match="OPT_REVIEW"):
                    today.researched(
                        work,
                        dict(receipt, archive=research._archive(work)),
                        dict(status="WAIT_REVIEW"),
                    )
                assert owner._get(str(day["open_ns"]) + "/research") is None
                receipt = dict(receipt, review=mark, authority="NONE")
            today.researched(
                work, dict(receipt, archive=research._archive(work)), dict(status="WAIT_REVIEW")
            )
            unit = "ENGINE_PRE_FUNDING_RETURN_ON_BEGINNING_EQUITY_V1"
            measured = dict(
                reference=dict(
                    parameters=dict(fast_window=5, slow_window=50), observed=0.0, costs=s.dg("same")
                ),
                proposed=dict(
                    parameters=dict(fast_window=7, slow_window=50),
                    observed=float(i),
                    costs=s.dg("same"),
                ),
                known=d.clock(19),
                authority="NONE",
                unit=unit,
                difference=float(i),
                economic_acceptance=False,
                productive_apply_authorized=False,
            )
            s.publish_v1(work / "stunde-null-handoff/measurement.json", measured)
            today.researched(
                work,
                dict(receipt, archive=research._archive(work)),
                dict(status="MEASURED", cycle=s.sealed(dict(measurement=s.dg(measured)))),
            )
            repeated = owner._get(str(day["open_ns"]) + "/comparison")["repeated"]
            if i:
                assert repeated["change"] == 1.0 and repeated["authority"] == "NONE"
            else:
                assert repeated is None
            proof = memory.Day(replace(owner), plan, day, guard).readback()
            if optimization and i:
                assert proof["roles"]["1"]["history"][-1]["optimization"] == result
            assert proof["authority"] == "NONE" and proof["repeated"] == repeated
            for key, ref in (("4", 1), ("5", 2)):
                row = proof["holdouts"][key]["body"]
                assert row["reference"] == ref and row["slot"] == int(key)
                assert row["authority"] == "NONE" and not row["training_allowed"]
                if i < 2:
                    assert row["status"] == "NO_FROZEN_PLAN"
                else:
                    assert row["status"] == "SCORED"
                    assert row["reservation"] == memory.dg(registered)
                    assert row["observed"] == prior["roles"][key]["sample"]["value"]
                    if i == 2:
                        assert row["reduction"] == "-1/4"
            assert len(proof["forward"]["previous"]) == i
            assert proof["forward"]["evaluation"] == prior["roles"]["1"]["evaluation"]
            assert proof["forward"]["plan"] == s.dg(forward)
            assert proof["forward"]["measurement"] == forward["measurement"]
            assert set(proof["roles"]) == {"1", "2", "4", "5"}
            dates = [str(x["preview"]["body"]["open_ns"]) for x in plan["days"]]
            for k, role in proof["roles"].items():
                assert role["scope"]["slot"] == int(k)
                log = role["history"]
                assert [v["day"] for v in log] == dates
                assert [v["status"] for v in log] == ["NO_PAIRED_FORECAST"] * min(i + 1, 2) + [
                    "CHANGED"
                ] * max(i - 1, 0)
                assert role["successive_changes"] == ([dates[-2:]] if i == 3 else [])
                for parent, child in zip(log, log[1:]):
                    assert child["parent"]["case"] == parent["case"]
                    assert (
                        child["parent"]["receipt"]["at_ns"]
                        == parent["confirmed_ns"]
                        < child["forecast_ns"]
                    )
                    assert child["evaluation"]["full"]["model"] == parent["model_after"]
                if i >= 2:
                    assert log[-1]["evaluation"]["improvement"] < 0
    assert memory.Day(owner, plan, day, guard).readback() == proof

    for slot, ref in ((4, 1), (5, 2)):
        key = str(slot)
        roles = deepcopy(prior["roles"])
        target = roles[key]["sample"]
        original = proof["holdouts"][key]
        roles[str(ref)]["sample"]["value"] ^= 1
        assert memory._holdouts(registered, roles)[key] == original
        target["value"] ^= 1
        opposite = memory._holdouts(registered, roles)[key]["body"]
        assert opposite["observed"] == target["value"] != original["body"]["observed"]
        assert opposite["reduction"] != original["body"]["reduction"]
        target["value"] = None
        assert memory._holdouts(registered, roles)[key]["body"]["status"] == "NO_TARGET"
        target["value"] = 1
        target["context"] = dict(phase="different")
        assert memory._holdouts(registered, roles)[key]["body"]["status"] == "OTHER_CONTEXT"
        target["decision"] = registered["plans"][str(ref)]["lineage"][0]["decision"]
        with pytest.raises(ValueError, match="OVERLAP"):
            memory._holdouts(registered, roles)
        target["scope"]["instrument"] = "foreign"
        with pytest.raises(ValueError, match="HOLDOUT_SCOPE"):
            memory._holdouts(registered, roles)
    key = dates[-1] + "/holdout-confirmed"
    stamp = retained.pop(key)
    with pytest.raises(ValueError, match="DUTY_RECEIPT"):
        today.readback()
    retained[key] = stamp
    for attack in (
        "role",
        "time",
        "model",
        "score",
        "parent",
        "comparison",
        "label",
        "holdout",
        "reservation",
        *(("opt_score", "opt_reader") if optimization else ()),
    ):
        with monkeypatch.context() as mp:
            clone = SimpleNamespace(_get=owner._get, vault=owner.vault, keeper=keeper)
            reader = memory.Day(clone, plan, day, guard)
            normal = clone._get

            def altered(key):
                v = deepcopy(normal(key))
                if key == dates[-1] + "/holdout-plan" and attack == "reservation":
                    v["plans"]["1"]["restored"]["probability"] = 0.125
                if key == dates[-1] + "/forecast" and attack == "opt_reader":
                    v["optimization"]["1"]["conditioned"]["n"] += 1
                if key == dates[-1] + "/outcomes":
                    if attack == "opt_score":
                        v["roles"]["1"]["optimization"]["improvement"] = -2
                    if attack == "holdout":
                        v["holdouts"]["5"]["body"]["reduction"] = "1"
                    if attack == "role":
                        del v["roles"]["5"]
                    if attack == "model":
                        v["roles"]["1"]["model_after"]["n"] += 1
                    if attack == "score":
                        v["roles"]["4"]["evaluation"]["improvement"] = 1.0
                    if attack == "label":
                        v["roles"]["2"]["sample"]["value"] ^= 1
                if key == dates[-1] + "/comparison" and attack == "comparison":
                    v["result"]["difference"] += 1
                return v

            mp.setattr(clone, "_get", altered)

            def retimed(key, kind):
                stamp = today._load(key, kind)
                if attack == "time" and key == dates[-1] and kind == "forecast":
                    stamp["at_ns"] = fixture.s.ns(d.clock(16))
                if attack == "parent" and key == dates[-2] and kind == "outcomes":
                    stamp["at_ns"] = int(dates[-1])
                return stamp

            mp.setattr(reader, "_load", retimed)
            with pytest.raises(ValueError, match="S4_HISTORY"):
                reader.readback()
    with pytest.raises(ValueError, match="PARENT"):
        today.resolve(store, "scheduled-8888-s1/" + s.dg("not admitted"))
    first = memory.signals._layout(root / "0" / "copy")[0]
    receipt = next(first.glob("receiver/s4-roles/*/complete.json"))
    raw = receipt.read_bytes()
    receipt.write_bytes((folder / "complete.json").read_bytes())
    with pytest.raises(ValueError, match="EXECUTION"):
        memory.Day(owner, plan, day, guard).readback()
    receipt.write_bytes(raw)
    prior_root = memory._store(plan["days"][0]["preview"]["body"])
    chain = next(prior_root.glob("*-s1/*/research/chain.json"))
    chain.write_bytes(b"{}")
    with pytest.raises(ValueError):
        memory.Day(owner, plan, day, guard).readback()
    retained.pop(dates[-1] + "/forecast")
    with pytest.raises(ValueError):
        today._cut()


def test_originals_refuse_missing_days(pair):
    t = pair
    begin(t)
    with pytest.raises(ValueError, match="DUTY_UNMEASURED"):
        t.host.originals(int(t.key))
    with pytest.raises(ValueError, match="ORIGINAL_PAIR"):
        t.host.originals(int(t.key) + s.DAY)


def overlap_inputs(start):
    minute = s.MIN
    second = dict(minutes=960, lock_before_ns=start - minute, ready_after_ns=start + 960 * minute)
    first = dict(windows={})
    grid = {k: {} for k in ("ohlcv", "mark", "index", "funding")}
    proof = dict(tapes={})
    data = {}
    for phase, offset in (("A", 0), ("B", 480)):
        begin = start + offset * minute
        first["windows"][phase] = dict(
            first_close_ns=begin, last_close_ns=begin + 359 * minute, count=360
        )
        anchor = (begin - minute) // 10**6
        settlement = dict(fundingTime=str(anchor), fundingRate="0.001", realizedRate="-0.002")
        grid["funding"][anchor] = settlement
        pins = []
        for i in range(360):
            close = begin + i * minute
            at = (close - minute) // 10**6
            selected = dict(funding=settlement)
            for role in ("ohlcv", "mark", "index"):
                row = (
                    [str(at), "1", "2", "1", "1"]
                    + (["3", "3", "4"] if role == "ohlcv" else [])
                    + ["1"]
                )
                selected[role] = grid[role][at] = row
            item = dict(
                recorded=ctx._iso(close + NS), responses={k: dict(attempts=[1]) for k in grid}
            )
            if i == 3:
                item["responses"]["index"]["attempts"].append(2)
            pins.append(s.dg(item))
            data[phase, close] = item, selected
        proof["tapes"][phase] = dict(tape=s.dg(pins))
    other = deepcopy(grid)
    guards = []

    def run():
        return subject.ready._overlap(
            first,
            second,
            proof,
            [grid, other],
            lambda a, b: data[a, b],
            lambda: guards.append(True),
        )

    return run, guards, other, proof, first


def test_same_instrument_originals_across_all_closes():
    run, guards, other, proof, first = overlap_inputs(1893456000 * NS + s.MIN)
    result = run()
    assert result["minutes"] == len(guards) == 720
    assert all(
        v["retries"] == 1 and v["minimum_reserve_ns"] == 59 * NS for v in result["phases"].values()
    )
    for role in ("ohlcv", "mark", "index"):
        at = min(other[role])
        other[role][at][4] = "1.00000000000000001"
        with pytest.raises(ValueError, match="ORIGINAL_CANDLE"):
            run()
        other[role][at][4] = "1.0"
    initial = other["funding"][min(other["funding"])]
    initial["realizedRate"] = "0.001"
    with pytest.raises(ValueError, match="ORIGINAL_SETTLEMENT"):
        run()
    initial["realizedRate"] = "-0.002"
    other["funding"][min(other["funding"]) + 60000] = initial
    with pytest.raises(ValueError, match="ORIGINAL_SETTLEMENT"):
        run()
    other["funding"].pop(min(other["funding"]) + 60000)
    proof["tapes"]["B"]["tape"] = s.dg("changed")
    with pytest.raises(ValueError, match="ORIGINAL_TAPE"):
        run()
    first["windows"]["B"] = first["windows"]["A"]
    with pytest.raises(ValueError, match="ORIGINAL_DUPLICATE"):
        run()


def test_automatic_joint_readback_only_after_first_day(pair, monkeypatch):
    t = pair
    begin(t)
    plan = deepcopy(t.host._plan())
    day = int(t.key)
    cls = type(t.host)
    monkeypatch.setattr(cls, "_plan", lambda self: plan)
    calls = []

    def single(self, opening, current):
        calls.append(opening)
        return s.sealed(dict(status="READBACK_ONLY", authority="NONE", opening=opening))

    def joint(self, opening, current, successor):
        assert opening == day and current == plan and successor["body"]["opening"] == day + s.DAY
        return s.sealed(dict(minutes=720))

    monkeypatch.setattr(cls, "_single_readback", single)
    monkeypatch.setattr(cls, "_originals", joint)
    assert "originals" not in t.host.readback(day + s.DAY)["body"]
    for entry in plan["days"]:
        entry["proposal"]["body"]["study"]["preparation"]["freshness"] = dict(
            xperp_source=subject.qualification.prep.fresh.BOOK_FIRST
        )
    assert "originals" not in t.host.readback(day)["body"]
    packet = t.host.readback(day + s.DAY)
    assert s.read(packet, packet["sha256"])["originals"]["body"]["minutes"] == 720
    assert calls == [day + s.DAY, day, day + s.DAY]


def test_effect_needs_an_observed_target_and_a_changed_probability():
    m = subject.history
    context = dict(stage="open")
    positive = dict(context=context, value=1)
    sample = dict(positive, case="case", decision="decision", decision_at="then", known_at="later")

    def classify(sample, history):
        outcome = dict(
            sample=sample,
            evaluation=m._compare(m._readers(history), sample),
            model_after=m.follow._fit([*history, sample]),
        )
        return m._effect("day", outcome, dict(day="parent", contributes=True), 10, 20)

    assert classify(sample, [positive, positive])["status"] == "UNCHANGED"
    assert classify(dict(sample, value=None), [positive, positive])["status"] == "NO_TARGET"
    assert (
        classify(dict(sample, context=dict(stage="other")), [positive, positive])["status"]
        == "NO_PAIRED_FORECAST"
    )
    assert classify(sample, [positive, dict(positive, context=None)])["status"] == "UNCHANGED"
    effect = classify(sample, [dict(positive, value=0), positive])
    assert effect["status"] == "CHANGED" and effect["evaluation"]["improvement"] == 0.75


@pytest.mark.parametrize("changed", [True, False])
def test_meta_priority_is_not_experiment_selection(changed):
    m = subject.history
    candidate = dict(
        status="PROPOSED",
        experiment_id="p",
        parameter_region=dict(fast=5),
        search_priority_score=7,
        matched_meta_learning_proposal_ids=["idea"],
    )
    search = dict(candidates=[candidate], input_lineage=dict(meta_learning_identity="meta"))
    choice = m.follow._proposal(search)
    control = dict(choice, priority=4, experiment_id="q" if changed else "p", matching_proposals=[])
    bindings = [
        dict(
            meta_learning_identity="meta",
            experiment_ids=["earlier"],
            research_proposal_ids=["idea"],
        )
    ]
    meta = dict(meta_learning_identity="meta", research_proposals=[dict(proposal_id="idea")])
    feedback = dict(
        meta_input_binding=dict(
            meta_learning_record=meta, source_bindings=[dict(experiment_id="earlier")]
        ),
        next_search_record=deepcopy(search),
        productive_apply_authorized=False,
        experiment_execution_performed=False,
    )
    result = dict(
        first_search=search, first_artifact_id="measurement", campaign_meta_feedback=feedback
    )
    row = dict(
        stage="FIRST",
        actual=choice,
        without_meta=control,
        measured_artifact="measurement",
        selection_changed_by_meta=changed,
        meta_id="meta",
        proposals=["idea"],
    )
    review = dict(searches=[row])
    proof = m._searches(review, result, bindings)["FIRST"]
    assert proof["selection_changed"] is changed
    assert proof["priority_changed"] is (None if changed else True)
    with pytest.raises(ValueError, match="BINDINGS"):
        m._searches(review, result, [])
    with pytest.raises(ValueError, match="STAGES"):
        m._searches(dict(searches=[row, row]), result, bindings)
    with pytest.raises(ValueError, match="CHOICE"):
        m._searches(review, dict(result, first_artifact_id="another"), bindings)
    with pytest.raises(ValueError, match="CONSUMPTION"):
        m._searches(
            dict(searches=[dict(row, selection_changed_by_meta=not changed)]), result, bindings
        )
    feedback["next_search_record"]["input_lineage"]["meta_learning_identity"] = "other"
    with pytest.raises(ValueError, match="CONSUMPTION"):
        m._searches(review, result, bindings)
