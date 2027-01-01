"""Artificial clocks and replies, private host only. No venue or operational evidence."""

from copy import deepcopy
from dataclasses import replace
import json
from types import SimpleNamespace
import pytest

from scripts.ops import offline_schedule_funding_v2 as f
from tests.learning import test_stunde_null_schedule_qualification_v1 as q
from tests.learning.test_stunde_null_schedule_qualification_v1 import (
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
    prepared as prepared,
)

s, ctx, NS, MIN, MS, host = f.s, f.ctx, f.NS, f.MIN, f.MS, q.subject
PERIOD = 480 * MIN
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def reply(native, at, now, history=False, **updates):
    row = dict(
        instId=native,
        instType=f.products.slot(native).instrument_type,
        fundingTime=str(at // MS),
        fundingRate="-0.0002",
    )
    if history:
        row.update(realizedRate="0.0003")
    else:
        row.update(
            method="current_period",
            ts=str(now // MS),
            minFundingRate="-0.02",
            maxFundingRate="0.02",
            prevFundingTime=str((at - PERIOD) // MS),
            nextFundingTime=str((at + PERIOD) // MS),
        )
    row.update(updates)
    return json.dumps(dict(code="0", data=[row]))


def sample(native, now, opening):
    due = opening - ((opening - now - 1) // PERIOD) * PERIOD

    def page(history):
        when = due - PERIOD if history else due
        return dict(
            request=f.request(native, 0, history),
            status=200,
            sent_ns=now,
            received_ns=now,
            raw=reply(native, when, now, history),
        )

    return dict(current=page(False), previous=page(True))


def template(t):
    native = t.chosen["native"]
    plan = deepcopy(t.plan)
    spec = plan["study"]
    spec["qualification"]["days"][t.key][native]["calendar"] = None
    spec["journal"]["funding"][t.key][native] = None
    opening = t.p["lock_before_ns"]
    a, b = opening + 3 * PERIOD, opening + 4 * PERIOD
    terms = plan["windows"][t.key]
    for k in ("first_close", "second_close"):
        del terms[k]
    terms["search_at"] = ctx._iso(a + 420 * MIN)
    now = host.now()
    policy = dict(
        schema=f.VERSION,
        issuer="fixture",
        reference="no evidence",
        known=ctx._iso(now),
        max_age_ns=5 * NS,
        lead_ns=10 * NS,
        bounds=dict(A=[a - MIN, a + MIN], B=[b - MIN, b + PERIOD]),
    )
    packet = s.sealed(dict(plan=plan, policy=policy))
    pages = {native: sample(native, now - NS, opening)}
    snapshot = s.sealed(dict(template=packet["sha256"], authority="NONE", pages=pages))
    return packet, snapshot


def compile_one(packet, source):
    return f.compile_day(packet, source, trusted=packet["sha256"], snapshot_pin=source["sha256"])


def bind(t):
    packet, source = template(t)
    compiled, docs = compile_one(packet, source)
    t.plan.clear()
    t.plan.update(compiled["body"])
    t.spec = t.plan["study"]
    for native, doc in docs.items():
        t.bodies[0]["options"][native].update(doc)
    t.packet = t.propose()
    t.host = replace(t.host, trusted=t.packet["sha256"])
    entry = t.packet["body"]["days"][0]
    t.p = entry["preview"]["body"]
    q.sign(t, entry, t.bodies[0])
    t.retained.update(q.q.anchors(t.p, t.bodies[0]))
    t.file()
    return entry


@pytest.mark.parametrize("phase", ["A", "B"])
def test_missing_declared_anchor(prepared, phase):
    t = prepared
    [rule] = t.spec["qualification"]["days"][t.key].values()
    rule["calendar"]["events"].remove(t.p["windows"][phase]["register_before_ns"] // NS)
    t.packet = t.propose()
    entry = t.packet["body"]["days"][0]
    q.sign(t, entry, t.bodies[0])
    t.file()
    with pytest.raises(ValueError, match="QUAL_FUNDING_ANCHORS"):
        host.review(t.packet, trusted=t.packet["sha256"], keeper=t.keeper)
    assert not t.count


def test_collect(prepared, monkeypatch):
    t = prepared
    packet, source = template(t)
    [pair] = source["body"]["pages"].values()
    calls = []

    class Connection:
        def __init__(self, address, timeout):
            assert address == "eea.okx.com" and 0 < timeout <= 15

        def request(self, method, uri):
            assert method == "GET"
            calls.append(uri)

        def getresponse(self):
            k = "current" if len(calls) == 1 else "previous"
            return SimpleNamespace(status=200, read=lambda _: pair[k]["raw"].encode())

        def close(self):
            pass

    monkeypatch.setattr(f.prep, "HTTPSConnection", Connection)
    now = host.now()
    monkeypatch.setattr(f.prep, "clock", lambda: now - NS)
    args = dict(trusted=packet["sha256"], limiter=SimpleNamespace(wait=lambda: None))
    with pytest.raises(ValueError, match="STOP"):
        f.acquire(packet, **args, veto=lambda: True)
    assert not calls
    assert f.acquire(packet, **args, veto=lambda: False) == source
    assert len(calls) == 2 and "history" in calls[-1]


@pytest.mark.parametrize(
    "fault",
    [
        "age",
        "wrong",
        "missing",
        "rebook",
        "anchor",
        "noA",
        "noB",
        "forecast",
        "second",
        "late",
        "previous",
    ],
)
def test_cannot_infer_or_move(prepared, fault):
    t = prepared
    packet, source = template(t)
    doc = packet["body"]
    p = doc["policy"]
    spec = doc["plan"]["study"]
    options = spec["qualification"]["days"][t.key]
    [native] = options
    [pair] = source["body"]["pages"].values()
    page = pair["current"]
    if fault == "age":
        p["max_age_ns"] = 1
    if fault == "wrong":
        page["request"]["query"]["instId"] = "OTHER"
    if fault == "missing":
        source["body"]["pages"].clear()
    if fault == "rebook":
        doc["plan"]["windows"][t.key]["first_close"] = ctx._iso(t.p["lock_before_ns"])
    if fault == "anchor":
        spec["windows"][t.key]["start"] = ctx._iso(t.p["lock_before_ns"] + 2 * MIN)
    if fault == "noA":
        p["bounds"]["A"] = [1, 2]
    if fault == "noB":
        p["bounds"]["B"] = [1, 2]
    if fault == "forecast":
        page["raw"] = page["raw"].replace("nextFundingTime", "other")
    if fault == "late":
        pair["previous"]["received_ns"] = host.now() + 1
    if fault == "previous":
        pair["previous"]["raw"] = reply(native, host.now(), host.now(), True)
    if fault == "second":
        alt = "SOL-USD_UM_XPERP-310919"
        options[alt] = deepcopy(options[native])
        spec["journal"]["funding"][t.key][alt] = None
        source["body"]["pages"][alt] = sample(alt, host.now() - NS, t.p["lock_before_ns"] + MIN)
    packet = s.sealed(doc)
    source["body"]["template"] = packet["sha256"]
    with pytest.raises((ValueError, KeyError)):
        compile_one(packet, s.sealed(source["body"]))
    assert not t.count


@pytest.fixture
def live_case(prepared, monkeypatch):
    t = prepared
    entry = bind(t)
    t.start()
    t.clock.now = max(t.clock.now, t.p["start_ns"] / NS + 1)
    first, second = t.step()
    assert first["status"] in ("WAIT_SIGNAL", "WAIT_CALENDAR"), first
    assert second["status"] == "SCHEDULED" and len(t.count) == 1
    t.manifest = host.read(t.folder, "source/manifest.json")
    t.calls = []
    t.changes = {}
    t.entry = entry
    t.dates = t.p["options"][t.chosen["native"]]["funding"]["anchors_ns"]

    def capture(query, guard, now, deadline):
        guard()
        native = query["query"]["instId"]
        history = "history" in query["path"]
        at = t.at
        t.calls.append((native, at, history))
        return dict(
            request=query,
            status=200,
            sent_ns=now(),
            received_ns=now(),
            raw=reply(native, at, now(), history, **t.changes),
        )

    monkeypatch.setattr(f, "_capture", capture)

    def advance(role):
        return f.advance(
            replace(t.host),
            entry,
            t.manifest,
            role,
            t.sign(role) if role in f.ROLES else None,
            lambda: None,
            host.now,
        )

    t.advance = advance
    t.at = t.dates["08c"]
    t.clock.now = t.p["preparation_ns"] // NS - 5
    return t


def test_all_anchors_and_cold(live_case):
    t = live_case
    assert t.dates["08c"] == t.p["lock_before_ns"]
    assert t.dates["A"] == t.at + 3 * PERIOD and t.dates["B"] == t.at + 4 * PERIOD
    for phase in ("08c", "A", "B"):
        t.at = t.dates[phase]
        if phase != "08c":
            t.clock.now = t.at // NS - 5
        for history in (False, True):
            if history:
                t.clock.now = t.at // NS + 1
            r = t.advance("witness")
            assert r["status"] == "WAIT_FUNDING"
            assert t.advance("author")["status"] == "WAIT_FUNDING"
            final = t.advance("witness")
    assert len(t.calls) == 12 and t.advance("reader") == final and len(t.calls) == 12
    assert f.audit(t.host, t.manifest, lambda: False, final=True) == final
    assert len(t.calls) == 12
    assert all(
        v["realized"] == "0.0003" and v["expected"] == "-0.0002"
        for v in final["settlements"].values()
    )
    del t.retained[t.key + "/funding/A/current/author"]
    with pytest.raises(ValueError, match="DUTY_RECEIPT"):
        t.advance("reader")


def test_host_wait(live_case):
    t = live_case

    def poll(role):
        [row] = replace(t.host).poll(role, sign=t.sign(role), opening=int(t.key))["body"]["days"]
        return row

    assert poll("witness")["status"] == "WAIT_FUNDING"
    assert poll("author")["kind"] == "current"
    assert len(t.calls) == 1
    t.clock.now = t.p["preparation_ns"] / NS
    assert poll("witness")["reason"] == "S4_SCHEDULE_FUNDING_MISSED"


@pytest.mark.parametrize(
    "fault", ["time", "instrument", "type", "stale", "revision", "native", "replay"]
)
def test_stop(live_case, fault):
    t = live_case
    if fault == "time":
        t.changes["fundingTime"] = str((t.at + MIN) // MS)
    if fault == "instrument":
        t.changes["instId"] = "OTHER"
    if fault == "type":
        t.changes["instType"] = "FUTURES"
    if fault == "stale":
        t.changes["ts"] = str((host.now() - 6 * NS) // MS)
    if fault == "native":
        t.manifest["first"][t.key]["choice"]["native"] = "OTHER"
    if fault == "revision":
        t.advance("author")
        t.advance("witness")
        t.clock.now = t.at // NS + 1
        t.advance("author")
        t.changes["realizedRate"] = "0"
    if fault == "replay":
        t.advance("author")
        t.clock.now -= 1
    with pytest.raises((ValueError, KeyError)):
        t.advance("witness" if fault == "revision" else "author")


def test_no_direct_drive(live_case):
    t = live_case
    kw = dict(trusted=s.dg(t.manifest), approval=t.approval, veto=lambda: False)
    with pytest.raises(ValueError, match="FUNDING_PROGRAMME"):
        host.supply.advance(t.folder, **kw)
    with pytest.raises(ValueError, match="FUNDING_INCOMPLETE"):
        host.supply.advance(t.folder, programme=t.host, **kw)
    with pytest.raises(ValueError, match="FUNDING_POLL"):
        host.supply.advance(t.folder, programme=t.host, event=object(), **kw)
    assert not t.calls


def test_witness_and_lag(live_case):
    t = live_case
    t.advance("author")
    t.advance("witness")
    t.clock.now = t.at // NS + 1
    t.changes["fundingTime"] = str((t.at - PERIOD) // MS)
    assert t.advance("author")["kind"] == "settled"
    assert not t.host._get(t.key + "/funding/08c/settled/author")
    t.changes.clear()
    t.advance("author")
    t.clock.now += 1
    assert t.advance("witness")["wake_ns"] == t.dates["A"] - 10 * NS
    assert len(t.calls) == 5


@pytest.mark.parametrize("phase", ["08c", "A", "B"])
def test_original_consumer_reconciliation(tmp_path, phase):
    native = "ADA-USD_UM_XPERP-310919"
    raw = {}
    ticks = {}
    for i, k in enumerate(("08c", "A", "B")):
        at = (1699920000 + 86400 * i) * NS
        raw[k] = reply(native, at, at + NS, True)
        ticks[k] = f.parse(native, raw[k], history=True)
    window = dict(native=native)
    filename, _ = f.trace.public._paths(window)
    binding = dict(days={"day": window}, paths=[[str(tmp_path / p)] for p in ("author", "witness")])
    paths = {}
    for item in binding["paths"]:
        path = tmp_path / item[0] / filename
        path.parent.mkdir(parents=True, mode=0o700)
        s.publish_v1(path, dict(pages=[dict(role="funding", body=raw["08c"])]))
        paths["08c"] = path
    for name, base in (("A", tmp_path), ("B", tmp_path / "stunde-null-handoff" / "successor")):
        stamp = ticks[name]["at_ns"] + MIN
        path = base / "candidate-shadow" / "observations" / f"{stamp}.json"
        path.parent.mkdir(parents=True, mode=0o700)
        s.publish_v1(path, dict(responses=dict(funding=dict(body=raw[name]))))
        paths[name] = path
    f.reconcile(binding, tmp_path, ticks)
    changed = deepcopy(ticks)
    changed[phase]["realized"] = changed[phase]["expected"]
    with pytest.raises(ValueError, match="RECONCILIATION"):
        f.reconcile(binding, tmp_path, changed)
    paths[phase].unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        f.reconcile(binding, tmp_path, ticks)


def test_late_attestation(live_case):
    t = live_case

    def slow(key, message):
        t.clock.now += 6
        return t.sign("author")(key, message)

    with pytest.raises(ValueError, match="FUNDING_LATE"):
        f.advance(t.host, t.entry, t.manifest, "author", slow, lambda: None, host.now)
    assert not t.host._get(t.key + "/funding/08c/current/author")


def test_forecast_does_not_authorize(live_case):
    t = live_case
    t.changes["nextFundingTime"] = str((t.at + 360 * MIN) // MS)
    t.advance("author")
    t.advance("witness")
    t.clock.now = t.at // NS + 1
    assert t.advance("supervisor")["kind"] == "settled"
    with pytest.raises(ValueError, match="INCOMPLETE"):
        f.audit(t.host, t.manifest, lambda: False, final=True)


def test_ten_minutes_stops_before_get(prepared):
    t = prepared
    packet, _ = template(t)
    plan = packet["body"]["plan"]
    grid = plan["study"]["windows"][t.key]
    grid["start"] = ctx._iso(t.p["due_ns"] + 11 * MIN)
    packet = s.sealed(packet["body"])
    with pytest.raises(ValueError, match="FUNDING_TIMING_CONFLICT"):
        f.acquire(
            packet,
            trusted=packet["sha256"],
            veto=lambda: False,
            limiter=SimpleNamespace(wait=lambda: pytest.fail("network")),
        )
    assert not t.count


def test_resealed_change_before_selection(prepared):
    t = prepared
    bind(t)
    [rule] = t.spec["qualification"]["days"][t.key].values()
    rule["calendar"]["events"].pop()
    with pytest.raises(ValueError, match="FUNDING_CANDIDATES"):
        t.propose()
    assert not t.count


def test_roles_remain_until_last_settlement(live_case, monkeypatch):
    t = live_case
    # Simulate the old study producer being finished before the two later windows.
    monkeypatch.setattr(host.Programme, "_external", lambda *a: dict(status="CLOSED", wake_ns=None))

    def poll(role):
        [row] = replace(t.host).poll(role, sign=t.sign(role), opening=int(t.key))["body"]["days"]
        return row

    for phase in ("08c", "A", "B"):
        t.at = t.dates[phase]
        if phase != "08c":
            t.clock.now = t.at // NS - 5
        author = poll("author")
        assert author["status"] == "WAIT_FUNDING" and author["phase"] == phase
        assert poll("witness")["wake_ns"] == t.at
        t.clock.now = t.at // NS + 1
        assert poll("author")["kind"] == "settled"
        witness = poll("witness")
        if phase == "B":
            assert witness["status"] == poll("author")["status"] == "CLOSED"
        else:
            assert witness["status"] == "SCHEDULED"
    assert len(t.calls) == 12 and len(t.count) == 1
    assert (
        f.audit(replace(t.host), t.manifest, lambda: False, final=True)["proof"]
        == t.advance("reader")["proof"]
    )


def test_common_grid_and_first_permitted(prepared):
    packet, source = template(prepared)
    plan = packet["body"]["plan"]
    key = prepared.key
    spec = plan["study"]
    [native] = spec["qualification"]["days"][key]
    other = "ADA-USD_UM_XPERP-310919"
    t = prepared.p["lock_before_ns"]
    pair = sample(other, host.now() - NS, t)
    page = pair["current"]
    raw = json.loads(page["raw"])
    [row] = raw["data"]
    row["nextFundingTime"] = str(int(row["fundingTime"]) + PERIOD // (MS * 2))
    page["raw"] = json.dumps(raw)
    grid = deepcopy(spec)
    grid["qualification"]["days"][key][other] = dict(
        calendar=dict(events=f._events(other, pair, packet["body"]["policy"]))
    )
    grid["journal"]["funding"][key][other] = None
    grid["qualification"]["days"][key][native]["calendar"] = dict(
        events=f._events(native, source["body"]["pages"][native], packet["body"]["policy"])
    )
    timing = deepcopy(packet["body"]["policy"])
    timing["bounds"]["A"][0] = t + 2 * PERIOD
    assert f._choose(grid, key, t + 3 * PERIOD + 420 * MIN, timing) == {
        "08c": t,
        "A": t + 3 * PERIOD,
        "B": t + 4 * PERIOD,
    }
    timing["bounds"]["B"] = [t + 4 * PERIOD + MIN, t + 5 * PERIOD]
    assert f._choose(grid, key, t + 3 * PERIOD + 420 * MIN, timing)["B"] == t + 5 * PERIOD


def _round_capture(monkeypatch, response):
    cutoff = 1893456000 * NS + 60 * MIN
    now = [cutoff - 30 * NS]
    calls = []
    waits = []

    def capture(query, guard, clock, deadline):
        assert deadline == cutoff
        guard()
        native = query["query"]["instId"]
        history = query["path"].endswith("-history")
        calls.append((native, history))
        raw = response(native, history, cutoff, calls.count((native, history)))
        return dict(request=query, status=200, raw=raw, sent_ns=clock(), received_ns=clock())

    monkeypatch.setattr(f, "_capture", capture)
    monkeypatch.setattr(f.prep, "clock", lambda: now[0])
    monkeypatch.setattr(
        f.prep.fresh,
        "time",
        SimpleNamespace(sleep=lambda s: now.__setitem__(0, now[0] + round(s * NS))),
    )
    policy = dict(
        known=ctx._iso(cutoff), max_age_ns=387 * NS, bounds={"A": [cutoff + 2 * PERIOD] * 2}
    )
    limits = dict(retry_ns=800 * MS, attempts=3)
    limiter = SimpleNamespace(wait=lambda: waits.append(now[0]))
    return SimpleNamespace(
        policy=policy,
        limits=limits,
        calls=calls,
        waits=waits,
        limiter=limiter,
        now=now,
        cutoff=cutoff,
    )


def test_calendar_rounds_preserve_first_success_and_retry_only_pending_page(monkeypatch):
    x, y, z = "SOL-USD_UM_XPERP-310919", "ADA-USDT-SWAP", "ETH-USDT-SWAP"

    def response(name, history, cutoff, attempt):
        if name == y and history and attempt == 1:
            return json.dumps(dict(code="0", data=[]))
        age = 387 * NS + (MS if name == x and attempt == 1 else 0)
        return reply(name, cutoff - 60 * MIN + (0 if history else PERIOD), cutoff - age, history)

    t = _round_capture(monkeypatch, response)
    pages = f._snapshot_pages([z, y, x], t.policy, t.limits, lambda: None, t.limiter)
    assert t.calls == [
        (x, False),
        (y, False),
        (y, True),
        (z, False),
        (z, True),
        (x, False),
        (x, True),
        (y, True),
    ]
    assert len(t.waits) == len(t.calls) and t.waits[-1] - t.waits[0] == 800 * MS
    assert len(pages[x]["current"]["rejected"]) == len(pages[y]["previous"]["rejected"]) == 1
    assert not pages[x]["previous"]["rejected"] and not pages[y]["current"]["rejected"]
    for native, pair in pages.items():
        f._events(native, pair, t.policy, t.limits)
    early = deepcopy(pages[x])
    early["current"]["sent_ns"] -= 1
    with pytest.raises(ValueError, match="FUNDING_ATTEMPT_CLOCK"):
        f._events(x, early, t.policy, t.limits)
    changed = deepcopy(pages[x])
    changed["current"]["rejected"][0]["raw"] = changed["current"]["raw"]
    with pytest.raises(ValueError, match="FUNDING_FIRST"):
        f._events(x, changed, t.policy, t.limits)


@pytest.mark.parametrize("fault", ["exhausted", "wrong", "future", "veto", "late"])
def test_calendar_round_failure_never_returns_subset(monkeypatch, fault):
    x, y = "ADA-USDT-SWAP", "ETH-USDT-SWAP"

    def response(name, history, cutoff, attempt):
        stamp = cutoff - (388 if name == x else 100) * NS
        if name == x and fault == "future":
            stamp = cutoff - NS
        if name == x and fault == "wrong":
            name = y
        return reply(name, cutoff - 60 * MIN + (0 if history else PERIOD), stamp, history)

    t = _round_capture(monkeypatch, response)

    def guard():
        if fault == "veto" and len(t.calls) >= 3:
            raise ValueError("VETO")

    if fault == "late":
        t.limiter.wait = lambda: t.now.__setitem__(0, t.cutoff)
    errors = dict(
        exhausted="FUNDING_EXHAUSTED",
        wrong="FUNDING_NATIVE",
        future="FUNDING_AGE",
        veto="VETO",
        late="FUNDING_LATE",
    )
    with pytest.raises(ValueError, match=errors[fault]):
        f._snapshot_pages([x, y], t.policy, t.limits, guard, t.limiter)
    if fault == "exhausted":
        assert t.calls == [(x, False), (y, False), (y, True), (x, False), (x, False)]
        assert t.waits[-1] - t.waits[0] == 1600 * MS
    else:
        assert len(t.calls) == dict(wrong=1, future=1, veto=3, late=0)[fault]


def test_calendar_without_freshness_retains_order_and_wire_format(monkeypatch):
    def response(name, history, cutoff, attempt):
        return reply(
            name, cutoff - 60 * MIN + (0 if history else PERIOD), cutoff - 40 * NS, history
        )

    names = ["SOL-USD_UM_XPERP-310919", "ADA-USDT-SWAP"]
    t = _round_capture(monkeypatch, response)
    pages = f._snapshot_pages(names, t.policy, None, lambda: None, t.limiter)
    assert t.calls == [(n, h) for n in sorted(names) for h in (False, True)]
    assert all("rejected" not in p for pair in pages.values() for p in pair.values())
