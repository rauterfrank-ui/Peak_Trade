"""I06. Replay original bookings and price only the reduction on a private ledger."""

import argparse
from collections import Counter
from decimal import Context, Decimal as D, localcontext
import gzip
import json
from pathlib import Path
import re

from scripts.ops import individual_slot_sources_v1 as sources
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1
from scripts.ops import prepare_double_play_individual_economics_v1 as frozen
from scripts.ops import prepare_double_play_profit_guard_v1 as owner
from src.experiments.double_play_split_v1 import (
    cycle,
    digest,
    ns,
    paper_reduction,
    paths,
    read,
    require,
    sealed,
    replay,
)


def _attempt(ar, policy, attempt, turn, final, contract):
    require(re.fullmatch("[0-9a-f]{32}", attempt["folder"]), "FOLDER")
    folder = ar.root / "public" / attempt["folder"]
    require(folder.resolve() == folder, "PATH")
    fill = turn["fill"]
    owner.prior.execution_book(ar.root, attempt, contract.to_dict(), fill if final else None)
    market, known = owner.source._archived_market(ar, policy, folder)
    old = D(turn["current"])
    side = "SELL" if old > 0 else "BUY"
    at = attempt["stamp"]
    require(
        market.native_contract == contract
        and market.source_hashes["book"] == attempt["inputs"]["book"]
        and market.source_hashes["mark"] == attempt["inputs"]["mark"]
        and max(market.book_event_unix, market.market_event_unix) <= known <= at
        and fill["side"] == side
        and market.mark == D(str(attempt["mark"])),
        "MARKET",
    )
    test = market.assess_quantity_v1(side=side, quantity=abs(old))
    require(
        D(test["quantity_contracts"]) == abs(old)
        and test["book_sha256"] == market.source_hashes["book"],
        "COVERAGE",
    )
    fresh = owner.paper_fill_fresh_v1(market, at)
    ok = fresh and test["risk_admitted"] is True and not test["reason_codes"]
    require(
        attempt["status"] == ("NET_REVERSAL_BOOKED" if final else "REVERSAL_BLOCKED"), "ATTEMPT"
    )
    audit = dict(
        book=market.source_hashes["book"],
        book_time=market.book_event_unix,
        mark=str(market.mark),
        known=known,
        at=at,
        original=attempt["status"],
        fresh=fresh,
        reduction_allowed=ok,
        liquidity=test,
    )
    return audit, owner.Point(
        decision=turn["decision"],
        episode=turn["before"],
        cycle=turn["cycle"],
        source=digest(audit),
        observed=known,
        book_time=market.book_event_unix,
        stamp=at,
        deadline=market.trade_deadline,
        mark=market.mark,
        book=market.book,
        unit=ar.contract_size,
        fee=ar.fee_rate,
        distance=None,
        counter=None,
        old=old,
        target=None,
        switched=False,
    )


def _turn(ar, policy, account, turn, link, entry):
    original = turn["fill"]
    ack = turn["confirmation"]
    old, target = D(turn["current"]), D(turn["target"])
    require(
        paths.signed(account) == old
        and old * target < 0
        and abs(target - old) == D(original["quantity"])
        and original["reduce_only"] is False
        and original["instrument_id"] == account.contract.symbol
        and turn["before"] == link["episode"] == entry["episode_after"]
        and turn["decision"] == link["decision"] == ack["decision_id"]
        and ack["fill_id"] == original["fill_id"] == link["fill"]
        and ack["session"] == ar.root.name
        and ack["confirmed_ns"] == link["confirmed_ns"] >= ns(original["event_time_unix"])
        and turn["additional_economic_approval"] == "UNPROVEN"
        and turn["attempts"],
        "CHAIN",
    )
    path = (
        ar.root
        / "confirmations"
        / (sources.canonical_digest_v1(dict(fill_id=original["fill_id"])) + ".json")
    )
    require(json.loads(sources.raw(path)) == ack, "ACK")
    attempts = []
    for i, a in enumerate(turn["attempts"]):
        audit, p = _attempt(ar, policy, a, turn, i == len(turn["attempts"]) - 1, account.contract)
        attempts.append(audit)
    require(
        audit["reduction_allowed"]
        and p.stamp == original["event_time_unix"] == link["booking"]
        and audit["book"] == link["execution_book"]
        and p.mark == D(original["mark_price"])
        and p.fee == D(turn["fee_rate"])
        and p.unit == D(turn["unit"]),
        "BOOK",
    )
    # Use the final actual book for a matched-time comparison. No earlier hypothetical fill.
    close = paths.leg(p, -old)
    combined = paths.leg(p, target - old)
    proof = turn["close"]
    require(
        D(combined["turnover"]) == D(original["notional"])
        and D(combined["fee"]) == D(original["fee"])
        and D(close["turnover"]) == D(proof["amount"])
        and D(close["fee"]) == D(proof["fee"])
        and D(combined["fee"]) * abs(old) / D(original["quantity"]) == D(link["fee_close"])
        and D(combined["fee"]) - D(link["fee_close"]) == D(link["fee_open"])
        and D(close["net"]) == D(proof["net"]),
        "ALLOCATION",
    )
    before = account.to_durable_dict()
    after, fill = paper_reduction(account, p, -old, digest([ar.root.name, p.source]))
    snap = cycle.paper.snapshot(after)
    require(
        before == account.to_durable_dict()
        and D(fill["fill_price"]) == D(proof["price"])
        and D(fill["notional"]) == D(proof["amount"])
        and D(fill["fee"]) == D(proof["fee"])
        and not D(snap["margin"])
        and not D(snap["position"])
        and not D(snap["floating"])
        and D(snap["equity"]) == D(snap["free"])
        and snap["funding"] == str(after.portfolio_state().funding_pnl)
        and not D(snap["funding"]),
        "FLAT",
    )
    window = turn["windows"]["60"]
    if window["status"] == "MEASURED":
        require(
            ns(window["known"]) > ack["confirmed_ns"]
            and D(window["exit_minus_hold"]) + D(window["turn_minus_exit"])
            == D(window["turn_minus_hold"]),
            "LABEL",
        )
    return dict(
        decision=turn["decision"],
        episode=turn["before"],
        original=original,
        confirmation_ns=ack["confirmed_ns"],
        attempts=attempts,
        old=str(old),
        original_target=str(target),
        close=close,
        simulated_reduction=fill,
        simulated_account=snap,
        pooled_close_fee=link["fee_close"],
        pooled_open_fee=link["fee_open"],
        incremental_open_amount=str(D(combined["turnover"]) - D(close["turnover"])),
        incremental_open_fee=str(D(combined["fee"]) - D(close["fee"])),
        next_action="WAIT_NO_SEPARATE_ENTRY_REVIEW",
        later_60s=window,
    )


def session(case, seven, eight, nine, policy):
    name = eight["session"]
    root = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver" / name
    require(
        re.fullmatch(r"scheduled-[0-9]+-s[25]", name)
        and root.resolve() == root == Path(case["root"])
        and seven["session"] == name == nine["session"]
        and seven["revision"] == eight["revision"] == nine["revision"] == case["source_revision"],
        "SESSION",
    )
    ar = owner.source._Archive(root, seven["lane"])
    contract = owner.source._position(ar, next(iter(ar.closed().values()))[0])[0].contract
    require(
        contract.to_dict() == seven["contract"]
        and contract.quote_currency == eight["currency"] == nine["currency"]
        and ar.opening["fill"] == case["paper"]["fill"],
        "CONTRACT",
    )
    account = paths.pc.ProductiveFuturesAccountingSessionV1(
        contract, D(case["paper"]["accounting"]["initial_equity"])
    )
    books = iter(nine["books"])
    entry = next(books)
    owner.checkpoint(account, account.apply_fill(paths.pc._fill(ar.opening["fill"])), entry)
    turns = iter(zip(eight["turns"], nine["links"], strict=True))
    rows = []
    for r in seven["rows"]:
        require(
            r["episode"] == entry["episode_after"]
            and D(r["contracts"]) == paths.signed(account)
            and account.mark_to_market(D(str(r["mark"]))).ok,
            "POSITION",
        )
        if r["outcome"] == "hold":
            continue
        turn, link = next(turns)
        require(
            r["outcome"] == "exit" and r["L10_reset"] and turn["decision"] == r["decision"], "EXIT"
        )
        rows.append(_turn(ar, policy, account, turn, link, entry))
        # Advance only the original. Never seed the next comparison from the flat alternative.
        result = account.apply_simulated_net_reversal_v1(
            paths.pc._fill(turn["fill"]),
            current_contracts=D(turn["current"]),
            target_contracts=D(turn["target"]),
        )
        entry = next(books)
        owner.checkpoint(account, result, entry)
    require(next(turns, None) is None and next(books, None) is None, "TAIL")
    return dict(
        session=name,
        role="HISTORICAL_ONLY",
        currency=contract.quote_currency,
        revision=seven["revision"],
        original_points=len(seven["rows"]),
        rows=rows,
        windows=Counter(r["later_60s"]["status"] for r in rows),
    )


def prepare(root):
    def file(n):
        (p,) = root.glob(f"Schritt-{n}-*.json*")
        require(p.resolve() == p, "ARCHIVE_PATH")
        return p

    verified = read(json.loads(gzip.decompress(sources.raw(file("31a")))), frozen.PIN)
    study = owner.prior.report(file("31"), verified["source"])
    cycle_report = owner.prior.report(file("30"), study["source"])
    nine = owner.prior.load(file("09"), cycle_report["archive"])
    seven = owner.prior.load(file("07"), nine["sources"][0])
    eight = owner.prior.load(file("08"), nine["sources"][2])
    six = owner.prior.load(file("06"), seven["evidence06"], plain=True)
    require(nine["sources"][2] == frozen.EIGHT and eight["base"] == nine["sources"][0], "LINEAGE")
    policy = paths.pc.load_paper_liquidity_policy_v1(owner.ROOT)
    reports = []
    with localcontext(Context()):
        for s, t, n in zip(seven["sessions"], eight["sessions"], nine["sessions"], strict=True):
            (case,) = [c for c in six["cases"] if c["root"] == s["root"]]
            reports.append(session(case, s, t, n, policy))
    return sealed(
        dict(
            schema="double_play_split_history.v1",
            source=cycle_report["archive"],
            sessions=reports,
            authority="NONE",
            external_capital_release=False,
            training_allowed=False,
            productive_apply_authorized=False,
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--trusted-tape")
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--trusted-checkpoint")
    args = parser.parse_args()
    require(
        bool(args.checkpoint) == bool(args.trusted_checkpoint)
        and (not args.checkpoint or args.trusted_tape),
        "MODE",
    )
    if args.trusted_tape:
        tape = json.loads(sources.raw(args.source.absolute()))
        spec = read(tape, args.trusted_tape)["metadata"]
        contract = ContractMetadataV1(
            **{
                k: v if k in ("symbol", "quote_currency", "contract_type") else D(v)
                for k, v in spec.items()
            }
        )
        result = replay(
            tape,
            trusted=args.trusted_tape,
            contract=contract,
            checkpoint=json.loads(sources.raw(args.checkpoint.absolute()))
            if args.checkpoint
            else None,
            trusted_checkpoint=args.trusted_checkpoint,
        )
    else:
        result = prepare(args.source.absolute())
    print(json.dumps(result, sort_keys=True, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
