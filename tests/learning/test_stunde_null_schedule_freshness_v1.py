"""Synthetic clocks and responses only. No public calls, registration or service."""

import json
from types import SimpleNamespace
from copy import deepcopy
import pandas as pd
import pytest
from scripts.ops import offline_schedule_windows_v1 as windows
from scripts.ops import offline_schedule_funding_v2 as funding
from tests.learning import test_stunde_null_schedule_preparation_v1 as base
from tests.learning import test_stunde_null_schedule_observer_v1 as obs
from tests.learning import test_stunde_null_schedule_funding_v2 as fake
from tests.learning.test_stunde_null_schedule_funding_v2 import (
    draft as draft,
    pair as pair,
    prepared as prepared_calendar,
)
from tests.learning.test_stunde_null_schedule_observer_v1 import (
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

p = base.prep
fresh = p.fresh
N = base.NS
M = base.s.MIN
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def limits():
    return dict(
        age_ns=dict.fromkeys(fresh.CURRENT, 30 * N),
        gap_ns=dict.fromkeys(fresh.SERIES, 3 * N),
        retry_ns=N // 4,
        attempts=3,
    )


def split_limits():
    # Deliberately distinct values, including sources that share an endpoint.
    return dict(
        limits(), retry_ns={k: i * 25 * p.MS for i, k in enumerate(sorted(fresh.RETRY_SOURCES), 1)}
    )


@pytest.fixture(params=["scalar", "table"])
def retry_rule(request):
    return split_limits() if request.param == "table" else limits()


def expected_delay(rule, key):
    value = rule["retry_ns"]
    return value[key] if isinstance(value, dict) else value


@pytest.fixture
def sample(monkeypatch):
    context, policy, raw = base.sample(monkeypatch)
    policy["freshness"] = limits()
    now = [raw["start"]]
    base.pages(
        context["day"]["window"]["native"],
        context["day"]["opening_ns"],
        monkeypatch,
        lambda seconds: now.__setitem__(0, now[0] + seconds * N),
    )
    monkeypatch.setattr(p, "clock", lambda: now[0])
    monkeypatch.setattr(
        fresh.time, "sleep", lambda delay: now.__setitem__(0, now[0] + round(delay * N))
    )
    return context, policy, now


def edit_once(monkeypatch, role, number, edit):
    original = p._page
    seen = []

    def read(request, sent, until):
        page = original(request, sent, until)
        if request[0] == role:
            seen.append(sent)
            if len(seen) == number:
                raw = json.loads(page["body"])
                edit(raw["data"][0])
                page["body"] = json.dumps(raw)
        return page

    monkeypatch.setattr(p, "_page", read)
    return seen


@pytest.mark.parametrize(
    "role,number",
    [
        ("marks", 1),
        ("candles", 1),
        ("ticker", 1),
        ("oi", 1),
        ("funding", 1),
        ("index", 2),
        ("mark", 2),
        ("book", 2),
    ],
)
def test_retry_one_page_and_replay(sample, monkeypatch, role, number, retry_rule):
    c, policy, now = sample
    policy["freshness"] = retry_rule

    def lag(row):
        if role in ("candles", "marks"):
            row[-1] = "0"
        elif role == "book":
            row["seqId"] = 1
        else:
            row["ts"] = str(int(row["ts"]) - (2000 if number == 2 else 60000))

    seen = edit_once(monkeypatch, role, number, lag)
    if role in fresh.SERIES:
        policy["max_gap_ns"] = 6 * N
        policy["freshness"]["gap_ns"] = dict.fromkeys(fresh.SERIES, 6 * N)
    raw = p._capture(c, policy, lambda: None)
    [attempt] = raw["rejected"]
    assert attempt["page"]["role"] == role
    assert len(seen) == (6 if number == 2 else 2) and len(raw["pages"]) == 22
    assert seen[number] - attempt["page"]["received"] == expected_delay(retry_rule, role)
    early = deepcopy(raw)
    early["pages"][attempt["position"]]["sent"] -= 1
    with pytest.raises(ValueError, match="FRESH_PAGE"):
        p._inputs(c, policy, early, now[0])
    monkeypatch.setattr(p, "_page", lambda *a: pytest.fail("reacquired"))
    p._inputs(c, policy, raw, now[0])
    tampered = deepcopy(raw)
    tampered["rejected"][0]["page"]["path"] = "/other"
    with pytest.raises(ValueError, match="FRESH_PAGE"):
        p._inputs(c, policy, tampered, now[0])


def test_first_valid_cannot_be_rerolled(sample, monkeypatch):
    c, policy, now = sample
    edit_once(monkeypatch, "candles", 1, lambda row: row.__setitem__(-1, "0"))
    raw = p._capture(c, policy, lambda: None)
    attempt = raw["rejected"][0]
    attempt["page"]["body"] = raw["pages"][attempt["position"]]["body"]
    with pytest.raises(ValueError, match="FRESH_FIRST"):
        p._inputs(c, policy, raw, now[0])


def test_only_funding_uses_own_age(sample, monkeypatch):
    c, policy, now = sample
    policy["freshness"]["age_ns"]["funding"] = 80 * N
    edit_once(monkeypatch, "funding", 1, lambda r: r.update(ts=str(int(r["ts"]) - 60000)))
    raw = p._capture(c, policy, lambda: None)
    assert not raw["rejected"]
    when, _ = fresh.prior_funding(raw)
    p._inputs(c, policy, raw, when + 80 * N)
    with pytest.raises(ValueError, match="PREFIX_STALE"):
        p._inputs(c, policy, raw, when + 80 * N + 1)


@pytest.mark.parametrize(
    "edit",
    [
        lambda r: r["age_ns"].pop("oi"),
        lambda r: r["gap_ns"].update(ticker=N),
        lambda r: r["age_ns"].update(book=60 * N),
        lambda r: r["gap_ns"].update(mark=4 * N),
        lambda r: r.update(attempts=True),
        lambda r: r.update(retry_ns=0),
        lambda r: r.update(retry_ns=M),
    ],
)
def test_policy(sample, edit):
    _, policy, _ = sample
    edit(policy["freshness"])
    with pytest.raises(ValueError, match="FRESH_"):
        fresh.validate(policy)


@pytest.mark.parametrize("fault", ["future", "contract", "funding", "late", "exhaust", "veto"])
def test_hard_stops(sample, monkeypatch, fault):
    c, policy, now = sample
    original = p._page
    calls = []

    def read(request, sent, stop):
        page = original(request, sent, stop)
        if page["role"] == "funding":
            calls.append(sent)
            obj = json.loads(page["body"])
            row = obj["data"][0]
            if fault == "future":
                row.update(ts=str(sent // p.MS + 1))
            elif fault == "contract":
                row.update(instId="OTHER-USDT-SWAP")
            elif fault == "funding":
                row.update(fundingTime=str(int(row["fundingTime"]) + 1))
            else:
                row.update(ts=str(int(row["ts"]) - 60000))
            page.update(body=json.dumps(obj))
        return page

    monkeypatch.setattr(p, "_page", read)
    if fault == "late":
        c["at"] = now[0] // N + 1
        policy["freshness"]["retry_ns"] = N

    def guard():
        if fault == "veto" and calls:
            raise ValueError("VETO")

    with pytest.raises(ValueError, match="FRESH_|VETO"):
        p._capture(c, policy, guard)
    assert len(calls) == (3 if fault == "exhaust" else 1)


def test_close_retry_and_ledger(monkeypatch, tmp_path, retry_rule):
    receiver, learning = tmp_path.resolve() / "receiver", tmp_path.resolve() / "learning"
    receiver.mkdir()
    learning.mkdir()
    with windows.s.offline_copy(receiver, learning):
        _close_retry(monkeypatch, learning, receiver, retry_rule)


def _close_retry(monkeypatch, learning, receiver, rule):
    start = 1893456060 * N
    now = [start]
    monkeypatch.setattr(windows.h, "_now", lambda: pd.Timestamp(now[0], unit="ns", tz="UTC"))
    monkeypatch.setattr(fresh.time, "sleep", lambda s: now.__setitem__(0, now[0] + int(s * N)))
    seen = []

    def read(endpoint, params, limiter):
        k = next(k for k, (uri, _) in windows.market.SERIES.items() if uri == endpoint)
        seen.append(k)
        stamp = start // p.MS - 60000
        if k == "funding":
            row = dict(
                instId=params["instId"],
                fundingTime=str(stamp - (60000 if seen.count(k) == 1 else 0)),
            )
        else:
            row = [str(stamp)] + ["1"] * (8 if k == "ohlcv" else 5)
            if seen.count(k) == 1:
                row[-1] = "0"
        return json.dumps(dict(code="0", data=[row])).encode(), None

    monkeypatch.setattr(windows.market, "read_page", read)

    def reader(root):
        judge = SimpleNamespace(
            review=SimpleNamespace(vault=root),
            _save=lambda name, data: windows.s.publish_v1(root / name, data),
        )
        return windows._public(lambda: False, rule, [start], judge)

    invoke = reader(learning)
    t = p.ctx._iso(start)
    pages = invoke(native="ADA-USDT-SWAP", underlying="ADA-USDT", close=t)
    assert seen == ["ohlcv", "ohlcv", "mark", "mark", "index", "index", "funding", "funding"]
    row = dict(close=t, requested=t, received=p.ctx._iso(now[0]), responses=pages)
    windows._verify_pages(row, rule, True)
    for role, reply in pages.items():
        first, second = reply["attempts"]
        assert second["sent"] - first["received"] == expected_delay(rule, "window_" + role)
        early = deepcopy(row)
        early["responses"][role]["attempts"][1]["sent"] -= 1
        with pytest.raises(ValueError, match="WINDOW_RECEIPT"):
            windows._verify_pages(early, rule, True)
    pages["ohlcv"]["attempts"][0]["body"] = pages["ohlcv"]["body"]
    with pytest.raises(ValueError, match="WINDOW_FIRST"):
        windows._verify_pages(row, rule, True)
    seen.clear()
    with pytest.raises(ValueError, match="WINDOW_INTERRUPTED"):
        reader(learning)(native="ADA-USDT-SWAP", underlying="ADA-USDT", close=t)
    assert not seen
    invoke = reader(receiver)
    now[0] = start + M - expected_delay(rule, "window_ohlcv")
    with pytest.raises(ValueError, match="DEADLINE"):
        invoke(native="ADA-USDT-SWAP", underlying="ADA-USDT", close=t)
    assert seen == ["ohlcv"]


@pytest.mark.parametrize("history", [False, True])
def test_anchor_replay(history, monkeypatch, retry_rule):
    native = "ADA-USDT-SWAP"
    anchor = 1893456060 * N
    now = [anchor + N if history else anchor - 10 * N]
    start = now[0]
    stop = start + 5 * N
    query = funding.request(native, anchor, history)
    seen = []

    def capture(q, guard, clock, deadline):
        seen.append(clock())
        when = anchor - fake.PERIOD if history and len(seen) == 1 else anchor
        event = clock() - (2 * N if len(seen) == 1 else 0)
        return dict(
            request=q,
            status=200,
            sent_ns=clock(),
            received_ns=clock(),
            raw=fake.reply(native, when, event, history),
        )

    monkeypatch.setattr(funding, "_capture", capture)
    monkeypatch.setattr(fresh.time, "sleep", lambda s: now.__setitem__(0, now[0] + int(s * N)))
    page = funding._fresh_page(
        query, lambda: None, lambda: now[0], stop, retry_rule, N, history, anchor, lambda: None
    )
    assert len(seen) == 2
    assert seen[1] - seen[0] == expected_delay(
        retry_rule, "anchor_settled" if history else "anchor_current"
    )
    early = deepcopy(page)
    early["sent_ns"] -= 1
    with pytest.raises(ValueError, match="ATTEMPT_CLOCK"):
        funding._verify_attempts(
            early, native, history, retry_rule, stop, N, expected=anchor, start=start, anchor=True
        )
    funding._verify_attempts(
        page, native, history, retry_rule, stop, N, expected=anchor, start=start, anchor=True
    )
    page["rejected"][0]["sent_ns"] = start - 1
    with pytest.raises(ValueError, match="ATTEMPT_CLOCK"):
        funding._verify_attempts(
            page, native, history, retry_rule, stop, N, expected=anchor, start=start, anchor=True
        )


def test_bound_programme_to_independent_reader(provision, monkeypatch, retry_rule):
    configure = obs.configure

    def apply(plan):
        configure(plan)
        plan["preparation"]["freshness"] = retry_rule

    monkeypatch.setattr(obs, "configure", apply)
    _, lock, _, packet, pin, _, _ = obs._observed(provision, monkeypatch)
    assert packet["body"]["regime"]["failures"] == [False] * 960
    assert provision.receive(lock)[1] == pin


@pytest.fixture
def prepared_calendar_profile(monkeypatch, retry_rule):
    make = fake.q.prepare
    original = fake.sample

    def qualify(t, proposal, mp):
        proposal["study"]["preparation"]["freshness"] = retry_rule
        return make(t, proposal, mp)

    def inputs(*args):
        return {k: dict(page, rejected=[]) for k, page in original(*args).items()}

    monkeypatch.setattr(fake.q, "prepare", qualify)
    monkeypatch.setattr(fake, "sample", inputs)


def test_four_eyes_all_anchors(
    prepared_calendar_profile, prepared_calendar, monkeypatch, retry_rule
):
    t = fake.live_case.__wrapped__(prepared_calendar, monkeypatch)
    assert t.manifest["study"]["preparation"]["freshness"] == retry_rule
    fake.test_all_anchors_and_cold(t)


def test_anchor_refusal_survives_restart(prepared_calendar_profile, prepared_calendar, monkeypatch):
    t = fake.live_case.__wrapped__(prepared_calendar, monkeypatch)
    t.changes["fundingTime"] = str((t.at + M) // p.MS)
    for _ in range(2):
        with pytest.raises(ValueError, match="FUNDING_CHANGED"):
            t.advance("author")
        t.changes.clear()
    assert len(t.calls) == 1


def test_previous_funding_and_revision(sample, monkeypatch):
    c, policy, now = sample
    c["point"] = "entry"
    old = fresh.prior_funding(p._capture(c, policy, lambda: None))
    seen = edit_once(monkeypatch, "funding", 1, lambda row: row.update(ts=str(old[0] // p.MS - 1)))
    raw = p._capture(c, policy, lambda: None, previous=old)
    assert len(seen) == 2 and len(raw["rejected"]) == 1
    p._inputs(c, policy, raw, now[0])
    raw["rejected"][0]["page"]["body"] = json.dumps(
        dict(code="0", data=[dict(old[1], fundingRate="0.000123")])
    )
    with pytest.raises(ValueError, match="FRESH_REVISION"):
        p._inputs(c, policy, raw, now[0])


@pytest.mark.parametrize("role", ["index", "mark"])
def test_price_owner_stays_stricter(sample, monkeypatch, role):
    c, policy, now = sample
    seen = edit_once(monkeypatch, role, 1, lambda row: row.update(ts=str(int(row["ts"]) - 5000)))
    raw = p._capture(c, policy, lambda: None)
    assert len(seen) == 6 and len(raw["rejected"]) == 1
    p._inputs(c, policy, raw, now[0])


def test_settlement_behind_same_contract(sample, monkeypatch, retry_rule):
    c, policy, now = sample
    policy["freshness"] = retry_rule
    c["point"] = "exit"
    old = fresh.prior_funding(p._capture(c, policy, lambda: None))
    seen = edit_once(
        monkeypatch,
        "settled",
        1,
        lambda row: row.update(fundingTime=str(int(row["fundingTime"]) - 60000)),
    )
    raw = p._capture(c, policy, lambda: None, previous=old)
    assert len(seen) == 2 and len(raw["rejected"]) == 1
    assert seen[1] - raw["rejected"][0]["page"]["received"] == expected_delay(retry_rule, "settled")
    p._inputs(c, policy, raw, now[0])


def test_anchor_exhaustion_cannot_restart(
    prepared_calendar_profile, prepared_calendar, monkeypatch
):
    t = fake.live_case.__wrapped__(prepared_calendar, monkeypatch)
    t.changes["ts"] = str((fake.host.now() - 6 * N) // p.MS)
    monkeypatch.setattr(
        fresh, "time", SimpleNamespace(sleep=lambda s: setattr(t.clock, "now", t.clock.now + 1))
    )
    with pytest.raises(ValueError, match="FUNDING_EXHAUSTED"):
        t.advance("author")
    t.changes.clear()
    with pytest.raises(ValueError, match="FUNDING_INTERRUPTED"):
        t.advance("author")
    assert len(t.calls) == 3


def test_snapshot_cutoff_and_cold_replay(
    prepared_calendar_profile, prepared_calendar, monkeypatch, retry_rule
):
    packet, source = fake.template(prepared_calendar)
    [pair] = source["body"]["pages"].values()
    now = [fake.host.now() - 2 * N]
    monkeypatch.setattr(p, "clock", lambda: now[0])
    monkeypatch.setattr(
        fresh, "time", SimpleNamespace(sleep=lambda s: now.__setitem__(0, now[0] + round(s * N)))
    )
    waits = []
    reads = []

    def capture(query, guard, clock, deadline):
        guard()
        kind = "previous" if "history" in query["path"] else "current"
        body = json.loads(pair[kind]["raw"])
        if kind == "current":
            # Still valid at receipt, too old at the immutable cut-off.
            body["data"][0]["ts"] = str((deadline - 6 * N if not reads else clock()) // p.MS)
        elif kind not in reads:
            body["data"] = []
        reads.append(kind)
        return dict(
            request=query, sent_ns=clock(), received_ns=clock(), status=200, raw=json.dumps(body)
        )

    monkeypatch.setattr(funding, "_capture", capture)
    result = funding.acquire(
        packet,
        trusted=packet["sha256"],
        veto=lambda: False,
        limiter=SimpleNamespace(wait=lambda: waits.append(now[0])),
    )
    assert reads == ["current", "current", "previous", "previous"] and len(waits) == 4
    assert waits[1] - waits[0] == expected_delay(retry_rule, "calendar_current")
    assert waits[2] == waits[1]
    assert waits[3] - waits[2] == expected_delay(retry_rule, "calendar_previous")
    with pytest.raises(ValueError, match="FUNDING_POLICY"):
        fake.compile_one(packet, result)
    now[0] = p.ctx._at(packet["body"]["policy"]["known"])
    fake.compile_one(packet, result)
    for k in ("current", "previous"):
        early = deepcopy(result["body"])
        [pair] = early["pages"].values()
        pair[k]["sent_ns"] -= 1
        with pytest.raises(ValueError, match="ATTEMPT_CLOCK"):
            fake.compile_one(packet, p.s.sealed(early))
    data = result["body"]
    [pages] = data["pages"].values()
    pages["current"]["rejected"][0]["sent_ns"] = pages["current"]["received_ns"]
    with pytest.raises(ValueError, match="ATTEMPT_CLOCK"):
        fake.compile_one(packet, p.s.sealed(data))
    assert len(reads) == 4


@pytest.mark.parametrize("value", [True, False, 0, -1, M, M + 1, 0.5, "1000", None, {}, []])
def test_bad_value_in_unused_source_rejected_before_get(sample, monkeypatch, value):
    c, policy, _ = sample
    policy["freshness"] = split_limits()
    policy["freshness"]["retry_ns"]["window_mark"] = value
    monkeypatch.setattr(p, "_page", lambda *a: pytest.fail("unexpected request"))
    with pytest.raises(ValueError, match="FRESH_RETRY"):
        p._capture(c, policy, lambda: None)


@pytest.mark.parametrize("source", sorted(fresh.RETRY_SOURCES))
def test_no_implicit_retry_source(sample, source):
    _, policy, _ = sample
    policy["freshness"] = split_limits()
    table = policy["freshness"]["retry_ns"]
    table.pop(source)
    with pytest.raises(ValueError, match="FRESH_RETRY_SOURCES"):
        fresh.validate(policy)
    table["venue"] = N
    with pytest.raises(ValueError, match="FRESH_RETRY_SOURCES"):
        fresh.validate(policy)


def test_duration_domain_and_no_rewrite(sample):
    _, policy, _ = sample
    policy["freshness"] = split_limits()
    policy["freshness"]["retry_ns"].update(oi=1, marks=M - 1)
    original = deepcopy(policy)
    intervals = fresh.validate(policy)
    assert intervals == original["freshness"]["retry_ns"]
    intervals["oi"] = 0
    assert policy == original
    policy["freshness"] = limits()
    digest = p.s.dg(policy)
    assert set(fresh.validate(policy).values()) == {N // 4}
    assert p.s.dg(policy) == digest


def test_book_spacing_may_dominate_and_other_expiry_may_veto(sample):
    c, policy, now = sample
    rule = policy["freshness"] = split_limits()
    state = fresh.Capture(c, policy, now[0])
    state.book_sent = now[0]
    state.count = 1
    assert state.earliest("book") == now[0] + policy["spacing_ns"]
    assert state.earliest("index") == now[0] + rule["retry_ns"]["index"]
    state.stop = state.earliest("index")
    with pytest.raises(ValueError, match="FRESH_DEADLINE"):
        fresh.pause(state.earliest("index"), state.deadline("index"), lambda: None, p.clock)


def training_packet(sample):
    case, policy, now = sample
    raw = p._capture(case, policy, lambda: None)
    native = case["day"]["window"]["native"]
    return native, dict(case=case, raw=raw, known_ns=now[0])


def test_fit_replays_coupled_channels_and_isolates_instruments(sample):
    case, policy, now = sample
    native, packet = training_packet(sample)
    before = deepcopy(policy)
    fit = p.fit_gaps(
        policy, {native: [packet]}, frozen_ns=now[0], minimum=1, floor_ns=N, step_ns=N // 4
    )
    assert policy == before
    assert fit["by_native"] == {native: dict.fromkeys(fresh.SERIES, 2 * N)}
    policy["freshness"]["gap_fit"] = fit
    p._inputs(case, policy, packet["raw"], now[0], training=True)
    with pytest.raises(ValueError, match="FIT_FROZEN"):
        p._inputs(case, policy, packet["raw"], now[0])
    with pytest.raises(ValueError, match="FIT_FROZEN"):
        p._capture(case, policy, lambda: None)
    now[0] += 1
    raw = p._capture(case, policy, lambda: None)
    p._inputs(case, policy, raw, now[0])
    for role in fresh.SERIES:
        values = fit["by_native"][native]
        values[role] -= 1
        with pytest.raises(ValueError, match="FRESH_(GAP|PAGE)"):
            p._inputs(case, policy, raw, now[0])
        values[role] += 1
    with pytest.raises(ValueError, match="FIT_NATIVE"):
        fresh.gap(policy, "index")
    fit["by_native"]["ADA-USD_UM_XPERP-310627"] = fit["by_native"].pop(native)
    with pytest.raises(ValueError, match="FIT_NATIVE"):
        p._inputs(case, policy, raw, now[0])
    with pytest.raises(ValueError, match="FIT_NATIVE"):
        p._capture(case, policy, lambda: None)


@pytest.mark.parametrize(
    "bad",
    ["missing", "future", "wrong", "duplicate", "minimum", "tamper", "term", "zero", "overflow"],
)
def test_fit_blocks_incomplete_or_leaking_training(sample, bad):
    _, policy, now = sample
    native, packet = training_packet(sample)
    options = {native: {}}
    params = dict(frozen_ns=now[0], minimum=1, floor_ns=N, step_ns=N // 10)
    training = {native: [packet]}
    if bad == "missing":
        options["ETH-USDT-SWAP"] = {}
    if bad == "future":
        params["frozen_ns"] -= 1
    if bad == "wrong":
        packet["case"]["day"]["window"]["native"] = "BTC-USDT-SWAP"
    if bad == "duplicate":
        training[native].append(packet)
    if bad == "minimum":
        params["minimum"] = 2
    if bad == "tamper":
        packet["raw"]["pages"][-1]["received"] += 1
    if bad == "term":
        options[native]["xperp"] = {"wrong": True}
    if bad == "zero":
        params["step_ns"] = False
    if bad == "overflow":
        params["floor_ns"] = 4 * N
    with pytest.raises(ValueError):
        fake.q.q.propose_gaps(policy, options, training, **params)


def test_fit_training_only_and_independent_control(monkeypatch):
    end = 1893456060 * N
    frozen = end - 120 * M
    monkeypatch.setattr(p, "clock", lambda: end + N)
    policy = base.policy(end + N)
    policy["freshness"] = split_limits()
    options = {"ADA-USDT-SWAP": {}, "ETH-USDT-SWAP": {}}
    train = {name: [fake.q.historical(name, policy, frozen, monkeypatch, 1)] for name in options}
    fit = fake.q.q.propose_gaps(
        policy, options, train, frozen_ns=frozen, minimum=1, floor_ns=N, step_ns=N // 10
    )
    policy["freshness"]["gap_fit"] = fit
    samples = {
        name: dict(
            train=train[name], control=[fake.q.historical(name, policy, end, monkeypatch, -1)]
        )
        for name in options
    }
    report = dict(
        limits=policy["limits"],
        minimum=1,
        method="test",
        frozen_ns=frozen,
        samples=samples,
        gap_fit=deepcopy(fit),
    )
    policy["calibration"].update(
        source=p.s.dg(report), start=p.ctx._iso(frozen - 150 * M), end=p.ctx._iso(end)
    )

    def verify():
        fake.q.q._calibration(dict(preparation=policy), report, options, end + N)

    verify()
    values = fit["by_native"]["ETH-USDT-SWAP"]
    values["index"] += 1
    with pytest.raises(ValueError, match="QUAL_FIT_ANCHOR"):
        verify()
    report["gap_fit"] = deepcopy(fit)
    policy["calibration"]["source"] = p.s.dg(report)
    with pytest.raises(ValueError, match="QUAL_FIT"):
        verify()
    values["index"] -= 1
    report["gap_fit"] = deepcopy(fit)
    samples["ETH-USDT-SWAP"]["control"][0]["result"] = p.s.dg("wrong control")
    policy["calibration"]["source"] = p.s.dg(report)
    with pytest.raises(ValueError, match="QUAL_REPLAY"):
        verify()
