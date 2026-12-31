"""Isolated native measurement on a synthetic single-instrument five-role case."""

from copy import deepcopy
from dataclasses import asdict
import json
import math
from pathlib import Path
import pandas as pd
import pytest

from src.learning import stunde_null_research_review_v1 as x
from src.experiments.double_play_comparison_lock_v1 import sealed
from tests.ops import test_offline_trial_cycle_v1 as offline
from tests.learning import test_stunde_null_research_plan_v1 as first
from tests.learning import test_stunde_null_slot3_gaps_v1 as gap
from tests.learning.test_stunde_null_slot3_gaps_v1 import (
    approved as approved,
    case as case,
    env as env,
    five as five,
    n1_path_reservation as n1_path_reservation,
    NOW,
    iso,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def measure(c, args):
    cfg = deepcopy(c.cfg)
    params = args["strategy_params"]
    cfg["economic_evaluation_v1"]["strategy_params"] = params
    ident = x.plan._identity(args)
    eid = x.plan.sl02.derive_experiment_id_v1(ident["identity_digest"])
    hashes = x.native.native_research_input_hashes_v1(c.bars, cfg)
    return x.native._plain(
        x.native.measure_native_research_candidate_v1(
            candidate=dict(
                status="PROPOSED",
                experiment_identity=ident,
                experiment_id=eid,
                parameter_region=params,
            ),
            bars=c.bars,
            cfg=cfg,
            strategy_id="ma_crossover",
            strategy_version="v1",
            expected_dataset_sha256=hashes["dataset_sha256"],
            expected_config_sha256=hashes["config_sha256"],
            instrument_id=c.scope["instrument"],
            instrument_admission_mode=x._ADMISSION,
        ).receipt
    )


@pytest.fixture
def family(five, tmp_path, monkeypatch):
    c = five
    bars = offline._bars(960).drop(columns=["best_bid", "best_ask", "spread"])
    bars.index = pd.date_range("2023-11-13", periods=len(bars), freq="min", tz="UTC")
    bars["decision_time"] = bars.index
    prices = [
        100
        + 0.01 * min(i, 310)
        + 9 * math.sin(min(i, 310) / 23)
        + 0.105 * max(0, i - 310)
        + 2.4 * math.sin(max(0, i - 310) / 13)
        + 0.8 * math.sin(i / 6)
        for i in range(len(bars))
    ]
    for key in ("open", "close", "mark_price", "index_price"):
        bars[key] = prices
    bars["high"] = bars.close + 0.5
    bars["low"] = bars.close - 0.5
    cfg = json.loads(
        Path("config/research/github_scheduled_offline_research_v1.json").read_bytes()
    )["engine"]

    c.bars, c.cfg = bars, cfg
    source = x.native.native_research_input_hashes_v1(bars, cfg)
    args = asdict(
        gap.adv._identity_request(
            git_sha=c.run.sha,
            strategy_params=cfg["economic_evaluation_v1"]["strategy_params"],
            dataset_digest=source["dataset_sha256"],
            **x.native.native_research_identity_sources_v1(
                cfg,
                instrument_id=c.scope["instrument"],
                bars=bars,
                instrument_admission_mode=x._ADMISSION,
            ),
        )
    )
    ident = x.plan._identity(args)
    baseline = measure(c, args)
    score = baseline["runs"][0]["statistics"]["sharpe"]["value"]
    mem = gap.memories.canonical_record_payload(
        gap.memories.build_canonical_experiment_memory_record_v1(
            gap.memory._request(ident, created_at=iso(-1), metrics=dict(sharpe=score))
        )
    )
    half = dict(
        expected=1,
        threshold=5,
        unit="bps",
        meaning="PUBLIC_HALF_SPREAD",
        registered=iso(5),
        memory_digest=mem["integrity"]["content_sha256"],
    )
    choice = gap.plan(c)
    c.policy = sealed(
        dict(
            schema=gap.x.VERSION,
            mode="LEARNING",
            scope=c.scope,
            registered_ns=c.clock.time_ns(),
            dataset=ident["dataset_digest"],
            models={k: ident[v] for k, v in gap.x.sl.GAP_DIMENSION_IDENTITY_BINDINGS.items()},
            full=gap.metric("spread", 1, 5),
            half=half,
            currency="USDT",
            paper={"2": gap.binding(2), "5": gap.binding(5)},
            authority="NONE",
        )
    )
    c.frozen = gap.public.study_plan(
        c.base,
        c.run,
        choice,
        nomination_pin=choice["sha256"],
        mode="LEARNING",
        comparison_pin=c.policy["sha256"],
    )
    c.receipt = gap.ready(c)
    native = c.scope["native"]
    schedule = dict(native=native, kind="SWAP", tolerance_bps=5)
    fields = dict(
        scheduled_contract=schedule,
        source=gap.x.quote.ticker_url(native, "SWAP"),
        metric=gap.x.quote.METRIC,
        registered=iso(5),
        model_half_spread_bps=1,
        tolerance_bps=5,
        experiment_id=mem["experiment_id"],
        identity_digest=mem["experiment_identity"]["identity_digest"],
        memory_digest=half["memory_digest"],
    )
    row = dict(
        instId=native, instType="SWAP", ts=str((NOW + 6) * 1000), bidPx="9.99", askPx="10.01"
    )
    proof = dict(plan=fields, response_utf8=json.dumps(dict(code="0", data=[row])), received=iso(7))
    c.evidence = sealed(
        dict(
            study=c.frozen["sha256"],
            memory=mem,
            quote=proof,
            paper={str(i): gap.episode(c, i) for i in (2, 5)},
        )
    )
    c.clock.now = NOW + 23
    c.store = tmp_path / "comparisons"
    c.report = gap.evaluate(c)
    c.bind = gap.keep(c, c.report)
    c.clock.now = NOW + 30
    monkeypatch.setattr(x.start, "time_ns", c.clock.time_ns)
    c.history = dict(experiments=[mem], failures=[], as_of=iso(29), quote=c.report["body"]["quote"])
    c.orders = []
    for fast in (3, 4, 5):
        c.order = dict(
            field="STRATEGY",
            goal="Compare fast window against 10",
            case=c.report["sha256"],
            reference=args,
            variant=dict(args, strategy_params=dict(fast_window=fast, slow_window=50)),
            excluded=[ident["identity_digest"]],
            budget=1,
            hypothesis=f"hyp.fast.{fast}",
            family=mem["strategy_family"],
            regime="mixed",
            horizon=dict(
                start=bars.index[0].isoformat().replace("+00:00", "Z"),
                end=bars.index[-1].isoformat().replace("+00:00", "Z"),
            ),
            dataset=ident["dataset_digest"],
            known=iso(-60),
            history=iso(29),
            retest=None,
            policy=first.trial.canonical_robustness_policy_v1(),
            threshold=first.trial._digest("threshold"),
            stop="AFTER_ONE_OR_BLOCK",
            native=c.scope["native"],
            metric="sharpe",
            unit="ratio",
        )
        first.freeze(c)
        c.orders.append((c.p, c.q, c.h))
    c.design = sealed(
        dict(
            plans=[p["sha256"] for p, _, _ in c.orders],
            contract=x.CONTRACT,
            native=c.scope["native"],
            policy=offline.POLICY,
            selection="TRAIN_SHARPE_THEN_FAST_SLOW_ASC",
        )
    )
    c.kw = dict(bars=bars, cfg=cfg, run=c.run, report=c.report)
    c.lock = x.freeze(c.orders, c.design, design_pin=c.design["sha256"], **c.kw)
    grid = [measure(c, q["body"]["variant"]) for _, q, _ in c.orders]
    c.clock.now = NOW + 45
    c.packet = sealed(
        dict(
            lock=c.lock["sha256"],
            baseline=baseline,
            grid=grid,
            observed=iso(35),
            created=iso(36),
            reviewed=iso(37),
        )
    )
    return c


def review(c, packet=None, **change):
    m = c.packet if packet is None else packet
    return x.evaluate(
        c.orders,
        c.design,
        c.lock,
        m,
        lock_pin=c.lock["sha256"],
        packet_pin=m["sha256"],
        **dict(c.kw, **change),
    )


def test_review(family):
    c = family
    result = review(c)
    body = result["body"]
    views = [
        x.read_role(result, c.orders, result_pin=result["sha256"], slot=i, run=c.run)["body"]
        for i in (3, 1, 4, 2, 5)
    ]
    assert (
        len({v["result"] for v in views}) == 1 and len({v["role"]["session"] for v in views}) == 5
    )
    assert len(body["trials"]) == 3 and body["action"] == "HOLD"

    rows = body["trials"]
    assert body["primary"] == rows[0]["experiment"]
    assert [r["supplemental"]["aggregate_status"] for r in rows] == ["PASS", "PASS", "FAIL"]
    assert [r["audit"]["uncertain"] for r in rows] == [[], ["sortino"], ["sortino"]]
    assert "UNVERIFIED_DIMENSIONS" in rows[1]["blockers"]
    assert "MULTIPLE_TESTING_CONTROLS" in rows[-1]["supplemental"]["failed_gates"]
    assert all(r["loop_status"] != "LOOP_COMPLETE" for r in rows)
    for r in rows:

        def gaps(suite):
            return {k for k, v in suite["evidence_dimensions"].items() if v["status"] == "MISSING"}

        assert len(gaps(r["original_input"])) == 9 and not gaps(r["supplemental"])
        assert len(r["supplemental"]["test_results"]) == 27
        assert r["comparison"]["overall_comparability"] == "COMPARABLE"
        assert r["question"]["research_recommendation"] == "CHALLENGER_RESEARCH_PREFERRED"
        assert r["question"]["action"] == "HOLD"
        assert r["audit"]["splits"]["holdout"] == body["baseline_scores"]["holdout"]
    assert not body["economic_acceptance"] and body["authority"] == "NONE"
    for slot in (True, 0, 6):
        with pytest.raises(ValueError):
            x.read_role(result, c.orders, result_pin=result["sha256"], slot=slot, run=c.run)
    with pytest.raises(ValueError):
        x.read_role(result, c.orders[::-1], result_pin=result["sha256"], slot=3, run=c.run)


def test_wrong_family(family):
    c = family
    base = c.design["body"]
    for change in (
        dict(native="ETH-USDT-SWAP"),
        dict(native="ADA-USD-FUTURES"),
        dict(contract=dict(x.CONTRACT, volume="CONTRACTS")),
        dict(contract=dict(x.CONTRACT, metric="net_profit")),
        dict(selection="HOLDOUT"),
        dict(plans=base["plans"][:2]),
        dict(plans=base["plans"][::-1]),
        dict(plans=base["plans"][:1] * 3),
    ):
        d = sealed(dict(base, **change))
        with pytest.raises(ValueError):
            x.freeze(c.orders, d, design_pin=d["sha256"], **c.kw)
    for field in ("close", "index_price", "volume", "funding_rate", "mark_price", "is_final"):
        data = c.bars.copy()
        data.loc[data.index[1], field] = False if field == "is_final" else 999.0
        with pytest.raises(ValueError):
            review(c, bars=data)
    wrong = deepcopy(c.cfg)
    wrong["backtest"]["economic_research_execution_cost"]["fee_bps"] += 1
    with pytest.raises(ValueError):
        review(c, cfg=wrong)
    with gap.x.gate.offline_test_intake_v1("TESTNET"), pytest.raises(ValueError, match="OFFLINE"):
        review(c)


def test_wrong_receipt_and_timing(family):
    c = family
    data = c.packet["body"]
    for change in (
        dict(observed=iso(30)),
        dict(created=iso(34)),
        dict(reviewed=iso(46)),
        dict(reviewed=iso(36)),
        dict(grid=data["grid"][1:]),
        dict(grid=data["grid"][::-1]),
        dict(grid=[data["grid"][0]] * 3),
        dict(lock="a" * 64),
        dict(baseline=data["grid"][0]),
    ):
        with pytest.raises(ValueError):
            review(c, sealed(dict(data, **change)))
    for field, value in (
        ("instrument_id", "ETH-USDT-SWAP"),
        ("productive_apply_authorized", True),
        ("funding_unit_signal_is_actual_quantity", True),
        ("source_hashes", {}),
        ("parameters", {}),
        ("identity_digest", "a" * 64),
    ):
        fault = deepcopy(data)
        row = fault["grid"][0]
        row[field] = value
        row.pop("content_digest")
        row["content_digest"] = x.native.compute_content_sha256(row)
        with pytest.raises(ValueError):
            review(c, sealed(fault))
    corrupt = deepcopy(data)
    corrupt["grid"][0]["runs"][0]["equity"][5]["value"] += 1
    with pytest.raises(ValueError, match="RECEIPT"):
        review(c, sealed(corrupt))


def test_changed_reconstruction(family, monkeypatch):
    c = family
    original = x.evidence.observations
    seen = []

    def altered(*a):
        values = original(*a)
        seen.append(1)
        if len(seen) == 2:
            values["metrics"]["exposure"] += 0.1
        return values

    monkeypatch.setattr(x.evidence, "observations", altered)
    with pytest.raises(ValueError, match="FIXED_PATH_MISMATCH"):
        review(c)
    assert len(seen) == 2


def test_training_tie_does_not_depend_on_test_data(monkeypatch):
    from src.experiments import scheduled_research_evaluation_v1 as panel
    from scripts.ops import offline_trial_cycle_v1 as runner

    assert runner.panel.measured_training_key is x.panel.measured_training_key
    monkeypatch.setattr(panel, "_splits", lambda r: (None, {"train": {"sharpe": r["train"]}}))

    def choose(ids, scores):
        grid = [
            dict(experiment_id=k, train=v, parameters=dict(fast_window=f, slow_window=50))
            for k, v, f in zip(ids, scores, [30, 5, 20], strict=True)
        ]
        return min(grid, key=panel.measured_training_key)["parameters"]["fast_window"]

    assert choose("abc", [1.0, 1.0, 1.0]) == choose("cba", [1.0, 1.0, 1.0]) == 5
    assert choose("abc", [1.0, 1.0, 2.0]) == 20
    for invalid in [True, None, float("inf"), float("nan")]:
        with pytest.raises(ValueError, match="TRAIN_RANK"):
            choose("abc", [invalid, 1.0, 2.0])


def _round_trips(index, *trades):
    return dict(
        period_start=str(index[0]),
        period_end=str(index[-1]),
        return_observations=len(index),
        equity=[dict(timestamp=str(t), value=1000.0) for t in (index[0], *index)],
        closed_trade_quantities=[q for _, _, q in trades],
        closed_trade_intervals=[
            dict(entry_time=str(index[a]), exit_time=str(index[b]), quantity=q)
            for a, b, q in trades
        ],
    )


@pytest.mark.parametrize("side, probability", [(-1, 5 / 16), (1, 1.0)])
def test_reversal_and_terminal_costs(side, probability):
    clock = pd.date_range("2023-11-13", periods=4, freq="min", tz="UTC")
    bars = pd.DataFrame(dict(close=[100, 90, 80, 85]), index=clock)
    bars = bars.assign(mark_price=bars.close, high=bars.close + 1, low=bars.close - 1)
    run = _round_trips(clock, (0, 2, 2 * side), (2, 3, -3 * side))
    gross, size, delay = x.evidence._positions(run, bars)
    assert gross.tolist() == [200, 0, 400, 255]
    assert size.tolist() == [2 * side, 2 * side, -3 * side, 0]
    assert delay.tolist() == [20, 0, 25, 6]
    # First minute pays entry only. The reversal minute still earns the old side's move.
    assert x.evidence._sign_test(run, bars, 1, 0.001) == probability
    bars["mark_price"] = 100
    assert x.evidence._sign_test(run, bars, 1, 0.001) == 1.0


def test_invalid_signed_intervals():
    clock = pd.date_range("2023-11-13", periods=4, freq="min", tz="UTC")
    for q, other in [
        (0, 0),
        (True, 1),
        (1, True),
        (-1, 1),
        (math.nan, math.nan),
        (math.inf, math.inf),
        (-math.inf, -math.inf),
        ("1", 1),
    ]:
        run = _round_trips(clock, (0, 1, q))
        run["closed_trade_quantities"] = [other]
        with pytest.raises(ValueError, match="SIZE"):
            x.evidence._trade_intervals(run, clock)
    for trades in [((0, 2, 1), (1, 3, -1)), ((2, 1, -1),)]:
        with pytest.raises(ValueError, match="TRADE"):
            x.evidence._trade_intervals(_round_trips(clock, *trades), clock)
    run = _round_trips(clock, (0, 3, -1))
    with pytest.raises(ValueError, match="TRADE"):
        x.evidence._trade_intervals(run, clock[:-1])
    run["closed_trade_quantities"] = []
    with pytest.raises(ValueError, match="SIZE"):
        x.evidence._trade_intervals(run, clock)


def test_directional_holdout_and_gross_stress(family):
    # Isolate the calculators on identical balances. No modified receipt is admitted.
    c = family
    grid = deepcopy(c.packet["body"]["grid"])
    row = grid[0]
    runs = {run["split"]: run for run in row["runs"]}
    results = []
    for side in (1, -1):
        for name in ("full", "holdout"):
            run = runs[name]
            clock = x.panel._returns(run).index
            trades = [(0, len(clock) - 1, side)]
            if name == "full":
                trades = [(0, 60, side), (60, len(clock) - 1, -2 * side)]
            sample = _round_trips(clock, *trades)
            for key in ("closed_trade_quantities", "closed_trade_intervals"):
                run[key] = sample[key]
        args = row, grid, c.bars, c.cfg, offline.POLICY
        obs = x.evidence.observations(*args)
        audit = x._audit(*args, obs)
        assert not set(audit["uncertain"]) & {"turnover", "fee_drag", "exposure"}
        assert audit["metrics"]["fee_drag"] > 0
        equity = [point["value"] for point in runs["full"]["equity"][1:]]
        assert obs["metrics"]["exposure"] == pytest.approx(
            math.fsum(
                (1 if i < 60 else 2) * price / equity[i]
                for i, price in enumerate(c.bars.mark_price.iloc[:-1])
            )
            / len(equity)
        )
        # On minute 60 only the single unit held before the reversal is charged.
        adjusted = [runs["full"]["equity"][0]["value"]]
        debit = 0.0
        for i, value in enumerate(equity):
            if i and i % 60 == 0:
                rate = abs(c.bars.funding_rate.iloc[i]) + offline.POLICY["funding_shock"]
                debit += (1 if i == 60 else 2) * c.bars.mark_price.iloc[i] * rate
            adjusted.append(value - debit)
        returns = [b / a - 1 for a, b in zip(adjusted, adjusted[1:])]
        assert audit["stress"]["funding"] == pytest.approx(x._score(returns))
        results.append(audit)
    long, short = results
    assert long["stress"] == short["stress"]
    assert long["metrics"] == short["metrics"]
    assert long["wins"] > short["wins"]
    assert long["p_value"] < short["p_value"]
    obs["multiple_testing"]["p_value"] = long["p_value"]
    with pytest.raises(ValueError, match="SIGN_TEST"):
        x._audit(*args, obs)


def test_zero_volume_is_not_a_gap_or_permission_to_trade(family):
    c = family
    grid = deepcopy(c.packet["body"]["grid"])
    for row in grid:
        for run in row["runs"]:
            clock = x.panel._returns(run).index
            trades = [(0, 60, 1), (60, 120, -2)] if run["split"] == "full" else [(0, 30, -1)]
            for key, values in _round_trips(clock, *trades).items():
                if key in ("closed_trade_intervals", "closed_trade_quantities"):
                    run[key] = values
    row = grid[0]
    bars = c.bars.copy()
    args = row, grid, bars, c.cfg, offline.POLICY
    expected = x.evidence.observations(*args)
    volume = bars.columns.get_loc("volume")
    # Long held, short held, then flat. Zero volume changes neither costs nor exposure.
    bars.iloc[[1, 61, 121], volume] = 0
    assert x.evidence.observations(*args) == expected
    x._audit(*args, expected)
    for i in (0, 60, 120, 30):
        before = bars.iloc[i, volume]
        bars.iloc[i, volume] = 0
        with pytest.raises(ValueError, match="ZERO_VOLUME_EXECUTION"):
            x.evidence.observations(*args)
        with pytest.raises(ValueError, match="ZERO_VOLUME_EXECUTION"):
            x._audit(*args, expected)
        bars.iloc[i, volume] = before
    # A different control or a forced exit in the last minute also vetoes the family.
    other = next(r for r in grid[1]["runs"] if r["split"] == "full")
    sample = _round_trips(bars.index, (1, len(bars) - 1, -1))
    for key in ("closed_trade_intervals", "closed_trade_quantities"):
        other[key] = sample[key]
    with pytest.raises(ValueError, match="ZERO_VOLUME_EXECUTION_FULL"):
        x.evidence.observations(*args)
    bars.iloc[1, volume] = 100
    bars.iloc[-1, volume] = 0
    with pytest.raises(ValueError, match="ZERO_VOLUME_EXECUTION_FULL"):
        x.evidence.check_execution_volume(grid[1], bars)
    bars.iloc[-1, volume] = 100
    for v in (math.nan, math.inf, -1):
        bars.iloc[1, volume] = v
        with pytest.raises(ValueError, match="VOLUME"):
            x.evidence.observations(*args)
    with pytest.raises(ValueError, match="VOLUME_MISSING"):
        x.evidence.observations(row, grid, bars.drop(columns="volume"), c.cfg, offline.POLICY)


def test_funding_history_clock_and_missing_exposure(family):
    c = family
    grid = deepcopy(c.packet["body"]["grid"])
    row = grid[0]
    full = next(r for r in row["runs"] if r["split"] == "full")
    bars = c.bars.copy()
    clock = bars.index
    minute = 60000000000

    def at(i):
        return clock[0].value + i * minute

    events = [
        dict(at_ns=at(i), rate=rate, realized=paid, received_ns=at(1000), published_ns=None)
        for i, rate, paid in [
            (-1, "0.0001", "0"),
            (59, "-0.007", "0"),
            (179, "0.004", "-0.002"),
            (239, "-0.01", "0.001"),
        ]
    ]
    calendar = dict(events=events, known_ns=at(1001))
    for event in events:
        bars.loc[bars.index.as_unit("ns").asi8 > event["at_ns"], "funding_rate"] = float(
            event["rate"]
        )

    def evaluate(*trades):
        sample = _round_trips(clock, *trades)
        for key in ("closed_trade_quantities", "closed_trade_intervals"):
            full[key] = sample[key]
        args = row, grid, bars, c.cfg, offline.POLICY
        obs = x.evidence.observations(*args, calendar=calendar)
        checked = x._audit(*args, obs, calendar=calendar)
        return obs, checked

    for side in (-1, 1):
        obs, verified = evaluate((0, 59, side), (59, 179, -2 * side), (239, 400, side))
        trace = obs["funding_evidence"]
        assert trace["status"] == "MEASURED" and not trace["account_booking"]
        a, b, d = trace["events"]
        assert [e["interval_minutes"] for e in trace["events"]] == [60, 120, 60]
        assert [e["quantity_before"] for e in trace["events"]] == [side, -2 * side, 0]
        assert a["confirmation"] == "ZERO_RATE" and a["comparison"] == 0 and a["adverse_debit"] > 0
        assert a["scenario_rate"] == pytest.approx(0.0001 + offline.POLICY["funding_shock"])
        assert b["scenario_rate"] == pytest.approx(0.007 + offline.POLICY["funding_shock"])
        assert b["comparison"] == pytest.approx(-2 * side * bars.mark_price.iloc[179] * 0.002)
        assert not b["previous_known_before"] and d["adverse_debit"] == 0
        assert not a["matches_grid"] and "funding_sensitivity" in verified["metrics"]
        bad = deepcopy(obs)
        bad["funding_evidence"]["events"][0]["quantity_before"] = -2 * side
        with pytest.raises(ValueError, match="FUNDING_EVENT"):
            x.audit_funding(row, bars, offline.POLICY, bad, calendar)
    previous = obs["cost_stress"]["funding"]
    events[2]["realized"] = None
    assert trace["calendar"]["events"][2]["realized"] == "-0.002"
    events[1]["received_ns"] = None
    missing, _ = evaluate((0, 59, 1), (59, 179, -2), (239, 400, 1))
    assert missing["funding_evidence"]["status"] == "UNCONFIRMED"
    assert missing["funding_evidence"]["events"][1]["comparison"] is None
    assert missing["cost_stress"]["funding"] == previous
    assert missing["funding_evidence"]["events"][1]["previous_known_before"] is None
    events[2]["realized"] = "0.01"
    for status in ("NO_EXPOSURE", "NO_EVENT"):
        obs, checked = evaluate((239, 400, 1))
        assert obs["funding_evidence"]["status"] == status
        assert "funding" not in obs["cost_stress"] and "funding_sensitivity" not in obs["metrics"]
        assert "funding_sensitivity" in checked["uncertain"]
        assert "fee" in obs["cost_stress"] and "exposure" in checked["metrics"]
        del events[1:]
