"""Reproduce the verified Paper guard, then replay each first decision with prefix-only models."""

import argparse
from decimal import Context, Decimal as D, localcontext
import json
from pathlib import Path

from scripts.ops import prepare_double_play_profit_guard_v1 as base
from src.experiments import double_play_profit_patterns_v1 as study
from src.experiments.double_play_profit_patterns_v1 import check, guard, sealed

prior = base.prior


def observation(source):
    return guard.Observation(
        **{
            k: D(v) if k in ("cash_d", "counter_d", "net", "close_cash") else v
            for k, v in source.items()
        }
    )


def summary(rows):
    results = {}
    for name in study.ARMS:
        scored = [r for r in rows if r["scores"]]
        values = [r["scores"][name] for r in scored]

        def mean_brier(group):
            return (
                str(sum(D(r["scores"][name]["brier"]) for r in group) / len(group))
                if group
                else None
            )

        available = [r for r in scored if r["scores"][name]["brier"] is not None]
        common = [r for r in scored if all(v["brier"] is not None for v in r["scores"].values())]
        results[name] = dict(
            resolved=len(values),
            forecasts=len(available),
            common=len(common),
            estimates=sum(v["error"] is not None for v in values),
            brier=mean_brier(available),
            paired_brier=mean_brier(common),
            helped=sum(D(v["versus_guard"]) > 0 for v in values),
            hurt=sum(D(v["versus_guard"]) < 0 for v in values),
            versus_guard=str(sum((D(v["versus_guard"]) for v in values), D(0))),
            versus_hold=str(sum((D(v["versus_hold"]) for v in values), D(0))),
        )
    return results


def attach(label, obs, turn, binding):
    ack = turn["confirmation"]
    check(
        ack["binding_digest"] == label["confirmation"] == binding["selection"]
        and ack["session"] == binding["session"]
        and ack["native_id"] == binding["native"]
        and ack["confirmed_ns"] == label["known_ns"]
        and ack["fill_id"] == turn["fill"]["fill_id"]
        and ack["decision_id"] == turn["decision"]
        and obs.episode == turn["before"]
        and obs.close_cash - D(turn["close"]["net"]) == D(label["close_advantage"]),
        "RECEIPT",
    )
    return dict(
        label,
        selection=label["confirmation"],
        confirmation=ack["fill_id"],
        exit_decision=turn["decision"],
    )


def replay(s, seven, case, eight):
    turns = {t["before"]: t for t in eight["turns"]}
    check(len(turns) == len(eight["turns"]) and eight["session"] == seven["session"], "TURNS")
    fills = set()
    rows = []
    history = {}
    seen = set()
    binding = guard.digest(s["binding"])
    check(seven["session"] == s["binding"]["session"] and case["root"] == seven["root"], "SESSION")
    last = 0
    for r, card in zip(s["rows"], seven["rows"], strict=True):
        check(r["decision"] == card["decision"] and r["known_ns"] > last, "ORDER")
        last = r["known_ns"]
        if not r.get("first"):
            continue
        obs = observation(r["forecast"]["body"]["source"])
        check(
            obs.episode not in seen
            and obs.binding == binding
            and obs.known_ns == last
            and obs.episode == r["episode"]
            and obs.consumer == card["exit_input_digest"]
            and obs.side == r["side"]
            and obs.net == D(r["price"]["net"]),
            "IDENTITY",
        )
        seen.add(obs.episode)
        inp, _ = prior.read_card(case, card, False)
        data = guard.scope.policy_input(inp, guard.scope.replay(inp))
        prefix = history.setdefault(obs.side, [])
        frozen = study.freeze(obs, prefix)
        actions = study.consume(frozen, frozen["sha256"], obs, data, inp.policies.entry_exit, r)
        label = r.get("later")
        scores = None
        if label:
            check(label["signal"] == r["forecast"]["sha256"], "SIGNAL")
            label = attach(label, obs, turns[obs.episode], s["binding"])
            check(label["confirmation"] not in fills, "DUPLICATE")
            fills.add(label["confirmation"])
            scores = study.evaluate(frozen, actions, label)
            prefix.append((obs, label))
        rows.append(
            dict(
                decision=obs.decision,
                guard=r["forecast"]["sha256"],
                forecast=frozen,
                actions=actions,
                label=label,
                scores=scores,
            )
        )
    check([r["decision"] for r in rows] == s["first"], "COUNT")
    return dict(binding=s["binding"], checked=len(s["rows"]), rows=rows, summary=summary(rows))


def prepare(root, anchor):
    def path(n):
        (p,) = root.glob(f"Schritt-{n}-*.json*")
        return p

    packet = prior.report(path("31a"), anchor)
    check(
        packet["schema"] == "double_play_profit_guard.v1"
        and packet["independent_test_allowed"] is False,
        "SCHEMA",
    )
    check(base.prepare(root, packet["source"])["sha256"] == anchor, "REPLAY")
    scope = prior.report(path("31"), packet["source"])
    cycle = prior.report(path("30"), scope["source"])
    nine = prior.load(path("09"), cycle["archive"])
    seven = prior.load(path("07"), nine["sources"][0])
    eight = prior.load(path("08"), nine["sources"][2])
    six = prior.load(path("06"), seven["evidence06"], plain=True)
    sessions = []
    with localcontext(Context()):
        for s, original, turns in zip(
            packet["sessions"], seven["sessions"], eight["sessions"], strict=True
        ):
            (case,) = [c for c in six["cases"] if c["root"] == original["root"]]
            sessions.append(replay(s, original, case, turns))
    return sealed(
        dict(
            schema="double_play_profit_patterns.v1",
            source=anchor,
            scope="FIRST_GUARD_VERSUS_REGULAR_EXIT",
            sessions=sessions,
            authority="NONE",
            independent_test_allowed=False,
            productive_apply_authorized=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--trusted-guard", required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            prepare(args.archive, args.trusted_guard),
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    )
