"""Artificial documents and ephemeral signatures, never an operator or real release."""

from copy import deepcopy
from dataclasses import replace
import json

import pytest

from scripts.ops import offline_schedule_qualification_v1 as q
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
    subject,
    later,
)
from tests.learning import test_stunde_null_schedule_preparation_v1 as prefix

s, ctx, NS = q.s, q.ctx, q.ctx.NS
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def historical(native, policy, opening, mp, side):
    now = opening - 29 * NS

    def advance(n):
        nonlocal now
        now += n * NS

    with mp.context() as patch:
        patch.setattr(q.prep, "clock", lambda: now)
        prefix.pages(native, opening, patch, advance, side)
        case = dict(day=dict(opening_ns=opening, window=dict(native=native)), requested_ns=now)
        raw = q.prep._capture(case, policy, lambda: None)
    inputs, frames, close, period = q.prep._inputs(case, policy, raw, now)
    detail = q.prep.regimes.classify(
        policy, inputs["marks"], close, [x["book"] for x in frames], inputs["funding"], period
    )
    return dict(case=case, raw=raw, known_ns=now, result=s.dg(detail))


def prepare(t, proposal, mp):
    spec = proposal["study"]
    day = str(proposal["series"]["first_open_ns"])
    terms = proposal["series"]["days"][0]
    engine = json.loads(s.CONFIG.read_bytes())["engine"]
    baseline = dict(example="synthetic calendar")
    proposal["series"]["baseline"] = s.dg(baseline)
    criteria = q.comparison_criteria(0.25)
    terms["criteria"] = {k: s.dg(v) for k, v in criteria.items()}
    policy = spec["preparation"]
    options = spec["qualification"]["days"][day]
    now = subject.now()
    end = now // s.MIN * s.MIN - s.MIN
    frozen = end - 120 * s.MIN
    report = dict(
        limits=policy["limits"], minimum=1, method="synthetic", frozen_ns=frozen, samples={}
    )
    body = dict(
        schema=q.VERSION,
        authority="NONE",
        release="fixture",
        known_ns=now,
        universe=sorted(options),
        roles=dict(supervisor="fixture", author="a", witness="w", reader="r", custodian="c"),
        calibration=report,
        options={},
        comparison=dict(
            baseline=baseline,
            strategy=engine["economic_evaluation_v1"]["strategy_params"],
            costs=engine["backtest"],
            risk=engine["risk"],
            split=[720, 360, 360],
            criteria=criteria,
            stress=terms["stress"],
        ),
    )
    for native, rule in options.items():
        anchor = spec["journal"]["funding"][day][native]
        report["samples"][native] = dict(
            train=[historical(native, policy, frozen, mp, 1)],
            control=[historical(native, policy, end, mp, -1)],
        )
        cal = rule["calendar"]
        opening = ctx._at(anchor["anchor"]) // NS
        cal["events"] = sorted(
            set(
                [
                    opening - 28800,
                    opening - 18000,
                    *cal["events"],
                    opening + 28800,
                    *(
                        ctx._at(proposal["windows"][day][k]) // NS - 60
                        for k in ("first_close", "second_close")
                    ),
                ]
            )
        )
        announced = dict(issuer="fixture", reference="no real evidence", native=native)
        calendar = dict(**announced, event=cal["known"], known=cal["known"], events=cal["events"])
        funding = dict(
            **announced,
            event=anchor["event"],
            known=anchor["known"],
            anchor=anchor["anchor"],
            previous=opening - 18000,
            following=q.single.due(rule, opening),
            method="current_period",
        )
        anchor["source"], cal["source"] = s.dg(funding), s.dg(calendar)
        p = rule["profile"]
        models = dict(
            pool=dict(native=native, currency=p["currency"], allocation=p["allocation"]),
            slippage_model=dict(native=native, basis="observed_book_levels"),
            funding_model=dict(native=native, unit="fraction_per_event"),
        )
        p.update({k: s.dg(v) for k, v in models.items()})
        economic = dict(
            native=native,
            members=rule["members"],
            minimum=rule["minimum"],
            thresholds=rule["thresholds"],
            profile=p,
            stress_bps=rule["stress_bps"],
            stress_size=rule["stress_size"],
            risk=spec["observation"]["risk"],
            comparison=["all", *p["priority"]],
            funding_unit="fraction_per_event",
            fee_unit="fraction_of_notional",
            slippage="observed_book_levels",
        )
        rationale = dict(
            terms=s.dg(economic),
            hypothesis="test",
            risk="test",
            costs="test",
            comparison="test",
            coverage="test",
            thresholds="test",
        )
        rule["hypothesis"] = s.dg(rationale)
        body["options"][native] = dict(
            calendar=calendar, funding=funding, terms=economic, rationale=rationale, models=models
        )
    policy["calibration"].update(
        source=s.dg(report), start=ctx._iso(frozen - 150 * s.MIN), end=ctx._iso(end)
    )
    return deepcopy(body)


def sign(t, entry, body):
    p = entry["preview"]["body"]
    body["address"] = q.address(t.packet["body"], entry)
    duty = {k: v for k, v in p.items() if k.endswith("_ns") and k != "checked_ns"}
    duty.update(windows=p["windows"], options=s.dg(p["options"]))
    keys = {r: [bytes(k.verify_key).hex()] for r, k in t.keys.items()}
    case = dict(
        schema=q.VERSION,
        proposal=p["proposal"],
        roles=body["roles"],
        keys=keys,
        revision=p["revision"],
        day=p["open_ns"],
        duty=duty,
    )
    body.update(duty=duty, proofs={})
    assert q.assignment("fixture", entry["preview"], entry["proposal"], body["roles"]) == case
    for role, [key] in keys.items():
        at = body["known_ns"]
        msg = q.trace.message(case, q.VERSION, role, key, at)
        body["proofs"][role] = {key: dict(at_ns=at, signature=t.sign(role)(key, msg))}


@pytest.fixture
def prepared(pair, monkeypatch):
    t = pair
    monkeypatch.setattr(q, "verify", t.verify_originals)
    t.real_release = q._release

    def external(revision, release):
        assert revision == t.revision and release == "fixture"

    monkeypatch.setattr(q, "_release", external)
    t.bodies = [prepare(t, proposal, monkeypatch) for proposal in (t.plan, t.second)]
    t.packet = t.propose()
    t.host = replace(t.host, trusted=t.packet["sha256"])
    t.documents = {}
    t.keeper.original = t.documents.get

    def file():
        for body in t.bodies:
            packet = s.sealed(body)
            t.documents[packet["sha256"]] = packet
            t.retained[body["address"]] = packet["sha256"]

    t.file = file
    for entry, body in zip(t.packet["body"]["days"], t.bodies, strict=True):
        sign(t, entry, body)
        t.retained.update(q.anchors(entry["preview"]["body"], body))
    t.file()
    return t


def test_read_only_review(prepared):
    t = prepared
    before = deepcopy(t.retained)
    result = subject.review(t.packet, trusted=t.host.trusted, keeper=t.keeper)["body"]
    assert result["status"] == "REVIEW_ONLY" and result["authority"] == "NONE"
    assert [r["qualification"] for r in result["days"]] == [s.dg(b) for b in t.bodies]
    assert t.retained == before and not t.count
    assert not list(t.office.iterdir()) and not list(t.vault.iterdir())
    del t.retained[t.bodies[1]["address"]]
    with pytest.raises(ValueError, match="QUAL_MISSING"):
        subject.review(t.packet, trusted=t.host.trusted, keeper=t.keeper)


def test_precommit_and_cold_loss(prepared):
    t = prepared
    t.start()
    assert len(replace(t.host)._plan()["days"]) == 2 and not t.count
    t.bodies[0]["roles"]["reader"] = "substitute"
    t.file()
    with pytest.raises(ValueError, match="DUTY_QUALIFICATION"):
        t.step()
    assert not t.count


@pytest.mark.parametrize(
    "reason",
    [
        "MISSING",
        "MODELS",
        "EXTERNAL_UNIVERSE",
        "EXTERNAL_FIT",
        "EXTERNAL_RELEASE",
        "UNIVERSE",
        "CALENDAR",
        "TERMS",
        "RATIONALE",
        "ROLES",
        "SIGNATURE",
        "DEADLINES",
        "COMPARISON",
        "CALIBRATION",
        "SPLIT",
        "COVERAGE",
        "REPLAY",
        "BINDING",
        "SEAL",
    ],
)
def test_block_before_writes(prepared, reason):
    t = prepared
    b = t.bodies[1]
    [o] = b["options"].values()
    if reason == "MISSING":
        del t.retained[b["address"]]
    elif reason.startswith("EXTERNAL"):
        address = next(k for k in t.retained if k.startswith(reason.split("_")[1].lower() + "/"))
        t.retained[address] = s.dg("unrelated")
    elif reason == "MODELS":
        o["models"]["funding_model"]["unit"] = "annual"
    elif reason == "UNIVERSE":
        b["universe"].append("OTHER-USDT-SWAP")
    elif reason == "CALENDAR":
        o["funding"]["native"] = "OTHER-USDT-SWAP"
    elif reason == "TERMS":
        o["terms"]["fee_unit"] = "bps"
    elif reason == "RATIONALE":
        o["rationale"]["costs"] = ""
    elif reason == "ROLES":
        b["roles"]["witness"] = "A"
    elif reason == "SIGNATURE":
        next(iter(b["proofs"]["witness"].values()))["signature"] = "00"
    elif reason == "DEADLINES":
        b["duty"]["due_ns"] += 1
    elif reason == "COMPARISON":
        b["comparison"]["split"].reverse()
    elif reason == "CALIBRATION":
        b["calibration"]["limits"]["vol"] = 0.7
    elif reason == "BINDING":
        b["known_ns"] += 1
    elif reason == "SEAL":
        b["universe"].clear()
    else:
        study = next(iter(b["calibration"]["samples"].values()))
        if reason == "SPLIT":
            study["control"] = study["train"]
        elif reason == "COVERAGE":
            study["train"] = []
        else:
            study["control"][0]["result"] = s.dg("invented")
        t.second["study"]["preparation"]["calibration"]["source"] = s.dg(b["calibration"])
        t.packet = t.propose()
        t.host = replace(t.host, trusted=t.packet["sha256"])
        sign(t, t.packet["body"]["days"][1], b)
    if reason not in ("MISSING", "SEAL"):
        t.file()
    with pytest.raises(ValueError, match=reason):
        t.start()
    assert not t.count and not list(t.office.iterdir()) and not list(t.vault.iterdir())
    assert all(
        k.startswith(("qualification/", "universe/", "fit/", "release/")) for k in t.retained
    )


def test_loss_before_selection(prepared):
    t = prepared
    t.start()
    t.clock.now = max(t.clock.now, t.p["start_ns"] / NS + 1)
    t.documents.clear()
    first, _ = t.step()
    assert first["status"] == "FAULT" and first["reason"].endswith("QUAL_ORIGINAL")
    assert not t.count and not t.folder.exists()


@pytest.mark.parametrize(
    "item",
    [
        "baseline",
        "risk",
        "costs",
        "strategy",
        "stress",
        "minimum_edge",
        "comparison",
        "uncertainty",
        "replication",
    ],
)
def test_comparison_content_even_under_new_pin(prepared, item):
    t = prepared
    c = t.bodies[0]["comparison"]
    series = deepcopy(t.plan["series"])
    if item in c:
        c[item] = {}
    else:
        rule = c["criteria"][item]
        rule.update(
            {"minimum_edge": dict(minimum=True), "comparison": dict(selection="HOLDOUT")}.get(
                item, dict(method="")
            )
        )
        series["days"][0]["criteria"][item] = s.dg(rule)
    with pytest.raises(ValueError, match="QUAL_COMPARISON"):
        q._comparison(series, c)


def test_no_implicit_follow(prepared):
    t = prepared
    t.start()
    proposal = s.sealed(later(t, 2))

    def offer(day, previous):
        packet = s.sealed(
            dict(
                previous=previous,
                root=str(t.folder.parent / "third"),
                operator="fixture",
                proposal=proposal,
            )
        )
        return packet, packet["sha256"]

    with pytest.raises(ValueError, match="QUAL_MISSING"):
        t.host.follow(offer, approval=t.approval)
    assert len(t.host._plan()["days"]) == 2


def test_trial_and_opening_have_different_funding_periods(prepared):
    t = prepared
    [rule] = t.spec["qualification"]["days"][t.key].values()
    times = rule["calendar"]["events"]
    first = next(q.single.schedule(rule))
    case = q.single.sample_case(dict(day=dict(window=t.spec["windows"][t.key])), rule, first)
    assert case["day"]["opening_ns"] == times[1] * NS < t.p["lock_before_ns"]
    for i in (1, 2):
        data = dict(
            prevFundingTime=str(times[i - 1] * 1000),
            fundingTime=str(times[i] * 1000),
            nextFundingTime=str(times[i + 1] * 1000),
        )

        def verify():
            raw = dict(pages=[dict(role="funding", body=json.dumps(dict(data=[data])))])
            q.single.check_calendar(rule, raw, times[i] * NS)

        verify()
        data["prevFundingTime"] = str(times[i - 1] * 1000 + 1)
        with pytest.raises(ValueError, match="SINGLE_FUNDING"):
            verify()


def test_unreleased_local_source(prepared, monkeypatch):
    t = prepared
    monkeypatch.setattr(q, "_release", t.real_release)
    monkeypatch.setattr(q.boundary, "_git", lambda *a: b"another-main")
    with pytest.raises(ValueError, match="QUAL_MAIN"):
        t.start()
    assert not t.count


def test_second_option_and_selection(prepared, monkeypatch):
    t = prepared
    for table in (t.spec["journal"]["funding"][t.key], t.spec["qualification"]["days"][t.key]):
        [native] = table
        table["ALT-USDT-SWAP"] = json.loads(
            json.dumps(table[native]).replace(native, "ALT-USDT-SWAP")
        )
    t.bodies[0] = prepare(t, t.plan, monkeypatch)
    t.packet = t.propose()
    t.host = replace(t.host, trusted=t.packet["sha256"])
    entry = t.packet["body"]["days"][0]
    sign(t, entry, t.bodies[0])
    t.retained.update(q.anchors(entry["preview"]["body"], t.bodies[0]))
    t.file()
    t.start()
    t.clock.now = max(t.clock.now, t.p["start_ns"] / NS + 1)
    first, second = t.step()
    assert first["status"] in ("WAIT_SIGNAL", "WAIT_CALENDAR"), first
    assert second["status"] == "SCHEDULED" and len(t.count) == 1
    assert (
        subject.read(t.folder, "source/manifest.json")["first"][t.key]["choice"]["native"]
        == t.chosen["native"]
    )


def test_unknown_policy_cannot_be_rebound(prepared):
    t = prepared
    for key, update in (
        ("minimum_edge", dict(metric="UNDEFINED", unit="?", minimum=10**9)),
        ("minimum_edge", dict(unit="bps")),
        ("minimum_edge", dict(direction="AT_MOST")),
        ("minimum_edge", dict(minimum=0)),
        ("minimum_edge", dict(minimum=-1)),
        ("comparison", dict(control="FIXED_CONFIG")),
        ("uncertainty", dict(method="NOT_EXECUTED")),
        ("replication", dict(method="ANY_TWO")),
        ("replication", dict(count=1)),
    ):
        c = deepcopy(t.bodies[0]["comparison"])
        series = deepcopy(t.plan["series"])
        rule = c["criteria"][key]
        rule.update(update)
        series["days"][0]["criteria"][key] = s.dg(rule)
        with pytest.raises(ValueError, match="QUAL_COMPARISON"):
            q._comparison(series, c)
    for value in (True, None, "0.01", float("inf"), float("nan")):
        with pytest.raises(ValueError, match="QUAL_COMPARISON"):
            q.comparison_criteria(value)


def test_paired_minimum_at_programme_reader(prepared, monkeypatch):
    """Real qualification, programme, keeper readback and decision. Simulated measured inputs."""
    t = prepared
    t.start()
    host = replace(t.host)
    plan = host._plan()
    for entry in plan["days"]:
        preview = entry["preview"]
        key = str(preview["body"]["open_ns"])
        host._put(key + "/claim", preview["sha256"], lambda: None)
        host._put(key + "/manifest", s.dg(key), lambda: None)
        host._put(
            key + "/end",
            dict(status="MEASURED", manifest=s.dg(key), report=s.dg("report")),
            lambda: None,
        )
    monkeypatch.setattr(subject, "_conditional", lambda p: False)

    def evaluate(i, value, **changes):
        entry = plan["days"][i]
        opening = entry["preview"]["body"]["open_ns"]
        slot = entry["proposal"]["body"]["series"]["days"][0]["slot"]
        measurement = s.dg([opening, value])
        day = dict(
            open_ns=opening,
            native=t.chosen["native"],
            instrument=t.chosen["instrument"],
            slot=slot,
            run=i,
            status="MEASURED",
            measurement=measurement,
        )
        row = dict(
            measurement=measurement,
            slot=slot,
            known=ctx._iso(opening + 3 * s.DAY),
            costs=s.dg("same"),
            reference=dict(fast_window=5, slow_window=50),
            proposed=dict(fast_window=20, slow_window=50),
            difference=value,
            unit="ENGINE_PRE_FUNDING_RETURN_ON_BEGINNING_EQUITY_V1",
        )
        row.update(changes)
        learning = dict(
            run_id=i,
            comparison=row,
            authority="NONE",
            origin=s.dg("same"),
            forward=dict(campaign=True),
        )
        monkeypatch.setattr(subject.history.Day, "readback", lambda self, **kw: learning)
        monkeypatch.setattr(
            subject.ready,
            "readback",
            lambda *a, **kw: s.sealed(dict(day=day, status="READBACK_ONLY", authority="NONE")),
        )
        result = host._single_readback(opening, plan)
        return s.read(result, result["sha256"])

    left = evaluate(0, 0.5)
    assert left["edge"]["status"] == "AWAITING_REPLICATION"
    for value, expected in (
        (-0.5, "BELOW_MINIMUM"),
        (0.249, "BELOW_MINIMUM"),
        (0.25, "REPLICATED_MINIMUM"),
        (0.251, "REPLICATED_MINIMUM"),
    ):
        right = evaluate(1, value)
        verdict = q.replicate(left, right)
        assert verdict["status"] == expected
        assert verdict["lower"] == value and verdict["upper"] == 0.5
        assert (
            verdict["authority"] == "NONE"
            and not verdict["economic_acceptance"]
            and not verdict["productive_apply_authorized"]
        )
    assert q.replicate(evaluate(0, 0.125), right)["status"] == "BELOW_MINIMUM"
    for edit in (dict(costs=s.dg("other")), dict(proposed=dict(fast_window=30, slow_window=50))):
        assert q.replicate(left, evaluate(1, 0.5, **edit))["status"] == "NOT_COMPARABLE"
    for edit in (
        dict(unit="bps"),
        dict(slot=3),
        dict(measurement=s.dg("foreign")),
        dict(difference=True),
    ):
        with pytest.raises(ValueError, match="QUAL_MEASUREMENT"):
            evaluate(1, 0.5, **edit)
    with pytest.raises(ValueError, match="QUAL_REPLICATION"):
        q.replicate(left, left)
    with pytest.raises(ValueError, match="QUAL_REPLICATION"):
        q.replicate(left, evaluate(1, 0.5, known=left["edge"]["known"]))
