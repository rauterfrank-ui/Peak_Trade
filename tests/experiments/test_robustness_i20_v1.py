"""I20. Exercise actual SL04 producers, persisted failure records and consumers."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.experiments import canonical_automated_offline_research_loop_v1 as loop
from src.experiments import canonical_optimization_experiment_evidence_v1 as projection
from src.experiments import canonical_optimization_universe_experiment_plane_v1 as plane
from src.experiments import canonical_robustness_suite_v1 as r
from src.experiments import scheduled_research_evaluation_v1 as panel
from tests.experiments import test_canonical_automated_offline_research_loop_v1 as research
from tests.experiments import test_canonical_optimization_universe_experiment_plane_v1 as opt
from tests.experiments import test_canonical_robustness_suite_v1 as fixture

policy = r.canonical_robustness_policy_v1
build = r.build_canonical_robustness_evidence_v1
validate = r.validate_canonical_robustness_evidence_v1
error = r.RobustnessSuiteValidationError


def seal(row):
    row.pop("integrity")
    row["integrity"] = {"content_sha256": r.compute_content_sha256(row)}


@pytest.fixture(scope="module")
def record():
    return r.canonical_record_payload(build(fixture._request()))


@pytest.mark.parametrize("name", r.ALL_CATALOG_TESTS)
def test_individual_rehashed_result_cannot_replace_calculation(record, name):
    changed = deepcopy(record)
    item = next(t for t in changed["test_results"] if t["test_id"] == name)
    item["reason"] = "other"
    seal(changed)
    with pytest.raises(error, match="replay"):
        validate(changed)


@pytest.mark.parametrize("name", r.REQUIRED_EVIDENCE_DIMENSIONS)
def test_changed_dimension_is_detected_even_with_valid_outer_hash(record, name):
    changed = deepcopy(record)
    changed["evidence_dimensions"][name]["value"] += 1
    seal(changed)
    with pytest.raises(error):
        validate(changed)


@pytest.mark.parametrize(
    "field",
    [
        "aggregate_status",
        "failed_gates",
        "dataset_ref",
        "split_policy_ref",
        "cost_model_ref",
        "risk_policy_ref",
        "robustness_suite_identity",
        "robustness_policy_digest",
        "observations_digest",
        "evaluation_revision",
        "evidence_refs",
        "deterministic_randomness_contract",
        "observations",
        "robustness_policy",
        "created_at",
    ],
)
def test_summary_and_sources_are_rechecked(record, field):
    changed = deepcopy(record)
    if field.endswith("_ref"):
        changed[field]["digest"] = "0" * 64
    elif field == "observations":
        changed[field]["returns"][0] *= -1
    elif field == "robustness_policy":
        changed[field]["mc_num_runs"] += 1
    else:
        changed[field] = {
            "aggregate_status": "BLOCKED",
            "failed_gates": ["FEE_STRESS"],
            "created_at": "2026-02-31T12:00:00Z",
        }.get(field, "0" * 64)
    seal(changed)
    with pytest.raises(error):
        validate(changed)


@pytest.mark.parametrize(
    "name,value",
    [
        ("rolling_step", 0),
        ("rolling_test_size", 1),
        ("mc_block_size", True),
        ("min_split_size", 1.5),
        ("min_sample_size", -1),
        ("train_fraction", 0.75),
        ("crash_severity", 0),
        ("regime_min_share", -1),
        ("required_tests_for_pass", []),
        ("multiple_testing_correction", "OTHER"),
        ("historical_step16", True),
        ("cost_stress_sharpe_collapse_ratio", 1.01),
    ],
)
def test_invalid_or_reduced_policy_never_executes(name, value):
    with pytest.raises(error):
        build(fixture._request(robustness_policy={**policy(), name: value}))


def test_rolling_sees_intermediate_failure_and_respects_the_step():
    data = [0.02, -0.01] * 8 + [-0.01, -0.02] * 4 + [0.02, -0.01] * 4
    result = r._eval_rolling_oos({}, policy(), data)
    assert result["status"] == "FAIL"
    assert result["details"]["sharpes"] == pytest.approx(
        [r._sharpe(data[16:24]), r._sharpe(data[24:])]
    )
    assert (
        len(r._eval_rolling_oos({}, dict(policy(), rolling_step=4), data)["details"]["sharpes"])
        == 3
    )
    assert r._eval_rolling_oos(dict(split_metrics={}), policy(), data)["status"] == "BLOCKED"


def test_validation_is_not_skipped_on_a_good_holdout():
    obs = fixture._complete_observations()
    obs["split_metrics"]["validation"]["sharpe"] = 0
    assert r._eval_train_validation_holdout(obs, policy(), None)["status"] == "FAIL"
    obs["split_metrics"]["validation"]["sample_size"] = 1
    assert r._eval_train_validation_holdout(obs, policy(), None)["status"] == "BLOCKED"


def test_walk_forward_clocks_and_missing_samples():
    w = dict(
        selected_before="2026-01-01T00:00:00.000000001Z",
        test_start="2026-01-01T00:00:00.000000002Z",
        train_sharpe=1,
        test_sharpe=0.5,
        sample_size=4,
    )
    for windows in [[w, w], [dict(w, selected_before=w["test_start"])], [w, {}]]:
        with pytest.raises(error):
            r._eval_walk_forward(dict(walk_forward_windows=windows), policy())
    assert r._eval_walk_forward(dict(walk_forward_windows=[w]), policy())["status"] == "PASS"
    w["sample_size"] = 3
    for test in (r._eval_walk_forward, lambda obs, p: r._eval_rolling_oos(obs, p, None)):
        assert test(dict(walk_forward_windows=[w]), policy())["status"] == "BLOCKED"


def test_resampling_never_substitutes_another_method_or_discards_bad_draws():
    data = [0.01] * 15 + [0]
    simple = r._eval_monte_carlo(data, policy(), 7, method="simple", test_id="MONTE_CARLO")
    assert simple["status"] == "BLOCKED" and simple["details"] == dict(requested=16, completed=14)
    for size in (16, 17):
        block = r._eval_monte_carlo(
            data,
            dict(policy(), mc_block_size=size),
            7,
            method="block_bootstrap",
            test_id="BLOCK_BOOTSTRAP",
        )
        assert block["status"] == "BLOCKED"


def test_missing_or_repeated_crash_is_not_zero_drawdown(monkeypatch):
    def partial(returns, scenarios, fn):
        return SimpleNamespace(scenario_results=[SimpleNamespace(scenario=scenarios[0])] * 3)

    monkeypatch.setattr(r, "run_stress_test_suite", partial)
    assert r._eval_crash_scenarios([0.02, -0.01] * 16, policy(), 7)["status"] == "BLOCKED"


@pytest.mark.parametrize("axis", ["fee", "slippage", "funding", "latency", "spread", "liquidity"])
def test_costs_only_use_defined_relative_comparisons(axis):
    name = axis.upper() + "_STRESS"
    key = axis if axis in ("fee", "slippage", "funding") else None

    def check(base, stress):
        data = {"baseline": {"sharpe": base}, key or "stressed": {"sharpe": stress}}
        return r._eval_cost_axis(name, data, key, policy())["status"]

    assert check(1, 0.5) == "PASS"
    assert check(1, 0.499) == "FAIL"
    assert check(0, -1) == check(-0.1, -12) == "BLOCKED"


@pytest.mark.parametrize(
    "field,value",
    [
        ("alpha", 0),
        ("alpha", 1),
        ("p_value", -1),
        ("p_value", 1.1),
        ("family_size", True),
        ("family_size", 0),
    ],
)
def test_bonferroni_domains(field, value):
    data = fixture._complete_observations()["multiple_testing"]
    with pytest.raises(error):
        r._eval_multiple_testing({**data, field: value}, policy())


def test_overfit_correction_and_failure_readback(tmp_path):
    data = fixture._complete_observations()
    data["multiple_testing"].update(family_size=5)
    assert r._eval_multiple_testing(data["multiple_testing"], policy())["status"] == "PASS"
    data["multiple_testing"].update(family_size=6)
    store = loop.CanonicalFailureMemoryStoreV1(tmp_path / "failures")
    request = research._request(
        experiment_observations=research._observations(robustness_observations=data),
        failure_memory_store=store,
        experiment_memory_store=loop.CanonicalExperimentMemoryStoreV1(tmp_path / "runs"),
    )
    result = loop.run_canonical_automated_offline_research_loop_v1(request)
    assert result["overall_status"] == loop.LOOP_FAILED
    assert result["robustness_evidence"]["failed_gates"] == ["MULTIPLE_TESTING_CONTROLS"]
    (record,) = store.list_records()
    assert record["failure_class"] == "REJECTED_OVERFIT"
    loop.validate_failure_parent_v1(result["experiment_record"], record)
    assert record["experiment_id"] == result["selected_experiment_id"]


def test_blocked_is_incomplete_without_creating_failure():
    result = loop.run_canonical_automated_offline_research_loop_v1(
        research._request(
            experiment_observations=research._observations(robustness_observations={})
        )
    )
    assert result["overall_status"] == loop.LOOP_INCOMPLETE
    assert research._step_status(result)[loop.STEP_ROBUSTNESS] == loop.STEP_STATUS_INCOMPLETE
    assert not result["failure_records"]


def test_missing_measurements_flow_to_the_return_projection_without_synthetic_success(tmp_path):
    source = opt.export_learning_evidence_from_state_v1(opt._learning_state(tmp_path))
    req = opt._plane_request(source)
    raw = plane.run_optimization_universe_experiment_plane_v1(req)
    chain = raw["chain"]
    assert chain["robustness_evidence"]["observations"] == {}
    assert chain["proposal"]["robustness_status"] == "BLOCKED"
    evidence = projection.build_optimization_experiment_evidence_from_plane_v1(raw)
    slices = evidence["evidence_slices"]
    assert slices[projection.CLASS_ROBUSTNESS_EVIDENCE]["aggregate_status"] == "BLOCKED"
    assert set(slices[projection.CLASS_OOS_EVIDENCE]["test_statuses"].values()) == {
        "BLOCKED_MISSING_CAPABILITY"
    }
    measured = plane.run_optimization_universe_experiment_plane_v1(
        replace(req, robustness_observations=fixture._complete_observations())
    )
    assert measured["plane_identity"] != raw["plane_identity"]
    assert measured["chain"]["proposal"]["robustness_status"] == "PASS"
    with pytest.raises(plane.OptimizationUniverseExperimentPlaneError):
        plane.run_optimization_universe_experiment_plane_v1(
            replace(req, robustness_policy_digest="0" * 64)
        )
    with pytest.raises(ValueError):
        projection.build_optimization_experiment_evidence_from_plane_v1(
            dict(raw, chain=measured["chain"])
        )


@pytest.mark.parametrize(
    "kind", ["empty", "repeat", "different_center", "zero", "missing_center", "missing_axis"]
)
def test_parameter_grid_requires_distinct_inputs_and_a_measured_center(kind):
    data = fixture._complete_observations()["parameter_sensitivity"]
    if kind == "empty":
        data["points"] = []
    elif kind == "repeat":
        data["points"][1]["fast"] = 10
    elif kind == "different_center":
        data["center"]["fast"] = 11
    elif kind == "zero":
        data["center"]["sharpe"] = 0
    elif kind == "missing_center":
        del data["center"]
    else:
        del data["points"][0]["fast"]
    assert r._eval_parameter_sensitivity(data, policy())["status"] == "BLOCKED"


@pytest.mark.parametrize("bad", [-1, 1.1, True])
def test_bad_fractions_never_turn_into_zero(bad):
    with pytest.raises(error):
        r._eval_missing_data(dict(missing_fraction=bad), policy())


@pytest.mark.parametrize("bad", [-1, True, 0.5])
def test_bad_event_counts_and_loss_magnitudes(bad):
    with pytest.raises(error):
        r._eval_bad_tick(dict(bad_tick_count=bad), policy())
    with pytest.raises(error):
        r._eval_regime_stress(dict(regimes=dict(bull=dict(sample_size=bad))), policy())
    with pytest.raises(error):
        r._eval_risk_stress(dict(baseline=dict(max_dd=0), stressed=dict(max_dd=-1)), policy())


@pytest.mark.parametrize("gate,key", [("PURGED_SPLIT", "purge_bars"), ("EMBARGO", "embargo_bars")])
def test_missing_separation_cannot_be_a_measured_failure_or_success(gate, key):
    observed = dict(train_sharpe=1, test_sharpe=0.1, sample_size=16)

    def score(data):
        return r._eval_observation_gate(gate, data, policy(), missing_reason="absent")["status"]

    assert score(observed) == score({**observed, key: 0}) == "BLOCKED"
    assert score({**observed, key: 1}) == "FAIL"


def test_repeated_equity_clock_or_changed_split_summary_cannot_enter_panel():
    def run(name, start, stop):
        clock = [f"2026-01-01T00:00:{i:02}Z" for i in range(start, stop)]
        return dict(
            split=name,
            period_start=clock[0],
            period_end=clock[-1],
            closed_trade_intervals=[],
            return_observations=len(clock),
            equity=[dict(timestamp=t, value=100.0) for t in [clock[0], *clock]],
            statistics=dict(sharpe=dict(status="COMPUTED", value=0.0)),
        )

    rows = [run("full", 0, 12), run("train", 0, 4), run("validation", 4, 8), run("holdout", 8, 12)]
    panel._splits(dict(runs=rows))
    for name in ("full", "train", "validation", "holdout"):
        for problem in ("score", "clock", "nonfinite"):
            wrong = deepcopy(rows)
            row = next(x for x in wrong if x["split"] == name)
            if problem == "score":
                row["statistics"]["sharpe"]["value"] = 1
            elif problem == "clock":
                row["equity"][2]["timestamp"] = row["period_start"]
            else:
                row["equity"][2]["value"] = float("inf")
            with pytest.raises(ValueError):
                panel._splits(dict(runs=wrong))


def test_bad_observations_do_not_leave_a_persisted_experiment(tmp_path):
    data = fixture._complete_observations()
    data["multiple_testing"]["alpha"] = 2
    store = loop.CanonicalExperimentMemoryStoreV1(tmp_path / "runs")
    with pytest.raises(error):
        loop.run_canonical_automated_offline_research_loop_v1(
            research._request(
                experiment_observations=research._observations(robustness_observations=data),
                experiment_memory_store=store,
            )
        )
    assert not list(tmp_path.rglob("*.json"))


def test_holdout_windows_use_only_the_separately_executed_curve():
    holdout = [-0.01, -0.02] * 4 + [0.02, -0.01] * 4
    series = panel.pd.Series(holdout)
    metric = dict(sharpe=series.mean() / series.std(), sample_size=len(series))
    obs = dict(rolling_holdout_returns=holdout, split_metrics=dict(holdout=metric))
    for full in ([0.02, -0.01] * 32, [-0.02, -0.01] * 32):
        assert r._eval_rolling_oos(obs, policy(), full)["status"] == "FAIL"
    metric["sharpe"] = 0
    with pytest.raises(error):
        r._eval_rolling_oos(obs, policy(), full)


def test_archive_reviewer_refuses_spliced_observations():
    from scripts.ops.verify_double_play_robustness_i20_v1 import review_arm, digest

    data = fixture._complete_observations(measurement=digest({}))
    body = r.canonical_record_payload(build(fixture._request(observations=data)))
    arm = dict(sl04=body, observations=data, details={})
    source = dict(evidence=digest(body), regime={})
    assert review_arm(arm, source, policy())["status"] == "PASS"
    data["cost_stress"]["fee"]["sharpe"] = 0.01
    with pytest.raises(ValueError, match="I20_BINDING"):
        review_arm(arm, source, policy())


@pytest.mark.parametrize("kind", ["blocked", "failed", "passed"])
def test_historical_readback_never_creates_a_new_failure_or_pass(kind):
    observations = {
        "blocked": {},
        "failed": {"bad_tick_stress": {"bad_tick_count": 2, "max_abs_return": 0.9}},
        "passed": fixture._complete_observations(),
    }[kind]
    row = r.canonical_record_payload(build(fixture._request(observations=observations)))
    for field in ("observations", "robustness_policy", "evaluation_revision"):
        del row[field]
    row["robustness_suite_identity"] = r.derive_robustness_suite_identity_v1(
        **{
            k: row[k]
            for k in (
                "experiment_id",
                "candidate_ref",
                "robustness_policy_digest",
                "observations_digest",
                "seed",
                "metric_definition_version",
            )
        },
        evaluation_revision=None,
    )
    seal(row)
    if kind == "blocked":
        assert r.build_failure_records_for_failed_gates_v1(row) == ()
    else:
        with pytest.raises(error, match="replayable" if kind == "failed" else "unversioned"):
            r.build_failure_records_for_failed_gates_v1(row)
