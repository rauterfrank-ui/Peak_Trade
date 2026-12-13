"""Bounded original Demo runtime with a signed HTTP venue fixture only."""

from base64 import b64encode
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hmac
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from src.ops import btc_demo_lane3_v2 as demo
from src.ops.btc_demo_bounded_host_v1 import BtcDemoHostStartV1, run_btc_demo_bounded_host_v1
from src.ops.btc_demo_runtime_v1 import BtcDemoRuntimeV1
from src.ops.full_core_live_path_composition_root_v1 import (
    productive_read_only_get_transport_v1 as wire,
    pretrade_acquisition_v1 as clock_owner,
    external_effect_permit_durable_consume_v1 as durable,
)
from src.ops.full_core_live_path_composition_root_v1.checkout_independent_credential_okx_venue_auth_headers_v1 import (
    bind_already_held_k1_venue_auth_session_v1,
    release_k1_venue_auth_session_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import digest
from tests.ops.test_btc_demo_entry_reservation_v1 import demo_entry as demo_entry
from tests.ops.test_closing_execution_cost_provision_v1 import no_network as no_network
from src.ops.btc_demo_kill_switch_v1 import slot3_demo_gate_v1, write_demo_gate_v1
from tests.ops._current_post_safety_fixture_v1 import (
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
)
from tests.ops.test_current_productive_actual_venue_post_with_fresh_envelope_bound_single_use_permit_v1 import (
    MockCurrentProductive29PIntegrityBackendV1,
)


class DemoVenue:
    def __init__(self, case, direction):
        host, _, _, _, instant, payloads = case
        self.payloads = payloads
        self.clock = instant.timestamp()
        self.start = self.clock
        self.direction = direction
        self.native = host.budget.bound.venue_native_id
        self.initial_mark = self.mark = Decimal("64000")
        self.tick = Decimal(payloads["instruments"]["data"][0]["tickSz"])
        self.lot = Decimal(payloads["instruments"]["data"][0]["lotSz"])
        self.position = None
        self.orders = []
        self.fills = []
        self.histories = []
        self.calls = []
        self.post_count = 0
        self.net_count = 0
        self.timeout_posts = set()

    def now(self):
        return datetime.fromtimestamp(self.clock, timezone.utc)

    def candles(self, mark=False):
        end = int(self.clock) // 60 * 60000 - 60000
        original_end = int(self.start) // 60 * 60000 - 60000
        closes = [
            self.initial_mark
            * (
                1
                + Decimal(self.direction)
                * Decimal((end - (99 - i) * 60000 - original_end) // 60000)
                * Decimal("0.002")
            )
            for i in range(100)
        ]
        rows = [
            [str(end - (99 - i) * 60000), *(str(p),) * 4, "5", "5", "5", "1"]
            for i, p in enumerate(closes)
        ]
        return [row[:5] + [row[8]] for row in reversed(rows)] if mark else list(reversed(rows))

    def response(self, path, query):
        if path.endswith("/config"):
            return deepcopy(self.payloads["account"]["data"])
        if path.endswith("/balance"):
            return deepcopy(self.payloads["balance"]["data"])
        if path.endswith("/account/instruments"):
            return deepcopy(self.payloads["instruments"]["data"])
        if path.endswith("/position-tiers"):
            return [
                dict(
                    instFamily=self.native.rsplit("-", 1)[0],
                    tier="1",
                    maxSz="1000",
                    imr="0.1",
                    mmr="0.05",
                    maxLever="10",
                )
            ]
        if path.endswith("/public/instruments"):
            return [
                dict(
                    self.payloads["instruments"]["data"][0],
                    settleCcy="USD",
                    quoteCcy="USD",
                    upcChg=[],
                    maxMktSz="1000",
                    maxLmtSz="1000",
                )
            ]
        if path.endswith("/leverage-info"):
            return deepcopy(self.payloads["leverage"]["data"])
        if path.endswith("/max-size"):
            return [dict(instId=self.native, maxBuy="1000", maxSell="1000")]
        if path.endswith("/trade-fee"):
            rows = deepcopy(self.payloads["fees"]["data"])
            rows[0]["ts"] = str(int(self.clock * 1000))
            return rows
        if path.endswith("/books"):
            return [
                dict(
                    ts=str(int(self.clock * 1000)),
                    asks=[
                        [str(self.mark + self.tick), str(2 * self.lot)],
                        [str(self.mark + (2 * self.tick)), "1000"],
                    ],
                    bids=[
                        [str(self.mark - self.tick), str(2 * self.lot)],
                        [str(self.mark - (2 * self.tick)), "1000"],
                    ],
                )
            ]
        if path.endswith("/history-mark-price-candles"):
            return self.candles(mark=True)
        if path.endswith("/candles"):
            if query.get("bar") == ["1Dutc"]:
                terms = self.payloads["instruments"]["data"][0]
                base = Decimal("10000") * Decimal(terms["ctVal"]) * Decimal(terms["ctMult"])
                day = 86_400_000
                midnight = int(self.clock * 1000) // day * day
                return [
                    [
                        str(midnight - offset * day),
                        *(str(self.mark),) * 4,
                        "10000",
                        str(base),
                        str(base * self.mark),
                        "1",
                    ]
                    for offset in range(1, int(query["limit"][0]))
                ]
            return self.candles()
        if path.endswith("/mark-price"):
            return [
                dict(
                    instId=self.native,
                    markPx=str(self.mark),
                    idxPx=str(self.mark),
                    ts=str(int(self.clock * 1000)),
                )
            ]
        if path.endswith("/index-tickers"):
            native = query["instId"][0]
            return [
                dict(
                    instId=native,
                    idxPx="1" if native == "USDC-USD" else str(self.mark),
                    ts=str(int(self.clock * 1000)),
                )
            ]
        if path.endswith("/ticker"):
            return [
                dict(
                    instId=self.native,
                    bidPx=str(self.mark - self.tick),
                    askPx=str(self.mark + self.tick),
                    vol24h="100",
                    volCcy24h="100",
                    ts=str(int(self.clock * 1000)),
                )
            ]
        if path.endswith("/open-interest"):
            return [dict(instId=self.native, oi="200", oiCcy="200", ts=str(int(self.clock * 1000)))]
        if path.endswith("/funding-rate-history"):
            return [
                dict(
                    instId=self.native,
                    instType="FUTURES",
                    realizedRate="0.0001",
                    fundingTime=str((int(self.clock) // 3600) * 3600000),
                )
            ]
        if path.endswith("/funding-rate"):
            rows = deepcopy(self.payloads["funding"]["data"])
            rows[0].update(
                ts=str(int(self.clock * 1000)),
                fundingTime=str((int(self.clock) // 3600 + 1) * 3600000),
                nextFundingTime=str((int(self.clock) // 3600 + 2) * 3600000),
            )
            return rows
        if path.endswith("/positions"):
            return [] if self.position is None else [dict(self.position)]
        if path.endswith("/positions-history"):
            return [deepcopy(row) for row in self.histories if row["posId"] == query["posId"][0]]
        if (
            path.endswith("/orders-pending")
            or path.endswith("/orders-algo-pending")
            or "/tradingBot/" in path
        ):
            return []
        if "after" in query:
            return []
        if path.endswith("/order"):
            return [deepcopy(row) for row in self.orders if row["clOrdId"] == query["clOrdId"][0]]
        if path.endswith("/orders-history"):
            return list(reversed(deepcopy(self.orders)))
        if path.endswith("/fills"):
            return list(reversed(deepcopy(self.fills)))
        raise AssertionError((path, query))

    def submit(self, body):
        self.post_count += 1
        socket = int(self.clock * 1000)
        old = self.position
        quantity = Decimal(body["sz"])
        signed = quantity * (1 if body["side"] == "buy" else -1)
        order = dict(
            instId=body["instId"],
            instType="FUTURES",
            clOrdId=body["clOrdId"],
            ordId=str(91000 + self.post_count),
            sz=body["sz"],
            accFillSz=body["sz"],
            state="filled",
            side=body["side"],
            posSide="net",
            tdMode="cross",
            ordType="market",
            reduceOnly=body.get("reduceOnly", False),
            uTime=str(socket + 300),
        )
        self.orders.append(order)

        def fill(size, offset, fee, pnl):
            row = {
                k: order[k] for k in ("instId", "instType", "clOrdId", "ordId", "side", "posSide")
            }
            row.update(
                tradeId=str(10000 + len(self.fills)),
                billId=str(20000 + len(self.fills)),
                fillSz=str(size),
                fillPx=str(self.mark),
                fillTime=str(socket + offset),
                fee=fee,
                feeCcy="USDC",
                fillPnl=pnl,
            )
            self.fills.append(row)
            return row

        if old is not None:
            closing = abs(Decimal(old["pos"]))
            fill(closing, 100, "-0.02", "0.20")
            fee = Decimal(old["fee"]) - Decimal("0.02")
            self.histories.append(
                dict(
                    instId=self.native,
                    instType="FUTURES",
                    posId=old["posId"],
                    cTime=old["cTime"],
                    uTime=str(socket + 300),
                    direction="long" if Decimal(old["pos"]) > 0 else "short",
                    posSide="net",
                    mgnMode="cross",
                    ccy="USDC",
                    type="2",
                    openMaxPos=str(closing),
                    closeTotalPos=str(closing),
                    pnl="0.20",
                    fee=str(fee),
                    fundingFee="-0.01",
                    settledPnl="0",
                    liqPenalty="0",
                    realizedPnl=str(Decimal("0.19") + fee),
                )
            )
            if body.get("reduceOnly"):
                assert quantity == closing
                self.position = None
                self.clock += 0.5
                return order
            assert Decimal(old["pos"]) * signed < 0 and quantity > closing
            opening = quantity - closing
            self.net_count += 1
            open_fill = fill(opening, 200, "-0.02", "0")
            position_fee = "-0.02"
        else:
            opening = quantity
            open_fill = fill(opening, 200, "-0.01", "0")
            position_fee = "-0.01"
        self.position = dict(
            instId=self.native,
            instType="FUTURES",
            posSide="net",
            mgnMode="cross",
            ccy="USDC",
            pos=str(opening * (1 if signed > 0 else -1)),
            avgPx=str(self.mark),
            tradeId=open_fill["tradeId"],
            posId=str(8000 + self.post_count),
            cTime=str(socket + 200),
            uTime=str(socket + 400),
            fee=position_fee,
        )
        self.clock += 0.5
        return order

    @contextmanager
    def open(self, request, timeout):
        url = urlsplit(request.full_url)
        assert url.hostname == "eea.okx.com" and request.get_header("X-simulated-trading") == "1"
        method = request.get_method()
        endpoint = url.path + ("?" + url.query if url.query else "")
        if request.get_header("Ok-access-key"):
            timestamp = request.get_header("Ok-access-timestamp")
            text = timestamp + method + endpoint + (request.data.decode() if request.data else "")
            assert request.get_header("Ok-access-sign").encode() == b64encode(
                hmac.digest(b"fixture-secret", text.encode(), "sha256")
            )
        self.calls.append((method, endpoint))
        if method == "POST":
            row = self.submit(json.loads(request.data))
            if self.post_count in self.timeout_posts:
                raise TimeoutError("Offline timeout after the original socket boundary")
            rows = [dict(sCode="0", clOrdId=row["clOrdId"], ordId=row["ordId"])]
        else:
            assert method == "GET" and request.data is None
            rows = self.response(url.path, parse_qs(url.query))
            self.clock = round(self.clock + 0.001, 6)
        raw = json.dumps(dict(code="0", data=rows)).encode()
        yield SimpleNamespace(status=200, url=request.full_url, read=lambda: raw)


@pytest.fixture
def runtime_case(demo_entry, tmp_path, monkeypatch, n1_path_reservation, request):
    host, entry, _, _, instant, _ = demo_entry
    direction = 1 if entry.cycle.decision_outcome == "enter_long" else -1
    venue = DemoVenue(demo_entry, direction)
    identity = tmp_path / "fixed-instrument.json"
    identity.write_text(
        json.dumps(
            dict(
                environment="TESTNET",
                purpose="INSTRUMENT_IDENTITY",
                instrument=dict(
                    canonical_instrument_id=host.budget.bound.instrument_id,
                    venue_native_inst_id=demo._NATIVE,
                ),
            )
        )
    )
    from hashlib import sha256
    from pathlib import Path

    config = dict(
        schema="btc_demo_bounded_host_preparation.v1",
        session_id="offline-full-bounded-demo",
        testnet_root=str(tmp_path / "bounded-demo"),
        repository_sha=host.repository_sha,
        account_identity=host.budget.account,
        fixed_pin=dict(
            kind="USER_FIXED_TESTNET_INSTRUMENT",
            instrument_source=str(identity),
            instrument_source_sha256=sha256(identity.read_bytes()).hexdigest(),
            canonical_instrument_id=host.budget.bound.instrument_id,
            native_instrument_id=demo._NATIVE,
        ),
        entry_budget_policy_path=str(
            Path(__file__).resolve().parents[2]
            / "docs/ops/specs/BOUNDED_MULTISLOT_TEST_ENTRY_BUDGET_V11.json"
        ),
        signer_service="PeakTrade-Slot3-Demo-BTC",
        signer_fields=dict(api_key="api-key", api_secret="secret", passphrase="passphrase"),
        processing_poll_seconds=2,
        close_confirmation_timeout_seconds=120,
    )
    if "ranked_config" in request.fixturenames:
        config = dict(request.getfixturevalue("ranked_config"), testnet_root=config["testnet_root"])
        venue.mark = venue.initial_mark = Decimal("16")
    handle = bind_already_held_k1_venue_auth_session_v1(
        api_key="fixture-key",
        api_secret="fixture-secret",
        passphrase="fixture-phrase",
        execution_environment="TESTNET",
    )
    config["entry_budget_policy_sha256"] = sha256(
        Path(config["entry_budget_policy_path"]).read_bytes()
    ).hexdigest()
    monkeypatch.setattr(wire, "build_opener", lambda *_: venue)
    monkeypatch.setattr(demo, "build_opener", lambda *_: venue)
    for owner in (wire, clock_owner, durable):
        monkeypatch.setattr(
            owner,
            "_utc_now_iso_v1" if owner is durable else "utc_now_iso_v1",
            lambda: venue.now().isoformat(),
        )

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return venue.now() if tz is None else venue.now().astimezone(tz)

    monkeypatch.setattr(demo, "datetime", Clock)
    from src.ops import btc_demo_session_close_v1, btc_demo_session_close_reconciliation_v1
    from src.ops.full_core_live_path_composition_root_v1 import (
        current_productive_n1_venue_quantity_limit_admission_v1,
    )
    from src.ops.portfolio_capital_reservation_budget_v1 import entry_execution_cost_v1
    from src.ops.current_mf_n5_full_autonomy_occupied_lane_governed_cycle_n1_consumer_join_v1 import (
        invoke_join_v1,
    )

    for owner in (
        btc_demo_session_close_v1,
        btc_demo_session_close_reconciliation_v1,
        current_productive_n1_venue_quantity_limit_admission_v1,
        entry_execution_cost_v1,
    ):
        monkeypatch.setattr(owner, "utc_now_iso_v1", lambda: venue.now().isoformat())
    monkeypatch.setattr(invoke_join_v1, "datetime", Clock)
    from src.ops.peak_trade_public_market_data_runtime_v1 import rest_recovery_v1

    monkeypatch.setattr(rest_recovery_v1, "time", SimpleNamespace(time=lambda: venue.clock))
    runtime = BtcDemoRuntimeV1(
        config=config,
        signing_handle=handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=MockCurrentProductive29PIntegrityBackendV1(
            origin_main=config["repository_sha"], head=config["repository_sha"], drift=""
        ),
        opener_factory=lambda: venue,
    )
    start = BtcDemoHostStartV1(
        config["session_id"],
        digest(config),
        venue.now().isoformat(),
        (venue.now() + timedelta(seconds=60)).isoformat(),
        native_id=host.budget.bound.venue_native_id,
    )
    try:
        # The bounded session provisions its own gate after the upstream fixture setup.
        monkeypatch.delenv("PEAK_KILL_SWITCH_STATE_PATH")
        write_demo_gate_v1(config, initialize=True)
        with slot3_demo_gate_v1(config):
            yield runtime, start, venue
    finally:
        runtime.close()
        release_k1_venue_auth_session_v1(handle)


@pytest.mark.parametrize("uncertain", [False, True])
@pytest.mark.parametrize("minute_boundary", [False, True])
def test_full_host_first_entry_two_net_switches_and_confirmed_session_end(
    runtime_case, uncertain, minute_boundary
):
    runtime, start, venue = runtime_case
    if uncertain:
        venue.timeout_posts = {1, 2, 3, 4}
    pulses = 0
    crossed = False

    def sleep(seconds):
        nonlocal pulses, crossed
        pulses += 1
        if minute_boundary and venue.position is not None and not crossed:
            venue.clock += 60
            crossed = True
        if venue.net_count >= 2 or pulses > 12:
            venue.clock = max(venue.start + 7200, venue.clock + seconds)
            return
        venue.clock += seconds
        if venue.position is None:
            venue.mark += venue.direction * venue.initial_mark * Decimal("0.009375")
        else:
            from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
                restore_layered_core_episode_v1,
            )

            core = restore_layered_core_episode_v1(
                runtime.cursor, expected_instrument_id=runtime.bound.instrument_id
            )
            signed = Decimal(venue.position["pos"])
            venue.mark = Decimal(str(core.running_reference.reference_price_r_t)) - (
                1 if signed > 0 else -1
            ) * Decimal(str(core.scope.d_t)) * Decimal("1.5")

    result = run_btc_demo_bounded_host_v1(
        runtime=runtime, operator_start=start, clock=lambda: venue.clock, sleep=sleep
    )
    events = [
        json.loads(p.read_bytes()) for p in runtime.root.joinpath("host-events").glob("*.json")
    ]
    assert result["status"] == "CONFIRMED_CLOSED", events
    assert venue.post_count == 4 and venue.net_count == 2
    summary = result["result"]["session_result"]
    assert Decimal(summary["initial_usdc"]) == 25 and Decimal(
        summary["final_session_basis_usdc"]
    ) == Decimal("25.46")


def test_construction_and_expired_start_do_not_open_the_runtime(runtime_case):
    runtime, start, venue = runtime_case
    assert not runtime.root.exists() and not venue.calls
    venue.clock += 61
    with pytest.raises(ValueError, match="START_NOT_CURRENT"):
        run_btc_demo_bounded_host_v1(
            runtime=runtime, operator_start=start, clock=lambda: venue.clock, sleep=lambda _: None
        )
    assert not runtime.root.exists() and not venue.calls and venue.post_count == 0


def test_session_without_entry_is_confirmed_flat_and_cold_readable(runtime_case):
    runtime, start, venue = runtime_case

    def sleep(_):
        venue.clock = venue.start + 7200

    result = run_btc_demo_bounded_host_v1(
        runtime=runtime, operator_start=start, clock=lambda: venue.clock, sleep=sleep
    )
    assert result["status"] == "CONFIRMED_NO_ENTRY", result
    assert venue.post_count == 0 and runtime.owner.active_sum_v1() == 0
    registration = runtime.registration
    assert runtime.owner.risk_snapshot_v1()["state"]["slot_capital_allocation"]["funding"] is None
    runtime.close()
    cold = BtcDemoRuntimeV1(
        config=runtime.config,
        signing_handle=runtime.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=runtime.integrity,
        opener_factory=lambda: venue,
    )
    try:
        before = list(venue.calls)
        again = run_btc_demo_bounded_host_v1(
            runtime=cold, operator_start=start, clock=lambda: venue.clock, sleep=sleep
        )
        assert cold.registration == registration and again["status"] == "CONFIRMED_NO_ENTRY"
        assert venue.calls == before
    finally:
        cold.close()


def test_restart_after_unknown_entry_reconciles_then_continues_same_budget(runtime_case):
    runtime, start, venue = runtime_case
    venue.timeout_posts = {1}
    registration = runtime.start_or_recover_v1(operator_start=start)
    for _ in range(8):
        runtime.step_v1()
        if venue.post_count:
            break
        venue.clock += 2
        venue.mark += venue.direction * Decimal(600)
    assert venue.post_count == 1
    warm_estimate = runtime.first.g17.output_port_v1().estimate
    held = runtime.owner.local_commitment_readback_v1().active_commitment_sum
    runtime.close()
    cold = BtcDemoRuntimeV1(
        config=runtime.config,
        signing_handle=runtime.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=runtime.integrity,
        opener_factory=lambda: venue,
    )
    try:
        assert cold.start_or_recover_v1(operator_start=start) == registration
        assert cold.owner.local_commitment_readback_v1().active_commitment_sum == held
        venue.clock += 0.25
        result = cold.step_v1()
        assert result["status"] == "OCCUPIED", result
        assert cold.first.g17.output_port_v1().estimate == warm_estimate
        assert venue.post_count == 1
        assert all(
            row["reconciliation"]["matched"] for row in cold.owner.execution_links_v1().values()
        )
        venue.clock += 60
        from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
            restore_layered_core_episode_v1,
        )

        core = restore_layered_core_episode_v1(
            cold.cursor, expected_instrument_id=cold.bound.instrument_id
        )
        venue.mark = Decimal(str(core.running_reference.reference_price_r_t)) - (
            1 if Decimal(venue.position["pos"]) > 0 else -1
        ) * Decimal(str(core.scope.d_t)) * Decimal("1.5")

        def sleep(seconds):
            venue.clock = max(venue.start + 7200, venue.clock + seconds)

        result = run_btc_demo_bounded_host_v1(
            runtime=cold, operator_start=start, clock=lambda: venue.clock, sleep=sleep
        )
        assert result["status"] == "CONFIRMED_CLOSED", result
        summary = result["result"]["session_result"]
        assert Decimal(summary["initial_usdc"]) == 25 and summary["reversal_count"] == 1
        assert Decimal(summary["final_session_basis_usdc"]) == Decimal("25.31")
        assert venue.post_count == 3
    finally:
        cold.close()


def test_cold_g17_rejects_revised_close_in_same_finalized_window(runtime_case, monkeypatch):
    runtime, start, venue = runtime_case
    runtime.start_or_recover_v1(operator_start=start)
    runtime._market_v1()
    expected = runtime.first.g17.output_port_v1().estimate
    runtime.close()
    cold = BtcDemoRuntimeV1(
        config=runtime.config,
        signing_handle=runtime.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=runtime.integrity,
        opener_factory=lambda: venue,
    )
    try:
        cold.start_or_recover_v1(operator_start=start)
        candles = venue.candles

        def revised(mark=False):
            rows = candles(mark)
            if mark:
                rows[2][1:5] = [str(Decimal(rows[2][4]) + 1)] * 4
            return rows

        with monkeypatch.context() as patch:
            patch.setattr(venue, "candles", revised)
            with pytest.raises(ValueError, match="BTC_DEMO_G17_RESTART_WINDOW_MISMATCH"):
                cold._market_v1()
        assert cold.first.g17 is None
        cold._market_v1()
        assert cold.first.g17.output_port_v1().estimate == expected
    finally:
        cold.close()


def _book_second_reversal_and_exit(runtime, start, venue, handoff):
    """Stop the writer after reconciliation, before it can consume another mark."""
    import os
    from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
        restore_layered_core_episode_v1,
    )

    runtime.start_or_recover_v1(operator_start=start)
    for _ in range(8):
        runtime.step_v1()
        if venue.position is not None:
            break
        venue.clock += 2
        venue.mark += venue.direction * Decimal(600)
    assert venue.post_count == 1

    # Deliver holds up to #8, switch at #9, hold #10, then switch back at #11.
    for number in range(2, 12):
        before = restore_layered_core_episode_v1(runtime.cursor)
        side = 1 if Decimal(venue.position["pos"]) > 0 else -1
        reference = Decimal(str(before.running_reference.reference_price_r_t))
        distance = Decimal(str(before.scope.d_t))
        offset = Decimal("-1.5") if number in (9, 11) else Decimal("0.1")
        venue.mark = reference + side * distance * offset
        venue.clock += 0.25
        runtime.step_v1()
        assert venue.net_count == int(number >= 9) + int(number >= 11)
    recovery, request = runtime._recovery_v1()
    rid = request.proof.reservation_id
    booking = runtime.owner.read_authenticated_net_reversal_v1(rid)
    assert booking["envelope_digest"] == request.proof.identity_digest
    history = runtime.owner.risk_snapshot_v1()["state"]["live_net_reversal_bookings"][rid]
    assert len(history) == 2
    snapshot = restore_layered_core_episode_v1(runtime.cursor)
    # Only the simulated exchange and test expectations travel to the reader.
    # The BTC runtime must reopen its own cursor, journal and position proofs.
    packet = dict(
        config=runtime.config,
        start=asdict(start),
        rid=rid,
        booking=booking["booking_digest"],
        episode=request.proof.identity_digest,
        snapshot=snapshot.snapshot_id,
        steps=snapshot.mechanical_step_count,
        window=venue.candles(mark=True),
        clock=venue.clock,
        mark=str(venue.mark),
        position=venue.position,
        orders=venue.orders,
        fills=venue.fills,
        histories=venue.histories,
    )
    handoff.write_text(json.dumps(packet))
    os._exit(73)


def test_process_restart_after_second_booked_fill_consumes_next_mark_once(
    runtime_case, tmp_path, tmp_path_factory, request, monkeypatch
):
    import os
    from pathlib import Path
    import subprocess
    from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
        read_occupied_scope_mark_snapshot_v1,
        restore_layered_core_episode_v1,
    )

    runtime, start, venue = runtime_case
    if os.environ.get("PEAKTRADE_TEST_SECOND_FILL_WRITER") == "1":
        handoff = tmp_path_factory.getbasetemp().parent / "synthetic-venue.json"
        _book_second_reversal_and_exit(runtime, start, venue, handoff)

    handoff = tmp_path / "synthetic-venue.json"
    repo = Path(__file__).resolve().parents[2]
    writer = subprocess.run(
        [
            str(repo / "scripts/pt"),
            "-B",
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--basetemp",
            str(tmp_path / "writer"),
            request.node.nodeid,
        ],
        cwd=repo,
        env={**os.environ, "PEAKTRADE_TEST_SECOND_FILL_WRITER": "1"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert writer.returncode == 73, writer.stdout + writer.stderr
    saved = json.loads(handoff.read_text())
    venue.position, venue.orders, venue.fills, venue.histories = (
        saved[key] for key in ("position", "orders", "fills", "histories")
    )
    venue.clock, venue.mark = saved["clock"], Decimal(saved["mark"])
    position = Decimal(venue.position["pos"])
    assert venue.direction * position > 0 and venue.position["instId"] == demo._NATIVE
    resume = BtcDemoRuntimeV1(
        config=saved["config"],
        signing_handle=runtime.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=runtime.integrity,
        opener_factory=lambda: venue,
    )
    try:
        resume.start_or_recover_v1(operator_start=BtcDemoHostStartV1(**saved["start"]))
        before = restore_layered_core_episode_v1(resume.cursor)
        assert (before.snapshot_id, before.mechanical_step_count) == (
            saved["snapshot"],
            saved["steps"],
        )
        assert venue.candles(mark=True) == saved["window"]
        # Freeze the exchange event while GET acquisition time advances.
        response = venue.response
        tick = dict(response("/api/v5/public/mark-price", {})[0])

        def exchange_response(path, query):
            return [dict(tick)] if path.endswith("/mark-price") else response(path, query)

        monkeypatch.setattr(venue, "response", exchange_response)
        for number in (12, 12, 13):
            previous = restore_layered_core_episode_v1(resume.cursor)
            previous_mark = read_occupied_scope_mark_snapshot_v1(resume.cursor)
            if number == 13:
                tick["ts"] = str(int(venue.clock * 1000))
            result = resume.step_v1()
            core = restore_layered_core_episode_v1(resume.cursor)
            record = read_occupied_scope_mark_snapshot_v1(resume.cursor)
            if number == 12 and previous.mechanical_step_count == before.mechanical_step_count + 1:
                assert core == previous and record == previous_mark
                continue
            assert result == dict(status="OCCUPIED", blocker="")
            assert core.mechanical_step_count == previous.mechanical_step_count + 1
            assert core.instrument_id == resume.bound.instrument_id == before.instrument_id
            assert core.regime.value == ("bull" if position > 0 else "bear")
            mark = record["mark"]
            assert mark["previous_snapshot_id"] == previous.snapshot_id
            assert mark["position_episode_id"] == saved["episode"]
            assert mark["event_unix"] == int(tick["ts"]) / 1000
            assert mark["prices"][-1] == float(tick["markPx"])
        booking = resume.owner.read_authenticated_net_reversal_v1(saved["rid"])
        assert booking["booking_digest"] == saved["booking"]
        assert Decimal(booking["position_contracts"]) == position
        assert (
            len(
                resume.owner.risk_snapshot_v1()["state"]["live_net_reversal_bookings"][saved["rid"]]
            )
            == 2
        )
        assert venue.post_count == 0
    finally:
        resume.close()


@pytest.mark.parametrize("event_age_seconds", [60, 119, 121])
def test_net_reversal_funding_age_through_booking(runtime_case, monkeypatch, event_age_seconds):
    from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
        restore_layered_core_episode_v1,
    )

    runtime, start, venue = runtime_case
    runtime.start_or_recover_v1(operator_start=start)
    for _ in range(8):
        runtime.step_v1()
        if venue.position is not None:
            break
        venue.clock += 2
        venue.mark += venue.direction * Decimal(600)
    assert venue.post_count == 1
    (rid,) = runtime.owner.execution_links_v1(active_only=True)
    opening = Decimal(venue.position["pos"])
    response = venue.response

    def publish(path, query):
        rows = response(path, query)
        if path.endswith("/funding-rate"):
            rows[0]["ts"] = str(int(venue.clock * 1000) - 1000 * event_age_seconds)
        return rows

    monkeypatch.setattr(venue, "response", publish)
    core = restore_layered_core_episode_v1(runtime.cursor)
    side = 1 if opening > 0 else -1
    venue.mark = Decimal(str(core.running_reference.reference_price_r_t)) - (
        side * Decimal(str(core.scope.d_t)) * Decimal("1.5")
    )
    venue.clock += 2
    outcome = runtime.step_v1()
    if event_age_seconds > 120:
        assert outcome == {"status": "OCCUPIED", "blocker": "ACQUISITION_STALE"}
        assert venue.net_count == 0 and Decimal(venue.position["pos"]) == opening
        assert runtime.owner.read_authenticated_net_reversal_v1(rid) is None
        return

    assert outcome["status"] == "AWAITING_CONFIRMED_NET_REVERSAL"
    _, request = runtime._recovery_v1()
    booking = runtime.owner.read_authenticated_net_reversal_v1(rid)
    assert request.proof.reservation_id == rid
    assert booking["envelope_digest"] == outcome["envelope_digest"] == request.proof.identity_digest
    assert venue.net_count == 1
    assert Decimal(booking["position_contracts"]) == Decimal(venue.position["pos"])
    assert Decimal(booking["position_contracts"]) * opening < 0


@pytest.mark.parametrize("expired", [False, True])
@pytest.mark.parametrize("claimed", [False, True])
def test_unsent_entry_recovery_keeps_uncertain_claim_and_rechecks_entry(
    runtime_case, monkeypatch, claimed, expired
):
    from src.ops import btc_demo_runtime_v1 as module

    runtime, start, venue = runtime_case
    runtime.root.mkdir(mode=0o700)
    runtime.start_or_recover_v1(operator_start=start)
    original = module.execute_btc_demo_entry_post_v1

    def interrupt(*, authorization, context, **kwargs):
        source = context.pending_context.source
        assert source.parallel_pending_reads
        assert not runtime.inventory.parallel_pending_reads
        assert source.credential is runtime.handle
        assert context.pending_context.envelope == context.envelope
        if claimed:
            authorization.consume_v1(
                account=runtime.config["account_identity"],
                action="ENTER",
                envelope_digest=context.envelope.envelope_digest,
                attempt_root=context.store_root_v1(),
                execution_environment="TESTNET",
            )
        raise ValueError("OFFLINE_PRE_SEND_INTERRUPTION")

    monkeypatch.setattr(module, "execute_btc_demo_entry_post_v1", interrupt)
    for _ in range(15):
        try:
            runtime.step_v1()
        except ValueError as exc:
            assert str(exc) == "OFFLINE_PRE_SEND_INTERRUPTION"
            break
        venue.clock += 1
        venue.mark += venue.direction * Decimal(600)
    else:
        pytest.fail("fixture did not reach the bound entry plan")
    (rid,) = runtime.owner.execution_links_v1(active_only=True)
    monkeypatch.setattr(module, "execute_btc_demo_entry_post_v1", original)
    if expired:
        from contextlib import nullcontext
        from scripts.ops import close_btc_demo_expired_unsent_v1 as closer

        registration = runtime.registration
        progress = dict(
            status="CLOSE_UNCONFIRMED_HOLD_RETAINED",
            session_id=registration.session_id,
            registration_digest=registration.digest_v1(),
            operator_start_digest=start.digest_v1(),
        )
        (runtime.root / "bounded-host-progress.json").write_text(json.dumps(progress))
        runtime.close()
        monkeypatch.setattr(
            closer, "macos_demo_signer_v1", lambda config: nullcontext(runtime.handle)
        )

        def close_expired():
            return closer.close_expired_unsent_v1(runtime.config, start, clock=lambda: venue.clock)

        with pytest.raises(ValueError, match="BTC_DEMO_EXPIRED_RETAINED_SESSION_REQUIRED"):
            close_expired()
        venue.clock = datetime.fromisoformat(registration.deadline_utc).timestamp() + 121
        if claimed:
            with pytest.raises(ValueError, match="BTC_DEMO_ENTER_CLAIM_EXISTS"):
                close_expired()
        else:
            for row in venue.payloads["balance"]["data"]:
                row["uTime"] = str(int(venue.clock * 1000))
                for detail in row.get("details", []):
                    detail["uTime"] = row["uTime"]
            with monkeypatch.context() as scoped:

                def interrupt_confirmation(*, runtime):
                    assert runtime.owner.active_sum_v1() == 0
                    raise OSError("OFFLINE_AFTER_RELEASE")

                scoped.setattr(closer, "confirm_no_entry_v1", interrupt_confirmation)
                with pytest.raises(OSError, match="OFFLINE_AFTER_RELEASE"):
                    close_expired()
            result = close_expired()
            assert result["status"] == "CONFIRMED_NO_ENTRY"
            reads = len(venue.calls)
            assert close_expired() == result and len(venue.calls) == reads
        assert venue.post_count == 0
        return
    if claimed:
        with pytest.raises(ValueError, match="BTC_DEMO_ENTER_CLAIM_EXISTS"):
            runtime.step_v1()
        assert rid in runtime.owner.execution_links_v1(active_only=True)
        assert venue.post_count == 0
        return
    assert runtime.step_v1()["status"] == "UNSENT_ENTRY_CANCELLED"
    assert runtime.owner.active_sum_v1() == 0 and venue.post_count == 0
    venue.clock += 6
    for _ in range(15):
        venue.mark += venue.direction * Decimal(600)
        venue.clock += 1
        result = runtime.step_v1()
        if result["status"] == "AWAITING_CONFIRMED_ENTRY":
            assert result["reservation_id"] != rid and venue.post_count == 1
            return
    pytest.fail("fresh decision did not reach a new plan")


@pytest.mark.parametrize("offset_ms, included", [(-120_000, True), (0, True), (1, False)])
def test_entry_movement_funding_horizon_preserves_budget(
    runtime_case, monkeypatch, offset_ms, included
):
    from fractions import Fraction

    from src.ops.portfolio_capital_reservation_budget_v1.entry_execution_cost_v1 import (
        reserved_funding_cost_v1,
    )

    runtime, start, venue = runtime_case
    registration = runtime.start_or_recover_v1(operator_start=start)
    horizon = datetime.fromisoformat(registration.deadline_utc) + timedelta(seconds=120)
    settlement_ms = int(horizon.timestamp() * 1000) + offset_ms
    response = venue.response

    def publish(path, query):
        rows = response(path, query)
        if path.endswith("/funding-rate"):
            rows[0].update(
                fundingTime=str(settlement_ms),
                nextFundingTime=str(settlement_ms + 8 * 3_600_000),
            )
        return rows

    monkeypatch.setattr(venue, "response", publish)
    for _ in range(8):
        runtime.step_v1()
        if venue.position is not None:
            break
        venue.clock += 2
        venue.mark += venue.direction * Decimal(600)
    (rid,) = runtime.owner.execution_links_v1(active_only=True)
    sizing = runtime.owner._sizing_bindings[rid]
    receipt = sizing.absolute_movement_cost_binding.validate_v1(sizing=sizing)
    assert receipt["funding_in_movement_comparison"] is included
    assert receipt["upcoming_funding_time_ms"] == settlement_ms
    assert receipt["demo_registration_digest"] == registration.digest_v1()
    assert receipt["close_window_end_utc"] == horizon.isoformat()

    def amount(field):
        row = receipt[field]
        return Fraction(int(row["numerator"]), int(row["denominator"]))

    reserve = reserved_funding_cost_v1(sizing)
    assert reserve > 0
    assert amount("original_roundtrip_costs_native_money") - amount(
        "movement_comparison_costs_native_money"
    ) == (0 if included else Fraction(reserve))


@pytest.mark.parametrize("removed", [False, True], ids=["killed", "missing"])
def test_demo_gate_changes_after_entry_plan(runtime_case, monkeypatch, removed):
    from pathlib import Path
    from src.ops import btc_demo_runtime_v1 as runtime_module
    from src.ops.full_core_live_path_composition_root_v1.current_productive_post_safety_veto_v1 import (
        CurrentPostSafetyVetoError,
    )
    from src.ops.btc_demo_kill_switch_v1 import slot3_demo_gate_path_v1

    runtime, start, venue = runtime_case
    runtime.start_or_recover_v1(operator_start=start)
    path = slot3_demo_gate_path_v1(runtime.root)
    original_post = runtime_module.execute_btc_demo_entry_post_v1

    def change_gate(**kwargs):
        assert slot3_demo_gate_path_v1(kwargs["context"].host.budget.root) == path
        if removed:
            path.unlink()
        else:
            assert Path(write_demo_gate_v1(runtime.config, stop_reason="offline stop")) == path
        return original_post(**kwargs)

    monkeypatch.setattr(runtime_module, "execute_btc_demo_entry_post_v1", change_gate)
    reason = "MISSING:None" if removed else "TRUSTED_PRESENT:KILLED"
    with pytest.raises(CurrentPostSafetyVetoError, match="BEFORE_DEMO_ENTER:" + reason):
        for _ in range(12):
            runtime.step_v1()
            venue.clock += 2
            venue.mark += venue.direction * Decimal(600)
    assert venue.post_count == 0 and not venue.fills
    assert runtime.step_v1()["status"] == "UNSENT_ENTRY_CANCELLED"
    assert runtime.owner.active_sum_v1() == 0
    with pytest.raises(FileExistsError):
        write_demo_gate_v1(runtime.config, initialize=True)
    with pytest.raises(ValueError, match="BTC_DEMO_KILL_SWITCH_BLOCKED"):
        run_btc_demo_bounded_host_v1(
            runtime=runtime, operator_start=start, clock=lambda: venue.clock
        )


def test_demo_stop_after_signing_blocks_socket(runtime_case):
    runtime, start, venue = runtime_case
    runtime.start_or_recover_v1(operator_start=start)

    def stop_after_signing():
        write_demo_gate_v1(runtime.config, stop_reason="offline stop before socket")
        return venue

    runtime.post_opener = stop_after_signing
    with pytest.raises((ValueError, RuntimeError), match="BEFORE_SOCKET:TRUSTED_PRESENT:KILLED"):
        for _ in range(12):
            runtime.step_v1()
            venue.clock += 2
            venue.mark += venue.direction * Decimal(600)
    assert venue.post_count == 0 and not venue.fills


@pytest.mark.parametrize("unresolved", [True, False])
def test_sibling_session_entry_admission(runtime_case, unresolved):
    from dataclasses import replace

    prior, start, venue = runtime_case
    if unresolved:
        venue.timeout_posts = {1}
        prior.start_or_recover_v1(operator_start=start)
        for _ in range(8):
            prior.step_v1()
            if venue.post_count:
                break
            venue.mark += venue.direction * Decimal(600)
            venue.clock += 2
        assert venue.post_count == 1
        assert prior.owner.local_commitment_readback_v1().active_commitment_sum > 0
        venue.orders.clear()
        venue.fills.clear()
        venue.histories.clear()
        venue.position = None
    else:
        result = run_btc_demo_bounded_host_v1(
            runtime=prior,
            operator_start=start,
            clock=lambda: venue.clock,
            sleep=lambda _: setattr(venue, "clock", venue.start + 7200),
        )
        assert result["status"] == "CONFIRMED_NO_ENTRY"
    prior.close()
    # Anchor the successor's synthetic market series at its own opening mark.
    venue.start = venue.clock
    config = dict(
        prior.config, session_id="followup", testnet_root=str(prior.root.parent / "followup")
    )
    permit = replace(
        start,
        session_id="followup",
        prepared_config_digest=digest(config),
        authorized_at_utc=venue.now().isoformat(),
        expires_at_utc=(venue.now() + timedelta(seconds=60)).isoformat(),
    )
    successor = BtcDemoRuntimeV1(
        config=config,
        signing_handle=prior.handle,
        clock=lambda: venue.clock,
        execution_integrity_backend=prior.integrity,
        opener_factory=lambda: venue,
    )
    try:
        if unresolved:
            before = list(venue.calls)
            with pytest.raises(ValueError, match="BTC_DEMO_PRIOR_SESSION_HOLD"):
                run_btc_demo_bounded_host_v1(
                    runtime=successor, operator_start=permit, clock=lambda: venue.clock
                )
            assert not successor.root.exists() and venue.calls == before
            # A pre-existing flat registration must also pass the gate on its first step.
            successor.start_or_recover_v1(operator_start=permit)
            with pytest.raises(ValueError, match="BTC_DEMO_PRIOR_SESSION_HOLD"):
                successor.step_v1()
            assert venue.calls == before and not successor.owner.execution_links_v1()
        else:
            successor.start_or_recover_v1(operator_start=permit)
            for _ in range(8):
                result = successor.step_v1()
                if venue.post_count:
                    break
                venue.mark += venue.direction * Decimal(600)
                venue.clock += 2
            assert venue.post_count == 1 and result["status"] == "AWAITING_CONFIRMED_ENTRY"
    finally:
        successor.close()


def test_sibling_entry_lock_and_incomplete_journal_fail_closed(tmp_path):
    from src.ops.btc_demo_prior_session_v1 import prior_session_entry_guard_v1
    from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
        exclusive_v1,
    )

    first, second = tmp_path / "first", tmp_path / "second"
    with prior_session_entry_guard_v1(first, "fixture"):
        with pytest.raises(ValueError, match="RETENTION_WRITER_BUSY"):
            with prior_session_entry_guard_v1(second, "fixture"):
                pytest.fail("overlapping admissions")
    with exclusive_v1(first / "bounded-host.lock"):
        with pytest.raises(ValueError, match="PRIOR_SESSION_RUNNING"):
            with prior_session_entry_guard_v1(second, "fixture"):
                pytest.fail("legacy host still running")
    with pytest.raises(ValueError, match="DURABLE_BUDGET_READ_SCOPE_UNPROVEN"):
        with prior_session_entry_guard_v1(second, "fixture"):
            pytest.fail("missing original journal")


def test_start_duration_is_explicit_and_bound_to_the_original_registration(runtime_case):
    from dataclasses import replace

    runtime, start, venue = runtime_case
    assert start.duration_seconds == 7200
    fields = asdict(start)
    del fields["duration_seconds"]
    with pytest.raises(ValueError, match="START_SCOPE_MISMATCH"):
        BtcDemoHostStartV1.from_record_v1(fields)
    for duration in (3600, 7201, 7200.0, True):
        with pytest.raises(ValueError, match="START_SCOPE_MISMATCH"):
            replace(start, duration_seconds=duration).validate_v1(
                config=runtime.config, now_unix=venue.clock
            )
    registration = runtime.start_or_recover_v1(operator_start=start)
    old = replace(start, duration_seconds=3600)
    legacy = replace(registration, duration_seconds=3600, operator_start_digest=old.digest_v1())
    old.validate_v1(
        config=runtime.config, now_unix=venue.clock + 3601, existing_registration=legacy
    )
    with pytest.raises(ValueError, match="ORIGINAL_START_REQUIRED"):
        start.validate_v1(config=runtime.config, now_unix=venue.clock, existing_registration=legacy)
    with pytest.raises(ValueError, match="ORIGINAL_START_REQUIRED"):
        old.validate_v1(
            config=runtime.config, now_unix=venue.clock, existing_registration=registration
        )


def test_second_hour_and_close_tail_have_disjoint_authority(runtime_case, monkeypatch):
    runtime, start, venue = runtime_case
    calls = []

    def step():
        calls.append(("step", venue.clock - venue.start))
        runtime.owner.require_bounded_demo_risk_window_v1()
        return {"status": "WAITING"}

    def finish():
        calls.append(("finish", venue.clock - venue.start))
        with pytest.raises(ValueError, match="NEW_RISK_WINDOW_CLOSED"):
            runtime.owner.require_bounded_demo_risk_window_v1()
        return {"status": "UNKNOWN"}

    jumps = iter([3600, 7199, 7200, 7319, 7320])
    monkeypatch.setattr(runtime, "step_v1", step)
    monkeypatch.setattr(runtime, "finish_v1", finish)
    result = run_btc_demo_bounded_host_v1(
        runtime=runtime,
        operator_start=start,
        clock=lambda: venue.clock,
        sleep=lambda _: setattr(venue, "clock", venue.start + next(jumps)),
    )
    assert calls == [
        ("step", 0),
        ("step", 3600),
        ("step", 7199),
        ("finish", 7200),
        ("finish", 7319),
    ]
    assert result["status"] == "CLOSE_UNCONFIRMED_HOLD_RETAINED"
    assert venue.post_count == 0
