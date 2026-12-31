"""Only synthetic public replies, local clocks, ephemeral keys and Paper accounts."""

from copy import deepcopy
from dataclasses import asdict
from decimal import Decimal
import json
import math
from pathlib import Path

import pandas as pd
import pytest

from scripts.ops import offline_schedule_observer_v1 as subject
from scripts.ops import offline_schedule_supply_v1 as supply
from tests.learning import test_stunde_null_schedule_protocol_v1 as prior
from tests.learning.test_stunde_null_schedule_protocol_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    day as day,
    n1_path_reservation as n1_path_reservation,
    series as series,
    inbox as inbox,
    custody as custody,
    auto as auto,
    measured as measured,
    ready as ready,
    prepared as prepared,
    possible as possible,
    provision as provision,
)

s, ctx, prep, NS, ticks, sync = (
    subject.s,
    subject.ctx,
    subject.prep,
    subject.NS,
    subject.ticks,
    subject.sync,
)
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def configure(plan):
    [options] = plan["qualification"]["days"].values()
    [rule] = options.values()
    risk = dict(stop_ticks=100, closing_ticks=5, funding_bps=20)
    rule["profile"]["risk_policy"] = s.dg([ticks.VERSION, risk])
    rule["stride"] = 20
    opening = rule["calendar"]["events"][0]
    rule["calendar"]["events"][-1] = opening + 600
    for phase, offset in zip(rule["phases"], (83, 203), strict=True):
        phase.update(start=opening + offset, phase_known=opening + offset - 22)
    plan["channels"].update(ticks.ORIGINS)
    plan["observation"] = dict(schema=ticks.VERSION, lead_ns=14 * NS, risk=risk)


def variant(t, mp):
    original = supply._context
    fixture = prior.evidence.prior
    bars = fixture.offline._bars(960).drop(columns=["best_bid", "best_ask", "spread"])
    bars.index = pd.date_range("2023-11-13", periods=960, freq="min", tz="UTC")
    bars["decision_time"] = bars.index
    cfg = json.loads(s.CONFIG.read_bytes())["engine"]
    hashes = ctx.review.native.native_research_input_hashes_v1(bars, cfg)
    args = asdict(
        fixture.gap.adv._identity_request(
            git_sha=t.a.plan["revision"],
            strategy_params=cfg["economic_evaluation_v1"]["strategy_params"],
            dataset_digest=hashes["dataset_sha256"],
            **ctx.review.native.native_research_identity_sources_v1(
                cfg,
                instrument_id=t.chosen["instrument"],
                bars=bars,
                instrument_admission_mode=ctx.review._ADMISSION,
            ),
        )
    )

    def wrap(*a, **kw):
        receive = original(*a, **kw)

        def request(key, stage, parent):
            if stage == "design":
                parent["variant"] = args
            return receive(key, stage, parent)

        return request

    mp.setattr(supply, "_context", wrap)


def price(i, mark=False):
    if i < 4:
        return round(
            0.11 * (1 + i * 0.002 if mark else 1 - min(-i, 20) * 0.002 + max(0, -i - 20) * 0.0004),
            8,
        )
    return round(0.11 + 0.00001 * i + 0.004 * math.sin(i / 15) + 0.00025 * math.sin(i / 7), 8)


def snapshot(t, mp, at, index):
    t.clock.now = at - 14
    close = (at - 14) // 60 * 60
    prior.previous.pages(
        t.window["native"],
        (close + 60) * NS,
        mp,
        lambda n: setattr(t.clock, "now", t.clock.now + n),
    )
    conn = prep.HTTPSConnection
    old = conn.request

    def request(self, method, uri):
        old(self, method, uri)
        packet = json.loads(self.raw)
        rows = packet["data"]
        if "instruments?" in uri:
            rows[0]["minSz"] = "1"
        if "funding-rate" in uri:
            due = t.opening + (150 if at < t.opening + 150 else 600)
            last = t.opening + (0 if at < t.opening + 150 else 150)
            rows[0]["fundingTime"] = str((last if "history" in uri else due) * 1000)
            if "history" not in uri:
                rows[0].update(
                    prevFundingTime=str(last * 1000), nextFundingTime=str((due + 450) * 1000)
                )
        if "candles?" in uri:
            for r in rows:
                minute = (int(r[0]) // 1000 - t.opening) // 60
                r[1:5] = [str(price(minute, "mark-price-candles" in uri))] * 4
        if "books?" in uri:
            rows[0]["seqId"] += index * 10
            for side in ("asks", "bids"):
                for r in rows[0][side]:
                    r[0] = str(Decimal(r[0]) + index * Decimal(".001"))
        if "mark-price?" in uri:
            rows[0]["markPx"] = str(Decimal(rows[0]["markPx"]) + index * Decimal(".001"))
        self.raw = json.dumps(packet).encode()

    mp.setattr(conn, "request", request)


def closed_market(t, mp):
    first, _ = subject.public._grid(t.window)

    def page(endpoint, params, limiter):
        native = t.window["native"]
        if endpoint.endswith("/instruments"):
            data = [
                dict(
                    instId=native,
                    instType="SWAP",
                    ctType="linear",
                    ctValCcy=native.split("-")[0],
                    ctVal="0.1",
                    ctMult="1",
                    settleCcy="USDT",
                    listTime="1",
                    uly=native[:-5],
                )
            ]
        elif "funding" in endpoint:
            data = [
                dict(
                    instId=native,
                    instType="SWAP",
                    fundingRate=".00001",
                    fundingTime=str(first + delta),
                )
                for delta in (28800000, 0)
            ]
        else:
            n = (int(params["after"]) - first) // 60000
            data = []
            for i in reversed(range(max(0, n - int(params["limit"])), n)):
                v = price(i, endpoint.endswith("mark-price-candles"))
                spread = 0 if i < 4 else 0.0005
                row = [str(first + 60000 * i), str(v), str(v + spread), str(v - spread), str(v)]
                if endpoint.endswith("/history-candles"):
                    row += ["1000", "100", str(100 * v)]
                data.append([*row, "1"])
        return json.dumps(dict(code="0", data=data)).encode(), data

    mp.setattr(subject.public.public, "read_page", page)


def _observed(provision, monkeypatch):
    t = provision
    variant(t, monkeypatch)
    prior.configure(t, monkeypatch, adjust=configure, run=prior.collect)
    spec, lock = prior.publish(t)
    monkeypatch.setattr(ctx.start, "time_ns", t.clock.time_ns)
    monkeypatch.setattr(sync, "time", lambda: t.clock.now)

    def poll(role, stop=False):
        result = subject.requested(
            t.folder,
            trusted=t.trusted,
            veto=lambda: stop,
            role=role,
            sign=lambda channel, message: t.keys[role].sign(message).signature.hex(),
        )
        return result[t.case["request"]]["status"]

    assert t.receive(lock) is None
    with pytest.raises(ValueError, match="OBS_STOP"):
        poll("author", True)
    for p in sorted(spec["plans"].values(), key=lambda x: x["start"]):
        assert poll("author") == "WAIT_PHASE"
        t.clock.now = p["phase_known"]
        assert poll("author") == "WAIT_PHASE_CONFIRMATION"
        assert poll("witness") == "WAIT_PHASE_CONFIRMATION"
        assert t.receive(lock) is None
        for i in range(p["count"]):
            at = p["start"] + p["stride"] * i
            snapshot(t, monkeypatch, at, i)
            assert poll("author") == "WAIT_TICK"
            monkeypatch.setattr(prep, "HTTPSConnection", lambda *a, **kw: pytest.fail("reacquired"))
            t.clock.now = at
            assert poll("author") == "WAIT_TICK_CONFIRMATION"
            assert poll("witness") in ("WAIT_CAPTURE", "WAIT_PHASE", "WAIT_CLOSE")
    closed_market(t, monkeypatch)
    t.clock.now = t.opening + 57700
    for role, expected in zip(
        ("author", "witness") * 3,
        ("WAIT_PUBLIC", "WAIT_REPORT", "WAIT_REGISTER", "WAIT_AUTHOR", "SIGNED", "CONFIRMED"),
        strict=True,
    ):
        t.clock.now += 1
        assert poll(role) == expected
    t.clock.now += 10
    packet, pin, bars, cfg = t.receive(lock)
    return spec, lock, poll, packet, pin, bars, cfg


def test_to_reader(provision, monkeypatch):
    t = provision
    spec, lock, poll, packet, pin, bars, cfg = _observed(t, monkeypatch)
    assert packet["body"]["regime"]["failures"] == [False] * 960
    portfolio = packet["body"]["portfolio"]
    assert set(portfolio["tapes"]) == set(spec["plans"])
    for name, tape in portfolio["tapes"].items():
        assert len(tape) == 3
        assert all(r["orders"]["a"]["decision"] != r["orders"]["b"]["decision"] for r in tape)
        assert all(x["target"] == "0" for x in tape[-1]["orders"].values())
        assert len(portfolio["statements"][name]["statement"]["points"]) == 3
    assert t.receive(lock)[1] == pin
    j = t.folder / f"source/context/{t.case['request']}/observation/origins.json"
    origins = s.read_v1(j)
    assert len(origins["journal"]["entries"]) == 12
    for name, tape in portfolio["tapes"].items():
        assert origins["journal"]["datasets"][name]["actual"] == s.dg(tape)
    root = Path(t.bound["paths"][0][0])
    book = root / f"books/{s.dg(t.window)}.json"
    row = s.read_v1(book)
    row["value"]["rise"]["ticks"][0]["mark"] = "1"
    book.unlink()
    s.publish_v1(book, row)
    with pytest.raises(ValueError, match="STUDY_SOURCE"):
        t.receive(lock)
    topic = ["phase", spec["plans"]["rise"]["session"], lock["sha256"]]
    original = root / subject.trace.path_for(t.case, topic)
    original.unlink()
    with pytest.raises(ValueError, match="OBS_SIGNATURE_LOST"):
        poll("author")
    assert not original.exists()


def base():
    native = "ADA-USDT-SWAP"
    spec, tapes = prior.evidence.portfolio(native)
    plan = spec["plans"]["rise"]
    profile = spec["profile"]
    return profile, sync._contracts(profile)[native], plan, tapes["rise"]


def test_separate_statement(monkeypatch):
    profile, c, p, tape = base()
    original = deepcopy(tape)
    expected = sync.statement(p, sync._ledger(profile, p, tape))
    for name in ("_ledger", "statement", "_member", "_consume", "evaluate"):
        monkeypatch.setattr(sync, name, lambda *a, **kw: pytest.fail("self-certification"))
    statement, journal = subject.accounts.reconcile(profile, c, p, tape, lambda: None)
    assert statement == expected and tape == original
    opened, held, closed = statement["points"]
    joint = opened["arms"]["all"]["components"]
    assert joint["a"]["execution"]["levels"] == [["101", "1"]]
    assert joint["b"]["execution"]["levels"] == [["102", "1"]]
    assert opened["arms"]["a"]["components"]["b"]["execution"]["levels"] == [["101", "1"]]
    assert held["arms"]["all"]["components"]["a"]["booked_margin"] == joint["a"]["booked_margin"]
    assert Decimal(journal[1]["arms"]["all"]["a"]["funding"]) == Decimal("-.1")
    assert Decimal(closed["arms"]["all"]["reserved"]) == 0
    assert closed["arms"]["all"]["free"] == closed["arms"]["all"]["equity"]


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        (lambda t, c: t[0]["quotes"][c.symbol]["book"]["asks"].pop(), "DEPTH"),
        (
            lambda t, c: t[1]["quotes"][c.symbol].update(book_time=t[0]["quotes"][c.symbol]["at"]),
            "FRAME",
        ),
        (
            lambda t, c: t[1]["quotes"][c.symbol].update(
                mark_time=t[1]["quotes"][c.symbol]["at"] + 1
            ),
            "FRAME",
        ),
        (lambda t, c: t[1]["quotes"][c.symbol].update(funding=None), "FUNDING"),
        (
            lambda t, c: t[1]["quotes"][c.symbol]["funding"].update(
                event=t[1]["quotes"][c.symbol]["at"] - 1
            ),
            "EVENT",
        ),
        (
            lambda t, c: t[1]["orders"]["b"].update(known=t[1]["orders"]["b"]["known"] + 1),
            "IDENTITY",
        ),
        (
            lambda t, c: t[1]["orders"]["a"].update(experiment=t[1]["orders"]["b"]["experiment"]),
            "IDENTITY",
        ),
        (lambda t, c: t[1]["orders"]["a"].update(target="2"), "POSITION"),
        (lambda t, c: t[2]["orders"]["a"].update(target="1"), "POSITION"),
        (lambda t, c: t[0]["orders"]["b"].update(stop="101"), "STOP"),
        (lambda t, c: t[0]["orders"]["b"]["allowance"].update(funding="200"), "BUDGET"),
        (lambda t, c: t[0]["orders"]["b"]["allowance"].pop("closing_fee"), "RESERVES"),
        (lambda t, c: t.pop(), "PROFILE"),
        (lambda t, c: t[0].update(session=s.dg("other")), "FRAME"),
    ],
)
def test_bad_accounts(edit, reason):
    profile, c, p, tape = base()
    edit(tape, c)
    with pytest.raises(ValueError, match="ACCOUNT_" + reason):
        subject.accounts.reconcile(profile, c, p, tape, lambda: None)


def test_net_reversal():
    profile, c, p, tape = base()
    tape[1]["orders"]["a"].update(target="-1", stop="115")
    report, trace = subject.accounts.reconcile(profile, c, p, tape, lambda: None)
    assert report == sync.statement(p, sync._ledger(profile, p, tape))
    row = report["points"][1]["arms"]["all"]["components"]["a"]
    assert row["demand"] == {c.symbol + "/SELL": "2"}
    assert trace[1]["arms"]["all"]["a"]["position"] == "-1"
    assert Decimal(trace[1]["arms"]["all"]["a"]["funding"]) < 0


def minutes():
    start = 1893456060 * NS
    dates = [ctx._iso(start + i * s.MIN) for i in range(3)]
    lock = s.sealed(dict(design=dict(start=dates[0], end=dates[-1])))
    table = dict(rows=[dict(decision_time=k, is_final=True) for k in dates])
    run = dict(
        split="full",
        mapped_signal_values=[-1, 0, 1],
        equity=[
            dict(timestamp=k, value=v) for k, v in zip(dates, [100.0, 98.0, 99.0], strict=True)
        ],
    )
    run["equity"].insert(0, dict(timestamp=dates[0], value=100.0))
    run["return_observations"] = 3
    return lock, table, run


@pytest.mark.parametrize(
    "reason", ["loss", "invalid", "missing", "shift", "extra", "veto", "nonfinal", "bad_equity"]
)
def test_processing(reason, monkeypatch):
    lock, table, run = minutes()
    now = ctx._at(lock["body"]["design"]["end"]) + 2 * s.MIN
    monkeypatch.setattr(subject, "clock", lambda: now)

    def guard():
        if reason == "veto":
            raise ValueError("VETO")

    if reason == "invalid":
        run["mapped_signal_values"][1] = True
    if reason == "bad_equity":
        run["equity"][2]["value"] = -1
    if reason == "shift":
        run["equity"][2]["timestamp"] = run["equity"][0]["timestamp"]
    if reason == "missing":
        run["mapped_signal_values"].pop()
    if reason == "extra":
        run["equity"].append(run["equity"][0])
    if reason == "nonfinal":
        table["rows"][2]["is_final"] = False

    def calculate():
        return subject.failures(lock, table, dict(runs=[run]), guard)

    if reason not in ("loss", "invalid", "bad_equity"):
        with pytest.raises(ValueError):
            calculate()
        return
    results, audit = calculate()
    grid = subject.trace.failure_grid(
        results, list(results), table, lock, ctx._iso(now - NS), ctx._iso(now)
    )
    assert list(grid.values()) == [False, reason != "loss", False]
    if reason == "loss":
        assert list(audit.values())[1]["output"]["change"] < 0


@pytest.mark.parametrize(
    ("side", "direction", "final", "expected"),
    [
        (1, "bull", False, "1"),
        (-1, "bear", False, "-1"),
        (1, "bear", False, "0"),
        (0, "bull", False, "0"),
        (-1, "bear", True, "0"),
    ],
)
def test_instruction(side, direction, final, expected):
    profile, c, _, _ = base()
    rule = dict(profile=profile, members={"a": dict(quantity="1")})
    risk = dict(stop_ticks=4, closing_ticks=2, funding_bps=10)
    quote = dict(symbol=c.symbol, mark="100")
    answer, stopped = ticks.instruction(rule, risk, c, "a", quote, None, side, direction, final)
    assert answer["target"] == expected and not stopped
    if expected == "0":
        assert answer["stop"] is None and not any(map(Decimal, answer["allowance"].values()))
    else:
        assert Decimal(answer["stop"]) == 100 - side * 4
        quote["mark"] = answer["stop"]
        flat, stopped = ticks.instruction(rule, risk, c, "a", quote, answer, side, direction, False)
        assert stopped and flat["target"] == "0"


def inputs(mp):
    from types import SimpleNamespace

    case, policy, _ = prior.previous.sample(mp)
    t = SimpleNamespace(
        window=case["day"]["window"],
        opening=case["day"]["opening_ns"] // NS,
        clock=SimpleNamespace(now=prep.clock() // NS),
    )
    mp.setattr(prep, "clock", lambda: t.clock.now * NS)
    rule = prior.rule_for(t.window["native"], t.opening)
    plan = dict(channels={}, qualification=dict(days={"test": {t.window["native"]: rule}}))
    configure(plan)
    binding = dict(channels=plan["channels"], qualification={}, preparation=policy)
    ticks.bind(binding, plan)
    at = t.opening + 83
    snapshot(t, mp, at, 0)
    scope = dict(
        case,
        index=0,
        at=at,
        requested_ns=prep.clock(),
        day=dict(case["day"], opening_ns=(t.opening + 150) * NS),
    )
    raw = prep._capture(scope, policy, lambda: None)
    t.clock.now = at
    return scope, raw, policy, rule, plan


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        ("ctMult", "UNITS"),
        ("lotSz", "UNITS"),
        ("stale", "FRESH"),
        ("reuse", "FRESH"),
        ("future", "TIME"),
        ("settled", "PERIOD"),
        ("native", "NATIVE"),
        ("time", "CLOCK"),
        ("calendar", "PERIOD"),
        ("cross", "CROSS"),
    ],
)
def test_bad_tick(monkeypatch, field, reason):
    scope, raw, policy, rule, _ = inputs(monkeypatch)
    previous = scope["at"] - 20

    def read():
        return ticks.market(scope, raw, policy, rule, previous)

    q, *_ = read()
    assert q["book_time"] < q["at"] and q["funding"] is None
    if field in ("ctMult", "lotSz"):
        prior.previous.mutate(raw, "venue", lambda rows: rows[0].update({field: ".5"}))
    if field == "reuse":
        previous = scope["at"] - 1
    if field == "stale":
        scope["at"] += 40
        raw["case"] = s.dg(scope)
        monkeypatch.setattr(prep, "clock", lambda: scope["at"] * NS)
    if field == "future":
        raw["pages"][-1]["received"] = scope["at"] * NS + 1
    if field == "settled":
        time = str((rule["calendar"]["events"][0] - 1) * 1000)
        prior.previous.mutate(raw, "settled", lambda rows: rows[0].update(fundingTime=time))
        prior.previous.mutate(raw, "funding", lambda rows: rows[0].update(prevFundingTime=time))
    if field == "native":
        prior.previous.mutate(raw, "mark", lambda rows: rows[0].update(instId="BAD"))
    if field == "time":
        raw["start"] += s.MIN
    if field == "calendar":
        rule["calendar"]["events"][0] -= 60
    if field == "cross":
        prior.previous.mutate(
            raw,
            "book",
            lambda rows: rows[0].update(asks=[[".1098", "2", "0", "2"], [".1100", "3", "0", "2"]]),
        )
    with pytest.raises(ValueError, match=reason):
        read()


def test_capture_window_boundaries():
    policy = dict(samples=5, spacing_ns=NS)
    span = ticks.capture_span(policy)
    # 7 initial intervals and 2 final intervals at 18 / 2s, plus four book gaps.
    assert span == 5 * NS
    assert ticks.capture_span(dict(policy, spacing_ns=1)) == 21 * 2 * NS // 18
    assert ticks.capture_span(dict(policy, spacing_ns=3 * NS)) == 13 * NS
    minute = 2 * s.MIN
    for stop in (minute, minute + span):
        with pytest.raises(ValueError, match="TICK_MINUTE"):
            ticks.capture_window(minute - span, stop, span)
    assert ticks.capture_window(minute - span - 1, minute, span) == (minute - span - 1, minute)
    assert ticks.capture_window(minute - span, minute + span + 1, span) == (
        minute,
        minute + span + 1,
    )
    assert ticks.capture_window(minute, minute + 2 * s.MIN, span) == (minute, minute + s.MIN)


def test_capture_never_claims_an_impossible_start(monkeypatch):
    class Probe(subject.Observer):
        def __init__(self):
            self.plans = [dict(phase_known=100, count=1)]
            self.role = "author"
            self.source = "source"
            self.base = "sample"
            self.policy = dict(samples=5, spacing_ns=NS)
            self.span = ticks.capture_span(self.policy)
            self.saved = {}

        def phase(self, plan, write):
            return True

        def scope(self, plan, i):
            return dict(requested_ns=117 * NS, at=131)

        def exists(self, root, name):
            return name in self.saved

        def save(self, name, data):
            self.saved[name] = data

        def guard(self):
            pass

    def capture(scope, policy, guard):
        guard()
        return dict(start=subject.clock())

    monkeypatch.setattr(prep, "_capture", capture)
    monkeypatch.setattr(subject, "clock", lambda: now)
    task = Probe()
    now = 117 * NS
    assert task.poll() == dict(status="WAIT_CAPTURE", wake_ns=120 * NS)
    assert not task.saved
    now = 126 * NS
    with pytest.raises(ValueError, match="OBS_LATE_CAPTURE"):
        task.poll()
    assert not task.saved
    task = Probe()
    now = 126 * NS - 1
    assert task.poll() == dict(status="WAIT_TICK", wake_ns=131 * NS)
    assert len(task.saved) == 2
    now += 1
    assert task.poll()["status"] == "WAIT_TICK"
    assert len(task.saved) == 2


def test_tick_funding(monkeypatch):
    scope, raw, policy, rule, _ = inputs(monkeypatch)
    at = scope["at"]
    event = at - 23
    scope["index"] = 1
    rule["calendar"]["events"].insert(1, event)
    raw["case"] = s.dg(scope)
    prior.previous.mutate(
        raw,
        "settled",
        lambda rows: rows[0].update(fundingTime=str(event * 1000), realizedRate="-.001"),
    )
    prior.previous.mutate(
        raw, "funding", lambda rows: rows[0].update(prevFundingTime=str(event * 1000))
    )
    q, *_ = ticks.market(scope, raw, policy, rule, at - 30)
    assert q["funding"] == dict(
        event=event, known=at, next=at + 67, preceding_mark="0.11", realized_rate="-.001"
    )
    assert ticks.market(scope, raw, policy, rule, at - 20)[0]["funding"] is None


@pytest.mark.parametrize("reason", ["late_second", "swap", "missing", "replay", "core"])
def test_decision_clock(monkeypatch, reason):
    scope, raw, policy, rule, config = inputs(monkeypatch)
    plan = dict(
        issued=scope["at"] - 30,
        count=3,
        identities={k: dict(identity_digest=s.dg(k)) for k in ("a", "b")},
    )

    def compute(saved=None):
        return ticks.decide(
            scope, raw, policy, rule, config["observation"], plan, None, lambda: None, saved
        )

    tick = compute()
    assert tick["orders"]["a"]["target"] == tick["orders"]["b"]["target"] == "1"
    assert (
        tick["decisions"]["a"]["forecast"]["session"]
        != tick["decisions"]["b"]["forecast"]["session"]
    )
    if reason == "late_second":
        monkeypatch.setattr(prep, "clock", lambda: (scope["at"] + 1) * NS)
        tick["decisions"]["b"]["known_ns"] = prep.clock()
        with pytest.raises(ValueError, match="TICK_DECISION"):
            compute(tick)
    if reason == "swap":
        plan["identities"]["a"], plan["identities"]["b"] = (
            plan["identities"]["b"],
            plan["identities"]["a"],
        )
        assert s.dg(compute(tick)) != s.dg(tick)
    if reason == "missing":
        scope["index"] = 1
        with pytest.raises(ValueError, match="TICK_PREFIX"):
            compute(tick)
    if reason == "replay":
        assert compute(tick) == tick
    if reason == "core":

        def change(rows):
            for i, r in enumerate(rows):
                r[1:5] = [str(round(0.108 + abs(i - 20) * 0.0001, 6))] * 4

        prior.previous.mutate(raw, "candles", change)
        with pytest.raises(ValueError, match="UNCONFIRMED"):
            compute()


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        (lambda b, p: b.pop("qualification"), "TICK_POLICY"),
        (lambda b, p: b["channels"].update(books=s.dg("generic")), "TICK_POLICY"),
        (lambda b, p: p["observation"].update(schema="wrong"), "TICK_POLICY"),
        (lambda b, p: p["observation"].update(lead_ns=NS), "TICK_RISK"),
        (lambda b, p: p["observation"]["risk"].update(stop_ticks=False), "TICK_RISK"),
        (lambda b, p: p["observation"]["risk"].update(closing_ticks=9), "TICK_RULE"),
        (
            lambda b, p: p["qualification"]["days"]["test"]["ADA-USDT-SWAP"].update(stride=15),
            "TICK_RULE",
        ),
    ],
)
def test_bad_proposal(monkeypatch, edit, reason):
    _, _, policy, _, plan = inputs(monkeypatch)
    binding = dict(qualification={}, channels=plan["channels"], preparation=policy)
    edit(binding, plan)
    with pytest.raises(ValueError, match=reason):
        ticks.bind(binding, plan)


@pytest.mark.parametrize("role", ["candles", "marks"])
def test_changed_history(monkeypatch, role):
    scope, raw, *_ = inputs(monkeypatch)
    close = raw["start"] // s.MIN * s.MIN
    history = {close: dict(open=0.11, high=0.11, low=0.11, close=0.11, mark_price=0.11)}
    ticks.compare_history(raw, history)
    prior.previous.mutate(raw, role, lambda rows: rows[0].__setitem__(4, "0.12"))
    with pytest.raises(ValueError, match="TICK_HISTORY"):
        ticks.compare_history(raw, history)


def test_volume_and_bound_contract_are_independent(monkeypatch):
    scope, raw, policy, rule, _ = inputs(monkeypatch)
    previous = scope["at"] - 20
    prior.previous.mutate(raw, "venue", lambda rows: rows[0].update(ctMult="0.5"))
    with pytest.raises(ValueError, match="PREFIX_VOLUME_UNITS"):
        ticks.market(scope, raw, policy, rule, previous)

    # Even internally consistent volume does not authorize a new contract size.
    def adjust(rows):
        for row in rows:
            row[6] = str(Decimal(row[5]) * Decimal("0.5"))

    prior.previous.mutate(raw, "candles", adjust)
    with pytest.raises(ValueError, match="TICK_UNITS"):
        ticks.market(scope, raw, policy, rule, previous)
