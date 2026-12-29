"""Two isolated synthetic paper episodes and an independent quote. No network."""

from copy import deepcopy
from dataclasses import replace
from tests.experiments.test_f2_meta_cost_model_follow_up_v1 import (
    f2_bound_archive as f2_bound_archive,
    f2_clean_git_provenance as f2_clean_git_provenance,
    f2_result as f2_result,
    _meta_investigation,
)
from datetime import datetime, timezone
import json

import pytest

from src.learning import stunde_null_slot3_gaps_v1 as x
from src.experiments import canonical_experiment_memory_v1 as memories
from src.experiments.double_play_comparison_lock_v1 import sealed
from tests.experiments import test_canonical_advanced_search_v1 as adv
from tests.experiments import test_canonical_experiment_memory_v1 as memory
from tests.learning import test_stunde_null_accounting_v1 as ledger
from tests.learning.test_stunde_null_slot3_public_v1 import (
    NOW,
    approved as approved,
    case as case,
    env as env,
    five as five,
    n1_path_reservation as n1_path_reservation,
    plan,
    public,
    ready,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def iso(offset):
    return datetime.fromtimestamp(NOW + offset, timezone.utc).isoformat().replace("+00:00", "Z")


def metric(k, n, t=0):
    unit, meaning = x.MEASURES[k]
    return dict(unit=unit or "USDT", meaning=meaning, expected=n, threshold=t)


def binding(slot):
    metrics = dict(
        fee=metric("fee", 9, 1),
        slippage=metric("slippage", 80, 5),
        funding=metric("funding", 0.05, 0.03),
        fill=metric("fill", 1, 0.05),
        latency=metric("latency", 4, 1),
        pnl=metric("pnl", 0.9, 0.021),
    )
    return dict(
        experiment=adv._digest("episode-" + str(slot)),
        reference_basis="PRE_DECISION_MARK",
        currency="USDT",
        settlement="USDT",
        entry_side="ASK",
        fee_rate=".001",
        fee_model="linear",
        funding_model="fixed",
        requested="1",
        holding_ns=10**10,
        pricing=["BOOK_EXACT_VWAP", "BOOK_NET_DELTA_VWAP"],
        base_per_contract="1",
        episode="old",
        decision="enter",
        metrics=metrics,
    )


def episode(c, slot):
    _, data, cap, turns = ledger.inputs(slot)
    p = data["packet"]
    p.update(
        identity=ledger.a._identity(c.run, slot),
        revision=c.run.sha,
        initial_selection=c.scope["selection"],
        instrument=c.scope["instrument"],
        native=c.scope["native"],
        dispatched_at=NOW + 4,
        returned_at=NOW + 22,
    )
    source = p["source"]
    source.update(started_at=NOW + 5, selection=p["initial_selection"])
    (ep,) = source["episodes"]
    ex = ep["execution"]
    cap.update(
        quote="USDT",
        session=c.run.session(slot),
        native=p["native"],
        instrument=p["instrument"],
        revision=c.run.sha,
    )
    turns.update(quote="USDT", session=cap["session"], native=p["native"])
    ep.update(observed_at=iso(21), currency="USDT", source_digest=adv._digest(str(slot)))
    ex.update(currency="USDT", settlement_currency="USDT")
    for leg, event, t in zip(ep["fills"], cap["events"], (10, 20), strict=True):
        leg.update(decision_observed_at_utc=iso(t - 1), fill_event_at_utc=iso(t))
        event["event"].update(
            session=cap["session"],
            native=p["native"],
            instrument=p["instrument"],
            selection=p["initial_selection"],
            currency="USDT",
            effective_at=str(NOW + t),
        )
    ep["costs"] = ledger.b.paper_costs(ep)
    turns["turns"][0]["measurement"] = ep["source_digest"]
    data["refs"][0].update(
        experiment=adv._digest("episode-" + str(slot)),
        source=ep["source_digest"],
        costs=ep["costs"],
    )
    source["account_returns"] = ledger.b.paper_returns(slot, [ep], NOW + 5)
    data["a_projection"] = ledger.b.digest(p)
    capital, comparison, _ = ledger.packets(cap, turns)
    opening = dict(decision="enter", fill="first", terminal=True, requested="1", cumulative="1")
    clock = dict(
        decision="enter",
        fill="first",
        stages=["DECISION", "BOOKING_READBACK"],
        start=x.reaction.point(str(slot) * 32, 10**9),
        end=x.reaction.point(str(slot) * 32, 10**9 + slot * 10**6),
    )
    refs = dict(
        entry=dict(price="9.9", basis="PRE_DECISION_MARK", known=iso(8), decision="enter"),
        close=dict(price="11.1", basis="PRE_DECISION_MARK", known=iso(18), decision="turn"),
    )
    for record in (opening, clock, *refs.values()):
        record["parent"] = dict(
            episode=ep["episode"], session=c.run.session(slot), source=ep["source_digest"]
        )
    return dict(
        references=refs,
        packet=sealed(data),
        capital=capital,
        turns=comparison,
        opening=opening,
        clock=clock,
        available=iso(22),
    )


@pytest.fixture
def sample(five, tmp_path):
    c = five
    ident = adv._identity(git_sha=c.run.sha, strategy_params={"fast": 10, "slow": 100})
    mem = memories.canonical_record_payload(
        memories.build_canonical_experiment_memory_record_v1(
            memory._request(ident, created_at=iso(-1))
        )
    )
    half = dict(
        expected=1,
        threshold=5,
        unit="bps",
        meaning="PUBLIC_HALF_SPREAD",
        registered=iso(5),
        memory_digest=mem["integrity"]["content_sha256"],
    )
    choice = plan(c)
    c.policy = sealed(
        dict(
            schema=x.VERSION,
            mode="LEARNING",
            scope=c.scope,
            registered_ns=c.clock.time_ns(),
            dataset=ident["dataset_digest"],
            models={k: ident[v] for k, v in x.sl.GAP_DIMENSION_IDENTITY_BINDINGS.items()},
            full=metric("spread", 1, 5),
            half=half,
            currency="USDT",
            paper={"2": binding(2), "5": binding(5)},
            authority="NONE",
        )
    )
    c.frozen = public.study_plan(
        c.base,
        c.run,
        choice,
        nomination_pin=choice["sha256"],
        mode="LEARNING",
        comparison_pin=c.policy["sha256"],
    )
    c.receipt = ready(c)
    native = c.scope["native"]
    schedule = dict(native=native, kind="SWAP", tolerance_bps=5)
    fields = dict(
        scheduled_contract=schedule,
        source=x.quote.ticker_url(native, "SWAP"),
        metric=x.quote.METRIC,
        registered=iso(5),
        model_half_spread_bps=1,
        tolerance_bps=5,
        experiment_id=mem["experiment_id"],
        identity_digest=mem["experiment_identity"]["identity_digest"],
        memory_digest=half["memory_digest"],
    )
    row = dict(
        instId=native, instType="SWAP", ts=str((NOW + 6) * 1000), bidPx="9.99", askPx="10.01"
    )
    proof = dict(plan=fields, response_utf8=json.dumps(dict(code="0", data=[row])), received=iso(7))
    c.evidence = sealed(
        dict(
            study=c.frozen["sha256"],
            memory=mem,
            quote=proof,
            paper={str(i): episode(c, i) for i in (2, 5)},
        )
    )
    c.clock.now = NOW + 23
    c.store = tmp_path / "comparisons"
    return c


def evaluate(c, evidence=None, policy=None):
    e = evidence or c.evidence
    p = policy or c.policy
    return x.evaluate(
        c.base,
        c.run,
        c.frozen,
        p,
        e,
        study_pin=c.frozen["sha256"],
        policy_pin=p["sha256"],
        receipt_pin=c.receipt,
        evidence_pin=e["sha256"],
        cutoff_ns=c.clock.time_ns(),
    )


def keep(c, report):
    body = report["body"]
    store = x.CanonicalRealityGapStoreV1(c.store)
    for r in [*body["paper"].values(), body["quote"]]:
        store.append(r)
    return dict(report_pin=report["sha256"], store=c.store)


def request(c, r):
    return adv._request(
        identity_template=adv._identity_request(git_sha=c.run.sha),
        created_at=iso(25),
        reality_gap_records=(r,),
    )


def test_pair(sample):
    c = sample
    report = evaluate(c)
    kw = keep(c, report)
    b = report["body"]
    views = [
        x.read_role(report, run=c.run, mode="LEARNING", slot=i, **kw)["body"]
        for i in (3, 1, 4, 2, 5)
    ]
    assert len({v["case"] for v in views}) == 1
    assert [len(v["results"]) for v in views] == [0, 0, 0, 6, 6]
    selection = x.search_quote(report, request(c, b["quote"]), **kw)["body"]
    assert selection["proposals"] == 3

    assert selection["status"] == adv.STATUS_DEPRIORITIZED_KNOWN_FAILURE
    assert b["quote"]["dimension_results"][0]["observed"] == 10
    assert b["full"]["unit"] == "bps"
    assert b["full"]["observed"] != views[0]["half"]["observed"]
    assert report == evaluate(c)
    assert keep(c, report) == kw
    assert len(x.CanonicalRealityGapStoreV1(c.store).list_records()) == 3
    for v in views:
        assert all(v[k] == z for k, z in x.LIMITS.items())
        if v["episode"]:
            rows = {r["name"]: r for r in v["results"]}
            assert rows["pnl"]["observed"] == 0.879
            assert rows["pnl"]["status"] == rows["fee"]["status"] == "WITHIN_THRESHOLD"
            assert rows["fee"]["observed"] == 10
            assert rows["slippage"]["observed"] == pytest.approx(2000 / 21)
            assert rows["fill"]["observed"] == 1
            assert rows["funding"]["observed"] == 0.1
            assert rows["latency"]["observed"] == v["consumer"]["slot"]
            assert {r["dimension"] for r in v["cost_checks"]} == {"fee", "funding", "slippage"}
        else:
            assert not v["cost_checks"]
    assert views[3]["episode"] != views[4]["episode"]
    with pytest.raises(ValueError):
        x.read_role(report, run=c.run, mode="LIVE", slot=3, **kw)
    with pytest.raises(ValueError):
        x.read_role(report, run=c.run, mode="LEARNING", slot=2, store=c.store, report_pin="f" * 64)
    with pytest.raises(ValueError, match="S4_COST_ROLE"):
        x.review_cost(
            sealed(views[1]),
            view_pin=sealed(views[1])["sha256"],
            dimension="fee",
            meta_record=None,
            meta_pin=None,
            proposal_id=None,
            grid=None,
            grid_pin=None,
        )


def test_wrong_owner_and_lookahead(sample):
    c = sample
    report = evaluate(c)
    kw = keep(c, report)
    b = report["body"]
    req = request(c, b["quote"])
    for change in (
        dict(created_at=iso(23)),
        dict(retest_reason="force"),
        dict(meta_learning_signals=({},)),
        dict(failure_records=({},)),
        dict(reality_gap_records=(b["quote"], b["paper"]["2"])),
    ):
        with pytest.raises(ValueError, match="S4_REQUEST"):
            x.search_quote(report, replace(req, **change), **kw)
    with pytest.raises(ValueError, match="TEST_MODE_EVIDENCE_EXCLUDED_FROM_LEARNING"):
        x.search_quote(report, request(c, b["paper"]["2"]), **kw)
    altered = deepcopy(c.evidence["body"])
    altered["quote"]["received"] = iso(8)
    other = evaluate(c, evidence=sealed(altered))
    with pytest.raises(ValueError, match="S4_FOREIGN_QUOTE"):
        x.search_quote(report, request(c, other["body"]["quote"]), **kw)
    with pytest.raises(ValueError):
        x.search_quote(report, req, report_pin=kw["report_pin"], store=c.store.parent / "empty")


@pytest.mark.parametrize(
    "attack",
    [
        "currency",
        "quantity",
        "side",
        "open",
        "missing",
        "clock",
        "stage",
        "reused",
        "target",
        "late",
        "time",
        "quote",
        "memory",
        "funding",
        "source",
        "settlement",
        "model",
        "reference",
        "copy",
        "foreign_clock",
        "foreign_reference",
        "foreign_order",
    ],
)
def test_changed_evidence(sample, attack):
    c = sample
    e = deepcopy(c.evidence["body"])
    p = e["paper"]["2"]
    if attack.startswith("foreign_"):
        key = {
            "foreign_clock": "clock",
            "foreign_reference": "references",
            "foreign_order": "opening",
        }[attack]
        p[key] = e["paper"]["5"][key]
    elif attack == "reused":
        e["paper"]["5"] = p
    elif attack == "clock":
        p["clock"]["end"]["process_clock"] = "b" * 32
    elif attack == "stage":
        p["clock"]["stages"].reverse()
    elif attack == "late":
        p["available"] = iso(23)
    elif attack == "reference":
        p["references"]["close"]["known"] = iso(20)
    elif attack == "open":
        p["opening"]["terminal"] = False
    elif attack == "quantity":
        p["opening"]["requested"] = "2"
    elif attack == "time":
        e["quote"]["received"] = iso(66)
    elif attack == "quote":
        e["quote"]["plan"]["scheduled_contract"]["native"] = "BTC-USDT-SWAP"
    elif attack == "memory":
        e["memory"]["metrics"]["sharpe"] = 4
    elif attack == "copy":
        p["references"]["entry"]["price"] = "9"
    else:
        body = p["packet"]["body"]
        ep = body["packet"]["source"]["episodes"][0]
        if attack == "side":
            ep["execution"]["entry"]["book_side"] = "BID"
        elif attack == "currency":
            ep["currency"] = "USD"
        elif attack == "model":
            ep["execution"]["fee_model"] = "changed"
        elif attack == "missing":
            ep["fills"][0]["slippage"] = None
        elif attack == "settlement":
            ep["execution"]["settlement_currency"] = "USD"
        elif attack == "funding":
            ep["funding_signed"] = "0"
        elif attack == "target":
            ep["execution"]["account_after"]["realized"] = "2"
        else:
            body["packet"]["initial_selection"] = "other"
        body["a_projection"] = ledger.b.digest(body["packet"])
        p["packet"] = sealed(body)
    with pytest.raises(ValueError):
        evaluate(c, evidence=sealed(e))


@pytest.mark.parametrize("name", x.sl.GAP_DIMENSIONS)
@pytest.mark.parametrize("observed", [0.625, 0.75, 0.25])
def test_threshold_and_provenance(name, observed):
    item = x._metric(name, metric(name, 0.5, 0.125), observed, "USDT")
    identity = adv._identity()
    eid = x.sl.derive_experiment_id_v1(identity["identity_digest"])
    refs = [dict(kind=x.sl.EVIDENCE_KIND_EXPERIMENT_RECORD, ref=eid, digest="b" * 64)]
    with x.gate.offline_test_intake_v1("TESTNET"):
        rec = x._record(identity, "TESTNET", [item], "a" * 64, refs, adv._EVIDENCE_AT)
        with pytest.raises(ValueError, match="S4_PUBLIC_ONLY"):
            x._gate(rec)
    (row,) = rec["dimension_results"]
    assert row["delta"] == observed - 0.5
    assert (row["status"] == "WITHIN_THRESHOLD") == (observed == 0.625)
    with pytest.raises(ValueError, match="TEST_MODE_EVIDENCE_EXCLUDED_FROM_LEARNING"):
        x._gate(rec)


@pytest.mark.parametrize(
    "name,unit",
    [
        ("fill", "contracts"),
        ("latency", "bps"),
        ("spread", "ms"),
        ("fee", "USDT"),
        ("funding", "ratio"),
        ("slippage", "ratio"),
        ("pnl", "USD"),
    ],
)
def test_unit_and_definition(name, unit):
    policy = metric(name, 0.5, 0.125)
    for wrong in [dict(unit=unit), dict(meaning="PUBLIC_HALF_SPREAD"), dict(threshold=-1)]:
        with pytest.raises(ValueError, match="S4_SEMANTICS"):
            x._metric(name, dict(policy, **wrong), 0.5, "USDT")


@pytest.mark.parametrize(
    "name",
    [
        "reject_rate",
        "turnover",
        "drawdown",
        "sharpe",
        "market_impact",
        "reconciliation",
        "mark_age",
        "partial_fill",
        "order_lifecycle",
        "exchange_error",
        "fill_price",
    ],
)
def test_exclusions(name):
    with pytest.raises(ValueError, match="S4_DIMENSION"):
        x._metric(name, metric("fee", 1), 1, "USDT")


def test_separate_model_investigation(f2_result):
    # Independent controlled F2 fixture. Never attribute its ETH outcome to another study.
    result, path = f2_result
    meta, proposal = _meta_investigation(result)
    baseline = next(k for k in result["candidates"] if k["is_baseline"])
    model = baseline["experiment_identity"]["fee_model_digest"]
    arc = result["research_dataset_evidence"]
    d = arc["dataset_admissibility"]
    body = dict(
        schema=x.VERSION,
        **x.LIMITS,
        consumer=dict(slot=2, surface="PAPER_EXCHANGE"),
        episode="e" * 64,
        results=[dict(name="fee", identity_digest=model, unit="bps", expected=8, observed=10)],
        cost_checks=[dict(dimension="fee", model=model, unit="bps")],
        instrument=d["instrument_id"],
        native=arc["native_instrument_id"],
        dataset=d["dataset_digest"],
    )

    def check(v):
        return x.review_cost(
            v,
            view_pin=v["sha256"],
            dimension="fee",
            meta_record=meta,
            meta_pin=meta["meta_learning_identity"],
            proposal_id=proposal,
            grid=path,
            grid_pin=result["execution_digest"],
        )

    out = check(sealed(body))
    assert out["body"]["disposition"] == "REQUIRE_OOS_TRADE_EVIDENCE"
    for wrong in (
        dict(native="OTHER"),
        dict(dataset="c" * 64),
        dict(cost_checks=[]),
        dict(cost_checks=[dict(dimension="fee", model="0" * 64)]),
    ):
        with pytest.raises(ValueError, match="S4_COST"):
            check(sealed(dict(body, **wrong)))


def test_unchanged_policy_and_exact_quote_window(sample):
    c = sample
    policy = deepcopy(c.policy["body"])
    policy["full"]["expected"] = 12
    with pytest.raises(ValueError, match="S4_STUDY"):
        evaluate(c, policy=sealed(policy))
    p = deepcopy(c.evidence["body"]["quote"])
    p["received"] = iso(65)
    assert x.quote.observed_bps(p) == 10
    p["received"] = iso(65)[:-1] + ".000000001Z"
    with pytest.raises(ValueError, match="REGISTERED_MINUTE"):
        x.quote.observed_bps(p)


def test_comparison_without_a_trigger(sample):
    c = sample
    e = deepcopy(c.evidence["body"])
    raw = json.loads(e["quote"]["response_utf8"])
    raw["data"][0].update(bidPx="9.999", askPx="10.001")
    e["quote"]["response_utf8"] = json.dumps(raw)
    report = evaluate(c, evidence=sealed(e))
    kw = keep(c, report)
    q = report["body"]["quote"]
    out = x.search_quote(report, request(c, q), **kw)["body"]
    assert out["proposals"] == 4 and out["status"] == adv.STATUS_PROPOSED
    assert q["dimension_results"][0]["observed"] == 1


def test_wrong_source_cannot_reach_direct_search(sample, monkeypatch):
    c = sample
    r = evaluate(c)
    kw = keep(c, r)

    def trap(*a, **k):
        pytest.fail("unapproved input reached search")

    monkeypatch.setattr(x.search, "build_canonical_advanced_search_v1", trap)
    for surface in ("TESTNET", "PAPER_EXCHANGE", "SHADOW", "LIVE"):
        gap = dict(r["body"]["paper"]["2"], observed_surface=surface)
        with pytest.raises(
            ValueError, match="S4_PUBLIC_ONLY|TEST_MODE_EVIDENCE_EXCLUDED_FROM_LEARNING"
        ):
            x.search_quote(r, request(c, gap), **kw)


def test_binding():
    values = dict(
        schema=x.VERSION,
        register=x.start.REGISTER,
        authority="NONE",
        metrics="1" * 64,
        origins="2" * 64,
        roles="3" * 64,
        tests="4" * 64,
        n1="5" * 64,
    )
    for changes in (dict(authority="LIVE"), dict(roles=values["origins"]), dict(n1=None)):
        packet = sealed(dict(values, **changes))
        with pytest.raises(ValueError, match="REPORT"):
            x.project(b"", packet, report_pin=packet["sha256"])


def test_same_original_in_two_different_sessions(sample):
    c = sample
    e = deepcopy(c.evidence["body"])
    p = e["paper"]["5"]
    src = e["paper"]["2"]["packet"]["body"]["refs"][0]["source"]
    body = p["packet"]["body"]
    body["refs"][0]["source"] = src
    body["packet"]["source"]["episodes"][0]["source_digest"] = src
    body["a_projection"] = ledger.b.digest(body["packet"])
    p["packet"] = sealed(body)
    turns = p["turns"]["body"]
    turns["turns"][0]["measurement"] = src
    p["turns"] = sealed(turns)
    for v in (p["opening"], p["clock"], *p["references"].values()):
        v["parent"]["source"] = src
    with pytest.raises(ValueError, match="S4_SHARED_EPISODE"):
        evaluate(c, evidence=sealed(e))


@pytest.mark.parametrize(
    "name,bad",
    [
        ("latency", -1),
        ("spread", -1),
        ("fill", 1.01),
        ("fill", -0.1),
        ("pnl", float("inf")),
        ("fee", True),
    ],
)
def test_bad_value(name, bad):
    with pytest.raises(ValueError, match="S4_SEMANTICS"):
        x._metric(name, metric(name, 1), bad, "USDT")
