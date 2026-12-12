"""Offline ETH mark window. Only transport, source revision and clock are fixtures."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from scripts.ops import scheduled_eth_mark_window_v1 as runner
from scripts.ops import eth_mark_pilot_units_v1 as units
from src.experiments import eth_mark_opening_reference_v1 as opening

START = datetime(2026, 12, 10, 16, 23, tzinfo=timezone.utc)
WINDOW = "eth-mark-20261210T1623Z"
REV = "a" * 40


def candles(high, *, volume=False):
    rows = []
    for i in range(110):
        price = str(100 + (i % 2 if high else 0))
        stamp = START - timedelta(minutes=i + 2)
        rows.append(
            [
                str(int(stamp.timestamp() * 1000)),
                *([price] * 4),
                *(["10"] * 3 if volume else []),
                "1",
            ]
        )
    return json.dumps(dict(code="0", data=rows))


@pytest.mark.parametrize("high", [True, False])
def test_opening_through_regular_handoff(tmp_path, monkeypatch, high):
    feed = runner.feed
    plan = dict(feed.plan_for(WINDOW, REV, 32), forecast_rule=runner.forecasts.RULE)
    root = tmp_path / runner.digest_v1(WINDOW)

    class Prestart(datetime):
        @classmethod
        def now(cls, tz):
            return START - timedelta(seconds=15)

    with monkeypatch.context() as m:
        m.setattr(opening, "datetime", Prestart)
        m.setattr(opening.subprocess, "check_output", lambda *a, **k: candles(high))
        opening.prepare(root, plan)
    plan = runner.read_v1(root / "plan.json")
    acquired = START + timedelta(seconds=2)
    ticker = dict(
        instId=feed.INSTRUMENT,
        bidPx="99.99",
        askPx="100.01",
        vol24h="100",
        oi="1",
        fundingRate="0.0001",
        idxPx="100",
    )

    def context():
        return {
            key: dict(
                url=url,
                received=acquired.isoformat(),
                raw=candles(True, volume=key == "candles")
                if key in ("marks", "candles")
                else json.dumps(
                    dict(
                        code="0",
                        data=[
                            dict(ticker, instId="ETH-USDT" if key == "index" else feed.INSTRUMENT)
                        ],
                    )
                ),
            )
            for key, url in feed.URLS.items()
        }

    def frames(count, observer):
        rows = []
        for i in range(count):
            at = acquired + timedelta(milliseconds=400 * i)
            data = dict(
                instId=feed.INSTRUMENT,
                instType="SWAP",
                markPx="100",
                ts=str(int(at.timestamp() * 1000)),
            )
            msg = dict(arg=dict(channel=feed.CHANNEL, instId=feed.INSTRUMENT), data=[data])
            row = dict(utc=at.isoformat(), mono=str(1 + i * 400000000), raw=json.dumps(msg))
            observer(i, row)
            rows.append(row)
        return rows

    monkeypatch.setattr(feed, "now", lambda: START.isoformat())
    monkeypatch.setattr(feed, "context_for_attempt", context)
    monkeypatch.setattr(feed, "capture_rows", frames)
    feed.run(tmp_path, plan, 0, archive_core=True)
    prov = SimpleNamespace(git_sha=REV, working_tree_status="CLEAN", dirty_paths_digest=None)
    eid = runner.handoff(tmp_path, plan, prov)
    assert runner.handoff(tmp_path, plan, prov) == eid
    intake = runner.read_v1(tmp_path / "sl08" / eid / "intake.json")
    unit, proof = units.bind(tmp_path, WINDOW, REV)
    assert unit.regime == "unstratified"
    path = tmp_path / "sl11" / eid / "opening.json"
    if high:
        out = runner.read_v1(path)
        assert out["sl08_intake"] == proof["sl08"]
        assert out["meta"]["input_lineage"]["opening_observations"] == [
            dict(
                experiment_id=eid,
                regime="high_vol",
                as_of=START.isoformat(),
                reference_digest=intake["opening_reference_digest"],
            )
        ]
        assert intake["opening_status"] == "HIGH_VOL_AT_START"
    else:
        assert intake["opening_status"] == "OBSERVED_REGIME_OTHER"
        assert not path.exists()
    seal = root / "opening-seal.json"
    body = runner.read_v1(seal)
    original_read = opening.read_v1
    monkeypatch.setattr(
        opening,
        "read_v1",
        lambda path: (
            dict(body, persisted=START.isoformat()) if path == seal else original_read(path)
        ),
    )
    with pytest.raises(ValueError, match="time or window"):
        units.bind(tmp_path, WINDOW, REV)
