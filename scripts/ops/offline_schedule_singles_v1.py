"""Two predeclared, disjoint, out-of-sample studies for prospective I13 only."""

from decimal import Decimal, localcontext, Context
from hashlib import sha256
import math
from pathlib import Path
import platform

import pandas as pd

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_schedule_preparation_v1 as prep
from src.learning import stunde_null_research_plan_v1 as plan
from src.strategies.registry import get_strategy_spec

s, ctx, trace, check = prep.s, prep.ctx, prep.trace, prep.check
sync = ctx.portfolio
NS = ctx.NS
VERSION = "s4.i13.singles.v1"
ORIGIN = s.dg([VERSION, "protocol"])
AXES = {
    "ma_crossover": "fast_window",
    "breakout_donchian": "lookback",
    "rsi_reversion": "rsi_window",
}
POINTS = ("signal", "entry", "exit")
MEASURES = set(sync.learning.STRATEGY_LAYER_FIELDS)
PROFILE = set(
    "reservation contracts instruments priority taker currency pool allocation loss_limit risk_policy slippage_model funding_model policy".split()
)


def variants(member):
    name = member["strategy"]
    args = member["params"]
    check(name in AXES, "SINGLE_IMPLEMENTATION")
    axis = AXES[name]
    fields = {axis}
    if name == "ma_crossover":
        fields.add("slow_window")
    if name == "rsi_reversion":
        fields.update(("lower", "upper"))
    check(
        set(args) == fields
        and all(s.stamp(x) for x in args.values())
        # Both neighbours need at least two bars and room for one change in 100 closes.
        and 3 <= args[axis] <= 98
        and (name != "ma_crossover" or args[axis] + 1 < args["slow_window"] < 100)
        and (name != "rsi_reversion" or args["lower"] < 50 < args["upper"] < 100),
        "SINGLE_PARAMS",
    )
    spec = get_strategy_spec(name)
    check(spec.key == name, "SINGLE_ALIAS")
    return [spec.cls(**dict(args, **{axis: args[axis] + delta})) for delta in (-1, 0, 1)]


def schedule(rule):
    for member in rule["profile"]["priority"]:
        for block, rows in enumerate(rule["members"][member]["blocks"]):
            for start in rows:
                for i, point in enumerate(POINTS):
                    yield member, block, start, point, start + i * 60


def due(rule, at):
    future = [time for time in rule["calendar"]["events"] if time > at]
    check(future, "SINGLE_FUNDING")
    return future[0]


def check_calendar(rule, raw, opening_ns):
    [page] = [p for p in raw["pages"] if p["role"] == "funding"]
    [data] = prep.strict_json_v1(page["body"].encode())["data"]
    previous = [t for t in rule["calendar"]["events"] if t * NS < opening_ns]
    check(
        int(data["fundingTime"]) * prep.MS == opening_ns
        and (not previous or int(data["prevFundingTime"]) * prep.MS == previous[-1] * NS)
        and int(data["nextFundingTime"]) * prep.MS == due(rule, opening_ns // NS) * NS,
        "SINGLE_FUNDING",
    )


def validate(rule, native, window, earliest, deadline):
    check(
        set(rule)
        == set(
            "profile members thresholds minimum stress_bps stress_size calendar hypothesis seed phases stride count".split()
        )
        | ({"xperp"} if products.slot(native).instrument_type == "FUTURES" else set())
        and s.pin(rule["hypothesis"])
        and s.stamp(rule["seed"])
        and s.stamp(rule["minimum"])
        and s.stamp(rule["stress_size"])
        and rule["stress_size"] > 1
        and 0 < sync.number(rule["stress_bps"]) < 10000
        and set(rule["thresholds"]) == MEASURES
        and all(
            type(x) in (float, int) and math.isfinite(x) and 0 <= x <= 1
            for x in rule["thresholds"].values()
        ),
        "SINGLE_RULE",
    )
    p = rule["profile"]
    keys = p["priority"]
    check(
        set(p) == PROFILE
        and p["reservation"] == "INITIAL_AT_FILL_PLUS_ALLOWANCE"
        and type(keys) is list
        and len(keys) == 2
        and len(set(keys)) == 2
        and all(type(k) is str and k.isidentifier() and k != "all" for k in keys)
        and set(keys) == set(p["instruments"]) == set(p["allocation"]) == set(rule["members"])
        and set(p["instruments"].values()) == {native}
        and p["currency"] == products.slot(native).settlement_currency in ("USDT", "USD")
        and all(s.pin(p[k]) for k in ("pool", "risk_policy", "slippage_model", "funding_model"))
        and all(sync.number(x) > 0 for x in p["allocation"].values())
        and 0 < sync.number(p["loss_limit"]) <= sum(map(sync.number, p["allocation"].values())),
        "SINGLE_PROFILE",
    )
    contract = sync._contracts(p)[native]
    if "xperp" in rule:
        venue = rule["xperp"]
        products.verify(
            products.slot(native), venue, ctx._at(window["start"]), ctx._at(window["end"])
        )
        check_units(contract, venue["tickSz"], venue["minSz"], venue["lotSz"], "SINGLE_UNITS")
        check(
            Decimal(venue["ctVal"]) * Decimal(venue["ctMult"]) == contract.contract_size,
            "SINGLE_SIZE",
        )
    sync.learning._canonicalize_policy(sync.learning.PortfolioPolicyV1(**p["policy"]))
    cal = rule["calendar"]
    events = cal["events"]
    check(
        (
            set(cal) == {"events", "source", "known"}
            or (
                set(cal) == {"events", "source", "known", "policy", "pair"}
                and type(cal["policy"]) is dict
            )
        )
        and s.pin(cal["source"])
        and ctx._at(cal["known"]) <= prep.clock()
        and isinstance(events, list)
        and events
        and all(s.stamp(v) for v in events)
        and events == sorted(set(events))
        and (ctx._at(window["start"]) // NS - 60) in events,
        "SINGLE_FUNDING",
    )
    previous = earliest
    implementations = set()
    for name in keys:
        m = rule["members"][name]
        check(
            set(m) == {"strategy", "params", "quantity", "blocks"}
            and sync.number(m["quantity"]) >= contract.min_qty
            and not sync.number(m["quantity"]) % contract.min_qty
            and type(m["blocks"]) is list
            and len(m["blocks"]) == 2,
            "SINGLE_MEMBER",
        )
        implementations.add(type(variants(m)[1]))
        for block in m["blocks"]:
            check(
                type(block) is list
                and len(block) >= rule["minimum"]
                and all(s.stamp(t) and t % 60 == 0 for t in block)
                and block[0] - 6000 > previous
                and all(a + 180 <= b for a, b in zip(block, block[1:]))
                and all(t not in events and t + 180 <= due(rule, t) for t in block),
                "SINGLE_SPLIT",
            )
            previous = block[-1] + 180
    if "xperp" in rule:
        check(
            int(rule["xperp"]["listTime"]) <= (next(schedule(rule))[-1] - 6000) * 1000,
            "SINGLE_LISTING",
        )
    check(len(implementations) == 2, "SINGLE_DUPLICATE")
    check(previous < deadline, "SINGLE_LATE")
    phases = rule["phases"]
    check(
        s.stamp(rule["stride"])
        and s.stamp(rule["count"])
        and rule["count"] >= 2
        and isinstance(phases, list)
        and len(phases) >= 2
        and len({v["name"] for v in phases}) == len(phases),
        "SINGLE_PHASES",
    )
    last = ctx._at(window["start"]) // NS - 1
    for v in phases:
        at = v["start"]
        check(
            set(v) == {"name", "start", "phase_known"}
            and v["name"].isidentifier()
            and s.stamp(at)
            and s.stamp(v["phase_known"])
            and last < v["phase_known"] < at
            and at not in events,
            "SINGLE_PHASE",
        )
        last = at + rule["stride"] * (rule["count"] - 1)
        check(last <= ctx._at(window["end"]) // NS and due(rule, at) > at, "SINGLE_SPAN")


def check_units(contract, tick, minimum, lot, reason):
    # I13 uses min_qty as both the target increment and the lot of each book level.
    number = prep.regimes.number
    check(
        number(tick) == contract.tick_size and number(minimum) == number(lot) == contract.min_qty,
        reason,
    )


def check_selection(seed, rule):
    choice = seed["choice"]
    number = choice["round"]
    check(s.stamp(number), "SINGLE_UNIVERSE")
    universe = prep.market.owner.load_and_validate_universe_snapshot_v1(
        prep.h._safe(Path(seed["source"]), f"cap21-{number}"),
        expected_repository_sha=choice["revision"],
    )
    check(universe.ok and universe.snapshot.snapshot_id == choice["universe"], "SINGLE_UNIVERSE")
    matches = [
        row
        for row in universe.snapshot.instruments
        if row.eligibility
        and row.canonical_instrument_id == choice["instrument"]
        and row.venue_native_inst_id == choice["native"]
    ]
    check(len(matches) == 1, "SINGLE_CHOICE")
    venue = matches[0]
    check(choice.get("xperp") == rule.get("xperp"), "SINGLE_PRODUCT")
    contract = sync._contracts(rule["profile"])[choice["native"]]
    check_units(contract, venue.tick_size, venue.minimum_order_size, venue.lot_size, "SINGLE_UNITS")


def bind(result, spec, first_choices):
    config = spec["qualification"]
    check(
        "preparation" in result
        and result["channels"]["protocol"] == ORIGIN
        and set(config) == {"schema", "days"}
        and config["schema"] == VERSION
        and set(config["days"]) == set(spec["windows"]),
        "SINGLE_MANDATE",
    )
    now = prep.clock()
    history = ctx._at(result["preparation"]["calibration"]["known"])
    fit = result["preparation"].get("freshness", {}).get("gap_fit")
    if fit is not None:
        universe = {native for options in config["days"].values() for native in options}
        check(set(fit["by_native"]) == universe, "SINGLE_FIT_UNIVERSE")
    for key, options in config["days"].items():
        check(options, "SINGLE_OPTIONS")
        for native, rule in options.items():
            w = spec["windows"][key]
            validate(
                rule,
                native,
                w,
                max(now, history) // NS,
                (ctx._at(w["start"]) - s.MIN - spec["journal"]["lead_ns"]) // NS - 6000,
            )
    chosen = {}
    last = 0
    for day in sorted(result["journal"]["calendar"].values(), key=lambda d: d["opening_ns"]):
        native = day["window"]["native"]
        options = config["days"][day["day"]]
        check(native in options, "SINGLE_CHOICE")
        rule = options[native]
        check_selection(first_choices[day["day"]], rule)
        points = list(schedule(rule))
        check(points[0][-1] - 6000 > last, "SINGLE_REUSE")
        last = points[-1][-1] + 60
        chosen[day["day"]] = rule
    result["qualification"] = dict(schema=VERSION, days=chosen)


def identity(day, rule, key, dataset):
    p = rule["profile"]
    member = rule["members"][key]
    strategy = variants(member)[1]
    owner = trace.public.owner
    sources = {
        k: sha256((owner.ROOT / v).read_bytes()).hexdigest() for k, v in owner.OWNER_FILES.items()
    }
    sources["feature_pipeline_digest"] = s.dg(
        [sources["feature_pipeline_digest"], VERSION, "100 final PT1M trade closes"]
    )
    return plan._identity(
        dict(
            git_sha=day["selection"]["revision"],
            working_tree_status="CLEAN",
            strategy_identity=member["strategy"] + ".v" + strategy.meta.version,
            strategy_params=strategy.config,
            dataset_digest=dataset,
            portfolio_digest=sync.digest(p),
            fee_model_digest=sync.digest(p["taker"]),
            risk_policy_digest=p["risk_policy"],
            funding_model_digest=p["funding_model"],
            slippage_model_digest=p["slippage_model"],
            split_policy_digest=s.dg([VERSION, rule]),
            seed=rule["seed"],
            environment=dict(
                python_version=platform.python_version(),
                python_implementation=platform.python_implementation(),
            ),
            **sources,
        )
    )


def sample_case(scope, rule, point):
    key, block, start, kind, at = point
    return dict(
        study=s.dg(scope),
        member=key,
        block=block,
        trial=start,
        point=kind,
        requested_ns=at * NS,
        day=dict(window=scope["day"]["window"], opening_ns=due(rule, at) * NS),
    )


def observe(case, rule, policy, raw, known):
    at = case["requested_ns"]
    check(s.stamp(known) and at <= known < at + s.MIN and known <= prep.clock(), "SINGLE_CLOCK")
    data, frames, close, period = prep._inputs(case, policy, raw, known)
    check_calendar(rule, raw, case["day"]["opening_ns"])
    check(int(data["settled"]["fundingTime"]) * prep.MS <= case["trial"] * NS, "SINGLE_SETTLEMENT")
    venue = data["venue"]
    native = case["day"]["window"]["native"]
    contract = sync._contracts(rule["profile"])[native]
    m = rule["members"][case["member"]]
    check_units(contract, venue["tickSz"], venue["minSz"], venue["lotSz"], "SINGLE_UNITS")
    check(
        close == at
        and Decimal(venue["ctVal"]) * Decimal(venue["ctMult"]) == contract.contract_size
        and all(v["book"]["event"] >= at for v in frames),
        "SINGLE_UNITS",
    )
    if case["point"] == "signal":
        labels = prep.regimes.classify(
            policy, data["marks"], close, [v["book"] for v in frames], data["funding"], period
        )
        bars = pd.DataFrame(
            {"close": [float(row[4]) for row in reversed(data["candles"]["data"])]},
            index=pd.date_range(end=ctx._iso(close), periods=100, freq="min"),
        )
        values = [strategy.generate_signals(bars).iloc[-1] for strategy in variants(m)]
        check(all(v in (-1, 0, 1) for v in values), "SINGLE_TARGET")
        return dict(labels=labels, targets=list(map(int, values)), known_ns=known)
    # First prebooked sample only. No optimal execution time within the minute.
    book = next(p for p in raw["pages"] if p["role"] == "book")
    [depth] = prep.strict_json_v1(book["body"].encode())["data"]
    return dict(
        book=depth,
        mark=frames[0]["mark"]["data"][0]["markPx"],
        event=frames[0]["event"],
        known_ns=known,
    )


def turnover(book, qty, side):
    total = Decimal(0)
    for price, size, _, _ in book["asks" if side == 1 else "bids"]:
        taken = min(qty, Decimal(size))
        total += taken * Decimal(price)
        qty -= taken
        if not qty:
            return total
    return None


def trade(rule, key, points):
    signal, entry, exit = points
    left, side, right = signal["targets"]
    bucket = signal["labels"]["TREND_RANGE"]["value"]
    out = dict(regime=bucket, side=side, agreement=[side == left, side == right])
    if not side:
        return out
    p = rule["profile"]
    native = p["instruments"][key]
    contract = sync._contracts(p)[native]
    change = Decimal(exit["mark"]) - Decimal(entry["mark"])
    out.update(correct=side * change > 0, mark_change=str(change))
    for mode, factor, cost in (
        ("normal", 1, Decimal(0)),
        ("stress", rule["stress_size"], sync.number(rule["stress_bps"]) / 10000),
    ):
        qty = sync.number(rule["members"][key]["quantity"]) * factor
        a = turnover(entry["book"], qty, side)
        b = turnover(exit["book"], qty, -side)
        if a is None or b is None:
            out[mode] = dict(status="INSUFFICIENT_DEPTH", quantity=str(qty))
            continue
        a *= contract.contract_size
        b *= contract.contract_size
        fee = (a + b) * sync.number(p["taker"][native])
        net = side * (b - a) - fee - (a + b) * cost
        out[mode] = dict(
            status="MODELED",
            quantity=str(qty),
            entry=str(a),
            exit=str(b),
            fee=str(fee),
            extra=str((a + b) * cost),
            net=str(net),
        )
    out["robust"] = all(
        out[k]["status"] == "MODELED" and Decimal(out[k]["net"]) > 0 for k in ("normal", "stress")
    )
    return out


def evaluate(day, rule, key, observations):
    """Use all prespecified trials. Flat means no directional assertion, ties are misses."""
    with localcontext(Context()):
        rows = []
        for start in (t for block in rule["members"][key]["blocks"] for t in block):
            points = [observations[start + i * 60] for i in range(3)]
            rows.append(dict(start=start, **trade(rule, key, points)))
        active = [r for r in rows if r["side"]]

        def rate(group, field):
            check(len(group) >= rule["minimum"], "SINGLE_COVERAGE")
            return sum(r[field] for r in group) / len(group)

        stability = []
        for block in rule["members"][key]["blocks"]:
            subset = [r for r in active if r["start"] in block]
            check(len(subset) >= rule["minimum"], "SINGLE_BLOCK")
            stability.extend(sum(r["agreement"][i] for r in subset) / len(subset) for i in (0, 1))
        regimes = {
            label: rate([r for r in active if r["regime"] == label], "correct")
            for label in ("trend", "range")
        }
        values = dict(
            signal_quality=rate(active, "correct"),
            execution_robustness=rate(active, "robust"),
            parameter_stability=min(stability),
            regime_suitability=min(regimes.values()),
        )
        dataset = s.dg(observations)
        return dict(
            member=key,
            profile=sync.digest(rule["profile"]),
            identity=identity(day, rule, key, dataset),
            dataset=dataset,
            trials=rows,
            active=len(active),
            stability=stability,
            regimes=regimes,
            observation=values,
            qualified=all(values[k] >= v for k, v in rule["thresholds"].items()),
            authority="NONE",
        )
