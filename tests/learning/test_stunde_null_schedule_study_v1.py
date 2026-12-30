"""Synthetic detached sources only. No acquisition, scheduler or account access."""

from copy import deepcopy
from dataclasses import replace
import pandas as pd
from tests.learning import test_stunde_null_schedule_research_v1 as trial
from tests.learning.test_stunde_null_schedule_research_v1 import (
    study as study,
    custody as custody,
    auto as auto,
    measured as measured,
    ready as ready,
    prepared as prepared,
    possible as possible,
    policy as policy,
)
from tests.learning import test_stunde_null_research_context_v1 as evidence
import pytest

from scripts.ops import offline_schedule_supply_v1 as supply
from scripts.ops import offline_schedule_study_v1 as subject
from tests.learning.test_stunde_null_schedule_supply_v1 import provision as provision
from tests.learning.test_stunde_null_schedule_signal_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    day as day,
    n1_path_reservation as n1_path_reservation,
    series as series,
    inbox as inbox,
)


s, ctx = subject.s, subject.ctx
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def policy_for(root, key, start, end):
    records, register = (root.parent / name for name in ("sources", "register"))
    for directory in records, register:
        directory.mkdir(mode=0o700)
    return dict(
        records=str(records),
        register=str(register),
        channels={k: s.dg(["independent", k]) for k in subject.CHANNELS},
        windows={key: dict(start=start, end=end)},
    )


def publish(binding, window, channel, at, value, *, witness=True):
    from pathlib import Path

    a, b = (Path(p[0]) / channel / (s.dg(window) + ".json") for p in binding["paths"])
    record = dict(
        window=window, channel=channel, origin=binding["channels"][channel], known=at, value=value
    )
    s.publish_v1(a, record)
    if witness:
        s.publish_v1(b, dict(record=s.dg(record), known=at))
    return a, b


def table(bars):
    bars = bars.copy()
    for field in bars:
        if isinstance(bars[field].iloc[0], pd.Timestamp):
            bars[field] = bars[field].map(lambda v: v.isoformat())
    return dict(columns=list(bars), rows=bars.to_dict("records"), index_name=bars.index.name)


def branches(tapes, member=None):
    return {
        name: dict(
            session=rows[0]["session"],
            member=member,
            ticks=[
                next(iter(r["quotes"].values())) if member is None else r["orders"][member]
                for r in rows
            ],
        )
        for name, rows in tapes.items()
    }


def test_autonomous_research(possible, monkeypatch, policy):
    t = possible
    res = t.step()
    assert res["status"] == "WAIT_READBACK"
    t.clock.now = pd.Timestamp(res["wake"]).timestamp()
    assert t.step()["status"] == "WAIT_REVIEW"
    trial._supply_context(t, monkeypatch)
    symbol = t.contract["native"]
    d = t.run_roles.context_source(None, "design", {"native": symbol})[0]["body"]
    root = t.root.parent / "research-supply"
    key = str(t.a.opening)
    plan = policy_for(root, key, d["start"], d["end"])
    binding = subject.bind(root, plan, policy["windows"], t.a.plan)
    window = dict(native=symbol, **plan["windows"][key])
    assert window in binding["days"].values()
    t.run_roles = replace(t.run_roles, context_source=supply._context(root, lambda: False, binding))
    spec, tapes = evidence.portfolio(symbol)

    def iso(n):
        return ctx._iso((evidence.NOW + n) * ctx.NS)

    labels = {k: {i: v[i] for i in ("event", "value", "known")} for k, v in d["labels"].items()}
    publish(binding, window, "labels", iso(40), labels)
    publish(binding, window, "protocol", iso(40), spec)
    a, b = publish(binding, window, "forecast", iso(41), prediction(iso(40)), witness=False)
    assert t.step()["status"] == "WAIT_REVIEW"
    assert not (t.private / "context.json").exists()
    publish(binding, window, "forecast", iso(41), prediction(iso(40)))
    assert t.step()["status"] == "WAIT_REVIEW"
    lock = s.read_v1(t.private / "context.json")
    assert lock["body"]["design"]["forecast"]["source"] == s.dg(s.read_v1(a))
    t.clock.now += 58000
    at = iso(57730)
    bars = t.bars.iloc[:960].copy()
    bars.index = pd.date_range(d["start"], periods=960, freq="min")
    bars["decision_time"] = bars.index
    publish(binding, window, "execution", at, table(bars))
    publish(binding, window, "reference", iso(57725), {d["start"]: 100, d["end"]: 111})
    publish(
        binding,
        window,
        "failures",
        at,
        {ctx._iso(x.value): i == 27 for i, x in enumerate(bars.index)},
    )
    for name, member in (("books", None), ("first", "a"), ("second", "b")):
        publish(binding, window, name, iso(335), branches(tapes, member))
    assert t.step()["status"] == "WAIT_REVIEW"
    assert not (t.private / "study.json").exists()
    # Synthetic test statements only. The production reader must never generate these.
    accounts = evidence.sync.attest(spec, tapes)
    _, proof = publish(binding, window, "statements", iso(350), accounts)
    assert t.step()["status"] == "REVIEWED_CANDIDATE"
    outcome = s.read_v1(t.private / "study.json")["body"]
    assert outcome["regime"]["metrics"]["failure_rate"] == 1 / 960
    assert outcome["regime"]["status"] == "OFFLINE_REVIEW"
    assert outcome["portfolio"]["status"] == "DIAGNOSTIC_ONLY"
    assert outcome["source_authenticated"] is False
    assert t.step()["status"] == "REVIEWED_CANDIDATE"
    proof.unlink()
    with pytest.raises(ValueError, match="STUDY_EVIDENCE_LOST"):
        t.step()
    b.unlink()
    with pytest.raises(ValueError, match="STUDY_EVIDENCE_LOST"):
        t.step()


def test_cold_entry(provision, monkeypatch):
    t = provision
    proposal = deepcopy(t.proposal["body"])
    proposal["study"] = policy_for(t.folder, t.key, "2029-01-01T00:00:00Z", "2029-01-01T15:59:00Z")
    t.proposal = s.sealed(proposal)
    t.trusted = t.start()
    manifest = s.read_v1(t.folder / "source/manifest.json")
    assert s.dg(manifest) == t.trusted
    actual = []
    original = supply._context

    def open_inputs(root, veto, binding):
        actual.append(binding)
        return original(root, veto, binding)

    monkeypatch.setattr(supply, "_context", open_inputs)
    assert t.advance()["days"][0]["status"] == "WAIT_SIGNAL"
    assert actual == [manifest["study"]]
    [window] = actual[0]["days"].values()
    assert window["native"] == t.chosen["native"]


@pytest.mark.parametrize(
    "case_name", ["same", "nested", "source", "late", "empty", "inexact", "paused"]
)
def test_policy_rejections(tmp_path, case_name):
    from pathlib import Path

    root = tmp_path / "local"
    key = str(ctx._at("2027-01-01T00:00:00Z"))
    plan = policy_for(root, key, "2027-01-03T00:00:00Z", "2027-01-03T15:59:00Z")
    if case_name == "same":
        plan["register"] = plan["records"]
    elif case_name == "nested":
        root = Path(plan["records"]) / "copy"
    elif case_name == "source":
        plan["channels"]["reference"] = plan["channels"]["execution"]
    elif case_name == "late":
        plan["windows"][key]["end"] = "2027-01-04T00:00:00Z"
    elif case_name == "empty":
        del plan["channels"]["second"]
    elif case_name == "inexact":
        plan["windows"][key]["start"] = "2027-01-03T00:00:01Z"
    else:
        (Path(plan["register"]) / "PAUSE").touch()
    with pytest.raises(ValueError, match="STUDY_"):
        subject.bind(root, plan, {key: dict(first_close="2027-01-04T00:01:00Z")})


@pytest.mark.parametrize(
    "reason", ["late", "wrong", "replace", "veto", "redirect", "lost", "contract"]
)
def test_detached_inputs(tmp_path, reason):
    from pathlib import Path

    root = tmp_path / "local"
    root.mkdir()
    when = "2027-01-02T00:00:00Z"
    key = str(ctx._at(when) - s.DAY)
    plan = policy_for(root, key, "2027-01-03T00:00:00Z", "2027-01-03T15:59:00Z")
    bound = subject.bind(root, plan, {key: dict(first_close="2027-01-04T00:01:00Z")})
    scope = dict(native="ADA-USDT-SWAP", **plan["windows"][key])
    bound["days"][when] = scope
    parent = dict(previous_end=when, native=scope["native"])
    with s.offline_copy(Path(plan["records"]), Path(plan["register"])):
        if reason == "contract":
            with pytest.raises(ValueError, match="STUDY_CONTRACT"):
                subject._Feeds(root, bound, dict(parent, native="OTHER-USDT-SWAP"), lambda: False)
            return
        stop = False
        feeds = subject._Feeds(root, bound, parent, lambda: stop)
        a, b = publish(bound, scope, "forecast", when, "bull")
        now = ctx._at(when)
        assert feeds.get("forecast", now) == ("bull", when)
        if reason == "late":
            now -= 1
        elif reason == "wrong":
            b.unlink()
            s.publish_v1(b, dict(record=s.dg("other"), known=when))
        elif reason == "replace":
            row = s.read_v1(a)
            a.unlink()
            s.publish_v1(a, dict(row, value="bear"))
        elif reason == "veto":
            stop = True
        elif reason == "redirect":
            p = a.rename(tmp_path / "elsewhere")
            a.symlink_to(p)
        elif reason == "lost":
            a.unlink()
        with pytest.raises((ValueError, RuntimeError)):
            feeds.get("forecast", now)


def prediction(at):
    return dict(
        session=s.dg("fresh"),
        label_as_of=at,
        decision_at=at,
        composition=dict(
            trading_epoch=7,
            bull_assessment_ref=dict(side="long", status="confirmed", trading_epoch=7),
        ),
    )


@pytest.mark.parametrize("reason", ["epoch", "dual", "missing", "future", "reuse", "previous"])
def test_forecast(reason):
    at = "2027-01-02T00:01:00Z"
    previous = "2027-01-02T00:00:00Z"
    parent = dict(previous_end=previous, roles=[dict(session=s.dg(i)) for i in ctx.SLOTS])
    data = prediction(at)
    assert subject._prediction(data, at, parent) == "bull"
    view = data["composition"]
    if reason == "epoch":
        view["trading_epoch"] = 8
    elif reason == "dual":
        view["bear_assessment_ref"] = dict(side="short", status="confirmed", trading_epoch=7)
    elif reason == "missing":
        view.clear()
    elif reason == "future":
        data["label_as_of"] = "2027-01-02T00:02:00Z"
    elif reason == "reuse":
        data["session"] = s.dg(3)
    else:
        data = prediction(previous)
    with pytest.raises(ValueError, match="DIRECTION|PREDICTION"):
        subject._prediction(data, at, parent)


@pytest.mark.parametrize("reason", ["instrument", "session", "swapped", "phase", "short", "future"])
def test_synchronized_inputs(reason):
    from types import SimpleNamespace

    symbol = "ADA-USDT-SWAP"
    spec, tapes = evidence.portfolio(symbol)
    data = dict(
        books=branches(tapes),
        first=branches(tapes, "a"),
        second=branches(tapes, "b"),
        statements=evidence.sync.attest(spec, tapes),
    )
    feeds = SimpleNamespace(
        window=dict(native=symbol), get=lambda name, at: (data[name], ctx._iso(at))
    )
    cutoff = (evidence.NOW + 400) * ctx.NS
    assert subject._portfolio(feeds, spec, cutoff)["tapes"] == tapes
    if reason == "instrument":
        data["books"]["rise"]["ticks"][0]["symbol"] = "OTHER-USDT-SWAP"
    elif reason == "session":
        data["first"]["rise"]["session"] = spec["plans"]["drop"]["session"]
    elif reason == "swapped":
        data["first"], data["second"] = data["second"], data["first"]
    elif reason == "phase":
        del data["statements"]["drop"]
    elif reason == "short":
        data["second"]["rise"]["ticks"].pop()
    else:
        data["statements"]["drop"]["known"] = evidence.NOW + 401
    with pytest.raises(ValueError, match="STUDY_TICK|STUDY_PHASES|STUDY_MEMBER"):
        subject._portfolio(feeds, spec, cutoff)
