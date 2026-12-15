"""Descriptive L10 switch-back observations for completed Paper sessions only."""

import argparse
from decimal import Decimal as D, localcontext
import json

from scripts.ops import admit_scheduled_learning_v1 as intake
from scripts.ops import scheduled_learning_economics_v1 as study
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.ops.bounded_peaktrade_system_composition_v1.slot2_paper_ddo_v1 import (
    Slot2PaperDdoHandoff,
    canonical_digest_v1,
)
from src.ops.bounded_peaktrade_system_composition_v1.xperp_paper_episode_outcome_v1 import _Archive


def _switch(episode, record, slot):
    plan, fill = record["plan"], record["fill"]
    costs = plan["costs"]
    execution = episode["execution"]
    account = execution["account_after"]
    closing = episode["fills"][1]
    old, new = D(plan["current_contracts"]), D(plan["target_contracts"])
    size = D(execution["base_per_contract"])
    amount = D(fill["notional"])
    stamp = D(str(fill["event_time_unix"]))
    fee = D(fill["fee"])
    book = plan[f"slot{slot}_book"]
    require(
        old * new < 0
        and size > 0
        and amount > 0
        and fee >= 0
        and closing["decision_id"] == plan["decision_id"]
        and closing["cycle_id"] == plan["cycle_id"]
        and closing["fill_id"] == account["last_fill"] == fill["fill_id"]
        and episode["episode"] == plan["episode_id"]
        and (fill["side"] == "BUY" if new > 0 else fill["side"] == "SELL")
        and abs(old) == D(closing["episode_contracts"])
        and abs(new - old) == D(fill["quantity"]) == D(book["quantity"])
        and size == D(book["contract_size"])
        and amount == D(book["total"]) * size
        and fee
        == D(account["reversal_fee"])
        == D(costs["net_fee"])
        == amount * D(execution["fee_rate"])
        and costs["currency"] == execution["currency"] == episode["currency"]
        and D(fill["mark_price"]) == D(plan["reference_mark"]) > 0
        and D(plan["scope_distance"]) > 0,
        "PAPER_SWITCH_NOT_BOUND",
    )
    return dict(
        decision=plan["decision_id"],
        before=old,
        after=new,
        amount=amount,
        fee=fee,
        distance=D(plan["scope_distance"]),
        mark=D(plan["reference_mark"]),
        event=stamp,
        funding_at=D(str(costs["next_funding_unix"])),
        funding=D(episode["funding_signed"]),
        currency=episode["currency"],
        size=size,
    )


def _pair(left, right):
    """Difference in simulated cash flows at matched exposure. No terminal liquidation."""
    require(
        left["after"] == right["before"]
        and left["event"] < right["event"]
        and left["currency"] == right["currency"]
        and left["size"] == right["size"]
        and left["decision"] != right["decision"],
        "PAPER_CHAIN",
    )
    case = dict(
        left=left["decision"],
        right=right["decision"],
        before=str(left["before"]),
        during=str(left["after"]),
        seconds=str(right["event"] - left["event"]),
        scope_distance=[str(x["distance"]) for x in (left, right)],
        reference_marks=[str(x["mark"]) for x in (left, right)],
    )
    if left["before"] != right["after"] or left["after"] != -left["before"]:
        return dict(case, status="SIZE_CHANGED")
    if (
        left["funding_at"] != right["funding_at"]
        or right["event"] >= left["funding_at"]
        or right["funding"] != 0
    ):
        return dict(case, status="FUNDING_UNRESOLVED")
    # Use exact book turnover. VWAP rounding and slippage are already in the fills.
    direction = 1 if left["after"] > 0 else -1
    gross = direction * (right["amount"] - left["amount"])
    fees = left["fee"] + right["fee"]
    net = gross - fees
    return dict(
        case,
        status="OBSERVED",
        gross=str(gross),
        fees=str(fees),
        switch_minus_hold=str(net),
        outcome="SWITCH" if net > 0 else "HOLD" if net < 0 else "TIE",
    )


def _counts(rows):
    return {
        winner: sum(r["outcome"] == winner for r in rows) for winner in ("SWITCH", "HOLD", "TIE")
    }


def _observe(switches):
    """Keep both offsets visible. Never add amounts across overlapping pairs."""
    require(len({x["decision"] for x in switches}) == len(switches), "PAPER_DUPLICATE")
    pairs = [_pair(a, b) for a, b in zip(switches, switches[1:])]
    measured = [r for r in pairs if r["status"] == "OBSERVED"]
    disjoint = []
    for offset in (0, 1):
        block = [r for r in pairs[offset::2] if r["status"] == "OBSERVED"]
        disjoint.append(
            dict(
                first_pair_index=offset,
                observations=len(block),
                counts=_counts(block),
                switch_minus_hold=str(sum(D(r["switch_minus_hold"]) for r in block))
                if block
                else None,
            )
        )
    return dict(
        switches=len(switches),
        adjacent_pairs=len(pairs),
        comparable=len(measured),
        overlapping_counts=_counts(measured),
        separate_offsets=disjoint,
        pairs=pairs,
        status="DESCRIPTIVE" if measured else "NO_COMPARABLE_PAIR",
    )


def observe(run, slot):
    require(slot in (2, 5), "PAPER_ONLY")
    study._paths(intake.BASE, intake.STORE, intake.APPROVAL)
    case = study._projection(run, slot)
    p = case["packet"]
    root = intake.BASE / "receiver" / run.session(slot)
    lane = f"LANE_{slot}"
    archive = _Archive(root, lane)
    require(
        archive.profile["contract"]["contract_type"] == "linear"
        and p["source"]["kind"] == "SIMULATED_CLOSED_EPISODES"
        and p["source"]["open_successor_excluded"] is True,
        "PAPER_ONLY",
    )
    handoff = Slot2PaperDdoHandoff(root, canonical_digest_v1(archive.profile), lane)
    context = handoff._context()
    require(context["revision"] == run.sha and context["instrument"] == p["native"], "PAPER_SOURCE")
    bookings = handoff._bookings(context)
    chain = archive.closed()
    episodes = p["source"]["episodes"]
    require(
        list(chain) == [e["episode"] for e in episodes] and len(bookings[0]) == len(episodes),
        "PAPER_EPISODES",
    )
    switches = []
    for episode, (_, _, record) in zip(episodes, chain.values(), strict=True):
        require(bookings[0][record["plan"]["decision_id"]] == record, "PAPER_BOOKING_CHANGED")
        switches.append(_switch(episode, record, slot))
    observed = []
    for path in sorted((handoff.directory / "cycles").glob("*.json")):
        batch = handoff._read_packet(path, context)["batch"]
        handoff._check_booking(batch, bookings)
        if batch["switched"]:
            handoff._validate_rows(batch)
            require(
                any(
                    r.get("authority_owner") == "trading.master_v2.double_play_entry_exit_policy_v0"
                    and any(
                        reason["code"] == "l10_scope_switch_exit:" + batch["seal"]
                        for reason in r["reason_codes"]
                    )
                    for r in batch["records"]
                ),
                "PAPER_L10",
            )
            observed.append(batch["decision"])
    require(
        observed == [s["decision"] for s in switches]
        and archive.manifest.read_bytes() == archive.manifest_raw,
        "PAPER_SWITCH_CHAIN",
    )
    with localcontext() as ctx:
        ctx.prec = 96
        return dict(
            schema="scheduled_paper_scope_returns.v1",
            session=run.session(slot),
            revision=run.sha,
            purpose=p["identity"]["purpose"],
            source=case["content_digest"],
            currency=switches[0]["currency"],
            horizon="NEXT_BOOKED_OPPOSITE_L10",
            training_cases=0,
            validation_cases=0,
            authority="NONE",
            productive_apply=False,
            **_observe(switches),
        )


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--run-id", required=True, type=int)
    cli.add_argument("--source-revision", required=True)
    cli.add_argument("--slot", required=True, type=int, choices=(2, 5))
    args = cli.parse_args(argv)
    run = intake.checked_run(args.run_id, args.source_revision)
    print(json.dumps(observe(run, args.slot), allow_nan=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
