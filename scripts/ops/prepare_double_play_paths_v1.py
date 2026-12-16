"""Issue the rule before the Step 15 replay. Read historical evidence, emit only stdout."""

import argparse
from decimal import Decimal as D
import gzip
from hashlib import sha256
import json
from pathlib import Path
from time import time_ns

from scripts.ops import prepare_double_play_forecast_v1 as prior
from scripts.ops import scheduled_double_play_source_v1 as source
from scripts.ops.prepare_double_play_reopening_v1 import _read
from src.experiments import double_play_paths_v1 as paths
from src.experiments.double_play_paths_v1 import digest, require, pc, study
from src.ops.bounded_peaktrade_system_composition_v1 import paper_market_liquidity_v1 as liquidity
from src.ops.productive_futures_accounting_runtime_binding_v1 import (
    accounting_engine_v1 as accounting,
)

ROOT = Path(__file__).resolve().parents[2]


def specification(args, plan, data):
    files = [
        Path(m.__file__).resolve()
        for m in (
            prior,
            source,
            paths,
            study,
            study.reopening,
            study.signal,
            study.signal.dp,
            pc,
            liquidity,
            accounting,
        )
    ]
    files.append(Path(__file__).resolve())
    return dict(
        plan=data["plan"],
        seal=args.trusted_seal,
        comparison=args.trusted_comparison,
        forecast=args.trusted_forecast,
        rules=paths.rules(),
        seed=plan["rules"]["seed"],
        primary=plan["rules"]["timing"]["primary_seconds"],
        sessions=[
            dict(
                session=p["split"]["session"],
                review=p["review_ref"],
                start=p["split"]["first_fill"],
                end=p["split"]["last_recorded_point"],
                arms={
                    k: digest(
                        dict(
                            parent=v["experiment_id"],
                            rules=paths.rules(),
                            forecast=args.trusted_forecast,
                        )
                    )
                    for k, v in p["arms"].items()
                },
            )
            for p in plan["pairs"]
        ],
        sources={str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in files},
    )


def check_rules(saved, spec, anchor, started):
    require(
        saved["body"]["spec"] == spec
        and saved["sha256"] == anchor == digest(saved["body"])
        and type(saved["body"]["issued_ns"]) is int
        and 0 < saved["body"]["issued_ns"] < started,
        "RULES",
    )


def signals(report, seconds, points):
    output = {}
    rows = report["horizons"][str(seconds)]["rows"]
    for row, p in zip(rows, report["packets"], strict=True):
        point = points[p["decision"]]
        frozen = row["frozen"]
        case = dict(packet=p, fill_cutoff=point.stamp, status="COMMON_EXIT", divergence=None)
        require(
            frozen["body"]["horizon_seconds"] == seconds
            and point.switched
            and p["observed"] == point.observed
            and D(p["target"]) == point.target
            and p["spread_bps"] == point.inputs()["spread_bps"]
            and D(p["trigger_cm"]) == point.counter
            and D(p["trigger_distance"]) == point.distance
            and p["decision"] not in output,
            "SIGNAL",
        )
        read = study.consume(case, frozen)
        require(read == row["choices"], "READ")
        output[p["decision"]] = dict(
            **read["base"],
            session=p["session"],
            packet=study.reopening.digest(p),
            frozen=frozen["sha256"],
        )
    return output


def context(seven, eight, nine, comparison, forecast, pair, spec, identity):
    session = spec["session"]
    require(
        all(s["session"] == session for s in (seven, eight, nine, comparison, forecast))
        and comparison["registration"] == forecast["registration"]
        and spec["review"] == forecast["registration"]["review"]
        and pair["dataset"]["original"] == prior.plans.digest(nine),
        "SESSION",
    )
    root = Path.home() / ".local/state/peak_trade/scheduled-test-slots-v1/receiver" / session
    require(root.resolve() == root, "ROOT")
    ar = source._Archive(root, seven["lane"])
    bound = pc.BoundInstrumentV1(**ar.profile["instrument_binding"])
    budget = pc.load_slot_entry_budget_v1(Path(pc._BUDGET_POLICY))
    policy = pc.load_paper_liquidity_policy_v1(ROOT)
    opening = ar.opening
    chain = ar.closed()
    contract = source._position(ar, next(iter(chain.values()))[0])[0].contract
    bindings = pair["bindings"]
    portfolio = bindings["portfolio"]
    initial = D(portfolio["initial"])
    require(
        contract.to_dict()
        == bindings["market_context_contract"]["contract"]
        == ar.profile["contract"]
        and bound.venue_native_id == comparison["instrument"] == contract.symbol
        and comparison["currency"] == portfolio["currency"] == contract.quote_currency
        and D(comparison["fee_rate"]) == ar.fee_rate == pc.PAPER_FEE_RATE
        and initial
        == D(portfolio["usdc"]) * D(portfolio["fx"])
        == D(opening["accounting"]["initial_equity"])
        and budget.to_dict_v1()
        == bindings["risk_policy"]["entry_budget"]
        == ar.profile["entry_budget"]
        and opening["fill"]["event_time_unix"] == spec["start"]
        and opening["fill"] == ar.read("opening-plan.json")["fill"],
        "PROFILE",
    )
    binding = dict(
        session=session,
        native=contract.symbol,
        currency=contract.quote_currency,
        selection=bound.selection_integrity_digest,
        lane=seven["lane"],
    )
    points = []
    markets = []
    cycles = seven["rows"]
    for c, r in zip(cycles, comparison["rows"], strict=True):
        path = root / "public" / c["result_folder"] / "book.json"
        raw = path.read_bytes()
        (book,) = json.loads(raw)["data"]
        switched = r["role"] == "EXIT"
        check = c["exit_inputs"]
        require(
            path.resolve() == path
            and sha256(raw).hexdigest() == r["book_sha256"]
            and int(book["ts"]) / 1000 == r["book"]
            and c["decision"] == r["decision"]
            and c["episode"] == r["episode"]
            and D(c["contracts"]) == D(r["old"])
            and c["L10_reset"]
            == switched
            == check["strategy_invalidation_signal"]
            == c["signal"]["triggered"]
            and (c["regime_pre"] == "bull") == (D(r["old"]) > 0)
            and (c["regime_pre"] != c["regime_post"]) == switched
            and check["safety_mode"] == "normal"
            and check["reconciliation_state"] == "reconciled"
            and check["data_integrity_state"] == "trusted"
            and not any(
                check[k]
                for k in (
                    "safety_exit_signal",
                    "profit_protection_signal",
                    "hard_risk_reduction_signal",
                    "scope_adverse_exit_signal",
                    "time_exit_signal",
                )
            )
            and D(str(c["L9_counter"])) == D(r["counter"])
            and D(str(c["distance"])) == D(r["distance"]),
            "CYCLE",
        )
        depth = liquidity.PaperBookV1.from_okx_v1(
            book, tick=contract.tick_size, lot=contract.min_qty
        )
        points.append(
            study.signal.dp.Point(
                decision=r["decision"],
                episode=r["episode"],
                cycle=c["cycle"],
                source=r["source"],
                observed=r["observed"],
                book_time=r["book"],
                stamp=r["stamp"],
                deadline=r["deadline"],
                mark=D(r["mark"]),
                distance=D(r["distance"]),
                counter=D(r["counter"]),
                old=D(r["old"]),
                target=D(r["target"]) if r["target"] else None,
                switched=switched,
                book=depth,
                fee=ar.fee_rate,
                unit=contract.contract_size,
                blocked=tuple(r["blocked"]),
                booked=D(comparison["bookings"][r["checkpoint"]]["net"]) if switched else None,
            )
        )
        markets.append(
            digest(
                dict(session=session, observed=r["observed"], mark=r["mark"], book=r["book_sha256"])
            )
        )
    study.signal._validate(points, nine)
    require(not points[-1].switched and points[-1].observed == spec["end"], "END")
    turns = {}
    exits = [c for c in cycles if c["L10_reset"]]
    for c, t, (_, _, rec), link in zip(
        exits, eight["turns"], chain.values(), nine["links"], strict=True
    ):
        plan = rec["plan"]
        confirmation = t["confirmation"]
        require(
            c["new_cursor"] == t["cursor"] == plan["cursor_digest"]
            and c["decision"] == t["decision"] == plan["decision_id"] == confirmation["decision_id"]
            and c["episode"] == t["before"] == plan["episode_id"]
            and c["next_episode"] == t["after"]
            and t["fill"] == rec["fill"]
            and t["fill"]["fill_id"] == confirmation["fill_id"]
            and confirmation["session"] == session
            and confirmation["confirmed_ns"] == link["confirmed_ns"]
            and confirmation["binding_digest"] == plan["binding_digest"] == binding["selection"],
            "CONFIRMATION",
        )
        market = pc.read_slot2_reversal_market_v1(
            plan, slot=ar.slot, session=session, policy=policy, stamp=t["fill"]["event_time_unix"]
        )
        turns[t["decision"]] = (t, market)
    choices = signals(
        forecast, prior.plans._rules()["timing"]["primary_seconds"], {p.decision: p for p in points}
    )
    require(
        list(choices) == pair["split"]["development"]
        and ar.manifest.read_bytes() == ar.manifest_raw,
        "ROSTER",
    )
    return dict(
        identity=identity,
        points=points,
        markets=markets,
        books=nine["books"],
        cycles=cycles,
        turns=turns,
        signals=choices,
        opening=opening,
        binding=binding,
        contract=contract,
        budget=budget,
        bound=bound,
        initial=initial,
        capital=opening["paper_slot" + session[-1] + "_capital_v1"],
        seed=prior.plans._rules()["seed"],
    )


def prepare(args, started):
    with gzip.open(args.comparison, "rb") as f:
        plan, data = prior.verify_inputs(
            json.loads(args.plan.read_bytes()),
            json.load(f),
            args.trusted_seal,
            args.trusted_comparison,
            started,
        )
    with gzip.open(args.forecast, "rb") as f:
        record = json.load(f)
    forecast = record["body"]
    require(
        record["sha256"] == digest(forecast) == args.trusted_forecast
        and forecast["comparison"] == args.trusted_comparison
        and forecast["plan"] == data["plan"]
        and forecast["rules"] == plan["rules"]
        and forecast["registered_estimate"] == "base"
        and forecast["authority"] == "NONE"
        and not forecast["productive_apply_authorized"],
        "PARENT",
    )
    for rel, value in forecast["sources"].items():
        path = ROOT / rel
        require(
            path.resolve() == path
            and path.is_relative_to(ROOT)
            and sha256(path.read_bytes()).hexdigest() == value,
            "SOURCE",
        )
    spec = specification(args, plan, data)
    if args.issue:
        body = dict(spec=spec, issued_ns=time_ns())
        return dict(body=body, sha256=digest(body))
    check_rules(json.loads(args.rules.read_bytes()), spec, args.trusted_rules, started)
    nine = _read(args.step09, data["archive"], "schritt09.paper.1")
    seven = _read(args.step07, nine["sources"][0], "peaktrade.step07.v1")
    eight = _read(args.step08, nine["sources"][2], "schritt08.paper.1")
    sessions = []
    for group in zip(
        *(s["sessions"] for s in (seven, eight, nine, data, forecast)),
        plan["pairs"],
        spec["sessions"],
        strict=True,
    ):
        ctx = context(*group, args.trusted_rules)
        sessions.append(paths.compare(ctx))
    body = dict(
        schema=spec["rules"]["schema"],
        rules=args.trusted_rules,
        spec=spec,
        sessions=sessions,
        authority="NONE",
        productive_apply_authorized=False,
    )
    return dict(body=body, sha256=digest(body))


def main():
    started = time_ns()
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("step07", "step08", "step09", "plan", "comparison", "forecast"):
        parser.add_argument(name, type=Path)
    for name in ("seal", "comparison", "forecast"):
        parser.add_argument("--trusted-" + name, required=True)
    parser.add_argument("--issue", action="store_true")
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--trusted-rules")
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--trusted-paths")
    args = parser.parse_args()
    if args.issue and any((args.rules, args.trusted_rules, args.verify, args.trusted_paths)):
        parser.error("issue separately before measurement")
    if not args.issue and not (args.rules and args.trusted_rules):
        parser.error("sealed rules required")
    if (args.verify is None) != (args.trusted_paths is None):
        parser.error("verify with trusted path identifier")
    result = prepare(args, started)
    if args.verify:
        with gzip.open(args.verify, "rb") as f:
            saved = json.load(f)
        require(
            result["sha256"] == args.trusted_paths and digest(result) == digest(saved), "READBACK"
        )
        result = dict(status="PATHS_VERIFIED", sha256=args.trusted_paths, authority="NONE")
    print(json.dumps(result, sort_keys=True, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
