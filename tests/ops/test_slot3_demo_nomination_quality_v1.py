"""Offline-only checks of Demo inventory isolation and the genuine card liquidity policy."""

from decimal import Decimal
from types import SimpleNamespace
import hashlib
import json

import pytest

from scripts.ops import slot3_demo_market_capture_v1 as capture
from src.ops import slot3_demo_minimum_lot_v1 as lots

NOW = 1798286516
NATIVE = "BTC-USD_UM_XPERP-310328"


@pytest.fixture
def sample(monkeypatch):
    monkeypatch.setattr(lots, "time", lambda: NOW)
    terms = dict(
        native_id=NATIVE,
        tick_size="0.1",
        minimum_contracts="0.0001",
        lot_size="0.0001",
        contract_value="1",
        rule_type="xperp",
    )
    row = dict(instType="FUTURES", instFamily=NATIVE.rsplit("-", 1)[0], maxMktSz="100", groupId="1")
    policy = SimpleNamespace(
        per_entry_notional_limit=Decimal(25),
        per_slot_reserved_notional_limit=Decimal(25),
        per_slot_test_loss_limit=Decimal(2),
    )

    def history(period, count):
        return [
            [
                str((NOW // period - i) * period * 1000),
                "50000",
                "50100",
                "49900",
                str(50000 + i),
                "2",
                "2",
                "100000",
                "1",
            ]
            for i in range(1, count + 1)
        ]

    candles = history(60, 100)
    daily = history(86400, 30)
    book = dict(ts=str(NOW * 1000), bids=[["49999.9", "1"]], asks=[["50000.1", "1"]])
    mark = dict(instId=NATIVE, ts=str(NOW * 1000), markPx="50000")

    def get(path, params, private):
        assert private == path.startswith("/api/v5/account/")
        if path.endswith("trade-fee"):
            assert params["instFamily"] == row["instFamily"]
            data = [dict(feeGroup=[dict(groupId="1", taker="-0.0005")])]
        else:
            assert params["instId"] == NATIVE
            if path.endswith("candles"):
                data = {"1m": candles, "1Dutc": daily}[params["bar"]]
            else:
                data = [
                    {
                        "max-size": dict(instId=NATIVE, maxBuy="1", maxSell="1"),
                        "books": book,
                        "mark-price": mark,
                        "funding-rate": dict(
                            instId=NATIVE, maxFundingRate="0.01", minFundingRate="-0.01"
                        ),
                    }[path.split("/")[-1]]
                ]
        return dict(code="0", data=data)

    def run():
        return lots.inspect_minimum_lot_v1(terms=terms, row=row, get=get, policy=policy)

    return SimpleNamespace(**locals())


def test_spread_at_boundary_and_one_tick_over(sample):
    x = sample
    x.book.update(bids=[["49937.5", "1"]], asks=[["50062.5", "1"]])
    check = x.run()["selection_quality"]
    assert Decimal(check["spread_bps"]) == Decimal(check["spread_limit_bps"]) == 25
    assert check["native"] == NATIVE and check["authority"] == "NONE"
    assert check["traded_minutes"] == check["distinct_closes"] == 100
    x.book["asks"][0][0] = "50062.6"
    assert x.run() is None


@pytest.mark.parametrize(
    "case",
    [
        "no_volume",
        "unchanged",
        "unclosed_only",
        "gap",
        "duplicate",
        "stale_close",
        "future_close",
        "negative",
        "infinite",
        "stale_book",
        "future_mark",
        "foreign",
        "no_depth",
        "crossed",
        "slippage_buy",
        "slippage_sell",
        "inactive_daily",
        "adv_hole",
        "off_grid",
        "unconfirmed_latest",
    ],
)
def test_candidate_rejections(sample, case):
    x = sample
    if case in ("no_volume", "unclosed_only", "unchanged"):
        for row in x.candles:
            if case != "unchanged":
                row[5:8] = ["0"] * 3
            if case != "no_volume":
                row[4] = "49632.1"
        if case == "unclosed_only":
            x.candles.insert(0, [str(NOW // 60 * 60000), "1", "2", "1", "2", "1", "1", "2", "0"])
    elif case == "gap":
        x.candles[50][0] = str(int(x.candles[50][0]) - 1)
    elif case == "duplicate":
        x.candles[1] = x.candles[0]
    elif case in ("stale_close", "future_close"):
        for c in x.candles:
            c[0] = str(int(c[0]) + (60000 if case == "future_close" else -60000))
    elif case == "negative":
        x.candles[0][5] = "-1"
    elif case == "infinite":
        x.candles[5][7] = "Infinity"
    elif case == "stale_book":
        x.book["ts"] = str((NOW - 60) * 1000)
    elif case == "future_mark":
        x.mark["ts"] = str((NOW + 60) * 1000)
    elif case == "foreign":
        x.book["instId"] = "BTC-USD_UM_XPERP-310404"
    elif case == "no_depth":
        x.book["asks"] = []
    elif case == "crossed":
        x.book["bids"][0][0] = "50001"
    elif case == "slippage_buy":
        x.mark["markPx"] = "49000"
    elif case == "slippage_sell":
        x.mark["markPx"] = "51000"
    elif case == "inactive_daily":
        for row in x.daily:
            row[5:8] = ["0"] * 3
    elif case == "adv_hole":
        x.daily.pop()
    elif case == "off_grid":
        x.book["asks"][0][0] = "50000.11"
    elif case == "unconfirmed_latest":
        x.candles[0][-1] = "0"
    assert x.run() is None


def test_demo_inventory_and_economic_sources_are_testnet_only(monkeypatch):
    calls = []

    class Transport:
        def __init__(self, **options):
            assert options["execution_environment"] == "TESTNET" and "handle" not in options

        def _get_v1(self, **params):
            assert params["auth_required"] is False and params["require_exact_response_url"]
            assert params["get_cache_policy"] == capture.GET_CACHE_POLICY_DYNAMIC_REFRESH_REQUIRED
            calls.append(params["endpoint"])
            p = dict(code="0", data=[dict(instId=NATIVE)])
            b = json.dumps(p).encode()
            return SimpleNamespace(
                endpoint=calls[-1],
                payload=p,
                method="GET",
                http_status=200,
                auth_header_sent=False,
                historical_reuse=False,
                get_performed=True,
                venue_live_contact=True,
                error_class="",
                body_sha256=hashlib.sha256(b).hexdigest(),
            ), b

    monkeypatch.setattr(capture, "FullCoreProductiveReadOnlyGetTransportV1", Transport)
    inventory = capture.DemoInventory()
    for kind in ("FUTURES", "SWAP"):
        for path in (capture.ENDPOINT_PUBLIC_INSTRUMENTS, capture.ENDPOINT_PUBLIC_MARK_PRICE):
            assert (
                inventory.get(path=path, query=dict(instType=kind)).payload["data"][0]["instId"]
                == NATIVE
            )
    for path in (capture.MARK_ENDPOINT_PATH, capture.TICKER_ENDPOINT_PATH):
        code, data, _ = capture.demo_public_get(
            capture.REST_BASE + path + "?instId=" + NATIVE, 3, 2000
        )
        assert code == 200 and json.loads(data)["data"][0]["instId"] == NATIVE
    with pytest.raises(ValueError, match="INVENTORY_SCOPE"):
        inventory.get(path=capture.ENDPOINT_PUBLIC_INSTRUMENTS, query=dict(instType="FUTURES"))
    with pytest.raises(ValueError, match="ECONOMIC_SCOPE"):
        capture.demo_public_get(capture.REST_BASE + "/api/v5/account/positions", 3, 2000)
    assert len(calls) == 6


@pytest.mark.parametrize("demo", [False, True])
def test_capture_audit_enforces_exact_environment(tmp_path, monkeypatch, demo):
    import runpy
    import sys
    from src.experiments import canonical_experiment_identity_v1 as identity

    class Checked(Exception):
        pass

    def audit(hook):
        url = capture.REST_BASE + capture.ENDPOINT_PUBLIC_INSTRUMENTS + "?instType=FUTURES"
        headers = {"X-simulated-trading": "1"} if demo else {}
        hook("urllib.Request", (url, None, headers, "GET"))
        wrong = {} if demo else {"X-simulated-trading": "1"}
        with pytest.raises(AssertionError, match="ENVIRONMENT_MISMATCH"):
            hook("urllib.Request", (url, None, wrong, "GET"))
        with pytest.raises(AssertionError, match="NO_CREDENTIALS"):
            hook("urllib.Request", (url, None, {**headers, "Ok-Access-Key": "dummy"}, "GET"))
        raise Checked

    monkeypatch.setattr(
        identity,
        "inspect_code_provenance_v1",
        lambda _: SimpleNamespace(git_sha="a" * 40, working_tree_status="CLEAN"),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["capture", "--output-dir", str(tmp_path / "out"), "--expected-repository-sha", "a" * 40]
        + (["--slot3-demo"] if demo else []),
    )
    monkeypatch.setattr(sys, "addaudithook", audit)
    with pytest.raises(Checked):
        runpy.run_module("scripts.ops.capture_five_slot_entry_market_v1", run_name="__main__")
