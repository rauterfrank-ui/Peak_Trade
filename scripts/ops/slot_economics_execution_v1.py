"""Branch B only: execution and capital facts from verified, immutable simulated bookings."""

from decimal import Decimal
from hashlib import sha256
import json

from scripts.ops.scheduled_test_slots_v1.journal import require
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1
from src.ops.bounded_peaktrade_system_composition_v1.xperp_paper_episode_outcome_v1 import _Archive
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_market_v1 import (
    paper_fx_rate_v1,
    paper_fx_source_v1,
)
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    ProductiveFuturesAccountingSessionV1,
)
from src.ops.ranked_swap_shadow_observation_v1 import ranked_quote_key_v1


def _positive(value):
    number = Decimal(value)
    require(number.is_finite() and number > 0, "B_INVALID_EXECUTION_AMOUNT")
    return number


def shadow_execution(slot, cycle, action):
    """The original bridge has already verified the method, book and portfolio."""
    lane = f"LANE_{slot}"
    require(slot in (1, 4) and action["lane"] == lane, "B_SHADOW_EXECUTION_LANE")
    fill = cycle.get("fill")
    if fill is None:
        return None
    quote = fill["quote_currency"]
    snapshot = cycle["portfolio_snapshot"]
    opening = action["kind"] in ("ENTRY", "REENTRY")
    reversal = action["kind"] == "NET_REVERSAL"
    if opening:
        record = cycle["ranked_shadow_first_purchase"]
        terms = record["entry"]
        book_price = "fill_book" in terms
    else:
        record = terms = cycle["ranked_shadow_reversal" if reversal else "ranked_shadow_exit"]
        # The presence of fill_book alone also occurs on liquidity-only checks.
        book_price = "price" in terms
    proof = terms.get("slot4_execution")
    require(
        (proof is not None) == ("slot4_execution_digest" in fill)
        and (slot == 4 or (not book_price and proof is None))
        and action["fill_id"] == fill["fill_id"] == record["fill_id"],
        "B_SHADOW_EXECUTION_SOURCE",
    )
    if proof is not None:
        model = "BOOK_EXACT_VWAP"
        require(Decimal(proof["price"]) == Decimal(fill["fill_price"]), "B_SHADOW_BOOK_PRICE")
    elif book_price:
        model = "BOOK_TICK_ROUNDED"
    else:
        model = "MARK_WITH_SLIPPAGE"

    quantity = _positive(fill["quantity_contracts"])
    unit = _positive(fill["quantity"]) / quantity
    price = _positive(fill["fill_price"])
    opened = Decimal(action["opened_contracts"])
    closed = Decimal(action["closed_contracts"])
    turnover = _positive(fill["notional"])
    require(
        opened + closed == quantity
        and (
            turnover == _positive(proof["notional"])
            and turnover / _positive(fill["quantity"]) == price
            if proof is not None
            else turnover == price * Decimal(fill["quantity"])
        ),
        "B_SHADOW_TURNOVER_MISMATCH",
    )
    entry_value = turnover * opened / quantity if proof else opened * unit * price
    fx = None
    if opening or reversal:
        valuation = record["valuation"]
        require(
            valuation["lane_id"] == lane
            and valuation["instrument_id"] == cycle["instrument_id"]
            and Decimal(valuation["base_per_contract"]) == unit,
            "B_SHADOW_FX_SCOPE",
        )
        fx = _positive(valuation[ranked_quote_key_v1("usdc_per_usdt", quote)])
    return dict(
        price_source=model,
        model_id=snapshot["model_id"],
        model_version=snapshot["model_version"],
        model_digest=snapshot["model_digest"],
        fee_bps=snapshot["params"]["fee_rate_bps"],
        slippage_bps=snapshot["params"]["slippage_bps"] if model == "MARK_WITH_SLIPPAGE" else None,
        book_side=("ASK" if fill["side"] == "BUY" else "BID")
        if model != "MARK_WITH_SLIPPAGE"
        else None,
        book_digest=proof["book_sha256"]
        if proof
        else terms["fill_book"]["sha256"]
        if book_price
        else None,
        fee_rounding="HALF_EVEN_8DP" if proof else None,
        currency=quote,
        settlement_currency=fill.get("settlement_currency"),
        fx_digest=valuation["original_fx_sha256"] if fx is not None else None,
        turnover_quote=fill["notional"],
        opened_notional_quote=str(entry_value),
        closed_notional_quote=str(turnover - entry_value if proof else closed * unit * price),
        position_after_at_mark_quote=str(
            abs(Decimal(action["after_contracts"])) * unit * Decimal(fill["mark_price"])
        ),
        opened_notional_usdc=str(entry_value * fx) if fx is not None else "0",
        usdc_per_quote=str(fx) if fx is not None else None,
        entry_limit_usdc=terms["entry_limit_usdc"] if opening else None,
        replacement_capital_quote=record["sizing"]["applied_input"]["account_equity"]
        if reversal
        else None,
        initial_margin_required_quote=None,
    )


def _paper_price(slot, plan, fill, *, first):
    """Keep the original booking rate. Never substitute the session allocation FX."""
    liquidity = plan["liquidity"]
    quote = slot.quote_currency.lower()
    require(
        liquidity["book_sha256"] == plan["source_hashes"]["book"]
        and liquidity["risk_admitted"] is True
        and liquidity["side"] == fill["side"]
        and Decimal(liquidity["quantity_contracts"]) == Decimal(fill["quantity"]),
        "B_PAPER_LIQUIDITY_MISMATCH",
    )
    if first:
        info = plan["budget_assessment"]
        require(
            info["lane_id"] == slot.lane_id and info["venue_native_id"] == slot.native_id,
            "B_PAPER_OPENING_MISMATCH",
        )
        risk_price = _positive(liquidity[f"open_price_{quote}"])
        if "opening_book_v1" in plan:
            proof = plan["opening_book_v1"]
            require(
                sha256(proof["body"].encode()).hexdigest() == liquidity["book_sha256"],
                "B_PAPER_OPENING_BOOK_MISMATCH",
            )
            (row,) = json.loads(proof["body"])["data"]
            tick = _positive(proof["tick_size"])
            depth = PaperBookV1.from_okx_v1(row, tick=tick, lot=_positive(proof["lot_size"]))
            count = _positive(fill["quantity"])
            execution = depth.execution_v1(fill["side"], count)
            require(
                execution is not None
                and depth.executable_price_v1(fill["side"], count, tick) == risk_price
                and execution[0] == _positive(fill["fill_price"])
                and execution[1] * _positive(proof["contract_size"]) == _positive(fill["notional"]),
                "B_PAPER_OPENING_VWAP_MISMATCH",
            )
            return "BOOK_EXACT_VWAP", _positive(info[f"{quote}_per_usdc"])
        # Legacy receipts explicitly used the conservative quote as their fill.
        require(risk_price == _positive(fill["fill_price"]), "B_PAPER_OPENING_MISMATCH")
        return "BOOK_TICK_ROUNDED", _positive(info[f"{quote}_per_usdc"])

    key = "slot2_book" if slot.lane_id == "LANE_2" else "slot5_book"
    require(
        set(plan).intersection({"slot2_book", "slot5_book"}) == {key},
        "B_PAPER_REVERSAL_BOOK_REQUIRED",
    )
    proof = plan[key]
    total, quantity = _positive(proof["total"]), _positive(proof["quantity"])
    require(
        quantity == Decimal(fill["quantity"])
        and total / quantity == Decimal(fill["fill_price"])
        and total * _positive(proof["contract_size"]) == Decimal(fill["notional"]),
        "B_PAPER_REVERSAL_VWAP_MISMATCH",
    )
    raw = proof["sources"]["usdc-index"]["body"]
    require(
        sha256(raw.encode()).hexdigest() == plan["source_hashes"]["usdc-index"], "B_PAPER_FX_DIGEST"
    )
    payload = json.loads(raw)
    (row,) = payload["data"]
    require(
        payload["code"] == "0" and row["instId"] == paper_fx_source_v1(slot), "B_PAPER_FX_SCOPE"
    )
    return "BOOK_NET_DELTA_VWAP", paper_fx_rate_v1(slot, row)


class PaperExecutions:
    """Read each session's pinned original plans in the accounting owner's episode order."""

    def __init__(self, root, slot, episodes):
        require(slot in (2, 5), "B_PAPER_EXECUTION_LANE")
        self.archive = _Archive(root, f"LANE_{slot}")
        closed = self.archive.closed()
        require(list(closed) == [e["episode"] for e in episodes], "B_PAPER_EXECUTION_CHAIN")
        self.chain = iter(closed.items())
        self.prior = None

    def episode(self, measurement):
        archive = self.archive
        eid, (identity, successor, booking) = next(self.chain)
        require(
            eid == measurement["episode_id"]
            and measurement["archive_manifest_sha256"] == sha256(archive.manifest_raw).hexdigest()
            and measurement["lane_id"] == archive.slot.lane_id
            and measurement["currency"] == archive.slot.quote_currency,
            "B_PAPER_EXECUTION_SCOPE",
        )
        _, history = archive.episode(identity)
        account = ProductiveFuturesAccountingSessionV1.from_durable_dict(
            history["accounting_checkpoint"]
        )
        risk = account.risk_state()
        opening, closing = measurement["fill_bindings"]
        first = self.prior is None
        plan = archive.read("opening-plan.json") if first else self.prior["plan"]
        fill = archive.opening["fill"] if first else self.prior["fill"]
        entry = self._leg(opening, plan, fill, first=first)
        exit_leg = self._leg(closing, booking["plan"], booking["fill"], first=False)
        require(
            Decimal(opening["episode_contracts"])
            == account.position.qty
            == Decimal(closing["episode_contracts"])
            and opening["episode_fill_role"] == "OPEN"
            and closing["episode_fill_role"] == "CLOSE"
            and account.position.entry_price == Decimal(fill["fill_price"])
            and fill["side"] != booking["fill"]["side"],
            "B_PAPER_POSITION_MISMATCH",
        )
        # A recurring VWAP can round each episode share independently. Report the
        # fill-level residue once at CLOSE, without changing either accounting leg.
        delta = booking["fill"]
        target = abs(Decimal(booking["plan"]["target_contracts"]))
        require(account.position.qty + target == Decimal(delta["quantity"]), "B_PAPER_NET_DELTA")
        successor_share = target * archive.contract_size * Decimal(delta["fill_price"])
        remainder = Decimal(delta["notional"]) - (Decimal(closing["notional"]) + successor_share)
        extra = {}
        if archive.slot.lane_id in ("LANE_2", "LANE_5"):
            _, following = archive.episode(successor)
            after = ProductiveFuturesAccountingSessionV1.from_durable_dict(
                following["accounting_checkpoint"]
            )
            portfolio = after.portfolio_state()
            require(
                after.initial_equity == account.initial_equity
                and portfolio.applied_fill_ids[-1] == delta["fill_id"]
                and after.realized_pnl - account.realized_pnl
                == Decimal(measurement["realized_pnl"])
                and after.funding_pnl - account.funding_pnl == Decimal(measurement["funding_pnl"])
                and after.cumulative_fees == account.cumulative_fees + Decimal(delta["fee"])
                and account.position.fees_paid + (Decimal(delta["fee"]) - after.position.fees_paid)
                == Decimal(measurement["fees"]),
                "B_PAPER_ACCOUNT_RECONCILIATION",
            )
            extra["account_after"] = dict(
                lane=archive.slot.lane_id,
                initial=str(after.initial_equity),
                equity=str(portfolio.equity),
                reversal_fee=str(delta["fee"]),
                realized=str(after.realized_pnl),
                funding_signed=str(after.funding_pnl),
                fees=str(after.cumulative_fees),
                unrealized=str(portfolio.unrealized_pnl),
                successor_fee=str(after.position.fees_paid),
                last_fill=delta["fill_id"],
            )
        self.prior = booking
        return dict(
            currency=measurement["currency"],
            settlement_currency=archive.slot.settlement_currency,
            base_per_contract=str(archive.contract_size),
            tick_size=archive.profile["contract"]["tick_size"],
            close_fill_rounding_residual_quote=str(remainder),
            entry=entry,
            close=exit_leg,
            fee_model=archive.profile["fee_model"],
            fee_rate=archive.profile["fee_rate"],
            funding_model=archive.profile["funding_model"],
            entry_limit_quote=plan["costs"]["notional_limit" if first else "target_notional_limit"],
            opened_notional_quote=opening["notional"],
            opened_notional_usdc=entry["notional_usdc"],
            closed_notional_quote=closing["notional"],
            position_after_entry_at_mark_quote=str(risk.notional),
            initial_margin_required_quote=str(risk.initial_margin_required),
            maintenance_margin_required_quote=str(risk.maintenance_margin_required),
            entry_equity_quote=str(account.portfolio_state().equity),
            **extra,
        )

    def _leg(self, binding, plan, fill, *, first):
        price_source, fx = _paper_price(self.archive.slot, plan, fill, first=first)
        amount = _positive(binding["notional"])
        require(
            binding["fill_id"] == fill["fill_id"]
            and binding["decision_id"] == plan["decision_id"]
            and (
                amount == _positive(fill["notional"])
                and _positive(binding["episode_contracts"]) == _positive(fill["quantity"])
                and self.archive.contract_size
                == _positive(plan["opening_book_v1"]["contract_size"])
                if first and "opening_book_v1" in plan
                else amount
                == _positive(binding["episode_contracts"])
                * self.archive.contract_size
                * _positive(fill["fill_price"])
            ),
            "B_PAPER_LEG_MISMATCH",
        )
        return dict(
            fill_id=fill["fill_id"],
            price_source=price_source,
            book_contracts=fill["quantity"],
            fill_price=fill["fill_price"],
            mark_price=fill["mark_price"],
            book_side="ASK" if fill["side"] == "BUY" else "BID",
            book_digest=plan["source_hashes"]["book"],
            fx_digest=plan["source_hashes"]["usdc-index"],
            quote_per_usdc=str(fx),
            notional_usdc=str(amount / fx),
        )
