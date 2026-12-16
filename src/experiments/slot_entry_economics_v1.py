"""Decision-time comparison for flat Paper/Shadow cards. Never an entry permit.

The sampling plan is explicit: earlier, non-overlapping H-minute windows of
the same contract, ending at the last finalized mark. These are descriptive
estimates, not independent strategy trials or a calibrated survival policy.
"""

import json
from datetime import datetime, timezone
from decimal import Decimal as D
from hashlib import sha256
from math import isfinite

from src.ops.bounded_peaktrade_system_composition_v1 import slot2_paper_scope_watch_v1 as watch
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    PAPER_ALLOCATION_USDC,
    PAPER_FEE_RATE,
)
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from src.ops.instrument_card_budget_assessment_v1 import assess_instrument_budget_v1
from src.ops.instrument_card_stream_v1 import plain
from src.ops.master_v2_card_precheck_v1 import EntryCardV1, review_entry_cards_v1
from src.ops.portfolio_capital_reservation_budget_v1.test_phase_limits_v1 import (
    parse_slot_entry_budget_v1,
)
from trading.master_v2.survival_assessment_v1 import SurvivalCostInputsV1, SurvivalMetricInputsV1
from trading.master_v2.survival_numeric_admission_v1 import (
    compute_expected_roundtrip_cost,
    compute_net_expected_edge,
)


def _check(condition, reason):
    if not condition:
        raise ValueError("ENTRY_COMPARISON_" + reason)


def _windows(prices, *, minutes, sign, distance_fraction):
    """Use only the last complete windows. No return appears twice.

    Express loss in units of *starting* notional. A flat step breaks a
    strictly adverse run. A partial recovery need not recover the peak.
    """
    count = (len(prices) - 1) // minutes
    _check(count > 0, "NO_COMPLETE_WINDOW")
    start = len(prices) - 1 - count * minutes
    rows = []
    for i in range(start, len(prices) - 1, minutes):
        path = prices[i : i + minutes + 1]
        peak = run = worst_step = worst_run = drawdown = D(0)
        for previous, current in zip(path, path[1:]):
            move = sign * (current - previous)
            value = sign * (current - path[0])
            worst_step = max(worst_step, -move)
            run = run - move if move < 0 else D(0)
            worst_run = max(worst_run, run)
            peak = max(peak, value)
            drawdown = max(drawdown, peak - value)
        rows.append(
            dict(
                start=i,
                end=i + minutes,
                gross=value / path[0],
                step=worst_step / path[0],
                run=worst_run / path[0],
                drawdown=drawdown / path[0],
            )
        )
    ratios = {
        k: D(sum(r[k] < distance_fraction for r in rows)) / count
        for k in ("step", "run", "drawdown")
    }
    return rows, ratios


def _marks(bound, payload, received, c1, now, venue):
    result = watch.mk.extract_full_core_g17_pt1m_mark_ingest_fields_v1(
        payload,
        venue=venue,
        canonical_instrument_id=bound.instrument_id,
        venue_instrument_id=bound.venue_native_id,
        receive_or_capture_timestamp=received,
    )
    acquired = datetime.fromisoformat(received.replace("Z", "+00:00"))
    samples = result.samples
    _check(
        not result.failure_codes
        and samples
        and acquired.tzinfo is not None
        and samples[-1].event_time_unix_seconds == c1
        and c1 + 60 <= acquired.timestamp() <= now
        and all(s.is_final and isfinite(s.mark_price) and s.mark_price > 0 for s in samples)
        and all(
            y.event_time_unix_seconds - x.event_time_unix_seconds == 60
            for x, y in zip(samples, samples[1:])
        ),
        "MARK_HISTORY_UNPROVEN",
    )
    return samples


def _standard(card, now, side, qty):
    m = card.market
    snapshot = card.budget["original_snapshot"]
    owner = card.budget["owner"]
    if owner == "bounded_peaktrade_system_composition_v1.current_paper_slot_capital_v1":
        mode = "PAPER"
        from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import (
            current_paper_slot_capital_v1,
        )
        from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
            ProductiveFuturesAccountingSessionV1,
        )

        account = ProductiveFuturesAccountingSessionV1.from_durable_dict(snapshot["accounting"])
        _check(
            account.position is None and account.contract == m.native_contract,
            "ACCOUNT_OR_POSITION",
        )
        _, portfolio, cap = current_paper_slot_capital_v1(
            account, parse_slot_entry_budget_v1(snapshot["entry_budget"]), m
        )
        quote = m.slot.quote_currency.lower()
        _check(
            D(snapshot[quote + "_per_usdc"]) == m.quote_per_usdc
            and D(snapshot["cap_" + quote]) == cap
            and snapshot["marked_portfolio"] == plain(portfolio.to_dict())
            and min(cap, portfolio.equity) / m.quote_per_usdc
            == D(card.budget["available_for_new_entry"]),
            "PAPER_CAPITAL",
        )
        fee = PAPER_FEE_RATE
        slip = D(0)
    else:
        _check(owner == "I17_ORIGINAL_ANALYTICAL_PORTFOLIO_AND_SLOT_TEST_POLICY", "BUDGET_OWNER")
        mode = "SHADOW"
        port = snapshot["original_portfolio"]
        _check(
            not any(D(p["quantity"]) for p in port["state"]["positions"].values())
            and not snapshot.get("confirmed_entry_budget"),
            "OCCUPIED",
        )
        limit = parse_slot_entry_budget_v1(snapshot["policy"]).per_slot_reserved_notional_limit
        equity = D(port["state"]["equity"])
        _check(
            D(snapshot["usd_per_usdc"]) == m.usd_per_usdc
            and D(snapshot["marked_portfolio"]["state"]["equity"]) == equity
            and min(PAPER_ALLOCATION_USDC, limit, equity / m.usd_per_usdc)
            == D(card.budget["available_for_new_entry"]),
            "SHADOW_CAPITAL",
        )
        fee = D(port["params"]["fee_rate_bps"]) / 10000
        slip = D(port["params"]["slippage_bps"]) / 10000
    measured = assess_instrument_budget_v1(
        market=m,
        available_usdc=card.budget["available_for_new_entry"],
        side=side,
        quantity_contracts=qty,
    )
    _check(measured["measurement_admitted"], "QUANTITY_OR_LIQUIDITY")
    samples = _marks(
        card.bound, m.g17_payload, m.g17_acquired_at, m.g17_c1_open_unix, now, "okx_eea"
    )
    distance = watch._distance(
        m.slot, samples, m.g17_c1_open_unix, float(m.mark), m.source_hashes["mark"]
    )
    return dict(
        mode=mode,
        mark=m.mark,
        quote=m.slot.quote_currency,
        unit=m.native_contract.contract_size,
        fx=m.quote_per_usdc,
        fee=fee,
        slip=slip,
        maintenance=m.native_contract.maintenance_margin_rate,
        distance=D(str(distance)),
        deadline=m.trade_deadline,
        expiry=m.slot.delivery_future,
        sources=m.source_hashes,
        samples=samples,
        candles_received=m.g17_acquired_at,
        contract=m.native_contract.to_dict(),
        liquidity=measured["liquidity"],
        policy=plain(m.policy),
    )


def _ranked_shadow(card, now, side, qty, review):
    # The ranked card uses a different FX direction and a cached candle receipt.
    from src.ops.ranked_shadow_first_purchase_v1 import _native_constraints
    from src.ops.ranked_swap_shadow_observation_v1 import ranked_quote_key_v1

    m, entry = card.market, card.entry
    assignment = entry.assignment
    book_row = m.source_observations["book"].payload["data"][0]
    original_book = type(m.book).from_okx_v1(
        book_row, tick=D(assignment.instrument.tick_size), lot=D(assignment.instrument.lot_size)
    )
    _check(
        m.book == original_book and m.book_event_unix == int(book_row["ts"]) / 1000, "SHADOW_BOOK"
    )
    native = _native_constraints(
        entry.inventory, assignment.instrument, global_assignment=assignment.global_assignment
    )
    _check(
        card.state.venue_flat
        and native.minimum_quantity <= qty <= native.maximum_quantity
        and not qty % native.lot_size
        and qty <= D(review["sides"][side]["capacity_contracts"]),
        "SHADOW_QUANTITY",
    )
    window = entry.card_window
    src = card.inputs["windows"]["mark-candles"]
    _check(
        window.directory.name == card.inputs["window_directory"]
        and window.sources == card.inputs["windows"]
        and window.key[0] == card.state.session_id
        and window.key[3] == m.native_id
        and window.key[4] == card.inputs["c1_open_unix"],
        "SHADOW_WINDOW",
    )
    raw = (window.directory / "mark-candles.json").read_bytes()
    _check(
        sha256(raw).hexdigest() == src["sha256"] and src["received_at_unix"] <= now, "SHADOW_SOURCE"
    )
    received = datetime.fromtimestamp(src["received_at_unix"], timezone.utc).isoformat()
    samples = _marks(card.bound, json.loads(raw), received, card.inputs["c1_open_unix"], now, "OKX")
    params = card.state.portfolio.model.params
    fx = D(1) / D(card.inputs[ranked_quote_key_v1("usdc_per_usdt", m.quote_currency)])
    deadline = m.expiry_unix
    if deadline is None:
        deadline = int(m.source_observations["funding"].payload["data"][0]["fundingTime"]) / 1000
    # The ranked inventory proves contract units but does not bind maintenance tiers.
    return dict(
        mode="RANKED_SHADOW",
        mark=D(str(m.mark)),
        quote=m.quote_currency,
        unit=native.contract_multiplier,
        fx=fx,
        fee=params.fee_rate_bps / 10000,
        slip=params.slippage_bps / 10000,
        maintenance=None,
        distance=card.distance,
        deadline=deadline,
        expiry=m.expiry_unix is not None,
        sources=dict(m.source_hashes, **{"mark-candles": src["sha256"]}),
        samples=samples,
        candles_received=received,
        contract=native.instrument_metadata_version,
        liquidity=review["sides"][side],
        policy=card.body["version"],
    )


def compare_entry_card_v1(card, *, now, side, quantity_contracts, horizon_minutes):
    """Measure one explicit hypothetical quantity. No sizing, writes or authority.

    The caller supplies decision time, not the timestamp of a later fill.
    Reject unusable inputs. Even a complete comparison is never an admission.
    """
    qty = quantity_contracts
    _check(
        type(now) in (float, int)
        and isfinite(now)
        and side in ("BUY", "SELL")
        and type(qty) is D
        and qty.is_finite()
        and qty > 0
        and type(horizon_minutes) is int
        and horizon_minutes > 0,
        "INVALID_REQUEST",
    )
    review, terms = _entry_terms(card, now, side, qty)
    return _measure_entry(card, now, side, qty, horizon_minutes, review, terms)


def _entry_terms(card, now, side, qty):
    standard = isinstance(card, EntryCardV1)
    if not standard:
        from src.ops.ranked_shadow_first_purchase_v1 import RankedShadowEntryCardV1

        _check(isinstance(card, RankedShadowEntryCardV1), "UNSUPPORTED_CARD")
    lane = card.market.slot.lane_id if standard else card.entry.assignment.lane_id
    _check(lane in ("LANE_1", "LANE_2", "LANE_4", "LANE_5"), "UNSUPPORTED_LANE")
    review = review_entry_cards_v1({lane: card}, now=now)[lane]
    _check(review["sides"].get(side, {}).get("eligible") is True, "CARD_UNPROVEN")
    x = (
        _standard(card, now, side, qty)
        if standard
        else _ranked_shadow(card, now, side, qty, review)
    )
    return review, x


def _measure_entry(card, now, side, qty, horizon_minutes, review, terms):
    x = terms.copy()
    samples = x.pop("samples")
    m = card.market
    _check(m.market_event_unix <= now and m.book_event_unix <= now, "FUTURE_EVENT")
    _check(horizon_minutes < len(samples), "NO_COMPLETE_WINDOW")
    _check(
        isfinite(x["deadline"]) and now + horizon_minutes * 60 < x["deadline"],
        "HORIZON_CROSSES_FUNDING_OR_EXPIRY",
    )
    mark, fee, slip, distance = (x[k] for k in ("mark", "fee", "slip", "distance"))
    _check(
        all(v.is_finite() and v > 0 for v in (mark, distance, x["unit"], x["fx"]))
        and fee.is_finite()
        and fee >= 0
        and slip.is_finite()
        and 0 <= slip < 1,
        "INVALID_TERMS",
    )
    prices = [D(str(s.mark_price)) for s in samples]
    sign = 1 if side == "BUY" else -1
    rows, ratios, gross = _statistics(prices, horizon_minutes, sign, distance / mark)
    opening = m.book.execution_v1(side, qty)
    closing = m.book.execution_v1("SELL" if side == "BUY" else "BUY", qty)
    _check(opening and closing, "BOOK_DEPTH")
    base = qty * x["unit"]
    notional = base * mark
    # Use exact level totals. Exit liquidity is a current-book proxy only.
    entry = opening[1] * x["unit"]
    exit_value = closing[1] * x["unit"]
    costs = dict(
        entry_fee=entry * fee,
        expected_entry_slippage=max(notional * slip, sign * (entry - notional)),
        exit_fee=exit_value * fee,
        expected_exit_slippage=max(notional * slip, sign * (notional - exit_value)),
        expected_funding_cost=D(0),
    )
    total = sum(costs.values())
    cost_input = SurvivalCostInputsV1(
        **{k: float(v / notional) for k, v in costs.items()},
        expected_gross_edge=float(gross),
        funding_cost_required=not x["expiry"],
    )
    roundtrip = compute_expected_roundtrip_cost(cost_input)
    net = compute_net_expected_edge(
        expected_gross_edge=float(gross), expected_roundtrip_cost=roundtrip
    )
    _check(net is not None and isfinite(net), "INVALID_EDGE")
    capital = D(review["available_usdc"]) * x["fx"]
    stressed = mark - sign * distance
    _check(stressed > 0 and capital > 0, "STRESS_PRICE_OR_CAPITAL")
    margin = x["maintenance"]
    buffer = None
    reasons = ["UNVALIDATED_HISTORICAL_ESTIMATE"]
    if margin is None:
        reasons.append("MAINTENANCE_TIER_UNPROVEN")
    else:
        _check(margin.is_finite() and 0 < margin < 1, "INVALID_MAINTENANCE")
        buffer = (capital - total - base * distance - base * stressed * margin) / notional
    if buffer is not None and buffer <= 0:
        reasons.append("NO_STRESSED_MARGIN_SURPLUS")
    if max(entry, notional) + total > capital:
        reasons.append("COSTS_EXCEED_AVAILABLE_CAPITAL")
    if gross * notional <= total:
        reasons.append("NO_POSITIVE_NET_ESTIMATE")
    # A margin proxy and historical windows cannot close the admission evidence.
    _check(buffer is None or isfinite(float(buffer)), "INVALID_MARGIN_BUFFER")
    metrics = SurvivalMetricInputsV1(
        data_completeness_complete=False,
        volatility_survival_ratio=float(ratios["step"]),
        sequence_survival_ratio=float(ratios["run"]),
        drawdown_survival_ratio=float(ratios["drawdown"]),
        liquidation_buffer_ratio=None if buffer is None else float(buffer),
    )
    report = plain(
        dict(
            schema="flat_card_entry_comparison.v1",
            authority="NONE",
            productive_entry_admitted=False,
            status="COMPARISON_ONLY",
            reasons=reasons,
            review=review,
            inputs=x,
            quantity_contracts=qty,
            side=side,
            horizon_minutes=horizon_minutes,
            event=m.market_event_unix,
            book_event=m.book_event_unix,
            first_bar=samples[0].event_time_unix_seconds,
            last_bar=samples[-1].event_time_unix_seconds,
            windows=rows,
            window_count=len(rows),
            distance_fraction=distance / mark,
            first_used_bar=samples[rows[0]["start"]].event_time_unix_seconds,
            margin_proxy_available=buffer is not None,
            decision_unix=now,
            windows_above_cost=sum(r["gross"] * notional > total for r in rows),
            notional_quote=notional,
            capital_quote=capital,
            stress_mark=stressed,
            entry_turnover_quote=entry,
            exit_proxy_quote=exit_value,
            costs_quote=costs,
            total_cost_quote=total,
            gross_quote=gross * notional,
            net_quote=gross * notional - total,
            cost_inputs=cost_input,
            metric_inputs=metrics,
            roundtrip_fraction=roundtrip,
            net_fraction=net,
        )
    )
    return dict(body=report, sha256=canonical_digest_v1(report))


def _statistics(prices, minutes, sign, distance_fraction):
    rows, ratios = _windows(prices, minutes=minutes, sign=sign, distance_fraction=distance_fraction)
    return rows, ratios, sum(r["gross"] for r in rows) / len(rows)


def compare_entry_range_v1(card, review, *, side, mode):
    """Flat candidate only. No assumed size or holding period for a future fill."""
    if isinstance(card, EntryCardV1):
        m = card.market
        qty = getattr(m, "minimum_order_quantity", m.native_contract.min_qty)
    else:
        from src.ops.ranked_shadow_first_purchase_v1 import _native_constraints

        entry = card.entry
        assignment = entry.assignment
        qty = _native_constraints(
            entry.inventory, assignment.instrument, global_assignment=assignment.global_assignment
        ).minimum_quantity
    now = review["observed_unix"]
    _check(type(now) in (float, int) and isfinite(now) and side in ("BUY", "SELL"), "REQUEST")
    _check(type(qty) is D and qty.is_finite() and qty > 0, "QUANTITY")
    checked, terms = _entry_terms(card, now, side, qty)
    _check(terms["mode"] == mode, "MODE")
    _check(all(review.get(k) == v for k, v in checked.items()), "REVIEW_MISMATCH")
    # The smallest observable interval supplies shared book costs and stress,
    # never the chosen duration. The same book is used at every horizon.
    unit = _measure_entry(card, now, side, qty, 1, checked, terms)["body"]
    prices = [D(str(s.mark_price)) for s in terms["samples"]]
    sign = 1 if side == "BUY" else -1
    notional = D(unit["notional_quote"])
    cost = D(unit["total_cost_quote"])
    distance = terms["distance"] / terms["mark"]
    windows = []
    for minutes in range(1, len(prices)):
        if now + minutes * 60 >= terms["deadline"]:
            break
        rows, ratios, gross = _statistics(prices, minutes, sign, distance)
        windows.append(
            dict(
                minutes=minutes,
                count=len(rows),
                first_index=rows[0]["start"],
                gross_fraction=str(gross),
                net_quote=str(gross * notional - cost),
                above_cost=sum(r["gross"] * notional > cost for r in rows),
                **{key: str(value) for key, value in ratios.items()},
            )
        )
    return dict(
        quantity_source="NATIVE_MINIMUM_COMPARISON_ONLY",
        **{
            key: unit[key]
            for key in (
                "side",
                "quantity_contracts",
                "inputs",
                "event",
                "book_event",
                "first_bar",
                "last_bar",
                "notional_quote",
                "capital_quote",
                "costs_quote",
                "total_cost_quote",
                "entry_turnover_quote",
                "exit_proxy_quote",
                "distance_fraction",
                "stress_mark",
            )
        },
        margin_proxy=unit["metric_inputs"]["liquidation_buffer_ratio"],
        reasons=[r for r in unit["reasons"] if r != "NO_POSITIVE_NET_ESTIMATE"],
        windows=windows,
    )
