"""Private, synthetic host limits. Never reserve a user budget or contact a venue."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import json

import pytest

from tests.learning import test_stunde_null_schedule_capacity_v1 as fixture
from tests.learning.test_stunde_null_schedule_capacity_v1 import lab as lab
from tests.learning import test_stunde_null_schedule_continuity_v1 as chain
from tests.learning.test_stunde_null_schedule_continuity_v1 import (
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
    pair as pair,
)

boot, s = fixture.boot, fixture.s
space = boot.storage
ledger = space.ledger
pytestmark = pytest.mark.usefixtures("n1_path_reservation")
GIB = 1024**3


@pytest.fixture
def pressure(monkeypatch):
    state = SimpleNamespace(free=100 * GIB, memory="NORMAL")
    monkeypatch.setattr(ledger.store, "_memory_pressure", lambda: state.memory)
    monkeypatch.setattr(ledger.store, "_load", lambda: [0.1] * 3)
    monkeypatch.setattr(
        ledger.store.os,
        "statvfs",
        lambda path: SimpleNamespace(f_blocks=460 * GIB, f_frsize=1, f_bavail=state.free),
    )
    return state


@pytest.fixture
def cycle(lab, pressure):
    items = fixture.entries(lab)
    profile = fixture.profile(items)

    def plan():
        return fixture.plan(items, storage_profile=profile)

    packet = plan()
    heads = {k: None for k in profile["days"]}

    def run(packet=packet, guard=lambda: None):
        return boot.provision_studies(
            items,
            packet,
            trusted=packet["sha256"],
            heads=heads,
            guard=guard,
            wait_until=lab[3],
            checkpoint=heads.__setitem__,
        )

    return SimpleNamespace(
        items=items,
        profile=profile,
        packet=packet,
        heads=heads,
        run=run,
        history=lab[2],
        pressure=pressure,
        plan=plan,
        budget=Path(profile["budget"]),
        ticket=packet["body"]["storage"],
    )


def test_plan_only_and_exact_volume_sum(cycle):
    t = cycle
    assert not list(t.budget.iterdir())
    body = t.ticket["body"]
    assert body["authority"] == "NONE"
    # Two options per day, eight packets, two fit rows and one compact close.
    assert [row["archive_bytes"] for row in body["days"]] == [11 * 2**20] * 2
    # 4 shared folders and 4 per day with 2 scratch charges each.
    expected = 2 * (3 + len(space.LEARNING) + 11 + 2 + 5 + 2 + 2) + 12 * 2
    assert body["volumes"] == {str(t.budget.stat().st_dev): expected * 2**20}
    assert not t.history
    with pytest.raises(ValueError, match="STORAGE_REQUIRED"):
        t.run(fixture.plan(t.items))
    assert not list(t.budget.iterdir())


@pytest.mark.parametrize("role", space.BOUNDS)
def test_complete_cost_inventory(cycle, role):
    cycle.profile["bytes"].pop(role)
    with pytest.raises(ValueError, match="STORAGE_BOUNDS"):
        cycle.plan()
    assert not cycle.history


@pytest.mark.parametrize("value", [0, -1, None, True, 0.5])
def test_unbounded_or_unknown_cost(cycle, value):
    cycle.profile["bytes"]["followup"] = value
    with pytest.raises(ValueError, match="STORAGE_BOUNDS"):
        cycle.plan()


@pytest.mark.parametrize(
    "free,memory,reason",
    [
        (10, "NORMAL", "STORAGE_STOP"),
        (20, "NORMAL", "RESERVE_WARN"),
        (21, "UNKNOWN", "HOST_BUSY"),
        (40, "CRITICAL", "STORAGE_STOP"),
    ],
)
def test_boundary_before_first_access(cycle, free, memory, reason):
    t = cycle
    t.pressure.free = free * GIB + sum(t.ticket["body"]["volumes"].values())
    t.pressure.memory = memory
    with pytest.raises(ValueError, match=reason):
        t.run()
    assert not list(t.budget.iterdir()) and not t.history
    assert not any(Path(i["root"]).exists() for i in t.items)


def test_shared_ledger_counts_each_claim_once(cycle):
    t = cycle
    names = ("root", "requests", "inbox", "owner", "checkpoints", "receiver", "budget")
    cfg = {k: str(t.budget) for k in names if k not in ("receiver", "budget")}
    cfg["operations"] = dict(budget=str(t.budget), bytes_per_block=dict.fromkeys(names, 2**20))
    old = SimpleNamespace(
        directory=SimpleNamespace(receiver=t.budget),
        cfg=cfg,
        key=s.dg("other"),
        p=dict(request=dict(windows=[{}])),
        snapshot=lambda: dict(step="DONE"),
    )
    assert ledger.inspect(old, commit=True) == "OK"
    amount = sum(t.ticket["body"]["volumes"].values())
    other = sum(ledger.proposal(old)[2]["bytes"].values())
    t.pressure.free = 20 * GIB + amount + other
    with pytest.raises(ValueError, match="RESERVE_WARN"):
        t.run()
    assert not t.history
    t.pressure.free += 1
    assert space._access(t.ticket, create=True) == "OK"
    assert space._access(t.ticket, create=True) == "OK"
    assert len(json.loads((t.budget / "allocations.json").read_bytes())) == 2
    assert ledger.inspect(old) == "OK"
    t.pressure.free -= 1
    assert ledger.inspect(old) == "RESERVE_WARN"
    assert ledger.inspect(old, commit=True, release=True) == "RELEASED"
    assert space.monitor(t.ticket) == "OK"


def test_recheck_during_cycle_and_loss(cycle):
    t = cycle

    def guard():
        if t.history:
            t.pressure.free = 10 * GIB

    with pytest.raises((ValueError, RuntimeError), match="STORAGE_STOP|BOOT_VETO"):
        t.run(guard=guard)
    assert len(t.history) == 1 and (t.budget / "allocations.json").is_file()
    t.pressure.free = 100 * GIB
    assert space.monitor(t.ticket) == "OK"
    (t.budget / "allocations.json").unlink()
    with pytest.raises(ValueError, match="LEDGER_REPAIR"):
        space.monitor(t.ticket)
    assert not (t.budget / "allocations.json").exists()
    (t.budget / "reservations-v1").rename(t.budget / "missing")
    with pytest.raises(ValueError, match="RESERVATION_LOST"):
        space.monitor(t.ticket)


def test_archive_swap_pause_and_changed_binding(cycle):
    t = cycle
    space._access(t.ticket, create=True)
    t.profile["bytes"]["slot3"] += 1
    with pytest.raises(ValueError, match="ALLOCATION_CHANGED"):
        t.plan()
    root = Path(t.profile["effects"])
    (root / "PAUSE").touch()
    with pytest.raises(ValueError, match="STORAGE_PATH"):
        space.monitor(t.ticket)
    root.rename(root.with_name("old"))
    root.mkdir(mode=0o700)
    with pytest.raises(ValueError, match="STORAGE_IDENTITY"):
        space.monitor(t.ticket)


def test_no_overlapping_storage_or_redirect(cycle):
    t = cycle
    t.profile["office"] = t.profile["vault"]
    with pytest.raises(ValueError, match="STORAGE_OVERLAP"):
        t.plan()
    link = t.budget.parent / "redirect"
    link.symlink_to(t.profile["vault"])
    t.profile["office"] = str(link)
    with pytest.raises(ValueError):
        t.plan()


def terminal(ticket, status="STOP"):
    rec = dict(
        ticket=ticket["sha256"],
        authority="NONE",
        status=status,
        abandoned=True,
        evidence=s.dg("record"),
        quiescent=True,
    )
    packet = s.sealed(rec)
    return SimpleNamespace(lookup=lambda key: packet["sha256"], original=lambda pin: packet), packet


def test_independent_stop_and_no_restart(cycle):
    t = cycle
    space._access(t.ticket, create=True)
    keeper, packet = terminal(t.ticket)
    with pytest.raises(ValueError, match="STORAGE_TERMINAL"):
        space.complete(t.ticket, keeper=keeper, trusted=s.dg("other"))
    assert space.monitor(t.ticket) == "OK"
    assert space.complete(t.ticket, keeper=keeper, trusted=packet["sha256"]) == "RELEASED"
    assert not json.loads((t.budget / "allocations.json").read_bytes())
    with pytest.raises(ValueError, match="CYCLE_CLOSED"):
        t.run()
    assert not t.history


def _register_pair(pair):
    t = pair
    items = []
    rows = []
    days = {}
    for root, entry in ((t.folder, t.plan), (t.other, t.second)):
        spec = entry["study"]
        day = next(iter(spec["windows"]))
        universe = sorted(spec["qualification"]["days"][day])
        days[day] = str(root)
        items.append(
            dict(
                root=str(root.with_name("archive" + day)),
                draft=spec,
                universe=universe,
                constraints=dict(minimum=1),
            )
        )
        rows.append(dict(day=day, estimate=dict(packets=len(universe) * 2)))
    profile = dict(
        days=days,
        cycle=s.dg("pair"),
        basis=s.dg("costs"),
        office=str(t.office),
        vault=str(t.vault),
        bytes=dict.fromkeys(space.BOUNDS, 2**20),
    )
    for k in ("effects", "budget"):
        path = t.office.parent / k
        path.mkdir(mode=0o700)
        profile[k] = str(path)
    ticket = space.project(items, dict(days=rows), profile)
    for i in items:
        i["draft"]["storage"] = deepcopy(ticket)
    with pytest.raises(ValueError, match="RESERVATION_LOST"):
        t.propose()
    space._access(ticket, create=True)
    t.packet = t.propose()
    t.host = chain.replace(t.host, trusted=t.packet["sha256"])
    t.start()
    return ticket, days, profile


def test_registration_and_actual_controller_veto(pair, pressure, monkeypatch):
    t = pair
    ticket, days, profile = _register_pair(t)
    pressure.free = 10 * GIB
    with pytest.raises(ValueError, match="STORAGE_STOP"):
        t.step()
    assert not t.count
    pressure.free = 100 * GIB
    t.clock.now = max(t.clock.now, t.p["start_ns"] / chain.NS + 1)
    t.step()
    assert len(t.count) == 1
    keeper = t.keeper
    record = dict(
        ticket=ticket["sha256"],
        authority="NONE",
        status="DONE",
        quiescent=True,
        evidence=s.dg("end"),
        programme=t.host.trusted,
        readbacks=[s.dg(day) for day in days],
        next_effect=s.dg("effect"),
    )

    effect = s.sealed(
        dict(
            ticket=ticket["sha256"],
            programme=t.host.trusted,
            authority="NONE",
            evidence=record["evidence"],
            readbacks=list(record["readbacks"]),
        )
    )
    record["next_effect"] = effect["sha256"]

    def anchor():
        packet = s.sealed(record)
        keeper.original = lambda pin: effect if pin == effect["sha256"] else packet
        keeper.retained = packet["sha256"]
        t.retained[space.VERSION + "/" + profile["cycle"] + "/terminal"] = keeper.retained

    anchor()
    with pytest.raises(ValueError, match="DUTY_UNMEASURED"):
        space.complete(ticket, keeper=keeper, trusted=keeper.retained, programme=t.host)
    assert space.monitor(ticket) == "OK"
    # Simulate the independent reader only after proving the real unfinished day is rejected.
    monkeypatch.setattr(chain.subject.Programme, "readback", lambda self, key: s.sealed(str(key)))
    record["readbacks"].reverse()
    anchor()
    with pytest.raises(ValueError, match="STORAGE_EFFECT"):
        space.complete(ticket, keeper=keeper, trusted=keeper.retained, programme=t.host)
    record["readbacks"].reverse()
    anchor()
    assert (
        space.complete(ticket, keeper=keeper, trusted=keeper.retained, programme=t.host)
        == "RELEASED"
    )
    assert space.complete(ticket, keeper=keeper, trusted=keeper.retained) == "RELEASED"
    keeper.original = lambda pin: s.sealed(record)
    with pytest.raises(ValueError, match="SEAL"):
        space.complete(ticket, keeper=keeper, trusted=keeper.retained)


def test_snapshot_and_interrupted_release(cycle, monkeypatch):
    t = cycle
    space._access(t.ticket, create=True)
    t.pressure.free = 8 * GIB
    snapshot = space.snapshot(t.ticket)
    assert snapshot["status"] == "STORAGE_STOP"
    [info] = snapshot["volumes"].values()
    assert info["free_bytes"] == 8 * GIB and info["planned_bytes"] == sum(
        t.ticket["body"]["volumes"].values()
    )
    keeper, packet = terminal(t.ticket)
    with monkeypatch.context() as mp:

        def interrupt(*args):
            raise OSError("interrupted")

        mp.setattr(ledger, "_save", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            space.complete(t.ticket, keeper=keeper, trusted=packet["sha256"])
    with pytest.raises(ValueError, match="CYCLE_CLOSED"):
        space.monitor(t.ticket)
    for _ in range(2):
        assert space.complete(t.ticket, keeper=keeper, trusted=packet["sha256"]) == "RELEASED"


def test_no_detached_resume(cycle):
    t = cycle

    def pause():
        if any(t.heads.values()):
            raise RuntimeError("interrupt")

    with pytest.raises(RuntimeError, match="interrupt"):
        t.run(guard=pause)
    with pytest.raises(ValueError, match="STORAGE_GUARD"):
        boot.advance(t.items[0]["root"], trusted=next(iter(t.heads.values())), guard=lambda: None)
    assert not t.history


def test_old_work_directory_rejected_before_claim(cycle):
    t = cycle
    Path(next(iter(t.profile["days"].values()))).mkdir(mode=0o700)
    with pytest.raises(ValueError, match="STORAGE_WORK"):
        t.run()
    assert not t.history and not list(t.budget.iterdir())


def test_unpriced_day_and_ticket_replacement(cycle):
    t = cycle
    space._access(t.ticket, create=True)
    days = [
        dict(
            proposal=dict(body=dict(study=dict(storage=t.ticket))),
            preview=dict(body=dict(open_ns=int(day))),
        )
        for day in t.profile["days"]
    ]
    plan = dict(days=days, office=[t.profile["office"]], vault=[t.profile["vault"]])
    assert space.check_programme(plan) == t.ticket
    with pytest.raises(ValueError, match="STORAGE_SCOPE"):
        space.check_programme(dict(plan, days=days + days[-1:]))
    del days[1]["proposal"]["body"]["study"]["storage"]
    with pytest.raises(ValueError, match="STORAGE_MIXED"):
        space.check_programme(plan)
    with pytest.raises(ValueError, match="STORAGE_GUARD"):
        space.Guard(lambda: None, s.dg("other"), t.packet["body"])


@pytest.mark.parametrize("held", [(0,), (1,), (0, 1)])
def test_incomplete_requires_all_cold_receipts(pair, pressure, monkeypatch, held):
    t = pair
    ticket, days, profile = _register_pair(t)
    keeper = t.keeper
    address = space.VERSION + "/" + profile["cycle"] + "/terminal"
    host = t.host
    packets = {}
    # Substitute only single-day source checks, not the programme or the reservation.
    for i, (key, entry) in enumerate(zip(days, host._plan()["days"], strict=True)):
        stamp = dict(manifest=s.dg([key, "manifest"]), report=s.dg([key, "report"]))
        status = "HOLD_RESEARCH" if i in held else "MEASURED"
        host._put(key + "/end", dict(stamp, status=status), lambda: None)
        body = dict(stamp, authority="NONE", preview=entry["preview"]["sha256"])
        if i not in held:
            packet = s.sealed(
                dict(
                    body,
                    status="READBACK_ONLY",
                    day=dict(open_ns=int(key), status=status),
                    edge=dict(status="AWAITING_REPLICATION", authority="NONE"),
                )
            )
            host._put(
                key + "/readback",
                dict(
                    status="READBACK_ONLY",
                    report=stamp["report"],
                    readback=packet["sha256"],
                    wake_ns=None,
                ),
                lambda: None,
            )
        else:
            packet = s.sealed(dict(body, open_ns=int(key), status=status))
            host._put(key + "/deferred", packet["sha256"], lambda: None)
        packets[int(key)] = packet
    monkeypatch.setattr(
        chain.subject.Programme, "day_close", lambda self, opening: packets[opening]
    )
    ledger = host.series_close()
    assert ledger["body"]["status"] == "INCOMPLETE"
    for i, row in enumerate(ledger["body"]["days"]):
        assert ("edge" in row) == (i not in held)
        assert "replication" not in row
    assert [
        i for i, d in enumerate(ledger["body"]["days"]) if d["status"] == "HOLD_RESEARCH"
    ] == list(held)

    def bind(proof, **changes):
        record = dict(
            ticket=ticket["sha256"],
            status="INCOMPLETE",
            authority="NONE",
            programme=host.trusted,
            quiescent=True,
            evidence=proof["sha256"],
        )
        record.update(changes)
        end = s.sealed(record)
        keeper.original = {p["sha256"]: p for p in (proof, end)}.__getitem__
        t.retained[address] = end["sha256"]
        return end["sha256"]

    def finish(pin, programme=host):
        return space.complete(ticket, keeper=keeper, trusted=pin, programme=programme)

    for change in (
        dict(learning_effect_confirmed=True),
        dict(days=ledger["body"]["days"][1:]),
        dict(days=ledger["body"]["days"][::-1]),
        dict(pairs=["fabricated"]),
    ):
        with pytest.raises(ValueError, match="STORAGE_INCOMPLETE"):
            finish(bind(s.sealed(dict(ledger["body"], **change))))
        assert space.monitor(ticket) == "OK"
    with pytest.raises(ValueError, match="STORAGE_INCOMPLETE"):
        finish(bind(ledger, next_effect=s.dg("fake")))
    with pytest.raises(ValueError, match="STORAGE_TERMINAL"):
        finish(bind(ledger, quiescent=False))
    pin = bind(ledger)
    with pytest.raises(ValueError, match="STORAGE_PROGRAMME"):
        finish(pin, None)
    key = list(days)[held[-1]]
    receipt = t.vault / key / "deferred.json"
    original = receipt.read_bytes()
    receipt.unlink()
    with pytest.raises(ValueError, match="DUTY_LOST"):
        finish(pin)
    assert space.monitor(ticket) == "OK"
    receipt.write_bytes(original)
    assert finish(pin) == "RELEASED"
    assert finish(pin, None) == "RELEASED"
    with pytest.raises(ValueError, match="CYCLE_CLOSED"):
        space.monitor(ticket)
