"""Public quote replay against a previously frozen rotating instrument."""

import json
import pytest
from src.experiments import scheduled_spread_gap_v1 as gap


def plan():
    native = "INIT-USDT-SWAP"
    return dict(
        scheduled_contract=gap.contract_v1(
            "okx_eea:linear_perpetual:INIT:USDT:USDT:init-usdt-swap", native, "SWAP"
        ),
        source=gap.quote.ticker_url(native, "SWAP"),
        metric=gap.quote.METRIC,
        registered="1970-01-01T00:00:01Z",
    )


def response(stamp, native="INIT-USDT-SWAP"):
    return json.dumps(
        dict(
            code="0",
            data=[dict(instId=native, instType="SWAP", ts=str(stamp), bidPx="99.9", askPx="100.1")],
        )
    )


def test_stale_then_first_fresh(monkeypatch):
    replies = iter([response(1000), response(1001)])
    monkeypatch.setattr(gap.public, "_now", lambda: "1970-01-01T00:00:02Z")
    monkeypatch.setattr(gap.time, "sleep", lambda s: None)

    def fetch(native, kind):
        assert (native, kind) == ("INIT-USDT-SWAP", "SWAP")
        return next(replies)

    monkeypatch.setattr(gap.public, "_fetch_quote", fetch)
    assert gap.quote.observed_bps(gap._observe(plan())) == 10


@pytest.mark.parametrize("body", [response(1001, "ETH-USDT-SWAP"), response(2001)])
def test_rotation_or_future_cannot_replace_observation(monkeypatch, body):
    monkeypatch.setattr(gap.public, "_now", lambda: "1970-01-01T00:00:02Z")
    monkeypatch.setattr(gap.public, "_fetch_quote", lambda *_: body)
    with pytest.raises(ValueError, match="INSTRUMENT_MISMATCH|REGISTERED_MINUTE"):
        gap._observe(plan())


def test_expiry_never_rearms(monkeypatch):
    monkeypatch.setattr(gap.public, "_fetch_quote", lambda *_: pytest.fail("expired plan"))
    with pytest.raises(ValueError, match="EXPIRED"):
        gap._observe(plan())


@pytest.mark.parametrize("native", ["BTC-USDT-SWAP", "INIT-USDT-SWAP&x=1", "INIT-USDT-310919"])
def test_wrong_canonical_contract(native):
    with pytest.raises(ValueError):
        gap.contract_v1(plan()["scheduled_contract"]["instrument"], native, "SWAP")
