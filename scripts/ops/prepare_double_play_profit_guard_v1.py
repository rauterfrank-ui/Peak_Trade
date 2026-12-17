"""Read verified original Paper packets, score early reductions offline and print JSON."""

import argparse
from collections import Counter
from decimal import Decimal as D, Context, localcontext
import json
from pathlib import Path
import re

from scripts.ops import prepare_double_play_scope_probe_v1 as prior
from scripts.ops import scheduled_double_play_source_v1 as source
from src.experiments import double_play_profit_guard_v1 as guard
from src.experiments.double_play_profit_guard_v1 import paths, scope, require, digest, sealed
from src.experiments.scheduled_double_play_v1 import Point
from src.experiments.double_play_shadow_signal_v1 import ns
from src.ops.bounded_peaktrade_system_composition_v1.zkp_paper_entry_v1 import paper_fill_fresh_v1

ROOT = Path(__file__).resolve().parents[2]


def checkpoint(account, result, booking):
    p = account.portfolio_state()
    require(
        result.ok
        and result.accounting_output_digest == booking["accounting"]
        and account.fill_order[-1] == booking["fill"]
        and p.equity == D(booking["equity"])
        and p.cumulative_fees == D(booking["fees_total"])
        and paths.signed(account) == D(booking["target"])
        and p.funding_pnl == D(booking["funding"]) == 0,
        "CHECKPOINT",
    )


def inspect_hold(ar, liquidity, account, entry, stop, binding, case, r, record, fee, history):
    now = prior.stamp(record["known"])
    require(re.fullmatch("[0-9a-f]{32}", r["result_folder"]), "FOLDER")
    folder = ar.root / "public" / r["result_folder"]
    require(folder.resolve() == folder, "PATH")
    market, observed = source._archived_market(ar, liquidity, folder)
    require(
        market.native_contract == account.contract
        and market.source_hashes["book"] == record["book"]
        and market.source_hashes["mark"] == r["mark_hash"]
        and market.mark == D(str(record["mark"]))
        and observed <= now
        and r["mark_time"] == market.market_event_unix,
        "MARKET",
    )
    old = paths.signed(account)
    unit = account.contract.contract_size
    base = record["base"]
    d = D(str(base["distance"]))
    cm = D(str(base["counter"]))
    require(
        0 <= cm < d
        and not base["switch"]
        and d == D(str(r["distance"]))
        and cm == D(str(r["L9_counter"])),
        "MOVEMENT",
    )
    point = Point(
        decision=r["decision"],
        episode=r["episode"],
        cycle=r["cycle"],
        source=r["source"],
        observed=observed,
        book_time=market.book_event_unix,
        stamp=now,
        deadline=market.trade_deadline,
        mark=market.mark,
        book=market.book,
        unit=unit,
        fee=fee,
        distance=d,
        counter=cm,
        old=old,
        target=None,
        switched=False,
    )
    price = guard.quote(account, point, entry=entry, fee_rate=fee)
    require(price.get("quote", price) == record["quote"], "REPRICE")
    row = dict(
        decision=r["decision"],
        episode=r["episode"],
        known_ns=ns(now),
        mark=str(market.mark),
        side=r["side"],
        position=str(old),
        distance=str(d),
        counter=str(cm),
        book=record["book"],
        stop=str(stop),
        price=price,
        status=price["status"],
        original=r["exit_input_digest"],
    )
    if not paper_fill_fresh_v1(market, now) or now > r["valid_until"]:
        return dict(row, status="EXPIRED"), None
    if (
        (market.mark - stop) * old <= 0
        or account.portfolio_state().equity <= account.risk_state().maintenance_margin_required
    ):
        return dict(row, status="EXISTING_RISK_REVIEW"), None
    if price["status"] != "POSITIVE":
        return row, None
    checks = market.assess_quantity_v1(side=price["quote"]["side"], quantity=abs(old))
    require(
        checks["book_sha256"] == record["book"] and D(checks["quantity_contracts"]) == abs(old),
        "LIQUIDITY",
    )
    row["liquidity"] = checks
    if checks["risk_admitted"] is not True or checks["reason_codes"]:
        return dict(row, status="BLOCKED"), None
    inp, _ = prior.read_card(case, r, False)
    data = scope.policy_input(inp, scope.replay(inp))
    policy = inp.policies.entry_exit
    require(
        scope.decide(data, policy).input_digest == r["exit_input_digest"]
        and inp.input_digest == record["input"]
        and data.existing_position_side.value == r["side"]
        and data.trading_epoch == r["epoch"]
        and inp.current_price == r["mark"],
        "CONSUMER",
    )
    obs = guard.Observation(
        digest(binding),
        r["episode"],
        r["decision"],
        ns(now),
        r["side"],
        d * unit * abs(old),
        D(price["net"]),
        cm / d,
        D(price["cash"]),
        r["exit_input_digest"],
    )
    signal = guard.forecast(obs, history)
    result = guard.decide(data, policy, signal, anchor=signal["sha256"], observation=obs)
    row.update(
        status=signal["body"]["status"],
        forecast=signal,
        consumer=result.input_digest,
        decision_outcome=result.decision_outcome.value,
    )
    if signal["body"]["protect"]:
        require(result.decision_outcome.value == "exit" and result.reduce_only, "REDUCTION")
        row["simulation"] = guard.simulate(account, point, binding, now, price, entry=entry)
    else:
        require(result.decision_outcome.value == "hold", "HOLD")
    return row, obs


def close_label(t, entry, fee):
    close = t["close"]
    cash = D(close["net"])
    amount = D(close["amount"])
    side = D(entry["target"])
    require(
        D(t["current"]) == side
        and D(close["fee"]) == amount * fee
        and cash == (amount if side > 0 else -amount) - D(close["fee"])
        and t["before"] == entry["episode_after"]
        and t["confirmation"]["fill_id"] == t["fill"]["fill_id"]
        and t["confirmation"]["decision_id"] == t["decision"]
        and t["confirmation"]["confirmed_ns"] >= ns(t["fill"]["event_time_unix"]),
        "LABEL",
    )
    return cash, t["confirmation"]["confirmed_ns"], t["confirmation"]["binding_digest"]


def session(case, seven, eight, nine, study, liquidity):
    name = seven["session"]
    root = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver" / name
    require(
        re.fullmatch("scheduled-[0-9]+-s[25]", name)
        and root.resolve() == root == Path(case["root"])
        and all(x["session"] == name for x in (eight, nine, study))
        and seven["revision"] == eight["revision"] == nine["revision"] == case["source_revision"],
        "SESSION",
    )
    ar = source._Archive(root, seven["lane"])
    contract = source._position(ar, next(iter(ar.closed().values()))[0])[0].contract
    fee = ar.fee_rate
    require(
        study["contract"] == contract.to_dict() == seven["contract"]
        and contract.quote_currency == eight["currency"] == nine["currency"]
        and fee == D(study["fee_rate"])
        and contract.symbol == seven["selection"]["venue_native_id"]
        and ar.opening["fill"] == case["paper"]["fill"],
        "SPEC",
    )
    binding = dict(
        session=name,
        native=contract.symbol,
        currency=contract.quote_currency,
        selection=seven["selection"]["selection_digest"],
        contract=contract.to_dict(),
        fee=str(fee),
    )
    account = paths.pc.ProductiveFuturesAccountingSessionV1(
        contract, D(case["paper"]["accounting"]["initial_equity"])
    )
    books = iter(nine["books"])
    turns = iter(eight["turns"])
    entry = next(books)
    fill = paths.pc._fill(ar.opening["fill"])
    checkpoint(account, account.apply_fill(fill), entry)
    stop = D(case["paper"]["stop"])
    rows = []
    history = []
    pending = []
    prior_time = ns(entry["time"])
    eligible = True
    first = None
    seen = set()
    for r, record in zip(seven["rows"], study["rows"], strict=True):
        at = ns(prior.stamp(record["known"]))
        require(
            prior_time < at
            and r["decision"] == record["decision"]
            and r["decision"] not in seen
            and r["episode"] == record["episode"] == entry["episode_after"]
            and record["known"] == r["decision_time"]
            and record["original"]["consumer"] == r["exit_input_digest"]
            and record["original"]["decision"] == r["outcome"]
            and record["side"] == r["side"]
            and D(r["contracts"]) == paths.signed(account)
            and record["mark"] == r["mark"]
            and D(record["entry"]) == account.position.entry_price,
            "CONTINUITY",
        )
        prior_time = at
        seen.add(r["decision"])
        require(account.mark_to_market(D(str(r["mark"]))).ok, "MARK")
        if not eligible:
            rows.append(
                dict(decision=r["decision"], episode=r["episode"], status="AFTER_VETO", known_ns=at)
            )
        elif r["outcome"] == "hold":
            row, point = inspect_hold(
                ar, liquidity, account, entry, stop, binding, case, r, record, fee, history
            )
            if point:
                pending.append((point, row))
            row["first"] = bool(row.get("simulation") and first is None)
            if row["first"]:
                first = r["decision"]
            rows.append(row)
        else:
            require(r["outcome"] == "exit" and r["L10_reset"], "PRIORITY")
            rows.append(
                dict(
                    decision=r["decision"],
                    episode=r["episode"],
                    status="NATIVE_EXIT",
                    known_ns=at,
                    consumer=r["exit_input_digest"],
                )
            )
        if r["outcome"] == "exit":
            t = next(turns)
            require(
                t["decision"] == r["decision"] and record["timing"]["fill"] == t["fill"], "EXIT"
            )
            cash, known, proof = close_label(t, entry, fee)
            require(at <= known, "ACK")
            prior_time = known
            rows[-1]["comparison"] = record["timing"]["comparison"]
            if record["timing"]["comparison"] == "VETO":
                eligible = False
            if pending and eligible:
                history.append(guard.Finished(tuple(p for p, _ in pending), known, cash, proof))
                for _, item in pending:
                    item["later"] = guard.settle(item["forecast"], cash, known, proof)
            pending = []
            first = None
            fill = paths.pc._fill(t["fill"])
            entry = next(books)
            target = D(t["target"])
            result = account.apply_simulated_net_reversal_v1(
                fill, current_contracts=paths.signed(account), target_contracts=target
            )
            checkpoint(account, result, entry)
            stop = D(t["stop"])
    require(next(books, None) is None and next(turns, None) is None, "TAIL")
    hits = [r for r in rows if r.get("first")]
    effect = [D(r["later"]["close_advantage"]) for r in hits if "later" in r]
    return dict(
        binding=binding,
        counts=Counter(r["status"] for r in rows),
        rows=rows,
        first=[r["decision"] for r in hits],
        better=sum(v > 0 for v in effect),
        worse=sum(v < 0 for v in effect),
        tie=effect.count(D(0)),
        unresolved=len(hits) - len(effect),
        confirmed_training_episodes=len(history),
    )


def prepare(root, anchor):
    def path(n):
        (p,) = root.glob(f"Schritt-{n:02}-*.json*")
        return p

    study = prior.report(path(31), anchor)
    cycle = prior.report(path(30), study["source"])
    require(
        study["schema"] == "double_play_scope_probe.v1"
        and cycle["schema"] == "double_play_pause.v1",
        "ANCESTORS",
    )
    nine = prior.load(path(9), cycle["archive"])
    seven = prior.load(path(7), nine["sources"][0])
    eight = prior.load(path(8), nine["sources"][2])
    six = prior.load(path(6), seven["evidence06"], plain=True)
    require(eight["base"] == nine["sources"][0], "LINEAGE")
    liquidity = paths.pc.load_paper_liquidity_policy_v1(ROOT)
    sessions = []
    with localcontext(Context()):
        for group in zip(*(s["sessions"] for s in (seven, eight, nine, study)), strict=True):
            (case,) = [c for c in six["cases"] if c["root"] == group[0]["root"]]
            sessions.append(session(case, *group, liquidity))
    return sealed(
        dict(
            schema="double_play_profit_guard.v1",
            source=anchor,
            scope="ORIGINAL_EPISODE_PREFIX_ONLY",
            liquidity=scope.plain(liquidity),
            sessions=sessions,
            authority="NONE",
            independent_test_allowed=False,
            productive_apply_authorized=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--trusted-scope", required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            prepare(args.archive, args.trusted_scope),
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    )
