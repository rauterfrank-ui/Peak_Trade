"""Reprice historical pauses, or read an isolated cycle tape and its optional prefix."""

import argparse
from collections import Counter
from decimal import Decimal as D
import gzip
import json
from pathlib import Path

from scripts.ops.compare_slot_signal_horizon_v1 import _capture
from scripts.ops.prepare_double_play_reopening_v1 import _read
from src.experiments import double_play_comparison_v1 as cmp
from src.experiments.double_play_full_cycle_v1 import read, replay, require, sealed
from src.ops.productive_futures_accounting_runtime_binding_v1.models_v1 import ContractMetadataV1


def delay(row, index, seconds):
    first, end = (row["windows"][str(h)] for h in (30, seconds))
    for label, w in (("PAUSE", first), ("END", end)):
        if w["status"] != "MEASURED":
            return dict(status=label + "_" + w["status"])
    entry, finish = index[first["end"]], index[end["end"]]
    if entry.observed >= finish.book_time:
        return dict(status="OVERLAP")
    flows = end["flows"]
    wait = D(flows["S"])
    result = dict(
        status="BOOK_ONLY",
        entry=entry.decision,
        end=finish.decision,
        entry_known=entry.observed,
        end_known=finish.observed,
        wait=str(wait),
        turn=flows["U"],
        hold=flows["H"],
    )
    for side, qty in (("former", D(row["old"])), ("opposite", D(row["target"]))):
        buy, sell = cmp.leg(entry, qty), cmp.leg(finish, -qty)
        if not buy or not sell:
            result["status"] = "DEPTH"
            result[side] = None
            continue
        extra = D(buy["net"]) + D(sell["net"])
        result[side] = dict(
            open=buy,
            close=sell,
            versus_wait=str(extra),
            versus_turn=str(wait + extra - D(flows["U"])),
            total=str(wait + extra),
        )
    return result


def audit(session, original, forecasts, paths):
    symbol, points = _capture(session)
    require(
        symbol == original["instrument"] == forecasts["instrument"] == paths["binding"]["native"]
        and session["session"]
        == original["session"]
        == forecasts["session"]
        == paths["binding"]["session"]
        and session["currency"]
        == original["currency"]
        == forecasts["currency"]
        == paths["binding"]["currency"]
        and session["revision"] == original["revision"],
        "SESSION",
    )
    times = [p.book_time for p in points]
    index = {p.decision: p for p in points}
    require(len(points) == len(index) and times == sorted(times), "ORDER")
    primary = {r["target"]["decision"]: r for r in forecasts["horizons"]["60"]["rows"]}
    prior = {r["index"]: r for r in paths["paths"]["candidate"]["events"]}
    counts = {str(h): Counter() for h in cmp.owner.HORIZONS}
    pauses = {str(h): Counter() for h in (60, 180)}
    rows = []
    for i, (p, r) in enumerate(zip(points, original["rows"], strict=True)):
        require(
            p.decision == r["decision"]
            and p.source == r["source"]
            and p.episode == r["episode"]
            and p.stamp == r["stamp"]
            and p.observed == r["observed"]
            and p.book_time == r["book"]
            and p.deadline == r["deadline"]
            and str(p.old) == r["old"]
            and (str(p.target) if p.target is not None else None) == r["target"]
            and p.switched == (r["action"] == "TURN")
            and p.unit == D(original["unit"])
            and p.fee == D(original["fee_rate"])
            and p.mark == D(r["mark"])
            and p.counter == D(r["counter"])
            and p.distance == D(r["distance"])
            and list(p.blocked) == r["blocked"],
            "ORIGINAL",
        )
        labels = {}
        for h in cmp.owner.HORIZONS:
            w = cmp.window(points, times, i, h)
            require(w == r["windows"][str(h)], "WINDOW")
            label = w.get("strict_hold") or ("TURN" if w["status"] == "MEASURED" else w["status"])
            counts[str(h)][label] += 1
            labels[str(h)] = label
        event = prior.get(i)
        if event:
            require(event["observed"] == p.observed, "PATH")
        row = dict(
            decision=p.decision,
            source=p.source,
            episode=p.episode,
            observed=p.observed,
            action=r["action"],
            labels=labels,
            candidate=event["action"] if event else None,
        )
        if p.switched:
            f = primary.pop(p.decision, None)
            require(
                (f is not None) == (r["cohort"] == "COMMON_EXIT")
                and (not f or f["fill"] == p.stamp),
                "FORECAST",
            )
            row.update(
                old=r["old"],
                target=r["target"],
                fill=p.stamp,
                cohort=r["cohort"],
                forecast=f["choices"]["base"] if f else None,
                pause={},
            )
            for h in pauses:
                result = delay(r, index, int(h))
                pauses[h][result["status"]] += 1
                row["pause"][h] = result
        rows.append(row)
    require(not primary, "UNMATCHED")
    return dict(
        session=session["session"],
        instrument=symbol,
        currency=session["currency"],
        unit=original["unit"],
        fee_rate=original["fee_rate"],
        counts=counts,
        pauses=pauses,
        candidate_status=paths["paths"]["candidate"]["status"],
        rows=rows,
    )


def prepare(root, anchor):
    def load(n, key):
        (path,) = root.glob(f"Schritt-{n}-*.json.gz")
        return read(json.loads(gzip.decompress(path.read_bytes())), key)

    paths = load(15, anchor)
    spec = paths["spec"]
    forecasts = load(14, spec["forecast"])
    original = load(13, spec["comparison"])
    require(forecasts["comparison"] == spec["comparison"] and spec["primary"] == 60, "PREDECESSOR")
    (path,) = root.glob("Schritt-09-*.json.gz")
    nine = _read(path, original["archive"], "schritt09.paper.1")
    sessions = [
        audit(*group)
        for group in zip(*(s["sessions"] for s in (nine, original, forecasts, paths)), strict=True)
    ]
    return sealed(
        dict(
            schema="double_play_pause.v1",
            paths=anchor,
            forecast=spec["forecast"],
            comparison=spec["comparison"],
            archive=original["archive"],
            pause_seconds=30,
            max_lag_seconds=cmp.owner.MAX_LAG,
            sessions=sessions,
            disposition="MISSING_NEW_SIZE_PROTECTION_AND_BINDING",
            authority="NONE",
            productive_apply_authorized=False,
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--trusted-paths")
    mode.add_argument("--trusted-tape")
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--trusted-checkpoint")
    args = parser.parse_args()
    require(
        bool(args.checkpoint) == bool(args.trusted_checkpoint)
        and (not args.checkpoint or args.trusted_tape),
        "MODE",
    )
    if args.trusted_paths:
        out = prepare(args.source, args.trusted_paths)
    else:
        tape = json.loads(args.source.read_bytes())
        spec = read(tape, args.trusted_tape)["metadata"]
        contract = ContractMetadataV1(
            **{
                k: v if k in ("symbol", "quote_currency", "contract_type") else D(v)
                for k, v in spec.items()
            }
        )
        out = replay(
            tape,
            trusted=args.trusted_tape,
            contract=contract,
            checkpoint=json.loads(args.checkpoint.read_bytes()) if args.checkpoint else None,
            trusted_checkpoint=args.trusted_checkpoint,
        )
    print(json.dumps(out, sort_keys=True, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
