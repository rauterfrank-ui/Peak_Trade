"""Seal, replay or verify Step 16 locally. Only JSON on stdout."""

import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
from time import time_ns

from scripts.ops import prepare_double_play_paths_v1 as prior
from scripts.ops import prepare_double_play_memory_report_v1 as memory
from src.backtest import walkforward
from src.experiments import double_play_robustness_v1 as audit
from src.experiments import monte_carlo, stress_tests
from src.experiments.canonical_research_prepared_execution_v1 import read_v1
from src.experiments.double_play_robustness_v1 import digest, require


def pinned(path, anchor):
    with gzip.open(path, "rb") as f:
        record = json.load(f)
    require(
        record["sha256"] == anchor == digest(record["body"])
        and record["body"]["authority"] == "NONE"
        and record["body"]["productive_apply_authorized"] is False,
        "INPUT",
    )
    return record["body"]


def archive(session):
    records = []
    rows = []
    for link in session["links"]:
        ref = link["research"]
        work, _, _ = memory._sources(session["session"], link)
        path = work / "chain.json"
        require(path.resolve() == path, "CHAIN_PATH")
        chain = read_v1(path)
        require(digest(chain) == ref["chain"], "CHAIN")
        o = chain.get("optimization_return")
        item = dict(
            chain=ref["chain"], case=ref["case"], parent=ref["parent"], origin=ref["origin"]
        )
        if o is None:
            item.update(status="NO_OPTIMIZATION_RETURN")
        else:
            row = o["row"]
            require(
                row["case"] == session["session"] + "/" + ref["case"]
                and row["source"] == ref["parent"]
                and o["walk_forward"] == audit.cycle._walk_forward([]),
                "ARCHIVED_SELECTION",
            )
            rows.append(row)
            item.update(
                status=o["walk_forward"]["evaluation"]["status"],
                original=o["walk_forward"],
                row=row,
            )
        records.append(item)
    proof = audit.walk_forward(rows)
    audit.check_walk(proof, rows)
    return dict(records=records, replay=proof)


def opening_book(ctx):
    root = (
        Path.home()
        / ".local/state/peak_trade/scheduled-test-slots-v1/receiver"
        / ctx["binding"]["session"]
    )
    folder, _ = prior.source._index(root)
    plan = json.loads((root / "opening-plan.json").read_bytes())
    path = folder / "book.json"
    raw = path.read_bytes()
    require(
        path.resolve() == path
        and path.is_relative_to(root)
        and ctx["opening"]["fill"] == plan["fill"]
        and sha256(raw).hexdigest() == plan["source_hashes"]["book"],
        "OPENING_BOOK",
    )
    (book,) = json.loads(raw)["data"]
    return prior.liquidity.PaperBookV1.from_okx_v1(
        book, tick=ctx["contract"].tick_size, lot=ctx["contract"].min_qty
    )


def specification(args):
    paths = [
        Path(m.__file__).resolve()
        for m in (
            prior,
            memory,
            audit,
            walkforward,
            audit.cycle,
            audit.sl04,
            audit.sl05,
            monte_carlo,
            stress_tests,
        )
    ]
    paths.append(Path(__file__).resolve())
    return dict(
        rules=audit.protocol(),
        parent=args.trusted_paths,
        step15_rules=args.trusted_rules,
        sources={str(p.relative_to(prior.ROOT)): sha256(p.read_bytes()).hexdigest() for p in paths},
    )


def prepare(args, started):
    with gzip.open(args.comparison, "rb") as f:
        plan, data = prior.prior.verify_inputs(
            json.loads(args.plan.read_bytes()),
            json.load(f),
            args.trusted_seal,
            args.trusted_comparison,
            started,
        )
    forecast = pinned(args.forecast, args.trusted_forecast)
    require(
        forecast["comparison"] == args.trusted_comparison
        and forecast["plan"] == data["plan"]
        and forecast["rules"] == plan["rules"]
        and forecast["registered_estimate"] == "base",
        "FORECAST",
    )
    for rel, value in forecast["sources"].items():
        path = prior.ROOT / rel
        require(
            path.resolve() == path
            and path.is_relative_to(prior.ROOT)
            and sha256(path.read_bytes()).hexdigest() == value,
            "SOURCE",
        )
    parent = prior.specification(args, plan, data)
    prior.check_rules(json.loads(args.rules.read_bytes()), parent, args.trusted_rules, started)
    saved = pinned(args.paths, args.trusted_paths)
    require(
        saved["rules"] == args.trusted_rules
        and saved["spec"] == parent
        and saved["schema"] == parent["rules"]["schema"],
        "PATHS",
    )
    spec = specification(args)
    if args.issue:
        body = dict(spec=spec, issued_ns=time_ns())
        return dict(body=body, sha256=digest(body))
    seal = json.loads(args.protocol.read_bytes())
    prior.check_rules(seal, spec, args.trusted_protocol, started)
    created = started
    if args.verify:
        original = pinned(args.verify, args.trusted_robustness)
        created = original["created_ns"]
        require(type(created) is int and seal["body"]["issued_ns"] < created < started, "CLOCK")
    nine = prior._read(args.step09, data["archive"], "schritt09.paper.1")
    seven = prior._read(args.step07, nine["sources"][0], "peaktrade.step07.v1")
    eight = prior._read(args.step08, nine["sources"][2], "schritt08.paper.1")
    sessions = []
    for group in zip(
        *(s["sessions"] for s in (seven, eight, nine, data, forecast)),
        plan["pairs"],
        parent["sessions"],
        saved["sessions"],
        strict=True,
    ):
        ctx = prior.context(*group[:7], args.trusted_rules)
        require(digest(prior.paths.compare(ctx)) == digest(group[7]), "REPLAY")
        points = {p.decision: p for p in ctx["points"]}
        grid = {}
        for h in audit.study.signal.dp.HORIZONS:
            signals = prior.signals(group[4], h, points)
            require(list(signals) == list(ctx["signals"]), "SIGNAL_GRID")
            if h == parent["primary"]:
                require(signals == ctx["signals"], "CENTER")
                grid[h] = group[7]["paths"]["candidate"]
            else:
                branch = dict(
                    ctx,
                    signals=signals,
                    identity=digest(
                        dict(protocol=args.trusted_protocol, source=ctx["identity"], seconds=h)
                    ),
                )
                grid[h] = prior.paths.run(branch, "candidate")
        sessions.append(
            audit.assess(
                ctx,
                group[7],
                group[5],
                group[6],
                group[4],
                group[3],
                opening_book(ctx),
                archive(group[2]),
                args.trusted_protocol,
                audit._utc(created),
                grid,
                parent["primary"],
            )
        )
    require(
        len(sessions) == len({s["session"] for s in sessions}) > 0 and spec == specification(args),
        "RECHECK",
    )
    body = dict(
        schema=spec["rules"]["schema"],
        created_ns=created,
        protocol=args.trusted_protocol,
        spec=spec,
        sessions=sessions,
        authority="NONE",
        productive_apply_authorized=False,
    )
    if args.verify:
        require(digest(body) == args.trusted_robustness, "READBACK")
        return dict(status="ROBUSTNESS_VERIFIED", sha256=args.trusted_robustness, authority="NONE")
    return dict(body=body, sha256=digest(body))


def main():
    started = time_ns()
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("step07", "step08", "step09", "plan", "comparison", "forecast"):
        parser.add_argument(name, type=Path)
    for name in ("seal", "comparison", "forecast", "rules", "paths"):
        parser.add_argument("--trusted-" + name, required=True)
    parser.add_argument("--rules", type=Path, required=True)
    parser.add_argument("--paths", type=Path, required=True)
    parser.add_argument("--issue", action="store_true")
    parser.add_argument("--protocol", type=Path)
    parser.add_argument("--trusted-protocol")
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--trusted-robustness")
    args = parser.parse_args()
    if args.issue and any(
        (args.protocol, args.trusted_protocol, args.verify, args.trusted_robustness)
    ):
        parser.error("issue separately before measurement")
    if not args.issue and not (args.protocol and args.trusted_protocol):
        parser.error("sealed protocol required")
    if (args.verify is None) != (args.trusted_robustness is None):
        parser.error("verify with trusted robustness identifier")
    print(
        json.dumps(prepare(args, started), sort_keys=True, allow_nan=False, separators=(",", ":"))
    )


if __name__ == "__main__":
    main()
