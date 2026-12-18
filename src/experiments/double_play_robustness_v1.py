"""Step 16. Historical Paper stress evidence, then compatibility, never ranking."""

from collections import Counter
from dataclasses import replace
from decimal import Decimal as D
from math import isfinite, sqrt

from src.backtest.walkforward import _select_best_candidate
from src.experiments import canonical_comparison_ssot_v1 as sl05
from src.experiments import canonical_robustness_suite_v1 as sl04
from src.experiments import double_play_forecast_v1 as study
from src.experiments import scheduled_learning_cycle_v1 as cycle
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as digest
from src.experiments.double_play_memory_report_v1 import _utc
from src.ops.bounded_peaktrade_system_composition_v1.paper_market_liquidity_v1 import PaperBookV1


def require(ok, reason):
    if not ok:
        raise ValueError("ROBUSTNESS_" + reason)


def protocol():
    return dict(
        schema="double_play_robustness.v1",
        policy=sl04.canonical_robustness_policy_v1(),
        steps=list(sl04.REQUIRED_ROBUSTNESS_TESTS),
        dimensions=list(sl05.COMPARISON_DIMENSIONS),
        metrics=sl04.METRIC_DEFINITION_VERSION,
        compatibility=sl05.COMPARISON_CONTRACT_VERSION,
        clock="STEP15_ACCOUNT_EVENTS_ONE_RETURN_PER_PACKET_FIRST_INCLUDES_OPEN_LAST_INCLUDES_CLOSE",
        execution="FIXED_FILL_SENSITIVITY_NO_RESIZING_OR_PROMOTION",
        fee="ONE_ADDITIONAL_OBSERVED_FEE",
        slippage="ONE_ADVERSE_CONTRACT_TICK",
        spread="WIDEN_EACH_SIDE_BY_ONE_TICK_REPRICE_WITH_FEE",
        liquidity="REMOVE_BEST_LEVEL",
        latency="NEXT_NEW_BOOK_AFTER_FILL_NEVER_REUSE_PRIOR_QUOTE",
        funding="ACTUAL_DEADLINES_ONLY_REPORT_RESERVED_BOUNDS_SEPARATELY",
        risk="ADVERSE_MARK_JUMP_PER_OPEN_EXPOSURE_USING_SUITE_SEVERITY",
        regime="L8_PRE_SWITCH_REGIME",
        selection="PREVIOUS_COMPLETED_GRID_VS_FIRST_REGISTERED",
        sensitivity="ALL_STEP14_HORIZONS_FULL_CANDIDATE_REPLAY_NO_RESELECTION",
        fault_injection="ONE_MISSING_SIDE_PER_REPLAY_LOCKED_AND_OFF_GRID_PER_EXECUTION",
        additional_controls=list(sl04.DEFERRED_STATISTICAL_CONTROLS),
        statistical_status="DIAGNOSTIC_ONLY_ALREADY_SEEN",
        rank=False,
        authority="NONE",
    )


def select_grid(train):
    order = train["order"]
    require(
        len(order) == len(set(order)) == len(train["grid"])
        and set(order) == set(train["grid"])
        and len(order) > 1,
        "GRID",
    )
    scores = []
    for i, k in enumerate(order):
        item = train["grid"][k]
        values = [item[z] for z in ("sharpe", "max_drawdown", "total_return")]
        require(k == digest(item["parameters"]) and all(isfinite(x) for x in values), "PARAMETER")
        scores.append((i, *values, item["parameters"]))
    winner = _select_best_candidate(scores)[0]
    frozen = dict(
        training=train["digest"],
        known=train["completed"],
        selected=order[winner],
        fixed=order[0],
        scope=train["scope"],
    )
    return dict(**frozen, sha256=digest(frozen))


def walk_forward(rows):
    """Separate MA diagnostic. Do not mix its labels or evidence into the Paper arms."""
    windows = []
    trace = []
    used = set()
    last_end = None
    for i, row in enumerate(rows):
        require(
            row["digest"] == digest({k: v for k, v in row.items() if k != "digest"})
            and row["digest"] not in used
            and row["scope"] == rows[0]["scope"]
            and row["order"] == rows[0]["order"],
            "HISTORY",
        )
        used.add(row["digest"])
        begin = cycle._utc(row["start"])
        train = cycle._evidence(row, rows[:i])
        frozen = select_grid(train) if train else None
        # The test scores are never passed to select_grid.
        intervals = {(v["start"], v["end"], v["observations"]) for v in row["grid"].values()}
        require(len(intervals) == 1 and set(row["grid"]) == set(row["order"]), "WINDOW_GRID")
        start, end, n = next(iter(intervals))
        require(
            begin <= cycle._utc(start) < cycle._utc(end) < cycle._utc(row["completed"])
            and n > 0
            and all(digest(v["parameters"]) == k for k, v in row["grid"].items()),
            "WINDOW_CLOCK",
        )
        event = dict(
            case=row["case"],
            source=row["digest"],
            start=row["start"],
            known=row["completed"],
            eligible=bool(train),
            frozen=frozen,
        )
        trace.append(event)
        if train is None:
            event["reason"] = "NO_STRICTLY_PRIOR_COMPLETED_GRID"
            continue
        require(
            cycle._utc(frozen["known"]) < begin and (last_end is None or last_end < begin),
            "OVERLAP",
        )
        last_end = cycle._utc(end)
        chosen = row["grid"][frozen["selected"]]
        fixed = row["grid"][frozen["fixed"]]
        require(
            all(isfinite(item[k]) for item in (chosen, fixed) for k in ("sharpe", "total_return")),
            "TEST_SCORE",
        )
        windows.append(
            dict(
                frozen=frozen,
                test=row["digest"],
                start=start,
                end=end,
                chosen=chosen,
                fixed=fixed,
                difference=chosen["total_return"] - fixed["total_return"],
            )
        )
    owner = cycle._walk_forward(rows)
    require(
        len(windows) == len(owner["windows"])
        and all(
            x["test"] == y["test_digest"]
            and x["frozen"]["training"] == y["training_digest"]
            and x["chosen"]["parameters"] == y["parameters"]
            and x["chosen"]["sharpe"] == y["test_sharpe"]
            for x, y in zip(windows, owner["windows"], strict=True)
        ),
        "SELECTION",
    )
    body = dict(
        trace=trace, windows=windows, owner=owner, scope="RESEARCH_SELECTION_PROCEDURE_ONLY"
    )
    return dict(body=body, sha256=digest(body))


def check_walk(saved, rows):
    require(digest(saved) == digest(walk_forward(rows)), "WALK_READBACK")


def chronological(forecasts, comparison):
    """Rebuild the exact forecast, available prefix and scores for each clock."""
    cases = [
        dict(
            decision=p["decision"],
            packet=p,
            status="COMMON_EXIT",
            divergence=None,
            fill_cutoff=r["stamp"],
        )
        for p, r in zip(
            forecasts["packets"],
            [v for v in comparison["rows"] if v["cohort"] == "COMMON_EXIT"],
            strict=True,
        )
    ]
    sources = [r for r in comparison["rows"] if r["cohort"] == "COMMON_EXIT"]
    result = {}
    for seconds in study.signal.dp.HORIZONS:
        h = str(seconds)
        targets = [v for v in comparison["targets"] if v["horizon_seconds"] == seconds]
        rows = study.timeline(cases, sources, targets, seconds)
        require(
            digest(dict(rows=rows, summary=study.summarize(rows)))
            == digest(forecasts["horizons"][h]),
            "FUTURE",
        )
        path = []
        last = None
        for row in rows:
            frozen = row["frozen"]["body"]
            packet = frozen["entry"]
            train = frozen["training"]
            require(all(x["known"] < packet["observed"] for x in train), "LABEL_OVERLAP")
            item = dict(
                decision=packet["decision"],
                known_parents=len(train),
                frozen=row["frozen"]["sha256"],
                observed=packet["observed"],
                outcome=row["target"]["window_status"],
                latest=max((x["known"] for x in train), default=None),
                choice=row["choices"]["base"]["comparison"],
                score=row["scores"].get("base"),
            )
            if item["score"] is not None:
                item["known"] = row["target"]["known_at"]
                item["disjoint"] = last is None or item["observed"] > last
                if item["disjoint"]:
                    last = item["known"]
            path.append(item)
        result[h] = dict(
            rows=path,
            forecast_summary=study.summarize(rows),
            counts=dict(Counter(x["outcome"] for x in path)),
            evaluated=sum(x["score"] is not None for x in path),
            disjoint=sum(bool(x.get("disjoint")) for x in path),
        )
    return result


def horizon_contrast(clocks):
    # Same decisions across all three forecast horizons, not a stitched account.
    groups = [
        {r["decision"]: r for r in c["rows"] if r["score"] is not None} for c in clocks.values()
    ]
    shared = sorted(set.intersection(*(set(g) for g in groups)))
    out = {}
    for h, group in zip(clocks, groups, strict=True):
        scores = [group[key]["score"] for key in shared]
        out[h] = {
            key: str(sum(D(x[key]) for x in scores) / len(scores)) if scores else None
            for key in (
                "brier",
                "always_turn_net",
                "chosen_net",
                "delta",
                "missed_gain",
                "avoided_loss",
            )
        }
    return dict(decisions=shared, means=out, selection=None)


def reprice(book, side, qty, unit, rate):
    result = book.execution_v1(side, qty)
    if result is None:
        return None
    turnover = result[1] * unit
    return turnover * ((1 if side == "SELL" else -1) - rate)


def execution(fill, book, later, tick, unit, rate, mark):
    side = fill["side"]
    sign = 1 if side == "BUY" else -1
    qty = D(fill["quantity"])
    cash = reprice(book, side, qty, unit, rate)
    volume = D(fill["notional"])
    fee = D(fill["fee"])
    require(
        side in ("BUY", "SELL")
        and cash == -sign * volume - fee
        and volume * rate == fee
        and D(fill["mark_price"]) == mark
        and qty > 0,
        "EXECUTION",
    )
    bid, ask = book.bids[0][0], book.asks[0][0]
    require(bid > tick and ask > bid, "PRICE")
    wider = replace(
        book,
        bids=tuple((p - tick, q) for p, q in book.bids),
        asks=tuple((p + tick, q) for p, q in book.asks),
    )
    thin = replace(book, bids=book.bids[1:], asks=book.asks[1:])
    depth = thin.asks if sign > 0 else thin.bids
    available = sum((q for _, q in depth), D(0))

    def change(other):
        stressed = reprice(other, side, qty, unit, rate)
        return str(stressed - cash) if stressed is not None else None

    delayed = None
    if later is not None:
        require(
            later.book_time > fill["event_time_unix"] and later.observed >= later.book_time,
            "LATENCY",
        )
        delayed = dict(
            book=later.book_time,
            known=later.observed,
            source=later.source,
            delta=change(later.book) if later.observed < later.deadline else None,
        )
    return dict(
        fill=fill["fill_id"],
        qty=str(qty),
        side=side,
        turnover=str(volume),
        fee=str(fee),
        cash=str(cash),
        fee_delta=str(-fee),
        slippage_delta=str(-qty * unit * tick),
        bid=str(bid),
        ask=str(ask),
        mark=str(mark),
        spread_bps=str((ask - bid) * 10000 / mark),
        liquidity_spread_bps=str((ask - bid) * 20000 / (ask + bid)),
        widened_bps=str((ask - bid + 2 * tick) * 10000 / mark),
        spread_delta=change(wider),
        available=str(available),
        unfilled=str(max(D(0), qty - available)),
        liquidity_delta=change(thin),
        reverse_depth=thin.execution_v1("SELL" if sign > 0 else "BUY", qty) is not None,
        latency=delayed,
    )


def invalid_books(book, tick, lot):
    """Exhaust an input side, invert the spread and corrupt one price on the native grid."""
    bids = [[str(p), str(q)] for p, q in book.bids]
    asks = [[str(p), str(q)] for p, q in book.asks]
    errors = {}
    for name, levels in (
        ("gap", []),
        ("locked", [bids[0], *asks[1:]]),
        ("off_grid", [[str(book.asks[0][0] + tick / 2), asks[0][1]], *asks[1:]]),
    ):
        try:
            PaperBookV1.from_okx_v1(dict(bids=bids, asks=levels), tick=tick, lot=lot)
        except ValueError as exc:
            errors[name] = str(exc)
    require(set(errors) == {"gap", "locked", "off_grid"}, "BAD_BOOK_ACCEPTED")
    return errors


def returns(initial, levels):
    prior = initial
    result = []
    for value in levels:
        require(prior > 0 and value.is_finite(), "EQUITY")
        result.append(float((value - prior) / prior))
        prior = value
    return result


def metrics(values):
    down = sqrt(sum(min(x, 0) ** 2 for x in values) / len(values))
    losses = -sum(min(x, 0) for x in values)
    out = dict(
        sharpe=sl04._sharpe(values),
        max_dd=sl04._max_dd(values),
        sample_size=len(values),
        tail_risk=max(0.0, -min(values)),
    )
    if down:
        out["sortino"] = sum(values) / len(values) / down
    if losses:
        out["profit_factor"] = sum(max(x, 0) for x in values) / losses
    return out


def series(ctx, path, opening_book, policy):
    events = path["events"]
    initial = ctx["initial"]
    tick = ctx["contract"].tick_size
    unit = ctx["contract"].contract_size
    rate = ctx["points"][0].fee
    rows = []

    def add(i, fill, book, mark):
        later = next(
            (x for x in ctx["points"][i + 1 :] if x.book_time > fill["event_time_unix"]), None
        )
        deadline = (
            ctx["opening"]["costs"]["next_funding_unix"] if i < 0 else ctx["points"][i].deadline
        )
        x = execution(fill, book, later, tick, unit, rate, mark)
        if later and (later.deadline != deadline or later.observed >= deadline):
            x["latency"].update(delta=None, reason="FUNDING_PERIOD_CHANGED")
        x.update(
            time=fill["event_time_unix"],
            deadline=deadline,
            kind="OPENING"
            if i < 0
            else "VALUATION"
            if events[i]["action"] == "VALUE_BEFORE_ACTION"
            else events[i]["action"],
        )
        lot = ctx["contract"].min_qty
        qty = D(x["qty"])
        partial = ((book.asks[0][0], qty - lot),) if qty > lot else ()
        limited = replace(book, asks=partial) if x["side"] == "BUY" else replace(book, bids=partial)
        require(limited.execution_v1(x["side"], qty) is None, "PARTIAL_EXECUTED")
        x["short_by_one_lot"] = dict(available=str(qty - lot), filled=None)
        x.update(index=i, corruption=invalid_books(book, tick, ctx["contract"].min_qty))
        rows.append(x)

    opening = ctx["opening"]["fill"]
    add(-1, opening, opening_book, D(opening["mark_price"]))
    regimes = Counter()
    require(all(p.fee == rate and p.unit == unit for p in ctx["points"]), "CONTRACT")
    levels = []
    shocks = []
    risks = []
    deadlines = []
    severity = D(str(policy["crash_severity"]))
    for i, e in enumerate(events):
        point = ctx["points"][i]
        a = e["account"]
        require(
            ctx["markets"][i] == e["market"]
            and e["observed"] == point.observed
            and e["index"] == i
            and e["cursor"] == digest({k: v for k, v in e.items() if k != "cursor"})
            and (not i or events[i - 1]["cursor"] == e["parent"]),
            "EVENT",
        )
        if "fill" in e:
            add(i, e["fill"], point.book, point.mark)
        if e["action"] == "CLOSE":
            add(i, e["confirmation"]["fill"], point.book, point.mark)
        equity = D(a["equity"])
        pos = D(a["position"])
        held = D(a["booked_margin"])
        require(
            equity - held == D(a["free"]) and abs(pos) * point.mark * unit == D(a["notional"]),
            "MARGIN",
        )
        levels.append(equity)
        regime = (
            ctx["cycles"][i]["regime_pre"]
            if i == 0 or D(events[i - 1]["account"]["position"])
            else "FLAT"
        )
        regimes[regime] += 1
        adverse = equity - severity * D(a["notional"])
        shocks.append(adverse)
        risks.append(
            dict(
                index=i,
                regime=regime,
                margin_ratio=str(held / equity),
                observed=point.observed,
                known=e["known"],
                position=str(pos),
                allowance=a["exit_and_funding_allowance"],
                maintenance=a["maintenance"],
                jump_through_stop=bool(
                    pos
                    and (point.mark * (1 - severity if pos > 0 else 1 + severity) - D(a["stop"]))
                    * pos
                    <= 0
                ),
                adverse=str(adverse),
                free_after_jump=str(adverse - held),
                stop_crossed=e["prior_stop_crossed"],
                open_waits=len(e["waiting"]),
            )
        )
        if pos:
            require(D(e["known"]) < D(str(e["deadline"])) and D(a["funding"]) == 0, "FUNDING")
            deadlines.append(
                dict(
                    index=i,
                    side="LONG" if pos > 0 else "SHORT",
                    due=e["deadline"],
                    notional=a["notional"],
                    accrued=a["funding"],
                )
            )
    require(
        len(rows) == path["activity"]["fills"]
        and sum(D(x["fee"]) for x in rows) == D(events[-1]["account"]["fees"]),
        "FEES",
    )
    if path["terminal"]:
        require(
            len(events) == len(ctx["points"])
            and path["terminal_observed"] == events[-1]["observed"],
            "END",
        )
        levels[-1] = D(path["terminal"]["equity"])
        if "fill" in path["terminal"]:
            add(len(events) - 1, path["terminal"]["fill"], point.book, point.mark)
        require(levels[-1] - initial == D(path["net"]), "NET")
    values = returns(initial, levels)
    fields = metrics(values)
    turnover = sum(D(x["turnover"]) for x in rows)
    fees = sum(D(x["fee"]) for x in rows)
    duration = D(events[-1]["effective"]) - D(str(opening["event_time_unix"]))
    fields.update(
        turnover=float(turnover / initial),
        fee_drag=float(fees / initial),
        exposure=float(D(path["activity"]["market_seconds"]) / duration),
        regime_concentration=max(regimes.values()) / len(events),
    )
    stress = {}
    for axis in ("fee", "slippage", "spread", "liquidity"):
        changes = [D(0)] * len(events)
        for x in rows:
            delta = x[axis + "_delta"]
            if delta is None:
                break
            changes[max(0, x["index"])] += D(delta)
        else:
            acc = D(0)
            stressed = []
            for amount, value in zip(changes, levels, strict=True):
                acc += amount
                stressed.append(value + acc)
            stress[axis] = dict(delta=str(acc), **metrics(returns(initial, stressed)))
    fields["slippage_sensitivity"] = float(D(stress["slippage"]["delta"]) / initial)
    risk = dict(
        baseline=dict(max_dd=fields["max_dd"]),
        stressed=dict(max_dd=sl04._max_dd(returns(initial, shocks))),
    )
    regimes_obs = dict(regimes={name: dict(sample_size=n) for name, n in regimes.items()})
    for regime, record in regimes_obs["regimes"].items():
        subset = [v for v, r in zip(values, risks, strict=True) if r["regime"] == regime]
        record.update(mean_return=sum(subset) / len(subset), worst_return=min(subset))
    details = dict(
        contract_size=str(unit),
        tick=str(tick),
        fee_rate=str(rate),
        initial=str(initial),
        covered=len(events),
        planned=len(ctx["points"]),
        duration=str(duration),
        latency_repriced=sum(
            x["latency"] is not None and x["latency"]["delta"] is not None for x in rows
        ),
        funding_settlements=0,
        source="STEP15_BOOKS",
        fault_source="SYNTHETIC_AT_EACH_EXECUTION_ONLY",
        executions=rows,
        turnover=str(turnover),
        fees=str(fees),
        status=path["status"],
        net=path["net"],
        cost_scenarios=stress,
        regimes=regimes_obs,
        risk=risk,
        checkpoints=risks,
        open_deadlines=deadlines,
        activity=path["activity"],
        worst_free_after_jump=str(min(D(x["free_after_jump"]) for x in risks)),
        stop_observations=sum(x["stop_crossed"] for x in risks),
    )
    # Do not let a mechanical three-way split relabel already inspected packets.
    obs = dict(
        returns=values,
        metrics=fields,
        split_metrics={},
        risk_stress=risk,
        regime_stress=regimes_obs,
        missing_data_stress=dict(
            missing_fraction=sum("gap" in x["corruption"] for x in rows)
            / (len(rows) * (1 + len(events)))
        ),
        bad_tick_stress=dict(
            bad_tick_count=sum(k in x["corruption"] for x in rows for k in ("off_grid", "locked"))
        ),
        cost_stress=dict(baseline=fields, fee=stress["fee"], slippage=stress["slippage"]),
        spread_stress=dict(baseline=fields, stressed=stress["spread"]),
    )
    if "liquidity" in stress:
        obs["liquidity_stress"] = dict(baseline=fields, stressed=stress["liquidity"])
    return details, obs


_STEP16_PROTOCOL = "28f0cc32c71d116bb7d71b5e2ea6586ebb52a08339d249160feebdb5b28c2e8e"


def time_key(seconds):
    return _utc(int(D(str(seconds)) * 10**9))


def sensitivity(grid, primary, ctx, path, opening_book, policy, obs, details):
    require(
        list(grid) == list(study.signal.dp.HORIZONS) and digest(grid[primary]) == digest(path),
        "CENTER",
    )
    points = []
    for seconds, branch in grid.items():
        fields = (
            obs["metrics"]
            if seconds == primary
            else series(ctx, branch, opening_book, policy)[1]["metrics"]
        )
        points.append(
            dict(
                seconds=seconds,
                path=digest(branch),
                status=branch["status"],
                net=branch["net"],
                coverage=fields["sample_size"],
                sharpe=fields["sharpe"],
                activity=branch["activity"],
            )
        )
    details["sensitivity"] = dict(primary=primary, points=points, selection=None)
    if all(p["status"] == "COMPLETE" and p["coverage"] == len(ctx["points"]) for p in points):
        center = obs["metrics"]["sharpe"]
        obs["parameter_sensitivity"] = dict(center=dict(sharpe=center), points=points)
        if center:
            # Same worst relative deviation as the central neighbor check, lower is steadier.
            obs["metrics"]["parameter_stability"] = max(
                abs((center - p["sharpe"]) / center) for p in points
            )


def evaluate(ctx, role, path, pair, arm_ref, protocol_id, opening_book, created, grid, primary):
    require(role == path["role"] and role in ("baseline", "candidate"), "ARM")
    policy = sl04.canonical_robustness_policy_v1()
    details, obs = series(ctx, path, opening_book, policy)
    if role == "candidate":
        sensitivity(grid, primary, ctx, path, opening_book, policy, obs, details)
    else:
        details["sensitivity"] = dict(reason="ALWAYS_TURN_HAS_NO_FORECAST_HORIZON")
    arm = pair["arms"][role]
    identity = arm["identity"]
    require(
        arm["parameters"]["policy"]
        == dict(immediate_reopen="ALWAYS" if role == "baseline" else "ONLY_POSITIVE_EXPECTED_NET"),
        "VARIANT",
    )
    obs.update(measurement=digest(details), path=digest(path), protocol=protocol_id, role=role)
    refs = {
        k + "_ref": dict(kind=sl04.REF_KIND_IDENTITY_BOUND, digest=identity[k + "_digest"])
        for k in ("dataset", "split_policy", "cost_model", "risk_policy")
    }
    request = sl04.CanonicalRobustnessSuiteRequestV1(
        experiment_identity=identity,
        experiment_id=arm["experiment_id"],
        candidate_ref=arm_ref,
        **refs,
        seed=ctx["seed"],
        created_at=created,
        robustness_policy=policy,
        observations=obs,
        hypothesis_id=arm["parameters"]["question"],
        regime="PRE_SWITCH_AND_FLAT",
        parameter_region=arm["parameters"],
        promotion_intent=sl04.PROMOTION_INTENT_FORBIDDEN,
    )
    # Reconstruct only the pinned pre-I20 diagnostic under its original semantics.
    if protocol_id == _STEP16_PROTOCOL:
        result = sl04._build_evidence(request, historical=True)
    else:
        result = sl04.build_canonical_robustness_evidence_v1(request)
    evidence = sl04.canonical_record_payload(result)
    sl04.validate_canonical_robustness_evidence_v1(evidence)
    tests = evidence["test_results"]
    require([x["test_id"] for x in tests] == list(sl04.ALL_CATALOG_TESTS), "CATALOG")
    return dict(observations=obs, details=details, sl04=evidence, checks=checks(tests))


def checks(tests):
    limits = {
        "TRAIN_VALIDATION_HOLDOUT": "NO_UNTOUCHED_TEST",
        "WALK_FORWARD": "NO_PRIOR_INDEPENDENT_SESSION",
        "ROLLING_OOS": (
            "NO_INDEPENDENT_ROLLING_SERIES"
            if any(
                row["test_id"] == "ROLLING_OOS" and row["status"] == sl04.STATUS_BLOCKED
                for row in tests
            )
            else "LAST_PACKET_BLOCK_ONLY_SEE_FORECAST_CLOCKS"
        ),
        "PURGED_SPLIT": "LABEL_PURGE_ONLY_NO_INDEPENDENT_SPLIT",
        "EMBARGO": "NO_REGISTERED_EMBARGO",
        "MONTE_CARLO": "EVENT_RETURNS_ONLY",
        "BLOCK_BOOTSTRAP": "ONE_SESSION_BLOCKS_ONLY",
        "PARAMETER_SENSITIVITY": "FORECAST_HORIZONS_CANDIDATE_ONLY",
        "FEE_STRESS": "FIXED_TURNOVER",
        "SLIPPAGE_STRESS": "EXTRA_TICK_FIXED_VOLUME",
        "FUNDING_STRESS": "NO_DUE_SETTLEMENT",
        "LATENCY_STRESS": "LATER_QUOTES_ONLY_NO_DELAYED_ACCOUNT",
        "SPREAD_STRESS": "REPRICE_BOTH_SIDES_FIXED_QUANTITY",
        "LIQUIDITY_STRESS": "REMOVE_BEST_FULL_FILL_OR_UNKNOWN",
        "CRASH_SCENARIOS": "NO_CONFIRMED_GAP_FILL_OR_JOINT_PORTFOLIO",
        "MISSING_DATA_STRESS": "INJECTED_SIDE_GAP_REJECTED_BEFORE_DECISION",
        "BAD_TICK_STRESS": "INJECTED_PRICES_REJECTED_BEFORE_DECISION",
        "REGIME_STRESS": "PRE_SWITCH_OR_FLAT_ONE_SESSION",
        "RISK_STRESS": "NO_SIMULTANEOUS_PORTFOLIO",
        "MULTIPLE_TESTING_CONTROLS": "NO_FULL_SEARCH_FAMILY_OR_ALPHA",
    }
    require(list(limits) == list(sl04.REQUIRED_ROBUSTNESS_TESTS[:-1]), "CHECKS")
    return [
        dict(
            test_id=x["test_id"],
            status=x["status"],
            limit=limits[x["test_id"]],
            assessment="INJECTION_REJECTED"
            if x["test_id"] in ("MISSING_DATA_STRESS", "BAD_TICK_STRESS")
            else "OPEN"
            if x["status"].startswith("BLOCKED")
            else "STRESS_FAIL"
            if x["status"] == sl04.STATUS_FAIL
            else "DIAGNOSTIC_ONLY",
        )
        for x in tests
        if x["test_id"] in limits
    ]


def candidate(arm, context, session):
    evidence = arm["sl04"]
    sl04.validate_canonical_robustness_evidence_v1(evidence)
    path = arm["details"]
    obs = arm["observations"]
    end = context["end"] if path["status"] == "COMPLETE" else None
    return sl05.ComparisonCandidateV1(
        experiment_identity=evidence["experiment_identity"],
        experiment_id=evidence["experiment_id"],
        robustness_suite_version=evidence["robustness_suite_version"],
        metric_definitions=evidence["metric_definition_version"],
        time_horizon=dict(start=time_key(context["start"]), end=time_key(end)) if end else None,
        market_universe=[session["binding"]["native"]],
        evidence_refs=[
            dict(
                kind="ROBUSTNESS_EVIDENCE",
                ref=evidence["robustness_suite_identity"],
                digest=evidence["integrity"]["content_sha256"],
            ),
            dict(kind="PAPER_PATH", ref=evidence["candidate_ref"], digest=obs["path"]),
        ],
    )


def compare(arms, context, session, created):
    left, right = arms["baseline"], arms["candidate"]
    for role, arm in arms.items():
        obs = arm["observations"]
        require(
            obs["role"] == role
            and arm["sl04"]["observations_digest"]
            == sl04.compute_content_sha256(
                dict(
                    digest_algorithm=sl04.DIGEST_ALGORITHM,
                    digest_domain=sl04.ROBUSTNESS_DOMAIN + ".observations",
                    payload=sl04._canonicalize_tree("observations", obs),
                    schema_version=sl04.SCHEMA_VERSION,
                )
            )
            and arm["checks"] == checks(arm["sl04"]["test_results"])
            and obs["path"] == digest(session["paths"][role])
            and obs["measurement"] == digest(arm["details"])
            and arm["sl04"]["candidate_ref"] == context["arms"][role],
            "BOUND_ARM",
        )
    require(
        left["observations"]["protocol"] == right["observations"]["protocol"]
        and left["sl04"]["robustness_policy_digest"] == right["sl04"]["robustness_policy_digest"],
        "VERSION",
    )
    result = sl05.build_canonical_comparison_result_v1(
        sl05.CanonicalComparisonRequestV1(
            left=candidate(left, context, session),
            right=candidate(right, context, session),
            created_at=created,
        )
    )
    record = sl05.canonical_record_payload(result)
    sl05.validate_canonical_comparison_result_v1(record)
    if left["observations"]["protocol"] == _STEP16_PROTOCOL:
        # Project the recomputed pair into the pinned pre-I21 archive shape.
        record.pop("comparison_revision")
        record.pop("comparison_inputs")
        record.pop("integrity")
        record["integrity"] = {"content_sha256": sl05.compute_content_sha256(record)}
        sl05.validate_canonical_comparison_result_v1(record)
    reasons = []
    if record["overall_comparability"] != sl05.OVERALL_COMPARABLE:
        reasons.append("INCOMPATIBLE")
    if session["comparison"]["status"] == "UNPAIRED":
        reasons.append("INCOMPLETE_PATH")
    for role, arm in arms.items():
        if arm["sl04"]["aggregate_status"] != sl04.STATUS_PASS:
            reasons.append(role.upper() + "_ROBUSTNESS_INCOMPLETE")
    if session["controls"]["random_vs_candidate"]["status"] != "MATCHED":
        reasons.append("UNMATCHED_RANDOM_CONTROL")
    reasons.extend(["NO_UNSEEN_PERIOD", "NO_INDEPENDENT_EMBARGO", "NO_CALIBRATED_ACCEPTANCE"])
    return dict(
        sl05=record,
        decision="COMPARISON_REJECTED",
        reasons=reasons,
        ranking=None,
        authority="NONE",
        productive_apply_authorized=False,
    )


def assess(
    ctx,
    session,
    pair,
    spec,
    forecast,
    comparison,
    opening_book,
    archive,
    protocol_id,
    created,
    grid,
    primary,
):
    require(
        pair["split"]["seen"]
        and not pair["split"]["validation"]
        and not pair["split"]["untouched_test"]
        and pair["split"]["independent_embargo_seconds"] is None
        and spec["session"]
        == session["binding"]["session"]
        == forecast["session"]
        == pair["split"]["session"]
        and spec["start"] == ctx["opening"]["fill"]["event_time_unix"]
        and spec["end"] == ctx["points"][-1].observed,
        "SPLIT",
    )
    timing = chronological(forecast, comparison)
    arms = {
        role: evaluate(
            ctx,
            role,
            session["paths"][role],
            pair,
            spec["arms"][role],
            protocol_id,
            opening_book,
            created,
            grid,
            primary,
        )
        for role in ("baseline", "candidate")
    }
    verdict = compare(arms, spec, session, created)
    return dict(
        session=spec["session"],
        registration=forecast["registration"],
        history=archive,
        clocks=timing,
        horizon_contrast=horizon_contrast(timing),
        arms=arms,
        comparison=verdict,
        family=dict(
            registered_pairs=1,
            estimators=list(study.signal.ARMS),
            horizons=list(study.signal.dp.HORIZONS),
            controls=list(session["paths"]),
            correction="NO_PREDECLARED_ALPHA_OR_P_VALUE",
        ),
        limits=[
            "PREFIX_ONLY_IF_INCOMPLETE",
            "NO_PATH_REFIT_FROM_ISOLATED_WINDOWS",
            "NO_INDEPENDENT_SESSIONS",
            "NONUNIFORM_EVENT_CLOCK",
            "NO_PORTFOLIO_INFERENCE",
        ],
    )
