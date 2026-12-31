"""Artificial contracts and tapes exercise offline checks only. No acquisition or admission."""

from copy import deepcopy
from dataclasses import replace
from tests.learning import test_stunde_null_schedule_qualification_v1 as qualification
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
from decimal import Decimal
import json
from types import SimpleNamespace

import pandas as pd
import pytest

from scripts.ops import offline_schedule_external_v1 as external
from scripts.ops import offline_schedule_research_v1 as research
from src.experiments import scheduled_candidate_shadow_v1 as shadow
from src.experiments import scheduled_contract_v1 as products
from tests.learning import test_stunde_null_schedule_v1 as lab
from tests.learning import test_stunde_null_schedule_observer_v1 as observer
from tests.learning import test_stunde_null_schedule_preparation_v1 as prefix
from tests.learning import test_stunde_null_schedule_protocol_v1 as protocol
from tests.ops import test_offline_trial_cycle_v1 as tape

s, ctx, prep = external.s, external.ctx, prefix.prep
NATIVE = "ADA-USD_UM_XPERP-310919"
INDEX = "ADA-USD"
ID = "okx_eea:linear_dated_future:ADA:USD:USD:ada-usd_um_xperp-310919"
START = pd.Timestamp("2030-01-01T00:00Z").value
END = pd.Timestamp("2031-09-19T08:00Z").value


def venue():
    return dict(
        instId=NATIVE,
        instType="FUTURES",
        ctType="linear",
        ruleType="xperp",
        instFamily="ADA-USD_UM_XPERP",
        uly=INDEX,
        ctValCcy="ADA",
        settleCcy="USD",
        ctMult="1",
        ctVal="10",
        minSz="1",
        lotSz="1",
        tickSz="0.0001",
        state="live",
        listTime="1",
        expTime=str(END // 1_000_000),
    )


def design():
    return s.sealed(
        s._terms(
            START - 2 * s.DAY,
            open_ns=START,
            development_ns=START - s.DAY,
            slot=5,
            revision="a" * 40,
            instrument=ID,
            native=NATIVE,
            xperp=venue(),
            stress=lab.lab.POLICY,
            criteria={
                k: s.dg(k) for k in ("minimum_edge", "comparison", "replication", "uncertainty")
            },
        )
    )


def test_product():
    product = products.slot(NATIVE)
    assert (product.instrument_id, product.index_id, product.family) == (
        ID,
        INDEX,
        venue()["instFamily"],
    )
    assert product.instrument_type == "FUTURES" and not product.delivery_future
    d = design()
    assert s._read(d, d["sha256"])["xperp"] == venue()
    cap = SimpleNamespace(
        eligibility=True,
        canonical_instrument_id=ID,
        venue_native_inst_id=NATIVE,
        instrument_type="FUTURES",
        contract_type="linear_dated_future",
        base_currency="ADA",
        contract_value_currency="ADA",
        quote_currency="USD",
        settlement_currency="USD",
        expiry_time="2031-09-19T08:00:00Z",
        contract_value="10",
        tick_size=".0001",
        minimum_order_size="1",
        lot_size="1",
    )
    assert products.selection(product, venue(), cap, START) == venue()
    cap.contract_value = "1"
    with pytest.raises(ValueError, match="UNIVERSE"):
        products.selection(product, venue(), cap, START)


@pytest.mark.parametrize(
    "name",
    [
        "ADA-USD-310919",
        "ADA-USD_UM_XPERP-310231",
        "ADA-USD_UM_XPERP-SWAP",
        "ada-usd_um_xperp-310919",
        "ADA-USDT_UM_XPERP-310919",
    ],
)
def test_no_alias(name):
    with pytest.raises(ValueError):
        products.slot(name)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("instId", "ADA-USD-SWAP"),
        ("instFamily", INDEX),
        ("instType", "SWAP"),
        ("ruleType", "pre_market"),
        ("state", "suspend"),
        ("ctType", "inverse"),
        ("ctValCcy", "USD"),
        ("settleCcy", "USDT"),
        ("uly", NATIVE),
        ("tickSz", ".01"),
        ("ctVal", "1"),
        ("ctMult", "0"),
        ("lotSz", "0.1"),
        ("minSz", "NaN"),
        ("expTime", str(END // 1_000_000 - 1)),
        ("listTime", str(START // 1_000_000 + 1)),
    ],
)
def test_changed_terms(key, value):
    with pytest.raises(ValueError):
        products.verify(
            products.slot(NATIVE),
            venue(),
            START,
            START + s.DAY,
            observed=dict(venue(), **{key: value}),
        )


def test_deadline():
    day = design()["body"]
    terms = dict(
        first_close=ctx._iso(START + 3 * s.DAY),
        search_at=ctx._iso(START + 4 * s.DAY),
        second_close=ctx._iso(END - 361 * s.MIN),
        extra_fast=4,
        tolerance=0.1,
    )
    research._terms(terms, day)
    with pytest.raises(ValueError, match="CONTRACT"):
        research._terms(dict(terms, second_close=ctx._iso(END - 360 * s.MIN)), day)
    with pytest.raises(ValueError):
        research._terms(terms, dict(day, xperp=None))


def test_prefix_and_confirmation(monkeypatch):
    case, policy, raw = prefix.sample(monkeypatch)
    day = case["day"]
    day.update(instrument=ID)
    day["window"].update(native=NATIVE, xperp=venue())
    day["selection"].update(native=NATIVE, instrument=ID, xperp=venue())
    as_xperp(case, policy, raw)
    evidence, records = prep.derive(case, policy, raw, lambda: None)
    assert len(evidence["labels"]) == 10 and evidence["forecast"]["direction"] == "bull"
    assert prep.derive(case, policy, raw, lambda: None, saved=evidence, cutoff=prep.clock()) == (
        evidence,
        records,
    )
    prefix.mutate(raw, "venue", lambda v: v[0].update(ctVal="1"))
    with pytest.raises(ValueError):
        prep._inputs(case, policy, raw, prep.clock())


def test_single_quantity_and_settlement():
    opening = START // ctx.NS
    rule = protocol.rule_for(NATIVE, opening)
    rule["xperp"] = venue()
    profile = rule["profile"]
    profile.update(currency="USD")
    profile["contracts"][NATIVE].update(quote_currency="USD", contract_size="10")
    window = dict(start=ctx._iso(START + s.MIN), end=ctx._iso(START + 360 * s.MIN))

    def check():
        protocol.single.validate(rule, NATIVE, window, opening - 600 * 60, opening - 100 * 60)

    check()
    signal = dict(targets=(1, 1, 1), labels=dict(TREND_RANGE=dict(value="trend")))
    entry = dict(mark="10", book=dict(asks=[["10", "10", "0", "2"]]))
    exit_point = dict(mark="11", book=dict(bids=[["11", "10", "0", "2"]]))
    result = protocol.single.trade(rule, "a", [signal, entry, exit_point])
    assert Decimal(result["normal"]["entry"]) == 100
    assert Decimal(result["normal"]["fee"]) == Decimal(".21")
    assert Decimal(result["stress"]["entry"]) == 200
    profile["contracts"][NATIVE]["contract_size"] = "1"
    with pytest.raises(ValueError, match="SINGLE_SIZE"):
        check()
    profile["currency"] = "USDT"
    with pytest.raises(ValueError, match="SINGLE_PROFILE"):
        check()


def test_three_arms():
    spec, tapes = protocol.evidence.portfolio(NATIVE)
    profile = spec["profile"]
    profile["currency"] = "USD"
    profile["contracts"][NATIVE]["quote_currency"] = "USD"
    contract = observer.sync._contracts(profile)[NATIVE]
    plan = dict(spec["plans"]["rise"], currency="USD", profile=s.dg(profile))
    rows = [dict(row, currency="USD") for row in tapes["rise"]]
    expected = observer.sync.statement(plan, observer.sync._ledger(profile, plan, rows))
    statement, journal = observer.subject.accounts.reconcile(
        profile, contract, plan, rows, lambda: None
    )
    assert expected == statement
    assert set(statement["points"][-1]["arms"]) == {"all", "a", "b"}
    assert Decimal(journal[1]["arms"]["all"]["a"]["funding"]) == Decimal("-.1")


def test_two_windows_and_restart():
    d = design()
    shared = s.sealed(
        dict(question=dict(scope=dict(instrument=ID, native=NATIVE)), receipt="public")
    )
    bundle = s.sealed(dict(shared=shared))
    evidence = s.sealed(dict(bundle=bundle, role_returns=dict(public="public")))
    proof = dict(evidence=evidence, trusted=evidence["sha256"], bundle_pin=bundle["sha256"])

    def read(**kw):
        assert kw["native"] == NATIVE and kw["underlying"] == INDEX
        return row["responses"]

    for phase in (3, 4):
        plan = dict(native=NATIVE, underlying=INDEX, first_close=ctx._iso(START + phase * s.DAY))
        points = {}
        for i in range(360):
            if i in (0, 180):
                observe = research.cycle._fixed_observer(d, d["sha256"], proof, read)
            row = tape.minute(plan, i, "moderate")
            reply = row["responses"]["funding"]
            body = json.loads(reply["body"])
            body["data"][0].update(instType="FUTURES")
            reply["body"] = json.dumps(body)
            close = pd.Timestamp(row["close"])
            ohlcv = row["responses"]["ohlcv"]
            data = json.loads(ohlcv["body"])
            data["data"][0][6] = "20"
            ohlcv["body"] = json.dumps(data)
            assert observe(native=NATIVE, underlying=INDEX, close=row["close"]) == row["responses"]
            selected = shadow._minute(plan, close, row)
            shadow._funding(points, close, selected)
        assert len(points) == 1
        data["data"][0][6] = "2"
        ohlcv["body"] = json.dumps(data)
        with pytest.raises(ValueError, match="XPERP_VOLUME"):
            observe(native=NATIVE, underlying=INDEX, close=row["close"])
        with pytest.raises(ValueError, match="INSTRUMENT_CHANGE"):
            observe(native="ADA-USD-SWAP", underlying=INDEX, close=row["close"])
        with pytest.raises(ValueError, match="INSTRUMENT_CHANGE"):
            observe(native=NATIVE, underlying=NATIVE, close=row["close"])
        bad = deepcopy(row)
        bad["responses"]["funding"]["body"] = reply["body"].replace("FUTURES", "SWAP")
        with pytest.raises(ValueError, match="SHADOW_FUNDING"):
            shadow._minute(plan, close, bad)


def test_external_pair(tmp_path, monkeypatch):
    from scripts.ops import offline_schedule_study_v1 as study

    root, source, counter = [tmp_path / p for p in ("root", "source", "counter")]
    for path in (root, source, counter):
        path.mkdir(mode=0o700)
    date = ctx._at("2023-10-02T00:00:00Z")
    window = dict(
        start=ctx._iso(date + s.MIN), end=ctx._iso(date + 120 * s.MIN), native=NATIVE, xperp=venue()
    )
    key = ctx._iso(date - s.DAY)
    binding = dict(
        days={key: window},
        paths=study._roots(root, source, counter),
        channels={k: external.ORIGINS.get(k, s.dg(k)) for k in study.CHANNELS},
    )
    calls = []

    def page(endpoint, params, limiter):
        calls.append((endpoint, params))
        if endpoint.endswith("/instruments"):
            assert params == dict(instType="FUTURES", instId=NATIVE)
            data = [venue()]
        elif "funding" in endpoint:
            assert params["instId"] == NATIVE
            data = [
                dict(
                    instId=NATIVE,
                    instType="FUTURES",
                    fundingRate=".0001",
                    fundingTime=str(date // 1_000_000),
                )
            ]
        else:
            assert params["instId"] == (INDEX if "index" in endpoint else NATIVE)
            data = []
            for n in range(1, int(params["limit"]) + 1):
                at = int(params["after"]) - n * 60000
                if at < date // 1_000_000:
                    break
                volume = ["2", "20", "2000"] if endpoint.endswith("/history-candles") else []
                data.append([str(at), "100", "102", "99", "100", *volume, "1"])
        return json.dumps(dict(code="0", data=data)).encode(), data

    monkeypatch.setattr(external.public, "read_page", page)

    def deliver(second):
        return external.deliver(
            root, binding, key, trusted=s.dg(binding), veto=lambda: False, second=second
        )

    assert deliver(False) == "PUBLISHED" and deliver(True) == "CORROBORATED"
    before = len(calls)
    with s.offline_copy(source, counter):
        feeds = study._Feeds(root, binding, dict(native=NATIVE, previous_end=key), lambda: False)
        data, _ = feeds.get("execution", external.h._now().value)
        marks, _ = feeds.get("reference", external.h._now().value)
        assert set(marks.values()) == {100} and len(study.frame_of(data)) == 120
        assert feeds.pins["reference"]["captures"] == feeds.pins["execution"]["captures"]
    assert before == len(calls)


def test_frozen_corpus(tmp_path):
    family = s.family
    d = design()
    run = SimpleNamespace(identity=lambda: "original", sha=d["body"]["revision"])
    binding = dict(run=run.identity(), slot=5, native=NATIVE, instrument=ID)
    bars = pd.DataFrame(index=pd.date_range(ctx._iso(START + s.MIN), periods=1440, freq="min"))
    cfg = json.loads(s.CONFIG.read_bytes())
    token = family._active.set((tmp_path, d, d["sha256"], lambda: False))
    try:

        def bind(v):
            return family.binding(
                tmp_path, dict(binding=binding), run, cfg, dict(venue=v, run=run.identity()), bars
            )

        assert bind(venue()) == d["sha256"]
        with pytest.raises(ValueError):
            bind(dict(venue(), instType="SWAP"))
        with pytest.raises(ValueError):
            bind(dict(venue(), ctVal="1"))
    finally:
        family._active.reset(token)


def as_xperp(case, policy, raw):
    day = case["day"]
    raw["case"] = s.dg(case)
    close = day["opening_ns"] - s.MIN
    for page, (role, path, args) in zip(
        raw["pages"], prep._requests(NATIVE, close, policy["samples"]), strict=True
    ):
        assert page["path"] == path and page["role"] == role
        assert args["instId"] == (INDEX if role == "index" else NATIVE)
        if role in ("venue", "oi", "mark"):
            assert args["instType"] == "FUTURES"
        page["query"] = args
        payload = json.loads(page["body"])
        row = payload["data"][0]
        if role == "venue":
            payload["data"] = [venue()]
        elif role == "index":
            row.update(instId=INDEX)
        elif role == "candles":
            for candle in payload["data"]:
                candle[6] = "50"
        elif role not in ("book", "marks"):
            row.update(instId=NATIVE, instType="FUTURES")
        page["body"] = json.dumps(payload)


@pytest.mark.usefixtures("n1_path_reservation")
def test_mixed_qualification_and_binding(prepared, monkeypatch):
    t = prepared
    options = t.spec["qualification"]["days"][t.key]
    [old] = options
    for table in (t.spec["journal"]["funding"][t.key], options):
        table[NATIVE] = json.loads(json.dumps(table[old]).replace(old, NATIVE))
    rule = options[NATIVE]
    rule["xperp"] = venue()
    p = rule["profile"]
    p.update(currency="USD")
    p["contracts"][NATIVE].update(quote_currency="USD", contract_size="10")
    historical = qualification.historical

    def samples(native, policy, opening, mp, side):
        sample = historical(old, policy, opening, mp, side)
        if native == NATIVE:
            case, raw = sample["case"], sample["raw"]
            case["day"]["window"] = dict(native=NATIVE, xperp=venue())
            as_xperp(case, policy, raw)
            inputs, frames, close, period = prep._inputs(case, policy, raw, sample["known_ns"])
            sample["result"] = s.dg(
                prep.regimes.classify(
                    policy,
                    inputs["marks"],
                    close,
                    [x["book"] for x in frames],
                    inputs["funding"],
                    period,
                )
            )
        return sample

    monkeypatch.setattr(qualification, "historical", samples)
    t.bodies[0] = qualification.prepare(t, t.plan, monkeypatch)
    body = t.bodies[0]
    body["options"][NATIVE]["xperp"] = venue()
    t.packet = t.propose()
    t.host = replace(t.host, trusted=t.packet["sha256"])
    entry = t.packet["body"]["days"][0]
    qualification.sign(t, entry, body)
    t.retained.update(qualification.q.anchors(entry["preview"]["body"], body))
    t.file()
    reviewed = qualification.subject.review(t.packet, trusted=t.host.trusted, keeper=t.keeper)
    assert reviewed["body"]["status"] == "REVIEW_ONLY" and not t.count
    pick = prep.market.owner.load_and_validate_selection_v1().selection
    pick.instrument_id, pick.venue_native_id = ID, NATIVE
    cap = prep.market.owner.load_and_validate_universe_snapshot_v1().snapshot.instruments[0]
    cap.canonical_instrument_id, cap.venue_native_inst_id = ID, NATIVE
    t.chosen.update(instrument=ID, native=NATIVE, xperp=venue())
    t.start()
    t.clock.now = max(t.clock.now, t.p["start_ns"] / ctx.NS + 1)
    first, second = t.step()
    assert first["status"] in ("WAIT_SIGNAL", "WAIT_CALENDAR"), first
    saved = qualification.subject.read(t.folder, "source/manifest.json")
    assert saved["first"][t.key]["choice"]["native"] == NATIVE
    assert saved["series"]["body"]["days"][0]["xperp"] == venue()
    [window] = saved["study"]["days"].values()
    assert window["xperp"] == venue()
