"""Decision-bound first purchase for ranked Shadow swaps and dated futures."""

from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from collections.abc import Callable
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from src.governance.capital_risk_sizing_v1 import InstrumentQuantityConstraintsV1
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import (
    PaperBookV1,
    _decimal,
    _fresh,
    _one,
    _timestamp,
)
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.full_core_live_path_composition_root_v1.current_productive_venue_plan_v1 import (
    try_bind_current_productive_venue_plan_v1,
)
from src.ops.full_core_live_path_composition_root_v1.final_order_envelope_v1 import (
    bind_final_order_envelope_from_venue_plan_v1,
)
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    durable_bytes_v1,
    exclusive_v1,
    immutable_json_v1,
)
from src.ops.instrument_card_stream_v1 import (
    bind_shadow_slot_entry_budget_v1,
    plain,
    ranked_shadow_slot_budget_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
    CANONICAL_HOST,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.eea_public_md_transport_v1 import (
    EeaPublicMdTransportError,
)
from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
    classify_live_best_bid_ask_freshness_v1,
    classify_live_mark_price_freshness_v1,
)
from src.ops.portfolio_capital_reservation_budget_v1.sizing_binding_v1 import opening_order_side_v1
from src.ops.ranked_shadow_entry_selection_v1 import (
    read_ranked_entry_bound_v1,
    resolve_ranked_shadow_entry_selection_v1,
)
from src.ops.ranked_slot_run_source_v1 import RankedRunSlotV1
from src.ops.portfolio_capital_reservation_budget_v1.test_phase_limits_v1 import (
    BoundedSlotEntryBudgetV1,
)
from src.ops.portfolio_capital_reservation_budget_v1.sizing_binding_v1 import (
    ReservationSizingBindingV1,
    request_digest_v1,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.network_boundary_guard_v1 import (
    NetworkBoundaryError,
)
from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.wallclock_evidence_v1 import (
    WallclockEvidenceError,
)
from trading.master_v2.canonical_core_runtime_integration_intent_pipeline_bridge_v0 import (
    build_capital_risk_sizing_input_from_decision_v0,
)
from src.ops.ranked_swap_shadow_observation_v1 import RankedCardWindowV1, observe_ranked_entry_fx_v1
from trading.master_v2.capital_risk_sizing_offline_replay_binding_adapter_v0 import (
    bind_capital_risk_sizing_offline_replay_evidence_v0,
    default_offline_replay_capital_context_v0,
)
from trading.master_v2.canonical_order_intent_offline_replay_binding_adapter_v0 import (
    bind_canonical_order_intent_offline_replay_evidence_v0,
)
from trading.master_v2.mv2_offline_boundary_dynamic_price_context_v1 import (
    build_mv2_offline_boundary_dynamic_price_context_v1,
)


from src.ops.ranked_swap_shadow_observation_v1 import ranked_quote_key_v1

BOOK_FILL_SCOPE = ("LANE_4", "CSOPSKHYNIX2L-USDT-SWAP")


def _independent_entry(entry, session):
    ref = entry.get("n5_assignment") or {}
    return (
        ref.get("independent_shadow_session") == entry.get("session_id") == session
        and bool(session)
        and entry["lane_id"] == ref.get("lane_id") == "LANE_1"
        and entry["venue_native_id"] == ref.get("venue_native_id")
        and entry["instrument_id"] == ref.get("canonical_instrument_id")
    )


def _prepared_slot4_entry(entry, session):
    ref = entry.get("n5_assignment") or {}
    return (
        bool(session)
        and entry.get("slot4_position_session") == entry.get("session_id") == session
        and entry["lane_id"] == ref.get("lane_id") == "LANE_4"
        and entry["instrument_id"] == ref.get("canonical_instrument_id")
        and entry["venue_native_id"] == ref.get("venue_native_id")
    )


def _native_constraints(inventory, instrument, *, global_assignment=False):
    native = instrument.venue_native_inst_id
    row = _one(inventory, native)
    if (
        row["instType"],
        row["ctType"],
        row["state"],
        row["settleCcy"],
        row["ctValCcy"],
        row["uly"],
    ) != (
        instrument.instrument_type if global_assignment else "SWAP",
        "linear",
        "live",
        instrument.settlement_currency if global_assignment else "USDT",
        instrument.base_currency,
        f"{instrument.base_currency}-{instrument.quote_currency}"
        if global_assignment
        else f"{instrument.base_currency}-USDT",
    ):
        raise ValueError("SHADOW_FIRST_PURCHASE_NATIVE_METADATA_MISMATCH")
    if (
        global_assignment
        and instrument.instrument_type == "FUTURES"
        and (
            _timestamp(row, "expTime") / 1000
            != datetime.fromisoformat(instrument.expiry_time.replace("Z", "+00:00")).timestamp()
        )
    ):
        raise ValueError("SHADOW_FIRST_PURCHASE_CONTRACT_EXPIRY_MISMATCH")
    size, lot, minimum, tick = (
        _decimal(row[k], positive=True) for k in ("ctVal", "lotSz", "minSz", "tickSz")
    )
    if global_assignment and (instrument.contract_value_currency != instrument.base_currency):
        raise ValueError("SHADOW_FIRST_PURCHASE_CONTRACT_UNIT_MISMATCH")
    if (size, lot, minimum, tick) != tuple(
        map(
            Decimal,
            (
                instrument.contract_value,
                instrument.lot_size,
                instrument.minimum_order_size,
                instrument.tick_size,
            ),
        )
    ):
        raise ValueError("SHADOW_FIRST_PURCHASE_NATIVE_GRID_CHANGED")
    if global_assignment:
        try:
            size *= _decimal(row.get("ctMult"), positive=True)
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("SHADOW_FIRST_PURCHASE_CONTRACT_MULTIPLIER_INVALID") from exc
    return InstrumentQuantityConstraintsV1(
        instrument_id=instrument.canonical_instrument_id,
        market_type="futures",
        contract_kind="LINEAR",
        contract_multiplier=size,
        lot_size=lot,
        minimum_quantity=minimum,
        maximum_quantity=_decimal(row["maxMktSz"], positive=True),
        minimum_notional=None,
        tick_size=tick,
        instrument_metadata_version=canonical_digest_v1(row),
    )


def _cost_limit(state, market, native, mark, side, stop_distance, available, loss, *, lane):
    """Find the largest lot affordable on both sides of this book, before original CRS."""
    return ranked_shadow_book_cost_limit_v1(
        state.portfolio.model.params,
        market.book,
        market.source_observations["funding"].payload if market.expiry_unix is None else None,
        market.native_id,
        native,
        mark,
        side,
        stop_distance,
        available,
        loss,
        lane=lane,
        delivery_future=market.expiry_unix is not None,
        quote_currency=market.quote_currency,
    )


def ranked_shadow_book_cost_limit_v1(
    params,
    book,
    funding_payload,
    native_id,
    native,
    mark,
    side,
    stop_distance,
    available,
    loss,
    *,
    lane,
    delivery_future=False,
    quote_currency="USDT",
):
    fee, slip = (
        v / 10000
        for v in (
            params.fee_rate_bps,
            params.slippage_bps,
        )
    )
    opening_fee = fee if (lane, native_id) == BOOK_FILL_SCOPE else Decimal(0)
    if not (0 <= fee and 0 <= slip < 1):
        raise ValueError("SHADOW_FIRST_PURCHASE_COST_INPUT_INVALID")
    funding_rate = Decimal(0)
    if not delivery_future:
        funding = _one(funding_payload, native_id)
        floor, ceiling = map(_decimal, (funding["minFundingRate"], funding["maxFundingRate"]))
        if not floor <= _decimal(funding["fundingRate"]) <= ceiling:
            raise ValueError("SHADOW_FIRST_PURCHASE_COST_INPUT_INVALID")
        funding_rate = max(Decimal(0), ceiling if side == "BUY" else -floor)

    def costs(count):
        opening, closing = (
            book.executable_price_v1(s, count, native.tick_size)
            for s in (side, "SELL" if side == "BUY" else "BUY")
        )
        if opening is None or closing is None:
            return None
        base = count * native.contract_multiplier
        worst = max(mark + stop_distance, opening, closing)
        crossing = max(Decimal(0), opening - mark if side == "BUY" else mark - opening)
        closing_cross = max(Decimal(0), mark - closing if side == "BUY" else closing - mark)
        allowance = base * (
            max(mark * slip, crossing)
            + max(worst * slip, closing_cross)
            + (mark + worst) * (1 + slip) * fee
            + worst * funding_rate
        )
        if (
            base * mark + allowance > available
            or base * opening * (1 + opening_fee) > available
            or base * stop_distance + allowance > loss
        ):
            return None
        return {
            ranked_quote_key_v1("cost_allowance_usdt", quote_currency): str(allowance),
            ranked_quote_key_v1("opening_book_usdt_per_base", quote_currency): str(opening),
            ranked_quote_key_v1("closing_book_usdt_per_base", quote_currency): str(closing),
        }

    lot = native.lot_size
    high = int(min(native.maximum_quantity, available / (mark * native.contract_multiplier)) // lot)
    low = 0
    while low < high:
        mid = (low + high + 1) // 2
        if costs(mid * lot) is None:
            high = mid - 1
        else:
            low = mid
    if low * lot < native.minimum_quantity:
        raise ValueError("SHADOW_FIRST_PURCHASE_MINIMUM_LOT_NOT_ADMITTED")
    return low * lot, costs


def _retained_book(market):
    book = json.loads(market.receipt_path.read_bytes())["book"]
    raw = (market.receipt_path.parent / "book.json").read_bytes()
    if (
        book["sha256"] != market.source_hashes["book"]
        or raw != market.source_observations["book"].body
        or book["received_at_unix"] != market.book_acquired_unix
    ):
        raise ValueError("SHADOW_FIRST_PURCHASE_BOOK_SOURCE_MISMATCH")
    return dict(book, body=raw.decode(), url=market.source_observations["book"].url)


def _executable_book_price(
    book, lane, instrument, native, side, quantity, now, *, assignment=None, position_session=None
):
    payload = json.loads(book["body"])
    row = _one(payload)
    url = urlsplit(book["url"])
    if book.get("path") == "books5":
        from src.ops.ranked_shadow_ws_v1 import verify_push, BOOK, EEA_PUBLIC_WS_BASE

        if not (
            lane in ("LANE_1", "LANE_4")
            and assignment
            and (
                lane == "LANE_1"
                or (position_session and "independent_shadow_session" not in assignment)
            )
            and assignment.get("lane_id") == lane
            and assignment.get("venue_native_id") == instrument
            and book["assignment"] == assignment
            and book["url"] == EEA_PUBLIC_WS_BASE
        ):
            raise ValueError("SHADOW_FIRST_PURCHASE_BOOK_SOURCE_MISMATCH")
        verify_push(
            book,
            book["body"].encode(),
            BOOK,
            instrument,
            assignment.get("independent_shadow_session") if lane == "LANE_1" else position_session,
            lane=lane,
        )
    elif (
        (
            (lane, instrument) != BOOK_FILL_SCOPE
            and not (
                lane in {"LANE_1", "LANE_4"}
                and assignment
                and assignment["lane_id"] == lane
                and assignment["venue_native_id"] == instrument
            )
        )
        or payload["code"] != "0"
        or row.get("instId", instrument) != instrument
        or book["path"] != "/api/v5/market/books"
        or book["query"] != {"instId": instrument, "sz": "5"}
        or (url.scheme, url.netloc, url.path) != ("https", CANONICAL_HOST, book["path"])
        or parse_qs(url.query, keep_blank_values=True) != {"instId": [instrument], "sz": ["5"]}
        or sha256(book["body"].encode()).hexdigest() != book["sha256"]
    ):
        raise ValueError("SHADOW_FIRST_PURCHASE_BOOK_SOURCE_MISMATCH")
    _fresh(row, book["received_at_unix"], now, classify_live_best_bid_ask_freshness_v1)
    depth = PaperBookV1.from_okx_v1(row, tick=native.tick_size, lot=native.lot_size)
    price = depth.executable_price_v1(side, quantity, native.tick_size)
    if price is None:
        raise ValueError("SHADOW_INSUFFICIENT_EXECUTABLE_DEPTH")
    return price


def _slot4_execution(entry, book, native, side, count, checked_at, fee_bps):
    """Use actual native depth. A conservative sizing price is not a fill."""
    if (
        not _prepared_slot4_entry(entry, entry["session_id"])
        or side not in ("BUY", "SELL")
        or count <= 0
        or count % native.lot_size
    ):
        raise ValueError("SLOT4_BOOK_SCOPE_MISMATCH")
    price = _executable_book_price(
        book,
        "LANE_4",
        entry["venue_native_id"],
        native,
        side,
        count,
        checked_at,
        assignment=entry["n5_assignment"],
        position_session=entry.get("slot4_position_session"),
    )
    depth = PaperBookV1.from_okx_v1(
        _one(json.loads(book["body"])), tick=native.tick_size, lot=native.lot_size
    )
    execution = depth.execution_v1(side, count)
    if execution is None:
        raise ValueError("SHADOW_INSUFFICIENT_EXECUTABLE_DEPTH")
    average, turnover = execution
    # Preserve the original grid price representation for existing receipts.
    if price * count != turnover:
        price = average
    notional = turnover * native.contract_multiplier
    return dict(
        schema="slot4.shadow.book.v1",
        book_sha256=book["sha256"],
        checked_at_unix=checked_at,
        side=side,
        contracts=str(count),
        price=str(price),
        notional=str(notional),
        fee=str(notional * Decimal(fee_bps) / 10000),
    )


def slot4_booking_digest_v1(proof, book, booked_at, cycle_id, fill_id):
    """Check the same book again at the actual simulated booking boundary."""
    if not (
        proof["checked_at_unix"] <= booked_at
        and proof["book_sha256"] == book["sha256"] == sha256(book["body"].encode()).hexdigest()
    ):
        raise ValueError("SLOT4_BOOK_BINDING_MISMATCH")
    _fresh(
        _one(json.loads(book["body"])),
        book["received_at_unix"],
        booked_at,
        classify_live_best_bid_ask_freshness_v1,
    )
    return canonical_digest_v1(dict(proof=proof, booked_at=booked_at, cycle=cycle_id, fill=fill_id))


def _slot4_check_fill(cycle, receipt, entry, book, native, side, count, checked_at):
    evidence = _slot4_execution(
        entry,
        book,
        native,
        side,
        count,
        checked_at,
        cycle["portfolio_snapshot"]["params"]["fee_rate_bps"],
    )
    fill = cycle["fill"]
    price = Decimal(evidence["price"])
    mark = Decimal(str(cycle["feature_regime"]["mark_price"]))
    mark_value = mark * count * native.contract_multiplier
    notional = Decimal(evidence["notional"])
    adverse = notional - mark_value if side == "BUY" else mark_value - notional
    if not (
        evidence == receipt["slot4_execution"]
        and fill["slot4_execution_digest"]
        == slot4_booking_digest_v1(
            evidence, book, fill["booked_at_unix"], cycle["cycle_id"], cycle["fill_id"]
        )
        and fill["side"] == side
        and Decimal(fill["quantity_contracts"]) == count
        and Decimal(fill["quantity"]) == count * native.contract_multiplier
        and Decimal(fill["reference_price"]) == Decimal(fill["mark_price"]) == mark
        and Decimal(fill["fill_price"]) == Decimal(fill["simulated_fill_price"]) == price
        and Decimal(fill["notional"]) == Decimal(evidence["notional"])
        and Decimal(fill["fee"])
        == Decimal(fill["fee_amount"])
        == Decimal(evidence["fee"]).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_EVEN)
        and Decimal(fill["slippage_cost"])
        == Decimal(fill["slippage_amount"])
        == max(Decimal(0), adverse)
    ):
        raise ValueError("SLOT4_BOOK_FILL_MISMATCH")
    return price


def _check_book_fill(entry, native, now):
    """Reprice the sized contracts from the same depth bytes at preparation and readback."""
    price = _executable_book_price(
        entry["fill_book"],
        entry["lane_id"],
        entry["venue_native_id"],
        native,
        entry["first_purchase_side"],
        Decimal(entry["quantity_contracts"]),
        now,
        **(
            dict(
                assignment=entry["n5_assignment"], position_session=entry["slot4_position_session"]
            )
            if entry["fill_book"].get("path") == "books5"
            else {}
        ),
    )
    if price != Decimal(entry["opening_book_usdt_per_base"]):
        raise ValueError("SHADOW_FIRST_PURCHASE_BOOK_PRICE_MISMATCH")
    return price


def _entry_limit_usdc(config, available, policy, book_fill):
    raw = config.get("shadow_entry_cost_limit_usdc")
    if raw is not None and (not isinstance(raw, str) or _decimal(raw) < 0):
        raise ValueError("SHADOW_FIRST_PURCHASE_COST_LIMIT_INVALID")
    limit = min(available, policy.per_entry_notional_limit)
    if book_fill:
        limit = min(limit, Decimal("10"))
    if raw is not None:
        limit = min(limit, Decimal(raw))
    return raw, limit


@dataclass(frozen=True)
class RankedShadowEntryCardV1:
    """One published N5 Shadow observation, reviewed with the native SWAP cost owner."""

    entry: object
    state: object
    market: object
    inputs: dict
    distance: Decimal
    body: dict
    bound: object
    root: Path

    def market_fields_v1(self):
        entry, market = self.entry, self.market
        slot = entry.assignment
        ref = slot.reference()
        lane = slot.lane_id
        from src.ops.ranked_shadow_entry_selection_v1 import (
            _selection_context,
            ranked_selection_not_yet_observed_v1,
        )

        config = json.loads(entry.config.read_bytes())
        current, admission = _selection_context(config, self.state.session_id, slot)
        now = entry.clock()
        if ranked_selection_not_yet_observed_v1(current, admission, now):
            raise ValueError("SHADOW_ENTRY_SELECTION_NOT_YET_OBSERVED")
        admission.require_current_v1(now)
        if admission.instrument != slot.instrument:
            raise ValueError("SHADOW_ENTRY_CARD_ADMISSION_CHANGED")
        inputs = self.inputs
        if (
            inputs["assignment"] != ref
            or inputs["session_id"] != self.state.session_id
            or inputs["mark_sha256"] != market.source_hashes["mark"]
            or inputs["mark_event_unix"] != market.market_event_unix
            or json.loads((market.receipt_path.parent / "card-inputs.json").read_bytes()) != inputs
        ):
            raise ValueError("SHADOW_CARD_INPUT_BINDING_MISMATCH")
        valuation = dict(
            card_inputs_digest=canonical_digest_v1(inputs),
            **{
                ranked_quote_key_v1("usdc_per_usdt", market.quote_currency): inputs[
                    ranked_quote_key_v1("usdc_per_usdt", market.quote_currency)
                ]
            },
            status="OBSERVED",
            lane_id=lane,
            instrument_id=market.canonical_id,
            venue_native_id=market.native_id,
        )
        budget = ranked_shadow_slot_budget_v1(
            self.state, lane, entry.policy, valuation, assignment=admission
        )
        available = Decimal(budget["available_amount"])
        _, limit = _entry_limit_usdc(config, available, entry.policy, False)
        return dict(
            original_n5_assignment=ref,
            entry_admission=admission.reference(),
            source_directory=market.receipt_path.parent.name,
            mark_event_unix=market.market_event_unix,
            market=dict(
                mark_price=market.mark,
                source_hashes=market.source_hashes,
                inventory_digest=canonical_digest_v1(entry.inventory),
                inputs=inputs,
            ),
            budget=dict(
                budget, observed_unix=inputs["reviewed_at_unix"], available_for_new_entry=str(limit)
            ),
            valid_until_unix=self.source_deadline_v1(),
            entry_limit_usdc=str(limit),
            adverse_exit_distance=str(self.distance),
            observed_unix=inputs["reviewed_at_unix"],
            runtime_authorization_effect="NONE",
        )

    def source_deadline_v1(self):
        from src.ops.peak_trade_public_market_data_runtime_v1.constants_v1 import (
            PUBLIC_V1_BEST_BID_ASK_MAX_AGE_SECONDS,
            PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS,
        )

        sources = self.market.source_observations
        receipts = json.loads(self.market.receipt_path.read_bytes())
        deadlines = [self.inputs["c1_open_unix"] + 120]
        for label in ("mark", "index", "book", "ticker", "oi"):
            age = (
                PUBLIC_V1_BEST_BID_ASK_MAX_AGE_SECONDS
                if label == "book"
                else PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS
            )
            deadlines.append(
                min(
                    _timestamp(_one(sources[label].payload)) / 1000,
                    receipts[label]["received_at_unix"],
                )
                + age
            )
        fx = json.loads((self.market.receipt_path.parent / "card-fx.json").read_bytes())
        deadlines.append(
            min(_timestamp(_one(fx)) / 1000, self.inputs["fx"]["received_at_unix"])
            + PUBLIC_V1_MARK_PRICE_MAX_AGE_SECONDS
        )
        return min(*deadlines, self.market.cost_context_deadline())

    def validate_market_v1(self, lane, now):
        from src.ops.master_v2_card_precheck_v1 import matches_entry_card_version_v1

        body, market, entry = self.body, self.market, self.entry
        version = body["version"]
        current = self.market_fields_v1()
        if (
            lane != entry.assignment.lane_id
            or any(body.get(k) != value for k, value in current.items())
            or not matches_entry_card_version_v1(
                body, version, market.market_event_unix, market.mark
            )
            or not self.distance.is_finite()
            or self.distance <= 0
        ):
            raise ValueError("SHADOW_ENTRY_CARD_REVIEW_MISMATCH")
        self.check_publication_v1(now)

    def measure_sides_v1(self):
        body, market, entry = self.body, self.market, self.entry
        native = _native_constraints(
            entry.inventory,
            entry.assignment.instrument,
            global_assignment=entry.assignment.global_assignment,
        )
        mark = _decimal(
            market.source_observations["mark"].payload["data"][0]["markPx"], positive=True
        )
        fx = _decimal(
            self.inputs[ranked_quote_key_v1("usdc_per_usdt", market.quote_currency)], positive=True
        )
        available = Decimal(body["budget"]["available_amount"]) / fx
        sides = {}
        for side in ("BUY", "SELL"):
            try:
                capacity, _ = _cost_limit(
                    self.state,
                    market,
                    native,
                    mark,
                    side,
                    self.distance,
                    Decimal(body["entry_limit_usdc"]) / fx,
                    min(available, entry.policy.per_slot_test_loss_limit / fx),
                    lane=entry.assignment.lane_id,
                )
                sides[side] = dict(eligible=True, capacity_contracts=str(capacity), reasons=[])
            except ValueError as exc:
                sides[side] = dict(eligible=False, reasons=[str(exc)])
        return sides

    def check_publication_v1(self, now):
        body = self.body
        record = dict(body=body, sha256=canonical_digest_v1(body))
        for path in (
            self.root / "latest.json",
            self.root / "versions" / body["version"] / "market.json",
        ):
            if json.loads(path.read_bytes()) != record:
                raise ValueError("SHADOW_ENTRY_CARD_PUBLICATION_CHANGED")
        if (
            not self.inputs["reviewed_at_unix"] <= now < body["valid_until_unix"]
            or int(now // 60) * 60 - 60 != self.inputs["c1_open_unix"]
        ):
            raise ValueError("SHADOW_ENTRY_CARD_REVIEW_CLOCK_CHANGED")
        receipts = json.loads(self.market.receipt_path.read_bytes())
        for label, digest in self.market.source_hashes.items():
            raw = (self.market.receipt_path.parent / (label + ".json")).read_bytes()
            if (
                sha256(raw).hexdigest() != digest
                or receipts[label]["sha256"] != digest
                or (
                    label == "book"
                    and receipts[label]["received_at_unix"] != self.market.book_acquired_unix
                )
                or raw != self.market.source_observations[label].body
                or json.loads(raw) != self.market.source_observations[label].payload
            ):
                raise ValueError("SHADOW_ENTRY_CARD_SOURCE_CHANGED")
        window = self.entry.card_window
        if window is None or window.sources != self.inputs["windows"]:
            raise ValueError("SHADOW_ENTRY_CARD_WINDOW_CHANGED")
        for label, source in window.sources.items():
            if (
                sha256((window.directory / (label + ".json")).read_bytes()).hexdigest()
                != source["sha256"]
            ):
                raise ValueError("SHADOW_ENTRY_CARD_WINDOW_CHANGED")
        self.market.require_cost_context(now)
        for label in ("mark", "index", "book", "ticker", "oi"):
            _fresh(
                _one(self.market.source_observations[label].payload),
                receipts[label]["received_at_unix"],
                now,
                classify_live_best_bid_ask_freshness_v1
                if label == "book"
                else classify_live_mark_price_freshness_v1,
            )
        fx = self.inputs["fx"]
        raw = (self.market.receipt_path.parent / "card-fx.json").read_bytes()
        if sha256(raw).hexdigest() != fx["sha256"]:
            raise ValueError("SHADOW_ENTRY_CARD_FX_CHANGED")
        _fresh(
            _one(json.loads(raw), self.market.fx_source_pair),
            fx["received_at_unix"],
            now,
            classify_live_mark_price_freshness_v1,
        )


def _first_hit_side(carrier):
    if carrier is not None:
        for side in (carrier.bull_confirmation_state, carrier.bear_confirmation_state):
            if (
                side.assessment_state.value == "candidate"
                and side.distinct_confirmation_observation_count == 1
            ):
                return side
    return None


def ranked_first_hit_evidence_v1(state, cycle, sequence):
    side = _first_hit_side(state.card_confirmation)
    if side is None or not state.venue_flat or cycle["fill"] is not None:
        return None
    if state.fill_ledger and not (
        state.venue_instrument_id == BOOK_FILL_SCOPE[1]
        and len(state.fill_ledger) == 2
        and cycle["ranked_card_inputs"]["assignment"].get("slot4_successor")
    ):
        return None
    review = cycle["instrument_card_entry_review"]
    if review["opening_order_side"] != {"long": "BUY", "short": "SELL"}[side.side.value]:
        return None
    body = dict(
        session_id=state.session_id,
        assignment=cycle["ranked_card_inputs"]["assignment"],
        market_sequence=sequence,
        decision_id=cycle["decision_id"],
        card_version=review["card_version"],
        budget_digest=review["budget_digest"],
        observations=state.card_observations.to_dict(),
        confirmation=state.card_confirmation.to_dict(),
    )
    if state.fill_ledger:
        body["prior_fill_ids"] = [fill["fill_id"] for fill in state.fill_ledger]
    return dict(body=body, sha256=canonical_digest_v1(body))


def _verified_ranked_swap_sources(evidence_root, slot, session, tick):
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        swap_queries_v1,
    )

    relative = Path(tick["swap_public_facts"]["relative_receipt"])
    if (
        relative.parent.parent != Path("swap-public-facts") / session
        or relative.name != "receipts.json"
    ):
        raise ValueError("SHADOW_FIRST_HIT_SOURCE_PATH_INVALID")
    receipts = json.loads(_read_ranked_source(evidence_root, relative))
    hashes = tick["swap_public_facts"]["source_sha256"]
    instrument = slot.instrument
    expected = swap_queries_v1(
        instrument.venue_native_inst_id,
        f"{instrument.base_currency}-{instrument.quote_currency}",
        instrument_type=instrument.instrument_type,
    )
    if hashes.keys() != expected.keys() or receipts.keys() != expected.keys():
        raise ValueError("SHADOW_FIRST_HIT_SOURCE_CHANGED")
    ws = "ws_receipts_sha256" in tick["swap_public_facts"]
    funding = receipts.get("funding", {})
    push = "source" in funding or "proof" in funding
    if ws or push:
        from src.ops.ranked_shadow_ws_v1 import CHANNELS, verify_funding_push, verify_tick

        manifest = json.loads(
            _read_ranked_source(evidence_root, Path(evidence_root.name) / "session_manifest.json")
        )
        if manifest["session_id"] != session or manifest["n5_assignment"] != slot.reference():
            raise ValueError("SHADOW_FIRST_HIT_SOURCE_CHANGED")
        if ws:
            verify_tick(evidence_root, tick, manifest)
        elif push:
            verify_funding_push(
                evidence_root,
                tick,
                manifest,
                funding,
                _read_ranked_source(evidence_root, relative.with_name("funding.json")),
                instrument.instrument_type,
            )
    for label, digest in hashes.items():
        if (ws and label in CHANNELS) or (label == "funding" and push):
            continue
        path, query = expected[label]
        if (
            receipts[label]["path"] != path
            or receipts[label]["query"] != query
            or receipts[label]["sha256"] != digest
            or sha256(
                _read_ranked_source(evidence_root, relative.parent / (label + ".json"))
            ).hexdigest()
            != digest
        ):
            raise ValueError("SHADOW_FIRST_HIT_SOURCE_CHANGED")
    return relative, hashes


def _read_ranked_source(evidence_root, relative):
    parent = evidence_root.parent.resolve()
    path = parent / relative
    if relative.is_absolute() or not path.is_relative_to(parent) or path != path.resolve():
        raise ValueError("SHADOW_FIRST_HIT_SOURCE_PATH_INVALID")
    return path.read_bytes()


def _verified_ranked_cycle_card(evidence_root, slot, session, tick, cycle):
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        ranked_card_window_queries_v1,
    )

    def component(value):
        if not isinstance(value, str) or not value or Path(value).name != value or value == "..":
            raise ValueError("SHADOW_FIRST_HIT_SOURCE_PATH_INVALID")
        return value

    component(session)

    ref = slot.reference()
    review = cycle["instrument_card_entry_review"]
    inputs = cycle["ranked_card_inputs"]
    if (
        inputs["assignment"] != ref
        or inputs["session_id"] != session
        or cycle["session_id"] != session
        or (tick["canonical_instrument_id"], tick["venue_instrument_id"])
        != (ref["canonical_instrument_id"], ref["venue_native_id"])
    ):
        raise ValueError("SHADOW_FIRST_HIT_BINDING_CHANGED")

    relative, hashes = _verified_ranked_swap_sources(evidence_root, slot, session, tick)
    version = review["card_version"]
    if (
        not isinstance(version, str)
        or len(version) != 64
        or any(c not in "0123456789abcdef" for c in version)
    ):
        raise ValueError("SHADOW_FIRST_HIT_CARD_VERSION_INVALID")
    card_dir = Path("instrument-card-stream") / session / "instrument-cards" / slot.lane_id
    publication = json.loads(
        _read_ranked_source(evidence_root, card_dir / "versions" / version / "market.json")
    )
    card = publication["body"]
    if (
        publication["sha256"] != canonical_digest_v1(card)
        or card["version"] != version
        or canonical_digest_v1(dict(card, version=None)) != version
        or card["original_n5_assignment"] != ref
        or card["source_directory"] != relative.parent.name
        or card["market"]["inputs"] != inputs
        or card["market"]["source_hashes"] != hashes
        or json.loads(_read_ranked_source(evidence_root, relative.parent / "card-inputs.json"))
        != inputs
        or card["budget"]["source_digest"] != review["budget_digest"]
        or canonical_digest_v1(card["budget"]["original_snapshot"]) != review["budget_digest"]
        or review["mark_digest"] != hashes["mark"]
        or review["book_digest"] != hashes["book"]
    ):
        raise ValueError("SHADOW_FIRST_HIT_CARD_CHANGED")
    instrument = slot.instrument
    windows = ranked_card_window_queries_v1(instrument.venue_native_inst_id, assignment=slot)
    if inputs["windows"].keys() != windows.keys():
        raise ValueError("SHADOW_FIRST_HIT_SOURCE_CHANGED")
    window_dir = relative.parent.parent / component(inputs["window_directory"])
    for label in windows:
        if (
            sha256(_read_ranked_source(evidence_root, window_dir / (label + ".json"))).hexdigest()
            != inputs["windows"][label]["sha256"]
        ):
            raise ValueError("SHADOW_FIRST_HIT_WINDOW_CHANGED")
    if (
        sha256(_read_ranked_source(evidence_root, relative.parent / "card-fx.json")).hexdigest()
        != inputs["fx"]["sha256"]
    ):
        raise ValueError("SHADOW_FIRST_HIT_FX_CHANGED")
    return card


def inspect_ranked_first_hit_v1(evidence_root, slot, session, sequence=None):
    """Read one historical completed tick. No current portfolio or start admission is implied."""

    def row(name, select):
        found = None
        with (evidence_root / name).open("rb") as stream:
            for line in stream:
                item = json.loads(line)
                if select(item) == sequence:
                    if found is not None:
                        raise ValueError("SHADOW_FIRST_HIT_AMBIGUOUS_SEQUENCE")
                    found = item
        if found is None:
            raise ValueError("SHADOW_FIRST_HIT_INCOMPLETE_SEQUENCE")
        return found

    if sequence is None:
        marks, cycles = _ranked_first_hit_prefix(evidence_root, slot, session)
        return _inspect_ranked_first_hit_tick(
            evidence_root, slot, session, len(marks), marks[-1], cycles[-1]
        )
    if type(sequence) is not int or sequence < 1:
        raise ValueError("SHADOW_FIRST_HIT_INVALID_SEQUENCE")
    tick = row("market_data_sequence.jsonl", lambda r: r["sequence"])
    cycle = row(
        "bridge_cycle_ledger.jsonl",
        lambda r: r.get("shadow_decision_timing", {}).get("market_sequence"),
    )
    return _inspect_ranked_first_hit_tick(evidence_root, slot, session, sequence, tick, cycle)


def _inspect_ranked_first_hit_tick(evidence_root, slot, session, sequence, tick, cycle):
    from trading.market_state.distinct_market_observation_acceptor_v1 import (
        ObservationAcceptanceStateV1,
    )
    from trading.master_v2.directional_assessment_confirmation_integration_v1 import (
        DirectionalConfirmationSideStateCarrierV1,
    )

    record = cycle.get("ranked_first_hit")
    if record is None:
        raise ValueError("SHADOW_FIRST_HIT_NOT_RECORDED")
    body = record["body"]
    review = cycle["instrument_card_entry_review"]
    inputs = cycle["ranked_card_inputs"]
    ref = slot.reference()
    if (
        record["sha256"] != canonical_digest_v1(body)
        or body["session_id"] != session
        or cycle["session_id"] != session
        or inputs["session_id"] != session
        or inputs["assignment"] != ref
        or body["assignment"] != ref
        or body["decision_id"] != cycle["decision_id"]
        or body["market_sequence"] != sequence
        or cycle["fill"] is not None
        or body["card_version"] != review["card_version"]
        or body["budget_digest"] != review["budget_digest"]
        or (tick["canonical_instrument_id"], tick["venue_instrument_id"])
        != (ref["canonical_instrument_id"], ref["venue_native_id"])
    ):
        raise ValueError("SHADOW_FIRST_HIT_BINDING_CHANGED")

    card = _verified_ranked_cycle_card(evidence_root, slot, session, tick, cycle)
    obs = ObservationAcceptanceStateV1.from_dict(body["observations"])
    side = _first_hit_side(
        DirectionalConfirmationSideStateCarrierV1.from_dict(body["confirmation"])
    )
    identity = obs.last_accepted_observation_identity
    if (
        side is None
        or identity is None
        or side.session_id != session
        or identity.instrument_key() != side.instrument
        or side.instrument.canonical_instrument_id != ref["canonical_instrument_id"]
        or side.instrument.venue_instrument_id != ref["venue_native_id"]
        or identity.venue_event_time != tick["event_ts_unix"]
        or identity.mark_price != tick["mid_price"]
        or float(card["market"]["mark_price"]) != identity.mark_price
        or card["mark_event_unix"] != identity.venue_event_time
        or side.latest_accepted_market_observation_epoch != obs.market_observation_epoch
        or review["sides"][review["opening_order_side"]]["eligible"] is not True
        or review["opening_order_side"] != {"long": "BUY", "short": "SELL"}[side.side.value]
    ):
        raise ValueError("SHADOW_FIRST_HIT_CURSOR_CHANGED")
    return dict(
        status="HISTORICAL_FIRST_HIT",
        side=side.side.value,
        receipt=record,
        runtime_authorization_effect="NONE",
    )


def is_slot4_reentry_generation_v1(slot):
    return (
        slot.lane_id,
        slot.instrument.venue_native_inst_id,
    ) == BOOK_FILL_SCOPE and slot.predecessor is not None


def _ranked_first_hit_prefix(root, slot, session, *, pending_mark=False):
    manifest = json.loads((root / "session_manifest.json").read_bytes())
    if (manifest["session_id"], manifest["n5_assignment"]) != (session, slot.reference()):
        raise ValueError("SHADOW_FIRST_HIT_REPLAY_SCOPE_CHANGED")
    fills = root / "bridge_fill_ledger.jsonl"
    reentry = is_slot4_reentry_generation_v1(slot)
    if not reentry and fills.exists() and fills.stat().st_size:
        raise ValueError("SHADOW_FIRST_HIT_REPLAY_ALREADY_FILLED")

    def rows(name):
        return [json.loads(line) for line in (root / name).read_bytes().splitlines()]

    marks = rows("market_data_sequence.jsonl")
    cycles = rows("bridge_cycle_ledger.jsonl")
    if reentry:
        booked = [c for c in cycles if c.get("fill")]
        if len(booked) != 2 or not cycles:
            raise ValueError("SHADOW_REENTRY_FILL_HISTORY_REQUIRED")
        opened, closed = booked
        expected = [opened["fill"], closed["fill"]]
        last_exit = closed.get("ranked_shadow_exit") or {}
        if (
            not verify_ranked_first_purchase_v1(opened)
            or opened["ranked_shadow_first_purchase"]["entry"]["n5_assignment"] != slot.reference()
            or not closed["fill_id"]
            or closed["fill_id"] == opened["fill_id"]
            or last_exit.get("status") != "FILLED"
            or last_exit.get("opening_fill_id") != opened["fill_id"]
            or Decimal(last_exit["position_after_contracts"]) != 0
            or cycles[-1].get("ranked_first_hit", {}).get("body", {}).get("prior_fill_ids")
            != [f["fill_id"] for f in expected]
            or any(
                (root / name).is_symlink() or rows(name) != expected
                for name in ("bridge_fill_ledger.jsonl", "simulated_fills.jsonl")
            )
        ):
            raise ValueError("SHADOW_REENTRY_FILL_HISTORY_CHANGED")
    sequences = [c["shadow_decision_timing"]["market_sequence"] for c in cycles]
    if pending_mark is None:
        pending_mark = bool(sequences) and sequences[-1] == len(marks) - 1
    completed_marks = marks[:-1] if pending_mark else marks
    if (
        not completed_marks
        or not sequences
        or any(type(m["sequence"]) is not int or m["sequence"] != i for i, m in enumerate(marks, 1))
        or sequences != sorted(set(sequences))
        or sequences[0] < 1
        or sequences[-1] != len(completed_marks)
        or (not reentry and sequences != list(range(1, len(completed_marks) + 1)))
        or (not reentry and any(c["fill"] is not None for c in cycles))
    ):
        raise ValueError("SHADOW_FIRST_HIT_REPLAY_PREFIX_INCOMPLETE")
    by_sequence = dict(zip(sequences, cycles, strict=True))
    for tick in completed_marks:
        cycle = by_sequence.get(tick["sequence"])
        if reentry and (cycle is None or "ranked_card_inputs" not in cycle):
            _verified_ranked_swap_sources(root, slot, session, tick)
        else:
            _verified_ranked_cycle_card(root, slot, session, tick, cycle)
    if pending_mark:
        tick = marks[-1]
        relative, hashes = _verified_ranked_swap_sources(root, slot, session, tick)
        if any(
            str(relative) == mark["swap_public_facts"]["relative_receipt"]
            for mark in completed_marks
        ):
            raise ValueError("SHADOW_PENDING_MARK_RECEIPT_REUSED")
        # At this crash boundary the poll has written only its original swap sources.
        directory = root.parent / relative.parent
        if {path.name for path in directory.iterdir()} != {
            relative.name,
            *(f"{label}.json" for label in hashes),
        } or [d["decision_id"] for d in rows("decision_trace.jsonl")] != [
            c["decision_id"] for c in cycles
        ]:
            raise ValueError("SHADOW_PENDING_MARK_DECISION_PROGRESS")
        native = slot.instrument.venue_native_inst_id
        mark = _one(json.loads(_read_ranked_source(root, relative.with_name("mark.json"))), native)
        if (
            tick["venue_instrument_id"] != native
            or tick["canonical_instrument_id"] != slot.instrument.canonical_instrument_id
            or tick["event_ts_unix"] != _timestamp(mark) / 1000
            or tick["mid_price"] != float(_decimal(mark["markPx"], positive=True))
            or tick["price_basis_quote"]["body_sha256"] != hashes["book"]
        ):
            raise ValueError("SHADOW_PENDING_MARK_BINDING_CHANGED")
    return marks, cycles


def _reentry_opening_proof(root, slot, session, tick, cycle):
    """Verify local Cap24 and reconciliation readbacks before comparing relocated receipts."""
    from src.ops.single_selected_future_runtime_binding_v1.constants_v1 import (
        BINDING_RESULT_FILENAME,
        EVIDENCE_FILENAME,
        MANIFEST_FILENAME,
    )
    from src.ops.productive_reconciliation_runtime_binding_v1 import persistence_v1 as recon
    from src.ops.productive_reconciliation_runtime_binding_v1.models_v1 import (
        ProductiveReconciliationEvidenceV1,
    )

    parent = Path(tick["swap_public_facts"]["relative_receipt"]).parent / "cap24"
    selection = cycle["shadow_entry_selection"]
    pointer = selection["shadow_cap24"]
    raw_receipt = _read_ranked_source(root, parent / BINDING_RESULT_FILENAME)
    receipt = json.loads(raw_receipt)
    evidence = _read_ranked_source(root, parent / EVIDENCE_FILENAME)
    if (
        pointer
        != dict(
            root=str(root.parent / parent),
            result_digest=canonical_digest_v1(receipt),
            evidence_sha256=sha256(evidence).hexdigest(),
        )
        or set(_read_ranked_source(root, parent / MANIFEST_FILENAME).decode().splitlines())
        != {
            f"{sha256(raw_receipt).hexdigest()}  {BINDING_RESULT_FILENAME}",
            f"{sha256(evidence).hexdigest()}  {EVIDENCE_FILENAME}",
        }
        or receipt["n5_assignment"] != slot.reference()
        or receipt["gate"]["evidence"] != json.loads(evidence)
        or selection != cycle["ranked_shadow_first_purchase"]["selection"]
    ):
        raise ValueError("SHADOW_REENTRY_CAP24_CHANGED")
    folder = Path("entry-reconciliation") / session
    stored = ProductiveReconciliationEvidenceV1(
        **json.loads(_read_ranked_source(root, folder / recon.EVIDENCE_FILENAME))
    )
    portfolio = recon.snapshot_from_payload(
        json.loads(_read_ranked_source(root, folder / recon.PORTFOLIO_STATE_FILENAME))
    )
    manifest = _read_ranked_source(root, folder / recon.MANIFEST_FILENAME).decode().splitlines()
    if set(manifest) != {
        f"{sha256(_read_ranked_source(root, folder / name)).hexdigest()}  {name}"
        for name in (recon.PORTFOLIO_STATE_FILENAME, recon.EVIDENCE_FILENAME)
    }:
        raise ValueError("SHADOW_REENTRY_RECONCILIATION_CHANGED")
    verified = dict(
        ok=True,
        crashed_before_verify=False,
        verification=dict(
            ok=True, manifest_path=str(root.parent / folder / recon.MANIFEST_FILENAME)
        ),
        post_state_digest=portfolio.digest(),
        evidence_digest=stored.digest(),
        reloaded_digest=portfolio.digest(),
    )
    stored.verification_result = verified
    if stored.digest() != receipt["gate"]["reconciliation_result"]["evidence_digest"]:
        raise ValueError("SHADOW_REENTRY_RECONCILIATION_CHANGED")
    # Only the manifest pathname differs between two independently verified roots.
    del verified["verification"]["manifest_path"]
    receipt["gate"]["reconciliation_result"]["evidence_digest"] = stored.digest()
    return receipt


def verify_ranked_first_hit_replay_v1(
    original, replay, slot, session, sequence=None, *, pending_mark=False
):
    """Compare two stopped, isolated host prefixes before feeding the next offline mark."""
    if original.parent.resolve() == replay.parent.resolve():
        raise ValueError("SHADOW_FIRST_HIT_SEPARATE_REPLAY_REQUIRED")
    marks, cycles = _ranked_first_hit_prefix(original, slot, session, pending_mark=pending_mark)
    if sequence is not None and (
        type(sequence) is not int
        or sequence != cycles[-1]["shadow_decision_timing"]["market_sequence"]
    ):
        raise ValueError("SHADOW_FIRST_HIT_REPLAY_PREFIX_INCOMPLETE")
    replay_marks, replay_cycles = _ranked_first_hit_prefix(
        replay, slot, session, pending_mark=pending_mark
    )
    if is_slot4_reentry_generation_v1(slot):
        opening = next(c for c in cycles if c.get("fill"))
        replay_opening = next(c for c in replay_cycles if c.get("fill"))

        def proof(root, ticks, cycle):
            tick = ticks[cycle["shadow_decision_timing"]["market_sequence"] - 1]
            return _reentry_opening_proof(root, slot, session, tick, cycle)

        if proof(original, marks, opening) != proof(replay, replay_marks, replay_opening):
            raise ValueError("SHADOW_REENTRY_CAP24_CHANGED")
        pointer = opening["shadow_entry_selection"]["shadow_cap24"]
        replay_opening["shadow_entry_selection"]["shadow_cap24"] = pointer
        replay_opening["ranked_shadow_first_purchase"]["selection"]["shadow_cap24"] = pointer
    if marks != replay_marks or cycles != replay_cycles:
        raise ValueError("SHADOW_FIRST_HIT_REPLAY_CHANGED")
    sequence = cycles[-1]["shadow_decision_timing"]["market_sequence"]
    report = _inspect_ranked_first_hit_tick(
        original, slot, session, sequence, marks[sequence - 1], cycles[-1]
    )
    if report != _inspect_ranked_first_hit_tick(
        replay, slot, session, sequence, replay_marks[sequence - 1], replay_cycles[-1]
    ):
        raise ValueError("SHADOW_FIRST_HIT_REPLAY_CHANGED")
    if pending_mark:
        report = dict(report, pending_market_sequence=marks[-1]["sequence"])
    return dict(report, replay_verified_through=sequence)


def prepare_interrupted_ranked_session_v1(root, slot, session):
    """Pin the original Slot 4 crash boundary while holding the abandoned writer lock."""
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.constants_v1 import (
        CAPABILITY_ID,
    )
    from src.ops.integrated_paper_shadow_observation_wallclock_session_execution_v1.session_lock_v1 import (
        SessionLockV1,
    )
    from src.ops.ranked_shadow_slot4_pre_tick_v1 import read_slot4_pre_tick_checkpoint_v1
    from src.ops.paper_shadow_observation_operator_go_session_preregistration_v1.preregistration_contract_v1 import (
        parse_preregistration_contract_v1,
    )
    from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.authorization_artifact_v2 import (
        parse_authorization_artifact_v2,
        validate_authorization_artifact_v2,
    )

    with SessionLockV1(root / "session.lock", session, CAPABILITY_ID).hold_interrupted():
        from src.ops.ranked_shadow_slot4_scope_recovery_v1 import (
            prepared_position,
            prepare_position,
        )

        occupied = prepared_position(slot) and bool((root / "simulated_fills.jsonl").stat().st_size)
        empty_journals = (
            ("killstate_events.jsonl",)
            if occupied or is_slot4_reentry_generation_v1(slot)
            else ("killstate_events.jsonl", "simulated_fills.jsonl")
        )
        if any(
            (root / name).exists()
            for name in (
                "shutdown_reason.json",
                "terminal_verdict.json",
                "integrity_manifest.json",
                "evidence_manifest.sha256",
            )
        ) or any((root / name).stat().st_size for name in empty_journals):
            raise ValueError("SHADOW_RESTART_SESSION_TERMINAL_OR_FILLED")
        checkpoint = read_slot4_pre_tick_checkpoint_v1(root, slot, session)
        prereg = parse_preregistration_contract_v1(json.loads((root / "prereg.json").read_bytes()))
        artifact = parse_authorization_artifact_v2(
            json.loads((root / "authorization_artifact.json").read_bytes())
        )
        execution = json.loads((root / "authorization_consumption_record.json").read_bytes())
        validated = validate_authorization_artifact_v2(
            artifact,
            expected_repository_sha=checkpoint["origin"]["repository_sha"],
            expected_preregistration_digest=prereg.scope_digest(),
        )
        if (
            checkpoint["phase"] != "FIRST_MARK"
            or prereg.session_id != session
            or Path(prereg.evidence_root) != root.resolve()
            or tuple(prereg.instrument_allowlist) != (slot.instrument.venue_native_inst_id,)
            or validated.blockers != ["ALREADY_CONSUMED"]
            or not artifact.no_implicit_resume
            or not artifact.single_use
            or artifact.session_start_authorized
            or artifact.consumption_id != execution["consumption_id"]
            or artifact.authorization_id != execution["authorization_id"]
            or prereg.scope_digest() != execution["scope_digest"]
        ):
            raise ValueError("SHADOW_RESTART_ORIGINAL_SESSION_UNPROVEN")

        if occupied:
            return prepare_position(root, slot, session, checkpoint, execution)
        marks, cycles = _ranked_first_hit_prefix(root, slot, session, pending_mark=None)
        sequence = cycles[-1]["shadow_decision_timing"]["market_sequence"]
        hit = _inspect_ranked_first_hit_tick(
            root, slot, session, sequence, marks[sequence - 1], cycles[-1]
        )
        preparation = dict(
            schema="ranked_shadow_restart_preparation_v1",
            session_id=session,
            original_evidence_root=str(root.resolve()),
            assignment=slot.reference(),
            origin=checkpoint["origin"],
            consumption_id=artifact.consumption_id,
            first_hit=hit["receipt"],
            prefix_sha256=canonical_digest_v1(dict(marks=marks, cycles=cycles)),
            pending_market_sequence=marks[-1]["sequence"] if len(marks) > sequence else None,
            runtime_authorization_effect="NONE",
        )
        path = root / "ranked_shadow_restart_preparation_v1.json"
        if path.is_symlink():
            raise ValueError("SHADOW_RESTART_PREPARATION_PATH_INVALID")
        immutable_json_v1(path, preparation)
        return preparation


class RankedShadowOfflineReplayV1:
    """Pass the original ordered ticks from sequence one, using a separate replay output root.

    A receipt is (last sequence, chain digest). Only a committed first hit can be
    resumed. A pending observation or a later committed step fences older readers.
    """

    def __init__(self, root: Path, *, resume=None):
        self.root = root
        self.resume = resume
        self.sequence = 0
        self.digest = ""
        self.bridge = None
        self.stopped = False
        self.budget = None
        self.card_budget = None
        self.card_version = None
        if resume is None:
            root.mkdir(parents=True, exist_ok=False)
        else:
            sequence, digest = resume
            if type(sequence) is not int or sequence < 1:
                raise ValueError("SHADOW_REPLAY_RECEIPT_INVALID")
            with exclusive_v1(root / "writer.lock"):
                record = json.loads((root / f"{sequence}.json").read_bytes())
                if (
                    canonical_digest_v1(record) != digest
                    or not record.get("first_hit")
                    or (root / f"{sequence + 1}.json").exists()
                ):
                    raise ValueError("SHADOW_REPLAY_FIRST_HIT_UNAVAILABLE")

    @property
    def replaying(self):
        return self.resume is not None and self.sequence < self.resume[0]

    @property
    def receipt(self):
        return self.sequence, self.digest

    def observe(
        self, evaluate, *, bridge_state, ticks, ranked_entry, ranked_swap_observation, **kwargs
    ):
        sequence = self.sequence + 1
        if (
            self.stopped
            or kwargs["session_id"] != bridge_state.session_id
            or ranked_swap_observation is None
            or len(ticks) != 1
            or ticks[0].sequence != sequence
            or ticks[0].source != "caller_supplied_offline"
            or (ranked_entry.assignment.lane_id, ranked_swap_observation.native_id)
            not in {("LANE_1", "UP-USDT-SWAP"), ("LANE_4", "PIEVERSE-USDT-SWAP")}
            or bridge_state.fill_ledger
            or not bridge_state.venue_flat
            or bridge_state.killstate_active
            or (self.bridge is not None and self.bridge is not bridge_state)
            or (
                self.bridge is None
                and (bridge_state.cycle_ledger or bridge_state.card_observations)
            )
        ):
            raise ValueError("SHADOW_REPLAY_OBSERVATION_SEQUENCE_INVALID")
        self.bridge = bridge_state
        target = self.root / f"{sequence}.json"
        replay = self.replaying
        scope = dict(
            session=bridge_state.session_id,
            assignment=ranked_entry.assignment.reference(),
            policy=ranked_entry.policy.to_dict_v1(),
            config=json.loads(ranked_entry.config.read_bytes()),
            account=plain(bridge_state.portfolio.snapshot()),
        )
        source = canonical_digest_v1(
            dict(
                scope=scope,
                tick=asdict(ticks[0]),
                hashes=ranked_swap_observation.source_hashes,
                wall=kwargs["wall_now_unix"],
                previous=self.digest,
            )
        )
        stream = ranked_entry.card_stream_root or ranked_swap_observation.receipt_path.parent.parent
        directory = (stream / "instrument-cards" / ranked_entry.assignment.lane_id).resolve()
        with exclusive_v1(self.root / "writer.lock"):
            if replay:
                saved = json.loads(target.read_bytes())
                original = Path(saved["directory"])
                if original == directory:
                    raise ValueError("SHADOW_REPLAY_SEPARATE_OUTPUT_REQUIRED")
                if saved.get("source") != source:
                    raise ValueError("SHADOW_REPLAY_SOURCE_CHANGED")
                if saved["review"] is not None:
                    version = saved["review"]["card_version"]
                    historical = json.loads(
                        (original / "versions" / version / "market.json").read_bytes()
                    )
                    if (
                        historical["sha256"] != canonical_digest_v1(historical["body"])
                        or historical["body"]["version"] != version
                        or canonical_digest_v1(dict(historical["body"], version=None)) != version
                    ):
                        raise ValueError("SHADOW_REPLAY_ARCHIVED_CARD_CHANGED")
            else:
                if target.exists():
                    raise ValueError("SHADOW_REPLAY_OBSERVATION_ALREADY_CLAIMED")
                if self.budget is not None and self.budget != canonical_digest_v1(scope):
                    raise ValueError("SHADOW_REPLAY_BUDGET_OR_ASSIGNMENT_CHANGED")
                immutable_json_v1(target, {"pending": source})
            self.stopped = True  # Any partial evaluation requires a fresh reader.
            out = evaluate(
                bridge_state=bridge_state,
                ticks=ticks,
                ranked_entry=ranked_entry,
                ranked_swap_observation=ranked_swap_observation,
                **kwargs,
            )
            if not out.ok:
                raise ValueError("SHADOW_REPLAY_OBSERVATION_REJECTED")
            cycle = out.bridge_cycle or {}
            review = cycle.get("instrument_card_entry_review")
            carrier = bridge_state.card_confirmation
            first_hit = _first_hit_side(carrier) is not None
            # A duplicate keeps the previous card and budget; it grants no new release.
            if first_hit and review is not None:
                body = json.loads((directory / "latest.json").read_bytes())["body"]
                if body["version"] != review["card_version"]:
                    raise ValueError("SHADOW_REPLAY_CARD_CHANGED")
                self.card_budget = ranked_entry.replay_budget_terms(body)
                self.card_version = body["version"]
                scope["account"] = plain(bridge_state.portfolio.snapshot())
                self.budget = canonical_digest_v1(scope)
            elif not first_hit:
                self.card_budget = None
                self.budget = None
            record = dict(
                source=source,
                directory=saved["directory"] if replay else str(directory),
                first_hit=bool(first_hit and self.budget),
                budget=self.budget,
                review=review,
                deferred=out.labels.get("deferred_card"),
                observations=bridge_state.card_observations.to_dict()
                if bridge_state.card_observations
                else None,
                confirmation=carrier.to_dict() if carrier else None,
                filled=bool(bridge_state.fill_ledger),
            )
            digest = canonical_digest_v1(record)
            if replay:
                if record != saved or (sequence == self.resume[0] and digest != self.resume[1]):
                    raise ValueError("SHADOW_REPLAY_OBSERVATION_CHANGED")
            else:
                durable_bytes_v1(
                    target, json.dumps(record, sort_keys=True, allow_nan=False).encode()
                )
            self.sequence, self.digest = sequence, digest
            self.stopped = record["filled"]
            return out


class IndependentShadowSessionEnded(ValueError):
    """The host window closed after acquiring the market data and before booking."""


@dataclass
class RankedShadowFirstPurchaseV1:
    config: Path
    assignment: RankedRunSlotV1
    inventory: dict
    policy: BoundedSlotEntryBudgetV1
    reconciliation_root: Path
    transport: object
    clock: Callable[[], float]
    transport_error: EeaPublicMdTransportError | None = None
    card_window: RankedCardWindowV1 | None = None
    card_stream_root: Path | None = None

    offline_replay: RankedShadowOfflineReplayV1 | None = None
    session_ends_at: float | None = None

    def require_booking_window(self):
        if self.session_ends_at is not None and self.clock() >= self.session_ends_at:
            raise IndependentShadowSessionEnded("SHADOW_SLOT1_SESSION_ENDED")

    @staticmethod
    def replay_budget_terms(body):
        budget = body["budget"]
        return (
            budget["available_for_new_entry"],
            budget["available_amount"],
            budget["currency"],
            budget["original_snapshot"]["valuation"][
                ranked_quote_key_v1(
                    "usdc_per_usdt", budget["original_snapshot"]["portfolio_currency"]
                )
            ],
        )

    def publish_entry_card_v1(self, state, market, inputs, distance):
        from src.ops.instrument_card_stream_v1 import InstrumentCardStreamV1
        from src.ops.single_selected_future_runtime_binding_v1.models_v1 import BoundInstrumentV1

        ref = self.assignment.reference()
        bound = BoundInstrumentV1(
            instrument_id=market.canonical_id,
            venue_native_id=market.native_id,
            ranking_snapshot_id=ref["ranking_snapshot_id"],
            ranking_integrity_digest=ref["ranking_digest"],
            universe_snapshot_id=ref["universe_snapshot_id"],
            selection_id=ref["selection_id"],
            selection_integrity_digest=ref["selection_digest"],
            selection_state="EXPLICIT_RANKED_SHADOW_OBSERVATION",
        )
        stream = InstrumentCardStreamV1(
            root=self.card_stream_root or market.receipt_path.parent.parent,
            bound=bound,
            source_mode="SHADOW",
            session_id=state.session_id,
            lane_id=self.assignment.lane_id,
        )
        card = RankedShadowEntryCardV1(
            self, state, market, inputs, Decimal(str(distance)), {}, bound, stream.root
        )
        fields = card.market_fields_v1()
        if self.offline_replay is not None and self.offline_replay.card_budget is not None:
            publication = json.loads((stream.root / "latest.json").read_bytes())
            prior = publication["body"]
            if (
                publication["sha256"] != canonical_digest_v1(prior)
                or publication
                != json.loads(
                    (
                        stream.root / "versions" / self.offline_replay.card_version / "market.json"
                    ).read_bytes()
                )
                or prior["version"] != self.offline_replay.card_version
                or canonical_digest_v1(dict(prior, version=None)) != prior["version"]
                or self.clock() >= prior["valid_until_unix"]
            ):
                raise ValueError("SHADOW_REPLAY_PRIOR_CARD_INVALID")
            if self.replay_budget_terms(fields) != self.offline_replay.card_budget:
                raise ValueError("SHADOW_REPLAY_BUDGET_CHANGED")
        return replace(card, body=stream.publish_ranked_market_v1(fields))

    @property
    def manages_position(self):
        return (
            self.assignment.lane_id,
            self.assignment.instrument.venue_native_inst_id,
        ) == BOOK_FILL_SCOPE

    def manages_position_for_session(self, session_id):
        if self.assignment.prepared_slot4_session is not None:
            return self.assignment.prepared_slot4_session == session_id
        return self.manages_position or (
            self.assignment.global_assignment
            and self.assignment.lane_id == "LANE_1"
            and self.assignment.independent_shadow_session == session_id
            and bool(session_id)
        )

    def prepare_exit(self, *, state, market, action, replay):
        """Price only a reduction of this generation's actually booked position."""
        from trading.master_v2.canonical_trading_decision_evidence_v1 import (
            serialize_canonical_trading_decision_evidence_canonical,
        )
        from src.ops.ranked_shadow_entry_selection_v1 import (
            _selection_context,
            observe_ranked_shadow_positions_v1,
        )

        try:
            entry = state.ranked_confirmed_entry_budget
            config = json.loads(self.config.read_bytes())
            current, admission = _selection_context(config, state.session_id, self.assignment)
            now = self.clock()
            observed = observe_ranked_shadow_positions_v1(
                state, admission, session_id=state.session_id, now=now
            )
            (position,) = observed.positions
            native = _native_constraints(
                self.inventory, admission.instrument, global_assignment=admission.global_assignment
            )
            side = action["intended_side"]
            quantity = Decimal(action["intended_quantity"]) / native.contract_multiplier
            signed = position.signed_quantity
            last = state.fill_ledger[-1]
            previous = state.cycle_ledger[last["cycle_index"] - 1]
            prior_exit = previous.get("ranked_shadow_exit") or previous.get(
                "ranked_shadow_reversal"
            )
            opening_index = prior_exit["opening_cycle_index"] if prior_exit else last["cycle_index"]
            opening = state.cycle_ledger[opening_index - 1]
            if (
                not self.manages_position_for_session(state.session_id)
                or not entry
                or previous["fill"] != last
                or opening["ranked_shadow_first_purchase"]["entry"] != entry
                or not verify_ranked_first_purchase_v1(opening)
                or entry["n5_assignment"] != current.reference()
                or entry["selection_integrity_digest"] != admission.selection.integrity_digest
                or (entry["session_id"], entry["instrument_id"], entry["venue_native_id"])
                != (state.session_id, market.canonical_id, market.native_id)
                or replay.evidence.instrument_id != market.canonical_id
                or replay.evidence.decision_outcome != action["decision_outcome"]
                or action["decision_outcome"] not in {"exit", "reduce"}
                or action["quantity_source"] != "exit_or_reduce"
                or side != ("SELL" if signed > 0 else "BUY")
                or not native.minimum_quantity
                <= quantity
                <= min(abs(signed), native.maximum_quantity)
                or quantity % native.lot_size
            ):
                raise ValueError("SHADOW_EXIT_POSITION_BINDING_MISMATCH")
            _fresh(
                _one(market.source_observations["mark"].payload, market.native_id),
                market.mark_acquired_unix,
                now,
                classify_live_mark_price_freshness_v1,
            )
            book = _retained_book(market)
            core_body = serialize_canonical_trading_decision_evidence_canonical(replay.evidence)
            if sha256(core_body.encode()).hexdigest() != replay.evidence.semantic_digest:
                raise ValueError("SHADOW_EXIT_DECISION_DIGEST_MISMATCH")
            if prior_exit:
                _require_new_book(prior_exit["fill_book"], book)
            elif "liquidity_book" in entry:
                _require_new_book(entry["liquidity_book"], book)
            price = _executable_book_price(
                book,
                current.lane_id,
                market.native_id,
                native,
                side,
                quantity,
                now,
                assignment=current.reference(),
                position_session=current.prepared_slot4_session,
            )
            execution = {}
            if "slot4_execution" in entry:
                proof = _slot4_execution(
                    entry,
                    book,
                    native,
                    side,
                    quantity,
                    now,
                    state.portfolio.model.params.fee_rate_bps,
                )
                execution["slot4_execution"] = proof
                price = Decimal(proof["price"])
            return dict(
                status="PRICED",
                side=side,
                quantity_contracts=str(quantity),
                position_before_contracts=str(signed),
                fill_book=book,
                **(
                    {"liquidity_price": str(price)}
                    if "liquidity_book" in entry and "slot4_execution" not in entry
                    else {"price": str(price)}
                ),
                checked_at_unix=now,
                **execution,
                opening_cycle_index=opening_index,
                opening_fill_id=opening["fill_id"],
                core_decision_id=replay.evidence.decision_id,
                core_digest=replay.evidence.semantic_digest,
                core_decision=core_body,
            )
        except OSError as exc:
            raise WallclockEvidenceError("SHADOW_EXIT_SOURCE_IO_FAILED") from exc
        except (ValueError, KeyError, TypeError, ArithmeticError, IndexError) as exc:
            return dict(status="BLOCKED", reason=str(exc))

    def prepare(self, *, state, market, replay, cycle_id, host_decision_id, adverse_distance):
        if self.offline_replay is not None and self.offline_replay.replaying:
            raise ValueError("SHADOW_REPLAY_HISTORICAL_ENTRY_FORBIDDEN")
        self.transport_error = None
        parent = replay.evidence
        receipt = dict(
            status="BLOCKED",
            **(
                {"global_assignment": self.assignment.reference()}
                if self.assignment.global_assignment
                else {}
            ),
            session_id=state.session_id,
            lane_id=self.assignment.reference()["lane_id"],
            cycle_id=cycle_id,
            decision_id=parent.decision_id,
            host_decision_id=host_decision_id,
            parent_digest=parent.semantic_digest,
            reason_codes=[],
        )
        try:
            self._prepare(receipt, state, market, replay, adverse_distance)
        except NetworkBoundaryError:
            raise
        except OSError as exc:
            raise WallclockEvidenceError("SHADOW_FIRST_PURCHASE_SOURCE_IO_FAILED") from exc
        except EeaPublicMdTransportError as exc:
            self.transport_error = exc
            receipt["reason_codes"] = [str(exc)]
        except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
            receipt["reason_codes"] = [str(exc)]
        return receipt

    def _prepare(self, receipt, state, market, replay, adverse_distance):
        parent, inter = replay.evidence, replay.intermediate
        direction = parent.selected_side.lower()
        assessment = inter.bull_assessment if direction == "long" else inter.bear_assessment
        progress = inter.directional_confirmation_progress_after
        if (
            not replay.replay_pass
            or parent.decision_outcome != f"enter_{direction}"
            or parent.instrument_id != state.instrument_id
            or state.killstate_active
            or not state.venue_flat
            or state.ranked_confirmed_entry_budget is not None
            or assessment is None
            or assessment.status.value != "confirmed"
            or assessment.side.value != direction
            or assessment.instrument_id != parent.instrument_id
            or progress is None
        ):
            raise ValueError("SHADOW_FIRST_PURCHASE_CONFIRMED_FLAT_ENTRY_REQUIRED")
        confirmed = (
            progress.bull_confirmation_state
            if direction == "long"
            else progress.bear_confirmation_state
        )
        if (
            confirmed.session_id,
            confirmed.instrument.canonical_instrument_id,
            confirmed.instrument.venue_instrument_id,
        ) != (state.session_id, market.canonical_id, market.native_id):
            raise ValueError("SHADOW_FIRST_PURCHASE_CONFIRMATION_SCOPE_MISMATCH")
        if (
            confirmed.assessment_state.value != "confirmed"
            or confirmed.distinct_confirmation_observation_count < 2
        ):
            raise ValueError("SHADOW_FIRST_PURCHASE_DISTINCT_CONFIRMATION_REQUIRED")
        receipt["confirmation"] = dict(
            assessment_id=assessment.assessment_id, progress=confirmed.to_dict()
        )
        config = json.loads(self.config.read_bytes())
        selection, admission = resolve_ranked_shadow_entry_selection_v1(
            self.config,
            session_id=state.session_id,
            assignment=self.assignment,
            state=state,
            market=market,
            decision_id=parent.decision_id,
            clock=self.clock,
            reconciliation_root=self.reconciliation_root,
        )
        receipt["selection"] = selection
        if admission is None:
            receipt["reason_codes"] = selection["blockers"]
            return
        native = _native_constraints(
            self.inventory, admission.instrument, global_assignment=admission.global_assignment
        )
        valuation = observe_ranked_entry_fx_v1(
            self.assignment,
            market,
            dict(decision_id=parent.decision_id, decision_outcome=parent.decision_outcome),
            admission=admission,
            base_per_contract=native.contract_multiplier,
            transport=self.transport,
            clock=self.clock,
        )
        receipt["valuation"] = valuation
        if valuation["status"] != "OBSERVED":
            raise ValueError(valuation["reason"])
        fx, mark = map(
            Decimal,
            (
                valuation[ranked_quote_key_v1("usdc_per_usdt", market.quote_currency)],
                valuation[ranked_quote_key_v1("mark_usdt_per_base", market.quote_currency)],
            ),
        )
        slot = self.assignment.lane_id
        budget = ranked_shadow_slot_budget_v1(
            state, slot, self.policy, valuation, assignment=admission
        )
        available_usdc = Decimal(budget["available_amount"])
        use_book_fill = (slot, market.native_id) == BOOK_FILL_SCOPE
        raw_limit, entry_limit = _entry_limit_usdc(
            config, available_usdc, self.policy, use_book_fill
        )
        receipt["capacity"] = dict(
            slot_available_usdc=str(available_usdc),
            configured_entry_limit_usdc=raw_limit,
            entry_limit_usdc=str(entry_limit),
            minimum_contracts=valuation["minimum_contracts"],
            minimum_mark_notional_usdc=valuation["minimum_mark_notional_usdc"],
        )
        available = available_usdc / fx
        loss = min(available, self.policy.per_slot_test_loss_limit / fx)
        side = opening_order_side_v1(direction)

        prices = build_mv2_offline_boundary_dynamic_price_context_v1(
            mark_price=mark,
            selected_side=direction.upper(),
            adverse_exit_distance=adverse_distance,
        )
        if prices.protective_stop_price is None or mark != Decimal(
            str(inter.market_context.mark_price)
        ):
            raise ValueError("SHADOW_FIRST_PURCHASE_ORIGINAL_PRICE_REQUIRED")
        cap, costs = _cost_limit(
            state,
            market,
            native,
            mark,
            side,
            abs(mark - prices.protective_stop_price),
            entry_limit / fx,
            loss,
            lane=slot,
        )
        proof = getattr(self, "_shadow_proof", None)
        if proof is not None:
            measured = proof.review["shadow_measurement"]["prediction"]
            if (
                measured["side"] != side
                or measured["choice"] != "ENTER"
                or Decimal(measured["quantity"]) > cap
            ):
                raise ValueError("SHADOW_MEASURED_CAPACITY_CHANGED")
            cap = Decimal(measured["quantity"])
        context = default_offline_replay_capital_context_v0(
            instrument_id=state.instrument_id,
            reference_price=mark,
            protective_stop_price=prices.protective_stop_price,
            account_equity=available,
            scope_capital_limit=cap * native.contract_multiplier * mark,
            total_capital_limit=available,
            per_trade_risk_limit=loss,
            daily_loss_remaining_budget=loss,
            instrument=native,
            config_digest=budget["source_digest"],
        )
        sizing = bind_capital_risk_sizing_offline_replay_evidence_v0(
            parent, capital_context=context
        )
        size = sizing.sizing_decision
        if size is None or size.outcome.value != "PASS":
            raise ValueError("SHADOW_FIRST_PURCHASE_SIZING_DENIED")
        request, errors = build_capital_risk_sizing_input_from_decision_v0(
            decision=parent, capital_context=context
        )
        if errors or request is None:
            raise ValueError("SHADOW_FIRST_PURCHASE_SIZING_SOURCE_MISSING")
        sizing_binding = ReservationSizingBindingV1(request_digest_v1(request), request, size)
        intent_result = bind_canonical_order_intent_offline_replay_evidence_v0(
            sizing.evidence,
            sizing_decision=size,
            capital_context=context,
        )
        intent = intent_result.canonical_intent
        if intent is None:
            raise ValueError("SHADOW_FIRST_PURCHASE_INTENT_DENIED")
        funded = replace(
            replay,
            evidence=intent_result.evidence,
            intermediate=replace(
                inter, capital_risk_sizing_decision=size, canonical_order_intent=intent
            ),
        )
        bound = read_ranked_entry_bound_v1(
            self.config, self.assignment, admission, selection, self.clock()
        )
        epoch = valuation["valuation_epoch"]
        mode = "INTERNAL_SIMULATED_EXECUTION"
        status, reasons, plan = try_bind_current_productive_venue_plan_v1(
            replay=funded,
            bound_instrument=bound,
            session_id=state.session_id,
            run_id=receipt["cycle_id"],
            composed_epoch=epoch,
            execution_mode=mode,
        )
        if status.value != "PASS" or plan is None:
            receipt["reason_codes"] = list(reasons)
            return
        qty = size.final_quantity
        if proof is not None:
            proof.verify_size(market, side, qty)
            receipt["measured_shadow"] = proof.review["shadow_measurement"]
        nominal = size.post_sizing_risk.resulting_notional
        exact = costs(qty)
        if (
            plan.environment != mode
            or plan.reduce_only
            or plan.order_type != "market"
            or plan.instrument_id != market.native_id
            or plan.side.upper() != side
            or Decimal(plan.quantity) != qty
            or qty != intent.quantity
            or exact is None
            or qty < native.minimum_quantity
            or qty % native.lot_size
            or qty > cap
            or nominal != qty * native.contract_multiplier * mark
        ):
            raise ValueError("SHADOW_FIRST_PURCHASE_SIZED_PLAN_MISMATCH")
        entry = dict(
            status="CONFIRMED",
            session_id=state.session_id,
            cycle_id=receipt["cycle_id"],
            decision_id=parent.decision_id,
            host_decision_id=receipt["host_decision_id"],
            lane_id=slot,
            instrument_id=state.instrument_id,
            venue_native_id=market.native_id,
            direction=direction,
            entry_action="FIRST_PURCHASE",
            first_purchase_side=side,
            selection_id=bound.selection_id,
            selection_integrity_digest=bound.selection_integrity_digest,
            n5_assignment=self.assignment.reference(),
            cap24_evidence_sha256=selection["cap24_evidence_sha256"],
            entry_limit_usdc=str(entry_limit),
            sizing_request_digest=sizing_binding.request_digest,
            sizing_ref=size.quantity_provenance.sizing_ref,
            sizing_decision_ref=sizing.risk_sizing_ref,
            quantity_contracts=str(qty),
            base_per_contract=str(native.contract_multiplier),
            **{ranked_quote_key_v1("nominal_usdt", market.quote_currency): str(nominal)},
            nominal_usdc=str(nominal * fx),
            budget_owner=budget["owner"],
            budget_source_digest=budget["source_digest"],
            binding_scope="ANALYTICAL_SLOT_ENTRY",
            fx_sha256=valuation["original_fx_sha256"],
            mark_sha256=market.source_hashes["mark"],
            **exact,
        )
        # Re-read selection and sources after sizing. Bind only an executable, current amount.
        bound = read_ranked_entry_bound_v1(
            self.config, self.assignment, admission, selection, self.clock()
        )
        now = self.clock()
        admission.require_current_v1(now)
        _require_fresh_execution(market, valuation, now)
        if self.assignment.prepared_slot4_session == state.session_id and state.session_id:
            entry["slot4_position_session"] = state.session_id
        if self.manages_position_for_session(state.session_id):
            book = _retained_book(market)
            if use_book_fill:
                entry["fill_book"] = book
                _check_book_fill(entry, native, now)
            else:
                entry["liquidity_book"] = book
                _executable_book_price(
                    book,
                    slot,
                    market.native_id,
                    native,
                    side,
                    qty,
                    now,
                    assignment=self.assignment.reference(),
                    position_session=self.assignment.prepared_slot4_session,
                )
            if state.fill_ledger:
                previous = closed_ranked_cycle_v1(state, slot, assignment=admission)
                prior_index = previous["ranked_shadow_exit"]["opening_cycle_index"]
                prior_entry = state.cycle_ledger[prior_index - 1]["ranked_shadow_first_purchase"][
                    "entry"
                ]
                if prior_entry["n5_assignment"] != self.assignment.reference():
                    raise ValueError("SHADOW_REENTRY_GENERATION_CHANGED")
                _require_new_book(previous["ranked_shadow_exit"]["fill_book"], book)
                entry.update(entry_action="REENTRY", previous_exit_fill_id=previous["fill_id"])
            # Pin the method in the entry envelope. Never reinterpret
            # an already open position or change methods on legacy re-entry.
            if "slot4_position_session" in entry and (
                not state.fill_ledger or "slot4_execution" in prior_entry
            ):
                proof = _slot4_execution(
                    entry, book, native, side, qty, now, state.portfolio.model.params.fee_rate_bps
                )
                if (Decimal(proof["notional"]) + Decimal(proof["fee"])) * fx > entry_limit:
                    raise ValueError("SLOT4_BOOK_BUDGET_EXCEEDED")
                entry["slot4_execution"] = proof
        if json.loads(self.config.read_bytes()) != config:
            raise ValueError("SHADOW_FIRST_PURCHASE_CONFIG_CHANGED")
        if budget != ranked_shadow_slot_budget_v1(
            state, slot, self.policy, valuation, assignment=admission
        ):
            raise ValueError("SHADOW_FIRST_PURCHASE_BUDGET_CHANGED")
        envelope = bind_final_order_envelope_from_venue_plan_v1(
            plan,
            admission_ref=canonical_digest_v1(entry),
            provenance_ref=intent.semantic_digest,
            creation_epoch=epoch,
        )
        bound_entry = bind_shadow_slot_entry_budget_v1(
            state=state,
            bound=bound,
            budget=budget,
            entry=entry,
            sizing=sizing_binding,
            assignment=admission,
        )
        receipt.update(
            status="PLAN_BOUND",
            entry=bound_entry,
            budget=budget,
            environment=mode,
            envelope=envelope.to_runtime_json_v1(),
            sizing_result=size.outcome.value,
            sizing=sizing_binding.to_dict_v1(),
            quantity_base=str(Decimal(envelope.quantity) * native.contract_multiplier),
            base_currency=admission.instrument.base_currency,
            checked_at_unix=now,
        )


def _require_new_book(previous, current):
    before, after = (_one(json.loads(book["body"])) for book in (previous, current))
    old_ts, new_ts = _timestamp(before), _timestamp(after)
    old_seq, new_seq = before.get("seqId"), after.get("seqId")
    sequenced = type(old_seq) is int and type(new_seq) is int
    if (
        new_ts < old_ts
        or (sequenced and old_seq == new_seq)
        or (new_ts == old_ts and not (sequenced and new_seq > old_seq))
    ):
        raise ValueError("SHADOW_EXECUTION_NEW_BOOK_REQUIRED")


def closed_ranked_cycle_v1(state, slot, *, assignment=None):
    """Re-admit the flat budget only after its own booked, fully closing exit."""
    independent = (
        assignment is not None
        and bool(state.session_id)
        and (
            slot == "LANE_1"
            and assignment.independent_shadow_session == state.session_id
            or slot == "LANE_4"
            and assignment.prepared_slot4_session == state.session_id
        )
    )
    if state.fill_ledger and (independent or (slot, state.venue_instrument_id) == BOOK_FILL_SCOPE):
        last = state.fill_ledger[-1]
        index = last.get("cycle_index")
        if type(index) is not int or not 0 < index <= len(state.cycle_ledger):
            raise ValueError("SHADOW_REENTRY_EXIT_CYCLE_MISSING")
        cycle = state.cycle_ledger[index - 1]
        exit_receipt = cycle.get("ranked_shadow_exit") or {}
        if independent:
            index_open = exit_receipt.get("opening_cycle_index")
            if type(index_open) is not int or not 1 <= index_open < index:
                raise ValueError("SHADOW_REENTRY_EXIT_CYCLE_MISSING")
            opening = state.cycle_ledger[index_open - 1]
            entry = (opening.get("ranked_shadow_first_purchase") or {}).get("entry") or {}
            if not (
                (
                    _independent_entry(entry, state.session_id)
                    or _prepared_slot4_entry(entry, state.session_id)
                )
                and entry["n5_assignment"] == assignment.reference()
                and opening["fill_id"] == exit_receipt.get("opening_fill_id")
            ):
                raise ValueError("SHADOW_REENTRY_PARENT_MISMATCH")
        if (
            cycle["session_id"] == state.session_id
            and cycle["cycle_index"] == index
            and len(state.portfolio.applied_fill_ids) == len(state.fill_ledger)
            and cycle["instrument_id"] == state.instrument_id
            and last == cycle["fill"]
            and last["fill_id"] in state.portfolio.applied_fill_ids
            and exit_receipt.get("status") == "FILLED"
            and exit_receipt["fill_id"] == last["fill_id"]
            and Decimal(exit_receipt["position_after_contracts"]) == 0
            and state.venue_flat
        ):
            return cycle
    raise ValueError("SHADOW_FIRST_PURCHASE_FLAT_BUDGET_REQUIRED")


def verified_exit_price_v1(cycle, opening, snapshot, previous_exit):
    """Reconstruct the reducing fill from its original opening and pre-fill position."""
    receipt, action, fill = cycle["ranked_shadow_exit"], cycle["intended_action"], cycle["fill"]
    core = json.loads(receipt["core_decision"])
    if (
        sha256(receipt["core_decision"].encode()).hexdigest() != receipt["core_digest"]
        or core["decision_id"] != receipt["core_decision_id"]
        or core["replay_id"] != f"{cycle['session_id']}-{cycle['cycle_id']}"
        or core["instrument_id"] != cycle["instrument_id"]
        or core["trading_epoch"] != cycle["trading_epoch"]
        or core["decision_outcome"] != cycle["decision_outcome"]
        or core["reason_codes"] != sorted(cycle["reason_codes"])
        or not core["entry_exit_policy_ref"]
    ):
        raise ValueError("SHADOW_EXIT_DECISION_BINDING_MISMATCH")
    entry = opening["ranked_shadow_first_purchase"]["entry"]
    native = ReservationSizingBindingV1.from_dict_v1(
        opening["ranked_shadow_first_purchase"]["sizing"]
    ).applied_input.instrument
    base = Decimal(snapshot["state"]["positions"][cycle["instrument_id"]]["quantity"])
    contracts = Decimal(receipt["quantity_contracts"])
    side = "SELL" if base > 0 else "BUY"
    size = contracts * native.contract_multiplier
    remaining = base + (size if side == "BUY" else -size)
    if (
        cycle["decision_outcome"] not in {"exit", "reduce"}
        or action["intent_action"] != cycle["decision_outcome"].upper()
        or action["quantity_source"] != "exit_or_reduce"
        or fill["closing_opening_fill_id"] != receipt["opening_fill_id"]
        or receipt["opening_fill_id"] != opening["fill_id"]
        or receipt["opening_cycle_index"] != opening["cycle_index"]
        or cycle["session_id"] != opening["session_id"]
        or cycle["instrument_id"] != entry["instrument_id"]
        or not (
            (entry["lane_id"], entry["venue_native_id"]) == BOOK_FILL_SCOPE
            or _independent_entry(entry, cycle["session_id"])
            or _prepared_slot4_entry(entry, cycle["session_id"])
        )
        or receipt["status"] != "FILLED"
        or not (fill["fill_id"] == cycle["fill_id"] == receipt["fill_id"])
        or not (side == action["intended_side"] == fill["side"] == receipt["side"])
        or action.get("decision_outcome") != cycle["decision_outcome"]
        or not (0 < size <= abs(base))
        or not native.minimum_quantity <= contracts <= native.maximum_quantity
        or contracts % native.lot_size
        or contracts != Decimal(fill["quantity_contracts"])
        or fill["quote_currency"] != opening["fill"]["quote_currency"]
        or (
            (entry["lane_id"] == "LANE_1" or _prepared_slot4_entry(entry, cycle["session_id"]))
            and fill.get("settlement_currency") != opening["fill"].get("settlement_currency")
        )
        or fill["quantity_unit"] != opening["fill"]["quantity_unit"]
        or size != Decimal(fill["quantity"])
        or size != Decimal(action["intended_quantity"])
        or base != Decimal(receipt["position_before_contracts"]) * native.contract_multiplier
        or remaining != Decimal(receipt["position_after_contracts"]) * native.contract_multiplier
        or remaining
        != Decimal(
            cycle["portfolio_snapshot"]["state"]["positions"][cycle["instrument_id"]]["quantity"]
        )
    ):
        raise ValueError("SHADOW_EXIT_BOOKING_MISMATCH")
    if previous_exit:
        _require_new_book(previous_exit["fill_book"], receipt["fill_book"])
    elif "liquidity_book" in entry:
        _require_new_book(entry["liquidity_book"], receipt["fill_book"])
    price = _executable_book_price(
        receipt["fill_book"],
        entry["lane_id"],
        entry["venue_native_id"],
        native,
        side,
        contracts,
        receipt["checked_at_unix"],
        assignment=entry["n5_assignment"],
        position_session=entry.get("slot4_position_session"),
    )
    if "slot4_execution" in entry:
        price = _slot4_check_fill(
            cycle,
            receipt,
            entry,
            receipt["fill_book"],
            native,
            side,
            contracts,
            receipt["checked_at_unix"],
        )
    elif "slot4_execution" in receipt or "slot4_execution_digest" in fill:
        raise ValueError("SHADOW_EXIT_UNEXPECTED_BOOK_METHOD")
    model_price = "liquidity_book" in entry and "slot4_execution" not in entry
    if model_price:
        if "price" in receipt or Decimal(receipt["liquidity_price"]) != price:
            raise ValueError("SHADOW_EXIT_LIQUIDITY_PRICE_MISMATCH")
        mark = Decimal(fill["mark_price"])
        slip = Decimal(snapshot["params"]["slippage_bps"]) / 10000
        price = mark * (1 + slip if side == "BUY" else 1 - slip)
        if mark != Decimal(fill["reference_price"]) or abs(price - mark) * size != Decimal(
            fill["slippage_cost"]
        ):
            raise ValueError("SHADOW_EXIT_MODEL_PRICE_MISMATCH")
    elif price != Decimal(receipt["price"]):
        raise ValueError("SHADOW_EXIT_BOOK_PRICE_OR_FEE_MISMATCH")
    if (
        not (price == Decimal(fill["fill_price"]) == Decimal(fill["simulated_fill_price"]))
        or Decimal(fill["fee_amount"]) != Decimal(fill["fee"])
        or Decimal(fill["slippage_amount"]) != Decimal(fill["slippage_cost"])
        or ("slot4_execution" not in entry and size * price != Decimal(fill["notional"]))
        or (
            "slot4_execution" not in entry
            and Decimal(fill["notional"]) * Decimal(snapshot["params"]["fee_rate_bps"]) / 10000
            != Decimal(fill["fee"])
        )
    ):
        raise ValueError("SHADOW_EXIT_BOOK_PRICE_OR_FEE_MISMATCH")
    return None if model_price else price


def _require_fresh_execution(market, valuation, now, *, retained_book=None):
    base = market.receipt_path.parent
    raw = (base / "entry-fx.json").read_bytes()
    ref = json.loads((base / "entry-fx-receipt.json").read_bytes())
    received = ref["received_at_unix"]
    if (
        ref["body_sha256"] != sha256(raw).hexdigest()
        or ref["body_sha256"] != valuation["original_fx_sha256"]
        or any(
            ref[k] != valuation[k]
            for k in (
                "decision_id",
                "lane_id",
                "instrument_id",
                "venue_native_id",
                "mark_sha256",
                "n5_selection_digest",
                "entry_selection_digest",
            )
        )
    ):
        raise ValueError("SHADOW_FIRST_PURCHASE_FX_CHANGED")
    _fresh(
        _one(json.loads(raw), market.fx_source_pair),
        received,
        now,
        classify_live_mark_price_freshness_v1,
    )
    for name, acquired, classify in (
        ("mark", market.mark_acquired_unix, classify_live_mark_price_freshness_v1),
        (
            "book",
            retained_book["received_at_unix"]
            if retained_book is not None
            else market.book_acquired_unix,
            classify_live_best_bid_ask_freshness_v1,
        ),
    ):
        _fresh(_one(market.source_observations[name].payload), acquired, now, classify)
    market.require_cost_context(now)


def verify_ranked_first_purchase_v1(cycle):
    """Verify the retained native sizing, bound USDC amount, envelope and booked base units."""
    from src.governance.capital_risk_sizing_v1 import evaluate_capital_risk_sizing_v1
    from src.ops.instrument_card_stream_v1 import validate_ranked_sized_amount_v1
    from src.ops.full_core_live_path_composition_root_v1.final_order_envelope_v1 import (
        FinalOrderEnvelopeV1,
        assert_envelope_unmodified_v1,
    )
    from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.i17_shadow_instrument_v1 import (
        RANKED_SWAP_SCOPES,
    )
    from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.provenance_v2 import (
        portfolio_state_hash,
    )

    try:
        p = cycle["ranked_shadow_first_purchase"]
        action, fill = cycle["intended_action"], cycle["fill"]
        if "global_assignment" in p:
            from src.ops.okx_native_instrument_and_mark_price_runtime_binding_fail_closed_v1.instrument_scope_v1 import (
                I17ShadowInstrumentV1,
            )

            ref = p["global_assignment"]
            venue, family, base, quote, settlement, native_key = ref[
                "canonical_instrument_id"
            ].split(":")
            if (
                venue != "okx_eea"
                or cycle["instrument_id"] != ref["canonical_instrument_id"]
                or native_key != ref["venue_native_id"].lower()
                or ref["lane_id"] not in ("LANE_1", "LANE_4")
                or type(ref["selected_rank"]) is not int
                or ref["selected_rank"] < 1
            ):
                return False
            scope = I17ShadowInstrumentV1(
                cycle["instrument_id"],
                ref["venue_native_id"],
                base,
                ref["lane_id"],
                {"linear_perpetual": "SWAP", "linear_dated_future": "FUTURES"}[family],
                settlement,
                family,
            )
            if p["status"] != "BLOCKED" and (
                ref != p["entry"]["n5_assignment"] or fill["settlement_currency"] != settlement
            ):
                return False
        else:
            scope = next(s for s in RANKED_SWAP_SCOPES if s.canonical_id == cycle["instrument_id"])
        if (p["cycle_id"], p["host_decision_id"], p["session_id"], p["lane_id"]) != (
            cycle["cycle_id"],
            cycle["decision_id"],
            cycle["session_id"],
            scope.lane_id,
        ):
            return False
        if p["status"] == "BLOCKED":
            return (
                bool(p["reason_codes"])
                and fill is None
                and cycle["fill_id"] is None
                and action["intended_side"] == "HOLD"
                and Decimal(action["intended_quantity"]) == 0
                and p.get("entry") is None
            )
        entry, budget, value, sel = p["entry"], p["budget"], p["valuation"], p["selection"]
        sizing = ReservationSizingBindingV1.from_dict_v1(p["sizing"])
        validate_ranked_sized_amount_v1(budget, entry, sizing)
        if evaluate_capital_risk_sizing_v1(sizing.applied_input) != sizing.decision:
            return False
        envelope = FinalOrderEnvelopeV1(**p["envelope"])
        assert_envelope_unmodified_v1(envelope, expected_digest=fill["opening_envelope_digest"])
        expected_base = Decimal(entry["quantity_contracts"]) * Decimal(entry["base_per_contract"])
        solo_slot1 = "independent_shadow_session" in entry["n5_assignment"]
        prepared_slot4 = "slot4_position_session" in entry
        if solo_slot1 or prepared_slot4:
            if p.get("global_assignment") != entry["n5_assignment"]:
                return False
            if solo_slot1 and not _independent_entry(entry, cycle["session_id"]):
                return False
            if prepared_slot4 and not _prepared_slot4_entry(entry, cycle["session_id"]):
                return False
        book_fill = (entry["lane_id"], entry["venue_native_id"]) == BOOK_FILL_SCOPE
        liquidity_check = solo_slot1 or (prepared_slot4 and not book_fill)
        if liquidity_check != ("liquidity_book" in entry):
            return False
        if liquidity_check:
            price = _executable_book_price(
                entry["liquidity_book"],
                scope.lane_id,
                scope.native_id,
                sizing.applied_input.instrument,
                entry["first_purchase_side"],
                Decimal(entry["quantity_contracts"]),
                p["checked_at_unix"],
                assignment=entry["n5_assignment"],
                position_session=entry.get("slot4_position_session"),
            )
            price_key = ranked_quote_key_v1("opening_book_usdt_per_base", quote)
            if "fill_book" in entry or price != Decimal(entry[price_key]):
                return False
        if "slot4_execution" in entry:
            if not prepared_slot4:
                return False
            _slot4_check_fill(
                cycle,
                entry,
                entry,
                entry.get("fill_book") or entry["liquidity_book"],
                sizing.applied_input.instrument,
                entry["first_purchase_side"],
                Decimal(entry["quantity_contracts"]),
                p["checked_at_unix"],
            )
            fx = Decimal(value[ranked_quote_key_v1("usdc_per_usdt", quote)])
            if (
                Decimal(fill["notional"]) + Decimal(entry["slot4_execution"]["fee"])
            ) * fx > Decimal(entry["entry_limit_usdc"]):
                return False
        elif "slot4_execution_digest" in fill:
            return False
        if "fill_book" in entry:
            price = _check_book_fill(entry, sizing.applied_input.instrument, p["checked_at_unix"])
            notional = expected_base * price
            params = budget["original_snapshot"]["original_portfolio"]["params"]
            fee = notional * (Decimal(params["fee_rate_bps"]) / 10000)
            limit = Decimal(entry["entry_limit_usdc"])
            mark = sizing.applied_input.reference_price
            adverse = price - mark if entry["first_purchase_side"] == "BUY" else mark - price
            if not (
                Decimal(fill["mark_price"]) == Decimal(fill["reference_price"]) == mark
                and Decimal(fill["fill_price"]) == Decimal(fill["simulated_fill_price"]) == price
                and Decimal(fill["notional"]) == notional
                and Decimal(fill["fee"])
                == Decimal(fill["fee_amount"])
                == (
                    fee.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_EVEN)
                    if "slot4_execution" in entry
                    else fee
                )
                and Decimal(fill["slippage_amount"])
                == Decimal(fill["slippage_cost"])
                == max(Decimal(0), adverse) * expected_base
                and (notional + fee) * Decimal(value["usdc_per_usdt"]) <= limit <= 10
            ):
                return False
        progress = p["confirmation"]["progress"]
        return (
            p["status"] == "FILLED"
            and not p["reason_codes"]
            and p["sizing_result"] == "PASS"
            and cycle["risk_sizing_result"] == "PASS"
            and p["environment"] == "INTERNAL_SIMULATED_EXECUTION"
            and (
                entry["decision_id"],
                entry["host_decision_id"],
                entry["cycle_id"],
                entry["session_id"],
            )
            == (p["decision_id"], cycle["decision_id"], cycle["cycle_id"], cycle["session_id"])
            and entry["n5_assignment"] == sel["n5_assignment"]
            and entry["selection_integrity_digest"] == sel["entry_admission"]["selection_digest"]
            and entry["cap24_evidence_sha256"] == sel["cap24_evidence_sha256"]
            and not sel["blockers"]
            and (scope.lane_id, scope.canonical_id, scope.native_id)
            == (entry["lane_id"], entry["instrument_id"], entry["venue_native_id"])
            and budget["original_snapshot"]["valuation"] == value == cycle["shadow_entry_valuation"]
            and cycle["shadow_entry_selection"] == sel
            and budget["reserved_amount"] is None
            and portfolio_state_hash(budget["original_snapshot"]["original_portfolio"])
            == cycle["portfolio_state_before_hash"]
            and budget["lane_id"] == entry["lane_id"]
            and entry["budget_source_digest"] == budget["source_digest"]
            and Decimal(0) < Decimal(entry["nominal_usdc"]) <= Decimal(budget["available_amount"])
            and cycle["decision_outcome"] == "enter_" + entry["direction"]
            and progress["distinct_confirmation_observation_count"] >= 2
            and progress["assessment_state"] == "confirmed"
            and p["fill_id"] == fill["fill_id"] == cycle["fill_id"]
            and action["intent_action"]
            == (cycle["decision_outcome"].upper() if liquidity_check else entry["entry_action"])
            and (
                entry["entry_action"] == "FIRST_PURCHASE"
                and not entry.get("previous_exit_fill_id")
                or entry["entry_action"] == "REENTRY"
                and (liquidity_check or book_fill)
                and entry.get("previous_exit_fill_id")
                in budget["original_snapshot"]["original_portfolio"]["applied_fill_ids"]
            )
            and envelope.admission_ref == canonical_digest_v1(entry)
            and not envelope.reduce_only
            and envelope.instrument_id == scope.native_id
            and fill["instrument_id"] == scope.canonical_id
            and envelope.side.upper()
            == opening_order_side_v1(entry["direction"])
            == fill["side"]
            == entry["first_purchase_side"]
            == action["intended_side"]
            and envelope.quantity_unit == "CONTRACTS"
            and fill["quote_currency"] == scope.canonical_id.split(":")[3]
            and fill["quantity_unit"] == p["base_currency"] == scope.base
            and Decimal(envelope.quantity)
            == Decimal(entry["quantity_contracts"])
            == Decimal(fill["quantity_contracts"])
            and expected_base
            == Decimal(p["quantity_base"])
            == Decimal(fill["quantity"])
            == Decimal(action["intended_quantity"])
            and sizing.applied_input.reference_price == Decimal(fill["mark_price"])
        )
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        ArithmeticError,
        RuntimeError,
        StopIteration,
    ):
        return False
