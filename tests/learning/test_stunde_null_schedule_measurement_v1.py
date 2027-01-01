"""Only unit specimens in disposable test directories. Never operating evidence."""

import time
from copy import deepcopy

import pytest

from scripts.ops import offline_schedule_admission_v1 as a
from scripts.ops import offline_schedule_measurement_v1 as m

s = a.s
NS = 10**9


def confirmation(cycle, grant, now, roster):
    days = []
    for i in range(2):
        opening = (now // s.DAY + 2 + i) * s.DAY
        first = opening + 3 * s.DAY + s.MIN
        days.append(
            dict(
                open_ns=opening,
                start_ns=opening - 2 * s.MIN,
                development_ns=opening - s.MIN,
                observation_start_ns=first - s.DAY,
                observation_end_ns=first - s.DAY + 959 * s.MIN,
                first_close_ns=first,
                second_close_ns=first + 480 * s.MIN,
                search_ns=first + 380 * s.MIN,
                universe=s.dg(sorted(roster)),
                slot=5,
                journal_lead_ns=40 * NS,
            )
        )
    limits = dict(
        start_reserve_ns=10 * NS,
        shutdown_ns=now + 8 * s.DAY,
        stop_reserve_ns=s.MIN,
        archive_reserve_ns=s.MIN,
        calendar_end_ns=grant["until_ns"] - grant["timeout_ns"],
    )
    reserve = dict(bytes=dict.fromkeys(m.storage.BOUNDS, 0), **dict.fromkeys(a.COSTS, 0))
    reserve["replay_ns"] = 3
    return a.propose(
        cycle=cycle,
        generation=grant["generation"],
        revision=grant["revision"],
        known_ns=grant["known_ns"] - 1,
        start_ns=now + 30 * NS,
        days=days,
        occupied=[],
        limits=limits,
        reserve=reserve,
        volumes={str(grant["budget"][1]): 2**45},
        ceiling=dict(
            bytes=dict.fromkeys(m.storage.BOUNDS, 2**20),
            primary_bytes=2**24,
            witness_bytes=2**23,
            overhead_ns=NS,
            replay_ns=NS,
        ),
    )


def specimens(root, scope, day):
    roots = {}
    for key in m.SIZES:
        path = root / key
        path.mkdir(mode=0o700, parents=True)
        (path / "sample").write_bytes(key.encode())
        roots[key] = m.storage._identity(str(path))
    return dict(
        scope=scope,
        day=day,
        roots=roots,
        veto=lambda: False,
        expected={k: s.dg(k) for k in m.TIMES},
        readers={k: lambda k=k: k for k in m.TIMES},
    )


def test_independent_confirmation():
    now = time.time_ns()
    cycle = s.dg("cycle")
    g = dict(
        generation=1,
        revision="a" * 40,
        known_ns=now,
        until_ns=now + 10 * s.DAY,
        timeout_ns=5 * NS,
        budget=["/", 1, 2],
        binding=dict(cycle=cycle),
    )
    original = confirmation(cycle, g, now, ["a", "b"])
    g["calendar"] = original
    assert a.confirm(g, original["sha256"]) == original["body"]
    for change in (dict(known_ns=now - 1), dict(generation=2), dict(until_ns=g["until_ns"] - 1)):
        with pytest.raises(ValueError, match="CONTROL_CALENDAR"):
            a.confirm(dict(g, **change), original["sha256"])
    with pytest.raises(ValueError, match="CONTROL_CALENDAR"):
        a.confirm(g, s.dg("other"))
    for field in ("observation_start_ns", "observation_end_ns", "open_ns", "start_ns"):
        body = deepcopy(original["body"])
        body["days"][1][field] += 1
        with pytest.raises(ValueError, match="CALENDAR"):
            a.bound(dict(g, calendar=s.sealed(body)))


def test_full_scope(tmp_path):
    scope = s.dg("scope")
    grant = dict(known_ns=time.time_ns())
    spec = specimens(tmp_path, scope, s.DAY)
    p = m.capture(**spec)
    q = m.capture(**dict(spec, day=2 * s.DAY))
    approved = dict(days=[dict(open_ns=i * s.DAY) for i in (1, 2)])
    cutoff = q["body"]["known_ns"]
    data = m.observations([p, q], approved, scope, cutoff, grant)
    assert len(data[0]["observed"]["bytes"]) == 38
    assert data[0]["observed"]["bytes"]["packet"] >= len("packet")
    for samples, ref, until in (
        ([p], scope, cutoff),
        ([q, p], scope, cutoff),
        ([p, q], scope, cutoff - 1),
        ([p, q], s.dg("wrong"), cutoff),
        ([data[0]], scope, cutoff),
    ):
        with pytest.raises(ValueError, match="METER"):
            m.observations(samples, approved, ref, until, grant)
    for k in m.SIZES:
        damaged = deepcopy(p["body"])
        del damaged["inventory"][k]
        with pytest.raises(ValueError, match="METER"):
            m.observations([s.sealed(damaged), q], approved, scope, cutoff, grant)
    with pytest.raises(ValueError, match="METER_ALIAS"):
        m.capture(**dict(spec, roots=dict(spec["roots"], paper2=spec["roots"]["shadow1"])))
    with pytest.raises(ValueError, match="METER_VETO"):
        m.capture(**dict(spec, veto=lambda: True))
    with pytest.raises(ValueError, match="METER_READBACK"):
        m.capture(**dict(spec, readers=dict(spec["readers"], replay_ns=lambda: "wrong")))

    def change():
        (tmp_path / "slot3" / "sample").write_text("changed")
        return "replay_ns"

    with pytest.raises(ValueError, match="METER_CHANGED"):
        m.capture(**dict(spec, readers=dict(spec["readers"], replay_ns=change)))


def test_longer_cycle_and_reserves():
    now = time.time_ns()
    cycle = s.dg("three")
    g = dict(
        generation=1,
        revision="a" * 40,
        known_ns=now,
        until_ns=now + 10 * s.DAY,
        timeout_ns=5 * NS,
        budget=["/", 1, 2],
        binding=dict(cycle=cycle),
    )
    body = confirmation(cycle, g, now, ["a", "b"])["body"]
    body["days"].append(
        {
            k: v + s.DAY if k.endswith("_ns") and k != "journal_lead_ns" else v
            for k, v in body["days"][-1].items()
        }
    )
    assert len(a.bound(dict(g, calendar=s.sealed(body)))["days"]) == 3
    order = dict(
        plan=dict(body={}),
        calendar=dict(days=deepcopy(body["days"])),
        entries=[{}] * 3,
        terms={str(x["open_ns"]): {} for x in body["days"]},
    )
    for delta in (0, 1):
        changed = deepcopy(order)
        changed["calendar"]["days"][0]["open_ns"] += delta
        changed["terms"].pop(str(body["days"][0]["open_ns"]))
        with pytest.raises(ValueError, match="CALENDAR_MISMATCH"):
            a.match(changed, dict(g, calendar=s.sealed(body)), int)
    booking = body["days"][0]
    within = dict(body, start_ns=booking["start_ns"] + NS)
    assert a.bound(dict(g, calendar=s.sealed(within)))["start_ns"] == within["start_ns"]
    with pytest.raises(ValueError, match="CALENDAR_WINDOW"):
        a.bound(dict(g, calendar=s.sealed(dict(body, start_ns=booking["development_ns"]))))
    for key in (*m.SIZES, *m.TIMES):
        bad = deepcopy(body)
        for mask in ("reserve", "ceiling"):
            if key in m.storage.BOUNDS:
                bad[mask]["bytes"][key] = 1
            else:
                bad[mask][key] = 1
        with pytest.raises(ValueError, match="CALENDAR_RESERVE"):
            a.bound(dict(g, calendar=s.sealed(bad)))
    late = deepcopy(body)
    late["limits"]["shutdown_ns"] = late["days"][-1]["second_close_ns"] + 360 * s.MIN
    with pytest.raises(ValueError, match="CALENDAR_WINDOW"):
        a.bound(dict(g, calendar=s.sealed(late)))
    bad = deepcopy(body)
    bad["days"][0]["journal_lead_ns"] = 2 * s.DAY
    with pytest.raises(ValueError, match="CALENDAR_WINDOW"):
        a.bound(dict(g, calendar=s.sealed(bad)))
