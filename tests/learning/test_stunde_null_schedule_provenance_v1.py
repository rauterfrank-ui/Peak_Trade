"""Forward 08c contracts on synthetic inputs only. No HTTP, real keys or trading."""

from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace

from nacl.signing import SigningKey
import pandas as pd
import pytest

from scripts.ops import offline_schedule_provenance_v1 as trace
from scripts.ops import offline_schedule_study_v1 as study_reader
from scripts.ops import offline_schedule_supply_v1 as supply
from tests.learning import test_stunde_null_schedule_study_v1 as lab
from tests.learning.test_stunde_null_schedule_study_v1 import (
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

s, ctx, public = trace.s, trace.ctx, trace.public
pytestmark = pytest.mark.usefixtures("n1_path_reservation")

# Only the old research fixture needs the pre-frozen 2030 calendar. Cold entry
# must issue its own calendar once, at dates derived from the actual parent.
policy = pytest.fixture(lab.policy.__wrapped__)


def settings(plan, key, symbol, known):
    keys = {r: SigningKey.generate() for r in ("author", "witness")}
    plan["channels"].update(public.ORIGINS)
    pair = {r: bytes(k.verify_key).hex() for r, k in keys.items()}
    funding = dict(
        native=symbol,
        event=known,
        known=known,
        source=s.dg("timetable"),
        anchor=ctx._iso(ctx._at(plan["windows"][key]["start"]) - s.MIN),
    )
    plan["journal"] = dict(
        schema=trace.VERSION,
        operation=trace.OPERATION,
        lead_ns=30 * ctx.NS,
        reserve_ns=120 * ctx.NS,
        keys={k: dict(pair) for k in plan["channels"]},
        funding={key: {symbol: funding}},
    )
    return keys


def _grid(t, proposal):
    due = int(t.key) + s.DAY + s.master.CRON * ctx.NS
    opening = due + 10 * s.MIN
    last = opening + 960 * s.MIN
    a = last + 11 * s.MIN
    proposal["windows"][t.key].update(
        first_close=ctx._iso(a + s.MIN),
        search_at=ctx._iso(a + 420 * s.MIN),
        second_close=ctx._iso(a + 481 * s.MIN),
    )
    return lab.policy_for(t.folder, t.key, ctx._iso(opening + s.MIN), ctx._iso(last))


@pytest.mark.parametrize(
    "reason",
    [
        "valid",
        "self",
        "cross",
        "anchor",
        "instrument",
        "future",
        "late",
        "lead",
        "inside",
        "operation",
        "public",
    ],
)
def test_cold_contract(provision, reason):
    t = provision
    proposal = deepcopy(t.proposal["body"])
    symbol = t.chosen["native"]
    plan = _grid(t, proposal)
    settings(plan, t.key, symbol, ctx._iso(trace.roles._clock() - 1))
    policy = plan["journal"]
    pair = policy["keys"]["labels"]
    anchor = policy["funding"][t.key][symbol]
    if reason == "self":
        pair["witness"] = pair["author"]
    elif reason == "cross":
        pair["witness"] = policy["keys"]["books"]["author"]
        pair["author"] = bytes(SigningKey.generate().verify_key).hex()
    elif reason == "anchor":
        anchor["anchor"] = plan["windows"][t.key]["start"]
    elif reason == "instrument":
        anchor["native"] = "OTHER-USDT-SWAP"
        policy["funding"][t.key] = {anchor["native"]: anchor}
    elif reason == "future":
        anchor["known"] = anchor["anchor"]
    elif reason in ("lead", "late", "inside"):
        due = int(t.key) + s.DAY + s.master.CRON * ctx.NS
        ready = ctx._at(plan["windows"][t.key]["end"]) + s.MIN
        deadline = ctx._at(proposal["windows"][t.key]["first_close"]) - s.MIN
        policy["lead_ns"] = ctx._at(anchor["anchor"]) - due - int(reason != "lead")
        policy["reserve_ns"] = deadline - ready - int(reason != "late")
    elif reason == "operation":
        policy["operation"] = "http"
    elif reason == "public":
        plan["channels"]["execution"] = s.dg("not public")
        plan["channels"]["reference"] = s.dg("not marks")
    proposal["study"] = plan
    t.proposal = s.sealed(proposal)
    if reason not in ("valid", "inside"):
        with pytest.raises(ValueError, match="JOURNAL_"):
            t.start()
        assert not (t.folder / "source/manifest.json").exists()
        return
    t.trusted = t.start()
    m = s.read_v1(t.folder / "source/manifest.json")
    [row] = m["study"]["journal"]["calendar"].values()
    assert row["series"] == m["series"]["sha256"]
    assert row["choice"] == s.dg(m["first"][t.key])
    assert row["opening_ns"] == ctx._at(anchor["anchor"])
    assert t.advance()["days"][0]["status"] == "WAIT_SIGNAL"


def attest(t, topic, content, at):
    name = trace.path_for(t.case, topic)
    for role, root in zip(("author", "witness"), t.bound["paths"], strict=True):
        msg = trace.message(t.case, topic, role, content, at)
        row = dict(at_ns=at, signature=t.keys[role].sign(msg).signature.hex())
        s.publish_v1(Path(root[0]) / name, row)
        content = s.dg([content, row])
    return Path(root[0]) / name


def endorse(t, k):
    src, counter = (Path(a[0]) for a in t.bound["paths"])
    path = f"{k}/{s.dg(t.window)}.json"
    record, proof = s.read_v1(src / path), s.read_v1(counter / path)
    item = dict(record=s.dg(record), witness=s.dg(proof))
    if k in public.ORIGINS:
        item["captures"] = public.check_public(
            t.bound["paths"], t.window, k, record, proof, lambda: None
        )
    ref = None if k in trace.DESIGN else t.lock["sha256"]
    return attest(
        t, ["channel", k, ref], s.dg(item), max(t.case["requested_ns"], ctx._at(proof["known"]))
    )


def forward(t):
    spec, tapes = lab.evidence.portfolio(t.window["native"])
    canon = lab.evidence.sync.canon
    for name, p in spec["plans"].items():
        p["data"] = trace.dataset(t.case, p)
        for k in p["identities"]:
            identity = ctx.portfolio.learning.canonical_record_payload_v1(
                canon._identity(
                    strategy_identity="strategy." + k,
                    dataset_digest=p["data"],
                    portfolio_digest=p["profile"],
                    risk_policy_digest=spec["profile"]["risk_policy"],
                    fee_model_digest=ctx.portfolio.digest(spec["profile"]["taker"]),
                    slippage_model_digest=spec["profile"]["slippage_model"],
                    funding_model_digest=spec["profile"]["funding_model"],
                )
            )
            p["identities"][k] = identity
            for tick in tapes[name]:
                tick["data"] = p["data"]
                tick["orders"][k]["experiment"] = identity["identity_digest"]
        spec["protocol"]["plans"][name] = ctx.portfolio.digest(p)
    return spec, tapes


@pytest.fixture
def bound_case(policy, possible, monkeypatch):
    t = possible
    res = t.step()
    t.clock.now = pd.Timestamp(res["wake"]).timestamp()
    assert t.step()["status"] == "WAIT_REVIEW"
    lab.trial._supply_context(t, monkeypatch)
    symbol = t.contract["native"]
    d = t.run_roles.context_source(None, "design", {"native": symbol})[0]["body"]
    root = t.root.parent / "journal-test"
    key = str(t.a.opening)
    plan = lab.policy_for(root, key, d["start"], d["end"])
    saved = t.clock.now
    t.clock.now = (int(key) - t.a.plan["lead_ns"] - 10 * ctx.NS) // ctx.NS
    known = trace.roles._clock()
    t.keys = settings(plan, key, symbol, ctx._iso(known))
    choice = dict(
        native=symbol, instrument=t.a.plan["days"][0]["instrument"], topology=s.dg("lane3")
    )
    first = {key: dict(choice=choice, known_ns=known)}
    t.bound = study_reader.bind(root, plan, policy["windows"], t.a.plan, first)
    t.clock.now = saved
    t.scope = root
    t.window = dict(native=symbol, **plan["windows"][key])
    t.restart = lambda: replace(
        t.run_roles, context_source=supply._context(root, lambda: False, t.bound)
    )
    t.run_roles = t.restart()
    assert t.step()["status"] == "WAIT_REVIEW"
    [path] = root.glob("source/context/*/journal/case.json")
    t.case = s.read_v1(path)
    t.journal = path.parent
    t.spec, t.tapes = forward(t)
    t.iso = lambda n: ctx._iso((lab.evidence.NOW + n) * ctx.NS)
    t.settime = lambda n: setattr(t.clock, "now", lab.evidence.NOW + n)
    labels = {k: {i: v[i] for i in ("event", "value", "known")} for k, v in d["labels"].items()}
    for k, data in (
        ("labels", labels),
        ("forecast", lab.prediction(t.iso(40))),
        ("protocol", t.spec),
    ):
        lab.publish(t.bound, t.window, k, t.iso(41), data)
        endorse(t, k)
    return t


def freeze(t):
    assert t.step()["status"] == "WAIT_REVIEW"
    t.lock = s.read_v1(t.private / "context.json")
    assert t.lock["body"]["issued"] < ctx._at(t.window["start"]) - s.MIN
    assert (
        t.run_roles.context_source.study_deadlines[t.a.opening] == (lab.evidence.NOW + 195) * ctx.NS
    )


def acknowledge(t, name):
    p = t.spec["plans"][name]
    at = p["phase_known"] * ctx.NS
    t.settime(p["phase_known"] - lab.evidence.NOW)
    path = attest(t, ["phase", p["session"], t.lock["sha256"]], s.dg(p), at)
    assert t.step()["status"] == "WAIT_REVIEW"
    return path


def test_phase_restart_loss(direct):
    t = direct
    freeze(t)
    path = acknowledge(t, "rise")
    t.run_roles = t.restart()
    t.settime(245)
    assert t.step()["status"] == "WAIT_REVIEW"
    path.unlink()
    with pytest.raises(ValueError, match="JOURNAL_LOST"):
        t.step()


def test_no_backdating(direct):
    t = direct
    freeze(t)
    p = t.spec["plans"]["rise"]
    t.settime(201)
    attest(t, ["phase", p["session"], t.lock["sha256"]], s.dg(p), p["phase_known"] * ctx.NS)
    with pytest.raises(ValueError, match="JOURNAL_OBSERVED"):
        t.step()


def test_missed_phase(direct):
    t = direct
    freeze(t)
    t.settime(200)
    with pytest.raises(ValueError, match="JOURNAL_PHASE_MISSED"):
        t.step()


def test_false_origins(direct):
    t = direct
    path = Path(t.bound["paths"][1][0]) / trace.path_for(t.case, ["channel", "labels", None])
    row = s.read_v1(path)
    path.unlink()
    s.publish_v1(path, dict(row, signature="00" * 64))
    with pytest.raises(ValueError, match="JOURNAL_SIGNATURE"):
        t.step()
    assert not (t.private / "context.json").exists()


def market(t, monkeypatch):
    first, _ = public._grid(t.window)
    symbol = t.window["native"]

    def page(endpoint, params, limiter):
        if endpoint.endswith("/instruments"):
            data = [
                dict(
                    instId=symbol,
                    instType="SWAP",
                    ctType="linear",
                    ctValCcy=symbol.split("-")[0],
                    ctVal="0.1",
                    ctMult="1",
                    settleCcy="USDT",
                    listTime="1",
                    uly=symbol.removesuffix("-SWAP"),
                )
            ]
        elif "funding" in endpoint:
            data = [
                dict(
                    instId=symbol,
                    instType="SWAP",
                    fundingRate="0.00001",
                    fundingTime=str(first + delta),
                )
                for delta in (28800000, 0)
            ]
        else:
            n = (int(params["after"]) - first) // 60000
            data = []
            for i in reversed(range(max(0, n - int(params["limit"])), n)):
                r = t.bars.iloc[i]
                row = [str(first + 60000 * i), str(r.open), str(r.high), str(r.low), str(r.close)]
                if endpoint.endswith("/history-candles"):
                    row += ["1000", "100", str(100 * r.close)]
                data.append([*row, "1"])
        return json.dumps(dict(code="0", data=data)).encode(), data

    with monkeypatch.context() as mp:
        mp.setattr(public.public, "read_page", page)
        for second in (False, True):
            t.settime(57730 + int(second))
            public.deliver(
                t.scope,
                t.bound,
                t.lock["body"]["parent"]["previous_end"],
                trusted=s.dg(t.bound),
                veto=lambda: False,
                second=second,
            )
    for k in public.ORIGINS:
        endorse(t, k)
    return s.read_v1(Path(t.bound["paths"][0][0]) / public._paths(t.window)[1]["execution"])[
        "value"
    ]


def report(lock, minute, row, known, status):
    key = s.dg([trace.OPERATION, lock["sha256"], minute, row])
    return dict(input=key, status=status, known=known, receipt=s.dg([key, known, status]))


def test_forward_review(bound_case, monkeypatch):
    t = bound_case
    freeze(t)
    [day] = supply.watch._catalog(
        t.a.plan, dict(windows=s.read_v1(t.witness.root / "research-policy.json")["windows"])
    )
    runner = supply.watch.windows.RoleWindows(
        t.handler, t.run_roles.approval, t.run_roles.policy_pin, t.run_roles.context_source
    )
    waiting = supply.watch._one(runner, t.packet(), t.pin, day)
    assert waiting["status"] == "WAIT_REVIEW"
    assert waiting["wake_ns"] == (lab.evidence.NOW + 195) * ctx.NS
    acknowledge(t, "rise")
    t.run_roles = t.restart()
    acknowledge(t, "drop")
    data = market(t, monkeypatch)
    grid = {}
    for i, row in enumerate(data["rows"]):
        minute = ctx._iso(ctx._at(t.window["start"]) + i * s.MIN)
        grid[minute] = report(
            t.lock, minute, row, t.iso(57732), "PROCESSING_ERROR" if i == 27 else "COMPLETE"
        )
    lab.publish(t.bound, t.window, "failures", t.iso(57733), grid)
    endorse(t, "failures")
    for k, member in (("books", None), ("first", "a"), ("second", "b")):
        lab.publish(t.bound, t.window, k, t.iso(335), lab.branches(t.tapes, member))
        endorse(t, k)
    accounts = lab.evidence.sync.attest(t.spec, t.tapes)
    lab.publish(t.bound, t.window, "statements", t.iso(350), accounts)
    endorse(t, "statements")
    t.settime(58000)
    assert t.step()["status"] == "REVIEWED_CANDIDATE"
    outcome = s.read_v1(t.private / "study.json")["body"]
    assert outcome["regime"]["metrics"]["failure_rate"] == 1 / 960
    assert outcome["portfolio"]["status"] == "DIAGNOSTIC_ONLY"
    assert outcome["source_authenticated"] is False
    journal = s.read_v1(t.journal.parent / "observation/origins.json")["journal"]
    assert len(journal["entries"]) == 12 and journal["case"] == t.case
    for name, p in t.spec["plans"].items():
        r = journal["datasets"][name]
        assert r["actual"] == s.dg(t.tapes[name]) != r["acquisition"] == p["data"]
    t.run_roles = t.restart()
    assert t.step()["status"] == "REVIEWED_CANDIDATE"
    path = Path(t.bound["paths"][1][0]) / trace.path_for(
        t.case, ["channel", "failures", t.lock["sha256"]]
    )
    path.unlink()
    with pytest.raises(ValueError, match="JOURNAL_LOST"):
        t.step()


@pytest.fixture
def direct(provision, monkeypatch):
    t = provision
    native = t.chosen["native"]
    proposal = deepcopy(t.proposal["body"])
    plan = _grid(t, proposal)
    t.keys = settings(plan, t.key, native, ctx._iso(trace.roles._clock() - 1))
    t.proposal = s.sealed(dict(proposal, study=plan))
    t.start()
    t.bound = s.read_v1(t.folder / "source/manifest.json")["study"]
    [(previous, t.window)] = t.bound["days"].items()
    origin = ctx._at(t.window["start"]) // ctx.NS - 120
    monkeypatch.setattr(lab.evidence, "NOW", origin)
    t.iso = lambda n: ctx._iso((origin + n) * ctx.NS)
    t.settime = lambda n: setattr(t.clock, "now", origin + n)
    key = s.dg("question")
    parent = dict(
        case=s.dg("shared"),
        previous_end=previous,
        native=native,
        primary=s.dg("trial"),
        result=s.dg("original"),
        roles=[dict(session=s.dg(i)) for i in ctx.SLOTS],
    )
    t.journal = t.folder / f"source/context/{key}/journal"
    t.private = t.folder / "local-test"
    t.restart = lambda: SimpleNamespace(
        context_source=supply._context(t.folder, lambda: False, t.bound)
    )
    t.run_roles = t.restart()

    def step():
        receive = t.run_roles.context_source
        if not (t.private / "context.json").exists():
            issued = receive(key, "design", parent)
            if issued is None:
                return dict(status="WAIT_REVIEW")
            lock = ctx._freeze(parent, *issued, trace.roles._clock())
            s.publish_v1(t.private / "context.json", lock)
        assert receive(key, "observation", s.read_v1(t.private / "context.json")) is None
        return dict(status="WAIT_REVIEW")

    t.step = step
    with s.offline_copy(*(Path(x[0]) for x in t.bound["paths"])):
        t.settime(20)
        t.step()
        assert not t.journal.exists()
        t.settime(50)
        t.step()
        t.case = s.read_v1(t.journal / "case.json")
        t.spec, t.tapes = forward(t)
        labels = {
            k: dict(value=v, event=t.iso(30), known=t.iso(40))
            for k, v in zip(
                ctx.regimes.REQUIRED_REGIME_FAMILIES,
                (
                    "trend",
                    "low",
                    "bull",
                    "liquid",
                    "narrow",
                    "positive",
                    "normal",
                    "risk-on",
                    "stable",
                    "regular",
                ),
                strict=True,
            )
        }
        for k, data in (
            ("labels", labels),
            ("forecast", lab.prediction(t.iso(40))),
            ("protocol", t.spec),
        ):
            lab.publish(t.bound, t.window, k, t.iso(41), data)
            endorse(t, k)
        yield t


@pytest.mark.parametrize(
    "reason",
    ["case", "prior", "dataset", "lock", "late", "time", "input", "seal", "contract", "receipt"],
)
def test_origin_barriers(direct, reason):
    def rewrite(path, value):
        path.unlink()
        s.publish_v1(path, value)

    t = direct
    p = t.spec["plans"]["rise"]
    if reason in ("prior", "dataset"):
        if reason == "prior":
            t.spec["protocol"]["single_receipts"]["a"]["known"] = t.spec["protocol"]["issued"]
        else:
            p["data"] = s.dg([100, 104, 108])
        with pytest.raises(ValueError, match="JOURNAL_PROTOCOL|JOURNAL_DATASET"):
            trace.plans(t.case, t.spec)
        return
    if reason == "late":
        t.settime(60)
    elif reason == "case":
        other = dict(t.case, case=s.dg("other"))
        assert trace.dataset(other, p) != p["data"]
        rewrite(t.journal / "case.json", other)
    elif reason == "contract":
        t.bound["days"][next(iter(t.bound["days"]))]["native"] = "OTHER-USDT-SWAP"
    elif reason == "input":
        name = Path(t.bound["paths"][0][0]) / "labels" / (s.dg(t.window) + ".json")
        row = s.read_v1(name)
        row["value"]["VOLATILITY"]["value"] = "high"
        rewrite(name, row)
        rewrite(
            Path(t.bound["paths"][1][0]) / "labels" / name.name,
            dict(record=s.dg(row), known=t.iso(41)),
        )
    else:
        freeze(t)
        if reason == "receipt":
            (t.journal / "case.json").unlink()
        elif reason == "seal":
            path = t.journal / (s.dg(["channel", "labels", None]) + ".json")
            rewrite(path, dict(s.read_v1(path), observed_ns=1))
        else:
            t.settime(196)
            topic = ["phase", p["session"], t.lock["sha256"]]
            attest(
                t,
                topic,
                s.dg(p) if reason == "time" else s.dg("foreign"),
                (p["phase_known"] + int(reason == "time")) * ctx.NS,
            )
    with pytest.raises(ValueError, match="JOURNAL_|STUDY_CONTRACT"):
        t.step()


@pytest.mark.parametrize(
    "reason", ["missing", "unknown", "early", "late", "input", "receipt", "status", "valid"]
)
def test_processing(reason):
    times = ["2028-01-01T00:01:00Z", "2028-01-01T00:02:00Z"]
    lock = dict(sha256=s.dg("locked"))
    data = dict(rows=[dict(decision_time=k) for k in times])
    at, known, published = "2028-01-01T00:03:00Z", "2028-01-01T00:04:00Z", "2028-01-01T00:05:00Z"
    raw = {
        k: report(lock, k, data["rows"][i], known, ["COMPLETE", "INVALID_OUTPUT"][i])
        for i, k in enumerate(times)
    }
    entry = raw[times[0]]
    if reason == "valid":
        assert trace.failure_grid(raw, times, data, lock, at, published) == dict(
            zip(times, [False, True])
        )
        return
    if reason == "missing":
        del raw[times[0]]
    elif reason == "unknown":
        raw[times[0]] = False
    elif reason == "early":
        at = published
    elif reason == "late":
        published = at
    elif reason == "status":
        raw[times[0]] = report(lock, times[0], data["rows"][0], known, "HTTP_OK")
    else:
        entry[reason] = s.dg("other")
    with pytest.raises(ValueError, match="JOURNAL_"):
        trace.failure_grid(raw, times, data, lock, at, published)


def test_partial_design_loss(direct):
    t = direct
    register = Path(t.bound["paths"][1][0])
    name = s.dg(t.window) + ".json"
    (register / "forecast" / name).unlink()
    assert t.step()["status"] == "WAIT_REVIEW"
    assert t.run_roles.context_source.study_deadlines[t.a.opening] == trace.roles._clock() + ctx.NS
    (register / "labels" / name).unlink()
    with pytest.raises(ValueError, match="JOURNAL_LOST"):
        t.step()


def test_veto_and_same_scope(direct):
    t = direct
    called = []

    def veto():
        called.append(True)
        return True

    t.run_roles.context_source = supply._context(t.folder, veto, t.bound)
    with pytest.raises(ValueError, match="VETO"):
        t.step()
    assert called and not (t.private / "context.json").exists()
    t.run_roles = t.restart()
    freeze(t)
    assert t.case["day"]["choice"] == s.dg(
        s.read_v1(t.folder / "source/manifest.json")["first"][t.key]
    )
