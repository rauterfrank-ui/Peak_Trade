"""Synthetic one-slot depth replay. No connections, state or trading permission."""

from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal as D
import socket

import pytest

from src.backtest import stunde_null_ranked_v1 as r
from tests.backtest.test_stunde_null_cycle_v1 import case
from tests.backtest.test_stunde_null_series_v1 import PATH


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("offline only")

    for op in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, op, deny)


def _sample(tmp_path, sign=1, selected=None):
    z = r.cycle
    d = tmp_path / "d"
    pin = case(d, sign=sign, count=10)
    packet, _, _, b, _ = z.entry._prepare(d, pin)
    initial = packet["events"][0]
    start = z._event_ms(initial)
    pick = selected or dict(
        bound=dict(
            b.to_dict(),
            instrument_id="okx_eea:linear_perpetual:SIM:USDT:USDT:sim-usdt-swap",
            venue_native_id="SIM-USDT-SWAP",
        ),
        contract=dict(
            instId="SIM-USDT-SWAP",
            uly="SIM-USDT",
            instFamily="SIM-USDT",
            instType="SWAP",
            ctType="linear",
            ctValCcy="SIM",
            settleCcy="USDT",
            state="live",
            lotSz="0.1",
            minSz="0.1",
            maxMktSz="1000",
            tickSz="0.00001",
            ctVal="10",
            ctMult="1",
            expTime="",
        ),
        at_ms=start,
        until=datetime.fromtimestamp(start / 1000 + 60, timezone.utc).isoformat(),
        inputs=pin,
        revision=packet["repository_sha"],
    )
    c = r._Contract.parse(pick)
    t0 = pick["at_ms"]
    delta = (t0 // 60000 - start // 60000) * 60000
    t0 = start + delta + (60000 if start + delta < pick["at_ms"] else 0)
    delta = t0 - start
    day = t0 // 86400000 * 86400000
    adv = dict(
        instId=c.native,
        data=[
            [
                str(day - i * 86400000),
                "1",
                "1",
                "1",
                "1",
                "100000",
                str(100000 * c.contract_size),
                "100000",
                "1",
            ]
            for i in range(1, 31)
        ],
    )
    frames = []
    for j, delta_px in enumerate((PATH[:3] + [2] + PATH[4:]) * 3):
        e = deepcopy(initial)
        ts = t0 + j * 200
        utc = datetime.fromtimestamp(ts / 1000, timezone.utc).isoformat()
        px = D("0.11") + sign * D(delta_px) / 1000
        bid, ask = px - c.tick_size, px + c.tick_size
        e["mark_price_payload"]["data"][0].update(
            instId=c.native, instType=pick["contract"]["instType"], ts=str(ts), markPx=str(px)
        )
        e["index_tickers_payload"]["data"][0].update(instId=pick["contract"]["uly"], ts=str(ts))
        for key in ("mark_candles_payload", "candles_payload"):
            e[key]["instId"] = c.native
            for row in e[key]["data"]:
                row[0] = str(int(row[0]) + delta)
        e.update(
            mark_acquired_at_utc=utc,
            index_acquired_at_utc=utc,
            observed_unix=ts / 1000,
            cycle_id=z.digest_v1([pin, j]),
            bid_px=float(bid),
            ask_px=float(ask),
            book=dict(
                instId=c.native,
                ts=str(ts),
                received=ts / 1000,
                bids=[[str(bid), "10000"]],
                asks=[[str(ask), "10000"]],
            ),
            fx=dict(instId="USDC-" + c.quote, idxPx="1.001", received=ts / 1000, ts=str(ts)),
            tier=dict(
                instFamily=pick["contract"]["instFamily"],
                tier="1",
                maxSz="1000",
                as_of_ms=pick["at_ms"],
            ),
            funding=dict(
                instId=c.native,
                ts=str(ts),
                minFundingRate="-0.002",
                maxFundingRate="0.002",
                fundingRate="0.0001",
                fundingTime=str(t0 + 60000),
            ),
        )
        frames.append(e)
    return pick, dict(
        at_ms=pick["at_ms"],
        native=c.native,
        adv=adv,
        frames=frames,
        settlement=dict(instId=c.native, at_ms=t0 + 60000, next_ms=t0 + 120000, rate="0.0001"),
    )


@pytest.mark.parametrize("sign", [1, -1])
def test_native_cycles(tmp_path, sign):
    pick, tape = _sample(tmp_path, sign)
    out = r._run_selected(pick, tape, r.digest(tape))
    body = out["body"]
    assert out["sha256"] == r.digest(body)
    assert body["status"] == "END_FLAT" and len(body["completed"]) == 3
    assert body["submission_effect"] == body["runtime_authorization_effect"] == "NONE"
    assert body["initial_usdc"] == "25" and D(body["settled_usdc"]) < 25
    cash = D(25)
    for step, first, last in zip(body["completed"], body["fills"][::2], body["fills"][1::2]):
        assert first["side"] == ("BUY" if sign == 1 else "SELL")
        assert D(first["turnover"]) / D(first["fx"]) <= min(D(25), cash)
        assert D(first["quantity"]) % D("0.1") == 0 and first["quantity"] == last["quantity"]
        assert D(first["fee"]) == D(first["turnover"]) * D("0.0005")
        result = step["result"]
        assert D(result["before_usdc"]) == cash
        cash = D(result["after_usdc"])
    assert D(body["settled_usdc"]) == cash


def test_next_fill_cannot_overspend(tmp_path):
    p, t = _sample(tmp_path)
    e = t["frames"][3]
    e["fx"]["idxPx"] = "0.9"
    with pytest.raises(ValueError, match="next fill exceeds capital"):
        r._run_selected(p, t, r.digest(t))


@pytest.mark.parametrize(
    "reason",
    ["book", "fx", "future", "expired", "empty", "tier", "adv", "lot", "foreign", "funding"],
)
def test_missing_or_unusable_inputs(tmp_path, reason):
    p, t = _sample(tmp_path)
    e = t["frames"][2]
    if reason == "book":
        e["book"]["instId"] = "OTHER"
    elif reason == "fx":
        e["fx"]["instId"] = "USDC-USD"
    elif reason == "future":
        e["fx"]["received"] += 10
    elif reason == "expired":
        p["until"] = e["mark_acquired_at_utc"]
    elif reason == "empty":
        e["book"]["bids"] = []
    elif reason == "tier":
        e["tier"]["as_of_ms"] += 1
    elif reason == "adv":
        t["adv"]["data"].pop()
    elif reason == "lot":
        p["contract"]["minSz"] = "0.15"
    elif reason == "foreign":
        e["candles_payload"]["instId"] = "OTHER"
    elif reason == "funding":
        e["funding"]["ts"] = str(int(e["funding"]["ts"]) - 180001)
    with pytest.raises(ValueError):
        r._run_selected(p, t, r.digest(t))


def test_pins_and_ambient_capture(tmp_path, monkeypatch):
    (tmp_path / "tape.json.gz").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="archive hash"):
        r.run_ranked_series_v1(tmp_path, {}, tape_sha256="0" * 64)
    with pytest.raises(ValueError, match="selection pins"):
        r.selection_v1(tmp_path, {}, at_ms=0)
    monkeypatch.setattr(r.entry, "current_capture_binding_v0", lambda: object())
    with pytest.raises(ValueError, match="ambient"):
        r.selection_v1(tmp_path, {}, at_ms=0)


def test_no_automatic_increase(tmp_path, monkeypatch):
    policy = r._offline()
    monkeypatch.setattr(
        r, "load_entry_budget_policy_v1", lambda: r.replace(policy, per_entry_notional_limit=D(26))
    )
    with pytest.raises(ValueError, match="25 USDC policy"):
        r._offline()


def test_indicative_ceiling_is_not_execution(tmp_path):
    pick, tape = _sample(tmp_path)
    pick["mark"] = tape["frames"][0]["mark_price_payload"]["data"][0]
    prev = pick["at_ms"] // 60000 * 60000 - 60000
    data = {
        "code": "0",
        "data": [[str(prev), "", "", "", "0.99", "1"], [str(prev + 60000), "", "", "", "2", "1"]],
    }
    report = r.indicative_limit_v1(pick, pair="USDC-USDT", candles=data)
    assert not report["executable"] and report["fx"] == "0.99" and D(report["ceiling"]) == D("22.5")
    data["data"][0][-1] = "0"
    with pytest.raises(ValueError, match="final FX"):
        r.indicative_limit_v1(pick, pair="USDC-USDT", candles=data)


def test_wins_never_raise_the_limit(tmp_path):
    p, t = _sample(tmp_path)
    lane = r._Lane(p, t["adv"])
    lane.settle(dict(model_net="3"), [dict(fx="1")])
    assert lane.cash == 28 and lane.cap == 25
    with pytest.raises(ValueError, match="funding"):
        lane.settle(dict(model_net=None), [])


def _capture(root, leader):
    from dataclasses import asdict
    from tests.ops import test_productive_futures_ranking_producer_v1 as seed

    end = seed.OBSERVED_UNIX
    stamp = datetime.fromtimestamp(end, timezone.utc).isoformat()
    names = [s + "-USDT-SWAP" for s in ("ALPHA", "BETA")]
    raw = seed._payload(
        [
            seed._perp(
                n, base=n.split("-")[0], ct_val_ccy=n.split("-")[0], ctMult="1", maxMktSz="1000"
            )
            for n in names
        ]
    )
    marks = seed._marks(*names)
    bundles = {}
    for row in marks["data"]:
        n = row["instId"]
        row["ts"] = str(int(end * 1000))
        scale = 5 if leader == n else 1
        series = tuple(
            r.Mark(
                venue_native_id=n,
                ts_ms=str(int(end // 60 - i) * 60000),
                mark_px=str(100 + scale * (i % 2)),
                confirm="1",
                receive_or_capture_timestamp=stamp,
            )
            for i in range(1, 62)
        )
        quote = r.Tick(
            venue_native_id=n,
            bid_px="100",
            ask_px="101",
            ticker_event_timestamp=row["ts"],
            capture_or_receive_timestamp=stamp,
        )
        bundles[n] = r.Bundle(venue_native_id=n, marks=series, ticker=quote)
    rev = seed.REPO_SHA
    event = stamp
    kind = "okx_eea_public_instruments"
    old = r.produce_governed_futures_universe_v1(
        source_payload=raw,
        mark_price_payload=marks,
        repository_sha=rev,
        producer_observed_at_unix=end,
        source_event_time=event,
        source_kind=kind,
    ).snapshot.to_dict()
    features = r.build_cap22_feature_production_snapshot_for_cap21_universe_only_v1(
        universe_snapshot=old,
        public_md_source=r.Source(bundles),
        collection_started_at_unix=end,
        collection_completed_at_unix=end,
    ).to_dict()
    rank = r.produce_productive_futures_ranking_v1(
        universe_snapshot=old,
        feature_production_snapshot=features,
        repository_sha=rev,
        producer_observed_at_unix=end,
    ).snapshot.to_dict()
    cap = dict(
        revision=rev,
        final_observed_unix=end,
        final_cap21_round=2,
        private_gets=0,
        orders_sent=0,
        permits_created=0,
        final_cap21_native_ids=names,
        started_at_utc=stamp,
    )
    a = dict(
        instruments_payload=raw, mark_price_payload=marks, source_kind=kind, source_event_time=event
    )
    pins = {}
    for name, obj in zip(
        r.FILES,
        [cap, a, old, {k: asdict(v) for k, v in bundles.items()}, features, rank],
        strict=True,
    ):
        data = r.json.dumps(obj).encode()
        if name.endswith(".gz"):
            data = r.gzip.compress(data)
        (root / name).parent.mkdir(exist_ok=True, parents=True)
        (root / name).write_bytes(data)
        pins[name] = r.sha256(data).hexdigest()
    return pins, int(end * 1000)


@pytest.mark.parametrize("leader", ["ALPHA-USDT-SWAP", "BETA-USDT-SWAP"])
def test_ranking_follows_market_without_manual_symbol(tmp_path, leader):
    pins, t = _capture(tmp_path, leader)
    result = r.selection_v1(tmp_path, pins, at_ms=t)
    assert result["bound"]["venue_native_id"] == leader
    with pytest.raises(ValueError, match="future ranking"):
        r.selection_v1(tmp_path, pins, at_ms=t - 1)
    with pytest.raises(ValueError, match="selection unavailable"):
        r.selection_v1(tmp_path, pins, at_ms=t + 3600000)
    rank = tmp_path / r.FILES[-1]
    rank.write_bytes(b"{}")
    pins[r.FILES[-1]] = r.sha256(rank.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="ranking mismatch"):
        r.selection_v1(tmp_path, pins, at_ms=t)


def test_no_fill_with_old_book(tmp_path):
    p, t = _sample(tmp_path)
    t["frames"][3]["book"] = t["frames"][2]["book"]
    with pytest.raises(ValueError, match="book not after decision"):
        r._run_selected(p, t, r.digest(t))


def test_accounting_uses_turnover_for_multilevel_fill(tmp_path):
    p, t = _sample(tmp_path)
    t["frames"][3]["book"]["asks"] = [["0.11201", "0.1"], ["0.11202", "1000"]]
    result = r._run_selected(p, t, r.digest(t))["body"]
    a, b = result["fills"][:2]
    assert D(a["turnover"]) == 10 * (
        D("0.11201") * D("0.1") + D("0.11202") * (D(a["quantity"]) - D("0.1"))
    )
    assert D(result["completed"][0]["result"]["model_net"]) == D(b["turnover"]) - D(
        a["turnover"]
    ) - D(a["fee"]) - D(b["fee"])


def test_funding_charged_once(tmp_path):
    p, t = _sample(tmp_path)
    at = t["at_ms"] + 800
    t["settlement"]["at_ms"] = at
    for e in t["frames"]:
        e["funding"]["fundingTime"] = str(
            at if r.cycle._event_ms(e) < at else t["settlement"]["next_ms"]
        )
    body = r._run_selected(p, t, r.digest(t))["body"]
    assert [D(x["result"]["funding"]) < 0 for x in body["completed"]] == [True, False, False]
