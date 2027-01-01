"""08b. Read one locked family of measured 08a questions. No provider or store writes."""

from copy import deepcopy
from types import SimpleNamespace
import math

import pandas as pd
from statistics import mean, stdev

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_trial_evidence_v1 as evidence
from src.experiments import canonical_native_research_measurements_v1 as native
from src.experiments import scheduled_research_evaluation_v1 as panel
from src.experiments.double_play_comparison_lock_v1 import digest, pin, read, sealed
from src.backtest.mv2_research_wiring_v1 import (
    STEP29L_INSTRUMENT_ADMISSION_CURRENT_SELECTED_INSTRUMENT_V1 as _ADMISSION,
)
from src.learning import stunde_null_research_plan_v1 as plan
from src.learning import stunde_null_v1 as start
from src.learning.stunde_null_attribution_v1 import _offline

VERSION = "stunde_null_research_review.v1"
LIMITS = dict(plan.LIMITS, action="HOLD", economic_acceptance=False)
CONTRACT = dict(
    kind="SWAP",
    quantity="BASE",
    volume="BASE",
    interval="1m",
    mark="mark_price",
    index="index_price",
    turnover="close",
    metric="engine_pre_funding_sharpe",
    basis="MEAN_OVER_SAMPLE_STD_NO_ANNUALIZATION",
    funding="SCENARIO_ONLY",
)


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_REVIEW_" + reason)


def _terms(orders, design, bars, cfg, run, report):
    product = products.slot(design["native"])
    expected = CONTRACT
    if product.instrument_type == "FUTURES":
        _check(not bars.empty, "BARS")
        venue = design["contract"].get("xperp")
        products.verify(product, venue, bars.index[0].value - 60_000_000_000, bars.index[-1].value)
        expected = dict(CONTRACT, kind=product.instrument_type, xperp=venue)
    _check(
        set(design) == {"plans", "contract", "native", "policy", "selection"}
        and design["contract"] == expected
        and design["selection"] == panel.TRAIN_SELECTION,
        "CONTRACT",
    )
    _check(
        len(orders) == len(design["plans"]) >= 2 and len(set(design["plans"])) == len(orders),
        "FAMILY",
    )
    _check(
        not bars.empty
        and bars.index.is_unique
        and bars.index.is_monotonic_increasing
        and str(bars.index.tz) == "UTC"
        and bars.bar_interval.eq("1m").all()
        and bars.is_final.eq(True).all()
        and (bars.decision_time == bars.index).all(),
        "BARS",
    )
    evidence._volume(bars)
    source = dict(native.native_research_input_hashes_v1(bars, cfg))
    _check(bars.index.equals(pd.date_range(bars.index[0], periods=len(bars), freq="min")), "GRID")
    common = None
    variants = []
    for (p, q, h), anchor in zip(orders, design["plans"], strict=True):
        lock = plan._open(p, anchor)
        order = read(q, lock["order"])
        c = lock["case"]
        check = plan._question(order, read(h, lock["history"]), c)
        _check(
            check == lock["check"]
            and check["status"] == "READY"
            and check["axis"] == "strategy_params",
            "PLAN",
        )
        for slot in (3, 1, 4, 2, 5):
            plan.read_role(p, plan_pin=anchor, slot=slot, run=run)
        prior = read(report, c["pin"])
        shared = read(prior["roles"]["body"]["shared"], c["roles"]["3"]["case"])
        scope = shared["question"]["scope"]
        instrument = scope["instrument"]
        _check(
            scope["native"] == design["native"]
            and instrument == product.instrument_id
            and shared["question"]["quote_currency"] == product.quote_currency,
            "PRODUCT",
        )
        ref = order["reference"]
        variant = order["variant"]["strategy_params"]
        base = ref["strategy_params"]
        _check(
            order["native"] == design["native"]
            and ref["strategy_identity"] == "ma_crossover.v1"
            and set(base) == {"fast_window", "slow_window"}
            and variant["slow_window"] == base["slow_window"]
            and all(type(v) is int and v > 0 for v in [*base.values(), *variant.values()])
            and max(base["fast_window"], variant["fast_window"]) < base["slow_window"]
            and base == cfg["economic_evaluation_v1"]["strategy_params"]
            and source["dataset_sha256"] == ref["dataset_digest"]
            and plan._at(order["horizon"]["start"]) == bars.index[0].value
            and plan._at(order["horizon"]["end"]) == bars.index[-1].value
            and bars.index[-1].value + 60_000_000_000 <= plan._at(order["known"])
            and order["policy"] == panel.sl04.canonical_robustness_policy_v1(),
            "SCOPE",
        )
        terms = dict(
            instrument=instrument,
            history=lock["history"],
            reference=ref,
            regime=order["regime"],
            horizon=order["horizon"],
            threshold=order["threshold"],
            family=order["family"],
            known=order["known"],
        )
        # Individual questions may have been frozen at different instants.
        terms["case"] = {k: v for k, v in c.items() if k != "freeze"}
        if common is None:
            common = terms
        _check(common == terms, "MIXED")
        variants.append(
            dict(
                plan=anchor,
                params=variant,
                identity=check["identity"],
                experiment=check["history"]["experiment"],
                freeze=c["freeze"],
            )
        )
    _check(len({v["params"]["fast_window"] for v in variants}) == len(variants), "DUPLICATE")
    return dict(source=source, variants=variants, common=common)


def freeze(orders, design, *, design_pin, bars, cfg, run, report):
    _offline()
    data = read(design, design_pin)
    family = _terms(orders, data, bars, cfg, run, report)
    now = start.time_ns()
    _check(all(row["freeze"] <= now for row in family["variants"]), "CLOCK")
    return sealed(dict(schema=VERSION, **LIMITS, design=design_pin, family=family, freeze=now))


def _receipt(row, args, terms, bars, cfg):
    ident = plan._identity(args)
    _check(
        row["content_digest"]
        == native.compute_content_sha256({k: v for k, v in row.items() if k != "content_digest"})
        and row["schema_version"] == "canonical_native_research_measurements_v1"
        and row["identity_digest"] == ident["identity_digest"]
        and row["experiment_id"] == plan.sl02.derive_experiment_id_v1(ident["identity_digest"])
        and row["instrument_id"] == terms["instrument"]
        and row["instrument_admission_mode"] == _ADMISSION
        and row["productive_apply_authorized"] is False
        and row["funding_unit_signal_is_actual_quantity"] is False
        and row["parameters"] == args["strategy_params"],
        "RECEIPT",
    )
    local = deepcopy(cfg)
    local["economic_evaluation_v1"]["strategy_params"] = row["parameters"]
    _check(
        row["source_hashes"] == dict(native.native_research_input_hashes_v1(bars, local))
        and row["verified_identity_source_fields"]
        == dict(
            native.native_research_identity_sources_v1(
                local,
                instrument_id=row["instrument_id"],
                bars=bars,
                instrument_admission_mode=_ADMISSION,
            )
        ),
        "INPUTS",
    )
    runs, _ = panel._splits(row)
    cost = native.resolve_effective_backtest_cost_config(local).to_dict()
    for name, frame in zip(
        ("full", "train", "validation", "holdout"),
        (bars, *native.split_bars_train_validation_oos_v1(bars)),
        strict=True,
    ):
        run = runs[name]
        _check(
            run["cost_binding"] == cost
            and panel._returns(run).index.equals(frame.index)
            and run["equity"][0]["value"] == local["backtest"]["initial_cash"],
            "SPLIT",
        )
    evidence._check_endpoints(runs, evidence._volume(bars))
    return native.native_comparison_score_v1(
        row,
        ident,
        dict(engine_pre_funding_sharpe=runs["full"]["statistics"]["sharpe"]["value"]),
        terms["horizon"],
    )


def _score(values):
    spread = stdev(values)
    return mean(values) / spread if spread else 0.0


def _drawdown(values):
    high = values[0]
    worst = 0.0
    for v in values:
        high = max(v, high)
        worst = max(worst, 1 - v / high)
    return worst


def audit_funding(row, bars, policy, obs, calendar):
    """Cold reconstruction by interval containment, independent of the inventory series."""
    (run,) = [r for r in row["runs"] if r["split"] == "full"]
    trace = obs["funding_evidence"]
    minute = 60_000_000_000
    period = policy["funding_minutes"]
    _check(
        trace["calendar"] == calendar
        and trace["reference_minutes"] == period
        and trace["reference_count"] == sum(t.value // minute % period == 0 for t in bars.index)
        and trace["basis"] == "RETROSPECTIVE_SCENARIO"
        and trace["account_booking"] is False
        and trace["shock"] == policy["funding_shock"],
        "FUNDING_SOURCE",
    )
    events = calendar["events"]
    status = evidence.funding_status(calendar)
    if status not in (None, "MATCHED"):
        _check(
            trace["status"] == status
            and trace["events"] == []
            and "funding" not in obs["cost_stress"]
            and "funding_sensitivity" not in obs["metrics"],
            "FUNDING_CALENDAR",
        )
        return [0.0] * len(bars)
    _check(
        len(events) == 1 + len(trace["events"])
        and events[0]["at_ns"] == bars.index[0].value - minute,
        "FUNDING_COUNT",
    )
    debits = [0.0] * len(bars)
    for i, record in enumerate(trace["events"], 1):
        event, prior = events[i], events[i - 1]
        at = event["at_ns"]
        clock = pd.Timestamp(at, unit="ns", tz="UTC")
        k = bars.index.get_loc(clock)
        active = [
            t["quantity"]
            for t in run["closed_trade_intervals"]
            if panel.core._utc(t["entry_time"]) < clock <= panel.core._utc(t["exit_time"])
        ]
        _check(
            len(active) <= 1
            and prior["at_ns"] < at <= calendar["known_ns"]
            and float(prior["rate"]) == bars.funding_rate.iloc[k],
            "FUNDING_TIME",
        )
        q = active[0] if active else 0.0
        price = float(bars.mark_price.iloc[k])
        rate = abs(float(prior["rate"])) + policy["funding_shock"]
        debit = abs(q) * price * rate
        settled = event["realized"]
        _check(
            record
            == dict(
                at_ns=at,
                previous_ns=prior["at_ns"],
                interval_minutes=(at - prior["at_ns"]) // minute,
                matches_grid=at // minute % period == 0,
                previous_rate=prior["rate"],
                previous_known_before=None
                if prior["received_ns"] is None
                else prior["received_ns"] < at,
                quantity_before=q,
                mark=price,
                scenario_rate=rate,
                adverse_debit=debit,
                comparison=None if settled is None else -q * price * float(settled),
                confirmation="UNCONFIRMED"
                if settled is None
                else "ZERO_RATE"
                if float(settled) == 0
                else "CONFIRMED",
            ),
            "FUNDING_EVENT",
        )
        debits[k] = debit
    expected = "NO_EVENT" if len(events) == 1 else "NO_EXPOSURE"
    if any(debits):
        expected = "UNCONFIRMED" if any(r["realized"] is None for r in events[1:]) else "MEASURED"
    _check(trace["status"] == expected, "FUNDING_STATUS")
    if not any(debits):
        _check(
            "funding" not in obs["cost_stress"] and "funding_sensitivity" not in obs["metrics"],
            "FUNDING_MISSING",
        )
        return debits
    adjusted = [run["equity"][0]["value"]]
    total = 0.0
    for balance, debit in zip(run["equity"][1:], debits, strict=True):
        total += debit
        adjusted.append(balance["value"] - total)
    score = _score([b / a - 1 for a, b in zip(adjusted, adjusted[1:])])
    _check(
        math.isclose(score, obs["cost_stress"]["funding"]["sharpe"], abs_tol=1e-10)
        and math.isclose(
            run["statistics"]["sharpe"]["value"] - score,
            obs["metrics"]["funding_sensitivity"],
            abs_tol=1e-10,
        ),
        "FUNDING_SCORE",
    )
    return debits


def _audit(row, grid, bars, cfg, policy, obs, *, calendar=None):
    """Second calculation from balances, intervals and market data. No pandas reducers."""
    runs = {r["split"]: r for r in row["runs"]}
    full = runs["full"]
    balances = [p["value"] for p in full["equity"]]
    cash = balances[0]

    def returns(run):
        vals = [p["value"] for p in run["equity"]]
        return [v / u - 1 for u, v in zip(vals, vals[1:])]

    r = returns(full)
    splits = {k: _score(returns(v)) for k, v in runs.items()}
    for k, v in splits.items():
        _check(
            math.isclose(v, runs[k]["statistics"]["sharpe"]["value"], rel_tol=1e-9, abs_tol=1e-10),
            "SHARPE",
        )
    n = len(r)
    gross_size = [0.0] * n
    gross = [0.0] * n
    delay = [0.0] * n
    close = bars.close.tolist()
    mark = bars.mark_price.tolist()
    for t in full["closed_trade_intervals"]:
        i, j = (bars.index.get_loc(panel.core._utc(t[key])) for key in ("entry_time", "exit_time"))
        magnitude = abs(t["quantity"])
        gross_size[i:j] = [magnitude] * (j - i)
        for k in (i, j):
            gross[k] += magnitude * close[k]
            delay[k] += magnitude * (
                abs(close[k + 1] - close[k]) if k + 1 < n else bars.high.iloc[k] - bars.low.iloc[k]
            )
    funding = (
        audit_funding(row, bars, policy, obs, calendar)
        if calendar is not None
        else [
            gross_size[k - 1] * mark[k] * (abs(bars.funding_rate.iloc[k]) + policy["funding_shock"])
            if k and (t.value // 60_000_000_000) % policy["funding_minutes"] == 0
            else 0.0
            for k, t in enumerate(bars.index)
        ]
    )
    cost = cfg["backtest"]["economic_research_execution_cost"]

    def shock(debits):
        previous = cash
        cumulative = 0.0
        series = []
        for value, debit in zip(balances[1:], debits, strict=True):
            cumulative += debit
            current = value - cumulative
            series.append(current / previous - 1)
            previous = current
        return _score(series)

    # Independently inspect every endpoint, including those absent in the full path.
    _check("volume" in bars, "VOLUME_MISSING")
    volumes = bars.volume.tolist()
    _check(
        all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in volumes),
        "VOLUME_INVALID",
    )
    for run in runs.values():
        for trade in run["closed_trade_intervals"]:
            for key in ("entry_time", "exit_time"):
                _check(
                    volumes[bars.index.get_loc(panel.core._utc(trade[key]))] > 0,
                    "ZERO_VOLUME_EXECUTION",
                )

    def liquidity(g, v, p):
        if g == 0:
            return 0.0
        depth = v * p * policy["depth_fraction"]
        _check(math.isfinite(depth) and depth > 0, "LIQUIDITY_DEPTH")
        return g * math.sqrt(g / depth) * policy["impact_bps"] / 10000

    stressed = {
        k: shock(g * cost[name] / 10000 for g in gross)
        for k, name in (
            ("fee", "fee_bps"),
            ("slippage", "slippage_bps"),
            ("spread", "conservative_half_spread_bps"),
        )
    }
    stressed.update(
        **(dict(funding=shock(funding)) if any(funding) else {}),
        latency=shock(delay),
        liquidity=shock(liquidity(g, v, p) for g, v, p in zip(gross, volumes, close, strict=True)),
    )
    if calendar is None:
        _check(
            obs["funding_evidence"]
            == dict(
                status="SCENARIO_ONLY"
                if any(funding)
                else "NO_EXPOSURE"
                if any(
                    t.value // 60_000_000_000 % policy["funding_minutes"] == 0 for t in bars.index
                )
                else "NO_EVENT",
                model="HYPOTHETICAL_UTC_GRID",
                minutes=policy["funding_minutes"],
            ),
            "FUNDING_SCENARIO",
        )
    if not any(funding):
        _check(
            "funding" not in obs["cost_stress"] and "funding_sensitivity" not in obs["metrics"],
            "FUNDING_MISSING",
        )
    for k, val in stressed.items():
        actual = (
            obs["cost_stress"][k] if k in obs["cost_stress"] else obs[k + "_stress"]["stressed"]
        )
        _check(math.isclose(val, actual["sharpe"], rel_tol=1e-9, abs_tol=1e-10), "STRESS")
    up = sum(b > a for a, b in zip(close, close[1:-1]))
    score = splits["full"]
    metrics = dict(
        sharpe=score,
        max_dd=_drawdown(balances),
        sample_size=n,
        turnover=math.fsum(gross) / cash,
        fee_drag=math.fsum(gross) * cost["fee_bps"] / 10000 / cash,
        slippage_sensitivity=score - stressed["slippage"],
        **(dict(funding_sensitivity=score - stressed["funding"]) if any(funding) else {}),
        tail_risk=max(0.0, -mean(sorted(r)[: math.ceil(n * 0.05)])),
        exposure=mean(q * p / v for q, p, v in zip(gross_size, mark, balances[1:])),
        parameter_stability=max(
            abs(score - _score(returns(next(t for t in m["runs"] if t["split"] == "full"))))
            for m in grid
        ),
        oos_stability=abs(splits["train"] - splits["holdout"]),
        regime_concentration=max(up, n - up) / n,
    )
    stats = full["statistics"]

    def value(key):
        return stats[key]["value"]

    neg = [v for v in r if v < 0]
    if len(neg) > 1 and stdev(neg):
        metrics["sortino"] = mean(r) / stdev(neg)
    if value("losing_trades") and value("avg_loss"):
        metrics["profit_factor"] = abs(
            (value("avg_win") or 0)
            * value("winning_trades")
            / (value("avg_loss") * value("losing_trades"))
        )
    unresolved = sorted(
        k
        for k in panel.sl04.REQUIRED_EVIDENCE_DIMENSIONS
        if k not in metrics
        or k not in obs["metrics"]
        or not math.isclose(metrics[k], obs["metrics"][k], rel_tol=1e-9, abs_tol=1e-10)
    )
    # Recompute the leverage stress on compounded simple returns.
    path = [1.0]
    for v in r:
        path.append(path[-1] * (1 + policy["risk_multiplier"] * v))
    risk = _drawdown(path)
    _check(
        math.isclose(risk, obs["risk_stress"]["stressed"]["max_dd"], rel_tol=1e-9, abs_tol=1e-10),
        "RISK",
    )
    # Disjoint blocks in the separately reset last segment, never the full run.
    last = runs["holdout"]
    clock = panel._returns(last).index
    charges = [0.0] * len(clock)
    rate = sum(cost[k] for k in ("fee_bps", "slippage_bps", "conservative_half_spread_bps")) / 10000
    for t in last["closed_trade_intervals"]:
        i, j = (clock.get_loc(panel.core._utc(t[key])) for key in ("entry_time", "exit_time"))
        q = t["quantity"]
        for pos in (i, j):
            charges[pos] -= abs(q) * bars.close.loc[clock[pos]] * rate
        for pos in range(i + 1, j + 1):
            charges[pos] += q * (
                bars.mark_price.loc[clock[pos]] - bars.mark_price.loc[clock[pos - 1]]
            )
    width = policy["block_minutes"]
    blocks = [math.fsum(charges[i : i + width]) for i in range(0, len(clock) - width + 1, width)]
    count = sum(v != 0 for v in blocks)
    wins = sum(v > 0 for v in blocks)
    probability = sum(math.comb(count, k) for k in range(wins, count + 1)) / 2**count
    test = obs["multiple_testing"]
    _check(
        test
        == dict(
            p_value=probability,
            correction="BONFERRONI",
            alpha=policy["alpha"],
            family_size=len(grid),
        ),
        "SIGN_TEST",
    )
    move = max(
        abs(b / a - 1)
        for series in (close, mark, bars.index_price.tolist())
        for a, b in zip(series, series[1:])
    )
    index_values = bars.index_price.tolist()
    invalid = sum(
        l > min(o, c)
        or h < max(o, c)
        or (
            i > 0
            and max(abs(v[i] / v[i - 1] - 1) for v in (close, mark, index_values))
            > policy["max_move"]
        )
        for i, (l, h, o, c) in enumerate(zip(bars.low, bars.high, bars.open, close))
    )
    _check(
        obs["missing_data_stress"]["missing_fraction"] == 0
        and obs["bad_tick_stress"] == dict(bad_tick_count=invalid, max_abs_return=move),
        "QUALITY",
    )
    return dict(
        metrics=metrics,
        uncertain=unresolved,
        stress=stressed,
        splits=splits,
        risk=risk,
        downside_n=len(neg),
        downside_sd=stdev(neg) if len(neg) > 1 else None,
        block_count=count,
        wins=wins,
        p_value=probability,
        invalid=invalid,
    )


def evaluate(orders, design, lock, packet, *, lock_pin, packet_pin, bars, cfg, run, report):
    _offline()
    lease = read(lock, lock_pin)
    policy = read(design, lease["design"])
    family = _terms(orders, policy, bars, cfg, run, report)
    _check(
        lease
        == dict(
            schema=VERSION, **LIMITS, design=lease["design"], family=family, freeze=lease["freeze"]
        ),
        "FAMILY",
    )
    data = read(packet, packet_pin)
    _check(
        set(data) == {"lock", "baseline", "grid", "observed", "created", "reviewed"}
        and data["lock"] == lock_pin
        and len(data["grid"]) == len(orders)
        and lease["freeze"]
        < plan._at(data["observed"])
        <= plan._at(data["created"])
        < plan._at(data["reviewed"])
        <= start.time_ns(),
        "MEASUREMENT",
    )
    common = family["common"]
    baseline = data["baseline"]
    grid = data["grid"]
    refscore = _receipt(baseline, common["reference"], common, bars, cfg)
    ref_id = baseline["experiment_id"]
    base_runs, _ = panel._splits(baseline)
    baseline_scores = {k: _score(list(panel._returns(v))) for k, v in base_runs.items()}
    _check(math.isclose(refscore, baseline_scores["full"], rel_tol=1e-9, abs_tol=1e-10), "BASELINE")
    scores = []
    for row, (p, q, h), expected in zip(grid, orders, family["variants"], strict=True):
        _check(row["experiment_id"] == expected["experiment"], "ORDER")
        scores.append(_receipt(row, q["body"]["variant"], common, bars, cfg))
    # Training alone determines the primary. Ties use the frozen window lengths.
    primary = min(
        range(len(grid)),
        key=lambda i: panel.measured_training_key(grid[i]),
    )
    points = sorted(
        [dict(fast_window=r["parameters"]["fast_window"], sharpe=s) for r, s in zip(grid, scores)],
        key=lambda p: p["fast_window"],
    )
    output = []
    for row, (p, q, h), score, expected in zip(
        grid, orders, scores, family["variants"], strict=True
    ):
        obs = evidence.observations(row, grid, bars, cfg, policy["policy"])
        independent = _audit(row, grid, bars, cfg, policy["policy"], obs)
        measurement = sealed(
            dict(
                plan=expected["plan"],
                reference=baseline["identity_digest"],
                identity=expected["identity"],
                dataset=common["case"]["dataset"],
                native=common["case"]["native"],
                metric="sharpe",
                unit="ratio",
                created=data["created"],
                observed=data["observed"],
                reference_score=refscore,
                candidate_score=score,
                observations=dict(
                    metrics=dict(sharpe=score, engine_pre_funding_sharpe=score),
                    robustness_results={},
                    regime_results={},
                    artifacts=[],
                    robustness_observations=obs,
                    robustness_policy=q["body"]["policy"],
                ),
            )
        )
        result = plan.evaluate(
            p, q, h, measurement, plan_pin=expected["plan"], measurement_pin=measurement["sha256"]
        )
        record = result["body"]["record"]
        comparison = record["comparison_result"]
        report = record["challenger_report"]
        panel.sl05.validate_canonical_comparison_result_v1(comparison)
        panel.sl06.validate_canonical_champion_challenger_result_v1(report)
        eid = row["experiment_id"]
        _check(
            report["scores"] == {eid: score, ref_id: refscore}
            and report["champion_experiment_id"] == ref_id
            and comparison["left_experiment_id"] == ref_id
            and comparison["right_experiment_id"] == eid
            and report["champion_state"]["mutated"] is False,
            "COMPARISON",
        )
        unit = SimpleNamespace(research_loop_record=record)
        # Reconstruct again from the sealed source, independently of SL10's projected copy.
        before = panel._additional_suite(unit, row, points, data["reviewed"], windows=True)
        supplemental = panel._additional_suite(
            unit,
            row,
            points,
            data["reviewed"],
            windows=True,
            fixed_path=evidence.observations(row, grid, bars, cfg, policy["policy"]),
        )
        native_proof = record["robustness_evidence"]
        _check(
            all(
                native_proof[k] == supplemental[k]
                for k in (
                    "observations",
                    "test_results",
                    "evidence_dimensions",
                    "aggregate_status",
                    "failed_gates",
                )
            ),
            "REPLAY",
        )
        question = panel._shadow_question(record, row, supplemental)
        _check(comparison["overall_comparability"] == "COMPARABLE", "COMPARABILITY")
        reasons = list(question["unresolved_before_shadow"])
        if independent["uncertain"]:
            reasons.append("UNVERIFIED_DIMENSIONS")
        if eid != grid[primary]["experiment_id"]:
            reasons.append("NOT_TRAINING_PRIMARY")
        output.append(
            dict(
                blockers=reasons,
                plan=expected["plan"],
                experiment=eid,
                measurement=row["content_digest"],
                native=native_proof,
                original_input=before,
                supplemental=supplemental,
                audit=independent,
                comparison=comparison,
                challenger=report,
                question=question,
                loop_status=record["overall_status"],
                failure_ids=[f["failure_record_id"] for f in record["failure_records"]],
            )
        )
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            lock=lock_pin,
            packet=packet_pin,
            baseline=baseline["content_digest"],
            baseline_scores=baseline_scores,
            primary=grid[primary]["experiment_id"],
            trials=output,
            **({"xperp": policy["contract"]["xperp"]} if "xperp" in policy["contract"] else {}),
            questions=[r["plan"] for r in output],
            independent_measurement=False,
        )
    )


def read_role(result, orders, *, result_pin, slot, run):
    _offline()
    body = read(result, result_pin)
    _check(
        body["schema"] == VERSION
        and len(orders) == len(body["questions"])
        and all(body[k] == v for k, v in LIMITS.items()),
        "RESULT",
    )
    views = [
        plan.read_role(order[0], plan_pin=anchor, slot=slot, run=run)["body"]
        for order, anchor in zip(orders, body["questions"], strict=True)
    ]
    return sealed(
        dict(
            schema=VERSION,
            **LIMITS,
            role=views[0]["role"],
            case=views[0]["case"],
            native=views[0]["native"],
            **({"xperp": body["xperp"]} if "xperp" in body else {}),
            result=result_pin,
            primary=body["primary"],
            findings=[
                dict(
                    experiment=t["experiment"],
                    tests=t["supplemental"]["aggregate_status"],
                    comparison=t["comparison"]["overall_comparability"],
                    relative=t["question"]["research_recommendation"],
                    unresolved=t["audit"]["uncertain"],
                    blockers=t["blockers"],
                )
                for t in body["trials"]
            ],
        )
    )


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("metrics", "archive", "roles", "tests", "n1")
    _check(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "08b" else None)
        for k, v in start.routes(raw).items()
    }
