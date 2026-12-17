"""Audit the new protection filter on pinned historical observations. No host calls."""

from decimal import Decimal as D
from itertools import groupby
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from src.experiments.double_play_individual_economics_v1 import protection_signal, require, result
from src.experiments import double_play_profit_guard_v1 as guard
from src.experiments.double_play_comparison_lock_v1 import read, digest

PIN = "8e34a2c3bf828fadbcfdc03a0a9e9e9857f590ffc8f7f05f4d0fd97da04488c7"


EIGHT = "93844834e255161981e47fa53c1c9971217305a32d815fc079ec911e5c6fbd5a"


def compare(session, source):
    require(session["binding"]["session"] == source["session"], "SESSION")
    ends = {t["before"]: t for t in source["turns"]}
    require(
        len(ends) == len(source["turns"]) == len({t["fill"]["fill_id"] for t in ends.values()}),
        "FILL",
    )
    history = []
    records = []
    effects = []
    for episode, group in groupby(session["rows"], key=lambda r: r["episode"]):
        points = []
        labels = []
        triggered = False
        for row in group:
            if "forecast" not in row:
                continue
            point = row["forecast"]["body"]["source"]
            obs = guard.Observation(
                **{
                    k: D(v) if k in ("cash_d", "counter_d", "net", "close_cash") else v
                    for k, v in point.items()
                }
            )
            require(
                obs.binding == digest(session["binding"])
                and obs.episode == episode
                and obs.decision == row["decision"]
                and row["original"] == obs.consumer
                and obs.net == D(row["price"]["net"])
                and obs.close_cash == D(row["price"]["cash"]),
                "ORIGIN",
            )
            signal = protection_signal(obs, history)
            require(signal == row["forecast"], "REPLAY")
            first = signal["body"]["protect"] and not triggered
            triggered = triggered or first
            require(bool(row["first"]) == first, "FIRST")
            records.append(
                dict(
                    decision=obs.decision,
                    episode=episode,
                    known=obs.known_ns,
                    signal=signal["sha256"],
                    first=first,
                )
            )
            points.append(obs)
            if "later" in row:
                later = row["later"]
                cash = obs.close_cash + D(later["hold_extra"])
                require(
                    guard.settle(signal, cash, later["known_ns"], later["confirmation"]) == later,
                    "LABEL",
                )
                labels.append((later["known_ns"], cash, later["confirmation"]))
                if first:
                    effects.append(D(later["close_advantage"]))
        if labels:
            require(len(labels) == len(points) and len(set(labels)) == 1, "AMBIGUOUS")
            t = ends[episode]
            ack = t["confirmation"]
            require(
                labels[0] == (ack["confirmed_ns"], D(t["close"]["net"]), ack["binding_digest"])
                and ack["session"] == source["session"]
                and ack["decision_id"] == t["decision"]
                and ack["fill_id"] == t["fill"]["fill_id"],
                "SETTLEMENT",
            )
            history.append(guard.Finished(tuple(points), *labels[0]))
    require(
        [r["decision"] for r in records if r["first"]] == session["first"]
        and len(history) == session["confirmed_training_episodes"],
        "COVERAGE",
    )
    return dict(
        binding=session["binding"],
        observations=len(records),
        confirmed=len(history),
        records=records,
        better=sum(x > 0 for x in effects),
        worse=sum(x < 0 for x in effects),
        equal=sum(x == 0 for x in effects),
        unresolved=len(session["first"]) - len(effects),
    )


def prepare(path):
    (eight,) = path.parent.glob("Schritt-08-Einzelbelege-*.json.gz")
    raw = eight.read_bytes()
    require(sha256(raw).hexdigest() == EIGHT, "ARCHIVE")
    archive = json.loads(gzip.decompress(raw))
    with gzip.open(path) as f:
        source = read(json.load(f), PIN)
    return result(
        "ARCHIVE_DIAGNOSTIC_ONLY",
        source=PIN,
        confirmations=EIGHT,
        sessions=[
            compare(s, t) for s, t in zip(source["sessions"], archive["sessions"], strict=True)
        ],
    )


if __name__ == "__main__":
    print(
        json.dumps(
            prepare(Path(sys.argv[1])), sort_keys=True, allow_nan=False, separators=(",", ":")
        )
    )
