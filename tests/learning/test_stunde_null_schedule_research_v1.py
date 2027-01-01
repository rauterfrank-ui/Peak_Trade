"""Synthetic sources. Real admissions, cold research replay and independent judgement."""

import pytest

from scripts.ops import scheduled_learning_research_v1 as research
from tests.learning.test_stunde_null_schedule_closure_v1 import (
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
)
import json
import time
import pandas as pd
from scripts.ops import offline_schedule_research_v1 as subject
from tests.learning import test_stunde_null_schedule_v1 as lab
from src.experiments import research_public_spread_return_v1 as public

s = subject.s
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture(autouse=True)
def policy(monkeypatch):
    cls = subject.closure.execution.custody.PublicCustody
    original = cls.initialize
    result = {}

    def init(*args, **kwargs):
        owner = original(*args, **kwargs)
        plan = s.read_v1(owner.root / "policy.json")["series"]["body"]
        windows = {
            str(day["open_ns"]): dict(
                first_close="2030-01-01T00:01:00Z",
                search_at="2030-01-01T07:00:00Z",
                second_close="2030-01-01T08:01:00Z",
                tolerance=0.01,
                extra_fast=7,
            )
            for _, day in subject.planning._windows(plan)
        }
        result.update(pin=subject.freeze(owner, windows), windows=windows)
        return owner

    monkeypatch.setattr(cls, "initialize", staticmethod(init))
    return result


def pages(t, monkeypatch):
    native = t.contract["native"]
    venue = dict(
        instType="SWAP",
        instId=native,
        ctType="linear",
        ctVal="0.1",
        ctMult="1",
        ctValCcy=native.split("-")[0],
        settleCcy=native.split("-")[1],
        uly=native.removesuffix("-SWAP"),
    )
    monkeypatch.setattr(research, "_venue", lambda *a: venue)
    monkeypatch.setattr(
        research.scheduled,
        "inspect_code_provenance_v1",
        lambda path: lab.regular.CanonicalCodeProvenanceV1(t.run.sha, "CLEAN"),
    )
    t.bars = lab.market()
    t.pages = []
    t.funding_minutes = [1440, 960, 480, 0]
    start = pd.Timestamp(t.run.created, unit="s", tz="UTC").normalize().value // 1000000 - 86400000

    def page(endpoint, params, limiter):
        t.pages.append(params)
        if "funding" in endpoint:
            data = [
                dict(
                    instId=native,
                    instType="SWAP",
                    fundingTime=str(start + 60000 * i),
                    fundingRate="0.00001",
                    realizedRate="0.00001",
                )
                for i in t.funding_minutes
                if start + 60000 * i < int(params["after"])
            ][: int(params["limit"])]
        else:
            n = (int(params["after"]) - start) // 60000
            data = []
            for i in reversed(range(max(0, n - 100), n)):
                r = t.bars.iloc[i]
                row = [str(start + 60000 * i), str(r.open), str(r.high), str(r.low), str(r.close)]
                if endpoint.endswith("/history-candles"):
                    row += ["1000", "100", str(100 * r.close)]
                data.append([*row, "1"])
        return json.dumps(dict(code="0", data=data)).encode(), None

    monkeypatch.setattr(research.public, "read_page", page)

    def ticker(native, kind):
        time.sleep(0.004)
        return json.dumps(
            dict(
                code="0",
                data=[
                    dict(
                        instId=native,
                        instType=kind,
                        ts=str(time.time_ns() // 1000000),
                        bidPx="99",
                        askPx="99.01",
                    )
                ],
            )
        )

    monkeypatch.setattr(public, "_fetch_quote", ticker)


@pytest.fixture
def prepared(ready, monkeypatch, policy):
    t = ready
    pages(t, monkeypatch)
    t.run_roles = subject.RoleResearch(
        t.handler, t.run_roles.approval, policy["pin"], lambda *a: None
    )
    return t


def test_hold(prepared):
    t = prepared
    assert (res := t.step())["status"] == "WAIT_READBACK", res
    t.clock.now = pd.Timestamp(res["wake"]).timestamp()
    assert (res := t.step())["status"] == "HOLD_RESEARCH", res
    doc = s.read_v1(t.private / "research.json")
    record = s.read_v1(t.private / "verdict.json")
    assert record["approval"] is None and res["verdict"] == s.dg(record)
    assert doc["decision"]["status"] == "HOLD_RESEARCH"
    assert doc["replay"]["mechanism"]["body"]["economics"]["status"] == "BLOCKED"
    assert set(doc["replay"]["mechanism"]["body"]["domains"]) == {"self_learning"}
    assert len(t.pages) == 50 and len(t.starts) == 4
    assert t.step() == res
    assert not list(t.store.rglob("candidate-shadow/plan.json"))
    assert not (t.private / "context.json").exists()
    work = next(t.store.rglob("chain.json")).parent
    for name in (
        "chain.json",
        "market/mark_p0004.json",
        "market/settlement_0001.json",
        "s4-schedule/review-input.json",
    ):
        path = work / name
        data = path.read_bytes()
        path.write_bytes(b"{}")
        with pytest.raises((ValueError, KeyError)):
            t.step()
        path.write_bytes(data)
    (t.private / "verdict.json").unlink()
    with pytest.raises(ValueError, match="VERDICT_LOST"):
        t.step()
    assert len(t.pages) == 50 and len(t.starts) == 4


@pytest.fixture
def possible(prepared, monkeypatch):
    t = prepared
    original = research._dataset

    def dataset(root, venue, run, **kwargs):
        raw, source = original(root, venue, run, **kwargs)
        bars = t.bars.copy()
        bars.index = raw.index
        bars["funding_rate"] = raw.funding_rate
        bars["decision_time"] = raw.index
        return bars, source

    monkeypatch.setattr(research, "_dataset", dataset)
    return t


def test_review(possible, monkeypatch):
    t = possible
    assert (res := t.step())["status"] == "WAIT_READBACK", res
    t.clock.now = pd.Timestamp(res["wake"]).timestamp()
    assert (res := t.step())["status"] == "WAIT_REVIEW", res
    assert not (t.private / "verdict.json").exists()
    assert not (t.private / "context.json").exists()
    _supply_context(t, monkeypatch)
    assert t.step()["status"] == "WAIT_REVIEW"
    assert (t.private / "context.json").exists() and not (t.private / "study.json").exists()
    t.clock.now += 58000
    result = t.step()
    assert result["status"] == "REVIEWED_CANDIDATE", result
    assert result["authority"] == "NONE"
    record = s.read_v1(t.private / "verdict.json")
    assert s.dg(record) == result["verdict"]
    approved = record["approval"]
    assert approved["preflight"]["body"]["status"] == "PASS"
    assert approved["study"]["body"]["regime"]["status"] == "OFFLINE_REVIEW"
    assert approved["study"]["body"]["portfolio"]["status"] == "DIAGNOSTIC_ONLY"
    assert approved["mandate"]["body"]["slot"] == 5
    assert subject.intake.gate._scheduled_case.get() is None
    assert subject.original._scheduled_research_binding.get() is None
    assert len(t.pages) == 50 and len(t.starts) == 4
    t.clock.now += 1800
    assert t.step() == result
    t.clock.now = pd.Timestamp("2030-01-01T00:00:00Z").timestamp()
    assert t.step()["status"] == "EXPIRED"
    assert s.read_v1(t.private / "verdict.json") == record
    assert not list(t.store.rglob("candidate-shadow/plan.json"))


def _supply_context(t, mp):
    from dataclasses import replace
    from types import SimpleNamespace
    from tests.learning import test_stunde_null_research_context_v1 as evidence

    x = subject.context
    origin = int(t.clock.now // 60) * 60 + 60
    t.clock.now = origin + 50
    mp.setattr(evidence, "NOW", origin)
    mp.setattr(x.start, "time_ns", t.clock.time_ns)
    mp.setattr(x.portfolio, "time", lambda: t.clock.now)
    mp.setattr(subject.h.shadow, "_clock", lambda: subject.h._z(subject.h._now()))

    def iso(seconds):
        return x._iso((origin + seconds) * x.NS)

    symbol = t.contract["native"]
    spec, tapes = evidence.portfolio(symbol)
    labels = {
        k: dict(value=v, event=iso(30), known=iso(40), source=s.dg(["label", k]))
        for k, v in zip(
            x.regimes.REQUIRED_REGIME_FAMILIES,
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
    d = dict(
        native=symbol,
        start=iso(120),
        end=iso(120 + 959 * 60),
        labels=labels,
        forecast={"source": s.dg("forecast"), "known": iso(41), "class": "bull"},
        reference=s.dg("separate marks"),
        execution=s.dg("execution"),
        portfolio=x.portfolio.digest(spec),
    )
    design = s.sealed(d)

    def supply(pin, phase, value):
        if phase == "design":
            assert value["native"] == symbol
            return design, design["sha256"]
        if t.clock.now < origin + 57800:
            return None
        bars = t.bars.iloc[:960].copy()
        bars.index = pd.date_range(d["start"], periods=960, freq="min")
        bars["decision_time"] = bars.index
        cfg = json.loads(s.CONFIG.read_bytes())["engine"]
        c = SimpleNamespace(bars=bars, cfg=cfg, scope=t.contract)
        args = x.forward_args(value["body"], bars, cfg, t.contract["instrument"])
        regime = dict(
            instrument=symbol,
            source=d["execution"],
            known=iso(57730),
            receipt=evidence.prior.measure(c, args),
            failures=[False] * 960,
            reference=dict(
                source=d["reference"],
                instrument=symbol,
                start=d["start"],
                end=d["end"],
                known=iso(57725),
                first_mark=100,
                last_mark=111,
            ),
        )
        portfolio = dict(
            spec=spec, tapes=tapes, statements=evidence.sync.attest(spec, tapes), known=origin + 350
        )
        obs = s.sealed(dict(lock=value["sha256"], regime=regime, portfolio=portfolio))
        return obs, obs["sha256"], bars, cfg

    t.run_roles = replace(t.run_roles, context_source=supply)


def test_policy_binding_and_veto(prepared, policy):
    from dataclasses import replace

    t = prepared
    runner = t.run_roles
    with pytest.raises(ValueError, match="RESEARCH_POLICY"):
        subject.freeze(t.handler.read_pin, policy["windows"])
    t.run_roles = replace(runner, policy_pin=s.dg("other"))
    with pytest.raises(ValueError, match="RESEARCH_POLICY"):
        t.step()
    t.run_roles = runner
    (t.vault / "PAUSE").touch()
    with pytest.raises(ValueError):
        t.step()
    assert not t.pages and not list(t.store.rglob("chain.json"))


@pytest.mark.parametrize(
    "change",
    [
        dict(extra_fast=5),
        dict(extra_fast=10),
        dict(tolerance=-1),
        dict(search_at="2030-01-01T06:01:00Z"),
        dict(second_close="2030-01-01T07:01:00Z"),
    ],
)
def test_precommitment(change):
    terms = dict(
        first_close="2030-01-01T00:01:00Z",
        search_at="2030-01-01T07:00:00Z",
        second_close="2030-01-01T08:01:00Z",
        tolerance=0.01,
        extra_fast=7,
    )
    with pytest.raises(ValueError, match="RESEARCH_GRID"):
        subject._terms(dict(terms, **change), dict(open_ns=1))


def test_no_funding_exposure_keeps_other_results(prepared, monkeypatch):
    t = prepared
    # Synthetic change in cadence. The final short exits at 16:01, not 16:00.
    # Require flat positions at 08:00, 15:30 and 23:30, never patch fills.
    t.funding_minutes = [1410, 930, 480, 0]
    for stop, span, step in ((480, 30, 0.125), (960, 90, 0.625)):
        anchor = round(t.bars.close.iloc[stop - 100])
        for i in range(stop - 100, stop):
            price = anchor - min(span, i - (stop - 100)) * step + (i % 5) * 0.03125
            for key in ("open", "close", "mark_price", "index_price", "high", "low"):
                t.bars.iloc[i, t.bars.columns.get_loc(key)] = price + {
                    "high": 0.5,
                    "low": -0.5,
                }.get(key, 0)
    waiting = t.step()
    assert waiting["status"] == "WAIT_READBACK" and "wake" in waiting, waiting
    t.clock.now = pd.Timestamp(waiting["wake"]).timestamp()
    held = t.step()
    assert held["status"] == "HOLD_RESEARCH" and held["reason"] == "FUNDING_NO_EXPOSURE", held
    assert t.step() == held
    study = s.read_v1(t.private / "research.json")
    assert set(study["replay"]["funding"].values()) == {"NO_EXPOSURE"}
    assert s.read_v1(t.private / "verdict.json")["approval"] is None
    chain = s.read_v1(next(t.store.rglob("chain.json")))
    for trial in chain["research_panel"]["trials"]:
        assert "funding_sensitivity" in trial["missing_metrics"]
        assert "FUNDING_STRESS" in trial["unresolved"]
        assert "fee_drag" in trial["supplemental"]["observations"]["metrics"]
    assert not list(t.store.rglob("candidate-shadow/plan.json"))


def test_equal_rate_gap_blocks_review_and_survives_replay(possible, monkeypatch):
    t = possible
    t.funding_minutes = [1440, 1200, 960, 720, 480, 240, 0]
    original = research.public.read_page
    removed = []

    def page(endpoint, params, limiter):
        raw, meta = original(endpoint, params, limiter)
        if "funding-rate-history" in endpoint and params["limit"] == "100":
            data = json.loads(raw)["data"]
            removed.append(int(data.pop(-3)["fundingTime"]) * 1_000_000)
            raw = json.dumps(dict(code="0", data=data)).encode()
        return raw, meta

    monkeypatch.setattr(research.public, "read_page", page)
    waiting = t.step()
    assert waiting["status"] == "WAIT_READBACK", waiting
    t.clock.now = (
        pd.Timestamp(waiting["wake"]).timestamp()
        if "wake" in waiting
        else waiting["wake_ns"] / 1e9 + 1
    )
    held = t.step()
    assert held["status"] == "HOLD_RESEARCH" and held["reason"] == "FUNDING_CALENDAR_MISMATCH", held
    assert t.step() == held and len(removed) == 1
    assert len(t.pages) == 53
    assert [p["limit"] for p in t.pages[-8:]] == ["1"] * 7 + ["100"]
    study = s.read_v1(t.private / "research.json")
    assert set(study["replay"]["funding"].values()) == {"CALENDAR_MISMATCH"}
    assert s.read_v1(t.private / "verdict.json")["approval"] is None
    chain = s.read_v1(next(t.store.rglob("chain.json")))
    for trial in chain["research_panel"]["trials"]:
        obs = trial["supplemental"]["observations"]
        comparison = obs["funding_evidence"]["calendar"]["reconciliation"]
        assert comparison["missing_ns"] == removed
        assert comparison["unexpected_ns"] == comparison["conflicting_ns"] == []
        assert "funding_sensitivity" in trial["missing_metrics"]
        assert "FUNDING_STRESS" in trial["unresolved"]
        assert "funding" not in obs["cost_stress"] and "fee_drag" in obs["metrics"]
    assert not list(t.store.rglob("candidate-shadow/plan.json"))


@pytest.mark.parametrize("index, suffix", [(-1, "ANCHOR"), (-2, "CALENDAR")])
def test_funding_gap_before_minute_join(prepared, monkeypatch, index, suffix):
    t = prepared
    original = research.public.read_page
    removed = []

    def page(endpoint, params, limiter):
        raw, meta = original(endpoint, params, limiter)
        if "funding-rate-history" in endpoint and params["limit"] == "100":
            data = json.loads(raw)["data"]
            row = data.pop(index)
            removed.append(int(row["fundingTime"]) * 1_000_000)
            if index == -1:
                data.append(dict(row, fundingTime=str(int(row["fundingTime"]) - 60000)))
            raw = json.dumps(dict(code="0", data=data)).encode()
        return raw, meta

    monkeypatch.setattr(research.public, "read_page", page)
    result = t.step()
    if result["status"] == "WAIT_READBACK":
        t.clock.now = result["wake_ns"] / 1e9 + 1
        result = t.step()
    assert result["status"] == "RESEARCH_INVALID", result
    assert result["reason"] == "SCHEDULED_FAMILY_FUNDING_" + suffix
    assert t.step() == result and len(removed) == 1
    item = s.read_v1(next(t.store.rglob("s4-schedule/obstruction.json")))
    assert item["inputs"]["calendar"]["missing_ns"] == removed
    assert item["inputs"]["market"] == item["detail"]["request"]
    assert item["detail"]["source"] == "funding" and "job" not in item["inputs"]
    assert not list(t.store.rglob("chain.json"))
    assert not (t.private / "verdict.json").exists()


@pytest.mark.parametrize(
    "limit,field,bad,suffix",
    [
        ("1", "instId", "OTHER-USDT-SWAP", "INSTRUMENT"),
        ("100", "instId", "OTHER-USDT-SWAP", "INSTRUMENT"),
        ("1", "instType", "FUTURES", "TYPE"),
        ("100", "instType", "FUTURES", "TYPE"),
        ("1", "realizedRate", "NaN", "RATE"),
        ("100", "fundingRate", "bad", "RATE"),
    ],
)
def test_rejected_funding_precedes_measurement(prepared, monkeypatch, limit, field, bad, suffix):
    from base64 import b64decode
    from hashlib import sha256

    t = prepared
    original = research.public.read_page
    failures = []
    seen = []

    def page(endpoint, params, limiter):
        payload, meta = original(endpoint, params, limiter)
        if "funding-rate-history" in endpoint and params["limit"] == limit:
            seen.append(params)
            if limit == "100" or len(seen) == 2:
                obj = json.loads(payload)
                obj["data"][-1][field] = bad
                payload = json.dumps(obj).encode()
                failures.append((s.dg(dict(endpoint=endpoint, params=params)), payload))
        return payload, meta

    monkeypatch.setattr(research.public, "read_page", page)
    result = t.step()
    if result["status"] == "WAIT_READBACK":
        t.clock.now = result["wake_ns"] / 1e9 + 1
        result = t.step()
    assert result["status"] == "RESEARCH_INVALID", result
    assert result["reason"] == "SCHEDULED_FAMILY_FUNDING_" + suffix
    assert t.step() == result
    [(request, payload)] = failures
    [file] = t.store.rglob(s.family.REJECTED_FUNDING)
    record = s.read_v1(file)
    work = file.parents[1]
    item = s.read_v1(file.with_name("obstruction.json"))
    design = s.read_v1(file.with_name("design.json"))
    proof = item["inputs"]["rejection"]
    assert item["detail"]["request"] == proof["request"] == request
    assert proof["response"] == sha256(payload).hexdigest()
    assert b64decode(record["pages"][-1]["payload"]) == payload
    assert proof["field"] == field and proof["page"] == len(seen) - 1 and proof["limit"] == limit
    assert proof["requested_ns"] <= proof["received_ns"] <= item["known_ns"]
    assert proof["expected_native"] == item["native"]
    assert proof["received_native"] == (bad if field == "instId" else item["native"])
    assert proof["received_type"] == (bad if field == "instType" else "SWAP")
    assert not any(
        (work / key).exists() for key in ("market", "chain.json", "s4-schedule/realization.json")
    )
    assert not (t.private / "verdict.json").exists()
    assert s.read_obstruction(work, design, design["sha256"]) == item
    pin = s.dg(record)
    assert proof["archive"] == pin
    record["pages"][-1]["request"]["params"]["instId"] = "OTHER"
    file.unlink()
    s.publish_v1(file, record)
    with pytest.raises(ValueError, match="REJECTION_PAGE"):
        s.read_obstruction(work, design, design["sha256"])
