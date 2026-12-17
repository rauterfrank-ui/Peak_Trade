"""Step 26. Replay a pinned Paper tape in two private accounting sessions."""

from decimal import Context, Decimal as D, localcontext
import json
import re

from src.experiments import double_play_comparison_lock_v1 as lock
from src.experiments import double_play_paths_v1 as paths
from src.experiments.double_play_comparison_lock_v1 import digest, sealed, read, pin, ROLES
from src.experiments.double_play_shadow_signal_v1 import ns, number
from src.experiments.scheduled_double_play_v1 import Point
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1

VERSION = "double_play_paper_pair.v1"


def require(ok, reason):
    if not ok:
        raise ValueError("PAPER_PAIR_" + reason)


def series(session):
    match = re.fullmatch(r"scheduled-([0-9]+)-s[1245]", session)
    return match.group(1) if match else session


def admit(inputs, anchors, contract, terms):
    return _admit(inputs, anchors, contract, terms, development_shadow=None)


def _admit(inputs, anchors, contract, terms, *, development_shadow):
    """I12 links Paper 2 to Shadow 1. Standalone comparisons still require Shadow 4."""
    o, s, load, shadow, tape = (
        read(inputs[k], anchors[k]) for k in ("order", "selection", "load", "shadow", "tape")
    )
    r = o["registration"]
    pair = o["pair"]
    c = pair["compatibility"]
    require(
        type(r["slot"]) is int
        and r["slot"] in (2, 5)
        and lock.SLOTS[r["slot"]] == (r["mode"], r["role"])
        and r["scope"] == "ISOLATED_COMPARISON"
        and r["cutoff_ns"] <= r["completed_ns"] <= r["registered_ns"] < o["sealed_ns"]
        and r["baseline"] == digest(pair["arms"]["baseline"]),
        "SLOT",
    )
    bound = lock.bind(
        inputs["order"],
        inputs["selection"],
        trusted_order=anchors["order"],
        trusted_selection=anchors["selection"],
    )
    require(
        bound["body"]["status"] == "BOUND"
        and load["binding"] == bound["sha256"]
        and load["selection"] == anchors["selection"]
        and load["order"] == anchors["order"]
        and load["session"] == s["session"]
        and load["compatibility"] == c
        and load["candidate"] == pair["arms"]["candidate"]["experiment"]
        and load["engine"] == pair["engine"]
        and s["start_ns"] <= load["loaded_ns"]
        and load["expires_ns"] == r["expires_ns"],
        "LOAD",
    )
    expected_slot = 4
    if development_shadow is not None:
        require(pin(development_shadow), "STUDY_PARENT")
        if r["slot"] == 2:
            require(anchors["shadow"] == development_shadow, "STUDY_SHADOW")
            expected_slot = 1
    require(
        shadow["status"] == "MEASURED"
        and shadow["slot"] == expected_slot
        and shadow["role"] == lock.SLOTS[expected_slot][1]
        and shadow["identity"]["pair"] == r["pair"]
        and shadow["completed_ns"] <= r["cutoff_ns"]
        and shadow["training_allowed"] is False
        and shadow["authority"] == "NONE"
        and shadow["step18"]["feasibility"] is not None
        and shadow["step18"]["changed"] is not None
        and shadow["step19"]["state"] is True
        and shadow["step19"]["quality"] in ("JUSTIFIED_STOP", "CORRECT_RELEASE")
        and shadow["productive_apply_authorized"] is False
        and shadow["data"] != r["data"]
        and series(s["session"]) != series(shadow["session"]),
        "SHADOW",
    )
    prior = anchors.get("prior")
    if r["slot"] == 5:
        require(pin(prior) and "prior" in inputs, "MISSING_DEVELOPMENT")
        dev = read(inputs["prior"], prior)
        require(
            dev["schema"] == VERSION
            and dev["slot"] == 2
            and dev["status"] == "PAIRED"
            and dev["pair"] == r["pair"]
            and dev["shadow"] == (development_shadow or anchors["shadow"])
            and dev["completed_ns"] <= r["cutoff_ns"]
            and dev["plan"] != r["plan"]
            and dev["data"] != r["data"]
            and series(dev["session"]) != series(s["session"]),
            "DEVELOPMENT",
        )
    else:
        require(prior is None, "PARENT")
    require(
        contract.tick_size > 0
        and contract.min_qty > 0
        and contract.contract_size > 0
        and 0 < contract.maintenance_margin_rate <= contract.initial_margin_rate
        and contract.max_leverage > 0
        and contract.symbol == c["instrument"]
        and contract.quote_currency == c["currency"]
        and contract.contract_type == "linear"
        and digest(contract.to_dict()) == c["spec"]
        and digest(terms["profile"]) == c["profile"]
        and digest(terms["costs"]) == c["costs"]
        and number(terms["profile"]["capital"]) > 0
        and number(terms["costs"]["taker"]) >= 0
        and digest(
            dict(
                schema=VERSION,
                terms=terms,
                shadow=anchors["shadow"],
                prior=prior,
                pair=r["pair"],
                data=r["data"],
            )
        )
        == r["plan"],
        "TERMS",
    )
    require(
        tape["session"] == s["session"]
        and tape["data"] == r["data"]
        and tape["load"] == anchors["load"]
        and tape["model"] == shadow["model"]
        and tape["training_allowed"] is False
        and load["loaded_ns"]
        < ns(terms["end"])
        <= tape["completed_ns"]
        <= lock.time_ns()
        < r["expires_ns"],
        "TAPE",
    )
    return r, pair, load, tape


def snapshot(account):
    p = account.portfolio_state()
    risk = account.risk_state()
    return dict(
        position=str(paths.signed(account)),
        equity=str(p.equity),
        realized=str(p.realized_pnl),
        floating=str(p.unrealized_pnl),
        fees=str(p.cumulative_fees),
        funding=str(p.funding_pnl),
        margin=str(risk.initial_margin_required),
        free=str(p.equity - risk.initial_margin_required),
        maintenance=str(risk.maintenance_margin_required),
        fills=p.fill_count,
    )


def execute(account, point, target):
    old = paths.signed(account)
    change = target - old
    proof = paths.leg(point, change)
    if proof is None:
        return account, dict(status="NO_FILL")
    amount = D(proof["turnover"])
    units = abs(change) * point.unit
    slip = max(D(0), (amount - units * point.mark) * (1 if change > 0 else -1))
    fill = paths.pc.SimulatedFillInputV1(
        fill_id="step26:" + digest([point.source, proof]),
        instrument_id=account.contract.symbol,
        side=proof["side"],
        quantity=abs(change),
        mark_price=point.mark,
        fill_price=amount / units,
        fee=D(proof["fee"]),
        slippage_cost=slip,
        notional=amount,
        reduce_only=not target,
        event_time_unix=point.stamp,
    )
    trial = type(account).from_durable_dict(account.to_durable_dict())
    result = (
        trial.apply_simulated_net_reversal_v1(fill, current_contracts=old, target_contracts=target)
        if old and target
        else trial.apply_fill(fill)
    )
    if not result.ok or (
        target and trial.portfolio_state().equity < trial.risk_state().initial_margin_required
    ):
        return account, dict(status="BLOCKED", reason="CAPITAL_OR_ACCOUNTING")
    require(
        paths.signed(trial) == target
        and trial.cumulative_fees == account.cumulative_fees + fill.fee,
        "FILL",
    )
    return trial, dict(
        status="FILLED",
        fill=fill.to_dict(),
        levels=proof["levels"],
        accounting=result.accounting_output_digest,
    )


def settle(account, terms, at):
    qty = paths.signed(account)
    mark = number(terms["preceding_mark"])
    rate = number(terms["realized_rate"])
    require(
        mark > 0 and ns(terms["event"]) <= ns(terms["known"]) <= ns(at) < ns(terms["next"]),
        "FUNDING_TIME",
    )
    if not qty:
        return "0"
    c = account.contract
    amount = -qty * c.contract_size * mark * rate
    result = account.apply_funding_observation_v1(
        event_id=f"paper-funding:{c.symbol}:{int(terms['event'] * 1000)}",
        amount=str(amount),
        currency=c.quote_currency,
        instrument_id=c.symbol,
        event_time_unix=terms["event"],
    )
    require(not result["idempotent_replay"], "FUNDING_DUPLICATE")
    return str(amount)


def choices(event, views, receipt, anchor, r, deadline):
    forecast = event["forecast"]
    if forecast is not None:
        require(
            ns(forecast["training_known_at"]) <= r["cutoff_ns"]
            and ns(forecast["frozen_at"]) <= ns(event["known"]),
            "TRAINING",
        )
    c = receipt["body"]["compatibility"]
    packet = dict(
        session=receipt["body"]["session"],
        instrument=c["instrument"],
        currency=c["currency"],
        decision=event["decision"],
        observed=event["known"],
        funding_deadline=deadline,
    )
    case = dict(status="COMMON_EXIT", divergence=None, packet=packet, fill_cutoff=event["at"])
    result = lock.compare_event(
        views,
        receipt,
        case,
        forecast,
        trusted_receipt=anchor,
        trusted_event=digest(dict(case=case, forecast=forecast, receipt=anchor)),
    )
    return result["body"]["choices"]


def permitted(event, role, old, qty):
    guard = event["guards"][role]
    require(
        guard["decision"] == event["decision"]
        and number(guard["position"]) == old
        and number(guard["target"]) == qty
        and pin(guard["source"])
        and ns(guard["known"]) <= ns(event["known"])
        and ns(guard["expires"]) >= ns(event["at"])
        and type(guard["allowed"]) is bool,
        "PROTECTION",
    )
    return guard["allowed"]


def compare(inputs, *, anchors, contract, terms):
    with localcontext(Context()):
        return replay(inputs, anchors, contract, terms)


def replay(inputs, anchors, contract, terms):
    return _accounts(inputs, anchors, contract, terms, admit(inputs, anchors, contract, terms))


def _accounts(inputs, anchors, contract, terms, admitted):
    r, pair, load, tape = admitted
    initial = number(terms["profile"]["capital"])
    fee = number(terms["costs"]["taker"])
    deadline = terms["funding_due"]
    previous = load["loaded_ns"]
    views = {
        k: lock.encode(dict(policy=json.loads(lock.policy_bytes(k)), experiment=a["experiment"]))
        for k, a in pair["arms"].items()
    }
    accounts = {k: paths.pc.ProductiveFuturesAccountingSessionV1(contract, initial) for k in ROLES}
    arms = {
        k: dict(
            events=[], counts=dict(NO_FILL=0, BLOCKED=0, GAP=0, OPEN=0), terminal=None, net=None
        )
        for k in ROLES
    }
    seen = set()
    exits = 0
    first_difference = None
    events = tape["events"]
    require(
        previous < ns(deadline) and len(events) >= 2 and events[-1]["at"] == terms["end"], "END"
    )
    for i, e in enumerate(events):
        at = e["at"]
        kind = e["kind"]
        require(
            previous <= ns(e["known"]) < ns(at) <= ns(terms["end"])
            and e["decision"] not in seen
            and pin(e["source"])
            and (kind == "OPEN") == (i == 0)
            and (kind == "END") == (i == len(events) - 1)
            and kind in ("OPEN", "EXIT", "HOLD", "END", "GAP"),
            "TIMELINE",
        )
        seen.add(e["decision"])
        prior_time = previous
        previous = ns(at)
        funding = e["funding"]
        if funding is not None:
            require(
                prior_time < ns(funding["event"]) == ns(deadline)
                and ns(funding["known"]) <= ns(e["known"]),
                "FUNDING",
            )
            deadline = funding["next"]
        if (
            kind == "GAP"
            or ns(at) >= ns(deadline)
            or e["book"] is None
            or e["mark"] is None
            or ns(e["expires"]) < ns(at)
        ):
            for arm in arms.values():
                arm["counts"]["GAP"] += 1
                arm["events"].append(dict(status="GAP", event=digest(e)))
            break
        require(
            ns(e["book_time"]) <= ns(e["known"])
            and ns(e["mark_time"]) <= ns(e["known"])
            and number(e["mark"]) > 0,
            "MARKET",
        )
        book = PaperBookV1.from_okx_v1(e["book"], tick=contract.tick_size, lot=contract.min_qty)
        target = number(e["target"]) if kind in ("OPEN", "EXIT") else None
        if target is not None:
            require(target and not target % contract.min_qty, "QUANTITY")
        point = Point(
            decision=e["decision"],
            episode=tape["session"],
            cycle=str(i),
            source=digest(e),
            observed=e["known"],
            book_time=e["book_time"],
            stamp=at,
            deadline=deadline,
            mark=number(e["mark"]),
            book=book,
            unit=contract.contract_size,
            fee=fee,
            distance=None,
            counter=None,
            old=None,
            target=target,
            switched=False,
        )
        baseline = paths.signed(accounts["baseline"])
        candidate = paths.signed(accounts["candidate"])
        common = bool(baseline and baseline == candidate)
        if kind == "EXIT" and not candidate:
            # Closed candidates stay flat. No further forecast is consumed.
            actions = dict(baseline="TURN", candidate="PAUSED")
        elif kind == "EXIT":
            exits += int(common)
            actions = choices(e, views, inputs["load"], anchors["load"], r, deadline)
        else:
            actions = dict.fromkeys(ROLES, kind)
        if (
            common
            and first_difference is None
            and actions["baseline"] != actions["candidate"]
            and actions["candidate"] is not None
        ):
            first_difference = e["decision"]
        for role, account in accounts.items():
            arm = arms[role]
            old = paths.signed(account)
            amount = settle(account, funding, at) if funding is not None else None
            account.mark_to_market(point.mark)
            before = snapshot(account)
            action = actions[role] if old or kind == "OPEN" else "PAUSED"
            result = dict(status=action)
            if old and (
                D(before["equity"]) < D(before["maintenance"])
                or kind == "HOLD"
                and not permitted(e, role, old, old)
            ):
                result = dict(status="BLOCKED", reason="UNRESOLVED_PROTECTION")
                arm["counts"]["GAP"] += 1
            elif action is None:
                result = dict(status="GAP", reason="MISSING_FORECAST")
            elif action in ("OPEN", "TURN", "CLOSE"):
                qty = D(0) if action == "CLOSE" else target
                if not permitted(e, role, old, qty):
                    result = dict(status="BLOCKED", reason="OWNER")
                elif action == "TURN" and old * target >= 0:
                    result = dict(status="BLOCKED", reason="DIVERGED_SIDE")
                else:
                    accounts[role], result = execute(account, point, qty)
            elif kind == "END":
                if old:
                    valuation = paths.liquidate(
                        account, point, {"native": contract.symbol}, at, valuation=True
                    )
                    if valuation is None:
                        result = dict(status="NO_FILL")
                    else:
                        arm["terminal"] = valuation[1]
                else:
                    arm["terminal"] = dict(kind="FLAT_CASH", equity=before["equity"])
            if result["status"] in arm["counts"]:
                arm["counts"][result["status"]] += 1
            arm["events"].append(
                dict(
                    observed=e["known"],
                    at=at,
                    mark=e["mark"],
                    source=e["source"],
                    read_net_quote=e["forecast"]["expected_net_quote"]
                    if role == "candidate" and kind == "EXIT" and e["forecast"] and old
                    else None,
                    decision=point.decision,
                    event=point.source,
                    action=action,
                    before=before,
                    funding=amount,
                    after=snapshot(accounts[role]),
                    **result,
                )
            )
        if any(a["counts"]["GAP"] for a in arms.values()):
            break
    for role, arm in arms.items():
        arm["counts"]["OPEN"] = int(bool(paths.signed(accounts[role])))
        if arm["terminal"] and not arm["counts"]["GAP"]:
            arm["net"] = str(D(arm["terminal"]["equity"]) - initial)
    base, new = (arms[k] for k in ("baseline", "candidate"))
    paired = bool(
        exits
        and all(
            a["net"] is not None and a["events"][0]["status"] == "FILLED" for a in arms.values()
        )
    )
    delta = str(D(new["net"]) - D(base["net"])) if paired else None
    return sealed(
        dict(
            schema=VERSION,
            slot=r["slot"],
            role=r["role"],
            session=tape["session"],
            pair=r["pair"],
            data=r["data"],
            plan=r["plan"],
            shadow=anchors["shadow"],
            anchors=anchors,
            completed_ns=tape["completed_ns"],
            instrument=contract.symbol,
            currency=contract.quote_currency,
            initial=str(initial),
            first_choice_difference=first_difference,
            common_exits=exits,
            arms=arms,
            status="PAIRED" if paired else "INCOMPLETE",
            candidate_minus_baseline=delta,
            training_allowed=False,
            authority="NONE",
            productive_apply_authorized=False,
        )
    )
