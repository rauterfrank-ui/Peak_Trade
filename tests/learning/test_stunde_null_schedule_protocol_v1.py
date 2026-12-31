"""Synthetic public pages and illustrative thresholds, never a real admission."""

from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
import pytest

from scripts.ops import offline_schedule_protocol_v1 as subject
from tests.learning import test_stunde_null_schedule_preparation_v1 as previous
from tests.learning.test_stunde_null_schedule_preparation_v1 import (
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
from tests.ops import test_double_play_synchronized_portfolio_v1 as portfolio

single, prep, s, ctx, NS = subject.single, subject.prep, subject.s, subject.ctx, subject.NS
evidence = previous.prev.lab.evidence
sync = ctx.portfolio
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def rule_for(native, opening):
    profile = evidence.portfolio(native)[0]["profile"]
    profile["contracts"][native]["tick_size"] = "0.0001"
    members = dict(
        a=dict(
            strategy="ma_crossover",
            params=dict(fast_window=3, slow_window=9),
            quantity="1",
            blocks=[[opening - 460 * 60], [opening - 350 * 60]],
        ),
        b=dict(
            strategy="breakout_donchian",
            params=dict(lookback=5),
            quantity="1",
            blocks=[[opening - 240 * 60], [opening - 130 * 60]],
        ),
    )
    phases = [
        dict(name=k, start=opening + t, phase_known=opening + t - 5)
        for k, t in (("rise", 140), ("drop", 240))
    ]
    return dict(
        profile=profile,
        members=members,
        phases=phases,
        stride=10,
        count=3,
        seed=7,
        minimum=1,
        thresholds={k: 0.5 for k in single.MEASURES},
        stress_bps="1",
        stress_size=2,
        calendar=dict(
            known=ctx._iso(prep.clock() - 1),
            source=s.dg("announced"),
            events=[opening, opening + 150, opening + 250],
        ),
        hypothesis=s.dg("test joint contribution"),
    )


def install_pages(t, monkeypatch, point):
    key, block, start, kind, at = point
    t.clock.now = at + 1
    previous.pages(
        t.chosen["native"],
        (at + 60) * NS,
        monkeypatch,
        lambda seconds: setattr(t.clock, "now", t.clock.now + seconds),
    )
    connection = prep.HTTPSConnection
    prior = connection.request

    def request(self, method, uri):
        prior(self, method, uri)
        d = json.loads(self.raw)
        rows = d["data"]
        if "instruments?" in uri:
            rows[0]["minSz"] = "1"
        if "funding-rate" in uri:
            rows[0]["fundingTime"] = str(
                (t.opening - 8 * 3600 if "history" in uri else t.opening) * 1000
            )
            if "history" not in uri:
                rows[0].update(
                    prevFundingTime=str((t.opening - 8 * 3600) * 1000),
                    nextFundingTime=str((t.opening + 150) * 1000),
                )
        if "history-candles" in uri:
            for i, r in enumerate(rows):
                r[1:5] = [str(0.11 + abs(i - 5) * 0.0001)] * 4
        if "mark-price-candles" in uri and block == 1:
            for i, r in enumerate(rows):
                r[1:5] = [str(0.11 - i * 0.00001 + (0.001 if i % 3 == 0 else 0))] * 4
        if kind == "exit":
            if "books?" in uri:
                for side in ("asks", "bids"):
                    for r in rows[0][side]:
                        r[0] = str(Decimal(r[0]) + Decimal(".002"))
            if "mark-price?" in uri:
                rows[0]["markPx"] = str(Decimal(rows[0]["markPx"]) + Decimal(".002"))
        self.raw = json.dumps(d).encode()

    monkeypatch.setattr(connection, "request", request)


def selected_units(t, monkeypatch):
    from types import SimpleNamespace

    t.chosen["round"] = 2
    venue = SimpleNamespace(
        eligibility=True,
        canonical_instrument_id=t.chosen["instrument"],
        venue_native_inst_id=t.chosen["native"],
        tick_size="0.00010",
        minimum_order_size="1.0",
        lot_size="1",
    )
    snapshot = SimpleNamespace(snapshot_id=t.chosen["universe"], instruments=[venue])
    load = prep.market.owner.load_and_validate_universe_snapshot_v1

    def original(path, *, expected_repository_sha):
        if path.parent.name != t.key:
            return load(path, expected_repository_sha=expected_repository_sha)
        assert path.name == "cap21-2" and expected_repository_sha == t.chosen["revision"]
        return SimpleNamespace(ok=True, snapshot=snapshot)

    monkeypatch.setattr(prep.market.owner, "load_and_validate_universe_snapshot_v1", original)
    return snapshot


def configure(t, monkeypatch, *, adjust=lambda plan: None, run=None):
    original = t.start

    def poll(role, stop=False):
        def sign(channel, message):
            assert channel == "protocol"
            return t.keys[role].sign(message).signature.hex()

        return subject.requested(
            t.folder, trusted=t.trusted, veto=lambda: stop, role=role, sign=sign
        )

    t.poll = poll

    def start():
        t.universe = selected_units(t, monkeypatch)
        proposal = deepcopy(t.proposal["body"])
        plan = proposal["study"]
        t.opening = ctx._at(plan["windows"][t.key]["start"]) // NS - 60
        native = t.chosen["native"]
        t.rule = rule_for(native, t.opening)
        plan["channels"]["protocol"] = subject.ORIGIN
        plan["qualification"] = dict(schema=single.VERSION, days={t.key: {native: t.rule}})
        adjust(plan)
        t.proposal = s.sealed(proposal)
        t.trusted = original()
        t.bound = s.read_v1(t.folder / "source/manifest.json")["study"]
        [t.day] = t.bound["journal"]["calendar"].values()
        if run:
            run(t, monkeypatch)
        return t.trusted

    t.start = start
    parent, receive, prefix = previous.setup(t, monkeypatch)
    connection = prep.HTTPSConnection
    old = connection.request

    def announced(self, method, uri):
        old(self, method, uri)
        if "funding-rate?" in uri:
            data = json.loads(self.raw)
            data["data"][0]["nextFundingTime"] = str((t.opening + 150) * 1000)
            self.raw = json.dumps(data).encode()

    monkeypatch.setattr(connection, "request", announced)
    t.receive = receive
    t.parent = parent
    t.prefix = prefix
    return t


def collect(t, monkeypatch):
    assert t.poll("author")[t.key]["status"] == "WAIT_POINT"
    for point in single.schedule(t.rule):
        install_pages(t, monkeypatch, point)
        assert t.poll("author")[t.key]["status"] == "WAIT_CONFIRMATION"
        monkeypatch.setattr(prep, "HTTPSConnection", lambda *a, **kw: pytest.fail("reacquired"))
        assert t.poll("witness")[t.key]["status"] == "OBSERVED"
    t.clock.now += 60
    for role in ("author", "witness", "author", "witness"):
        status = t.poll(role)[t.key]["status"]
    assert status == "QUALIFIED"


def publish(t):
    assert t.poll("witness")[t.case["request"]] == "WAIT_SOURCE"
    for role, status in zip(
        ("author", "witness", "author", "witness"),
        ("WAIT_REGISTER", "WAIT_AUTHOR", "SIGNED", "CONFIRMED"),
        strict=True,
    ):
        assert t.prefix(role) == status
        assert t.poll(role)[t.case["request"]] == status
    response = t.receive()
    lock = ctx._freeze(t.parent, *response, prep.clock())
    path = Path(t.bound["paths"][0][0]) / f"protocol/{s.dg(t.window)}.json"
    spec = s.read_v1(path)["value"]
    assert lock["body"]["design"]["portfolio"] == sync.digest(spec)
    return spec, lock


def test_to_portfolio(provision, monkeypatch):
    t = configure(provision, monkeypatch, run=collect)
    spec, lock = publish(t)
    _, tapes = evidence.portfolio(t.window["native"])
    priors = spec["protocol"]["single_receipts"]
    assert len({v["strategy"] for v in priors.values()}) == 2
    for name, p in spec["plans"].items():
        assert p["data"] == prep.trace.dataset(t.case, p)
        for row in tapes[name]:
            row.update(session=p["session"], data=p["data"])
            for k, order in row["orders"].items():
                order["experiment"] = p["identities"][k]["identity_digest"]
    statements = portfolio.attest(spec, tapes)
    now = t.opening + 300
    monkeypatch.setattr(sync, "time", lambda: now)
    result = sync.evaluate(
        spec,
        tapes,
        statements,
        trusted_spec=sync.digest(spec),
        trusted_observations=sync.digest(tapes),
        trusted_statements=sync.digest(statements),
        known=now,
    )["body"]
    assert set(result["portfolio"]) == set(spec["plans"])
    for view in result["portfolio"].values():
        assert not view["record"]["applied_allocation"]
        rows = view["record"]["member_results"]
        assert len(rows) == 2
        for row in rows:
            member = view["experiments"][row["experiment_id"]]["component"]
            assert row["strategy_layer"] == priors[member]["observation"]
        for item in view["experiments"].values():
            assert item["prior"] == priors[item["component"]]
    t.clock.now = t.opening + 5
    assert t.receive(lock) is None
    reader = subject.Studies(t.bound, t.day, lambda: None)
    results = {k: reader.result(k) for k in ("a", "b")}
    for k, item in results.items():
        assert priors[k]["study"] == item["pin"]
        assert priors[k]["observation"] == item["body"]["study"]["observation"]
    issued = spec["protocol"]["issued"]
    results["a"]["confirmed_ns"] = issued * NS
    with pytest.raises(ValueError, match="SINGLE_NOT_ADMITTED"):
        subject._spec(t.case, t.rule, results, issued)
    results["a"] = reader.result("a")
    results["a"]["body"]["study"]["qualified"] = False
    with pytest.raises(ValueError, match="SINGLE_NOT_ADMITTED"):
        subject._spec(t.case, t.rule, results, issued)
    name = subject._name(reader.scope, ["result", "a"])
    path = reader.source / name
    original = path.read_bytes()
    saved = s.read_v1(path)
    saved["body"]["study"]["observation"]["signal_quality"] = -1
    path.unlink()
    s.publish_v1(path, saved)
    with pytest.raises(ValueError, match="SINGLE_REPLAY"):
        reader.result("a")
    path.unlink()
    path.write_bytes(original)
    (reader.counter / name).unlink()
    with pytest.raises(ValueError, match="SINGLE_MISSED"):
        t.receive(lock)


OPENING = 1893456060
NATIVE = "ADA-USDT-SWAP"


def validate(rule):
    window = dict(start=ctx._iso((OPENING + 60) * NS), end=ctx._iso((OPENING + 600) * NS))
    single.validate(rule, NATIVE, window, OPENING - 86400, OPENING - 6100)


@pytest.mark.parametrize(
    ("edit", "reason"),
    [
        (
            lambda x: x["members"]["b"].update(
                strategy="ma_crossover", params=dict(fast_window=4, slow_window=9)
            ),
            "DUPLICATE",
        ),
        (lambda x: x["members"]["a"].update(strategy="ma"), "IMPLEMENTATION"),
        (lambda x: x["members"]["a"]["params"].update(fast_window=8), "PARAMS"),
        (lambda x: x["members"]["a"].update(quantity=".5"), "MEMBER"),
        (lambda x: x["members"]["b"].update(quantity="1.5"), "MEMBER"),
        (lambda x: x["profile"].update(currency="USD"), "PROFILE"),
        (lambda x: x["profile"]["instruments"].update(b="ETH-USDT-SWAP"), "PROFILE"),
        (lambda x: x["profile"].update(priority=["a", "a"]), "PROFILE"),
        (lambda x: x["profile"].update(loss_limit="201"), "PROFILE"),
        (lambda x: x.update(minimum=True), "RULE"),
        (lambda x: x.update(stress_size=1), "RULE"),
        (lambda x: x.update(stress_bps="0"), "RULE"),
        (lambda x: x["thresholds"].update(signal_quality=False), "RULE"),
        (lambda x: x["thresholds"].update(execution_robustness=float("nan")), "RULE"),
        (lambda x: x["thresholds"].pop("parameter_stability"), "RULE"),
        (lambda x: x["members"]["b"]["blocks"][0].append(OPENING - 239 * 60), "SPLIT"),
        (lambda x: x["members"]["b"]["blocks"][0].__setitem__(0, OPENING - 260 * 60), "SPLIT"),
        (lambda x: x["members"]["b"]["blocks"][1].__setitem__(0, OPENING - 80 * 60), "LATE"),
        (lambda x: x["calendar"]["events"].insert(0, OPENING - 129 * 60), "SPLIT"),
        (lambda x: x["calendar"]["events"].clear(), "FUNDING"),
        (lambda x: x["calendar"].update(known=ctx._iso(prep.clock() + 3600 * NS)), "FUNDING"),
        (lambda x: x["phases"].pop(), "PHASES"),
        (lambda x: x["phases"][1].update(name="rise"), "PHASES"),
        (lambda x: x["phases"][1].update(phase_known=OPENING + 160), "PHASE"),
        (lambda x: x["phases"][0].update(phase_known=OPENING + 140), "PHASE"),
        (lambda x: x["phases"][1].update(start=OPENING + 590), "SPAN"),
        (lambda x: x.update(count=1), "PHASES"),
    ],
)
def test_bad_proposal(edit, reason):
    rule = rule_for(NATIVE, OPENING)
    validate(rule)
    edit(rule)
    with pytest.raises(ValueError, match="SINGLE_" + reason):
        validate(rule)


def test_other_registered_implementation():
    rule = rule_for(NATIVE, OPENING)
    m = rule["members"]["a"]
    m.update(strategy="rsi_reversion", params=dict(rsi_window=14, lower=30, upper=70))
    validate(rule)
    assert [v.rsi_window for v in single.variants(m)] == [13, 14, 15]


def points(side=1, change=2, targets=None, bucket="trend", depth="10"):
    def quote(price):
        return dict(
            mark=str(price),
            book=dict(
                asks=[[str(price + Decimal(".1")), depth, 0, 1]],
                bids=[[str(price - Decimal(".1")), depth, 0, 1]],
            ),
        )

    return [
        dict(labels=dict(TREND_RANGE=dict(value=bucket)), targets=targets or [side] * 3),
        quote(10),
        quote(10 + change),
    ]


@pytest.mark.parametrize("side", [-1, 1])
def test_units_and_depth(side):
    rule = rule_for(NATIVE, OPENING)
    rule["profile"]["contracts"][NATIVE]["contract_size"] = "10"
    row = single.trade(rule, "a", points(side, 2 * side))
    assert row["correct"] and row["robust"]
    amount = Decimal(20 + side * 2) * 10
    assert Decimal(row["normal"]["fee"]) == amount / 1000
    assert Decimal(row["normal"]["net"]) == 18 - amount / 1000
    assert Decimal(row["stress"]["net"]) == 36 - 2 * amount * Decimal(".0011")
    row = single.trade(rule, "a", points(side, 2 * side, depth="1"))
    assert row["correct"] and not row["robust"]
    assert row["stress"]["status"] == "INSUFFICIENT_DEPTH"
    assert "net" not in row["stress"]


def test_weighting():
    rule = rule_for(NATIVE, OPENING)
    cases = [
        points(),
        points(change=0),
        points(change=Decimal(".1"), bucket="range"),
        points(-1, -2, targets=[1, -1, -1], bucket="range"),
        points(0),
    ]
    rule["members"]["a"]["blocks"] = [[60, 240], [420, 600, 780]]
    rows = {60 + i * 180 + j * 60: p for i, group in enumerate(cases) for j, p in enumerate(group)}
    day = dict(selection=dict(revision="a" * 40))
    result = single.evaluate(day, rule, "a", rows)
    assert result["active"] == 4 and len(result["trials"]) == 5
    assert result["observation"] == dict(
        signal_quality=0.75,
        execution_robustness=0.5,
        regime_suitability=0.5,
        parameter_stability=0.5,
    )
    assert result["qualified"]
    rule["thresholds"]["parameter_stability"] = 0.51
    assert not single.evaluate(day, rule, "a", rows)["qualified"]
    for row in rows.values():
        if "labels" in row:
            row["labels"]["TREND_RANGE"]["value"] = "trend"
    with pytest.raises(ValueError, match="SINGLE_COVERAGE"):
        single.evaluate(day, rule, "a", rows)
    rows[60]["targets"] = rows[240]["targets"] = [0] * 3
    with pytest.raises(ValueError, match="SINGLE_BLOCK"):
        single.evaluate(day, rule, "a", rows)


def test_no_backfill(provision, monkeypatch):
    def interrupted(t, mp):
        point = next(single.schedule(t.rule))
        install_pages(t, mp, point)
        with pytest.raises(ValueError, match="SINGLE_STOP"):
            t.poll("author", True)
        assert t.poll("witness")[t.key]["status"] == "WAIT_CONFIRMATION"
        assert t.poll("author")[t.key]["status"] == "WAIT_CONFIRMATION"
        t.clock.now = point[-1] + 60
        with pytest.raises(ValueError, match="SINGLE_MISSED"):
            t.poll("witness")

    t = configure(provision, monkeypatch, run=interrupted)
    with pytest.raises(ValueError, match="SINGLE_MISSED"):
        t.poll("author")


@pytest.mark.parametrize(
    ("role", "edit", "reason"),
    [
        ("venue", lambda rows: rows[0].update(ctMult="2"), "SINGLE_UNITS"),
        ("venue", lambda rows: rows[0].update(minSz="2"), "SINGLE_UNITS"),
        ("venue", lambda rows: rows[0].update(lotSz="0.5"), "SINGLE_UNITS"),
        (
            "funding",
            lambda rows: rows[0].update(nextFundingTime=str((OPENING + 3600) * 1000)),
            "SINGLE_FUNDING",
        ),
        ("candles", lambda rows: rows[0].__setitem__(-1, "0"), "FINAL_GRID"),
        (
            "book",
            lambda rows: rows[0].update(ts=str(int(rows[0]["ts"]) - 3000)),
            "SINGLE_UNITS",
        ),
        ("clock", None, "SINGLE_CLOCK"),
        ("settlement", None, "SINGLE_SETTLEMENT"),
    ],
)
def test_native_sample(monkeypatch, role, edit, reason):
    from types import SimpleNamespace

    t = SimpleNamespace(chosen=dict(native=NATIVE), opening=OPENING, clock=SimpleNamespace())
    rule = rule_for(NATIVE, OPENING)
    schedule = single.schedule(rule)
    signal, entry = next(schedule), next(schedule)
    point = entry if role == "settlement" else signal
    sample = single.sample_case(dict(day=dict(window=dict(native=NATIVE))), rule, point)
    install_pages(t, monkeypatch, point)
    monkeypatch.setattr(prep, "clock", lambda: t.clock.now * NS)
    policy = previous.policy(prep.clock())
    raw = prep._capture(sample, policy, lambda: None)
    known = prep.clock()
    single.observe(sample, rule, policy, raw, known)
    if role == "settlement":
        previous.mutate(
            raw, "settled", lambda rows: rows[0].update(fundingTime=str(point[-1] * 1000))
        )
        previous.mutate(
            raw, "funding", lambda rows: rows[0].update(prevFundingTime=str(point[-1] * 1000))
        )
    elif role == "book":
        # Preserve the book cadence. Only the first event predates the observation minute.
        for i in range(policy["samples"]):
            previous.mutate(raw, role, edit, index=i)
    elif role == "clock":
        known += 1
    else:
        previous.mutate(raw, role, edit)
    with pytest.raises(ValueError, match=reason):
        single.observe(sample, rule, policy, raw, known)


@pytest.mark.parametrize(
    ("adjust", "reason"),
    [
        (lambda plan: plan.pop("qualification"), "SINGLE_REQUIRED"),
        (lambda plan: plan["qualification"].update(schema="v0"), "SINGLE_MANDATE"),
        (lambda plan: plan["channels"].update(protocol=s.dg("generic")), "SINGLE_MANDATE"),
    ],
)
def test_no_downgrade(provision, monkeypatch, adjust, reason):
    with pytest.raises(ValueError, match=reason):
        configure(provision, monkeypatch, adjust=adjust)


def test_effective_identity():
    rule = rule_for(NATIVE, OPENING)
    day = dict(selection=dict(revision="a" * 40))
    m = rule["members"]["b"]
    m.update(strategy="rsi_reversion", params=dict(rsi_window=14, lower=30, upper=70))
    ident = single.identity(day, rule, "b", s.dg("data"))
    strategy = single.variants(m)[1]
    assert ident["strategy_identity"] == "rsi_reversion.v" + strategy.meta.version
    assert strategy.config["use_wilder"] is True
    assert ident["strategy_params_digest"] == sync.domain_separated_digest(
        "strategy_params", strategy.config
    )
