"""No HTTP, global schedule roots or running services."""

from types import SimpleNamespace
import json

import pandas as pd
import pytest

from scripts.ops import offline_schedule_external_v1 as x
from scripts.ops import offline_schedule_study_v1 as study

s, ctx = x.s, x.ctx
PREVIOUS = "2023-10-01T00:00:00Z"


@pytest.fixture
def case(tmp_path, monkeypatch):
    root, source, counter = [tmp_path / p for p in ("isolated", "records", "counter")]
    for p in (root, source, counter):
        p.mkdir(mode=0o700)
    window = dict(native="ADA-USDT-SWAP", start="2023-10-02T00:01:00Z", end="2023-10-02T02:00:00Z")
    first, stop = x._grid(window)
    binding = dict(
        days={PREVIOUS: window},
        paths=study._roots(root, source, counter),
        channels={k: x.ORIGINS.get(k, s.dg(k)) for k in study.CHANNELS},
    )
    t = SimpleNamespace(
        root=root,
        source=source,
        counter=counter,
        window=window,
        plan=binding,
        changes="",
        stop=False,
        calls=[],
    )

    def page(endpoint, params, limiter):
        t.calls.append((endpoint, params))
        native = window["native"]
        if endpoint.endswith("/instruments"):
            data = [
                dict(
                    instId=native,
                    instType="SWAP",
                    ctType="linear",
                    ctValCcy=native.split("-")[0],
                    ctVal="1",
                    ctMult="1",
                    settleCcy="USDT",
                    listTime="1",
                    uly="ADA-USDT" if t.changes != "venue" else "OTHER",
                )
            ]
        else:
            at = int(params["after"])
            size = int(params["limit"])
            if "funding" in endpoint:
                data = [
                    dict(
                        instId=native,
                        instType="SWAP",
                        fundingRate="0.0001",
                        fundingTime=str(first - x.MIN_MS if t.changes == "anchor" else first),
                    )
                ]
            else:
                (role,) = [k for k, v in x.public.SERIES.items() if v[0] == endpoint]
                assert params["instId"] == ("ADA-USDT" if role == "index" else native)
                data = []
                for i in range(size):
                    stamp = at - (i + 1) * x.MIN_MS
                    if stamp < first:
                        break
                    price = "101" if stamp == stop - x.MIN_MS else "100"
                    if size < 4 and t.changes == "mark":
                        price = "99"
                    volume = "12" if t.changes == "drift" else "10"
                    row = [str(stamp), "100", "102", "99", price]
                    if role == "ohlcv":
                        row.extend([volume, volume, "1000"])
                        if stamp == first and t.changes == "zero":
                            row[5:8] = ["0"] * 3
                        if stamp == first and t.changes == "unit":
                            row[6] = "0"
                    row.append("0" if t.changes == "final" else "1")
                    data.append(row)
                if t.changes == "gap" and size > 5:
                    del data[1]
                if t.changes == "duplicate" and size > 5:
                    data[1] = data[0]
                if t.changes == "pause":
                    (counter / "PAUSE").touch()
        return json.dumps(dict(code="0", data=data)).encode(), data

    monkeypatch.setattr(x.public, "read_page", page)
    pin = s.dg(binding)
    t.deliver = lambda second: x.deliver(
        root, binding, PREVIOUS, trusted=pin, veto=lambda: t.stop, second=second
    )
    t.read = lambda: study._Feeds(
        root, binding, dict(native=window["native"], previous_end=PREVIOUS), lambda: t.stop
    )
    return t


def test_distinct_acquisitions_and_no_http_replay(case, monkeypatch):
    t = case
    assert t.deliver(True) == "WAIT_SOURCE" and not t.calls
    assert t.deliver(False) == "PUBLISHED"
    with s.offline_copy(t.source, t.counter):
        with pytest.raises(study._Pending):
            t.read().get("execution", x.h._now().value)
    assert t.deliver(True) == "CORROBORATED"
    assert {"83", "100", "2", "3"} <= {p.get("limit") for _, p in t.calls}
    total = len(t.calls)
    assert t.deliver(False) == "PUBLISHED" and t.deliver(True) == "CORROBORATED"
    with s.offline_copy(t.source, t.counter):
        f = t.read()
        data, _ = f.get("execution", x.h._now().value)
        marks, _ = f.get("reference", x.h._now().value)
        assert f.pins["execution"]["captures"] == f.pins["reference"]["captures"]
        assert marks == {t.window["start"]: 100, t.window["end"]: 101}
        bars = study.frame_of(data)
        assert bars.index.equals(pd.date_range(t.window["start"], periods=120, freq="min"))
        assert bars.volatility_estimate.isna().sum() == 60 and bars.is_final.all()
        assert len(t.calls) == total
        target = t.counter / x._paths(t.window)[0]
        body = s.read_v1(target)
        body["pages"][1]["params"]["limit"] = "100"
        target.unlink()
        s.publish_v1(target, body)
        with pytest.raises(ValueError, match="EXTERNAL_RECEIPT"):
            f.get("reference", x.h._now().value)


@pytest.mark.parametrize(
    "reason", ["gap", "final", "anchor", "venue", "mark", "duplicate", "pause", "unit"]
)
def test_bad_public_input(case, reason):
    t = case
    t.changes = reason
    with pytest.raises(ValueError, match="EXTERNAL_|STUDY_ORIGIN"):
        t.deliver(False)
    assert not list(t.source.rglob("*.json")) and not list(t.counter.rglob("*.json"))


def test_independent_difference(case):
    t = case
    t.deliver(False)
    t.changes = "drift"
    with pytest.raises(ValueError, match="EXTERNAL_DISAGREEMENT"):
        t.deliver(True)
    assert not (t.counter / "execution").exists()
    assert not (t.counter / "reference").exists()


@pytest.mark.parametrize("reason", ["lost", "wrong", "stop", "early"])
def test_no_fallback(case, monkeypatch, reason):
    t = case
    if reason == "early":
        monkeypatch.setattr(x.h, "_now", lambda: pd.Timestamp(t.window["end"]))
        assert t.deliver(False) == "WAIT_CLOSE" and not t.calls
        return
    if reason == "wrong":
        t.plan["days"][PREVIOUS]["native"] = "OTHER-USDT-SWAP"
    elif reason == "stop":
        t.stop = True
    else:
        t.deliver(False)
        t.deliver(True)
        (t.counter / x._paths(t.window)[1]["execution"]).unlink()
    total = len(t.calls)
    with pytest.raises(ValueError, match="EXTERNAL_LOST|EXTERNAL_MANDATE|EXTERNAL_STOP"):
        t.deliver(True)
    assert len(t.calls) == total


def test_consume_only_requested_window(case, monkeypatch):
    from scripts.ops import offline_schedule_supply_v1 as supply
    from tests.learning import test_stunde_null_research_context_v1 as evidence
    from tests.learning import test_stunde_null_schedule_study_v1 as lab

    t = case
    origin = ctx._at(t.window["start"]) // ctx.NS - 120
    monkeypatch.setattr(evidence, "NOW", origin)

    def iso(seconds):
        return ctx._iso((origin + seconds) * ctx.NS)

    clock = [50]
    monkeypatch.setattr(x.h, "_now", lambda: pd.Timestamp(iso(clock[0])))
    (t.root / "source").mkdir(mode=0o700)
    m = dict(
        schema="s4_slot3_supply.v1",
        origin=study.custody._identity(t.root / "source"),
        study=t.plan,
        authority="NONE",
    )
    s.publish_v1(t.root / "source/manifest.json", m)

    def poll(second=False):
        return x.requested(t.root, trusted=s.dg(m), second=second, veto=lambda: False)

    assert poll() == {}
    labels = {
        k: dict(value=v, event=iso(5), known=iso(10))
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
    spec, _ = evidence.portfolio(t.window["native"])
    lab.publish(t.plan, t.window, "labels", iso(15), labels)
    lab.publish(t.plan, t.window, "forecast", iso(35), lab.prediction(iso(25)))
    lab.publish(t.plan, t.window, "protocol", iso(41), spec)
    parent = dict(
        previous_end=PREVIOUS,
        native=t.window["native"],
        result=s.dg("result"),
        primary=s.dg("primary"),
        roles=[dict(session=s.dg(i)) for i in ctx.SLOTS],
    )
    reader = supply._context(t.root, lambda: False, t.plan)
    key = s.dg("request")
    with s.offline_copy(t.source, t.counter):
        design, pin = reader(key, "design", parent)
        lock = ctx._freeze(parent, design, pin, x.h._now().value)
        assert poll() == {}
        assert reader(key, "observation", lock) is None
    assert poll() == {key: "WAIT_CLOSE"} and not t.calls
    clock[0] = 8000
    assert poll() == {key: "PUBLISHED"}
    clock[0] += 1
    assert poll(True) == {key: "CORROBORATED"}
    clock[0] += 1
    with s.offline_copy(t.source, t.counter):
        data, _ = t.read().get("execution", x.h._now().value - 1)
        assert len(data["rows"]) == 120
        # The market evidence cannot stand in for the missing incident log or accounts.
        assert reader(key, "observation", lock) is None
        assert not (t.root / f"witness/context/{key}/observation.json").exists()
    (t.root / f"source/context/{key}/design/accepted.json").unlink()
    total = len(t.calls)
    with pytest.raises((ValueError, RuntimeError)):
        poll()
    assert len(t.calls) == total


def test_no_mixed_pair(case):
    t = case
    ids = dict(t.plan["channels"], reference=s.dg("unbound"))
    k = str(ctx._at(PREVIOUS) - s.DAY)
    window = {k: dict(start=t.window["start"], end=t.window["end"])}
    with pytest.raises(ValueError, match="STUDY_PUBLIC_PAIR"):
        study.bind(
            t.root,
            dict(records=str(t.source), register=str(t.counter), channels=ids, windows=window),
            {k: dict(first_close="2023-10-04T00:01:00Z")},
        )


def test_original_grid_binds_both_captures(case, monkeypatch):
    from scripts.ops import offline_schedule_readiness_v1 as ready

    t = case
    assert t.deliver(False) == "PUBLISHED" and t.deliver(True) == "CORROBORATED"
    monkeypatch.setattr(x.public, "read_page", lambda *a: pytest.fail("transport"))
    with s.offline_copy(t.source, t.counter):
        f = t.read()
        f.get("execution", x.h._now().value)
        origins = dict(pins=f.pins, binding=s.dg(t.plan))
        grids = ready._grid_originals(t.plan, origins, lambda: None)
        assert len(grids) == 2 and len(grids[0]["ohlcv"]) == 120
        origins["pins"]["execution"]["captures"] = s.dg("tampered")
        with pytest.raises(ValueError, match="ORIGINAL_SEALS"):
            ready._grid_originals(t.plan, origins, lambda: None)


def test_confirmed_zero_is_a_minute(case):
    case.changes = "zero"
    assert case.deliver(False) == "PUBLISHED"
    assert case.deliver(True) == "CORROBORATED"
    with s.offline_copy(case.source, case.counter):
        f = case.read()
        f.get("execution", x.h._now().value)
