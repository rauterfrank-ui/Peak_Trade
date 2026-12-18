"""I25. Exercise SL09 and both offline consumers with synthetic data only."""

from copy import deepcopy
from dataclasses import asdict, replace
from decimal import Decimal
from itertools import combinations
import json

import pandas as pd
import pytest

from src.experiments import canonical_portfolio_learning_v1 as owner
from src.experiments import scheduled_research_evaluation_v1 as scheduled
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1
from tests.experiments import test_canonical_portfolio_learning_v1 as canon
from tests.ops import test_double_play_synchronized_portfolio_v1 as trial
from tests.ops import test_scheduled_learning_continuation_v1 as continuation
from tests.ops.test_admit_scheduled_learning_v1 import case as case

build = owner.build_canonical_portfolio_learning_v1
validate = owner.validate_canonical_portfolio_learning_v1
invalid = owner.PortfolioLearningValidationError


def reseal(record):
    record.pop("integrity")
    record.pop("evaluation_identity")
    record["evaluation_identity"] = owner.derive_portfolio_learning_identity_v1(record)
    record["integrity"] = dict(content_sha256=owner.compute_content_sha256(record))


@pytest.mark.parametrize(
    "path,value",
    [
        (("member_results", 0, "weight"), 0.7),
        (("member_results", 0, "portfolio_component_status"), "WRONG"),
        (("member_results", 1, "strategy_layer", "signal_quality"), True),
        (("member_results", 1, "fee_drag"), None),
        (("member_results", 1, "slippage"), None),
        (("member_experiment_ids", 0), "a" * 64),
        (("portfolio_metrics", "concentration"), 0.4),
        (("portfolio_metrics", "capacity"), 0),
        (("pairwise_results",), []),
        (("pairwise_results", 0, "comparison_identity"), "f" * 64),
        (("pairwise_results", 0, "overall_comparability"), "REJECTED"),
        (("pairwise_results", 0, "rejection_reasons"), ["invented"]),
        (("evaluation_policy", "max_pairwise_abs_correlation"), 0.1),
        (("comparison_inputs",), None),
        (("comparison_inputs", "candidates", 0, "time_horizon"), None),
        (("comparison_inputs", "candidates", 0, "experiment_id"), "b" * 64),
        (
            ("comparison_inputs", "candidates", 1, "experiment_identity", "identity_digest"),
            "c" * 64,
        ),
        (("evidence_refs", 0, "ref"), "d" * 64),
        (("gate_failures",), ["max_turnover"]),
        (("overall_disposition",), owner.DISPOSITION_INELIGIBLE),
        (("overall_status",), owner.EVALUATION_REJECTED),
        (("can_submit_order",), True),
    ],
)
def test_resealed_record_requires_replay(path, value):
    record = owner.canonical_record_payload_v1(build(canon._request()))
    target = record
    for part in path[:-1]:
        target = target[part]
    if value is None:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    reseal(record)
    with pytest.raises(invalid):
        validate(record)


@pytest.mark.parametrize(
    "gate,bound,blocked",
    [
        ("max_pairwise_abs_correlation", 0.2, 0.19),
        ("max_concentration", 0.5, 0.49),
        ("min_diversification", 0.4, 0.41),
        ("max_abs_portfolio_drawdown", 0.08, 0.07),
        ("max_turnover", 0.3, 0.29),
        ("min_capacity", 5000, 5001),
        ("min_allocation_stability", 0.8, 0.81),
        ("max_risk_contribution", 0.5, 0.49),
    ],
)
def test_separate_inclusive_limits(gate, bound, blocked):
    req = canon._request()

    def evaluate(limit):
        return build(
            replace(
                req,
                policy=canon._policy(**{gate: limit}),
                pairwise=[replace(req.pairwise[0], correlation=-0.2, covariance=-0.0004)],
            )
        )

    good, bad = evaluate(bound), evaluate(blocked)
    assert good["overall_disposition"] == owner.DISPOSITION_ELIGIBLE
    assert bad["overall_disposition"] == owner.DISPOSITION_INELIGIBLE
    assert bad["gate_failures"] == [gate]
    for a, b in zip(good["member_results"], bad["member_results"], strict=True):
        assert a["strategy_layer"] == b["strategy_layer"]
        assert b["portfolio_component_status"] == owner.STATUS_INELIGIBLE
    assert not good["applied_allocation"] and not good["portfolio_learning_has_runtime_authority"]


@pytest.mark.parametrize(
    "changes",
    [
        dict(turnover=-1),
        dict(capacity=-1),
        dict(concentration=1.1),
        dict(policy=canon._policy(min_capacity=-1)),
        dict(turnover=True),
        dict(diversification=float("nan")),
        dict(allocation_stability=float("inf")),
        dict(capacity=2**53 + 1),
        dict(capacity=10**400),
        dict(created_at="2025-02-29T00:00:00Z"),
        dict(created_at="2024-12-30T23:59:59.999999999Z"),
    ],
)
def test_invalid_measurement_or_clock(changes):
    with pytest.raises(invalid):
        build(canon._request(**changes))


@pytest.mark.parametrize("correlation,covariance", [(0.2, -1), (-0.2, 1), (0.5, 0), (0, 0.1)])
def test_contradictory_moments(correlation, covariance):
    req = canon._request()
    with pytest.raises(invalid, match="signs"):
        build(
            replace(
                req,
                pairwise=[replace(req.pairwise[0], correlation=correlation, covariance=covariance)],
            )
        )


def test_phase_four_must_describe_the_actual_members():
    req = canon._request()
    members = [
        replace(m, candidate=replace(m.candidate, metric_definitions="other")) for m in req.members
    ]
    with pytest.raises(invalid, match="Phase 4"):
        build(replace(req, members=members))


def test_triangular_coverage_and_precedence():
    identities = [canon._identity(seed=i) for i in range(3)]

    def request():
        return canon._request(
            members=[canon._member(i, weight=1 / 3) for i in identities],
            pairwise=[canon._pair(a, b) for a, b in combinations(identities, 2)],
            evidence_refs=[
                dict(
                    kind="EXPERIMENT_RECORD",
                    ref=canon._experiment_id(i),
                    digest=canon._digest(str(k)),
                )
                for k, i in enumerate(identities)
            ],
            turnover=2,
        )

    req = request()
    row = build(req)
    assert row["gate_failures"] == ["max_turnover"]
    validate(json.loads(json.dumps(owner.canonical_record_payload_v1(row))))
    assert row == build(replace(req, members=req.members[::-1], pairwise=req.pairwise[::-1]))
    for pairs in (req.pairwise[:-1], req.pairwise + [canon._pair(identities[1], identities[0])]):
        with pytest.raises(invalid):
            build(replace(req, pairwise=pairs))
    identities[-1] = canon._identity(seed=2, fee_model_digest=canon._digest("different"))
    rejected = build(request())
    assert rejected["gate_failures"] == [owner.DISPOSITION_REJECTED_COMPARABILITY]
    assert (
        sum(p["overall_comparability"] == "COMPARABLE" for p in rejected["pairwise_results"]) == 1
    )
    assert all(
        m["portfolio_component_status"] == owner.DISPOSITION_REJECTED_COMPARABILITY
        for m in rejected["member_results"]
    )


@pytest.fixture(scope="module")
def result():
    return trial.run(*trial.inputs())


def deliver(index, report):
    return trial.study.deliver(index, report, trusted=report["sha256"], cutoff=251)


@pytest.mark.parametrize(
    "fault",
    [
        "ledger",
        "net",
        "status",
        "component",
        "allocation",
        "prior",
        "tape",
        "statement",
        "extra",
        "legacy",
    ],
)
def test_both_routes_replay_before_reading(result, fault):
    report = deepcopy(result)
    body = report["body"]
    part = body["portfolio"]["rise"]
    if fault == "ledger":
        body["ledgers"]["rise"]["frames"][0]["arms"]["all"]["free"] = "200"
    elif fault == "net":
        body["measured"]["body"]["results"]["rise"]["arms"]["all"]["net"] = "999"
        body["measured"]["sha256"] = trial.digest(body["measured"]["body"])
    elif fault == "status":
        body["status"] = "BLOCKED"
    elif fault == "component":
        part["record"]["member_results"][0]["fee_drag"] = 0.0
        reseal(part["record"])
        validate(part["record"])
    elif fault == "allocation":
        part["record"]["applied_allocation"] = True
    elif fault == "prior":
        next(iter(part["experiments"].values()))["component"] = "foreign"
    elif fault == "tape":
        body["inputs"]["observations"]["rise"].pop()
    elif fault == "statement":
        body["inputs"]["statements"].pop("drop")
    elif fault == "extra":
        body["can_submit_order"] = True
    else:
        del body["inputs"]
    report["sha256"] = trial.digest(body)
    index = {}
    with pytest.raises(ValueError):
        deliver(index, report)
    assert not index


@pytest.mark.parametrize("field", ["digest", "recipient", "status", "key"])
def test_conflicting_second_receipt_has_no_partial_effect(result, field):
    index = {}
    routes = deliver(index, json.loads(json.dumps(result)))
    assert all(fresh for _, fresh in routes.values())
    assert not any(fresh for _, fresh in deliver(index, result).values())
    second = routes["SEARCH_DECISION"][0]
    index = {second["key"]: dict(second, **{field: "other"})}
    before = deepcopy(index)
    with pytest.raises(ValueError, match="CONFLICT|RECEIPT"):
        deliver(index, result)
    assert index == before


def test_each_member_uses_its_own_peak_and_the_shared_capital(result):
    body = result["body"]
    for phase, p in body["portfolio"].items():
        frames = body["ledgers"][phase]["frames"]
        paired = body["measured"]["body"]["results"][phase]["paired"]["body"]
        metrics = p["record"]["portfolio_metrics"]
        assert metrics["diversification"] == 2 and metrics["concentration"] == 0.5
        assert metrics["turnover"] == float(Decimal(paired["turnover"]) / 200)
        for member in p["record"]["member_results"]:
            key = p["experiments"][member["experiment_id"]]["component"]
            rows = [f["arms"]["all"]["members"][key] for f in frames]
            assert member["fee_drag"] == float(sum(Decimal(r["fees"]) for r in rows) / 200)
            assert member["slippage"] == float(
                sum(Decimal(r["execution_cost"]) for r in rows) / 200
            )
            assert member["risk_contribution"] == float(max(Decimal(r["loss"]) for r in rows) / 50)
            assert member["marginal_risk"] == float(
                paired["contributions"][key]["additional_drawdown"]
            )


def test_late_portfolio_uses_original_measurements_and_later_knowledge(case, monkeypatch):
    root, chain, _ = continuation.paper_session(monkeypatch, 6, 124)
    key = chain["learning_digest"]
    follow = continuation.follow
    completed = follow.read_v1(root / "completed" / (key + ".json"))
    archive = follow.NativeResearchExecutionArchiveV1(
        root / "offline-ddo-research" / key / "native-archive"
    )
    packets = [archive._read_packet(k) for k in completed["artifacts"]]
    stamp = completed["completed_utc"]
    known = scheduled.core._utc(stamp) + pd.Timedelta(seconds=1)
    later = scheduled.core._z(known)
    pair = next(p for p in chain["research_panel"]["holdout_pairs"] if p["correlation"] is not None)
    selected = [p for p in packets if p[1]["experiment_id"] in (pair["left"], pair["right"])]
    panel = scheduled.measured_panel(selected, stamp)
    assert digest_v1(panel) != digest_v1(scheduled.measured_panel(selected, later))
    policy = canon._policy()
    data = dict(
        diversification=0.4,
        concentration=0.5,
        portfolio_drawdown=-0.1,
        turnover=0.4,
        capacity=1200.0,
        allocation_stability=0.8,
        members={
            k: dict(
                weight=0.5,
                marginal_risk=0.04,
                risk_contribution=0.5,
                fee_drag=0.001,
                slippage=0.0005,
                strategy_layer=asdict(canon._strategy_layer()),
            )
            for k in (pair["left"], pair["right"])
        },
    )

    def pin(raw, original):
        return digest_v1(dict(panel=digest_v1(original), observations=raw, policy=asdict(policy)))

    def assess(raw, original=panel, at=stamp):
        return scheduled.portfolio_review(
            selected,
            original,
            later,
            panel_at=at,
            observations=raw,
            policy=policy,
            observation_digest=pin(raw, original),
        )

    for fault in ("foreign", "extra", "missing", "role"):
        bad = deepcopy(data)
        member = bad["members"][pair["left"]]
        if fault == "foreign":
            bad["members"]["foreign"] = bad["members"].pop(pair["left"])
        elif fault == "extra":
            bad["authority"] = "LIVE"
        elif fault == "missing":
            member.pop("slippage")
        else:
            member["allocation_applied"] = True
        with pytest.raises(ValueError, match="PORTFOLIO_MEMBER"):
            assess(bad)
    with pytest.raises(ValueError, match="PORTFOLIO_OBSERVATIONS"):
        assess(data, dict(panel, economic_acceptance=0))
    with pytest.raises(ValueError, match="PORTFOLIO_OBSERVATIONS"):
        assess(data, at=scheduled.core._z(known + pd.Timedelta(seconds=1)))
    with pytest.raises(ValueError, match="PORTFOLIO_OBSERVATIONS"):
        scheduled.portfolio_review(selected, panel, stamp, policy=policy)
    review = scheduled.bind_study(
        root,
        kind="portfolio",
        data=data,
        source_digest=pin(data, panel),
        known_at=later,
        policy=policy,
    )
    assert review["review"] == assess(data)
    assert review["review"]["record"]["created_at"] == later
    assert not review["source_authenticated"] and not review["productive_apply_authorized"]
    assert follow.read_v1(root / "chain.json") == chain
    assert scheduled.read_late_reviews(root, packets, chain, stamp, known, None) == {}
    after = known + pd.Timedelta(nanoseconds=1)
    pinned = scheduled.read_late_reviews(root, packets, chain, stamp, after, None)
    assert pinned["portfolio"]["digest"] == digest_v1(review)
    assert scheduled.read_late_reviews(root, packets, chain, stamp, after, pinned) == pinned
    with pytest.raises(ValueError, match="STUDY_CHANGED"):
        scheduled.read_late_reviews(root, packets, chain, stamp, known, pinned)


@pytest.mark.parametrize("value", [True, "100", float("nan"), 0, -1])
def test_no_imputed_equity(value):
    first, last = "2026-09-01T10:00:00Z", "2026-09-01T10:01:00Z"
    run = dict(
        period_start=first,
        period_end=last,
        return_observations=2,
        equity=[dict(timestamp=t, value=p) for t, p in [(first, 100), (first, value), (last, 101)]],
    )
    with pytest.raises(ValueError, match="EQUITY"):
        scheduled._returns(run)


def test_explicit_sl05_compatibility_is_replayed():
    from src.experiments.canonical_comparison_ssot_v1 import CompatibilityRuleV1

    req = canon._request()
    a, b = req.members
    version = "canonical_robustness_suite_v1_compat"
    b = replace(b, candidate=replace(b.candidate, robustness_suite_version=version))
    req = replace(req, members=[a, b])
    assert build(req)["overall_disposition"] == owner.DISPOSITION_REJECTED_COMPARABILITY
    contract = owner.ComparisonCompatibilityContractV1(
        contract_version="canonical_comparison_compatibility.v1",
        rules=(
            CompatibilityRuleV1("robustness_suite_version", req.robustness_suite_version, version),
        ),
    )
    row = owner.canonical_record_payload_v1(build(replace(req, compatibility_contract=contract)))
    assert row["overall_disposition"] == owner.DISPOSITION_ELIGIBLE
    validate(json.loads(json.dumps(row)))
    row["comparison_inputs"]["compatibility_contract"] = None
    reseal(row)
    with pytest.raises(invalid):
        validate(row)


def test_closed_trade_overlap_requires_positive_duration():
    from scripts.ops.verify_portfolio_learning_i25_v1 import overlap

    def trade(start, end):
        return dict(entry_time=f"2026-09-01T10:0{start}:00Z", exit_time=f"2026-09-01T10:0{end}:00Z")

    assert not overlap([trade(1, 3)], [trade(3, 5)])
    assert not overlap([], [trade(3, 5)])
    assert overlap([trade(1, 3), trade(6, 8)], [trade(3, 7)])
