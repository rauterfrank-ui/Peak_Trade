"""Delivery entry through the real owners with offline market, account and HTTP fixtures."""

from dataclasses import replace
from datetime import datetime
from decimal import Decimal
import json
from types import SimpleNamespace
import pytest

from tests.ops.test_btc_demo_entry_submit_v1 import (
    entry_send,
    send_btc_demo_entry_fixture_v1,
    no_network,
)
from tests.ops.test_slot3_demo_ranked_binding_v1 import prepared
from tests.ops import test_btc_demo_offline_trading_host_v1 as btc
from tests.ops import test_current_usdc_xperp_financial_admission_v1 as financial
from tests.ops.test_inspect_btc_demo_account_v1 import Response
from tests.ops._current_post_safety_fixture_v1 import synthetic_active_post_safety_v1
from src.ops import btc_demo_lane3_v2 as demo
from src.ops.btc_demo_runtime_v1 import configured_demo_bound_v1
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest
from src.ops.portfolio_capital_reservation_budget_v1.slot_loss_budget_v1 import (
    SlotCapitalAllocationV1,
)


def delivery_contract(native):
    return dict(
        financial.instrument(),
        instId=native,
        instFamily="BTC-USD_UM",
        uly="BTC-USD",
        expTime="1806048000000",
        ruleType="normal",
        ctVal="0.0001",
        lotSz="0.1",
        minSz="0.1",
        tickSz="0.1",
    )


@pytest.fixture(params=[1, -1], ids=["long", "short"])
def demo_entry(prepared, tmp_path, monkeypatch, request):
    account = btc.budget_fixture.ACCOUNT
    prepared["account_identity"] = account
    pin = prepared["fixed_pin"]
    prepared["session_id"] = "btc-offline-join"
    pin["receipt"]["session"] = prepared["session_id"]
    pin["receipt"]["account"] = account
    pin["receipt_digest"] = digest(pin["receipt"])
    bound = configured_demo_bound_v1(prepared)
    native = bound.venue_native_id
    row = delivery_contract(native)
    yield from ranked_entry_case(tmp_path, monkeypatch, request.param, prepared, row, 64000, 600)


def ranked_entry_case(tmp_path, monkeypatch, direction, config, row, price, price_step):
    account = config["account_identity"]
    bound = configured_demo_bound_v1(config)
    native = bound.venue_native_id
    periodic = row["ruleType"] == "xperp"
    monkeypatch.setattr(btc.budget_fixture, "ACCOUNT", account)
    monkeypatch.setattr(financial, "ACCOUNT", account)
    host, candles, admission, _ = btc.setup_host(
        tmp_path,
        monkeypatch,
        direction,
        policy=replace(
            financial.policy(),
            allowed_slot_ids=("LANE_3",),
            aggregate_reserved_notional_limit=Decimal(25),
        ),
        execution_environment="TESTNET",
        allocation=SlotCapitalAllocationV1(account, "offline-delivery", (("LANE_3", Decimal(25)),)),
        selected_bound=bound,
        demo_contract=row,
        reference_price=price,
        session_id=config["session_id"],
    )
    try:
        for i in range(8):
            obs = btc.observation(candles, 2 + 2 * i, price + direction * price_step * i)
            obs.mark_price_payload["data"][0]["instId"] = native
            obs.mark_price_payload["data"][0].pop("idxPx")
            obs = replace(
                obs,
                cycle_id=host.writer_session_id + ":market:" + str(i),
                funding_rate=0.0001 if periodic else 0.0,
                # These two simulated responses are sampled in the same tick.
                index_acquired_at_utc=obs.mark_acquired_at_utc,
                index_tickers_payload=dict(
                    code="0",
                    data=[
                        dict(
                            instId=native.split("-")[0] + "-USD",
                            ts=obs.mark_price_payload["data"][0]["ts"],
                            idxPx=str(price + direction * price_step * i),
                        )
                    ],
                ),
            )
            entry = host.prepare_entry_v1(observation=obs, reconciliation=admission)
            if entry.status == "ENTRY_DECIDED":
                break
        assert entry.status == "ENTRY_DECIDED", entry.status
        host._offline_fixture_candles = candles
        _, args, _ = financial.prepare(
            tmp_path,
            monkeypatch,
            slot="LANE_3",
            host_context=(host.budget, None),
            slot_entry=(bound, entry.cycle, row),
            fixture_transport="OKX_EEA_TESTNET_OFFLINE_FIXTURE",
        )
        inj = args["injected"]
        raw = json.loads(inj.opening_cost_observation.sources_json)
        raw.update(json.loads(inj.native_initial_margin_observation.sources_json))
        payloads = {k: v["payload"] for k, v in raw.items()}
        payloads["fees"]["data"][0]["feeGroup"][0]["groupId"] = row["groupId"]
        if periodic:
            payloads["funding"] = json.loads(inj.funding_cost_observation.source_json)["payload"]
        for side in ("bids", "asks"):
            payloads["book"]["data"][0][side][1][1] = "100"
        payloads.update(positions=dict(code="0", data=[]), pending=dict(code="0", data=[]))
        instant = datetime.fromisoformat(
            entry.cycle.replay.intermediate.market_context.decision_time.replace("Z", "+00:00")
        )

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return instant if tz is None else instant.astimezone(tz)

        monkeypatch.setattr(demo, "datetime", Clock)
        queries = demo.demo_pretrade_queries_v1(bound)
        assert ("funding" in queries) == periodic

        class Venue:
            def open(self, req, timeout):
                assert req.method == "GET" and req.get_header("X-simulated-trading") == "1"
                (name,) = [
                    name
                    for name, (path, q) in queries.items()
                    if req.selector == path + ("?" + demo.urlencode(q) if q else "")
                ]
                return Response(req.full_url, payloads[name]["data"])

        monkeypatch.setattr(demo, "build_opener", lambda *_: Venue())
        reads = demo.OkxEeaDemoReadsV1(
            secret_reference=demo._DEMO.secret_reference,
            sign_get=lambda url: {k: "offline" for k in demo._AUTH_FIELDS},
            bound=bound,
        )
        yield host, entry, reads, financial.raw_input(args), instant, payloads
    finally:
        host.budget.owner.close()


def test_delivery_submit(entry_send):
    case = entry_send
    send_btc_demo_entry_fixture_v1(case, "ack")
    assert case.calls[0]["instId"] == "BTC-USD_UM-270326"
    owner = case.host.budget.owner
    sizing = owner._sizing_bindings[case.rid]
    funding = json.loads(sizing.funding_cost_binding.receipt_json)
    assert funding["upcoming_funding_time_ms"] is None
    assert funding["contract_expiry_ms"] == 1806048000000
    assert Decimal(funding["funding_allowance_usdc"]) == 0
    assert Decimal(sizing.applied_input.instrument.contract_multiplier) == Decimal("0.0001")
    assert sizing.applied_input.instrument.lot_size == Decimal("0.1")
    assert (
        json.loads(sizing.monetary_source.contract_settlement_sources_json)["instruments"][
            "auth_header_sent"
        ]
        is True
    )
    post = json.loads((case.context.store_root_v1() / "post-result.json").read_bytes())
    assert post["classification"]["classification"] == "ACKNOWLEDGED"
    assert post["classification"]["fill_observed"] is False


@pytest.mark.parametrize(
    "change",
    [{"settleCcy": "USD"}, {"ruleType": "xperp"}, {"ctMult": "10"}, {"expTime": "1806134400000"}],
)
def test_delivery_proof_rejects_other_terms(change):
    from src.ops.slot3_demo_dated_future_v1 import delivery_expiry_v1

    native = "BTC-USD_UM-270326"
    with pytest.raises(ValueError, match="DELIVERY_CONTRACT_REQUIRED"):
        delivery_expiry_v1(
            dict(delivery_contract(native), **change), native, "2026-12-06T01:58:28Z"
        )


@pytest.mark.parametrize("private", [True, False])
def test_market_funding_applicability_uses_private_contract(prepared, private):
    from urllib.parse import urlsplit
    from src.ops.btc_demo_runtime_v1 import BtcDemoRuntimeV1

    bound = configured_demo_bound_v1(prepared)
    stamp = "2026-12-06T01:58:28+00:00"
    seen = []

    class RecordedGet:
        def get(self, *, endpoint, auth_required, **kwargs):
            path = urlsplit(endpoint).path
            seen.append(path)
            native = bound.venue_native_id
            data = [dict(instId=native)]
            if path == "/api/v5/account/instruments":
                assert auth_required
                data = [delivery_contract(native)]
            elif path.endswith("mark-price-candles"):
                data = []
            elif path.endswith("/ticker"):
                data = [dict(instId=native, bidPx="43000", askPx="43001", vol24h="100")]
            elif path.endswith("/open-interest"):
                data = [dict(instId=native, oi="100")]
            assert not path.endswith("/funding-rate")
            return SimpleNamespace(
                payload=dict(code="0", data=data),
                http_status=200,
                get_performed=True,
                error_class="",
                auth_header_sent=auth_required and private,
                historical_reuse=False,
                acquired_at_utc=stamp,
            )

    rt = SimpleNamespace(
        config=prepared,
        bound=bound,
        transport=RecordedGet(),
        clock=lambda: datetime.fromisoformat(stamp).timestamp(),
        _g17_final_window=digest([]),
        portfolio=None,
    )
    if private:
        observation, sources = BtcDemoRuntimeV1._market_v1(rt)
        assert observation.funding_rate == 0 and "delivery_contract" in sources
        assert "/api/v5/account/instruments" in seen
    else:
        with pytest.raises(ValueError, match="PRIVATE_DELIVERY_SOURCE_REQUIRED"):
            BtcDemoRuntimeV1._market_v1(rt)
