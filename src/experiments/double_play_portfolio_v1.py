"""SL09. Offline accounting only. Never pool unrelated Paper histories."""

from datetime import datetime
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR
from itertools import combinations
from statistics import mean

from src.experiments.double_play_regime_v1 import digest, sealed


def require(ok, reason):
    if not ok:
        raise ValueError("PORTFOLIO_" + reason)


def margin(event, book, contract, session, prev):
    payload = {k: v for k, v in event.items() if k != "event_digest"}
    identity = {k: event[k] for k in ("model", "session", "selection", "fill")}
    require(
        digest(payload) == event["event_digest"]
        and digest(identity) == event["active_id"]
        and event["authority"] == "NONE"
        and event["session"] == session
        and event["model"] == event["lane"] + "_SIMULATED_INITIAL_MARGIN_AT_FILL_V1"
        and event["native"] == contract["symbol"]
        and event["currency"] == contract["quote_currency"]
        and event["sequence"] == book["n"] + 1
        and event["decision"] == book["decision"]
        and event["fill"] == book["fill"]
        and event["accounting_digest"] == book["accounting"]
        and D(event["effective_at"]) == D(str(book["time"])),
        "IDENTITY",
    )
    if prev is None:
        require(
            event["reason"] == "RESERVE"
            and event["sequence"] == 1
            and event["previous"] is None
            and event["prior_id"] is None
            and D(event["before"]) == 0,
            "OPEN",
        )
    else:
        require(
            event["reason"] == "REPLACE"
            and event["previous"] == prev["event_digest"]
            and event["prior_id"] == prev["active_id"]
            and event["before"] == prev["after"]
            and event["sequence"] == prev["sequence"] + 1
            and D(event["effective_at"]) > D(prev["effective_at"])
            and all(
                event[k] == prev[k] for k in ("session", "lane", "model", "selection", "instrument")
            ),
            "REPLACE",
        )
    exposure = abs(D(book["target"])) * D(contract["contract_size"]) * D(book["mark"])
    held = exposure * D(contract["initial_margin_rate"])
    equity = D(book["equity"])
    require(
        0 < held <= equity == D(event["equity"])
        and held == D(event["after"])
        and equity - held == D(event["free_at_fill"]),
        "MARGIN",
    )
    return dict(event=event, exposure=str(exposure), utilization=str(held / equity))


def liquidity(row, book, unit, currency, policy, tick):
    qty = D(book["qty"])
    side = "BUY" if D(book["change"]) > 0 else "SELL"
    depth = D(row["ask_contracts" if side == "BUY" else "bid_contracts"])
    adv = D(row["adv_" + currency.lower()])
    price = D(row["open_price_" + currency.lower()])
    require(
        row["side"] == side
        and 0 < qty == D(row["quantity_contracts"]) <= depth
        and row["risk_admitted"] is True
        and not row["reason_codes"]
        and row["book_event_unix"] <= book["time"]
        and row["adv_days"] == policy["days"]
        and adv > 0
        and price > 0
        and qty <= min(D(row["ask_contracts"]), D(row["bid_contracts"]))
        and 0 <= D(row["spread_bps"]) <= D(policy["spread"])
        and D(row["slippage_bps"]) <= D(policy["slippage"]),
        "LIQUIDITY",
    )
    mark = D(book["mark"])
    rounding = ROUND_CEILING if side == "BUY" else ROUND_FLOOR
    slip = max(D(0), (1 if side == "BUY" else -1) * (price - mark) / mark * 10000)
    require(
        price == (D(book["price"]) / tick).to_integral_value(rounding=rounding) * tick
        and slip == D(row["slippage_bps"]),
        "TICK",
    )
    participation = qty * unit * max(price, D(book["mark"])) / adv
    require(participation == D(row["adv_participation"]) <= D(policy["adv"]), "ADV")
    return dict(evidence=row, depth_fraction=str(qty / depth), adv_fraction=str(participation))


def reversal(turn, book, profile, policy):
    c = turn["costs"]
    unit = D(profile["contract"]["contract_size"])
    mark = D(book["mark"])
    ceiling = mark * (1 + D(policy["slippage"]) / 10000)
    reserve = (
        abs(D(turn["current"]))
        * unit
        * (mark * (D(policy["slippage"]) / 10000) + ceiling * D(profile["fee_rate"]))
    )
    cost = sum(
        D(c[k])
        for k in (
            "net_fee",
            "net_slippage",
            "exit_fee_allowance",
            "exit_slippage_allowance",
            "funding_allowance",
        )
    )
    equity = D(turn["equity_marked"])
    cap = D(c["target_notional_limit"])
    loss = D(c["loss_limit"])
    budget = profile["entry_budget"]
    initial = D(profile["allocation_fx"]) * D(profile["opening_allocation_usdc"])
    require(
        loss
        == min(
            D(budget["per_slot_test_loss_limit"]) * D(turn["fx"]) + min(0, equity - initial), equity
        )
        and cap == D(budget["per_entry_notional_limit"]) * D(turn["fx"]),
        "LIMIT",
    )
    base = abs(D(book["target"])) * unit
    remaining = min(cap, equity) - (base * max(mark, D(book["price"])) + cost)
    headroom = loss - (base * D(str(turn["distance"])) + cost)
    require(
        reserve == D(turn["old_reserve"])
        and cost == D(turn["cost_sum"])
        and min(cap, equity) - reserve == D(turn["usable"]) >= 0
        and loss - reserve == D(turn["risk"]) >= 0
        and remaining == D(turn["limit_left"]) >= 0
        and headroom == D(turn["loss_left"]) >= 0
        and turn["decision"] == book["decision"]
        and D(turn["target"]) == D(book["target"])
        and D(c["net_fee"]) == D(book["fee"])
        and D(turn["fx"]) > 0,
        "RISK",
    )
    return dict(
        costs=c,
        prior_exit_reserve=str(reserve),
        remaining_limit=str(remaining),
        remaining_loss=str(headroom),
        fx=turn["fx"],
        fx_source=turn["attempts"][-1]["inputs"]["usdc-index"],
    )


def account(session, opening, profile, first, plan, eight, measure, policy):
    name = session["session"]
    currency = session["currency"]
    contract = profile["contract"]
    budget = profile["entry_budget"]
    initial = D(profile["opening_allocation_usdc"]) * D(profile["allocation_fx"])
    (strategy,) = [
        x for x in opening["master_v2_inputs"]["strategy_registry"]["entries"] if not x["disabled"]
    ]
    require(
        name
        == measure["session"]
        == eight["session"]
        == opening["paper"]["episode"]["account_scope"]["account_identity"]
        and currency == contract["quote_currency"] == measure["currency"]
        and session["instrument"] == contract["symbol"] == measure["instrument"]
        and contract["contract_type"] == "linear"
        and budget["currency"] == "USDC"
        and initial == D(opening["paper"]["accounting"]["initial_equity"]) > 0
        and first["opening_plan_digest"] == digest(plan)
        and first["fill"] == session["opening"]["fill"] == plan["fill"],
        "ACCOUNT",
    )
    (event,) = [
        v for k, v in first.items() if k.startswith("paper_slot") and k.endswith("_capital_v1")
    ]
    require(event["plan_digest"] == digest(plan), "PLAN")
    bookings = []
    prior = None
    for book, turn in zip(measure["bookings"], [None, *eight["turns"]], strict=True):
        if turn:
            event = turn["capital"]
            order = turn["attempts"][-1]["liquidity"]
            risk = reversal(turn, book, profile, policy)
        else:
            order = plan["liquidity"]
            risk = dict(
                costs=opening["paper"]["costs"],
                fx=profile["allocation_fx"],
                fx_source=profile["allocation_fx_source"],
            )
        record = margin(event, book, contract, name, prior)
        check = liquidity(
            order, book, D(contract["contract_size"]), currency, policy, D(contract["tick_size"])
        )
        require(
            initial
            + D(book["gross_total"])
            + D(book["floating"])
            - D(book["fees_total"])
            + D(book["funding"])
            == D(book["equity"]),
            "EQUITY",
        )
        bookings.append(sealed(dict(**record, liquidity=check, risk=risk, booking=book)))
        prior = event
    samples = []
    idx = 0
    peak = initial
    last = 0
    for item in session["rows"]:
        row = item["body"]
        c = row["context"]
        current = bookings[idx]["body"]
        book = current["booking"]
        stamp = datetime.fromisoformat(c["decision_time"]).timestamp()
        sample = row["sampled_drawdown"]
        equity = D(sample["equity"])
        peak = max(peak, equity)
        require(
            digest(row) == item["sha256"]
            and book["time"] <= c["mark_time"] <= stamp
            and last < stamp
            and c["episode"] == book["episode_after"]
            and sample["source"] == book["accounting"]
            and peak == D(sample["high"])
            and (peak - equity) / peak == D(sample["fraction"])
            and (idx + 1 == len(bookings) or stamp <= bookings[idx + 1]["body"]["booking"]["time"]),
            "SAMPLE",
        )
        held = D(current["event"]["after"])
        samples.append(
            dict(
                decision=c["decision"],
                known=stamp,
                mark_time=c["mark_time"],
                source=item["sha256"],
                booking=idx,
                role=row["role"],
                market=c["market_regime"],
                equity=str(equity),
                held=str(held),
                excess=str(equity - held),
                utilization=str(held / equity) if equity > 0 else None,
                net_since_open=str(equity - initial),
                drawdown=sample["fraction"],
            )
        )
        last = stamp
        if row["execution"]:
            idx += 1
            require(
                bookings[idx]["body"]["event"]["fill"] == row["execution"]["fill"]["fill_id"],
                "TURN",
            )
    require(idx + 1 == len(bookings) and samples[-1]["role"] == "HOLD_OPEN", "TAIL")
    return dict(
        session=name,
        currency=currency,
        instrument=contract["symbol"],
        opening_strategy=strategy,
        attribution="INITIAL_SELECTION_ONLY",
        budget=budget,
        contract=contract,
        initial=str(initial),
        start=measure["bookings"][0]["time"],
        end=last,
        tail="OPEN_LAST_OBSERVATION",
        bookings=bookings,
        samples=samples,
        peak_held=str(max(D(x["held"]) for x in samples)),
        peak_utilization=str(max(D(x["utilization"]) for x in samples if x["utilization"])),
        max_sample_drawdown=str(max(D(x["drawdown"]) for x in samples)),
    )


def boundaries(accounts):
    pairs = []
    for a, b in combinations(accounts, 2):
        start = max(a["start"], b["start"])
        end = min(a["end"], b["end"])
        pairs.append(
            dict(
                left=a["session"],
                right=b["session"],
                overlap_seconds=str(max(D(0), D(str(end)) - D(str(start)))),
                same_currency=a["currency"] == b["currency"],
                same_initial_strategy=a["opening_strategy"]["strategy_id"]
                == b["opening_strategy"]["strategy_id"],
                simultaneous_observations=len(
                    {x["known"] for x in a["samples"]} & {x["known"] for x in b["samples"]}
                ),
            )
        )
    return dict(
        pairs=pairs,
        status="WAITING_FOR_SHARED_LEDGER",
        combined=None,
        missing=[
            "JOINT_ALLOCATION",
            "SYNCHRONIZED_VALUATION",
            "SHARED_RESERVATIONS",
            "INDEPENDENT_REFERENCE",
        ],
    )


def number(value):
    require(isinstance(value, str) and D(value).is_finite(), "NUMBER")
    return D(value)


def covariance(x, y):
    a, b = mean(x), mean(y)
    return sum((u - a) * (v - b) for u, v in zip(x, y, strict=True)) / (len(x) - 1)


def paired_series(plan, ledger, *, trusted_plan, trusted_ledger):
    """Fixed allocations in one currency. Removing one member leaves its capital idle.

    Requires upstream authentication of BOTH paths under the same resource limits.
    Reject incomplete grids rather than interpolating a mark or a reservation.
    """
    require(
        digest(plan) == trusted_plan
        and digest(ledger) == trusted_ledger
        and ledger["plan"] == trusted_plan
        and plan["rule"] == "FIXED_CASH_NET_V1"
        and plan["currency"]
        and plan["pool"]
        and plan["data"]
        and ledger["independent_receipt"]
        and ledger["authority"] == "NONE",
        "PLAN",
    )
    allocation = {k: number(v) for k, v in plan["allocation"].items()}
    keys = sorted(allocation)
    initial = number(plan["initial"])
    require(
        len(keys) >= 2
        and min(allocation.values()) > 0
        and sum(allocation.values()) == initial
        and type(plan["issued"]) is int
        and type(plan["start"]) is int
        and 0 < plan["issued"] < plan["start"]
        and number(plan["loss_limit"]) >= 0
        and type(plan["stride"]) is int
        and plan["stride"] > 0
        and type(plan["count"]) is int
        and plan["count"] >= 2
        and len(ledger["frames"]) == plan["count"],
        "GRID",
    )
    arms = ["all", *keys]
    require("all" not in keys, "MEMBER")
    highs = dict.fromkeys(arms, initial)
    worst = dict.fromkeys(arms, D(0))
    net = dict.fromkeys(arms, D(0))
    increments = {k: [] for k in keys}
    last = dict.fromkeys(keys, D(0))
    series = []
    receipts = set()
    turnover = D(0)
    for i, frame in enumerate(ledger["frames"]):
        at = plan["start"] + i * plan["stride"]
        require(
            frame["time"] == at
            and set(frame["arms"]) == set(arms)
            and frame["market"]
            and frame["currency"] == plan["currency"]
            and frame["pool"] == plan["pool"],
            "ALIGNMENT",
        )
        capacity = {k: number(v) for k, v in frame["depth"].items()}
        require(capacity and min(capacity.values()) > 0, "DEPTH")
        entries = {}
        for arm in arms:
            path = frame["arms"][arm]
            members = path["members"]
            require(
                set(members) == set(keys) - {arm}
                and path["receipt"]
                and path["receipt"] not in receipts
                and path["market"] == frame["market"]
                and path["removed"] == (None if arm == "all" else arm),
                "CONTROL",
            )
            receipts.add(path["receipt"])
            held = loss = pnl = D(0)
            demand = dict.fromkeys(capacity, D(0))
            for key, member in members.items():
                require(
                    member["id"] == key
                    and member["known"] == at
                    and member["currency"] == plan["currency"]
                    and member["pool"] == plan["pool"]
                    and member["allocation"] == plan["allocation"][key]
                    and member["receipt"]
                    and member["receipt"] not in receipts,
                    "MEMBER",
                )
                receipts.add(member["receipt"])
                amount, risk, volume = (number(member[k]) for k in ("held", "loss", "turnover"))
                require(
                    min(amount, risk, volume) >= 0 and set(member["demand"]) <= set(capacity),
                    "RESOURCE",
                )
                for symbol, qty in member["demand"].items():
                    require(number(qty) >= 0, "QUANTITY")
                    demand[symbol] += number(qty)
                value = number(member["cumulative_net"])
                held += amount
                loss += risk
                pnl += value
                if arm == "all":
                    increments[key].append((value - last[key]) / allocation[key])
                    last[key] = value
                    turnover += volume
            equity = initial + pnl
            require(
                equity == number(path["equity"]) > 0
                and held == number(path["reserved"])
                and equity - held == number(path["free"])
                and loss == number(path["loss"]),
                "RECONCILE",
            )
            highs[arm] = max(highs[arm], equity)
            dd = (highs[arm] - equity) / highs[arm]
            worst[arm] = max(worst[arm], dd)
            net[arm] = pnl
            entries[arm] = dict(
                equity=str(equity),
                drawdown=str(dd),
                utilization=str(held / equity),
                free=str(equity - held),
                risk_left=str(number(plan["loss_limit"]) - loss),
                depth_left={k: str(v - demand[k]) for k, v in capacity.items()},
            )
        series.append(dict(time=at, arms=entries))
    pairs = []
    for a, b in combinations(keys, 2):
        x, y = increments[a], increments[b]
        cov = covariance(x, y)
        scale = (covariance(x, x) * covariance(y, y)).sqrt()
        pairs.append(
            dict(
                left=a,
                right=b,
                covariance=str(cov),
                correlation=str(cov / scale) if scale else None,
            )
        )
    contributions = {
        k: dict(net=str(net["all"] - net[k]), additional_drawdown=str(worst["all"] - worst[k]))
        for k in keys
    }
    return sealed(
        dict(
            status="PAIRED_DIAGNOSTIC",
            plan=trusted_plan,
            ledger=trusted_ledger,
            series=series,
            pairs=pairs,
            contributions=contributions,
            net=str(net["all"]),
            drawdown=str(worst["all"]),
            turnover=str(turnover),
            effective_members=str(initial**2 / sum(v**2 for v in allocation.values())),
            max_weight=str(max(allocation.values()) / initial),
            authority="NONE",
            productive_apply_authorized=False,
        )
    )
