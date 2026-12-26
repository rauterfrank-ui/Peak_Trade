"""Original EEA public facts for a mark-based no-fill I17 swap observation."""

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from time import monotonic
from math import isfinite
from decimal import Decimal, DecimalException
from pathlib import Path
from trading.master_v2.canonical_volatility_typed_runtime_producer_scaffold_v1 import (
    CanonicalVolatilityTypedRuntimeProducerScaffoldV1,
)
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    PaperBookV1,
    _decimal,
    _fresh,
    _one,
    _timestamp,
)
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_best_bid_ask_freshness_v1,
    classify_live_mark_price_freshness_v1,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    durable_bytes_v1,
    immutable_json_v1,
)


from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.error_classes_v1 import (
    MarketDataBindingErrorV1,
)
from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
    swap_queries_v1,
)


@dataclass(frozen=True)
class RankedSwapObservationV1:
    canonical_id: str
    native_id: str
    mark: float
    market_event_unix: float
    mark_acquired_unix: float
    receipt_path: Path
    index: float
    volume_contracts: float
    oi_contracts: float
    funding_rate: float | None
    book: PaperBookV1
    book_event_unix: float
    book_acquired_unix: float
    source_hashes: dict
    source_observations: dict
    instrument_type: str = "SWAP"
    expiry_unix: float | None = None
    quote_currency: str = "USDT"
    settlement_currency: str = "USDT"

    @property
    def book_acquired_at_utc(self):
        # UTC rendering has microsecond resolution. Keep the receipt clock for ordering.
        return datetime.fromtimestamp(self.book_acquired_unix, timezone.utc).isoformat()

    @property
    def fx_source_pair(self):
        return ranked_fx_source_v1(self.canonical_id.split(":")[2], self.quote_currency)

    def cost_context_deadline(self):
        if self.expiry_unix is not None:
            return self.expiry_unix
        funding = _one(self.source_observations["funding"].payload, self.native_id)
        return min(_timestamp(funding) / 1000 + 180, _timestamp(funding, "fundingTime") / 1000)

    def require_cost_context(self, now):
        if self.expiry_unix is not None:
            if now >= self.expiry_unix:
                raise ValueError("I17_SHADOW_CONTRACT_EXPIRED")
            return
        funding = _one(self.source_observations["funding"].payload, self.native_id)
        if not (
            0 <= now - _timestamp(funding) / 1000 <= 180
            and now < _timestamp(funding, "fundingTime") / 1000
        ):
            raise ValueError("I17_SWAP_FUNDING_OUTSIDE_WINDOW")

    @property
    def decision_blocker(self):
        return "I17_SWAP_FUNDING_OUTSIDE_WINDOW" if self.funding_rate is None else None

    def fetch_mark_price(self, *, venue_instrument_id, inst_type):
        if venue_instrument_id != self.native_id or inst_type != self.instrument_type:
            raise ValueError("I17_SWAP_MARK_IDENTITY_MISMATCH")
        return self.source_observations["mark"]

    def fetch_ticker(self, *, venue_instrument_id):
        if venue_instrument_id != self.native_id:
            raise ValueError("I17_SWAP_TICKER_IDENTITY_MISMATCH")
        return self.source_observations["ticker"]


def invalid_swap_observation_v1(exc):
    detail = str(exc)
    error_class = {
        "SHADOW_SLOT1_MARKET_CAPTURE_DEADLINE": "MARKET_DATA_STALE",
        "SHADOW_SLOT4_MARKET_CAPTURE_DEADLINE": "MARKET_DATA_STALE",
        "ZKP_PAPER_SOURCE_STALE_OR_FUTURE": "MARKET_DATA_STALE",
        "I17_SWAP_FUNDING_OUTSIDE_WINDOW": "MARKET_DATA_STALE",
        "ZKP_PAPER_EVENT_TIMESTAMP_INVALID": "MARKET_DATA_TIMESTAMP_MISSING",
        "ZKP_PAPER_NUMERIC_INPUT_INVALID": "INVALID_PRICE_VALUE",
        "I17_SWAP_NUMERIC_VALUE_INVALID": "INVALID_PRICE_VALUE",
        "ZKP_PAPER_BOOK_DEPTH_OR_GRID_INVALID": "INVALID_PRICE_VALUE",
        "ZKP_PAPER_BOOK_LOCKED_OR_CROSSED": "INVALID_PRICE_VALUE",
    }.get(detail, "VENUE_INSTRUMENT_RESPONSE_MISMATCH")
    if isinstance(exc, DecimalException):
        error_class = "INVALID_PRICE_VALUE"
    if isinstance(exc, KeyError):
        error_class = (
            "MARKET_DATA_TIMESTAMP_MISSING"
            if exc.args[0] in {"ts", "fundingTime"}
            else "REQUIRED_PRICE_FIELD_MISSING"
        )
    return MarketDataBindingErrorV1(error_class, detail)


def collect_ranked_swap_observation_v1(assignment, output: Path, clock, *, transport):
    slot4_session = (
        getattr(assignment, "prepared_slot4_session", None)
        if assignment.lane_id == "LANE_4"
        else None
    )
    if getattr(assignment, "global_assignment", False) and (
        assignment.lane_id == "LANE_1" or slot4_session
    ):
        from src.ops.shadow_slot1_capture_deadline_v1 import CaptureExpired, RankedShadowCapture

        independent_one = assignment.lane_id == "LANE_1" and getattr(
            assignment, "independent_shadow_session", None
        )
        # A recorded REST restart must keep the original collector and replay order.
        fresh_four = slot4_session and getattr(transport, "ranked_shadow_restart", None) is None
        funding_receipt = {} if independent_one or fresh_four else None
        if independent_one:
            from src.ops.shadow_slot1_market_worker_v1 import slot1_window

            window = slot1_window(assignment, output, transport)
        elif fresh_four:
            from src.ops.shadow_slot4_market_worker_v1 import PreparationExpired, slot4_window

            try:
                window = slot4_window(assignment, output, transport)
            except PreparationExpired as exc:
                immutable_json_v1(
                    output / "capture-deadline.json",
                    {
                        "status": "DEADLINE_EXCEEDED",
                        "phase": "EVIDENCE_PREPARATION",
                        "worker_generation": exc.generation,
                        "requests": [],
                        "aborted_at_unix": clock(),
                        "deadline_seconds": exc.deadline_seconds,
                        "elapsed_seconds": exc.elapsed,
                    },
                )
                raise
        else:
            window = RankedShadowCapture(slot4_session)
        try:
            observation = _collect_public_facts(
                assignment, output, clock, transport, window, funding_receipt=funding_receipt
            )
            window.remaining()
            if independent_one or fresh_four:
                window.complete = True
        except CaptureExpired:
            window.close()
            immutable_json_v1(
                output / "capture-deadline.json",
                {
                    "status": "DEADLINE_EXCEEDED",
                    "requests": window.requests,
                    "aborted_at_unix": clock(),
                    "deadline_seconds": max(0.0, window.deadline - window.started),
                    "elapsed_seconds": monotonic() - window.started,
                },
            )
            raise
        finally:
            window.close()
        if funding_receipt:
            if fresh_four:
                from src.ops.shadow_slot4_funding_ws_v1 import observe_capture
            else:
                from src.ops.shadow_slot1_funding_ws_v1 import observe_capture

            observe_capture(assignment, observation, transport, funding_receipt)
        return observation
    return _collect_public_facts(assignment, output, clock, transport, None)


def _collect_public_facts(assignment, output, clock, transport, window, *, funding_receipt=None):
    i = assignment.instrument
    n = i.venue_native_inst_id
    underlying = f"{i.base_currency}-{i.quote_currency}"
    if getattr(assignment, "global_assignment", False):
        if assignment.lane_id not in ("LANE_1", "LANE_4") or i.instrument_type not in (
            "FUTURES",
            "SWAP",
        ):
            raise ValueError("I17_SWAP_INSTRUMENT_MISMATCH")
    elif (i.instrument_type, i.contract_type, i.quote_currency, i.settlement_currency) != (
        "SWAP",
        "linear_perpetual",
        "USDT",
        "USDT",
    ):
        raise ValueError("I17_SWAP_INSTRUMENT_MISMATCH")
    from src.ops.ranked_shadow_ws_v1 import CHANNELS, current_stream

    stream = current_stream()
    if stream is not None:
        if window is None or not transport.opened:
            raise ValueError(f"SLOT{stream.number}_WS_TRANSPORT_CLOSED")
        stream.start(assignment, output.parent.name)
    prepared = getattr(window, "prepared_facts", None)
    publish = prepared.publish if prepared is not None else durable_bytes_v1
    record = prepared.record if prepared is not None else immutable_json_v1
    observations, acquired, hashes, payloads, receipts = {}, {}, {}, {}, {}
    queries = swap_queries_v1(n, underlying, instrument_type=i.instrument_type)
    for name, (path, query) in queries.items():
        if stream is not None and name in CHANNELS:
            continue
        first = getattr(window, "initial_funding", None) if name == "funding" else None
        if name == "funding" and window is not None and not first:
            from src.ops.independent_funding_ws_v1 import shadow_pair

            first = shadow_pair(assignment, output, transport)
        if first:
            from src.ops.opening_funding_ws_v1 import FundingPush
            from src.ops.ranked_shadow_ws_v1 import Push

            item, body = first
            if (
                type(item) is not FundingPush
                or assignment.lane_id not in ("LANE_1", "LANE_4")
                or item.scope["lane"] != assignment.lane_id
                or item.scope["surface"] != "SHADOW"
                or item.scope["authority"] != "NONE"
                or item.scope["kind"] != i.instrument_type
                or item.scope["session"] != output.parent.name
                or item.scope["native"] != n
                or item.scope["canonical"] != i.canonical_instrument_id
                or item.scope["session"]
                != (
                    assignment.prepared_slot4_session
                    if assignment.lane_id == "LANE_4"
                    else assignment.independent_shadow_session
                )
            ):
                raise ValueError("SHADOW_FUNDING_WS_SCOPE")
            item.validate(item.scope, output.parent.name + ":" + output.name, body, clock())
            acquired[name] = item.received
            payloads[name] = item.payload
            hashes[name] = item.body_sha256
            observations[name] = Push(
                body,
                item.payload,
                "funding-rate",
                item.received,
                _timestamp(_one(item.payload, n)),
                monotonic(),
                item.generation,
            )
            receipts[name] = dict(
                source="WEBSOCKET",
                path="funding-rate",
                received_at_unix=item.received,
                sha256=item.body_sha256,
                proof=item.metadata(),
            )
            publish(output / "funding.json", body)
            continue
        response = (
            window.get(transport, name, path, query, clock)
            if window is not None
            else transport.get_json(path, query)
        )
        if (
            response.status != 200
            or response.path != path
            or not isinstance(response.payload, dict)
            or response.payload.get("code") != "0"
            or not isinstance(response.payload.get("data"), list)
            or len(response.payload["data"]) != 1
            or not isinstance(response.payload["data"][0], dict)
            or json.loads(response.body) != response.payload
        ):
            raise ValueError("I17_SWAP_PUBLIC_RESPONSE_INVALID")
        acquired[name] = clock()
        if window is not None:
            window.observe_event(
                name, _timestamp(response.payload["data"][0]) / 1000, acquired[name], monotonic()
            )
        observations[name] = response
        payloads[name] = response.payload
        hashes[name] = sha256(response.body).hexdigest()
        publish(output / (name + ".json"), response.body)
        receipts[name] = dict(
            path=path, query=query, received_at_unix=acquired[name], sha256=hashes[name]
        )
    if stream is not None:
        # Keep the existing capture deadline across REST context and the atomic WS snapshot.
        for name, push in stream.take(window).items():
            acquired[name] = push.received
            observations[name] = push
            payloads[name] = push.payload
            receipts[name] = stream.receipt(push)
            hashes[name] = receipts[name]["sha256"]
            publish(output / (name + ".json"), push.body)
    if window is not None:
        record(output / "request-timing.json", window.requests)
        window.remaining()
    if stream is not None:
        stream.check()
    record(output / "receipts.json", receipts)
    now = clock()
    rows = {
        k: _one(v, underlying if k == "index" else None if k == "book" else n)
        for k, v in payloads.items()
    }
    for k in ("mark", "oi", "ticker", *(("funding",) if "funding" in observations else ())):
        if rows[k].get("instType") != i.instrument_type:
            raise ValueError("I17_SWAP_PROVIDER_TYPE_MISMATCH")
    if rows["book"].get("instId", n) != n:
        raise ValueError("I17_SWAP_BOOK_IDENTITY_MISMATCH")
    for k in ("mark", "oi", "ticker", "index", "book"):
        _fresh(
            rows[k],
            acquired[k],
            now,
            classify_live_best_bid_ask_freshness_v1
            if k == "book"
            else classify_live_mark_price_freshness_v1,
        )
    expiry = None
    if "funding" not in observations:
        expiry = datetime.fromisoformat(i.expiry_time.replace("Z", "+00:00")).timestamp()
        if now >= expiry:
            raise ValueError("I17_SHADOW_CONTRACT_EXPIRED")
    funding_current = expiry is not None or (
        0 <= now - _timestamp(rows["funding"]) / 1000 <= 180
        and now < _timestamp(rows["funding"], "fundingTime") / 1000
    )
    if funding_receipt is not None and expiry is None:
        if assignment.lane_id == "LANE_4":
            from src.ops.shadow_slot4_funding_v1 import FundingOutsideWindow, terms
        else:
            from src.ops.shadow_slot1_funding_v1 import FundingOutsideWindow, terms

        funding_receipt.update(receipts["funding"])
        try:
            terms(rows["funding"], n, i.instrument_type, acquired["funding"], now)
        except FundingOutsideWindow:
            funding_current = False
    values = [
        float(_decimal(rows[k][field], positive=k != "funding"))
        for k, field in (
            ("mark", "markPx"),
            ("index", "idxPx"),
            ("ticker", "vol24h"),
            ("oi", "oi"),
            *([("funding", "fundingRate")] if expiry is None else []),
        )
    ]
    if expiry is not None:
        values.append(0.0)
    if not all(isfinite(v) for v in values):
        raise ValueError("I17_SWAP_NUMERIC_VALUE_INVALID")
    mark, index, volume, oi, funding = values
    book = PaperBookV1.from_okx_v1(
        rows["book"],
        tick=_decimal(i.tick_size, positive=True),
        lot=_decimal(i.lot_size, positive=True),
    )
    return RankedSwapObservationV1(
        i.canonical_instrument_id,
        n,
        mark,
        _timestamp(rows["mark"]) / 1000,
        acquired["mark"],
        output / "receipts.json",
        index,
        volume,
        oi,
        funding if funding_current else None,
        book,
        _timestamp(rows["book"]) / 1000,
        acquired["book"],
        hashes,
        observations,
        i.instrument_type,
        expiry,
        i.quote_currency,
        i.settlement_currency,
    )


def ranked_quote_key_v1(legacy_key, quote):
    # Existing USDT archives retain their original field names.
    return legacy_key if quote == "USDT" else legacy_key.replace("usdt", "quote")


def ranked_fx_source_v1(base, quote):
    # For equal currencies the fresh underlying index witnesses the quote identity.
    return f"{base}-{quote}" if quote == "USDC" else f"USDC-{quote}"


def _quote_fx_v1(payload, epoch, digest, base, quote):
    from src.ops.governed_productive_monetary_normalization_v1.contracts_v1 import (
        conversion_edge_digest_v1,
    )
    from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1

    if quote == "USDT":
        edge = _fx_edge(payload, epoch, digest)
        return edge.normalized_rate, conversion_edge_digest_v1(edge)
    row = _one(payload, ranked_fx_source_v1(base, quote))
    price = _decimal(row["idxPx"], positive=True)
    rate = Decimal(1) if quote == "USDC" else Decimal(1) / price
    return rate, canonical_digest_v1(
        dict(
            source=digest,
            epoch=epoch,
            pair=row["instId"],
            source_currency=quote,
            target_currency="USDC",
            rate=str(rate),
        )
    )


def _fx_edge(payload, epoch, digest):
    from src.ops.governed_productive_monetary_normalization_v1.usdt_usdc_index_observation_v1 import (
        build_usdt_usdc_conversion_edge_from_index_tickers_v1,
    )
    from src.ops.full_core_live_path_composition_root_v1.execution_admission_contract_v1 import (
        FreshPretradeGetStatusV1,
    )

    return build_usdt_usdc_conversion_edge_from_index_tickers_v1(
        index_tickers_payload=payload,
        decision_epoch=epoch,
        observed_at=epoch,
        fresh_pretrade_get_status=FreshPretradeGetStatusV1.TRUSTED_PRESENT.value,
        pair_base_currency="USDC",
        pair_quote_currency="USDT",
        provenance_ref=digest,
    )


def observe_ranked_entry_fx_v1(
    assignment, market, cycle, *, transport, clock, admission=None, base_per_contract=None
):
    """Value the original native mark for this entry decision only. Never mutate a portfolio."""
    from urllib.parse import parse_qs, urlsplit

    from src.ops.governed_productive_monetary_normalization_v1.constants_v1 import (
        USDT_USDC_ENDPOINT,
    )
    from src.ops.governed_productive_monetary_normalization_v1.contracts_v1 import (
        MonetaryNormalizationError,
    )
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
        CANONICAL_HOST,
    )

    reversal = cycle["decision_outcome"] == "net_reversal" and assignment.supports_net_reversal(
        cycle.get("session_id")
    )
    if not reversal and cycle["decision_outcome"] not in {"enter_long", "enter_short"}:
        return None
    selected = assignment if admission is None else admission
    instrument = selected.instrument
    global_slot = getattr(assignment, "global_assignment", False)
    quote = instrument.quote_currency
    source_pair = ranked_fx_source_v1(instrument.base_currency, quote)
    if (
        (
            instrument.venue_native_inst_id,
            instrument.canonical_instrument_id,
            instrument.quote_currency,
            instrument.settlement_currency,
        )
        != (
            market.native_id,
            market.canonical_id,
            market.quote_currency if global_slot else "USDT",
            market.settlement_currency if global_slot else "USDT",
        )
        or transport.venue_instrument_id != market.native_id
        or selected.lane_id != assignment.lane_id
        or (
            assignment.instrument.canonical_instrument_id,
            assignment.instrument.venue_native_inst_id,
        )
        != (market.canonical_id, market.native_id)
        or not cycle["decision_id"]
    ):
        raise ValueError("I17_SWAP_ENTRY_FX_SCOPE_MISMATCH")
    ref = dict(
        decision_id=cycle["decision_id"],
        decision_outcome=cycle["decision_outcome"],
        lane_id=assignment.lane_id,
        n5_selection_digest=assignment.selection.integrity_digest,
        entry_selection_digest=selected.selection.integrity_digest,
        instrument_id=market.canonical_id,
        venue_native_id=market.native_id,
        mark_sha256=market.source_hashes["mark"],
        market_event_unix=market.market_event_unix,
    )
    query = {"instId": source_pair}
    started = clock()
    response = transport.get_json(USDT_USDC_ENDPOINT, query)
    received = clock()
    raw = response.body
    digest = sha256(raw).hexdigest()
    durable_bytes_v1(market.receipt_path.parent / "entry-fx.json", raw)
    receipt = dict(
        ref,
        method="GET",
        url=response.url,
        http_status=response.status,
        received_at_unix=received,
        requested_at_unix=started,
        body_sha256=digest,
    )
    immutable_json_v1(market.receipt_path.parent / "entry-fx-receipt.json", receipt)
    try:
        url = urlsplit(response.url)
        if admission is not None:
            admission.require_current_v1(received)
        if (
            response.status != 200
            or response.path != USDT_USDC_ENDPOINT
            or (url.scheme, url.netloc, url.path) != ("https", CANONICAL_HOST, USDT_USDC_ENDPOINT)
            or parse_qs(url.query, keep_blank_values=True) != {"instId": [source_pair]}
            or json.loads(raw) != response.payload
            or response.payload.get("code") != "0"
            or not market.mark_acquired_unix <= started <= received
        ):
            raise ValueError("I17_SWAP_ENTRY_FX_GET_MISMATCH")
        row = _one(response.payload, source_pair)
        _fresh(row, received, received, classify_live_mark_price_freshness_v1)
        mark_row = _one(market.source_observations["mark"].payload, market.native_id)
        _fresh(mark_row, market.mark_acquired_unix, received, classify_live_mark_price_freshness_v1)
        mark = _decimal(mark_row["markPx"], positive=True)
        epoch = datetime.fromtimestamp(received, timezone.utc).isoformat()
        rate, edge_digest = _quote_fx_v1(
            response.payload, epoch, digest, instrument.base_currency, quote
        )
        if not getattr(instrument, "base_currency", None) or (
            getattr(instrument, "contract_value_currency", None) != instrument.base_currency
        ):
            raise ValueError("I17_SWAP_NATIVE_CONTRACT_UNIT_UNPROVEN")
        contract_value = _decimal(
            base_per_contract if base_per_contract is not None else instrument.contract_value,
            positive=True,
        )
        minimum = _decimal(getattr(instrument, "minimum_order_size", None), positive=True)
        lot = _decimal(getattr(instrument, "lot_size", None), positive=True)
        if minimum % lot:
            raise ValueError("I17_SWAP_MINIMUM_OFF_NATIVE_GRID")
        return dict(
            ref,
            status="OBSERVED",
            valuation_epoch=epoch,
            original_fx_sha256=digest,
            edge_digest=edge_digest,
            **{
                ranked_quote_key_v1("usdc_per_usdt", quote): str(rate),
                ranked_quote_key_v1("mark_usdt_per_base", quote): str(mark),
            },
            **(
                {"quote_currency": quote, "settlement_currency": instrument.settlement_currency}
                if quote != "USDT" or instrument.settlement_currency != quote
                else {}
            ),
            mark_usdc_per_base=str(mark * rate),
            base_currency=instrument.base_currency,
            base_per_contract=str(contract_value),
            minimum_contracts=str(minimum),
            lot_size_contracts=str(lot),
            minimum_mark_notional_usdc=str(mark * contract_value * minimum * rate),
        )
    except (MonetaryNormalizationError, KeyError, ValueError, TypeError, DecimalException) as exc:
        return dict(ref, status="UNAVAILABLE", original_fx_sha256=digest, reason=str(exc))


@dataclass(frozen=True)
class RankedCardWindowV1:
    key: tuple
    finalized_close_count: int
    sources: dict
    directory: Path
    producer: CanonicalVolatilityTypedRuntimeProducerScaffoldV1


def _card_source(market, label, route, transport, clock):
    from urllib.parse import parse_qs, urlsplit
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
        CANONICAL_HOST,
    )

    path, query = route
    started = clock()
    response = transport.get_json(path, query)
    received = clock()
    url = urlsplit(response.url)
    if (
        response.status != 200
        or response.path != path
        or (url.scheme, url.netloc, url.path) != ("https", CANONICAL_HOST, path)
        or parse_qs(url.query, keep_blank_values=True) != {k: [v] for k, v in query.items()}
        or not isinstance(response.payload, dict)
        or response.payload.get("code") != "0"
        or json.loads(response.body) != response.payload
        or not market.mark_acquired_unix <= started <= received
    ):
        raise ValueError("SHADOW_CARD_SOURCE_MISMATCH:" + label)
    digest = sha256(response.body).hexdigest()
    durable_bytes_v1(market.receipt_path.parent / (label + ".json"), response.body)
    return response.payload, dict(
        path=path, query=query, requested_at_unix=started, received_at_unix=received, sha256=digest
    )


def prepare_ranked_card_inputs_v1(entry, market, session_id):
    """Prepare a session-local finalized minute pair and a mark-bound preconfirmation valuation."""
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        ranked_card_window_queries_v1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_candidate_input_gate_v1 import (
        finalized_candidate_candle_history_rejection_codes_v1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_runtime_cycle_v1 import (
        extract_finalized_candle_closes_v1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_dk_mv2_typed_vol_hot_path_join_v1 import (
        prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1,
    )
    from src.ops.full_core_live_path_composition_root_v1.current_productive_g17_pt1m_mark_sample_adapter_v1 import (
        extract_full_core_g17_pt1m_mark_ingest_fields_v1,
    )
    from src.ops.governed_productive_monetary_normalization_v1.constants_v1 import (
        USDT_USDC_ENDPOINT,
    )
    from src.ops.governed_productive_monetary_normalization_v1.contracts_v1 import (
        MonetaryNormalizationError,
    )

    slot = entry.assignment
    selection = slot.selection
    if market.receipt_path.parent.parent.name != session_id:
        raise ValueError("SHADOW_CARD_SESSION_MISMATCH")
    if (
        selection.instrument_id,
        selection.venue_native_id,
        entry.transport.venue_instrument_id,
    ) != (market.canonical_id, market.native_id, market.native_id):
        raise ValueError("SHADOW_CARD_SLOT_MISMATCH")
    c1 = int(market.market_event_unix // 60) * 60 - 60
    key = (session_id, slot.lane_id, selection.integrity_digest, market.native_id, c1)
    window = entry.card_window
    if window is None or window.key != key:
        sources = {}
        payloads = {}
        for label, route in ranked_card_window_queries_v1(
            market.native_id, assignment=slot
        ).items():
            payloads[label], sources[label] = _card_source(
                market, label, route, entry.transport, entry.clock
            )
        candles = payloads["trade-candles"]
        failures = finalized_candidate_candle_history_rejection_codes_v1(candles)
        if failures:
            raise ValueError("SHADOW_CARD_TRADE_WINDOW:" + ",".join(failures))
        closes, trade_c1 = extract_finalized_candle_closes_v1(candles)
        received = datetime.fromtimestamp(
            sources["mark-candles"]["received_at_unix"], timezone.utc
        ).isoformat()
        marks = payloads["mark-candles"]
        extracted = extract_full_core_g17_pt1m_mark_ingest_fields_v1(
            marks,
            venue="OKX",
            canonical_instrument_id=market.canonical_id,
            venue_instrument_id=market.native_id,
            receive_or_capture_timestamp=received,
        )
        if (
            extracted.failure_codes
            or extracted.samples[-1].event_time_unix_seconds != c1
            or trade_c1 != c1
            or any(r["received_at_unix"] < c1 + 60 for r in sources.values())
        ):
            raise ValueError("SHADOW_CARD_WINDOW_MINUTE_MISMATCH")
        g17 = prepare_current_productive_g17_dk_mv2_typed_vol_hot_path_v1(
            evidence_store_root=entry.reconciliation_root / "card-window",
            bound_instrument=selection,
            mark_candles_payload=marks,
            receive_or_capture_timestamp=received,
        )
        if g17.fail_closed or not g17.estimate_present or g17.producer is None:
            raise ValueError("SHADOW_CARD_G17_UNAVAILABLE")
        window = RankedCardWindowV1(
            key, len(closes), sources, market.receipt_path.parent, g17.producer
        )
        entry.card_window = window

    else:
        for label, receipt in window.sources.items():
            source_path = window.directory / (label + ".json")
            if (
                not source_path.is_file()
                or sha256(source_path.read_bytes()).hexdigest() != receipt["sha256"]
            ):
                entry.card_window = None
                raise ValueError("SHADOW_CARD_WINDOW_SOURCE_CHANGED")

    quote = slot.instrument.quote_currency
    source_pair = ranked_fx_source_v1(slot.instrument.base_currency, quote)
    payload, fx = _card_source(
        market,
        "card-fx",
        (USDT_USDC_ENDPOINT, {"instId": source_pair}),
        entry.transport,
        entry.clock,
    )
    now = entry.clock()
    row = _one(payload, source_pair)
    if int(now // 60) * 60 - 60 != c1:
        raise ValueError("SHADOW_CARD_WINDOW_MINUTE_MISMATCH")
    _fresh(row, fx["received_at_unix"], now, classify_live_mark_price_freshness_v1)
    _fresh(
        _one(market.source_observations["mark"].payload, market.native_id),
        market.mark_acquired_unix,
        now,
        classify_live_mark_price_freshness_v1,
    )
    _fresh(
        _one(market.source_observations["book"].payload),
        market.book_acquired_unix,
        now,
        classify_live_best_bid_ask_freshness_v1,
    )
    try:
        rate, _ = _quote_fx_v1(
            payload,
            datetime.fromtimestamp(now, timezone.utc).isoformat(),
            fx["sha256"],
            slot.instrument.base_currency,
            quote,
        )
    except MonetaryNormalizationError as exc:
        raise ValueError(str(exc)) from exc
    receipt = dict(
        reviewed_at_unix=now,
        finalized_close_count=window.finalized_close_count,
        session_id=session_id,
        assignment=slot.reference(),
        mark_sha256=market.source_hashes["mark"],
        mark_event_unix=market.market_event_unix,
        c1_open_unix=c1,
        window_directory=window.directory.name,
        windows=window.sources,
        fx=fx,
        **{ranked_quote_key_v1("usdc_per_usdt", quote): str(rate)},
        mark_usdc_per_base=str(
            _decimal(market.source_observations["mark"].payload["data"][0]["markPx"], positive=True)
            * rate
        ),
    )
    immutable_json_v1(market.receipt_path.parent / "card-inputs.json", receipt)
    return receipt
