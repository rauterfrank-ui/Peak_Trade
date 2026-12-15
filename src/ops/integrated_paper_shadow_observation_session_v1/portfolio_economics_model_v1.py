"""Versioned simulated portfolio / economics model for Paper-Shadow Observation.

Pure offline model. Never submits orders or mutates broker state.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from decimal import Decimal, ROUND_HALF_EVEN
from typing import Any, Mapping, Optional

from src.ops.integrated_paper_shadow_observation_session_v1.simulated_economics_round_trip_ledger_v1 import (
    SimulatedEconomicsObservabilityContextV1,
    SimulatedRoundTripLedgerCollectorV1,
)

PORTFOLIO_ECONOMICS_MODEL_ID = "ops.integrated_paper_shadow_observation_portfolio_economics_v1"
PORTFOLIO_ECONOMICS_MODEL_VERSION = "v1"
PORTFOLIO_ECONOMICS_SCHEMA_ID = PORTFOLIO_ECONOMICS_MODEL_ID

_ZERO = Decimal("0")


class PortfolioEconomicsModelError(ValueError):
    """Fail-closed portfolio economics error."""


@dataclass(frozen=True)
class PortfolioEconomicsModelParamsV1:
    model_id: str = PORTFOLIO_ECONOMICS_MODEL_ID
    model_version: str = PORTFOLIO_ECONOMICS_MODEL_VERSION
    fee_rate_bps: Decimal = Decimal("2.0")  # 2 bps taker-like default
    slippage_bps: Decimal = Decimal("1.0")
    funding_rate_per_interval: Decimal = Decimal("0")
    initial_equity: Decimal = Decimal("100000")
    max_leverage: Decimal = Decimal("1")

    linear_futures_collateral: bool = False

    def digest(self) -> str:
        payload = (
            f"{self.model_id}|{self.model_version}|fee={self.fee_rate_bps}|"
            f"slip={self.slippage_bps}|fund={self.funding_rate_per_interval}|"
            f"eq={self.initial_equity}|lev={self.max_leverage}"
        )
        # Deterministic lightweight digest without importing hashlib at module import cost.
        import hashlib

        if self.linear_futures_collateral:
            payload += "|linear_futures_collateral_v1"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class SimulatedPositionV1:
    instrument_id: str
    quantity: Decimal = _ZERO
    avg_entry_price: Decimal = _ZERO
    realized_pnl: Decimal = _ZERO
    unrealized_pnl: Decimal = _ZERO


@dataclass
class SimulatedPortfolioStateV1:
    equity: Decimal
    cash: Decimal
    positions: dict[str, SimulatedPositionV1] = field(default_factory=dict)
    cumulative_fees: Decimal = _ZERO
    cumulative_slippage: Decimal = _ZERO
    cumulative_funding: Decimal = _ZERO
    realized_pnl: Decimal = _ZERO
    unrealized_pnl: Decimal = _ZERO
    turnover_notional: Decimal = _ZERO
    fill_count: int = 0
    intended_action_count: int = 0
    peak_equity: Decimal = _ZERO
    max_drawdown: Decimal = _ZERO

    def to_dict(self) -> dict[str, Any]:
        return {
            "equity": str(self.equity),
            "cash": str(self.cash),
            "cumulative_fees": str(self.cumulative_fees),
            "cumulative_slippage": str(self.cumulative_slippage),
            "cumulative_funding": str(self.cumulative_funding),
            "realized_pnl": str(self.realized_pnl),
            "unrealized_pnl": str(self.unrealized_pnl),
            "turnover_notional": str(self.turnover_notional),
            "fill_count": self.fill_count,
            "intended_action_count": self.intended_action_count,
            "peak_equity": str(self.peak_equity),
            "max_drawdown": str(self.max_drawdown),
            "positions": {
                k: {
                    "instrument_id": v.instrument_id,
                    "quantity": str(v.quantity),
                    "avg_entry_price": str(v.avg_entry_price),
                    "realized_pnl": str(v.realized_pnl),
                    "unrealized_pnl": str(v.unrealized_pnl),
                }
                for k, v in sorted(self.positions.items())
            },
        }


@dataclass(frozen=True)
class SimulatedFillV1:
    instrument_id: str
    side: str  # BUY|SELL|FLAT
    quantity: Decimal
    mark_price: Decimal
    fill_price: Decimal
    fee: Decimal
    slippage_cost: Decimal
    notional: Decimal


@dataclass(frozen=True)
class EconomicMetricsSnapshotV1:
    fees: Decimal
    slippage: Decimal
    funding: Decimal
    turnover: Decimal
    exposure: Decimal
    drawdown: Decimal
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    equity: Decimal
    fill_count: int
    hit_rate: Decimal
    profit_factor: Decimal

    def to_dict(self) -> dict[str, Any]:
        return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in asdict(self).items()}


class SimulatedPortfolioEconomicsModelV1:
    """Canonical producer for simulated fill/fee/slippage/PnL/funding."""

    def __init__(
        self,
        params: PortfolioEconomicsModelParamsV1 | None = None,
        *,
        round_trip_ledger: SimulatedRoundTripLedgerCollectorV1 | None = None,
    ) -> None:
        self.params = params or PortfolioEconomicsModelParamsV1()
        self.round_trip_ledger = round_trip_ledger
        if self.params.max_leverage <= 0:
            raise PortfolioEconomicsModelError("MAX_LEVERAGE_MUST_BE_POSITIVE")
        if self.params.initial_equity <= 0:
            raise PortfolioEconomicsModelError("INITIAL_EQUITY_MUST_BE_POSITIVE")
        self.state = SimulatedPortfolioStateV1(
            equity=self.params.initial_equity,
            cash=self.params.initial_equity,
            peak_equity=self.params.initial_equity,
        )
        self._wins = 0
        self._losses = 0
        self._gross_profit = _ZERO
        self._gross_loss = _ZERO
        self._entry_count = 0
        self._completed_trade_count = 0
        self._winning_completed_trades = 0
        self._losing_completed_trades = 0
        self._lifecycle_open = False
        self._lifecycle_leg_pnl = _ZERO
        self._lifecycle_fees = _ZERO
        self._lifecycle_slippage = _ZERO
        self._lifecycle_funding = _ZERO
        self._last_observability_context: SimulatedEconomicsObservabilityContextV1 | None = None
        self._last_mark_price: Decimal = _ZERO

    @property
    def entry_count(self) -> int:
        return self._entry_count

    @property
    def completed_trade_count(self) -> int:
        return self._completed_trade_count

    @property
    def winning_completed_trades(self) -> int:
        return self._winning_completed_trades

    @property
    def losing_completed_trades(self) -> int:
        return self._losing_completed_trades

    @property
    def realized_leg_count(self) -> int:
        return self._wins + self._losses

    @property
    def win_leg_count(self) -> int:
        return self._wins

    @property
    def loss_leg_count(self) -> int:
        return self._losses

    @property
    def model_id(self) -> str:
        return PORTFOLIO_ECONOMICS_MODEL_ID

    @property
    def model_version(self) -> str:
        return PORTFOLIO_ECONOMICS_MODEL_VERSION

    def model_digest(self) -> str:
        return self.params.digest()

    def apply_intended_action(
        self,
        *,
        instrument_id: str,
        side: str,
        quantity: Decimal,
        mark_price: Decimal,
        observability_context: SimulatedEconomicsObservabilityContextV1 | None = None,
        book_fill_price: Decimal | None = None,
        slot4_book_fee: bool = False,
        slot4_book_notional: Decimal | None = None,
    ) -> Optional[SimulatedFillV1]:
        """Apply a simulated intended action. Never emits broker writes."""
        if book_fill_price is not None and (
            not book_fill_price.is_finite() or book_fill_price <= 0
        ):
            raise PortfolioEconomicsModelError("BOOK_FILL_PRICE_MUST_BE_FINITE_AND_POSITIVE")
        if slot4_book_notional is not None and (
            not slot4_book_fee
            or book_fill_price is None
            or not slot4_book_notional.is_finite()
            or slot4_book_notional <= 0
            or quantity <= 0
            or slot4_book_notional / quantity != book_fill_price
        ):
            raise PortfolioEconomicsModelError("SLOT4_BOOK_NOTIONAL_MISMATCH")
        self._last_observability_context = observability_context
        self._last_mark_price = mark_price
        side_u = str(side or "").strip().upper()
        if side_u in {"", "HOLD", "NONE", "FLAT"}:
            self.state.intended_action_count += 1
            self._mark_to_market(instrument_id=instrument_id, mark_price=mark_price)
            self._update_equity_drawdown()
            return None
        if side_u not in {"BUY", "SELL"}:
            raise PortfolioEconomicsModelError(f"INVALID_SIDE:{side_u}")
        if quantity <= 0:
            raise PortfolioEconomicsModelError("QUANTITY_MUST_BE_POSITIVE")
        if mark_price <= 0:
            raise PortfolioEconomicsModelError("MARK_PRICE_MUST_BE_POSITIVE")

        if book_fill_price is None:
            slip_mult = self.params.slippage_bps / Decimal("10000")
            fill_price = mark_price * (1 + slip_mult if side_u == "BUY" else 1 - slip_mult)
            slippage_cost = (fill_price - mark_price).copy_abs() * quantity
        else:
            fill_price = book_fill_price
            adverse_move = fill_price - mark_price if side_u == "BUY" else mark_price - fill_price
            slippage_cost = max(_ZERO, adverse_move) * quantity
        notional = (quantity * fill_price).copy_abs()
        if slot4_book_notional is not None:
            # For a recurring average, multiplying the displayed price back
            # by the quantity need not reproduce the sum of the book levels.
            if notional != slot4_book_notional:
                notional = slot4_book_notional
            adverse = (
                notional - quantity * mark_price
                if side_u == "BUY"
                else quantity * mark_price - notional
            )
            exact_slippage = max(_ZERO, adverse)
            if slippage_cost != exact_slippage:
                slippage_cost = exact_slippage
        fee = notional * (self.params.fee_rate_bps / Decimal("10000"))
        if slot4_book_fee:
            if book_fill_price is None:
                raise PortfolioEconomicsModelError("SLOT4_BOOK_PRICE_REQUIRED")
            fee = fee.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_EVEN)
        fill = SimulatedFillV1(
            instrument_id=instrument_id,
            side=side_u,
            quantity=quantity,
            mark_price=mark_price,
            fill_price=fill_price,
            fee=fee,
            slippage_cost=slippage_cost,
            notional=notional,
        )
        self._apply_fill(fill, fee=fee, slippage_cost=slippage_cost, notional=notional)
        self.state.intended_action_count += 1
        self.state.fill_count += 1
        self.state.cumulative_fees += fee
        self.state.cumulative_slippage += slippage_cost
        self.state.turnover_notional += notional
        self._apply_funding(instrument_id=instrument_id, mark_price=mark_price)
        self._mark_to_market(instrument_id=instrument_id, mark_price=mark_price)
        self._update_equity_drawdown()
        return fill

    def economic_metrics(self) -> EconomicMetricsSnapshotV1:
        exposure = sum(
            (p.quantity * p.avg_entry_price).copy_abs() for p in self.state.positions.values()
        )
        hit_rate = (
            Decimal(self._wins) / Decimal(self._wins + self._losses)
            if (self._wins + self._losses) > 0
            else _ZERO
        )
        profit_factor = (
            self._gross_profit / self._gross_loss if self._gross_loss > 0 else Decimal("0")
        )
        return EconomicMetricsSnapshotV1(
            fees=self.state.cumulative_fees,
            slippage=self.state.cumulative_slippage,
            funding=self.state.cumulative_funding,
            turnover=self.state.turnover_notional,
            exposure=exposure,
            drawdown=self.state.max_drawdown,
            realized_pnl=self.state.realized_pnl,
            unrealized_pnl=self.state.unrealized_pnl,
            equity=self.state.equity,
            fill_count=self.state.fill_count,
            hit_rate=hit_rate,
            profit_factor=profit_factor,
        )

    def snapshot(self) -> Mapping[str, Any]:
        return {
            "model_id": self.model_id,
            "model_version": self.model_version,
            "model_digest": self.model_digest(),
            "params": {
                "fee_rate_bps": str(self.params.fee_rate_bps),
                "slippage_bps": str(self.params.slippage_bps),
                "funding_rate_per_interval": str(self.params.funding_rate_per_interval),
                "initial_equity": str(self.params.initial_equity),
                **(
                    {"linear_futures_collateral": True}
                    if self.params.linear_futures_collateral
                    else {}
                ),
                "max_leverage": str(self.params.max_leverage),
            },
            "state": self.state.to_dict(),
            "economic_metrics": self.economic_metrics().to_dict(),
            "broker_writes": False,
            "orders_submitted": False,
        }

    def _has_exposure(self) -> bool:
        return any(p.quantity != 0 for p in self.state.positions.values())

    def _open_lifecycle(self) -> None:
        if self._lifecycle_open:
            return
        self._lifecycle_open = True
        self._lifecycle_leg_pnl = _ZERO
        self._lifecycle_fees = _ZERO
        self._lifecycle_slippage = _ZERO
        self._lifecycle_funding = _ZERO
        self._entry_count += 1

    def _complete_lifecycle(self, *, exit_price: Decimal | None = None) -> None:
        if not self._lifecycle_open:
            return
        economic = self._lifecycle_leg_pnl - self._lifecycle_fees - self._lifecycle_slippage
        if self.round_trip_ledger is not None:
            self.round_trip_ledger.on_lifecycle_complete(
                context=self._last_observability_context,
                exit_price=exit_price if exit_price is not None else self._last_mark_price,
                lifecycle_leg_pnl=self._lifecycle_leg_pnl,
                lifecycle_fees=self._lifecycle_fees,
                lifecycle_slippage=self._lifecycle_slippage,
                lifecycle_funding=self._lifecycle_funding,
            )
        self._completed_trade_count += 1
        if economic >= 0:
            self._winning_completed_trades += 1
        else:
            self._losing_completed_trades += 1
        self._lifecycle_open = False
        self._lifecycle_leg_pnl = _ZERO
        self._lifecycle_fees = _ZERO
        self._lifecycle_slippage = _ZERO
        self._lifecycle_funding = _ZERO

    def open_lifecycle_economics_v1(self) -> dict[str, str] | None:
        if not self._lifecycle_open:
            return None
        return {
            "gross_realized_pnl": str(self._lifecycle_leg_pnl),
            "fees": str(self._lifecycle_fees),
            "slippage": str(self._lifecycle_slippage),
            "funding": str(self._lifecycle_funding),
        }

    def _reconcile_lifecycle_after_fill(self, *, was_flat: bool, fill: SimulatedFillV1) -> None:
        is_flat = not self._has_exposure()
        if was_flat and not is_flat:
            self._open_lifecycle()
            self._lifecycle_fees += fill.fee
            self._lifecycle_slippage += fill.slippage_cost
            if self.round_trip_ledger is not None:
                pos = self.state.positions.get(fill.instrument_id)
                abs_q = pos.quantity.copy_abs() if pos else fill.quantity
                direction = "LONG" if pos and pos.quantity > 0 else "SHORT"
                self.round_trip_ledger.on_lifecycle_open(
                    context=self._last_observability_context,
                    entry_price=fill.fill_price,
                    abs_quantity=abs_q,
                    direction=direction,
                )
                self.round_trip_ledger.on_lifecycle_fill(
                    abs_quantity=abs_q,
                    lifecycle_leg_pnl_delta=_ZERO,
                    lifecycle_fees_delta=fill.fee,
                    lifecycle_slippage_delta=fill.slippage_cost,
                )
        elif not was_flat and is_flat:
            self._lifecycle_fees += fill.fee
            self._lifecycle_slippage += fill.slippage_cost
            self._complete_lifecycle(exit_price=fill.fill_price)
        elif self._lifecycle_open:
            self._lifecycle_fees += fill.fee
            self._lifecycle_slippage += fill.slippage_cost
            if self.round_trip_ledger is not None:
                pos = self.state.positions.get(fill.instrument_id)
                abs_q = pos.quantity.copy_abs() if pos and pos.quantity != 0 else _ZERO
                self.round_trip_ledger.on_lifecycle_fill(
                    abs_quantity=abs_q,
                    lifecycle_leg_pnl_delta=_ZERO,
                    lifecycle_fees_delta=fill.fee,
                    lifecycle_slippage_delta=fill.slippage_cost,
                )

    def _split_fill_for_reversal_v1(
        self, fill: SimulatedFillV1, *, old_qty: Decimal
    ) -> tuple[SimulatedFillV1, SimulatedFillV1] | None:
        signed_qty = fill.quantity if fill.side == "BUY" else -fill.quantity
        if old_qty == 0 or signed_qty == 0:
            return None
        if (old_qty > 0) == (signed_qty > 0):
            return None
        close_abs = old_qty.copy_abs()
        if fill.quantity <= close_abs:
            return None
        open_qty = fill.quantity - close_abs
        ratio_close = close_abs / fill.quantity
        ratio_open = open_qty / fill.quantity
        close_fill = SimulatedFillV1(
            instrument_id=fill.instrument_id,
            side=fill.side,
            quantity=close_abs,
            mark_price=fill.mark_price,
            fill_price=fill.fill_price,
            fee=fill.fee * ratio_close,
            slippage_cost=fill.slippage_cost * ratio_close,
            notional=fill.notional * ratio_close,
        )
        open_fill = SimulatedFillV1(
            instrument_id=fill.instrument_id,
            side=fill.side,
            quantity=open_qty,
            mark_price=fill.mark_price,
            fill_price=fill.fill_price,
            fee=fill.fee * ratio_open,
            slippage_cost=fill.slippage_cost * ratio_open,
            notional=fill.notional * ratio_open,
        )
        return close_fill, open_fill

    def _apply_fill(
        self,
        fill: SimulatedFillV1,
        *,
        fee: Decimal | None = None,
        slippage_cost: Decimal | None = None,
        notional: Decimal | None = None,
    ) -> None:
        pos = self.state.positions.get(fill.instrument_id) or SimulatedPositionV1(
            instrument_id=fill.instrument_id
        )
        split = self._split_fill_for_reversal_v1(fill, old_qty=pos.quantity)
        if split is not None:
            close_fill, open_fill = split
            self._apply_fill_once(close_fill)
            self._apply_fill_once(open_fill)
            return
        self._apply_fill_once(fill)

    def _apply_fill_once(self, fill: SimulatedFillV1) -> None:
        was_flat = not self._has_exposure()
        pos = self.state.positions.get(fill.instrument_id) or SimulatedPositionV1(
            instrument_id=fill.instrument_id
        )
        signed_qty = fill.quantity if fill.side == "BUY" else -fill.quantity
        new_qty = pos.quantity + signed_qty
        if (
            pos.quantity == 0
            or (pos.quantity > 0 and signed_qty > 0)
            or (pos.quantity < 0 and signed_qty < 0)
        ):
            total_cost = (
                pos.avg_entry_price * pos.quantity.copy_abs() + fill.fill_price * fill.quantity
            )
            pos.avg_entry_price = total_cost / new_qty.copy_abs() if new_qty != 0 else _ZERO
            pos.quantity = new_qty
        else:
            closed = min(pos.quantity.copy_abs(), fill.quantity)
            pnl = (
                (fill.fill_price - pos.avg_entry_price) * closed
                if pos.quantity > 0
                else (pos.avg_entry_price - fill.fill_price) * closed
            )
            pos.realized_pnl += pnl
            self.state.realized_pnl += pnl
            if self.params.linear_futures_collateral:
                self.state.cash += pnl
            if pnl >= 0:
                self._wins += 1
                self._gross_profit += pnl
            else:
                self._losses += 1
                self._gross_loss += pnl.copy_abs()
            if self._lifecycle_open:
                self._lifecycle_leg_pnl += pnl
                if self.round_trip_ledger is not None:
                    pos_after = new_qty
                    abs_q = pos_after.copy_abs() if pos_after != 0 else _ZERO
                    self.round_trip_ledger.on_lifecycle_fill(
                        abs_quantity=abs_q,
                        lifecycle_leg_pnl_delta=pnl,
                        lifecycle_fees_delta=_ZERO,
                        lifecycle_slippage_delta=_ZERO,
                    )
            pos.quantity = new_qty
            if pos.quantity == 0:
                pos.avg_entry_price = _ZERO
                if self.params.linear_futures_collateral:
                    pos.unrealized_pnl = _ZERO
        self.state.cash -= fill.fee
        if not self.params.linear_futures_collateral:
            self.state.cash += fill.notional if fill.side == "SELL" else -fill.notional
        self.state.positions[fill.instrument_id] = pos
        self._reconcile_lifecycle_after_fill(was_flat=was_flat, fill=fill)

    def _apply_funding(self, *, instrument_id: str, mark_price: Decimal) -> None:
        pos = self.state.positions.get(instrument_id)
        if pos is None or pos.quantity == 0:
            return
        notional = pos.quantity.copy_abs() * mark_price
        funding = notional * self.params.funding_rate_per_interval
        # Longs pay positive funding by convention here.
        signed = funding if pos.quantity > 0 else -funding
        self.state.cumulative_funding += signed
        self.state.cash -= signed
        if self._lifecycle_open:
            self._lifecycle_funding += signed
            if self.round_trip_ledger is not None:
                self.round_trip_ledger.on_lifecycle_funding(funding_delta=signed)

    def _mark_to_market(self, *, instrument_id: str, mark_price: Decimal) -> None:
        pos = self.state.positions.get(instrument_id)
        if pos is not None and pos.quantity != 0 and mark_price > 0:
            if pos.quantity > 0:
                pos.unrealized_pnl = pos.quantity * (mark_price - pos.avg_entry_price)
            else:
                pos.unrealized_pnl = (-pos.quantity) * (pos.avg_entry_price - mark_price)
        self.state.unrealized_pnl = sum(
            (p.unrealized_pnl for p in self.state.positions.values()),
            _ZERO,
        )

    def _update_equity_drawdown(self) -> None:
        self.state.equity = self.state.cash + self.state.unrealized_pnl
        if self.state.equity > self.state.peak_equity:
            self.state.peak_equity = self.state.equity
        dd = (
            (self.state.peak_equity - self.state.equity) / self.state.peak_equity
            if self.state.peak_equity > 0
            else _ZERO
        )
        if dd > self.state.max_drawdown:
            self.state.max_drawdown = dd
