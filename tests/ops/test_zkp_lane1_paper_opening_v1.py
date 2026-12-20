"""Offline contracts for the exact public-data-to-Paper opening route."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
import multiprocessing
import os
from pathlib import Path
import socket
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from tests.ops._historical_slot_survival_v1 import historical_slot_scenario

from scripts.ops import run_zkp_lane1_paper_v1 as paper_cli
from scripts.ops.run_zkp_lane1_paper_v1 import preflight_zkp_paper_v1
from src.ops.bounded_peaktrade_system_composition_v1 import (
    zkp_paper_continuation_v1 as continuation,
)
from src.ops.bounded_peaktrade_system_composition_v1.paper_episode_outcome_v1 import (
    closed_paper_episode_ids_v1,
    read_paper_episode_outcome_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    collect_bound_paper_liquidity_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import ZkpPaperEntryV1
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    INSTRUMENT_ID,
    IRYS_PAPER_SLOT,
    NATIVE_ID,
    PAPER_FEE_RATE,
    UP_PAPER_SLOT,
    XperpPaperSlotV1,
    ZKP_PAPER_SLOT,
    bind_zkp_paper_market_v1,
    load_paper_liquidity_policy_v1,
    zkp_public_queries_v1,
)
from src.ops.exit_policy_producer_binding_v1.current_cursor_recovery_v1 import (
    require_current_cursor_continuity_v1,
)
from src.ops.exit_policy_producer_binding_v1.position_episode_binding_v1 import (
    IDENTITY_FILENAME,
    PositionEpisodeIdentityV1,
    PositionEpisodeScopeV1,
)
from src.ops.exit_policy_producer_binding_v1.simulated_accounting_entry_source_v1 import (
    recover_position_episode_from_simulated_accounting_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
    load_current_productive_sidestate_confirmation_cursor_v1,
)
from src.ops.full_core_live_path_composition_root_v1.fresh_pretrade_runtime_get_v1 import (
    FreshPretradeGetTransportResultV1,
)
from src.ops.p5_productive_layered_core_authority_seam_v1.occupied_mark_state_v1 import (
    restore_layered_core_episode_v1,
)
from src.ops.single_selected_future_runtime_binding_v1.constants_v1 import (
    CAPABILITY_ID,
    SCHEMA_VERSION,
)
from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1
from src.ops.single_selected_future_runtime_binding_v1.persistence_v1 import (
    persist_binding_evidence_atomic_v1,
)

REPO = Path(__file__).resolve().parents[2]
C1 = 1_700_000_040
DAY = 86400


def test_only_slot2_up_counts_acquisition_time_towards_the_next_poll():
    up = XperpPaperSlotV1("LANE_2", "UP", "310919")
    delay = paper_cli._next_poll_delay
    assert delay(up, captured=True, elapsed=0.08) == pytest.approx(0.12)
    assert delay(up, captured=True, elapsed=1.5) == 0
    assert delay(up, captured=False, elapsed=1.5) == 5
    assert delay(up, captured=False, elapsed=None) == 0
    assert delay(UP_PAPER_SLOT, captured=True, elapsed=1.5) == 5
    assert delay(XperpPaperSlotV1("LANE_2", "UP", "310912"), captured=True, elapsed=1.5) == 5


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("ZKP opening contract fixtures must remain offline")

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket.socket, "connect_ex", deny)


def _observations(
    step=0,
    *,
    direction=1,
    price=None,
    depth=100,
    spread_ticks=1,
    book_offset=Decimal(0),
    funding_cut=C1 + 1200,
    ct_mult=1,
    minimum=1,
    settled_rate=None,
    slot=ZKP_PAPER_SLOT,
):
    policy = load_paper_liquidity_policy_v1(REPO)
    now = C1 + 62 + step * 2 + 0.2
    event = str(int((now - 0.2) * 1000))
    acquired = datetime.fromtimestamp(now - 0.1, timezone.utc).isoformat()
    start_mark = Decimal("0.2032") if slot == UP_PAPER_SLOT else Decimal("0.0335")
    movement = Decimal("0.0018") if slot == UP_PAPER_SLOT else Decimal("0.00030")
    contract_size = 10
    if slot == IRYS_PAPER_SLOT:
        start_mark = Decimal("0.01765")
        movement = Decimal("0.00016")
        contract_size = 100
    mark = price if price is not None else start_mark + step * direction * movement
    tick = Decimal("0.00001")
    bid = mark + book_offset - spread_ticks * tick
    ask = mark + book_offset + spread_ticks * tick
    inst = {
        "instId": slot.native_id,
        "instType": slot.instrument_type,
        "instFamily": slot.family,
        "uly": slot.index_id,
        "ctType": "linear",
        "ctValCcy": slot.base_currency,
        "ctVal": str(contract_size),
        "ctMult": "1",
        "settleCcy": slot.settlement_currency,
        "state": "live",
        "lotSz": "1",
        "minSz": "1",
        "tickSz": str(tick),
        "maxMktSz": "400000",
    }
    inst.update(ctMult=str(ct_mult), minSz=str(minimum))
    contract_size *= ct_mult
    if slot.delivery_future:
        inst["expTime"] = "1947542400000"
    minute = (int(now) - C1 - 60) // 60
    closes = [
        str(start_mark * (1 + direction * Decimal("0.002") * (i - 99 + minute))) for i in range(100)
    ]
    trade = [
        [
            str((C1 + (i - 99 + minute) * 60) * 1000),
            *([price] * 4),
            "5",
            str(5 * contract_size),
            str(5 * contract_size * Decimal(price)),
            "1",
        ]
        for i, price in enumerate(closes)
    ]
    mark_history = [row[:5] + ["1"] for row in trade[-61:]]
    previous_funding = funding_cut if now >= funding_cut else funding_cut - 3600
    upcoming_funding = previous_funding + 3600
    midnight = int(now) // DAY * DAY
    daily = [
        [
            str((midnight - day * DAY) * 1000),
            "0.033",
            "0.034",
            "0.032",
            "0.033",
            "10000",
            str(10000 * contract_size),
            "3300",
            "1",
        ]
        for day in range(1, policy.adv_days + 1)
    ]
    rows = {
        "instrument": [inst],
        "tiers": [
            {
                "tier": "1",
                "instFamily": slot.family,
                "imr": "0.05",
                "mmr": "0.02",
                "maxLever": "20",
                "maxSz": "100000",
            }
        ],
        "adv": daily,
        "funding": [
            {
                "instId": slot.native_id,
                "instType": slot.instrument_type,
                "method": "current_period",
                "minFundingRate": "-0.003",
                "maxFundingRate": "0.003",
                "fundingRate": "0.0001",
                "prevFundingTime": str(previous_funding * 1000),
                "fundingTime": str(upcoming_funding * 1000),
                "nextFundingTime": str((upcoming_funding + 3600) * 1000),
                "ts": event,
            }
        ],
        "funding-history": [
            {
                "instId": slot.native_id,
                "instType": slot.instrument_type,
                "fundingTime": str(funding_cut * 1000),
                "fundingRate": "0.0001",
                "realizedRate": settled_rate,
            }
        ]
        if settled_rate is not None
        else [],
        "trade-candles": trade,
        "mark-candles": mark_history,
        "open-interest": [
            {
                "instId": slot.native_id,
                "ts": event,
                "oi": "2000",
                "oiCcy": str(2000 * contract_size),
            }
        ],
        "ticker": [
            {
                "instId": slot.native_id,
                "ts": event,
                "vol24h": "10000",
                "volCcy24h": str(10000 * contract_size),
            }
        ],
        "usdc-index": [
            {
                "instId": slot.index_id
                if slot.quote_currency == "USDC"
                else f"USDC-{slot.quote_currency}",
                "ts": event,
                "idxPx": "1",
            }
        ],
        "index": [{"instId": slot.index_id, "ts": event, "idxPx": str(mark)}],
        "book": [
            {
                "ts": event,
                "bids": [[str(bid), "5"]] + ([[str(bid - tick), str(depth)]] if depth else []),
                "asks": [[str(ask), "5"]] + ([[str(ask + tick), str(depth)]] if depth else []),
            }
        ],
        "mark": [
            {
                "instId": slot.native_id,
                "instType": slot.instrument_type,
                "ts": event,
                "markPx": str(mark),
            }
        ],
    }
    receipts = {}
    for name, (path, query) in zkp_public_queries_v1(policy.adv_days, slot=slot).items():
        payload = {"code": "0", "data": rows[name]}
        receipts[name] = FreshPretradeGetTransportResultV1(
            get_performed=True,
            method="GET",
            endpoint=f"{path}?{urlencode(query)}",
            http_status=200,
            payload=payload,
            auth_header_sent=False,
            transport_class="FIXTURE",
            venue_live_contact=True,
            historical_reuse=False,
            error_class="",
            body_sha256=sha256(json.dumps(payload).encode()).hexdigest(),
            acquired_at_utc=acquired,
        )
    return receipts, policy, now


def _market(step=0, *, slot=ZKP_PAPER_SLOT, **kwargs):
    receipts, policy, observed = _observations(step, slot=slot, **kwargs)
    return bind_zkp_paper_market_v1(receipts, policy=policy, observed_unix=observed, slot=slot)


def _against_position(cursor_root, direction):
    scope = restore_layered_core_episode_v1(cursor_root)
    move = max(3 * scope.scope.d_t, 0.00003)
    return Decimal(str(round(scope.running_reference.reference_price_r_t - direction * move, 5)))


def _seal_fixture(root, booking):
    paper_cli.immutable_json_v1(root / "window.json", {"started_at": C1, "duration_seconds": 7200})
    closeout = {
        "status": "WINDOW_ENDED_OCCUPIED",
        "authority": "NONE",
        "last_booking": booking,
        "orders_sent": 0,
        "permits_created": 0,
    }
    paper_cli.immutable_json_v1(root / "closeout.json", closeout)
    paper_cli.seal_xperp_paper_archive_v1(root, closeout)


@pytest.mark.parametrize("fault", ["gap", "units", "book-age", "wrong-query"])
def test_paper_inputs_reject_incompatible_evidence(fault):
    receipts, policy, observed = _observations()
    if fault == "gap":
        receipts["adv"].payload["data"].pop(3)
    elif fault == "units":
        receipts["adv"].payload["data"][0][6] = "1"
    elif fault == "book-age":
        receipts["book"].payload["data"][0]["ts"] = str((C1 - 1) * 1000)
    else:
        book = receipts["book"]
        receipts["book"] = replace(book, endpoint=book.endpoint.replace(NATIVE_ID, "BTC-USDT-SWAP"))
    with pytest.raises(ValueError, match="ZKP_PAPER_"):
        bind_zkp_paper_market_v1(receipts, policy=policy, observed_unix=observed)


@pytest.mark.parametrize("direction", [1, -1])
def test_original_double_play_entry_books_one_liquid_paper_fill(tmp_path, direction):
    first = _market(direction=direction)
    preflight = preflight_zkp_paper_v1(market=first)
    assert preflight["session_started"] is False
    assert preflight["current_book_admitted_on_both_sides"]
    root = tmp_path.resolve() / "paper-unit"
    session = ZkpPaperEntryV1(
        root=root,
        repo=REPO,
        revision="f" * 40,
        initial_market=first,
        duration=7200,
    )
    for step in range(7):
        market = _market(step, direction=direction)
        result = session.step_v1(market, clock=lambda: market.observed_unix + 0.01)
        if result["status"] == "FIRST_FILL_BOOKED":
            break
    assert result["status"] == "FIRST_FILL_BOOKED", result
    fill = result["fill"]
    assert fill["side"] == ("BUY" if direction == 1 else "SELL")
    assert Decimal(fill["fee"]) == Decimal(fill["notional"]) * PAPER_FEE_RATE
    assert Decimal(fill["quantity"]) > 5
    opening = json.loads((root / "opening-plan.json").read_bytes())
    assert opening["liquidity"]["risk_admitted"] is True
    assert opening["intent"]["submission_authorized"] is False
    assert fill["fill_price"] == opening["liquidity"]["open_price_usd"]
    assert result["accounting"]["fill_count"] == 1
    assert result["orders_sent"] == result["permits_created"] == 0
    (source,) = tuple((root / "episode-sources").glob("*.json"))
    episode_root = root / "episodes" / result["episode_id"]
    raw_identity = json.loads((episode_root / IDENTITY_FILENAME).read_bytes())["identity"]
    raw_identity["account_scope"] = PositionEpisodeScopeV1(**raw_identity["account_scope"])
    episode = recover_position_episode_from_simulated_accounting_v1(
        identity=PositionEpisodeIdentityV1(**raw_identity),
        source_path=source,
        state_root=episode_root,
        repository_sha=session.revision,
        config_digest=session.episode_config_digest,
        writer_session_id=root.name,
    )
    cursor = load_current_productive_sidestate_confirmation_cursor_v1(session.cursor_root)
    require_current_cursor_continuity_v1(
        episode=episode, incoming=cursor, store_root=session.cursor_root
    )
    assert result["c1_publication"]["c1_open_unix"] == C1
    saved = (root / "opening-fill.json").read_bytes()
    with pytest.raises(ValueError, match="OPENING_ALREADY_RETAINED"):
        session.step_v1(market, clock=lambda: market.observed_unix)
    assert (root / "opening-fill.json").read_bytes() == saved


def test_opening_quantity_is_limited_to_executable_depth(tmp_path):
    market = _market()
    root = tmp_path.resolve() / "paper-thin"
    session = ZkpPaperEntryV1(
        root=root, repo=REPO, revision="f" * 40, initial_market=market, duration=7200
    )
    for step in range(7):
        market = _market(step, depth=0)
        result = session.step_v1(market, clock=lambda: market.observed_unix + 0.01)
        if result["status"] == "FIRST_FILL_BOOKED":
            break
    assert result["status"] == "FIRST_FILL_BOOKED", result
    opening = json.loads((root / "opening-plan.json").read_bytes())
    assert Decimal(result["fill"]["quantity"]) == 5
    assert Decimal(opening["market_precheck"]["BUY"]["quantity_cap_contracts"]) == 5
    assert opening["liquidity"]["risk_admitted"]
    assert session.accounting.portfolio_state().fill_count == 1


def test_wide_spread_and_stale_market_wait_before_core(tmp_path):
    root = tmp_path.resolve() / "paper-market-wait"
    wide = _market(spread_ticks=15)
    session = ZkpPaperEntryV1(
        root=root, repo=REPO, revision="f" * 40, initial_market=wide, duration=7200
    )
    stale = _market()
    expired = session.step_v1(stale, clock=lambda: stale.observed_unix + 60)
    assert expired["reason"] == "ZKP_PAPER_MARKET_EXPIRED_AT_CHECK"
    for step in range(3):
        wide = _market(step, spread_ticks=15)
        result = session.step_v1(wide, clock=lambda: wide.observed_unix + 0.01)
        assert result["status"] == "WAITING_FOR_LIQUID_MARKET"
        for check in result["market_precheck"].values():
            assert Decimal(check["spread_bps"]) > Decimal(check["spread_limit_bps"]) == 25
            assert check["reason_codes"] == ["ZKP_PAPER_SPREAD_LIMIT"]
            assert check["quantity_cap_contracts"] is None
    assert session.accounting.portfolio_state().fill_count == 0
    assert not (root / "opening-plan.json").exists()
    assert not (root / "decisions").exists()
    assert not session.cursor_root.exists()

    for step in range(3, 10):
        market = _market(step)
        result = session.step_v1(market, clock=lambda: market.observed_unix + 0.01)
        if result["status"] == "FIRST_FILL_BOOKED":
            break
        assert session.accounting.portfolio_state().fill_count == 0
    assert result["status"] == "FIRST_FILL_BOOKED", result
    assert result["fill"]["side"] == "BUY"


def test_liquid_opposite_side_does_not_override_core(tmp_path):
    root = tmp_path.resolve() / "paper-asymmetric-book"
    market = _market()
    session = ZkpPaperEntryV1(
        root=root, repo=REPO, revision="f" * 40, initial_market=market, duration=7200
    )
    for step in range(7):
        market = _market(step, book_offset=Decimal("0.00025"))
        result = session.step_v1(market, clock=lambda: market.observed_unix + 0.01)
        if result.get("decision_outcome") == "enter_long":
            break
    assert result["decision_outcome"] == "enter_long", result
    assert result["status"] == "BLOCKED"
    assert result["market_precheck"]["SELL"]["risk_admitted"]
    assert result["reason_codes"] == ["ZKP_PAPER_SLIPPAGE_LIMIT"]
    assert session.accounting.portfolio_state().fill_count == 0
    assert not (root / "opening-plan.json").exists()


def test_liquidity_rejects_adverse_book_impact_and_volume_participation():
    market = _market()
    asks = (market.book.asks[0], (market.mark + Decimal("0.00050"), Decimal(100)))
    market = replace(market, book=replace(market.book, asks=asks))
    check = market.assess_opening_liquidity_v1(side="BUY")
    quantity = Decimal(check["quantity_cap_contracts"])
    assert quantity > 5
    assert market.assess_quantity_v1(side="BUY", quantity=quantity)["risk_admitted"]
    assert market.assess_quantity_v1(side="BUY", quantity=quantity + 1)["reason_codes"] == [
        "ZKP_PAPER_SLIPPAGE_LIMIT"
    ]
    market = replace(market, adv_usd=Decimal("10"))
    assert market.assess_opening_liquidity_v1(side="BUY")["quantity_cap_contracts"] == "2"
    result = market.assess_quantity_v1(side="BUY", quantity=Decimal(50))
    assert result["risk_admitted"] is False
    assert result["reason_codes"] == [
        "ZKP_PAPER_SLIPPAGE_LIMIT",
        "ZKP_PAPER_ADV_PARTICIPATION_LIMIT",
    ]


@pytest.mark.parametrize("slot", [ZKP_PAPER_SLOT, UP_PAPER_SLOT, IRYS_PAPER_SLOT])
@pytest.mark.usefixtures("n1_path_reservation")
def test_operator_preflight_stays_outside_paper_state(tmp_path, monkeypatch, capsys, slot):
    root = tmp_path.resolve() / "input-evidence"

    def capture(*args, slot=ZKP_PAPER_SLOT, **kwargs):
        return _market(slot=slot)

    monkeypatch.setattr(paper_cli, "_capture", capture)

    def reject_run(*args, **kwargs):
        pytest.fail("the preflight entrypoint attempted to open a session")

    monkeypatch.setattr(paper_cli, "_run", reject_run)
    args = ["preflight", "--evidence-root", str(root)]
    if slot != ZKP_PAPER_SLOT:
        config = tmp_path / "slot-config.json"
        selection = {
            "lane": slot.lane_id,
            "canonical_instrument_id": slot.instrument_id,
            "native_instrument_id": slot.native_id,
            "surface": "PAPER_EXCHANGE",
            "authority": "NONE",
        }
        config.write_text(
            json.dumps({**selection, "native_instrument_id": ZKP_PAPER_SLOT.native_id})
        )
        with pytest.raises(SystemExit) as error:
            paper_cli.main([*args, "--slot-config", str(config)])
        assert error.value.code == 2
        assert f"{slot.base_currency}_PAPER_SLOT_CONFIG_MISMATCH" in capsys.readouterr().err
        assert not root.exists()
        config.write_text(json.dumps(selection))
        args += ["--slot-config", str(config)]
    assert paper_cli.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["session_started"] is False
    assert result["lane_id"] == slot.lane_id
    assert result["native_instrument_id"] == slot.native_id
    assert set(path.name for path in root.iterdir()) == {"preflight.json"}


def _persist_cap24_selection(root, *, alternate=False):
    bound = BoundInstrumentV1(
        instrument_id=(
            "okx_eea:linear_perpetual:MMT:USDT:USDT:perp" if alternate else INSTRUMENT_ID
        ),
        venue_native_id="MMT-USDT-SWAP" if alternate else NATIVE_ID,
        ranking_snapshot_id="ranking",
        ranking_integrity_digest="d" * 64,
        universe_snapshot_id="universe",
        selection_id="second-selection" if alternate else "first-selection",
        selection_integrity_digest=("b" if alternate else "a") * 64,
        selection_state="SELECTED_ACTIVE",
    )
    persist_binding_evidence_atomic_v1(
        evidence_root=root,
        evidence={
            **bound.to_dict(),
            "capability_id": CAPABILITY_ID,
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "hard_stop": False,
            "bound": bound.to_dict(),
        },
        result={"ok": True},
    )
    return bound


@pytest.mark.usefixtures("n1_path_reservation")
def test_cap24_preflight_measures_the_new_contract_after_selection(tmp_path, monkeypatch, capsys):
    cap24 = tmp_path / "cap24"
    requests = []
    current = _persist_cap24_selection(cap24)
    observations, _, now = _observations()

    class FixtureTransport:
        def __init__(self, *, timeout_seconds, max_request_count):
            assert max_request_count == 4

        def get(self, *, endpoint, auth_required, pretrade_decision_id, get_cache_policy):
            assert auth_required is False
            url = urlsplit(endpoint)
            native = current.venue_native_id
            assert parse_qs(url.query)["instId"] == [native]
            requests.append((native, url.path, pretrade_decision_id))
            key = {
                "/api/v5/public/instruments": "instrument",
                "/api/v5/public/mark-price": "mark",
                "/api/v5/market/candles": "adv",
                "/api/v5/market/books": "book",
            }[url.path]
            payload = json.loads(json.dumps(observations[key].payload))
            row = payload["data"][0]
            if key in {"instrument", "mark", "book"}:
                row["instId"] = native
            if native != NATIVE_ID and key == "mark":
                row["instType"] = parse_qs(url.query)["instType"][0]
            if native != NATIVE_ID and key == "instrument":
                assert parse_qs(url.query)["instType"] == ["SWAP"]
                row.update(
                    instType="SWAP", ctValCcy="MMT", settleCcy="USDT", lotSz=".5", minSz=".5"
                )
            body = json.dumps(payload).encode()
            result = replace(
                observations[key],
                endpoint=endpoint,
                pretrade_decision_id=pretrade_decision_id,
                payload=payload,
                body_sha256=sha256(body).hexdigest(),
            )
            self.raw_response_sink_v1(result=result, body=body)
            return result

    def collect(*args, **kwargs):
        return collect_bound_paper_liquidity_v1(*args, **kwargs, clock=lambda: now)

    monkeypatch.setattr(paper_cli, "FullCoreProductiveReadOnlyGetTransportV1", FixtureTransport)
    monkeypatch.setattr(paper_cli, "collect_bound_paper_liquidity_v1", collect)
    for alternate in (False, True):
        if alternate:
            current = _persist_cap24_selection(cap24, alternate=True)
            observations, _, now = _observations(spread_ticks=15)
        output = tmp_path / current.selection_id
        assert (
            paper_cli.main(
                ["preflight", "--cap24-evidence-root", str(cap24), "--evidence-root", str(output)]
            )
            == 0
        )
        actual = json.loads(capsys.readouterr().out)
        assert actual == json.loads((output / "preflight.json").read_bytes())
        assert actual["lane_id"] == "LANE_1"
        assert actual["instrument_id"] == current.instrument_id
        assert actual["selection_integrity_digest"] == current.selection_integrity_digest
        assert actual["session_started"] is False
        assert actual["authority"] == "NONE"
        assert actual["quote_asset"] == ("USDT" if alternate else "USD")
        check = actual["liquidity_at_minimum_quantity"]["BUY"]
        assert Decimal(check["quantity_contracts"]) == (Decimal(".5") if alternate else Decimal(1))
        assert check["risk_admitted"] is not alternate
        assert check["reason_codes"] == (["ZKP_PAPER_SPREAD_LIMIT"] if alternate else [])
        assert {native for native, _, _ in requests[-4:]} == {current.venue_native_id}
    assert len(requests) == 8 and requests[0][2] != requests[4][2]


@pytest.mark.usefixtures("n1_path_reservation")
def test_cap24_preflight_discards_measurement_if_binding_changes_during_capture(
    tmp_path, monkeypatch, capsys
):
    cap24 = tmp_path / "cap24"
    first = _persist_cap24_selection(cap24)

    def capture(policy, *, label, output, bound):
        assert bound == first
        _persist_cap24_selection(cap24, alternate=True)
        return {}

    monkeypatch.setattr(paper_cli, "_capture", capture)
    output = tmp_path / "output"
    with pytest.raises(SystemExit, match="2"):
        paper_cli.main(
            ["preflight", "--cap24-evidence-root", str(cap24), "--evidence-root", str(output)]
        )
    assert "PAPER_LIQUIDITY_CAP24_SELECTION_CHANGED" in capsys.readouterr().err
    assert not (output / "preflight.json").exists()


@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize("slot", [ZKP_PAPER_SLOT, UP_PAPER_SLOT, IRYS_PAPER_SLOT])
def test_occupied_paper_books_one_net_fill_and_cold_resumes(tmp_path, direction, slot, monkeypatch):
    timestamps = tmp_path / "confirmations"
    monkeypatch.setenv("PEAK_TRADE_UP_PAPER_CONFIRMATION_DIR", str(timestamps))
    root = tmp_path.resolve() / "paper-net"
    args = dict(root=root, repo=REPO, revision="f" * 40, slot=slot)
    opened = ZkpPaperEntryV1(
        **args, initial_market=_market(direction=direction, slot=slot), duration=7200
    )
    for i in range(7):
        market = _market(i, direction=direction, slot=slot)
        initial = opened.step_v1(market, clock=lambda: market.observed_unix + 0.01)
        if initial["status"] == "FIRST_FILL_BOOKED":
            break
    assert initial["status"] == "FIRST_FILL_BOOKED"
    session = continuation.ZkpPaperContinuationV1(**args)
    assert session.last_receipt == initial
    assert session.cursor_root.name == slot.lane_id
    assert set(path.name for path in session.cursor_root.parent.iterdir()) == {slot.lane_id}
    if slot != ZKP_PAPER_SLOT:
        with pytest.raises(ValueError, match="ZKP_PAPER_ORIGINAL_PROFILE_REQUIRED"):
            continuation.ZkpPaperContinuationV1(**{**args, "slot": ZKP_PAPER_SLOT})
    held = _market(i + 1, direction=direction, slot=slot)
    hold = session.step_v1(held, clock=lambda: held.observed_unix + 0.01)
    assert hold["status"] == "WAIT", hold
    assert session.step_v1(held)["status"] == "WAITING_FOR_NEW_MARK"
    same_ms = _market(
        i + 1, direction=direction, slot=slot, price=held.mark + direction * Decimal("0.00001")
    )
    assert same_ms.market_event_unix == held.market_event_unix
    changed = session.step_v1(same_ms, clock=lambda: same_ms.observed_unix + 0.01)
    assert changed["status"] == "WAIT", changed
    assert changed["trading_epoch"] == hold["trading_epoch"] + 1
    assert session.step_v1(held)["status"] == "WAITING_FOR_NEW_MARK"
    assert session.step_v1(same_ms)["status"] == "WAITING_FOR_NEW_MARK"
    switch_price = _against_position(session.cursor_root, direction)
    thin = _market(i + 2, direction=direction, slot=slot, price=switch_price, depth=0)
    blocked = session.step_v1(thin, clock=lambda: thin.observed_unix + 0.01)
    assert blocked["status"] == "REVERSAL_BLOCKED", blocked
    assert blocked["reason_codes"] == ["ZKP_PAPER_EXECUTABLE_DEPTH_INSUFFICIENT"]
    assert session.accounting.fill_order == [initial["fill"]["fill_id"]]
    retry = _market(i + 3, direction=direction, slot=slot, price=switch_price, depth=1000)

    def interrupted_writer():
        session = continuation.ZkpPaperContinuationV1(**args)
        retain = continuation.immutable_json_v1

        def exit_after_commit(path, value):
            retain(path, value)
            if path.parent.name == "reversals":
                os._exit(73)

        continuation.immutable_json_v1 = exit_after_commit
        session.step_v1(retry, clock=lambda: retry.observed_unix + 0.01)

    process = multiprocessing.get_context("fork").Process(target=interrupted_writer)
    process.start()
    process.join(10)
    if process.is_alive():
        process.kill()
        process.join()
    assert process.exitcode == 73
    (booking_path,) = (root / "reversals").glob("*.json")
    assert sorted(p.name for p in (root / "episodes").iterdir()) == [initial["episode_id"]]
    before_recovery = load_current_productive_sidestate_confirmation_cursor_v1(session.cursor_root)
    booked_bytes = booking_path.read_bytes()
    cold = continuation.ZkpPaperContinuationV1(**args)
    receipt = cold.last_receipt
    assert not timestamps.exists()  # recovery readback cannot timestamp the original confirmation
    assert receipt["status"] == "NET_REVERSAL_BOOKED"
    assert receipt["lane_id"] == slot.lane_id and receipt["fill"]["instrument_id"] == slot.native_id
    assert receipt["previous_episode_id"] == initial["episode_id"]
    assert receipt["episode_id"] != initial["episode_id"]
    assert Decimal(receipt["current_contracts"]) * direction > 0
    assert Decimal(receipt["target_contracts"]) * direction < 0
    assert Decimal(receipt["fill"]["quantity"]) == abs(
        Decimal(receipt["target_contracts"]) - Decimal(receipt["current_contracts"])
    )
    assert receipt["accounting"]["fill_count"] == 2
    assert Decimal(receipt["accounting"]["cumulative_fees"]) == (
        Decimal(initial["fill"]["fee"]) + Decimal(receipt["fill"]["fee"])
    )
    assert Decimal(receipt["fill"]["fee"]) == Decimal(receipt["fill"]["notional"]) * PAPER_FEE_RATE
    assert receipt["orders_sent"] == receipt["permits_created"] == 0
    assert (
        load_current_productive_sidestate_confirmation_cursor_v1(cold.cursor_root)
        == before_recovery
    )
    repeated = continuation.ZkpPaperContinuationV1(**args)
    assert repeated.last_receipt == receipt
    assert repeated.step_v1(retry)["status"] == "WAITING_FOR_NEW_MARK"
    assert booking_path.read_bytes() == booked_bytes
    following = _market(i + 4, direction=direction, slot=slot, price=switch_price)
    resumed = repeated.step_v1(following, clock=lambda: following.observed_unix + 0.01)
    assert resumed["status"] == "WAIT", resumed
    assert resumed["episode_id"] == receipt["episode_id"]
    assert resumed["trading_epoch"] == receipt["trading_epoch"] + 1
    assert repeated.accounting.portfolio_state().fill_count == 2
    back = _market(
        i + 5,
        direction=direction,
        slot=slot,
        price=_against_position(cold.cursor_root, -direction),
        depth=1000,
    )
    second = repeated.step_v1(back, clock=lambda: back.observed_unix + 0.01)
    assert second["status"] == "NET_REVERSAL_BOOKED", second
    assert Decimal(second["target_contracts"]) * direction > 0
    assert second["current_contracts"] == receipt["target_contracts"]
    assert second["previous_episode_id"] == receipt["episode_id"]
    assert second["accounting"]["fill_count"] == 3
    assert continuation.ZkpPaperContinuationV1(**args).last_receipt == second
    if slot == UP_PAPER_SLOT:
        (stamp,) = timestamps.glob("*.json")
        measured = json.loads(stamp.read_bytes())
        assert measured["fill_id"] == second["fill"]["fill_id"]
        assert measured["result_digest"] == continuation.canonical_digest_v1(second)
    else:
        assert not timestamps.exists()
    _seal_fixture(root, second)
    assert closed_paper_episode_ids_v1(root) == (initial["episode_id"], receipt["episode_id"])
    first, following = (
        read_paper_episode_outcome_v1(root, episode, expected_lane_id=slot.lane_id)
        for episode in (initial["episode_id"], receipt["episode_id"])
    )
    close_leg, open_leg = first["fill_bindings"][-1], following["fill_bindings"][0]
    assert close_leg["fill_id"] == open_leg["fill_id"] == receipt["fill"]["fill_id"]
    assert close_leg["decision_id"] == open_leg["decision_id"] == receipt["decision_id"]
    assert (close_leg["episode_fill_role"], open_leg["episode_fill_role"]) == ("CLOSE", "OPEN")
    for field, original_field in (
        ("fee", "fee"),
        ("episode_contracts", "quantity"),
        ("notional", "notional"),
        ("slippage", "slippage_cost"),
    ):
        assert Decimal(close_leg[field]) + Decimal(open_leg[field]) == Decimal(
            receipt["fill"][original_field]
        )


@pytest.mark.parametrize(
    "slot",
    [
        ZKP_PAPER_SLOT,
        UP_PAPER_SLOT,
        IRYS_PAPER_SLOT,
        XperpPaperSlotV1("LANE_2", "UP", "310919"),
        XperpPaperSlotV1("LANE_5", "OL", "310912"),
    ],
)
@pytest.mark.usefixtures("n1_path_reservation")
@pytest.mark.parametrize("historical", [False, True], ids=["current", "historical"])
def test_bounded_driver_continues_after_opening_and_leaves_position_at_end(
    tmp_path, monkeypatch, slot, historical
):
    from contextlib import nullcontext

    tmp_path = tmp_path.resolve()
    root = tmp_path / "paper" / (slot.lane_id.lower() + "-fixture")
    root.parent.mkdir()
    elapsed = 0
    index = 0
    initial = _market(slot=slot)
    latest = initial
    lane = root / "flat-entry-mark-v2" / slot.lane_id

    def capture(policy, *, label, output):
        nonlocal index, latest, elapsed
        # Advance the clock for acquisition as well as for any remaining sleep.
        elapsed += 1.0
        index += 1
        price = None
        if (root / "opening-fill.json").is_file():
            price = latest.mark if (root / "reversals").exists() else _against_position(lane, 1)
        latest = _market(index, price=price, depth=1000, slot=slot)
        return latest

    def sleep(seconds):
        nonlocal elapsed
        elapsed += seconds

    monkeypatch.setattr(paper_cli, "monotonic", lambda: elapsed)
    monkeypatch.setattr(paper_cli, "time", lambda: latest.observed_unix + 0.01)
    monkeypatch.setattr(paper_cli, "sleep", sleep)
    ranked = slot not in (ZKP_PAPER_SLOT, UP_PAPER_SLOT, IRYS_PAPER_SLOT)
    assignment = BoundInstrumentV1(
        instrument_id=slot.instrument_id,
        venue_native_id=slot.native_id,
        selection_id="original-cap24-fixture",
        selection_integrity_digest="1" * 64,
        ranking_snapshot_id="original-ranking",
        ranking_integrity_digest="2" * 64,
        universe_snapshot_id="original-universe",
        selection_state="SELECTED_ACTIVE" if ranked else "SELECTED",
    )
    config = None
    if ranked:
        from types import SimpleNamespace
        from src.ops import ranked_slot_run_source_v1 as owner

        start = datetime.fromtimestamp(initial.observed_unix, timezone.utc)
        selected = SimpleNamespace(
            instrument_id=slot.instrument_id,
            venue_native_id=slot.native_id,
            selected_rank=int(slot.lane_id[-1]),
            selection_id=assignment.selection_id,
            integrity_digest=assignment.selection_integrity_digest,
            ranking_snapshot_id=assignment.ranking_snapshot_id,
            ranking_integrity_digest=assignment.ranking_integrity_digest,
            state=assignment.selection_state,
            valid_from=start.isoformat(),
            valid_until=(start + timedelta(hours=1)).isoformat(),
        )
        original = owner.RankedRunSlotV1(
            slot.lane_id,
            selected,
            SimpleNamespace(
                instrument_type="FUTURES",
                contract_type="linear_dated_future",
                quote_currency="USD",
                settlement_currency="USD",
                base_currency=slot.base_currency,
                venue_native_inst_id=slot.native_id,
                canonical_instrument_id=slot.instrument_id,
            ),
            assignment.universe_snapshot_id,
            "fixture-publication",
        )
        config = dict(
            lane=slot.lane_id,
            surface="PAPER_EXCHANGE",
            authority="NONE",
            session_id=root.name,
            canonical_instrument_id=slot.instrument_id,
            native_instrument_id=slot.native_id,
            n5_source=dict(
                transition_id=original.transition_id,
                selection_id=assignment.selection_id,
                selection_digest=assignment.selection_integrity_digest,
            ),
        )
        monkeypatch.setattr(owner, "read_ranked_run_slot_v1", lambda config: original)
        with pytest.raises(ValueError, match="OUTSIDE_SELECTION_WINDOW"):
            original.require_current_v1((start + timedelta(hours=2)).timestamp())
    with historical_slot_scenario() if historical else nullcontext():
        result = paper_cli._run(
            root,
            initial,
            policy=initial.policy,
            duration=40,
            started_at=initial.observed_unix,
            deadline=40,
            revision="f" * 40,
            capture=capture,
            card_assignment=assignment,
            ranked_config=config,
        )
    cards = root / "instrument-cards" / slot.lane_id
    retained = [
        json.loads(p.read_bytes())["body"] for p in (cards / "versions").glob("*/decision.json")
    ]
    evaluated = [row for row in retained if row["master_v2"] is not None]
    assert len(evaluated) > 1
    assert len({row["version"] for row in retained}) > 1
    for row in evaluated:
        assert row["ranking_binding"] == assignment.to_dict()
        assert row["slot_identity"]["lane_id"] == slot.lane_id
        assert row["assignment_status"] == "ORIGINAL_CAP24_ASSIGNMENT_CARRIED"
        context = row["master_v2"]["prepared_input"]["canonical_market_context"]
        assert context["instrument_id"] == slot.instrument_id
        assert context["mark_price"] == row["market"]["mark_price"]
        assert context["index_price"] == row["market"]["index_price"]
        assert context["volume"] == row["market"]["volume_contracts_24h"]
        assert context["open_interest"] == row["market"]["open_interest_contracts"]
        assert context["funding_rate"] == row["market"]["funding_rate"]
        assert row["master_v2"]["decision"] is not None
    assert json.loads((cards / "latest.json").read_bytes())["body"]["status"] == "BLOCKED"
    initial_result = json.loads((root / "initial-result.json").read_bytes())
    assert initial_result["market_precheck"]["BUY"]["risk_admitted"]
    if not historical:
        assert result["status"] == "WINDOW_ENDED_BEFORE_FIRST_FILL"
        assert result["last_booking"] is None
        assert result["orders_sent"] == result["permits_created"] == 0
        assert not (root / "opening-plan.json").exists()
        assert not (root / "opening-fill.json").exists()
        decisions = [row["master_v2"]["decision"] for row in evaluated]
        assert any(
            d["decision_outcome"] == "blocked"
            and "SURVIVAL_GROSS_EDGE_SOURCE_MISSING" in d["reason"]
            for d in decisions
        )
        return
    assert result["status"] == "WINDOW_ENDED_OCCUPIED", result
    booking = result["last_booking"]
    assert booking["status"] == "NET_REVERSAL_BOOKED", booking
    assert booking["accounting"]["fill_count"] == 2
    assert booking["accounting"]["positions"][0]["side"].lower() == "short"
    assert booking["fill"]["instrument_id"] == slot.native_id
    assert len(list((root / "reversals").glob("*.json"))) == 1
    before = load_current_productive_sidestate_confirmation_cursor_v1(lane)
    manifest = root / "MANIFEST.sha256"
    original = manifest.read_bytes()
    manifest.unlink()
    recovered = paper_cli._resume(
        root, policy=initial.policy, revision="f" * 40, capture=capture, slot=slot
    )
    assert recovered == result
    assert manifest.read_bytes() == original
    assert load_current_productive_sidestate_confirmation_cursor_v1(lane) == before

    (episode_id,) = closed_paper_episode_ids_v1(root)
    assert episode_id == booking["previous_episode_id"]
    with pytest.raises(ValueError, match="EPISODE_NOT_CLOSED"):
        read_paper_episode_outcome_v1(root, booking["episode_id"])
    measurement = read_paper_episode_outcome_v1(root, episode_id, expected_lane_id=slot.lane_id)
    assert (measurement["lane_id"], measurement["instrument_id"]) == (
        slot.lane_id,
        slot.instrument_id,
    )
    assert measurement["fill_bindings"][-1]["decision_id"] == booking["decision_id"]
    assert Decimal(measurement["fees"]) < Decimal(booking["accounting"]["cumulative_fees"])

    from scripts.ops import paper_episode_learning_handoff_v1 as learning

    if ranked:
        assert (
            json.loads((root / "paper-profile.json").read_bytes())["n5_assignment"][
                "selection_digest"
            ]
            == assignment.selection_integrity_digest
        )

    for verify in (False, True):
        with pytest.raises(ValueError, match="TEST_MODE_EVIDENCE_EXCLUDED"):
            learning.paper_episode_learning_handoff_v1(
                archive_root=root,
                episode_id=episode_id,
                expected_lane_id=slot.lane_id,
                output_root=tmp_path / "learning",
                verify=verify,
            )
    assert not (tmp_path / "learning").exists()
    from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
        offline_test_intake_v1,
    )

    with offline_test_intake_v1("PAPER_EXCHANGE"):
        source = dict(
            archive_root=root,
            episode_id=episode_id,
            expected_lane_id=slot.lane_id,
            output_root=tmp_path / "learning",
        )
        exported = learning.paper_episode_learning_handoff_v1(**source)
        assert exported == learning.paper_episode_learning_handoff_v1(**source, verify=True)
        assert (
            exported["learning_evidence"]["outcome_semantic_class"]
            == "PAPER_SIMULATED_POSITION_OUTCOME"
        )
    from scripts.ops import run_recurrent_offline_research_v1 as worker
    from src.experiments.canonical_experiment_identity_v1 import CanonicalCodeProvenanceV1

    shadow = tmp_path / "shadow-unused"
    followups = tmp_path / "followups-unused"
    shadow.mkdir()
    followups.mkdir()
    campaign = worker.ResearchCampaignV1(
        state=tmp_path / "research",
        paper_runs=root.parent,
        shadow_runs=shadow,
        shadow_follow_ups=followups,
        research_inputs={},
        jobs_per_tick=2,
        history_jobs=1,
        retry_seconds=30,
    )
    result = worker.tick_test_archive_v1(
        campaign, code=CanonicalCodeProvenanceV1("b" * 40, "CLEAN")
    )
    assert [job["status"] for job in result["jobs"]] == ["WAITING_FOR_RESEARCH_INPUT"], result
    assert result["jobs"][0]["source"]["episode"] == episode_id
    assert manifest.read_bytes() == original
    reversal_path = next((root / "reversals").glob("*.json"))
    reversal_path.write_bytes(reversal_path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="MANIFEST_INVALID"):
        read_paper_episode_outcome_v1(root, episode_id, expected_lane_id=slot.lane_id)


@pytest.mark.parametrize("direction", [1, -1])
def test_funding_at_settlement_survives_process_loss_and_double_play_continues(tmp_path, direction):
    root = tmp_path.resolve() / "paper-funded"
    args = dict(root=root, repo=REPO, revision="f" * 40)
    cut = C1 + 120

    def market(step, **kwargs):
        return _market(step, direction=direction, funding_cut=cut, **kwargs)

    opened = ZkpPaperEntryV1(**args, initial_market=market(0), duration=7200)
    for i in range(7):
        opening_tick = market(i)
        initial = opened.step_v1(opening_tick, clock=lambda: opening_tick.observed_unix + 0.01)
        if initial["status"] == "FIRST_FILL_BOOKED":
            break
    assert initial["status"] == "FIRST_FILL_BOOKED"
    occupied = continuation.ZkpPaperContinuationV1(**args)
    held = market(28, price=market(i + 1).mark, settled_rate="0.0012")
    waiting = occupied.step_v1(held, clock=lambda: held.observed_unix + 0.01)
    assert waiting["status"] == "WAIT", waiting
    before = load_current_productive_sidestate_confirmation_cursor_v1(occupied.cursor_root)
    before_equity = occupied.accounting.portfolio_state().equity
    # Even a published history row before the cut never creates a debit/credit.
    assert not occupied.accounting.funding_events
    after_cut = market(29, price=held.mark, settled_rate="")
    assert occupied.step_v1(after_cut)["status"] == "FUNDING_WAIT"
    assert not (root / "funding").exists()
    assert load_current_productive_sidestate_confirmation_cursor_v1(occupied.cursor_root) == before

    settlement_tick = market(30, price=held.mark, settled_rate="0.0012")

    def interrupted_writer():
        session = continuation.ZkpPaperContinuationV1(**args)
        retain = continuation.immutable_json_v1

        def exit_after_commit(path, value):
            retain(path, value)
            if path.parent.name == "funding":
                os._exit(74)

        continuation.immutable_json_v1 = exit_after_commit
        session.step_v1(settlement_tick, clock=lambda: settlement_tick.observed_unix + 0.01)

    process = multiprocessing.get_context("fork").Process(target=interrupted_writer)
    process.start()
    process.join(10)
    if process.is_alive():
        process.kill()
        process.join()
    assert process.exitcode == 74
    (funding_path,) = (root / "funding").glob("*.json")
    booked = funding_path.read_bytes()
    cold = continuation.ZkpPaperContinuationV1(**args)
    assert load_current_productive_sidestate_confirmation_cursor_v1(cold.cursor_root) == before
    receipt = cold.last_funding
    original_position = Decimal(initial["fill"]["quantity"])
    boundary_mark = Decimal("0.033567" if direction == 1 else "0.033433")
    expected = -direction * original_position * 10 * boundary_mark * Decimal("0.0012")
    assert receipt["terms"]["event_time_unix"] == cut
    assert receipt["terms"]["observed_unix"] > cut
    assert Decimal(receipt["terms"]["preceding_mark_close_usd"]) == boundary_mark
    assert Decimal(receipt["amount_usd"]) == expected
    assert cold.accounting.portfolio_state().equity == before_equity + expected
    assert list(cold.accounting.funding_events) == [receipt["event_id"]]
    assert cold.accounting.funding_events[receipt["event_id"]]["applied_after_fill_count"] == 1
    assert cold.accounting.portfolio_state().fill_count == 1

    # A second readback plus the same official history advances Core, not funding.
    replay = continuation.ZkpPaperContinuationV1(**args)
    assert replay.last_funding == receipt
    resumed = replay.step_v1(settlement_tick, clock=lambda: settlement_tick.observed_unix + 0.01)
    assert resumed["status"] == "WAIT", resumed
    assert resumed["trading_epoch"] == before["trading_epoch"] + 1
    assert resumed["episode_id"] == initial["episode_id"]
    switch = market(
        31,
        price=_against_position(replay.cursor_root, direction),
        depth=1000,
        settled_rate="0.0012",
    )
    reversal = replay.step_v1(switch, clock=lambda: switch.observed_unix + 0.01)
    assert reversal["status"] == "NET_REVERSAL_BOOKED", reversal
    assert Decimal(reversal["target_contracts"]) * direction < 0
    assert Decimal(reversal["accounting"]["funding_pnl"]) == expected
    restarted = continuation.ZkpPaperContinuationV1(**args)
    assert restarted.last_funding == receipt and restarted.last_receipt == reversal
    assert len(restarted.accounting.funding_events) == 1
    assert list((root / "funding").glob("*.json")) == [funding_path]
    assert funding_path.read_bytes() == booked
    _seal_fixture(root, reversal)
    measurement = read_paper_episode_outcome_v1(
        root, initial["episode_id"], expected_lane_id="LANE_1"
    )
    assert Decimal(measurement["funding_pnl"]) == expected
    assert Decimal(measurement["simulated_net_pnl"]) == (
        Decimal(measurement["realized_pnl"]) + expected - Decimal(measurement["fees"])
    )


def test_occupied_reads_overlap_with_original_inputs_for_each_mark(tmp_path):
    from contextlib import ExitStack
    from threading import Event

    observations, policy, now = _observations()
    by_endpoint = {r.endpoint: (name, r) for name, r in observations.items()}
    history_started, context_started = Event(), Event()
    labels = []

    class Transport:
        def __init__(self, **kwargs):
            self.raw_response_sink_v1 = None

        def get(self, *, endpoint, auth_required, pretrade_decision_id, get_cache_policy):
            name, receipt = by_endpoint[endpoint]
            assert not auth_required
            if name == "instrument":
                history_started.set()
                assert context_started.wait(5)
            if name == "funding":
                context_started.set()
                assert history_started.wait(5)
            labels.append(name)
            raw = json.dumps(receipt.payload).encode()
            self.raw_response_sink_v1(result=receipt, body=raw)
            return receipt

    with ExitStack() as stack:
        capture = paper_cli._occupied_market_reader(
            stack, policy, ZKP_PAPER_SLOT, transport_factory=Transport, clock=lambda: now
        )
        first = capture(label="first", output=tmp_path / "first")
        second = capture(label="second", output=tmp_path / "second")
        assert first == second
        assert all(labels.count(name) == 2 for name in observations)
        assert labels[-2:] == ["book", "mark"]
        assert {
            k: v["body_sha256"]
            for k, v in json.loads((tmp_path / "second/receipts.json").read_bytes()).items()
        } == second.source_hashes
    assert paper_cli._next_poll_delay(IRYS_PAPER_SLOT, captured=True, elapsed=1, occupied=True) == 0


@pytest.mark.parametrize(
    "allowed, direction, carrier",
    [("BUY", -1, "bear_confirmation_state"), ("SELL", 1, "bull_confirmation_state")],
)
@pytest.mark.usefixtures("n1_path_reservation")
@historical_slot_scenario()
def test_flat_ol_checks_card_side_before_confirmation(
    tmp_path, monkeypatch, allowed, direction, carrier
):
    slot = XperpPaperSlotV1("LANE_5", "OL", "310912")
    root = tmp_path.resolve() / "ol-card"
    first = _market(slot=slot, direction=direction, depth=1000)
    steps = iter([1, 1, 2, 3])
    step = 0
    now = first.observed_unix + 0.01
    result_path = root / "initial-result.json"
    cursor = (
        root
        / "flat-entry-mark-v2"
        / slot.lane_id
        / "current_productive_sidestate_confirmation_cursor_v1.json"
    )
    cards = root / "instrument-cards" / slot.lane_id
    blocked_cursor = None

    def capture(policy, *, label, output):
        nonlocal step, now, result_path
        step = next(steps)
        market = _market(
            step,
            slot=slot,
            direction=direction,
            depth=1000,
            book_offset=Decimal(direction) * Decimal("0.00025") if step == 1 else Decimal(0),
        )
        now = max(now + 0.01, market.observed_unix + 0.01)
        result_path = output / "result.json"
        return market

    class EndAfterFill(Exception):
        pass

    def inspect(seconds):
        nonlocal blocked_cursor
        if step == 0:
            return
        raw = cursor.read_bytes()
        saved = json.loads(raw)
        result = json.loads(result_path.read_bytes())
        state = saved["cap61_confirmation_state"]
        confirmations = state["confirmation_side_carrier"]
        if step == 1 and blocked_cursor is None:
            review = result["entry_review"]
            assert [side for side, row in review["sides"].items() if row["eligible"]] == [allowed]
            assert result["status"] == "CARD_MARKET_SIDE_NOT_RELEASED"
            version = saved["entry_assessment_frame"]["card_version"]
            assert version == review["card_version"]
            card = json.loads((cards / "versions" / version / "market.json").read_bytes())["body"]
            last = state["observation_acceptance_state"]["last_accepted_observation_identity"]
            assert (last["venue_event_time"], last["mark_price"]) == (
                card["mark_event_unix"],
                card["market"]["mark_price"],
            )
            for side in ("bull_confirmation_state", "bear_confirmation_state"):
                assert confirmations[side]["distinct_confirmation_observation_count"] == 0
            blocked_cursor = raw
        elif step == 1:
            assert result["status"] == "WAITING_FOR_NEW_MARK"
            assert raw == blocked_cursor
        elif step == 2:
            assert result["status"] == "EVALUATED"
            assert confirmations[carrier]["distinct_confirmation_observation_count"] == 1
        else:
            assert result["status"] == "FIRST_FILL_BOOKED"
            plan = json.loads((root / "opening-plan.json").read_bytes())
            assert plan["decision_outcome"] == ("enter_long" if direction == 1 else "enter_short")
            assert plan["entry_review"]["card_version"] == result["entry_review"]["card_version"]
            raise EndAfterFill
        assert not (root / "opening-plan.json").exists()
        assert not (root / "opening-fill.json").exists()

    monkeypatch.setattr(paper_cli, "monotonic", lambda: 0)
    monkeypatch.setattr(paper_cli, "time", lambda: now)
    monkeypatch.setattr(paper_cli, "sleep", inspect)
    with pytest.raises(EndAfterFill):
        paper_cli._run(
            root,
            first,
            policy=first.policy,
            duration=60,
            started_at=first.observed_unix,
            deadline=60,
            revision="f" * 40,
            capture=capture,
        )
    assert list(root.rglob(cursor.name)) == [cursor]


@pytest.mark.parametrize("cut", ["after_fill_receipt", "after_completed_poll"])
@pytest.mark.parametrize("direction,side", [(1, "long"), (-1, "short")], ids=["long", "short"])
@pytest.mark.usefixtures("n1_path_reservation")
@historical_slot_scenario()
def test_ol_paper_resumes_first_fill_once(tmp_path, monkeypatch, direction, side, cut):
    from src.ops.bounded_peaktrade_system_composition_v1 import zkp_paper_entry_v1 as entry

    slot = XperpPaperSlotV1("LANE_5", "OL", "310912")
    root = tmp_path.resolve() / "ol-first-fill"
    revision = "f" * 40
    fill = root / "opening-fill.json"
    plan = root / "opening-plan.json"

    def market(step):
        return _market(
            step,
            slot=slot,
            direction=direction,
            depth=1000,
            book_offset=Decimal(direction) * Decimal("0.00025") if step == 1 else Decimal(0),
        )

    first = market(0)
    now = first.observed_unix + 0.01
    monkeypatch.setattr(paper_cli, "monotonic", lambda: 0)
    monkeypatch.setattr(paper_cli, "time", lambda: now)

    def interrupted_opening():
        steps = iter([1, 2, 3])

        def capture(policy, *, label, output):
            nonlocal now
            observation = market(next(steps))
            now = observation.observed_unix + 0.01
            return observation

        retain = entry.immutable_json_v1

        def persist(path, value):
            result = retain(path, value)
            if path == fill and cut == "after_fill_receipt":
                os._exit(73)
            return result

        def end_poll(seconds):
            if cut == "after_completed_poll" and fill.exists():
                os._exit(73)

        monkeypatch.setattr(entry, "immutable_json_v1", persist)
        monkeypatch.setattr(paper_cli, "sleep", end_poll)
        paper_cli._run(
            root,
            first,
            policy=first.policy,
            duration=60,
            started_at=first.observed_unix,
            deadline=60,
            revision=revision,
            capture=capture,
        )

    process = multiprocessing.get_context("fork").Process(target=interrupted_opening)
    process.start()
    process.join(20)
    if process.is_alive():
        process.kill()
        process.join()
    assert process.exitcode == 73
    completed_fills = [
        path
        for path in (root / "public").glob("*/result.json")
        if json.loads(path.read_bytes())["status"] == "FIRST_FILL_BOOKED"
    ]
    assert len(completed_fills) == (1 if cut == "after_completed_poll" else 0)
    receipt = json.loads(fill.read_bytes())
    assert receipt["status"] == "FIRST_FILL_BOOKED"
    assert receipt["fill"]["instrument_id"] == slot.native_id
    assert json.loads(plan.read_bytes())["decision_outcome"] == "enter_" + side
    originals = {
        p: p.read_bytes() for p in (fill, plan, root / "window.json", root / "paper-profile.json")
    }
    (cursor,) = root.rglob("current_productive_sidestate_confirmation_cursor_v1.json")
    initial_epoch = json.loads(cursor.read_bytes())["trading_epoch"]

    # Reopen through the occupied driver, then repeat its first distinct Mark.
    following = market(4)
    now = following.observed_unix + 0.01
    results = []
    snapshots = []

    class ReplayComplete(Exception):
        pass

    def occupied_capture(*, label, output, previous_market):
        if results:
            snapshots.append(cursor.read_bytes())
        if len(results) == 2:
            raise ReplayComplete
        results.append(output / "result.json")
        return following

    def unexpected_flat_capture(*args, **kwargs):
        pytest.fail("booked OL slot returned to flat capture")

    monkeypatch.setattr(paper_cli, "sleep", lambda seconds: None)
    with pytest.raises(ReplayComplete):
        paper_cli._resume(
            root,
            slot=slot,
            policy=first.policy,
            revision=revision,
            capture=unexpected_flat_capture,
            occupied_capture=occupied_capture,
        )

    distinct, duplicate = (json.loads(path.read_bytes()) for path in results)
    assert distinct["status"] == "WAIT" and distinct["decision_outcome"] == "hold"
    assert distinct["episode_id"] == receipt["episode_id"]
    assert distinct["trading_epoch"] == initial_epoch + 1
    assert json.loads(snapshots[0])["trading_epoch"] == distinct["trading_epoch"]
    assert duplicate["status"] == "WAITING_FOR_NEW_MARK"
    assert snapshots[0] == snapshots[1]
    assert list(root.rglob(cursor.name)) == [cursor]
    assert originals == {p: p.read_bytes() for p in originals}
    restored = continuation.ZkpPaperContinuationV1(
        root=root, repo=REPO, revision=revision, slot=slot
    )
    assert restored.episode.identity.episode_id == receipt["episode_id"]
    assert restored.episode.identity.position_side == side
    assert restored.bound.venue_native_id == slot.native_id
    assert restored.accounting.fill_order == [receipt["fill"]["fill_id"]]


def _run_ol_reversals(
    root,
    slot,
    revision,
    direction,
    monkeypatch,
    *,
    include_return=False,
    after_return_marks=None,
    duration=60,
):
    def market(step, **kwargs):
        return _market(
            step,
            slot=slot,
            direction=direction,
            depth=1000,
            book_offset=Decimal(direction) * Decimal("0.00025") if step == 1 else Decimal(0),
            **kwargs,
        )

    first = market(0)
    now = first.observed_unix + 0.01
    monkeypatch.setattr(paper_cli, "time", lambda: now)
    monkeypatch.setattr(paper_cli, "monotonic", lambda: 0)
    monkeypatch.setattr(paper_cli, "sleep", lambda seconds: None)
    paths = []

    def deliver(observation, output):
        nonlocal now
        now = max(now + 0.01, observation.observed_unix + 0.01)
        paths.append(output / "result.json")
        return observation

    opening_marks = iter([1, 2, 3])

    def capture(policy, *, label, output):
        return deliver(market(next(opening_marks)), output)

    class ReplayComplete(Exception):
        pass

    def occupied_marks():
        yield market(4)
        cursor_root = root / "flat-entry-mark-v2" / slot.lane_id
        switch_price = _against_position(cursor_root, direction)
        yield market(5, price=switch_price)
        following = market(6, price=switch_price)
        yield following
        yield following
        if include_return:
            return_price = _against_position(cursor_root, -direction)
            yield market(7, price=return_price)
            after_return = market(8, price=return_price)
            yield after_return
            yield after_return
            if after_return_marks is not None:
                yield from after_return_marks(market, return_price)
        raise ReplayComplete

    occupied = occupied_marks()

    def occupied_capture(*, label, output, previous_market):
        return deliver(next(occupied), output)

    with pytest.raises(ReplayComplete):
        paper_cli._run(
            root,
            first,
            policy=first.policy,
            duration=duration,
            started_at=first.observed_unix,
            deadline=duration,
            revision=revision,
            capture=capture,
            occupied_capture=occupied_capture,
        )

    return [json.loads(path.read_bytes()) for path in paths]


@pytest.mark.parametrize(
    "direction,current,target,order_side",
    [
        pytest.param(1, 72, -70, "SELL", id="long-to-short"),
        pytest.param(-1, -76, 75, "BUY", id="short-to-long"),
    ],
)
@pytest.mark.usefixtures("n1_path_reservation")
@historical_slot_scenario()
def test_ol_driver_books_first_net_reversal_and_continues(
    tmp_path, monkeypatch, direction, current, target, order_side
):
    slot = XperpPaperSlotV1("LANE_5", "OL", "310912")
    root = tmp_path.resolve() / "ol-first-reversal"
    revision = "f" * 40

    results = _run_ol_reversals(root, slot, revision, direction, monkeypatch)
    assert [row["status"] for row in results] == [
        "CARD_MARKET_SIDE_NOT_RELEASED",
        "EVALUATED",
        "FIRST_FILL_BOOKED",
        "WAIT",
        "NET_REVERSAL_BOOKED",
        "WAIT",
        "WAITING_FOR_NEW_MARK",
    ]
    opening, hold, reversal, following = results[2:6]
    (booking_path,) = (root / "reversals").glob("*.json")
    booking = json.loads(booking_path.read_bytes())
    plan, fill = booking["plan"], booking["fill"]
    assert direction * Decimal(opening["fill"]["quantity"]) == current
    assert Decimal(plan["current_contracts"]) == current
    assert Decimal(plan["target_contracts"]) == target
    assert plan["liquidity"]["side"] == fill["side"] == order_side
    assert (
        Decimal(plan["liquidity"]["quantity_contracts"])
        == Decimal(fill["quantity"])
        == abs(target - current)
    )
    assert reversal["fill"] == fill
    assert plan["episode_id"] == hold["episode_id"] == opening["episode_id"]
    assert reversal["previous_episode_id"] == opening["episode_id"]
    assert following["episode_id"] == reversal["episode_id"] != opening["episode_id"]
    assert following["decision_outcome"] == "hold"
    assert following["trading_epoch"] == reversal["trading_epoch"] + 1
    restored = continuation.ZkpPaperContinuationV1(
        root=root, repo=REPO, revision=revision, slot=slot
    )
    assert (
        restored.bound.venue_native_id
        == opening["fill"]["instrument_id"]
        == fill["instrument_id"]
        == slot.native_id
    )
    assert restored.episode.identity.episode_id == following["episode_id"]
    assert restored.episode.identity.position_side == ("short" if target < 0 else "long")
    assert restored.accounting.position.qty == abs(target)
    assert restored.accounting.fill_order == [opening["fill"]["fill_id"], fill["fill_id"]]


@pytest.mark.parametrize(
    "direction,booking_number,target,following_step",
    [
        pytest.param(1, 1, -70, 6, id="long-to-short"),
        pytest.param(-1, 1, 75, 6, id="short-to-long"),
        pytest.param(1, 2, 70, 8, id="long-short-long"),
        pytest.param(-1, 2, -75, 8, id="short-long-short"),
        pytest.param(1, 3, -70, 32, id="new-minute-long-to-short"),
        pytest.param(-1, 3, 75, 32, id="new-minute-short-to-long"),
    ],
)
@pytest.mark.usefixtures("n1_path_reservation")
@historical_slot_scenario()
def test_ol_driver_resumes_committed_reversal_before_successor(
    tmp_path, monkeypatch, direction, booking_number, target, following_step
):
    slot = XperpPaperSlotV1("LANE_5", "OL", "310912")
    root = tmp_path.resolve() / "ol-reversal-restart"
    revision = "f" * 40

    journal = root / "reversals"

    def journal_bytes():
        return {p: p.read_bytes() for p in journal.glob("*.json")}

    def interrupt_after_booking():
        retain = continuation.immutable_json_v1

        def persist(path, value):
            result = retain(path, value)
            if path.parent == journal and len(list(journal.glob("*.json"))) == booking_number:
                os._exit(73)
            return result

        monkeypatch.setattr(continuation, "immutable_json_v1", persist)
        if booking_number == 3:
            _run_ol_minute_restart(root, slot, revision, direction, -target, monkeypatch)
        else:
            _run_ol_reversals(
                root, slot, revision, direction, monkeypatch, include_return=booking_number == 2
            )

    process = multiprocessing.get_context("fork").Process(target=interrupt_after_booking)
    process.start()
    process.join(120 if booking_number == 3 else 20)
    if process.is_alive():
        process.kill()
        process.join()
    assert process.exitcode == 73

    opening = json.loads((root / "opening-fill.json").read_bytes())
    booked = journal_bytes()
    assert len(booked) == booking_number
    records = sorted(
        (json.loads(raw) for raw in booked.values()), key=lambda r: r["plan"]["trading_epoch"]
    )
    prior_episodes = {r["plan"]["episode_id"] for r in records}
    assert len(prior_episodes) == booking_number
    assert {p.name for p in (root / "episodes").iterdir()} == prior_episodes
    assert records[0]["plan"]["episode_id"] == opening["episode_id"]
    plan, fill = records[-1]["plan"], records[-1]["fill"]
    assert Decimal(plan["target_contracts"]) == target
    assert fill["instrument_id"] == slot.native_id
    mark = _market(
        following_step,
        slot=slot,
        direction=direction,
        depth=1000,
        price=Decimal(plan["reference_mark"]),
    )
    now = mark.observed_unix + 0.01
    monkeypatch.setattr(paper_cli, "time", lambda: now)
    monkeypatch.setattr(paper_cli, "monotonic", lambda: 0)
    monkeypatch.setattr(paper_cli, "sleep", lambda seconds: None)
    cursor = (
        root
        / "flat-entry-mark-v2"
        / slot.lane_id
        / "current_productive_sidestate_confirmation_cursor_v1.json"
    )
    snapshots = []
    results = []

    class ReplayComplete(Exception):
        pass

    def resumed_marks():
        yield mark
        yield mark
        first, duplicate = (json.loads(p.read_bytes()) for p in results)
        epoch = plan["trading_epoch"]
        assert first["status"] == "WAIT" and first["decision_outcome"] == "hold"
        assert first["trading_epoch"] == epoch + 1
        assert [json.loads(raw)["trading_epoch"] for raw in snapshots[:3]] == [
            epoch,
            epoch + 1,
            epoch + 1,
        ]
        assert duplicate["status"] == "WAITING_FOR_NEW_MARK"
        assert snapshots[1] == snapshots[2]
        restored = continuation.ZkpPaperContinuationV1(
            root=root, repo=REPO, revision=revision, slot=slot
        )
        assert restored.bound.venue_native_id == slot.native_id
        assert restored.last_receipt["previous_episode_id"] == plan["episode_id"]
        assert restored.last_receipt["fill"] == fill
        assert restored.episode.identity.episode_id == first["episode_id"]
        assert first["episode_id"] not in prior_episodes
        assert restored.episode.identity.position_side == ("short" if target < 0 else "long")
        assert restored.accounting.position.qty == abs(target)
        assert restored.accounting.fill_order == [r["fill"]["fill_id"] for r in [opening, *records]]
        assert journal_bytes() == booked
        if booking_number == 3:
            switch_price = _against_position(cursor.parent, -direction)
            yield _market(33, slot=slot, direction=direction, depth=1000, price=switch_price)
            following = _market(34, slot=slot, direction=direction, depth=1000, price=switch_price)
            yield following
            yield following

    marks = resumed_marks()

    def occupied_capture(*, label, output, previous_market):
        nonlocal now
        snapshots.append(cursor.read_bytes())
        observation = next(marks, None)
        if observation is None:
            raise ReplayComplete
        now = max(now, observation.observed_unix + 0.01)
        results.append(output / "result.json")
        return observation

    def unexpected_flat_capture(*args, **kwargs):
        pytest.fail("booked reversal returned to flat capture")

    with pytest.raises(ReplayComplete):
        paper_cli._resume(
            root,
            slot=slot,
            policy=mark.policy,
            revision=revision,
            capture=unexpected_flat_capture,
            occupied_capture=occupied_capture,
        )

    if booking_number == 3:
        first, _, reversal, following, duplicate = (json.loads(p.read_bytes()) for p in results)
        after = journal_bytes()
        assert all(after[path] == raw for path, raw in booked.items())
        (new_path,) = after.keys() - booked.keys()
        booking = json.loads(after[new_path])
        return_plan, return_fill = booking["plan"], booking["fill"]
        assert reversal["status"] == "NET_REVERSAL_BOOKED" and reversal["fill"] == return_fill
        assert return_plan["episode_id"] == reversal["previous_episode_id"] == first["episode_id"]
        assert Decimal(return_plan["current_contracts"]) == target
        assert Decimal(return_plan["target_contracts"]) == -target
        assert (
            return_plan["liquidity"]["side"]
            == return_fill["side"]
            == ("BUY" if target < 0 else "SELL")
        )
        assert (
            Decimal(return_plan["liquidity"]["quantity_contracts"])
            == Decimal(return_fill["quantity"])
            == 2 * abs(target)
        )
        assert following["status"] == "WAIT" and following["decision_outcome"] == "hold"
        assert following["episode_id"] == reversal["episode_id"] != first["episode_id"]
        assert (
            following["trading_epoch"]
            == reversal["trading_epoch"] + 1
            == json.loads(snapshots[-1])["trading_epoch"]
        )
        assert duplicate["status"] == "WAITING_FOR_NEW_MARK"
        assert snapshots[-2] == snapshots[-1]
        restored = continuation.ZkpPaperContinuationV1(
            root=root, repo=REPO, revision=revision, slot=slot
        )
        assert restored.bound.venue_native_id == return_fill["instrument_id"] == slot.native_id
        assert restored.episode.identity.episode_id == following["episode_id"]
        assert restored.episode.identity.position_side == ("long" if target < 0 else "short")
        assert restored.accounting.position.qty == abs(target)
        assert restored.accounting.fill_order == [
            row["fill"]["fill_id"] for row in (opening, *records, booking)
        ]


@pytest.mark.parametrize(
    "direction,current,target,side",
    [
        pytest.param(1, -70, 70, "BUY", id="long-short-long"),
        pytest.param(-1, 75, -75, "SELL", id="short-long-short"),
    ],
)
@pytest.mark.usefixtures("n1_path_reservation")
@historical_slot_scenario()
def test_ol_driver_books_return_from_first_reversal_and_continues(
    tmp_path, monkeypatch, direction, current, target, side
):
    slot = XperpPaperSlotV1("LANE_5", "OL", "310912")
    root = tmp_path.resolve() / "ol-return"
    revision = "f" * 40
    results = _run_ol_reversals(root, slot, revision, direction, monkeypatch, include_return=True)
    opening, first = results[2], results[4]
    second, following, duplicate = results[-3:]
    assert opening["status"] == "FIRST_FILL_BOOKED"
    assert first["status"] == second["status"] == "NET_REVERSAL_BOOKED"
    records = [json.loads(p.read_bytes()) for p in (root / "reversals").glob("*.json")]
    assert len(records) == 2
    (booking,) = [row for row in records if row["plan"]["episode_id"] == first["episode_id"]]
    plan, fill = booking["plan"], booking["fill"]
    assert Decimal(first["target_contracts"]) == Decimal(plan["current_contracts"]) == current
    assert Decimal(plan["target_contracts"]) == target
    assert plan["liquidity"]["side"] == fill["side"] == side
    assert (
        Decimal(plan["liquidity"]["quantity_contracts"])
        == Decimal(fill["quantity"])
        == abs(target - current)
    )
    assert second["fill"] == fill
    assert second["previous_episode_id"] == first["episode_id"]
    assert following["episode_id"] == second["episode_id"]
    assert len({row["episode_id"] for row in (opening, first, second)}) == 3
    assert following["status"] == "WAIT" and following["decision_outcome"] == "hold"
    assert following["trading_epoch"] == second["trading_epoch"] + 1
    assert duplicate["status"] == "WAITING_FOR_NEW_MARK"
    restored = continuation.ZkpPaperContinuationV1(
        root=root, repo=REPO, revision=revision, slot=slot
    )
    assert restored.last_receipt == second
    assert restored.episode.identity.episode_id == following["episode_id"]
    assert restored.episode.identity.position_side == ("long" if target > 0 else "short")
    assert restored.accounting.position.qty == abs(target)
    assert restored.bound.venue_native_id == slot.native_id
    receipts = (opening, first, second)
    assert all(row["fill"]["instrument_id"] == slot.native_id for row in receipts)
    assert restored.accounting.fill_order == [row["fill"]["fill_id"] for row in receipts]


@pytest.mark.parametrize("direction,target", [(1, 70), (-1, -75)], ids=["long", "short"])
@pytest.mark.usefixtures("n1_path_reservation")
@historical_slot_scenario()
def test_ol_first_mark_of_new_minute_after_second_booking(tmp_path, monkeypatch, direction, target):
    slot = XperpPaperSlotV1("LANE_5", "OL", "310912")
    root = tmp_path.resolve() / "ol-return-minute"
    revision = "f" * 40
    cursor = (
        root
        / "flat-entry-mark-v2"
        / slot.lane_id
        / "current_productive_sidestate_confirmation_cursor_v1.json"
    )
    snapshots = []

    def through_minute_boundary(market, price):
        for step in range(9, 29):
            previous = market(step, price=price)
            yield previous
        first = market(29, price=price)
        assert previous.market_event_unix % 60 == 58
        assert first.market_event_unix % 60 == 0
        assert first.market_event_unix - previous.market_event_unix == 2
        assert first.g17_c1_open_unix == previous.g17_c1_open_unix + 60
        assert first.g17_window_digest != previous.g17_window_digest
        (checkpoint,) = root.rglob(
            "current_productive_g17_typed_vol_mark_history_checkpoint_v1.json"
        )
        snapshots.append((cursor.read_bytes(), checkpoint.read_bytes()))
        for _ in range(2):
            yield first
            snapshots.append((cursor.read_bytes(), checkpoint.read_bytes()))

    rows = _run_ol_reversals(
        root,
        slot,
        revision,
        direction,
        monkeypatch,
        include_return=True,
        after_return_marks=through_minute_boundary,
    )
    bookings = [
        row for row in rows if row["status"] in ("FIRST_FILL_BOOKED", "NET_REVERSAL_BOOKED")
    ]
    assert [row["status"] for row in bookings] == [
        "FIRST_FILL_BOOKED",
        "NET_REVERSAL_BOOKED",
        "NET_REVERSAL_BOOKED",
    ]
    second = bookings[-1]
    assert Decimal(second["target_contracts"]) == target
    previous, first, duplicate = rows[-3:]
    for row in (previous, first):
        assert row["episode_id"] == second["episode_id"]
        assert row["status"] == "WAIT" and row["decision_outcome"] == "hold"
    before, after, repeated = snapshots
    assert previous["trading_epoch"] == json.loads(before[0])["trading_epoch"]
    assert (
        first["trading_epoch"]
        == previous["trading_epoch"] + 1
        == json.loads(after[0])["trading_epoch"]
    )
    assert before[1] != after[1]
    assert duplicate["status"] == "WAITING_FOR_NEW_MARK"
    assert repeated == after
    restored = continuation.ZkpPaperContinuationV1(
        root=root, repo=REPO, revision=revision, slot=slot
    )
    assert restored.bound.venue_native_id == slot.native_id
    assert restored.episode.identity.episode_id == second["episode_id"]
    assert restored.episode.identity.position_side == ("long" if target > 0 else "short")
    assert restored.accounting.position.qty == abs(target)
    assert restored.accounting.fill_order == [row["fill"]["fill_id"] for row in bookings]


@pytest.mark.parametrize("direction,target", [(1, 70), (-1, -75)], ids=["long", "short"])
@pytest.mark.usefixtures("n1_path_reservation")
@historical_slot_scenario()
def test_ol_resume_after_first_mark_of_new_minute(tmp_path, monkeypatch, direction, target):
    slot = XperpPaperSlotV1("LANE_5", "OL", "310912")
    _run_ol_minute_restart(
        tmp_path.resolve() / "ol-minute-restart", slot, "f" * 40, direction, target, monkeypatch
    )


def _run_ol_minute_restart(root, slot, revision, direction, target, monkeypatch):
    cursor = (
        root
        / "flat-entry-mark-v2"
        / slot.lane_id
        / "current_productive_sidestate_confirmation_cursor_v1.json"
    )

    def snapshot():
        (checkpoint,) = root.rglob(
            "current_productive_g17_typed_vol_mark_history_checkpoint_v1.json"
        )
        return cursor.read_bytes(), checkpoint.read_bytes()

    def cut_after_minute_mark(market, price):
        for step in range(9, 29):
            yield market(step, price=price)
        previous_cursor, previous_checkpoint = snapshot()
        first = market(29, price=price)
        assert first.market_event_unix % 60 == 0
        yield first
        committed_cursor, committed_checkpoint = snapshot()
        assert (
            json.loads(committed_cursor)["trading_epoch"]
            == json.loads(previous_cursor)["trading_epoch"] + 1
        )
        assert committed_checkpoint != previous_checkpoint
        os._exit(73)

    process = multiprocessing.get_context("fork").Process(
        target=_run_ol_reversals,
        args=(root, slot, revision, direction, monkeypatch),
        kwargs=dict(include_return=True, after_return_marks=cut_after_minute_mark, duration=120),
    )
    process.start()
    process.join(60)
    if process.is_alive():
        process.kill()
        process.join()
    assert process.exitcode == 73

    committed = snapshot()
    epoch = json.loads(committed[0])["trading_epoch"]
    journal = {p: p.read_bytes() for p in (root / "reversals").glob("*.json")}
    first_booking, second_booking = sorted(
        map(json.loads, journal.values()), key=lambda record: record["plan"]["trading_epoch"]
    )
    opening = json.loads((root / "opening-fill.json").read_bytes())
    original_results = [json.loads(p.read_bytes()) for p in (root / "public").glob("*/result.json")]
    (minute_result,) = [
        row for row in original_results if row["status"] == "WAIT" and row["trading_epoch"] == epoch
    ]
    price = Decimal(second_booking["plan"]["reference_mark"])
    first, following = [
        _market(i, slot=slot, direction=direction, depth=1000, price=price) for i in (29, 30)
    ]
    assert following.market_event_unix == first.market_event_unix + 2
    assert following.g17_window_digest == first.g17_window_digest
    now = first.observed_unix + 0.02
    monkeypatch.setattr(paper_cli, "time", lambda: now)
    monkeypatch.setattr(paper_cli, "monotonic", lambda: 0)
    monkeypatch.setattr(paper_cli, "sleep", lambda seconds: None)

    def resumed_marks():
        yield first
        yield following
        yield following
        restored = continuation.ZkpPaperContinuationV1(
            root=root, repo=REPO, revision=revision, slot=slot
        )
        assert restored.bound.venue_native_id == slot.native_id
        assert restored.episode.identity.episode_id == minute_result["episode_id"]
        assert restored.episode.identity.position_side == ("long" if target > 0 else "short")
        assert restored.accounting.position.qty == abs(target)
        assert restored.accounting.fill_order == [
            row["fill"]["fill_id"] for row in (opening, first_booking, second_booking)
        ]
        assert {p: p.read_bytes() for p in (root / "reversals").glob("*.json")} == journal

        switch_price = _against_position(cursor.parent, direction)
        yield _market(31, slot=slot, direction=direction, depth=1000, price=switch_price)
        post_booking = _market(32, slot=slot, direction=direction, depth=1000, price=switch_price)
        yield post_booking
        yield post_booking

    marks = resumed_marks()
    snapshots = []
    paths = []

    class ReplayComplete(Exception):
        pass

    def occupied_capture(*, label, output, previous_market):
        nonlocal now
        snapshots.append(snapshot())
        mark = next(marks, None)
        if mark is None:
            raise ReplayComplete
        now = max(now + 0.01, mark.observed_unix + 0.01)
        paths.append(output / "result.json")
        return mark

    def unexpected_flat_capture(*args, **kwargs):
        pytest.fail("occupied OL minute resumed as flat")

    with pytest.raises(ReplayComplete):
        paper_cli._resume(
            root,
            slot=slot,
            policy=first.policy,
            revision=revision,
            capture=unexpected_flat_capture,
            occupied_capture=occupied_capture,
        )

    replay, next_result, duplicate, reversal, after, repeated = (
        json.loads(p.read_bytes()) for p in paths
    )
    assert replay["status"] == duplicate["status"] == "WAITING_FOR_NEW_MARK"
    assert snapshots[0] == snapshots[1] == committed
    assert next_result["status"] == "WAIT" and next_result["decision_outcome"] == "hold"
    assert next_result["episode_id"] == minute_result["episode_id"]
    assert next_result["trading_epoch"] == epoch + 1 == json.loads(snapshots[2][0])["trading_epoch"]
    assert snapshots[2] == snapshots[3]
    assert all(checkpoint == committed[1] for _, checkpoint in snapshots)
    assert reversal["status"] == "NET_REVERSAL_BOOKED"
    records = {p: p.read_bytes() for p in (root / "reversals").glob("*.json")}
    assert all(records[path] == data for path, data in journal.items())
    (new_path,) = records.keys() - journal.keys()
    booking = json.loads(records[new_path])
    plan, fill = booking["plan"], booking["fill"]
    assert plan["episode_id"] == reversal["previous_episode_id"] == next_result["episode_id"]
    assert reversal["fill"] == fill
    assert Decimal(plan["current_contracts"]) == target
    assert Decimal(plan["target_contracts"]) == -target
    assert (
        Decimal(plan["liquidity"]["quantity_contracts"])
        == Decimal(fill["quantity"])
        == 2 * abs(target)
    )
    assert plan["liquidity"]["side"] == fill["side"] == ("SELL" if target > 0 else "BUY")
    assert after["status"] == "WAIT" and after["decision_outcome"] == "hold"
    assert after["episode_id"] == reversal["episode_id"] != next_result["episode_id"]
    assert reversal["trading_epoch"] == next_result["trading_epoch"] + 1
    assert (
        after["trading_epoch"]
        == reversal["trading_epoch"] + 1
        == json.loads(snapshots[-1][0])["trading_epoch"]
    )
    assert repeated["status"] == "WAITING_FOR_NEW_MARK"
    assert snapshots[-2] == snapshots[-1]
    restored = continuation.ZkpPaperContinuationV1(
        root=root, repo=REPO, revision=revision, slot=slot
    )
    assert restored.bound.venue_native_id == fill["instrument_id"] == slot.native_id
    assert restored.episode.identity.episode_id == after["episode_id"]
    assert restored.episode.identity.position_side == ("short" if target > 0 else "long")
    assert restored.accounting.position.qty == abs(target)
    assert restored.accounting.fill_order == [
        row["fill"]["fill_id"] for row in (opening, first_booking, second_booking, booking)
    ]
