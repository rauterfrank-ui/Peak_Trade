"""Per-session forecasts for ranked analytical Shadow. No broker or Paper grants."""

from contextlib import contextmanager
from dataclasses import asdict, replace
from decimal import Decimal as D
from hashlib import sha256
import json
from math import isfinite
import os
from uuid import uuid4

from scripts.ops.independent_paper_model_v1 import Windows, MINUTES, digest
from scripts.ops.independent_shadow_history_v1 import prepare as history_input, fit_prior
from src.experiments import flat_entry_replay_v1 as replay
from src.experiments import flat_entry_study_v1 as study
from src.experiments.slot_entry_economics_v1 import compare_entry_card_v1
from src.ops import slot_entry_review_v1 as reviews
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1
from src.ops.independent_shadow_clock_v1 import requested as opted_in
from src.ops.ranked_shadow_first_purchase_v1 import RankedShadowEntryCardV1, _native_constraints


def require(ok):
    if not ok:
        raise ValueError("INDEPENDENT_SHADOW_MODEL_BINDING")


def binding(card, requested):
    require(type(card) is RankedShadowEntryCardV1)
    slot = card.entry.assignment
    lane = slot.lane_id
    session = card.state.session_id
    require(
        opted_in(requested)
        and session.startswith("pt-s" + lane[-1] + "-")
        and requested == session
        and slot.global_assignment
        and (
            (lane == "LANE_1" and slot.independent_shadow_session == session)
            or (lane == "LANE_4" and slot.prepared_slot4_session == session)
        )
        and card.state.venue_flat
        and card.state.ranked_confirmed_entry_budget is None
        and not card.state.killstate_active
        and card.entry.manages_position_for_session(session)
        and card.market.native_id
        == slot.instrument.venue_native_inst_id
        == card.bound.venue_native_id
        and card.market.canonical_id == card.bound.instrument_id == card.state.instrument_id
    )
    return dict(
        lane=lane,
        session=session,
        native=card.market.native_id,
        instrument=card.state.instrument_id,
        assignment=digest(slot.reference()),
        root=str(card.root),
    )


def observe(card, review, requested):
    b = binding(card, requested)
    m = card.market
    now = review["observed_unix"]
    deadline = m.expiry_unix
    if deadline is None:
        deadline = int(m.source_observations["funding"].payload["data"][0]["fundingTime"]) / 1000
    received = max(m.book_acquired_unix, m.mark_acquired_unix)
    require(
        max(m.book_event_unix, m.market_event_unix) <= received <= now
        and review["card_version"] == card.body["version"]
        and review["lane_id"] == b["lane"]
        and review["book_digest"] == m.source_hashes["book"]
        and review["mark_digest"] == m.source_hashes["mark"]
    )
    owner = card.entry
    windows = getattr(owner, "_session_measurements", None)
    if windows is None:
        path = card.root / "independent-shadow-model" / uuid4().hex
        require_nonlive_write_paths_v1(path)
        path.mkdir(mode=0o700, parents=True, exist_ok=False)
        windows = owner._session_measurements = Windows(path, b, now)
    require(windows.plan["binding"] == b)
    windows.observe(
        dict(
            lane=b["lane"],
            native=b["native"],
            instrument=b["instrument"],
            mark=str(m.mark),
            event=m.market_event_unix,
            book=m.book_event_unix,
            received=received,
            reviewed=now,
            booked=now,
            deadline=deadline,
            sources=m.source_hashes,
            card=review["card_version"],
        )
    )
    review["shadow_measurement"] = dict(
        plan=windows.key, windows=len(windows.completed), bundle=windows.ready, authority="NONE"
    )
    models = history_input(windows, card, review)
    if now + MINUTES * 60 >= deadline:
        review["shadow_measurement"]["blocker"] = "HORIZON_CROSSES_FUNDING_OR_EXPIRY"
        return None
    return models


def forecast(card, review, model, qty, *, preview=None):
    """Stress a fully collateralized simulation without asserting any venue margin tier."""
    plan = model["plan"]
    side = plan["side"]
    now = review["observed_unix"]
    require(
        (
            model == fit_prior(plan, model["marks"])
            and plan["history"] == review["shadow_measurement"]["history"]
            if "history" in plan
            else model == study.fit(plan, model["rows"])
        )
        and plan["minutes"] == MINUTES
        and plan["instrument"] == card.state.instrument_id
        and plan["native"] == card.market.native_id
        and plan["holdout"] < min(card.market.market_event_unix, card.market.book_event_unix)
        and now < card.body["valid_until_unix"]
    )
    if preview is None:
        receipt = compare_entry_card_v1(
            card, now=now, side=side, quantity_contracts=qty, horizon_minutes=MINUTES
        )
    else:
        from src.experiments.slot_entry_economics_v1 import _measure_entry

        receipt = _measure_entry(card, now, side, qty, MINUTES, *preview)
    body = receipt["body"]
    require(
        body["inputs"]["mode"] == "RANKED_SHADOW"
        and body["side"] == side
        and all(review.get(k) == v for k, v in body["review"].items())
    )
    notional = D(body["notional_quote"])
    total = D(body["total_cost_quote"])
    capital = D(body["capital_quote"])
    # Reserve the larger of current and adverse notional plus loss and round trip.
    loss = notional * D(body["distance_fraction"])
    stressed = notional * D(body["stress_mark"]) / D(body["inputs"]["mark"])
    buffer = (
        capital - total - loss - max(notional, stressed, D(body["entry_turnover_quote"]))
    ) / notional
    gross = model["versions"][-1]["gross"]
    net = float(notional) * gross - float(total)
    require(isfinite(net) and buffer.is_finite())
    return dict(
        source=receipt["sha256"],
        model=model["version"],
        card=review["card_version"],
        side=side,
        quantity=str(qty),
        gross=gross,
        net_quote=net,
        full_collateral_buffer=str(buffer),
        choice="ENTER" if net > 0 and buffer > 0 else "WAIT",
        authority="NONE",
    ), body


class ShadowEntry:
    def __init__(self, card, review, models):
        self.card, self.review, self.models = card, review, models
        self.bound = None

    def prepare(self, inp, card, review):
        require(card is self.card and review is self.review and self.bound is None)
        direction = {}
        reviews._compare(inp, card, review, "RANKED_SHADOW", direction)
        side = direction.get("observed_side")
        if not side:
            return None
        slot = card.entry.assignment
        native = _native_constraints(card.entry.inventory, slot.instrument, global_assignment=True)
        from src.experiments.slot_entry_economics_v1 import _entry_terms

        capacity = min(native.maximum_quantity, D(review["sides"][side]["capacity_contracts"]))
        if capacity < native.minimum_quantity:
            return None
        # The candles and market inputs are invariant for this search only.
        # The final candidate and the actual size are both read afresh.
        preview = _entry_terms(card, review["observed_unix"], side, native.minimum_quantity)
        # Find a native lot with full collateral remaining under the adverse move.
        model = self.models[side]
        low, high = 0, int(capacity // native.lot_size)
        while high > low:
            count = (low + high + 1) // 2
            qty = count * native.lot_size
            if qty < native.minimum_quantity:
                low = count
                continue
            if not card.market.book.execution_v1("SELL" if side == "BUY" else "BUY", qty):
                high = count - 1
                continue
            candidate, _ = forecast(card, review, model, qty, preview=preview)
            if D(candidate["full_collateral_buffer"]) > D(
                str(inp.policies.survival.min_liquidation_buffer_ratio)
            ):
                low = count
            else:
                high = count - 1
        if low * native.lot_size < native.minimum_quantity:
            review["shadow_measurement"]["blocker"] = "INSUFFICIENT_FULL_COLLATERAL"
            return None
        qty = low * native.lot_size
        prediction, body = forecast(card, review, model, qty)
        review["shadow_measurement"]["prediction"] = prediction
        if prediction["choice"] != "ENTER":
            return None
        metrics = body["metric_inputs"].copy()
        metrics.update(
            liquidation_buffer_ratio=float(prediction["full_collateral_buffer"]),
            data_completeness_complete=True,
        )
        costs = dict(body["cost_inputs"], expected_gross_edge=prediction["gross"])
        require(all(v is not None for v in [*metrics.values(), *costs.values()]))
        c = inp.canonical_market_context
        require(
            study._unix(c.market_event_time) == body["event"]
            and model["plan"]["holdout"]
            < study._unix(c.decision_time)
            <= round(review["observed_unix"] + 0.001, 6)
        )
        raw = json.dumps(
            dict(
                target=study.TARGET,
                source=digest(review["shadow_measurement"]),
                parent=inp.input_digest,
                replay=inp.replay_id,
                epoch=inp.trading_epoch,
                instrument=inp.instrument_id,
                context=c.input_digest,
                decision=c.decision_time,
                side=side,
                policy=asdict(inp.policies.survival),
                metrics=metrics,
                costs=costs,
            ),
            sort_keys=True,
            allow_nan=False,
        )
        bound = replay.Bound(inp, sha256(raw.encode()).hexdigest(), raw)
        self.bound = bound
        self.card.entry._shadow_proof = self
        return replace(inp, input_digest=bound.input_digest)

    def survival(self, inp, scenario):
        if self.bound is None:
            return scenario
        require(
            inp.input_digest == self.bound.input_digest
            and inp.canonical_market_context == self.bound.original.canonical_market_context
        )
        from trading.master_v2.survival_numeric_admission_v1 import admit_survival_numeric_inputs_v1

        resolved = replay.resolve(self.bound, scenario)
        require(not admit_survival_numeric_inputs_v1(resolved, inp.policies.survival).reason_codes)
        self.review["shadow_measurement"]["consumed"] = self.bound.input_digest
        return resolved

    def verify_size(self, market, side, quantity):
        card = self.card
        require(market is card.market and self.bound is not None)
        card.validate_market_v1(card.entry.assignment.lane_id, card.entry.clock())
        prediction = self.review["shadow_measurement"]["prediction"]
        require(side == prediction["side"] and quantity == D(prediction["quantity"]))
        require(forecast(card, self.review, self.models[side], quantity)[0] == prediction)


@contextmanager
def measured(card, review):
    requested = os.environ.get("PT_INDEPENDENT_SHADOW_MODEL_SESSION")
    if card is not None:
        card.entry._shadow_proof = None
    if not requested or card is None:
        yield
        return
    require(reviews._offline.get() is None)
    models = observe(card, review, requested)
    direction = review["shadow_measurement"]["direction"]
    if not models:
        yield direction
        return
    entry = ShadowEntry(card, review, models)
    token = reviews._offline.set(entry)
    try:
        yield direction
    finally:
        reviews._offline.reset(token)
