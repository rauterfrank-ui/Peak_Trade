"""A completed flat Paper observation in the existing entry cursor."""

import json
from dataclasses import replace

from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1
from trading.market_state.distinct_market_observation_acceptor_v1 import (
    ObservationCandidateV1,
    commit_observation_acceptance_v1,
    evaluate_distinct_market_observation_v1,
)
from trading.market_state.elementary_direction_v1 import (
    ElementaryDirectionV1,
    evaluate_elementary_direction_from_observation_acceptance_v1,
)
from trading.master_v2.directional_assessment_confirmation_integration_v1 import (
    initial_directional_confirmation_side_state_carrier_v1,
)

TESTNET_SCHEMA = "flat_testnet_card_entry_deferred.v1"
SCHEMA = "flat_paper_card_entry_deferred.v1"


def review_paper_entry_mark_v1(cards, version, event, price, *, market, clock):
    """Review the exact published flat Paper card under the entry cursor lock."""
    from src.ops.master_v2_card_precheck_v1 import (
        matches_entry_card_version_v1,
        review_entry_cards_v1,
    )

    body = cards.current
    if (
        cards.source_mode != "PAPER"
        or body is None
        or cards.market != market
        or not matches_entry_card_version_v1(body, version, event, price)
    ):
        raise ValueError("PAPER_ENTRY_CARD_REVIEW_MISMATCH")
    # A fresh accounting read has its own observation time. All economic
    # fields, including the original snapshot, must match the reviewed one.
    current_budget = cards._budget(cards.market, now=clock())
    if dict(current_budget, observed_unix=body["budget"]["observed_unix"]) != body["budget"]:
        raise ValueError("PAPER_ENTRY_CARD_BUDGET_CHANGED")
    now = clock()
    if not body["observed_unix"] <= now < body["valid_until_unix"]:
        raise ValueError("PAPER_ENTRY_CARD_OUTSIDE_REVIEW_WINDOW")
    review = review_entry_cards_v1({cards.lane_id: cards.entry_card_v1()}, now=now)[cards.lane_id]
    if not review["sides"]:
        raise ValueError("PAPER_ENTRY_CARD_UNREVIEWABLE:" + ",".join(review["reasons"]))
    review["card_version"] = version
    if not now <= clock() < body["valid_until_unix"]:
        raise ValueError("PAPER_ENTRY_CARD_OUTSIDE_REVIEW_WINDOW")
    return review


def deferred_paper_cursor_v1(cursor, *, review, event, price, testnet=False):
    """Return a reset cursor only when a valid distinct Mark is side-blocked."""
    state = cursor.cap61_confirmation_state
    before = state.observation_acceptance_state
    key = before.bound_instrument_key
    result = evaluate_distinct_market_observation_v1(
        before,
        ObservationCandidateV1(
            key.venue, key.canonical_instrument_id, key.venue_instrument_id, event, price
        ),
    )
    if not result.strategy_advance_allowed:
        raise ValueError("PAPER_ENTRY_CARD_MARK_NOT_DISTINCT")
    direction = evaluate_elementary_direction_from_observation_acceptance_v1(
        result, bound_instrument_key=key, current_mark=price
    ).direction
    side = {ElementaryDirectionV1.BULL: "BUY", ElementaryDirectionV1.BEAR: "SELL"}.get(direction)
    allowed = [s for s, row in review["sides"].items() if row["eligible"]]
    if allowed and (side is None or side in allowed):
        return None
    after = commit_observation_acceptance_v1(current_state=before, result=result)
    carrier = initial_directional_confirmation_side_state_carrier_v1(
        session_id=state.confirmation_session_id,
        venue=key.venue,
        instrument=key,
        initial_market_observation_epoch=after.market_observation_epoch,
    )
    reset = replace(
        cursor,
        cap61_confirmation_state=replace(
            state, observation_acceptance_state=after, confirmation_side_carrier=carrier
        ),
        entry_assessment_frame=None,
    )
    frame = dict(
        schema=TESTNET_SCHEMA if testnet else SCHEMA,
        card_version=review["card_version"],
        side=side,
        eligible_sides=allowed,
        cursor_digest=canonical_digest_v1(reset.to_dict()),
    )
    return replace(reset, entry_assessment_frame=dict(frame, digest=canonical_digest_v1(frame)))


def verify_deferred_paper_cursor_v1(cursor, *, root, lane, testnet_session=None):
    """Validate the completed observation against its immutable Paper market card."""
    frame = cursor.entry_assessment_frame
    version = frame.get("card_version")
    if (
        not isinstance(version, str)
        or len(version) != 64
        or any(c not in "0123456789abcdef" for c in version)
        or frame.get("digest")
        != canonical_digest_v1({k: v for k, v in frame.items() if k != "digest"})
        or frame.get("cursor_digest")
        != canonical_digest_v1(replace(cursor, entry_assessment_frame=None).to_dict())
    ):
        raise ValueError("PAPER_DEFERRED_CURSOR_MISMATCH")
    record = json.loads(
        (root / "instrument-cards" / lane / "versions" / version / "market.json").read_bytes()
    )
    card = record["body"]
    last = cursor.cap61_confirmation_state.observation_acceptance_state.last_accepted_observation_identity
    if (
        record["sha256"] != canonical_digest_v1(card)
        or canonical_digest_v1(dict(card, version=None)) != version
        or card["version"] != version
        or (card["source_mode"], card["session_id"], card["lane_id"])
        != (
            ("TESTNET", testnet_session, lane)
            if testnet_session is not None
            else ("PAPER", root.name, lane)
        )
        or (card["instrument_id"], card["venue_native_id"])
        != (cursor.instrument_id, cursor.venue_native_id)
        or last is None
        or (card["mark_event_unix"], card["market"]["mark_price"])
        != (last.venue_event_time, last.mark_price)
    ):
        raise ValueError("PAPER_DEFERRED_CARD_MISMATCH")
