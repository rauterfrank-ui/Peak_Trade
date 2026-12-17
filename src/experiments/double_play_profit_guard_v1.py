"""31a. Causal, episode-local Paper profit protection. No order or host authority."""

from dataclasses import dataclass
from decimal import Decimal as D
from statistics import median

from src.experiments import double_play_paths_v1 as paths
from src.experiments import double_play_scope_probe_v1 as scope
from src.experiments.double_play_comparison_lock_v1 import digest, sealed, read


def require(ok, reason):
    if not ok:
        raise ValueError("PROFIT_GUARD_" + reason)


@dataclass(frozen=True)
class Observation:
    binding: str
    episode: str
    decision: str
    known_ns: int
    side: str
    cash_d: D
    net: D
    counter_d: D
    close_cash: D
    consumer: str

    def __post_init__(self):
        require(
            self.consumer
            and self.binding
            and self.episode
            and self.decision
            and self.side in ("long", "short")
            and type(self.known_ns) is int
            and self.known_ns > 0
            and all(
                isinstance(v, D) and v.is_finite()
                for v in (self.cash_d, self.net, self.counter_d, self.close_cash)
            )
            and self.cash_d > 0
            and self.net > 0
            and 0 <= self.counter_d < 1
            and (self.close_cash > 0 if self.side == "long" else self.close_cash < 0),
            "OBSERVATION",
        )

    def record(self):
        return {k: str(v) if isinstance(v, D) else v for k, v in vars(self).items()}


@dataclass(frozen=True)
class Finished:
    points: tuple[Observation, ...]
    confirmed_ns: int
    final_cash: D
    confirmation: str

    def __post_init__(self):
        require(
            self.points
            and self.confirmation
            and type(self.confirmed_ns) is int
            and self.final_cash.is_finite(),
            "END",
        )
        first = self.points[0]
        require(
            first.close_cash * self.final_cash > 0
            and len({p.decision for p in self.points}) == len(self.points)
            and all(
                (p.binding, p.episode, p.side) == (first.binding, first.episode, first.side)
                for p in self.points
            )
            and all(a.known_ns < b.known_ns for a, b in zip(self.points, self.points[1:]))
            and self.points[-1].known_ns < self.confirmed_ns,
            "CHAIN",
        )


def forecast(current, history):
    """Match one earlier point per confirmed episode on counter and net in units of D."""
    matched = []
    seen = set()
    for episode in history:
        if episode.confirmed_ns >= current.known_ns:
            continue
        first = episode.points[0]
        if (first.binding, first.side) != (current.binding, current.side):
            continue
        require(
            first.episode != current.episode
            and first.episode not in seen
            and all(x.decision != current.decision for x in episode.points),
            "DUPLICATE",
        )
        seen.add(first.episode)

        def distance(p):
            return abs(p.counter_d - current.counter_d) + abs(
                p.net / p.cash_d - current.net / current.cash_d
            )

        point = min(episode.points, key=lambda p: (distance(p), p.known_ns))
        extra = (episode.final_cash - point.close_cash) / point.cash_d * current.cash_d
        matched.append(
            dict(
                episode=point.episode,
                decision=point.decision,
                confirmation=episode.confirmation,
                known_ns=episode.confirmed_ns,
                distance=str(distance(point)),
                hold_extra=str(extra),
            )
        )
    matched.sort(key=lambda x: (x["known_ns"], x["episode"]))
    values = [D(x["hold_extra"]) for x in matched]
    n = len(values)
    result = dict(
        source=current.record(),
        matches=matched,
        n=n,
        expected_hold_extra=None,
        worst_for_close=None,
        status="NO_HISTORY",
        protect=False,
    )
    if n:
        total = sum(values, D(0))
        result.update(
            expected_hold_extra=str(total / n),
            median_hold_extra=str(median(values)),
            status="ONE_EPISODE",
        )
        if n > 1:
            # Largest mean after removing any single episode.
            upper = (total - min(values)) / (n - 1)
            protect = total < 0 and upper < 0
            result.update(
                worst_for_close=str(upper),
                protect=protect,
                status="PROTECT" if protect else "HOLD_FAVORED" if total > 0 else "INCONCLUSIVE",
            )
    return sealed(result)


def decide(data, policy, frozen, *, anchor, observation):
    """Preserve native exits and consume only an independently frozen, matching signal."""
    before = scope.decide(data, policy)
    if before.decision_outcome.value != "hold":
        return before
    verdict = read(frozen, anchor)
    require(
        verdict["source"] == observation.record()
        and data.existing_position_side.value == observation.side
        and before.input_digest == observation.consumer
        and not data.venue_flat
        and not data.profit_protection_signal.triggered,
        "BINDING",
    )
    if not verdict["protect"]:
        return before
    proposal = scope.change(
        data, "profit_protection_signal", scope.ee.PolicySignalV0(True, "individual_profit_guard")
    )
    result = scope.decide(proposal, policy)
    require(
        result.decision_outcome.value == "exit"
        and "profit_protection_exit" in result.reason_codes
        and before.input_digest != result.input_digest,
        "POLICY",
    )
    return result


def quote(account, point, *, entry, fee_rate):
    """Entry part of the actual fee at pooled VWAP. Never charge the reversal twice."""
    position = paths.signed(account)
    require(
        position == point.old == D(entry["target"])
        and position
        and account.contract.contract_size == point.unit
        and point.unit > 0
        and point.fee == fee_rate
        and 0 <= fee_rate < 1
        and point.mark > 0
        and D(entry["price"]) == account.position.entry_price > 0
        and D(entry["qty"]) >= abs(position)
        and D(entry["fee"]) == D(entry["notional"]) * fee_rate
        and account.portfolio_state().funding_pnl == D(entry["funding"]) == 0,
        "ACCOUNT",
    )
    q = scope.close_quote(point.book, position, point.unit, account.position.entry_price, fee_rate)
    if q["status"] != "BOOK_ONLY":
        return q
    opening_fee = D(entry["fee"]) * abs(position) / D(entry["qty"])
    closing_fee = D(q["turnover"]) * fee_rate
    net = D(q["gross"]) - opening_fee - closing_fee
    cash = D(q["turnover"]) * (1 if position > 0 else -1) - closing_fee
    return dict(
        quote=q,
        net=str(net),
        opening_fee=str(opening_fee),
        closing_fee=str(closing_fee),
        cash=str(cash),
        status="POSITIVE" if net > 0 else "NOT_POSITIVE",
    )


def simulate(account, point, binding, at, quote_now, *, entry):
    require(
        binding["native"] == account.contract.symbol
        and at == point.stamp
        and quote_now == quote(account, point, entry=entry, fee_rate=D(binding["fee"])),
        "REPRICE",
    )
    require(
        quote_now["status"] == "POSITIVE"
        and D(quote_now["net"]) > 0
        and paths.signed(account) == point.old
        and point.old
        and not point.switched,
        "CLOSE",
    )
    opening = account.position.entry_price
    original = account.to_durable_dict()
    value = paths.liquidate(account, point, binding, at)
    require(value is not None, "DEPTH")
    trial, proof = value
    f = proof["fill"]
    require(
        f["reduce_only"]
        and D(f["quantity"]) == abs(point.old)
        and D(f["notional"]) == D(quote_now["quote"]["turnover"])
        and D(f["fee"]) == D(quote_now["closing_fee"])
        and f["side"] == quote_now["quote"]["side"]
        and account.to_durable_dict() == original
        and not paths.signed(trial)
        and trial.risk_state().initial_margin_required == 0,
        "CONFIRMATION",
    )
    gross = point.old * point.unit * (D(f["fill_price"]) - opening)
    require(gross - D(quote_now["opening_fee"]) - D(f["fee"]) > 0, "ROUNDING")
    return proof


def settle(signal, final_cash, confirmed_ns, receipt):
    """Attach subsequent evidence only after the estimate and action are frozen."""
    row = signal["body"]
    require(
        final_cash.is_finite()
        and final_cash * D(row["source"]["close_cash"]) > 0
        and digest(row) == signal["sha256"]
        and confirmed_ns > row["source"]["known_ns"]
        and receipt,
        "SETTLEMENT",
    )
    actual = final_cash - D(row["source"]["close_cash"])
    expected = row["expected_hold_extra"]
    return dict(
        signal=signal["sha256"],
        confirmation=receipt,
        known_ns=confirmed_ns,
        hold_extra=str(actual),
        close_advantage=str(-actual),
        error=str(D(expected) - actual) if expected is not None else None,
    )
