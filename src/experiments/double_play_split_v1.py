"""I06. Replay separate reductions, capital receipts and new decisions on private ledgers."""

from copy import deepcopy
from decimal import Context, Decimal as D, localcontext

from src.experiments import double_play_full_cycle_v1 as cycle
from src.experiments import double_play_individual_economics_v1 as individual
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed
from src.experiments.double_play_shadow_signal_v1 import ns, number
from src.ops.productive_futures_accounting_runtime_binding_v1.accounting_engine_v1 import (
    validate_contract_metadata_v1,
)
from src.ops.wallclock_full_canonical_decision_to_simulated_economics_runtime_bridge_hardening_v2.idempotent_portfolio_v2 import (
    IdempotentPortfolioV2,
    PortfolioEconomicsModelParamsV1,
)

paths = cycle.paper.paths


def require(ok, reason):
    if not ok:
        raise ValueError("SPLIT_" + reason)


def paper_reduction(account, point, change, key):
    """Price only the old side. Never route a partial reduction through net reversal."""
    old = paths.signed(account)
    require(
        old == point.old
        and old * change < 0
        and abs(change) <= abs(old)
        and not change % account.contract.min_qty
        and point.unit == account.contract.contract_size
        and point.book_time <= point.observed <= point.stamp < point.deadline,
        "REDUCTION",
    )
    fill = paths.reduction(
        point, -change, dict(native=account.contract.symbol, receipt=key), point.stamp
    )
    require(fill and fill.reduce_only and fill.quantity == abs(change), "DEPTH")
    copy = type(account).from_durable_dict(account.to_durable_dict())
    applied = copy.apply_fill(fill)
    require(
        applied.ok
        and paths.signed(copy) == old + change
        and copy.fill_order == account.fill_order + [fill.fill_id]
        and copy.cumulative_fees == account.cumulative_fees + fill.fee,
        "PAPER_FILL",
    )
    return copy, fill.to_dict()


class Ledger:
    """One local quote currency. Shadow records base units, Paper records contracts."""

    def __init__(self, t, c):
        self.contract = c
        self.end = t["end"]
        self.mode = t["mode"]
        self.capital = number(t["capital"])
        self.fee = number(t["taker"])
        self.key = t["canonical_instrument"]
        if self.mode == "PAPER":
            self.account = paths.pc.ProductiveFuturesAccountingSessionV1(c, self.capital)
        else:
            # This variant prices every fill at the actual book. No second modeled slip.
            self.account = IdempotentPortfolioV2.from_params(
                PortfolioEconomicsModelParamsV1(
                    initial_equity=self.capital,
                    max_leverage=c.max_leverage,
                    linear_futures_collateral=True,
                    fee_rate_bps=self.fee * 10000,
                    slippage_bps=D(0),
                    funding_rate_per_interval=D(0),
                )
            )
        self.last_mark = None

    def snapshot(self):
        if self.mode == "PAPER":
            snap = cycle.paper.snapshot(self.account)
        else:
            s = self.account.model.state
            position = s.positions.get(self.key)
            base = position.quantity if position else D(0)
            notional = abs(base) * self.last_mark if base else D(0)
            # Analytical margin check from the supplied contract, not a released slot budget.
            margin = notional * self.contract.initial_margin_rate
            snap = dict(
                position=str(base / self.contract.contract_size),
                equity=str(s.equity),
                realized=str(s.realized_pnl),
                floating=str(s.unrealized_pnl),
                fees=str(s.cumulative_fees),
                funding=str(s.cumulative_funding),
                margin=str(margin),
                free=str(s.equity - margin),
                maintenance=str(notional * self.contract.maintenance_margin_rate),
                fills=s.fill_count,
            )
        require(
            number(snap["funding"]) == 0
            and number(snap["equity"])
            == self.capital
            + number(snap["realized"])
            + number(snap["floating"])
            - number(snap["fees"])
            and number(snap["free"]) == number(snap["equity"]) - number(snap["margin"]),
            "BALANCE",
        )
        return snap

    def mark(self, p):
        if self.mode == "PAPER":
            require(self.account.mark_to_market(p.mark).ok, "MARK")
        else:
            self.account.model.apply_intended_action(
                instrument_id=self.key, side="HOLD", quantity=D(0), mark_price=p.mark
            )
        self.last_mark = p.mark

    def apply(self, p, change, intent):
        """Fill on a copy. Accept increases only from zero."""
        before = self.snapshot()
        old = number(before["position"])
        require(
            p.old == old
            and change
            and not change % self.contract.min_qty
            and (not old or old * change < 0 and abs(change) <= abs(old)),
            "CROSS",
        )
        proof = paths.leg(p, change)
        require(proof, "DEPTH")
        qty = abs(change)
        base = qty * p.unit
        price = number(proof["turnover"]) / base
        after = deepcopy(self)
        if self.mode == "PAPER":
            if old:
                after.account, fill = paper_reduction(self.account, p, change, intent)
            else:
                after.account, result = cycle.paper.execute(self.account, p, change)
                if result["status"] != "FILLED":
                    return None
                fill = result["fill"]
            require(
                fill["reduce_only"] == bool(old)
                and number(fill["quantity"]) == qty
                and number(fill["notional"]) == number(proof["turnover"])
                and number(fill["fill_price"]) == price
                and number(fill["fee"]) == number(proof["fee"]),
                "PAPER",
            )
            fid = fill["fill_id"]
        else:
            fid = digest([intent, proof])
            fill = after.account.apply_intended_action(
                instrument_id=self.key,
                side=proof["side"],
                quantity=base,
                mark_price=p.mark,
                intent_id=intent,
                fill_id=fid,
                book_fill_price=price,
            )
            require(
                fill
                and fill.quantity == base
                and fill.notional == number(proof["turnover"])
                and fill.fee == number(proof["fee"])
                and fid in after.account.applied_fill_ids,
                "SHADOW",
            )
        snap = after.snapshot()
        require(
            number(snap["position"]) == old + change
            and snap["fills"] == before["fills"] + 1
            and number(snap["fees"]) == number(before["fees"]) + number(proof["fee"]),
            "FILL",
        )
        receipt = dict(
            fill_id=fid,
            reduce_only=bool(old),
            contracts=str(qty),
            base=str(base),
            price=str(price),
            book=proof,
        )
        return after, receipt


def _entry(e, ledger, parent, p, prior):
    if not e.get("reviews"):
        return None
    choice = cycle.review(e, ledger, parent, p)
    if not choice:
        return None
    net, target, stop, reserve = choice
    selected = e["reviews"]["LONG" if target > 0 else "SHORT"]
    # A previous exit is never the economic evidence for a new leg.
    if prior and prior * target >= 0:
        return None
    if not selected.get("estimate"):
        return None
    # Consume the sealed I05 estimate, including every required time grid.
    estimate = read(selected["estimate"], selected["evidence"])
    if estimate["status"] != "AWAIT_INDEPENDENT_TEST":
        return None
    identity = estimate["identity"]
    side = "BUY" if target > 0 else "SELL"
    require(
        estimate["authority"] == "NONE"
        and estimate["productive_entry_admitted"] is False
        and not estimate["training_allowed"]
        and not estimate["productive_apply_authorized"]
        and pin(estimate["source"])
        and estimate["decision"] == p.decision
        and identity["side"] == side
        and identity["native"] == ledger.contract.symbol
        and identity["instrument"] == ledger.key
        and identity["currency"] == ledger.contract.quote_currency
        and number(identity["unit"]) == p.unit
        and estimate["count"] > 1
        and (ledger.mode, identity["mode"], identity["lane"])
        in (
            ("PAPER", "PAPER", "LANE_2"),
            ("SHADOW", "RANKED_SHADOW", "LANE_1"),
            ("SHADOW", "SHADOW", "LANE_1"),
        ),
        "ESTIMATE",
    )
    duration = number(estimate["median_seconds"])
    lo = int(duration // 60)
    grids = [lo] if duration == lo * 60 else [lo, lo + 1]
    if lo < 1 or D(str(p.stamp)) + 60 * grids[-1] >= D(str(min(p.deadline, ledger.end))):
        return None
    opening, closing = paths.leg(p, target), paths.leg(p, -target)
    if not opening or not closing:
        return None
    value = []
    for minutes, measurement in zip(grids, estimate["measurements"], strict=True):
        if measurement["blockers"] or number(measurement["lowest_leave_one_out_net"]) <= 0:
            return None
        report = measurement["report"]
        b = read(report, report["sha256"])
        x = b["inputs"]
        require(
            b["side"] == side
            and b["horizon_minutes"] == minutes
            and b["margin_proxy_available"] is True
            and b["authority"] == "NONE"
            and b["productive_entry_admitted"] is False
            and ns(b["decision_unix"]) == ns(p.stamp) == ns(selected["known"])
            and ns(b["event"]) == ns(e["mark_time"])
            and ns(b["book_event"]) == ns(p.book_time)
            and x["sources"]["book"] == e["book_digest"]
            and x["sources"]["mark"] == e["mark_digest"]
            and x["mode"] == identity["mode"]
            and number(x["unit"]) == p.unit
            and number(x["fee"]) == p.fee
            and number(x["mark"]) == p.mark
            and number(b["quantity_contracts"]) == abs(target)
            and number(b["entry_turnover_quote"]) == number(opening["turnover"])
            and number(b["exit_proxy_quote"]) == number(closing["turnover"]),
            "CARD",
        )
        base = abs(target) * p.unit * p.mark
        sign = 1 if target > 0 else -1
        minimum_costs = (
            number(opening["fee"])
            + number(closing["fee"])
            + max(D(0), sign * (number(opening["turnover"]) - base))
            + max(D(0), sign * (base - number(closing["turnover"])))
        )
        costs = number(b["total_cost_quote"])
        components = b["costs_quote"]
        exit_allowance = sum(
            number(components[k])
            for k in ("exit_fee", "expected_exit_slippage", "expected_funding_cost")
        )
        require(
            number(components["entry_fee"]) == number(opening["fee"])
            and number(components["exit_fee"]) == number(closing["fee"])
            and number(components["expected_entry_slippage"])
            >= max(D(0), sign * (number(opening["turnover"]) - base))
            and number(components["expected_exit_slippage"])
            >= max(D(0), sign * (base - number(closing["turnover"])))
            and number(components["expected_funding_cost"]) == 0
            and number(components["entry_fee"])
            + number(components["expected_entry_slippage"])
            + exit_allowance
            == costs,
            "COSTS",
        )
        capital = min(number(b["capital_quote"]), number(ledger.snapshot()["free"]))
        stop_exposure = abs(target) * p.unit * stop
        stress = capital - abs(target) * p.unit * abs(stop - p.mark) - costs
        if (
            reserve < exit_allowance
            or max(base, number(opening["turnover"])) + costs > capital
            or stress <= stop_exposure * ledger.contract.maintenance_margin_rate
        ):
            return None
        require(
            costs >= minimum_costs and number(b["gross_quote"]) - costs == number(b["net_quote"]),
            "NET",
        )
        value.append(number(b["net_quote"]))
    require(net == min(value), "NET")
    return target, stop, reserve


def _profitable(p, episode, entry, history, event, parent, binding):
    """A positive close is necessary, never sufficient. Only confirmed older episodes vote."""
    leg = paths.leg(p, -p.old)
    if not leg:
        return None, dict(status="DEPTH", protect=False)
    cash = number(leg["net"])
    net = cash + number(entry["book"]["net"]) * (abs(p.old) / number(entry["contracts"]))
    if net <= 0:
        return None, dict(status="NOT_POSITIVE", net=str(net), protect=False)
    if event.get("distance") is None or event.get("counter") is None:
        return None, dict(status="UNMEASURED", net=str(net), protect=False)
    d, cm = number(event["distance"]), number(event["counter"])
    require(0 <= cm < d, "DISTANCE")
    obs = individual.guard.Observation(
        binding,
        episode,
        p.decision,
        ns(p.stamp),
        "long" if p.old > 0 else "short",
        d * p.unit * abs(p.old),
        net,
        cm / d,
        cash,
        digest([parent, event]),
    )
    forecast = individual.protection_signal(obs, history)
    return obs, forecast["body"]


class _Split:
    def __init__(self, t, c):
        validate_contract_metadata_v1(c)
        require(
            t["contract"] == digest(c.to_dict())
            and t["instrument"] == c.symbol
            and t["currency"] == c.quote_currency
            and pin(t["binding"])
            and t["canonical_instrument"]
            and t["session"]
            and t["role"] == "DEVELOPMENT"
            and type(t["slot"]) is int
            and (t["slot"], t["mode"]) in ((1, "SHADOW"), (2, "PAPER"))
            and number(t["capital"]) > 0
            and 0 <= number(t["taker"]) < 1
            and ns(t["start"]) < ns(t["end"]) <= ns(t["funding_due"]),
            "TERMS",
        )
        self.terms = t
        self.ledger = Ledger(t, c)
        self.head = digest(t)
        self.binding = self.head
        self.at = ns(t["start"])
        self.episode = self.entry = self.stop = self.pending = self.booked = None
        self.state = "INITIAL"
        self.reserve = self.prior = D(0)
        self.rows = []
        self.history = []
        self.points = []
        self.split = False
        self.must_close = False
        self.remainder = D(0)
        self.consumed = set()

    def decide(self, e):
        require(not self.pending and not self.booked, "PENDING")
        p = cycle.market(e, self.terms, self.ledger.contract, self.at)
        require(
            pin(e["book_digest"])
            and pin(e["mark_digest"])
            and ns(p.book_time) > self.at
            and ns(e["mark_time"]) > self.at
            and e["source"]
            == digest(
                {
                    key: e[key]
                    for key in (
                        "binding",
                        "instrument",
                        "book_digest",
                        "mark_digest",
                        "book",
                        "book_time",
                        "mark",
                        "mark_time",
                        "known",
                        "expires",
                    )
                }
            )
            and e["episode"] == self.episode
            and p.old == number(self.ledger.snapshot()["position"])
            and isinstance(p.decision, str)
            and p.decision.strip()
            and p.decision not in self.consumed,
            "INPUT",
        )
        self.consumed.add(p.decision)
        self.ledger.mark(p)
        snap = self.ledger.snapshot()
        forecast = None
        if p.old:
            require(
                e["kind"] == "EXIT"
                and e["exit"] in ("MANDATORY", "CLOSE", "REDUCE", "HOLD")
                and pin(e["evidence"]),
                "EXIT",
            )
            # The input is the outcome after neutralising the old profit signal.
            # Hard risk and adverse scope authorize reduction, not a full exit by default.
            classes = individual.guard.scope.ee.ExitClass
            valid = {
                "HOLD": (classes.NONE,),
                "REDUCE": (classes.HARD_RISK_EXIT, classes.ADVERSE_SCOPE_EXIT),
                "CLOSE": (classes.STRATEGY_INVALIDATION_EXIT, classes.REVERSAL_PREPARATION_EXIT),
                "MANDATORY": (
                    classes.SAFETY_EXIT,
                    classes.TIME_EXIT,
                    classes.STRATEGY_INVALIDATION_EXIT,
                ),
            }
            require(classes(e["cause"]) in valid[e["exit"]], "EXIT_CLASS")
            change = -p.old
            mandatory = (p.mark - self.stop) * p.old <= 0 or number(snap["equity"]) <= number(
                snap["maintenance"]
            )
            if mandatory or e["exit"] == "MANDATORY" or self.must_close:
                self.must_close = True
                reason = "MANDATORY"
            elif e["exit"] == "CLOSE":
                reason = "CLOSE"
            elif e["exit"] == "REDUCE":
                qty = number(e["reduce_contracts"])
                require(
                    0 < qty <= abs(p.old) and not qty % self.ledger.contract.min_qty, "REDUCE_SIZE"
                )
                change = -qty if p.old > 0 else qty
                reason = "RISK_REDUCTION"
            elif self.remainder:
                change = self.remainder
                reason = "FINISH_REDUCTION"
            elif e["covered"] is True:
                obs, forecast = _profitable(
                    p, self.episode, self.entry, self.history, e, self.head, self.binding
                )
                if obs:
                    self.points.append(obs)
                if not forecast["protect"]:
                    return dict(action="HOLD", forecast=forecast)
                reason = "INDIVIDUAL_PROTECTION"
            else:
                return dict(action="HOLD", reason="NO_COVERAGE")
            stop, reserve = self.stop, self.reserve
        else:
            require(e["kind"] == "REVIEW", "FLAT")
            choice = _entry(e, self.ledger, self.head, p, self.prior)
            if not choice:
                return dict(action="WAIT", reason="NO_INDEPENDENT_ENTRY")
            change, stop, reserve = choice
            reason = "NEW_DECISION"
        if p.old and reason in ("MANDATORY", "RISK_REDUCTION", "CLOSE"):
            self.remainder = change
        proof = paths.leg(p, change)
        if e["covered"] is not True or not proof:
            return dict(action="UNFILLED", reason=reason, block="COVERAGE_OR_DEPTH")
        intent = digest([self.head, e, proof])
        if not p.old:
            simulated = self.ledger.apply(p, change, intent)
            if not simulated or not affordable(simulated, change, stop, reserve):
                return dict(action="WAIT", reason="CAPITAL_OR_STOP")
        self.pending = (intent, p, change, stop, reserve)
        return dict(
            action="REDUCE_INTENT" if p.old else "ENTRY_INTENT",
            intent=intent,
            reduce_only=bool(p.old),
            reason=reason,
            quote=proof,
            forecast=forecast,
        )

    def confirm(self, e):
        require(self.pending and not self.booked and pin(e["evidence"]), "NO_INTENT")
        intent, p, change, stop, reserve = self.pending
        require(e["intent"] == intent, "INTENT")
        if e["status"] == "UNKNOWN":
            return dict(action="UNKNOWN", intent=intent)
        if e["status"] == "NO_FILL":
            self.pending = None
            return dict(action="NO_FILL", intent=intent)
        qty = number(e["contracts"])
        require(0 < qty <= abs(change) and not qty % self.ledger.contract.min_qty, "QUANTITY")
        partial = qty < abs(change)
        require(e["status"] == ("PARTIAL" if partial else "FULL"), "STATUS")
        executed = qty if change > 0 else -qty
        candidate = self.ledger.apply(p, executed, intent)
        require(
            candidate and (p.old or affordable(candidate, executed, stop, reserve)), "FILL_TERMS"
        )
        ledger, receipt = candidate
        require(
            e["side"] == receipt["book"]["side"]
            and number(e["amount"]) == number(receipt["book"]["turnover"])
            and number(e["fee"]) == number(receipt["book"]["fee"]),
            "ACK",
        )
        self.ledger = ledger
        self.booked = (receipt, p, executed, stop, reserve, change - executed)
        self.pending = None
        return dict(action="PARTIAL" if partial else "FULL", fill=receipt, intent=intent)

    def reconcile(self, e):
        require(self.booked and pin(e["evidence"]), "NO_BOOKING")
        fill, p, executed, stop, reserve, remaining = self.booked
        snap = self.ledger.snapshot()
        require(e["fill_id"] == fill["fill_id"], "FILL_ID")
        if e["status"] == "UNRECONCILED":
            return dict(action="UNRECONCILED")
        require(
            e["status"] == "MATCHED"
            and digest(e["account"]) == digest(snap)
            and number(snap["position"]) == p.old + executed,
            "READBACK",
        )
        self.booked = None
        if not p.old:
            require(number(snap["margin"]) > 0 and not self.episode, "OPEN")
            self.episode = fill["fill_id"]
            self.entry = fill
            self.stop, self.reserve = stop, reserve
            self.state = "OPEN"
            return dict(action="OPEN_PARTIAL" if remaining else "OPEN")
        self.remainder = remaining
        if p.old + executed:
            require(number(snap["position"]) * p.old > 0 and number(snap["margin"]) > 0, "PARTIAL")
            self.state = "RESIDUAL" if remaining else "OPEN"
            self.split = True
            return dict(action="REMAINDER" if remaining else "REDUCED")
        require(
            not number(snap["position"])
            and not number(snap["margin"])
            and not number(snap["floating"])
            and number(snap["equity"]) == number(snap["free"]),
            "NOT_FLAT",
        )
        if self.points and not self.split:
            self.history.append(
                individual.guard.Finished(
                    tuple(self.points), ns(e["at"]), number(fill["book"]["net"]), digest(e)
                )
            )
        self.points = []
        self.split = False
        self.must_close = False
        self.prior = p.old
        released = self.episode
        self.episode = self.entry = self.stop = None
        self.reserve = D(0)
        self.state = "BOUND_FLAT"
        return dict(action="CLOSED", local_release=released)

    def consume(self, e):
        require(
            e["binding"] == self.terms["binding"]
            and e["instrument"] == self.terms["instrument"]
            and e["parent"] == self.head
            and self.at < ns(e["at"]) < ns(self.terms["end"]),
            "CONTINUITY",
        )
        if e["kind"] == "CONFIRM":
            result = self.confirm(e)
        elif e["kind"] == "RECONCILE":
            result = self.reconcile(e)
        else:
            result = self.decide(e)
        state = "PENDING" if self.pending else "UNRECONCILED" if self.booked else self.state
        row = dict(
            parent=self.head,
            event=digest(e),
            state=state,
            episode=self.episode,
            at=e["at"],
            mandatory_outstanding=self.must_close,
            reduction_due=str(self.remainder) if not self.booked else None,
            stop=None if self.stop is None else str(self.stop),
            reserve=str(self.reserve),
            account=self.ledger.snapshot(),
            review_allowed=state in ("BOUND_FLAT", "INITIAL"),
            confirmed_history=len(self.history),
            **result,
        )
        self.rows.append(row)
        self.head = digest(row)
        self.at = ns(e["at"])

    def result(self):
        return dict(
            schema="double_play_split.v1",
            terms=self.terms,
            rows=self.rows,
            head=self.head,
            authority="NONE",
            external_capital_release=False,
            training_allowed=False,
            productive_apply_authorized=False,
        )


def affordable(candidate, target, stop, reserve):
    ledger, fill = candidate
    return (number(fill["price"]) - stop) * target > 0 and number(
        ledger.snapshot()["free"]
    ) >= reserve


def replay(tape, *, trusted, contract, checkpoint=None, trusted_checkpoint=None):
    """Recover from the original prefix. Only an identical delivery is idempotent."""
    with localcontext(Context()):
        data = read(tape, trusted)
        require((checkpoint is None) == (trusted_checkpoint is None), "CHECKPOINT")
        prefix = read(checkpoint, trusted_checkpoint) if checkpoint is not None else None
        engine = _Split(data["terms"], contract)
        seen = {}
        for e in data["events"]:
            key = e["id"]
            require(isinstance(key, str) and key.strip(), "ID")
            if key in seen:
                require(seen[key] == digest(e), "CONFLICT")
                continue
            seen[key] = digest(e)
            engine.consume(e)
            if prefix is not None and len(engine.rows) == len(prefix["rows"]):
                require(digest(prefix) == digest(engine.result()), "CHECKPOINT")
                prefix = None
        require(engine.rows and prefix is None, "PREFIX")
        return sealed(engine.result())
