from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    PaperEntryLiquiditySourceV1,
    load_paper_liquidity_policy_v1,
)
from src.ops.full_core_live_path_composition_root_v1 import pretrade_acquisition_v1
from src.ops.full_core_live_path_composition_root_v1.current_productive_s6_live_fresh_c1_continuous_observation_source_v1 import (
    LiveFreshC1ContinuousObservationSourceV1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
    load_current_productive_sidestate_confirmation_cursor_v1,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    FreshPretradeGetTransportResultV1,
)
from src.ops.offline_first_entry_start_v2 import (
    OfflineFirstEntryMarketInputsV2,
    run_offline_first_entry_start_v2,
)
from src.ops.portfolio_capital_reservation_budget_v1.host_v1 import PortfolioBudgetHostV1
from src.ops.portfolio_capital_reservation_budget_v1.slot_loss_budget_v1 import (
    SlotCapitalAllocationV1,
)
from tests.ops.test_bounded_multislot_connected_cycle_v1 import ports
from tests.ops.test_bounded_multislot_entry_budget_v1 import policy
from tests.ops.test_first_entry_mark_clock_v2 import (
    CANDLE_OPEN,
    NATIVE,
    market_kwargs,
    mark_kwargs,
    no_network as no_network,
)
from tests.ops.test_portfolio_budget_host_v1 import _fetch


@pytest.mark.parametrize(
    "side,quantity,price,fee_quote,booked",
    [
        ("BUY", 223, "0.11201", "0.012489115", "0.01248912"),
        ("SELL", 231, "0.10799", "0.012472845", "0.01247284"),
        ("BUY", 223, "0.11202", "0.012490230", "0.01249023"),
        ("SELL", 231, "0.10798", "0.012471690", "0.01247169"),
    ],
)
def test_slot1_opening_fee_matches_simulated_fill_exactly(side, quantity, price, fee_quote, booked):
    from decimal import ROUND_HALF_UP, localcontext

    from src.ops.offline_first_entry_budget_v2 import _matches_simulated_opening_fee_v2
    from src.ops.productive_futures_accounting_runtime_binding_v1.fill_model_v1 import (
        build_simulated_fill_v1,
    )
    from tests.ops.test_productive_futures_accounting_runtime_binding_v1 import _contract

    with localcontext() as context:
        context.rounding = ROUND_HALF_UP
        fill = build_simulated_fill_v1(
            fill_id="slot1-opening",
            instrument_id=NATIVE,
            side=side,
            quantity=quantity,
            mark_price=price,
            slippage_bps=0,
            fee_rate_bps=5,
            contract=_contract(NATIVE, contract_size="1", min_qty="1", tick="0.00001"),
        )
        assert fill.notional * Decimal("0.0005") == Decimal(fee_quote)
        assert fill.fee == Decimal(booked)
        assert _matches_simulated_opening_fee_v2(fill.fee, fee_quote)
        for error in ("-0.00000001", "-0.000000001", "0.000000001", "0.00000001"):
            assert not _matches_simulated_opening_fee_v2(fill.fee + Decimal(error), fee_quote)


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "prepared",
        "foreign-cycle",
        "max-quantity",
        "occupied",
        "restarted-after-enter",
        "paper-wide",
        "paper-thin",
        "paper-stale",
        "paper-contract-change",
        "paper-brev",
        "paper-mmt",
    ],
)
def test_brev_existing_poller_to_original_25_usdc_owner(tmp_path, monkeypatch, fault):
    selection = (
        {"instrument": "okx_eea:linear_perpetual:MMT:USDT:USDT:perp", "native": "MMT-USDT-SWAP"}
        if fault == "paper-mmt"
        else {}
    )
    market = market_kwargs(tmp_path, 1, **selection)
    bound = market["bound"]
    native_id = bound.venue_native_id
    offset = iter((2, 2, 4, 6, 8, 12, 14, 16, 18))
    candle_root = tmp_path / "entry" / "flat-entry-mark-v2" / "LANE_1"
    clock = CANDLE_OPEN + 61.0
    candle_calls = []
    mark_calls = []
    pretrade_calls = []
    liquidity_calls = []

    class PublicFixture:
        def get(self, *, endpoint, auth_required, **kwargs):
            nonlocal clock
            assert not auth_required
            assert f"instId={native_id}" in endpoint
            if "/candles?" in endpoint:
                candle_calls.append(endpoint)
                return SimpleNamespace(get_performed=True, payload=market["candles_payload"])
            assert "/mark-price?" in endpoint
            seconds = next(offset)
            tick = mark_kwargs(seconds, 0.109 + seconds * 0.0005, native=native_id)
            clock = round(tick["observed_unix"], 3)
            mark_calls.append(seconds)
            return SimpleNamespace(
                get_performed=True,
                payload=tick["mark_price_payload"],
                acquired_at_utc=tick["mark_acquired_at_utc"],
            )

    def current_mark():
        return Decimal("0.109") + Decimal(mark_calls[-1]) * Decimal("0.0005")

    paper_policy = load_paper_liquidity_policy_v1(Path(__file__).resolve().parents[2])

    class LiquidityFixture:
        def get(self, *, endpoint, auth_required, pretrade_decision_id, **kwargs):
            url = urlsplit(endpoint)
            assert auth_required is False
            assert parse_qs(url.query)["instId"] == [native_id]
            assert mark_calls == [2, 2, 4, 6]
            assert not pretrade_calls
            liquidity_calls.append((native_id, url.path, pretrade_decision_id))
            event_ms = int(clock) * 1000
            mark = current_mark()
            tick = Decimal("0.00001")
            offset = Decimal("0.00050") if fault == "paper-wide" else tick
            depth = "1" if fault == "paper-thin" else "10000"
            multiplier = 2 if fault == "paper-contract-change" else 1
            midnight = int(clock) // 86400 * 86400000
            per_path = {
                "/api/v5/public/instruments": [
                    {
                        "instId": native_id,
                        "instType": "SWAP",
                        "ctType": "linear",
                        "ctValCcy": native_id.split("-")[0],
                        "settleCcy": "USDT",
                        "state": "live",
                        "lotSz": "1",
                        "minSz": "1",
                        "maxMktSz": "10000",
                        "tickSz": str(tick),
                        "ctVal": str(multiplier),
                        "ctMult": "1",
                    }
                ],
                "/api/v5/public/mark-price": [
                    {
                        "instId": native_id,
                        "ts": str(event_ms),
                        "markPx": str(mark),
                    }
                ],
                "/api/v5/market/books": [
                    {
                        "ts": str(event_ms - 60000 if fault == "paper-stale" else event_ms),
                        "bids": [[str(mark - offset), depth]],
                        "asks": [[str(mark + offset), depth]],
                    }
                ],
                "/api/v5/market/candles": [
                    [
                        str(midnight - day * 86400000),
                        *([str(mark)] * 4),
                        "10000",
                        str(10000 * multiplier),
                        "1100",
                        "1",
                    ]
                    for day in range(1, paper_policy.adv_days + 1)
                ],
            }
            payload = {"code": "0", "data": per_path[url.path]}
            body = json.dumps(payload).encode()
            result = FreshPretradeGetTransportResultV1(
                get_performed=True,
                method="GET",
                endpoint=endpoint,
                http_status=200,
                payload=payload,
                auth_header_sent=False,
                transport_class="FIXTURE",
                venue_live_contact=True,
                historical_reuse=False,
                error_class="",
                body_sha256=sha256(body).hexdigest(),
                pretrade_decision_id=pretrade_decision_id,
                acquired_at_utc=now(),
            )
            self.raw_response_sink_v1(result=result, body=body)
            return result

    def now():
        return datetime.fromtimestamp(clock, timezone.utc).isoformat()

    monkeypatch.setattr(pretrade_acquisition_v1, "utc_now_iso_v1", now)
    public = LiveFreshC1ContinuousObservationSourceV1(
        cursor_store_root=candle_root,
        evidence_root=tmp_path / "public-evidence",
        run_id="offline-brev-first-entry",
        native_id=native_id,
        transport=PublicFixture(),
    )
    account = "offline-brev-account"

    def pretrade(epoch, cycle_id):
        pretrade_calls.append((epoch, cycle_id))
        if fault == "restarted-after-enter" and len(pretrade_calls) == 1:
            raise InterruptedError("proof process stopped after the committed ENTER")
        data = ports(bound, epoch, cycle_id, denied=fault == "max-quantity", account=account)
        limits = data.venue_quantity_limits
        metadata = data.instruments_payload
        native = next(row for row in metadata["data"] if row["instId"] == native_id)
        native.update(ctVal="1", tickSz="0.00001")
        body = json.dumps(metadata, sort_keys=True, separators=(",", ":"))
        private = json.loads(limits.private_source.payload_json)
        if fault == "max-quantity":
            private["data"][0]["maxSell"] = "0"
        private_body = json.dumps(private, sort_keys=True, separators=(",", ":"))
        limits = replace(
            limits,
            public_source=replace(
                limits.public_source,
                acquired_at_utc=epoch,
                payload_json=body,
                response_body_sha256=sha256(body.encode()).hexdigest(),
            ),
            private_source=replace(
                limits.private_source,
                acquired_at_utc=epoch,
                payload_json=private_body,
                response_body_sha256=sha256(private_body.encode()).hexdigest(),
            ),
        )
        return replace(
            data,
            acquisition_decision_id=epoch,
            acquisition_cycle_id="foreign" if fault == "foreign-cycle" else cycle_id,
            pretrade_acquired_at_utc=(epoch,),
            venue_quantity_limits=replace(limits, integrity_digest=limits.digest_v1()),
        )

    positions = [{"instId": native_id, "pos": "1", "posSide": "net"}] if fault == "occupied" else ()
    host_settings = dict(
        root=tmp_path / "budget",
        private_rest_fetch=_fetch(uid=account, positions=positions),
        repository_sha="offline-brev-v2",
        session_id="offline-brev",
        expected_account_identity=account,
        clock=lambda: clock,
        execution_environment="INTERNAL_SIMULATED_EXECUTION",
        entry_budget_policy=policy(),
    )
    allocation = SlotCapitalAllocationV1(
        account, "test:initial-allocation", (("LANE_1", Decimal("25")),)
    )
    with closing(
        PortfolioBudgetHostV1(
            **host_settings, durable_mode="create", slot_capital_allocation=allocation
        )
    ) as host:
        args = dict(
            state_root=tmp_path / "entry",
            bound=bound,
            budget_host=host,
            source=public,
            market_inputs=lambda _: OfflineFirstEntryMarketInputsV2(
                **{k: market[k] for k in OfflineFirstEntryMarketInputsV2.__dataclass_fields__}
            ),
            pretrade=pretrade,
            reconciliation=market["reconciliation"],
            max_polls=5,
            clock=lambda: clock,
            prepare_read_only_pretrade=fault == "prepared",
        )
        if fault and fault.startswith("paper-"):
            args["paper_liquidity"] = PaperEntryLiquiditySourceV1(paper_policy, LiquidityFixture)
        if fault == "restarted-after-enter":
            with pytest.raises(InterruptedError, match="committed ENTER"):
                run_offline_first_entry_start_v2(**args)
            assert host.owner.stored_reservation_count_v1() == 0
            assert not host.owner.execution_links_v1()
            prior = load_current_productive_sidestate_confirmation_cursor_v1(candle_root)
            parent = json.loads(
                prior["entry_assessment_frame"]["components"]["parent"]["canonical"]
            )
            original_decision = parent["decision_id"]
            original_mark_count = prior["cap61_confirmation_state"]["observation_acceptance_state"][
                "market_observation_epoch"
            ]["value"]
            original_scope = host.owner.durable_scope_identity_v1()
            host.close()
            with closing(
                PortfolioBudgetHostV1(**host_settings, durable_mode="recover")
            ) as reopened:
                assert reopened.owner is None
                result = run_offline_first_entry_start_v2(**(args | {"budget_host": reopened}))
                assert result.disposition == "PRE_EXTERNAL_EFFECT", result
                assert result.decision_id != original_decision
                assert pretrade_calls[0][1] != pretrade_calls[1][1]
                assert (
                    datetime.fromisoformat(pretrade_calls[1][0])
                    - datetime.fromisoformat(pretrade_calls[0][0])
                ).total_seconds() > 5
                assert reopened.owner.durable_scope_identity_v1() == original_scope
                assert reopened.owner.stored_reservation_count_v1() == 1
                assert reopened.owner.slot_capital_basis_v1("LANE_1").net_basis_usdc == Decimal(
                    "25"
                )
                revived = load_current_productive_sidestate_confirmation_cursor_v1(candle_root)
                assert (
                    revived["cap61_confirmation_state"]["observation_acceptance_state"][
                        "market_observation_epoch"
                    ]["value"]
                    > original_mark_count
                )
                assert len(pretrade_calls) == 2
            return

        result = run_offline_first_entry_start_v2(**args)
        if fault == "occupied":
            assert result.reason == "START_ACCOUNT_NOT_FLAT"
            assert not mark_calls and not pretrade_calls
            assert host.owner.stored_reservation_count_v1() == 0
            return

        if fault and fault.startswith("paper-"):
            evidence = list((tmp_path / "entry" / "paper-entry-liquidity").glob("*.json"))
            (initial,) = (
                json.loads(path.read_bytes()) for path in evidence if ".exact" not in path.name
            )
            assert initial["bound"] == bound.to_dict()
            assert initial["side"] == "BUY" and initial["lane_id"] == "LANE_1"
            assert len(liquidity_calls) == 4
            if fault in {"paper-wide", "paper-stale"}:
                assert result.disposition == "WAITING_FOR_ENTRY"
                assert result.reason == initial["blocker"]
                assert (
                    "SPREAD_LIMIT" in result.reason
                    if fault == "paper-wide"
                    else "STALE" in result.reason
                )
                assert len(evidence) == 1 and not pretrade_calls
                assert host.owner.stored_reservation_count_v1() == 0
                assert not host.owner.execution_links_v1()
                return
            if fault == "paper-contract-change":
                assert result.disposition == "BLOCKED"
                assert "PAPER_LIQUIDITY_CONTRACT_METADATA_CHANGED" in result.reason
                assert host.owner.active_sum_v1() == 0
                assert not host.owner.execution_links_v1()
                return
            (exact,) = (json.loads(path.read_bytes()) for path in evidence if ".exact" in path.name)
            assert exact["decision_id"] == initial["decision_id"] == result.decision_id
            if fault == "paper-thin":
                assert result.disposition == "BLOCKED"
                assert (
                    result.reason == exact["blocker"] == "ZKP_PAPER_EXECUTABLE_DEPTH_INSUFFICIENT"
                )
                assert host.owner.active_sum_v1() == 0
                assert not host.owner.execution_links_v1()
                return
            assert exact["blocker"] == "" and exact["risk_admitted"]
            assert Decimal(exact["quantity_contracts"]) == Decimal(result.envelope.quantity)

        assert mark_calls == [2, 2, 4, 6] and len(candle_calls) == 4
        assert result.polls == 4 and len(pretrade_calls) == 1
        cursor = load_current_productive_sidestate_confirmation_cursor_v1(candle_root)
        frame = cursor["entry_assessment_frame"]
        assert (
            json.loads(frame["components"]["parent"]["canonical"])["decision_id"]
            == result.decision_id
        )
        assert (
            cursor["cap61_confirmation_state"]["observation_acceptance_state"][
                "market_observation_epoch"
            ]["value"]
            == 3
        )
        if fault and fault not in {"prepared", "paper-brev", "paper-mmt"}:
            assert result.disposition == "BLOCKED", result.reason
            assert result.envelope is None and not host.owner.execution_links_v1()
            assert host.owner.active_sum_v1() == 0
            expected = (
                "ENTRY_PRETRADE_BINDING_MISMATCH"
                if fault == "foreign-cycle"
                else "VENUE_QUANTITY_EXCEEDS_MAXBUY"
            )
            assert result.reason == expected
            return

        assert result.disposition == "PRE_EXTERNAL_EFFECT", result
        assert host.owner.slot_capital_basis_v1("LANE_1").net_basis_usdc == Decimal("25")
        assert 0 < host.owner.active_slot_sum_v1("LANE_1") <= 25
        envelope = result.envelope
        assert envelope.instrument_id == native_id and envelope.side == "buy"
        link = host.owner.execution_links_v1()[result.reservation_id]
        assert link["phase"] == "PLAN_BOUND" and link["identity"] is None
        assert "external_effect_permit" not in link
        assert link["envelope"] == envelope.to_runtime_json_v1()
        assert len(host.owner.execution_links_v1()) == host.owner.stored_reservation_count_v1() == 1
        root = host_settings["root"] / "owner" / "reservations.sqlite3"
        inode = root.stat().st_ino
        stored_plan = host.owner.execution_plan_context_v1(result.reservation_id, envelope)
        assert stored_plan.order_environment == "INTERNAL_SIMULATED_EXECUTION"

    with closing(PortfolioBudgetHostV1(**host_settings, durable_mode="recover")) as reopened:
        second = run_offline_first_entry_start_v2(**(args | {"budget_host": reopened}))
        assert second.disposition == "ENTRY_ALREADY_DECIDED"
        assert len(pretrade_calls) == 1
        assert root.stat().st_ino == inode
        assert reopened.owner.stored_reservation_count_v1() == 1
        assert reopened.owner.execution_links_v1()[result.reservation_id] == link
