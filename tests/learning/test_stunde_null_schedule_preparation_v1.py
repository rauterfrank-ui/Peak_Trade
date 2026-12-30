"""Synthetic public responses, real offline Core and consumer. No market evidence."""

from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit, parse_qsl

import pytest

from scripts.ops import offline_schedule_preparation_v1 as prep
from scripts.ops import offline_schedule_supply_v1 as supply
from tests.learning import test_stunde_null_schedule_provenance_v1 as prev
from tests.learning.test_stunde_null_schedule_provenance_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    day as day,
    n1_path_reservation as n1_path_reservation,
    series as series,
    inbox as inbox,
    study as study,
    custody as custody,
    auto as auto,
    measured as measured,
    ready as ready,
    prepared as prepared,
    possible as possible,
    provision as provision,
)

s, ctx, trace = prep.s, prep.ctx, prep.trace
NS = ctx.NS
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def policy(now):
    return dict(
        schema=prep.regimes.SCHEMA,
        calibration=dict(
            start=ctx._iso(now - 3 * NS),
            end=ctx._iso(now - 2 * NS),
            known=ctx._iso(now - NS),
            source=s.dg("test-only"),
        ),
        samples=5,
        spacing_ns=NS,
        max_age_ns=30 * NS,
        max_gap_ns=3 * NS,
        config=prep.config.canonical_decision_config_digest_v1(),
        limits=dict(
            efficiency=0.4,
            vol=0.001,
            depth_bps=5,
            base_size=3,
            spread_bps=10,
            drawdown=0.1,
            risk_on=0.01,
            risk_off=0.02,
            persistence=0.3,
            imbalance_change=0.25,
        ),
    )


def pages(native, opening, monkeypatch, advance, direction=1):
    close = opening - s.MIN
    base = native.split("-")[0]
    swap = dict(instId=native, instType="SWAP")
    tick = 0

    def page(endpoint, params):
        nonlocal tick
        end = endpoint.split("/")[-1]
        if end == "books":
            tick += 1
            advance(2)
        stamp = str((prep.clock() - NS // 10) // prep.MS)
        if end == "instruments":
            data = [
                dict(
                    **swap,
                    state="live",
                    ctType="linear",
                    ctValCcy=base,
                    ctVal="1",
                    ctMult="1",
                    lotSz="1",
                    tickSz="0.0001",
                    settleCcy="USDT",
                    listTime="1",
                    uly=native[:-5],
                )
            ]
        elif end.endswith("candles"):
            data = []
            for i in range(1, int(params["limit"]) + 1):
                px = str(round(0.11 * (1 - direction * (i - 1) * 0.002), 8))
                data.append(
                    [
                        str((close - i * s.MIN) // prep.MS),
                        *[px] * 4,
                        *([] if "mark" in end else ["5"] * 3),
                        "1",
                    ]
                )
        elif end == "funding-rate-history":
            data = [dict(**swap, fundingTime=str((opening - 8 * 3600 * NS) // prep.MS))]
        elif end == "funding-rate":
            data = [
                dict(
                    **swap,
                    ts=stamp,
                    fundingTime=str(opening // prep.MS),
                    fundingRate=".0001",
                    method="current_period",
                    minFundingRate="-.01",
                    maxFundingRate=".01",
                    prevFundingTime=str((opening - 8 * 3600 * NS) // prep.MS),
                    nextFundingTime=str((opening + 8 * 3600 * NS) // prep.MS),
                )
            ]
        elif end == "books":
            data = [
                dict(
                    ts=stamp,
                    seqId=tick,
                    bids=[[".1099", "5", "0", "2"], [".1098", "2", "0", "1"]],
                    asks=[[".1101", "5", "0", "1"], [".1102", "1", "0", "1"]],
                )
            ]
        elif end == "index-tickers":
            data = [dict(instId=native[:-5], idxPx=".11", ts=stamp)]
        elif end == "mark-price":
            data = [
                dict(**swap, ts=stamp, markPx=str(round(0.11 + (tick - 1) * direction * 0.001, 5)))
            ]
        elif end == "ticker":
            data = [dict(**swap, ts=stamp, vol24h="100")]
        else:
            assert end == "open-interest"
            data = [dict(**swap, ts=stamp, oi="200")]
        return json.dumps(dict(code="0", data=data)).encode()

    class Connection:
        status = 200

        def __init__(self, host, timeout):
            assert host == "eea.okx.com" and 0 < timeout <= 15

        def request(self, method, uri):
            url = urlsplit(uri)
            assert not url.netloc and method == "GET"
            params = dict(parse_qsl(url.query))
            assert params["instId"] == (
                native[:-5] if url.path.endswith("index-tickers") else native
            )
            self.raw = page(url.path, params)

        def getresponse(self):
            return self

        def read(self, limit):
            return self.raw[:limit]

        def close(self):
            pass

    monkeypatch.setattr(prep, "HTTPSConnection", Connection)
    monkeypatch.setattr(trace.public.public.okx.RateLimiter, "wait", lambda self: None)


def sample(monkeypatch, side=1):
    opening = 1893456060 * NS
    now = opening - 29 * NS

    def advance(n):
        nonlocal now
        now += n * NS

    monkeypatch.setattr(prep, "clock", lambda: now)
    native = "ADA-USDT-SWAP"
    day = dict(
        opening_ns=opening,
        selection_id=s.dg("original selection"),
        ranking_snapshot_id=s.dg("original ranking snapshot"),
        instrument="okx_eea:linear_perpetual:ADA:USDT:USDT:ada-usdt-swap",
        selection=dict(
            native=native,
            revision="a" * 40,
            topology=s.dg("first"),
            ranking=s.dg("rank"),
            selections=dict(LANE_3=s.dg(3)),
            universe=s.dg("universe"),
        ),
        window=dict(
            native=native, start=ctx._iso(opening + s.MIN), end=ctx._iso(opening + 960 * s.MIN)
        ),
    )
    case = dict(day=day, requested_ns=now)
    p = policy(now)
    pages(native, opening, monkeypatch, advance, side)
    return case, p, prep._capture(case, p, lambda: None)


@pytest.mark.parametrize(("side", "label"), [(1, "bull"), (-1, "bear")])
def test_core(monkeypatch, side, label):
    args = sample(monkeypatch, side)
    evidence, records = prep.derive(*args, lambda: None)
    assert evidence["forecast"]["direction"] == label
    assert len(evidence["labels"]) == 10
    assert prep.derive(*args, lambda: None, saved=evidence, cutoff=prep.clock()) == (
        evidence,
        records,
    )


def setup(t, monkeypatch, *, foreign=False):
    native = t.chosen["native"]
    proposal = deepcopy(t.proposal["body"])
    t.chosen.update(
        revision=proposal["series"]["revision"],
        lane="LANE_3",
        authority="NONE",
        selections=dict(LANE_3=s.dg(3)),
        ranking=s.dg("rank"),
        universe=s.dg("universe"),
    )
    plan = prev._grid(t, proposal)

    def selected(path, *, expected_repository_sha):
        assert path.name == "LANE_3" and expected_repository_sha == t.chosen["revision"]
        pick = SimpleNamespace(
            state="SELECTED_ACTIVE",
            instrument_id=t.chosen["instrument"],
            venue_native_id=native,
            integrity_digest=s.dg(1 if foreign else 3),
            ranking_integrity_digest=t.chosen["ranking"],
            selection_id=s.dg("selection"),
            ranking_snapshot_id=s.dg("ranking snapshot"),
        )
        return SimpleNamespace(ok=True, selection=pick)

    monkeypatch.setattr(prep.market.owner, "load_and_validate_selection_v1", selected)
    t.keys = prev.settings(plan, t.key, native, ctx._iso(prep.clock() - 1))
    plan["channels"].update(prep.ORIGINS)
    plan["preparation"] = policy(prep.clock())
    t.proposal = s.sealed(dict(proposal, study=plan))
    t.trusted = t.start()
    t.bound = s.read_v1(t.folder / "source/manifest.json")["study"]
    [(previous, t.window)] = t.bound["days"].items()
    opening = ctx._at(t.window["start"]) - s.MIN
    monkeypatch.setattr(prev.lab.evidence, "NOW", opening // NS - 60)
    t.clock.now = opening // NS - 29
    pages(
        native, opening, monkeypatch, lambda seconds: setattr(t.clock, "now", t.clock.now + seconds)
    )
    key = s.dg("question")
    parent = dict(
        case=s.dg("single"),
        previous_end=previous,
        native=native,
        primary=s.dg("trial"),
        result=s.dg("first"),
        roles=[dict(session=s.dg(i)) for i in ctx.SLOTS],
    )

    def receive(lock=None):
        with s.offline_copy(*(Path(x[0]) for x in t.bound["paths"])):
            return supply._context(t.folder, lambda: False, t.bound)(
                key, "design" if lock is None else "observation", lock or parent
            )

    assert receive() is None
    t.case = s.read_v1(t.folder / f"source/context/{key}/journal/case.json")

    def poll(role, stop=False):
        return prep.requested(
            t.folder,
            trusted=t.trusted,
            veto=lambda: stop,
            role=role,
            sign=lambda k, msg: t.keys[role].sign(msg).signature.hex(),
        )[key]

    return parent, receive, poll


def test_wrong_first_choice(provision, monkeypatch):
    with pytest.raises(ValueError, match="PREFIX_FIRST"):
        setup(provision, monkeypatch, foreign=True)


def test_prospective(provision, monkeypatch):
    t = provision
    parent, receive, poll = setup(t, monkeypatch)
    assert poll("witness") == "WAIT_SOURCE"
    with pytest.raises(ValueError, match="PREFIX_STOP"):
        poll("author", True)
    assert poll("author") == "WAIT_REGISTER"
    monkeypatch.setattr(prep, "HTTPSConnection", lambda *a, **kw: pytest.fail("second acquisition"))
    assert poll("witness") == "WAIT_AUTHOR"
    assert receive() is None
    assert poll("author") == "SIGNED"
    assert poll("witness") == "CONFIRMED"
    assert receive() is None
    spec, _ = prev.forward(t)
    prev.lab.publish(t.bound, t.window, "protocol", ctx._iso(prep.clock()), spec)
    prev.endorse(t, "protocol")
    answer = receive()
    lock = ctx._freeze(parent, *answer, prep.clock())
    assert lock["body"]["design"]["forecast"]["class"] == "bull"
    assert lock["body"]["design"]["labels"]["BULL_BEAR"]["value"] == "bull"
    t.clock.now += 70
    assert poll("author") == "CLOSED" and receive(lock) is None
    source = Path(t.bound["paths"][0][0])
    _, name, _ = prep._paths(t.case)
    row = s.read_v1(source / name)
    row["forecast"]["decisions"][-1]["composition"]["trading_epoch"] += 1
    (source / name).unlink()
    s.publish_v1(source / name, row)
    with pytest.raises(ValueError, match="PREFIX_CHANGED"):
        receive(lock)


def mutate(raw, role, edit, index=0):
    page = [p for p in raw["pages"] if p["role"] == role][index]
    data = json.loads(page["body"])
    edit(data["data"])
    page["body"] = json.dumps(data)


@pytest.mark.parametrize(
    ("role", "edit", "reason"),
    [
        ("marks", lambda a: a.pop(), "LENGTH"),
        ("marks", lambda a: a[1].__setitem__(-1, "0"), "FINAL_GRID"),
        ("marks", lambda a: a[1].__setitem__(0, a[2][0]), "FINAL_GRID"),
        ("candles", lambda a: a[0].__setitem__(2, ".01"), "CANDLE"),
        ("venue", lambda a: a[0].update(ctValCcy="USD"), "VENUE"),
        ("index", lambda a: a[0].update(instId="OTHER"), "NATIVE"),
        ("mark", lambda a: a[0].update(ts="1"), "STALE"),
        ("book", lambda a: a[0].update(ts=str(prep.clock() // prep.MS + 1)), "STALE"),
        ("book", lambda a: a[0].update(seqId=3), "SEQUENCE"),
        ("book", lambda a: a[0]["asks"].pop(), "COVERAGE"),
        ("book", lambda a: a[0]["asks"][0].__setitem__(1, "1.5"), "LEVEL"),
        ("book", lambda a: a[0]["asks"][0].__setitem__(0, ".1099"), "CROSS"),
        ("funding", lambda a: a[0].update(method="next_period"), "FUNDING"),
        ("funding", lambda a: a[0].update(fundingTime=a[0]["nextFundingTime"]), "FUNDING"),
        ("settled", lambda a: a[0].update(fundingTime="0"), "FUNDING"),
    ],
)
def test_bad_public_input(monkeypatch, role, edit, reason):
    c, p, raw = sample(monkeypatch)
    mutate(raw, role, edit)
    with pytest.raises(ValueError, match="PREFIX_" + reason):
        prep._inputs(c, p, raw, prep.clock())


@pytest.mark.parametrize(
    "reason", ["gap", "age", "late", "wrong_endpoint", "different_case", "clock", "duplicate"]
)
def test_origin(monkeypatch, reason):
    c, p, raw = sample(monkeypatch)
    at = prep.clock()
    if reason == "gap":
        p["max_gap_ns"] = NS
    elif reason == "age":
        p["max_age_ns"] = 5 * NS
    elif reason == "late":
        at = c["day"]["opening_ns"]
    elif reason == "wrong_endpoint":
        raw["pages"][1]["query"]["instId"] = "ETH-USDT-SWAP"
    elif reason == "different_case":
        c["request"] = s.dg("different")
    elif reason == "clock":
        raw["pages"][2]["received"] -= 1
    else:
        page = raw["pages"][0]
        page["body"] = '{"code":"0",' + page["body"][1:]
    with pytest.raises(ValueError):
        prep._inputs(c, p, raw, at)


@pytest.mark.parametrize("reason", ["neutral", "zero", "flat", "boundary", "constant"])
def test_no_label(monkeypatch, reason):
    c, p, raw = sample(monkeypatch)
    data, frames, close, period = prep._inputs(c, p, raw, prep.clock())
    if reason == "neutral":
        p["limits"].update(risk_on=1e-8, risk_off=0.01)
    elif reason == "zero":
        data["funding"]["fundingRate"] = "0"
    elif reason == "flat":
        data["marks"]["data"][0][4] = data["marks"]["data"][-1][4]
    elif reason == "boundary":
        p["limits"]["base_size"] = 5
    else:
        for i, row in enumerate(data["marks"]["data"]):
            row[4] = str(2**i)
    with pytest.raises(ValueError, match="NEUTRAL|UNDECIDED|CONSTANT"):
        prep.regimes.classify(
            p, data["marks"], close, [f["book"] for f in frames], data["funding"], period
        )


def test_values_and_alternate_classes(monkeypatch):
    c, p, raw = sample(monkeypatch, -1)
    data, frames, close, period = prep._inputs(c, p, raw, prep.clock())
    books = [v["book"] for v in frames]

    def measure():
        return prep.regimes.classify(p, data["marks"], close, books, data["funding"], period)

    result = measure()
    assert result["SPREAD_REGIME"]["metric"] == pytest.approx(0.0002 / 0.11 * 10000)
    assert result["LIQUIDITY_STATE"]["metric"] == 5
    assert result["VOLATILITY"]["metric"] == pytest.approx(0.00006183, rel=0.01)
    assert result["CRASH_STATE"]["metric"] == pytest.approx(1 - 1 / 1.12)
    assert result["FUNDING_REGIME"]["metric"] == pytest.approx(0.0001 / 8)
    assert result["RISK_ON_OFF"]["value"] == "risk-on"
    assert result["VENUE_MICROSTRUCTURE_STATE"]["value"] == "stable"
    assert result["VOLATILITY_CLUSTERING"]["value"] == "persistent"
    data["funding"]["fundingRate"] = "-.0001"
    books[1]["imbalance"] = 0.4
    p["limits"].update(
        risk_on=1e-7, risk_off=1e-6, base_size=6, spread_bps=20, vol=1e-7, drawdown=0.2
    )
    for i, r in enumerate(data["marks"]["data"]):
        r[4] = str(0.11 - i * 0.00001 + (0.001 if i % 3 == 0 else 0))
    alt = measure()
    assert all(alt[k]["value"] != result[k]["value"] for k in result)


@pytest.mark.parametrize(
    "reason", ["forecast", "scope", "known", "future", "epoch", "raw", "missing", "target", "label"]
)
def test_independent_replay(monkeypatch, reason):
    args = sample(monkeypatch)
    saved, _ = prep.derive(*args, lambda: None)
    last = saved["forecast"]["decisions"][-1]
    if reason == "forecast":
        saved["forecast"]["direction"] = "bear"
    elif reason == "scope":
        last["scope"] = "state-switch-" + "a" * 24
    elif reason == "known":
        saved["decision_ns"] -= 1
    elif reason == "future":
        saved["known_ns"] += 1
    elif reason == "epoch":
        last["composition"]["bull_survival_ref"]["trading_epoch"] += 1
    elif reason == "raw":
        mutate(args[2], "ticker", lambda a: a[0].update(vol24h="110"))
    elif reason == "missing":
        del saved["labels"]["CRASH_STATE"]
    elif reason == "target":
        saved["forecast"]["target"]["start"] = saved["forecast"]["target"]["end"]
    else:
        saved["labels"]["BULL_BEAR"]["value"] = "bear"
    with pytest.raises(ValueError, match="PREFIX_CHANGED|PREFIX_TIME"):
        prep.derive(*args, lambda: None, saved=saved, cutoff=prep.clock())


@pytest.mark.parametrize(
    "reason", ["future", "neutral", "invalid", "unversioned", "samples", "time", "source"]
)
def test_no_implicit_defaults(reason):
    now = prep.clock()
    p = policy(now)
    channels = dict(prep.ORIGINS)
    if reason == "future":
        p["calibration"]["known"] = ctx._iso(now + s.DAY)
    elif reason == "neutral":
        p["limits"]["risk_off"] = p["limits"]["risk_on"]
    elif reason == "invalid":
        p["limits"]["vol"] = float("nan")
    elif reason == "unversioned":
        del p["limits"]["drawdown"]
    elif reason == "samples":
        p["samples"] = 1
    elif reason == "time":
        p["max_age_ns"] += 1
    else:
        channels["labels"] = s.dg("other")
    with pytest.raises(ValueError, match="PREFIX_POLICY"):
        prep.regimes.validate(p, channels, 30 * NS)


def test_history_is_not_the_prediction(monkeypatch):
    case, p, raw = sample(monkeypatch)

    def fall(rows):
        for i, row in enumerate(rows):
            row[1:5] = [str(round(0.11 * (1 + i * 0.002), 8))] * 4

    mutate(raw, "marks", fall)
    evidence, _ = prep.derive(case, p, raw, lambda: None)
    assert evidence["labels"]["BULL_BEAR"]["value"] == "bear"
    assert evidence["forecast"]["direction"] == "bull"


def test_incomplete_confirmation(monkeypatch):
    c, p, raw = sample(monkeypatch)
    p["samples"] = 2
    raw["pages"] = raw["pages"][:13]
    with pytest.raises(ValueError, match="PREFIX_UNCONFIRMED"):
        prep.derive(c, p, raw, lambda: None)


@pytest.mark.parametrize("reason", ["redirect", "size", "pause", "signer", "config", "origin"])
def test_worker_blocks(provision, monkeypatch, reason):
    t = provision
    if reason in ("config", "origin"):
        make = policy

        def wrong(at):
            p = make(at)
            if reason == "config":
                p["config"] = s.dg("different")
            else:
                p["calibration"]["source"] = "missing"
            return p

        monkeypatch.setitem(globals(), "policy", wrong)
        with pytest.raises(ValueError, match="PREFIX_CONFIG|PREFIX_POLICY"):
            setup(t, monkeypatch)
        assert not (t.folder / "source/manifest.json").exists()
        return
    _, receive, poll = setup(t, monkeypatch)
    if reason == "pause":
        (t.folder / "PAUSE").touch()
        with pytest.raises(ValueError, match="PREFIX_STOP"):
            poll("author")
        return
    if reason == "signer":
        assert poll("author") == "WAIT_REGISTER"
        assert poll("witness") == "WAIT_AUTHOR"
        t.keys["author"] = t.keys["witness"]
        with pytest.raises(ValueError, match="JOURNAL_SIGNATURE"):
            poll("author")
    else:
        if reason == "redirect":
            monkeypatch.setattr(prep.HTTPSConnection, "status", 302)
        else:
            monkeypatch.setattr(prep.HTTPSConnection, "read", lambda self, n: b"x" * n)
        with pytest.raises(ValueError, match="PREFIX_HTTP|PREFIX_SIZE"):
            poll("author")
        with pytest.raises(ValueError, match="PREFIX_INTERRUPTED"):
            poll("author")
    assert receive() is None
