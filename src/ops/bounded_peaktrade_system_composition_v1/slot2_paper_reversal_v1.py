"""Ranked Slot 2 and independent Slot 5 Paper reversals. Keep the risk quote separate from the simulated trade."""

from dataclasses import asdict, replace
from decimal import Decimal
from hashlib import sha256
import json

from src.ops.opening_funding_ws_v1 import restore_receipt

from .slot2_paper_funding_v1 import FundingGet, FundingSelection
from .zkp_paper_entry_v1 import current_paper_slot_capital_v1
from .zkp_paper_market_v1 import (
    PAPER_FEE_RATE,
    IndependentSlot5PaperV1,
    RankedPaperSlotV1,
    bind_replay_candle_pair_v1,
)


def slot2_book_required_v1(slot):
    return slot.lane_id == "LANE_2" and isinstance(slot, RankedPaperSlotV1)


def ranked_book_required_v1(slot):
    if isinstance(slot, IndependentSlot5PaperV1):
        return slot.lane_id == "LANE_5"
    return slot2_book_required_v1(slot)


def _proof_key(slot):
    return "slot5_book" if slot.lane_id == "LANE_5" else "slot2_book"


def _capture(receipt, raw):
    # Older replay fixtures supply only decoded JSON. Accept a reconstruction
    # only if the resulting bytes match the original receipt exactly.
    body = raw if raw is not None else json.dumps(receipt.payload).encode()
    if sha256(body).hexdigest() != receipt.body_sha256 or json.loads(body) != receipt.payload:
        raise ValueError("SLOT2_REVERSAL_SOURCE_MISMATCH")
    fields = asdict(receipt)
    del fields["payload"]
    return {"receipt": fields, "body": body.decode("utf-8")}


def opening_book_proof_v1(market):
    """Retain the original depth for independent execution readback."""
    receipt = market.source_observations["book"]
    raw = (market.original_bodies or {}).get("book")
    return dict(
        body=_capture(receipt, raw)["body"],
        contract_size=str(market.native_contract.contract_size),
        tick_size=str(market.native_contract.tick_size),
        lot_size=str(market.lot_size),
    )


def _read_capture(record):
    raw = record["body"].encode("utf-8")
    fields = record["receipt"]
    if sha256(raw).hexdigest() != fields["body_sha256"]:
        raise ValueError("SLOT2_REVERSAL_SOURCE_MISMATCH")
    return restore_receipt(fields["pretrade_decision_id"].rpartition(":")[2], fields, raw), raw


def _evidence(market):
    bodies = market.original_bodies or {}
    sources = {
        key: _capture(receipt, bodies.get(key))
        for key, receipt in market.source_observations.items()
    }
    proof = dict(observed_unix=market.observed_unix, sources=sources)
    if market.funding_selection:
        current = market.funding_selection.current
        proof["current_funding"] = _capture(current.receipt, current.body)
    return proof


def read_slot2_reversal_market_v1(plan, *, slot, session, policy, stamp):
    """Rebuild the already admitted execution packet at its original clock, without I/O."""
    proof = plan.get(_proof_key(slot))
    if "slot2_book" in plan and "slot5_book" in plan:
        raise ValueError("PAPER_FOREIGN_LANE_BOOK")
    if not ranked_book_required_v1(slot) or not proof:
        raise ValueError("SLOT2_REVERSAL_PROOF_REQUIRED")
    captures = {key: _read_capture(value) for key, value in proof["sources"].items()}
    receipts = {key: pair[0] for key, pair in captures.items()}
    mark_id = receipts["mark"].pretrade_decision_id
    if mark_id:
        group, _, name = mark_id.rpartition(":")
        if (
            name != "mark"
            or group.rpartition(":")[0] != session
            or receipts["book"].pretrade_decision_id != group + ":book"
        ):
            raise ValueError("SLOT2_REVERSAL_CAPTURE_MISMATCH")
    # Replay may see a finalized pair held over at rollover. Live admission
    # remains with the original market binder, including the previous-pair gate.
    market = bind_replay_candle_pair_v1(
        receipts,
        slot=slot,
        policy=policy,
        observed_unix=proof["observed_unix"],
        original_bodies={key: pair[1] for key, pair in captures.items()},
    )
    if market.funding_deadline is not None and (
        not market.observed_unix <= stamp <= market.funding_deadline
        or stamp >= market.trade_deadline
    ):
        raise ValueError("PAPER_WS_EXPIRED_AT_DECISION")
    selection = None
    if "current_funding" in proof:
        from .slot5_paper_funding_v1 import Slot5FundingSelection

        selection_type = Slot5FundingSelection if slot.lane_id == "LANE_5" else FundingSelection
        selection = selection_type(
            session,
            slot.native_id,
            FundingGet(*_read_capture(proof["current_funding"])),
            FundingGet(*captures["funding"]),
        )
        selection.validate(slot, market.observed_unix, mark_id)
        if stamp > selection.deadline:
            raise ValueError("SLOT2_FUNDING_EXPIRED_AT_DECISION")
    market = replace(
        market,
        original_bodies={key: pair[1] for key, pair in captures.items()},
        funding_selection=selection,
    )
    if market.source_hashes != plan["source_hashes"] or market.funding_evidence().get(
        "funding_selection"
    ) != plan.get("funding_selection"):
        raise ValueError("SLOT2_REVERSAL_SOURCE_MISMATCH")
    return market


def price_slot2_reversal_v1(prepared, market, accounting, budget):
    """Reprice only an admitted net delta. Never infer turnover from the mean."""
    if not ranked_book_required_v1(market.slot) or market.native_contract != accounting.contract:
        raise ValueError("SLOT2_REVERSAL_CONTRACT_MISMATCH")
    terms = prepared["fill_terms"]
    target = Decimal(prepared["target_contracts"])
    current = Decimal(prepared["current_contracts"])
    sign = 1 if target > 0 else -1
    quantity = abs(target - current)
    if (
        current * target >= 0
        or quantity != terms["quantity"]
        or terms["side"] != ("BUY" if sign == 1 else "SELL")
        or terms["mark_price"] != market.mark
    ):
        raise ValueError("SLOT2_REVERSAL_DELTA_MISMATCH")
    execution = market.book.execution_v1(terms["side"], quantity)
    if execution is None:
        raise ValueError("SLOT2_REVERSAL_DEPTH_INSUFFICIENT")

    unit = market.native_contract.contract_size
    average, total = execution
    notional = total * unit
    fee = notional * PAPER_FEE_RATE
    impact = max(Decimal(0), sign * (total - quantity * market.mark)) * unit
    # A favorable sell can increase turnover and the future cost reserve.
    base = abs(target) * unit
    close = market.book.executable_price_v1(
        "SELL" if sign == 1 else "BUY", abs(target), market.native_contract.tick_size
    )
    worst = max(
        market.mark, Decimal(prepared["protective_stop"]), terms["fill_price"], average, close
    )
    funding_rate = market.funding_cap if sign == 1 else -market.funding_floor
    exit_fee = base * worst * PAPER_FEE_RATE
    funding = base * worst * funding_rate
    risk = prepared["costs"]
    cost = fee + impact + exit_fee + Decimal(risk["exit_slippage_allowance"]) + funding
    _, portfolio, cap = current_paper_slot_capital_v1(accounting, budget, market)
    if (
        max(notional, quantity * unit * market.mark) / market.adv_quote
        > market.policy.adv_participation_limit
    ):
        return {"reason_codes": ["ZKP_PAPER_ADV_PARTICIPATION_LIMIT"]}
    if base * max(market.mark, average) + cost > min(cap, portfolio.equity) or base * Decimal(
        prepared["scope_distance"]
    ) + cost > Decimal(risk["loss_limit"]):
        return {"reason_codes": ["ZKP_PAPER_REVERSAL_NOTIONAL_OR_COST_LIMIT"]}

    return dict(
        prepared,
        **{
            _proof_key(market.slot): dict(
                _evidence(market),
                risk_price=str(terms["fill_price"]),
                risk_costs=risk,
                total=str(total),
                quantity=str(quantity),
                contract_size=str(unit),
                fee_rate=str(PAPER_FEE_RATE),
                event_time_unix=terms["event_time_unix"],
            )
        },
        costs=dict(
            risk,
            net_fee=str(fee),
            net_slippage=str(impact),
            exit_fee_allowance=str(exit_fee),
            funding_allowance=str(funding),
        ),
        fill_terms=dict(
            terms, fill_price=average, notional=notional, fee=fee, slippage_cost=impact
        ),
    )
