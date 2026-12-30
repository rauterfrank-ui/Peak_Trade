"""Private, forward-only Paper accounting. No I13 ledger or statement builder."""

from dataclasses import replace
from decimal import Context, Decimal as D, localcontext

from src.experiments import double_play_full_cycle_v1 as cycle
from src.experiments.double_play_portfolio_v1 import digest, number

paper = cycle.paper


def require(ok, reason):
    if not ok:
        raise ValueError("S4_ACCOUNT_" + reason)


def debit(book, delta):
    """Return a new remaining book for this arm, after a confirmed full fill."""
    side = "asks" if delta > 0 else "bids"
    remaining = abs(delta)
    levels = []
    for price, size in getattr(book, side):
        used = min(remaining, size)
        remaining -= used
        if used < size:
            levels.append((price, size - used))
    require(remaining == 0, "DEPTH")
    return replace(book, **{side: tuple(levels)})


class Wallet:
    def __init__(self, contract, amount):
        self.initial = number(amount)
        self.account = paper.paths.pc.ProductiveFuturesAccountingSessionV1(contract, self.initial)
        self.booked = D(0)

    def advance(self, key, path, quote, order, terms, previous, book, final):
        account = self.account
        c = account.contract
        old = paper.paths.signed(account)
        before = paper.snapshot(account)
        market = dict(quote, decision=order["decision"], position=str(old))
        point = cycle.market(market, terms, c, previous)
        point = replace(point, book=book, source=digest([path, key, market, order]))
        target = number(order["target"])
        delta = target - old
        require(
            not target % c.min_qty
            and (not final or not target)
            and (not delta or old * target <= 0),
            "POSITION",
        )
        pnl = old * c.contract_size * (point.mark - account.last_mark) if old else D(0)
        funding = D(0)
        if quote["funding"] is not None:
            funding = D(paper.settle(account, quote["funding"], point.stamp))
        account.mark_to_market(point.mark)
        fill = None
        demand = {}
        impact = fees = D(0)
        if delta:
            rest = debit(book, delta)
            account, fill = paper.execute(account, point, target)
            require(fill["status"] == "FILLED", "FILL")
            book = rest
            demand[c.symbol + "/" + fill["fill"]["side"]] = str(abs(delta))
            fees = number(fill["fill"]["fee"])
            impact = (number(fill["fill"]["notional"]) - abs(delta) * point.unit * point.mark) * (
                1 if delta > 0 else -1
            )
            self.booked = abs(target) * point.unit * point.mark * c.initial_margin_rate
        self.account = account
        after = paper.snapshot(account)
        equity = number(after["equity"])
        require(
            equity == number(before["equity"]) + pnl - impact - fees + funding
            and equity > 0
            and paper.paths.signed(account) == target,
            "BALANCE",
        )
        parts = order["allowance"]
        require(
            set(parts) == {"closing_fee", "closing_slippage", "funding"}
            and all(number(v) >= 0 for v in parts.values()),
            "RESERVES",
        )
        reserve = sum(map(number, parts.values()))
        held = self.booked + reserve
        loss = D(0)
        if target:
            stop = number(order["stop"])
            loss = target * c.contract_size * (point.mark - stop) + reserve
            require(stop > 0 and not stop % c.tick_size and loss > reserve, "STOP")
        else:
            require(order["stop"] is None and not held and not number(after["margin"]), "FLAT")
        require(max(loss, held, number(after["margin"]) + reserve) <= equity, "BUDGET")
        component = dict(
            account=after,
            booked_margin=str(self.booked),
            allowance_parts=parts,
            held=str(held),
            loss=str(loss),
            decision=point.decision,
            demand=demand,
            execution=fill,
        )
        audit = dict(
            before=before,
            position=str(target),
            mark_pnl=str(pnl),
            funding=str(funding),
            impact=str(impact),
            fees=str(fees),
            component=digest(component),
        )
        return component, audit, book


def reconcile(profile, contract, plan, tape, guard):
    """Derive three journals from the original quotes, never from expected balances."""
    with localcontext(Context()):
        keys = profile["priority"]
        accounts = {
            skip: {k: Wallet(contract, plan["allocation"][k]) for k in keys if k != skip}
            for skip in ["all", *keys]
        }
        symbol = contract.symbol
        due = plan["funding_due"][symbol]
        previous = paper.ns(plan["issued"])
        require(len(tape) == plan["count"] and plan["profile"] == digest(profile), "PROFILE")
        points = []
        audit = []
        for i, row in enumerate(tape):
            guard()
            at = plan["start"] + i * plan["stride"]
            q = row["quotes"][symbol]
            require(
                set(row["quotes"]) == {symbol}
                and q["symbol"] == symbol
                and q["known"] == q["at"] == at
                and set(row["orders"]) == set(keys)
                and all(row[k] == plan[k] for k in ("pool", "currency", "session", "data"))
                and all(
                    previous < paper.ns(q[k]) <= paper.ns(at) for k in ("mark_time", "book_time")
                ),
                "FRAME",
            )
            f = q["funding"]
            if f is not None:
                require(previous < paper.ns(due) == paper.ns(f["event"]) <= paper.ns(at), "EVENT")
                due = f["next"]
            require(due > at, "FUNDING")
            terms = dict(session=plan["session"], taker=profile["taker"][symbol], funding_due=due)
            raw = paper.PaperBookV1.from_okx_v1(
                q["book"], tick=contract.tick_size, lot=contract.min_qty
            )
            market = digest(row["quotes"])
            depth = {
                symbol + "/BUY": str(sum(v for _, v in raw.asks)),
                symbol + "/SELL": str(sum(v for _, v in raw.bids)),
            }
            arms = {}
            journal = {}
            for arm, wallets in accounts.items():
                path = [plan["session"], at, market, arm]
                available = raw
                parts = {}
                journal[arm] = {}
                net = reserved = loss = D(0)
                for key, wallet in wallets.items():
                    order = row["orders"][key]
                    require(
                        order["known"] == at
                        and order["experiment"] == plan["identities"][key]["identity_digest"],
                        "IDENTITY",
                    )
                    item, line, available = wallet.advance(
                        key, path, q, order, terms, previous, available, i == len(tape) - 1
                    )
                    parts[key] = item
                    journal[arm][key] = line
                    net += number(item["account"]["equity"]) - wallet.initial
                    loss += number(item["loss"])
                    reserved += number(item["held"])
                # Omitted capital is never redistributed to the remaining member.
                equity = number(plan["initial"]) + net
                require(reserved <= equity, "TOTAL")
                arms[arm] = dict(
                    equity=str(equity),
                    reserved=str(reserved),
                    free=str(equity - reserved),
                    loss=str(loss),
                    components=parts,
                )
            points.append(dict(at=at, market=market, depth=depth, arms=arms))
            audit.append(dict(at=at, market=market, arms=journal))
            previous = paper.ns(at)
        return dict(
            account=plan["pool"],
            currency=plan["currency"],
            session=plan["session"],
            plan=digest(plan),
            closed_at=points[-1]["at"],
            points=points,
        ), audit
