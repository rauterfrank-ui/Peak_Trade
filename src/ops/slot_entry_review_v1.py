"""Decision-local negative evidence for flat Paper/Shadow card candidates."""

from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from trading.market_state.elementary_direction_v1 import (
    ElementaryDirectionV1,
    evaluate_elementary_direction_from_observation_acceptance_v1,
)


_candidate = ContextVar("flat_slot_entry_review_v1", default=None)


@contextmanager
def slot_entry_review_v1():
    """Scope one card to the synchronous replay, including the locked Paper callback."""
    token = _candidate.set(None)

    def bind(card, review, mode):
        if _candidate.get() is not None:
            raise ValueError("SLOT_ENTRY_REVIEW_ALREADY_BOUND")
        _candidate.set((card, review, mode))

    try:
        yield bind
    finally:
        _candidate.reset(token)


def _compare(inp, card, review, mode, body):
    from src.experiments.slot_entry_economics_v1 import compare_entry_range_v1

    observation = inp.observation_acceptance_result
    identity = observation.observation_identity
    mark = float(card.market.mark)
    # Paper's Cap61 owner uses the canonical key in both C1 fields.
    # Prove the native contract independently from the reviewed market.
    native = card.bound.venue_native_id
    c1_key = inp.instrument_id if mode == "PAPER" else native
    market_native = card.market.native_id if mode == "RANKED_SHADOW" else card.market.slot.native_id
    if (
        not observation.strategy_advance_allowed
        or inp.instrument_id != identity.canonical_instrument_id
        or inp.instrument_id != card.bound.instrument_id
        or identity.venue_instrument_id != c1_key
        or native != market_native
        or review.get("venue_native_id") != native
        or review.get("instrument_id") != inp.instrument_id
        or identity.venue_event_time != card.market.market_event_unix
        or identity.mark_price != mark
        or inp.canonical_market_context.mark_price != mark
    ):
        raise ValueError("ENTRY_COMPARISON_MARK_BINDING")
    direction = evaluate_elementary_direction_from_observation_acceptance_v1(
        observation, bound_instrument_key=identity.instrument_key(), current_mark=mark
    ).direction
    side = {ElementaryDirectionV1.BULL: "BUY", ElementaryDirectionV1.BEAR: "SELL"}.get(direction)
    if review.get("opening_order_side", side) != side:
        raise ValueError("ENTRY_COMPARISON_SIDE_MISMATCH")
    if side is None:
        return ["NO_DIRECTION"]
    body["observed_side"] = side
    comparison = compare_entry_range_v1(card, review, side=side, mode=mode)
    body["comparison"] = comparison
    values = [Decimal(r["net_quote"]) for r in comparison["windows"]]
    if max(values) <= 0:
        outcome = "NO_POSITIVE_WINDOW_MEAN"
    elif min(values) <= 0:
        outcome = "NET_DEPENDS_ON_HORIZON"
    else:
        outcome = "POSITIVE_HISTORY_ONLY"
    # The L10 model refers to reopening after a confirmed exit. No such
    # episode exists here. Neither historical sign nor sample size is a permit.
    return [outcome, *comparison["reasons"], "NO_FLAT_SIGNAL_DURATION", "NO_FLAT_FORECAST"]


def consume_slot_entry_review_v1(inp):
    candidate = _candidate.get()
    if candidate is None:
        return None
    _candidate.set(None)
    card, review, mode = candidate
    body = dict(
        schema="flat_slot_candidate.v1",
        mode=mode,
        lane=review.get("lane_id"),
        replay_id=inp.replay_id,
        input_digest=inp.input_digest,
        epoch=inp.trading_epoch,
        instrument=inp.instrument_id,
        card_version=review.get("card_version"),
        budget_digest=review.get("budget_digest"),
        mark_digest=review.get("mark_digest"),
        book_digest=review.get("book_digest"),
        observed_unix=review.get("observed_unix"),
        decision_time=inp.canonical_market_context.decision_time,
        observed_side=None,
        holding_seconds=None,
        expected_net_quote=None,
        action="KEEP_FLAT",
        authority="NONE",
        productive_entry_admitted=False,
    )
    try:
        reasons = _compare(inp, card, review, mode, body)
        candidates = _study.get()
        if candidates is not None and body["observed_side"] is not None:
            candidates.append((inp, card, review.copy()))
    except (
        ValueError,
        KeyError,
        TypeError,
        ArithmeticError,
        AttributeError,
        IndexError,
        OSError,
    ) as exc:
        # Never copy untrusted payloads or local filenames into the decision.
        reason = str(exc)
        reasons = [
            reason if reason.startswith("ENTRY_COMPARISON_") else "ENTRY_COMPARISON_UNAVAILABLE"
        ]
    body["reasons"] = reasons
    receipt = dict(body=body, sha256=canonical_digest_v1(body))
    review["entry_economics"] = receipt
    return receipt


_study = ContextVar("detached_entry_candidates", default=None)


@contextmanager
def collect_offline_candidates_v1():
    """Opt-in for a local research replay. Never mutate the host decision or its receipt."""
    candidates = []
    token = _study.set(candidates)
    try:
        yield candidates
    finally:
        _study.reset(token)


_offline = ContextVar("isolated_measured_paper", default=None)


def measured_paper_input_v1(inp):
    run = _offline.get()
    candidate = _candidate.get()
    if run is not None and candidate is not None and candidate[2] == "RANKED_SHADOW":
        from scripts.ops.independent_shadow_model_v1 import ShadowEntry

        if type(run) is not ShadowEntry:
            raise ValueError("SHADOW_SESSION_REQUIRED")
        card, review, _ = candidate
        binding = run.prepare(inp, card, review)
        if binding is not None:
            _candidate.set(None)
        return binding
    if run is None or candidate is None or candidate[2] != "PAPER":
        return None
    card, review, _ = candidate
    from scripts.ops.offline_paper_cycle_v1 import _Entry, Opening

    if type(run) is not _Entry or type(run.session) is not Opening:
        from scripts.ops.paper_evidence_v1.entry import HostEntry

        if type(run) is not HostEntry:
            from scripts.ops.independent_paper_model_v1 import IndependentEntry

            if type(run) is not IndependentEntry:
                raise ValueError("OFFLINE_PAPER_SESSION_REQUIRED")
        run.validate()
    binding = run.prepare(inp, card, review)
    if binding is not None:
        _candidate.set(None)
    return binding


def verify_measured_opening_v1(session, cycle, fill, evidence, clock):
    run = _offline.get()
    if run is not None:
        run.verify(session, cycle, fill, evidence, clock)


def measured_survival_input_v1(inp, scenario):
    run = _offline.get()
    if run is None:
        return scenario
    return run.survival(inp, scenario)
