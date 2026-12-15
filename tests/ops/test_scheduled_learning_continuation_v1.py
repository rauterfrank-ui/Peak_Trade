"""Lernweg A, chronological separation, cold readback and native Meta reuse."""

import json
from itertools import count

import pandas as pd
import pytest

from src.experiments import scheduled_learning_continuation_v1 as follow
from src.experiments import research_public_spread_return_v1 as public
from tests.ops import test_admit_scheduled_learning_v1 as inputs
from tests.ops.test_admit_scheduled_learning_v1 import case as case
from tests.ops import test_scheduled_learning_research_v1 as native
from tests.ops import test_scheduled_core_learning_v1 as original
from tests.learning import test_ddo_double_play_producer_input_evidence_capture_v1 as producer


def event(monkeypatch, root, index, value, *, config="c", late=False):
    day = 8 + index
    with monkeypatch.context() as mp:
        mp.setattr(producer, "EVENT_UNIX", producer.EVENT_UNIX + index * 86400)
        data = original.captured_decision()
    b, _, _, receipt = data
    b.update(
        session=f"scheduled-{12 + index}-s1",
        source_digest=str(index + 1) * 64,
        observed_at=f"2025-09-{day:02d}T18:00:02Z",
        known_at=f"2025-09-{day:02d}T18:00:03Z",
    )
    receipt["shadow_decision"]["session_id"] = b["session"]
    receipt["exact_content_digest"] = b["source_digest"]
    receipt["market_observation"]["measurement"].update(
        log_return=value,
        horizon_start_time_utc=f"2025-09-{day:02d}T16:00:00Z",
        evaluation_time_utc=f"2025-09-{day:02d}T18:00:00Z",
    )
    stamp = f"2025-09-{day:02d}T18:00:04Z"
    path, _, _ = original._trial(root, data, stamp, config=config)
    return path, follow.forward_test(path, now=lambda: "2025-09-14T00:00:00Z" if late else stamp)


def test_next_trial_uses_frozen_parameter_before_updating_it(tmp_path, monkeypatch):
    folder = tmp_path.resolve()
    first, a = event(monkeypatch, folder, 0, 0.01)
    second, b = event(monkeypatch, folder, 1, -0.01)
    third, c = event(monkeypatch, folder, 2, 0.05)
    assert a["measurement"] is None
    assert b["measurement"]["source_plan"] == a["digest"]
    assert b["measurement"]["probability"] == 1 and b["measurement"]["brier"] == 1
    assert c["measurement"]["source_plan"] == b["digest"]
    assert c["measurement"]["probability"] == 0.5 and c["measurement"]["brier"] == 0.25
    assert c["model"]["baseline"] == 2 / 3 and c["model"]["n"] == 3
    assert c["paired_scores"] == dict(paired_n=2, context_loss=0.625, pooled_loss=0.625)
    assert c["measurement"]["stage_scores"]["bull_assessment"]["n"] == 2
    assert follow.forward_test(second) == b and follow.forward_test(third) == c
    plan = first / "core/forward.json"
    changed = follow.read_v1(plan)
    changed["model"]["baseline"] = 0
    plan.unlink()
    follow.publish_v1(plan, changed)
    with pytest.raises(ValueError, match="TRIAL_PARENT"):
        follow.forward_test(third)


@pytest.mark.parametrize("reason", ["flat", "late", "configuration"])
def test_unavailable_trials_are_never_used(tmp_path, monkeypatch, reason):
    event(
        monkeypatch,
        tmp_path.resolve(),
        0,
        0 if reason == "flat" else 0.1,
        config="d" if reason == "configuration" else "c",
        late=reason == "late",
    )
    _, result = event(monkeypatch, tmp_path.resolve(), 1, 0.2)
    assert result["measurement"] is None and result["model"]["n"] == 1


def paper_session(mp, day, rid):
    iso = f"2026-09-{day:02d}"
    mp.setattr(inputs, "RUN", inputs.Run(rid, inputs.RUN.sha, 1777777777 + day * 86400, 1))
    mp.setattr(inputs, "REF", f"dec-chain-{rid}")
    mp.setattr(inputs, "START", iso + "T12:00:00Z")
    mp.setattr(inputs, "END", iso + "T14:00:00Z")
    old = inputs.paper_case

    def changed(slot, mp):
        row = old(slot, mp)
        digest = f"{rid:064x}"
        row["episodes"][0]["digest"] = digest
        native.intake.review.read_paper_episode_outcome_v1()["outcome_digest"] = digest
        return row

    mp.setattr(inputs, "paper_case", changed)
    row, root = native.prepare(2, mp)
    r = native.research
    bars, _ = r._dataset()
    bars.index = pd.date_range(
        pd.Timestamp(iso + "T00:00:00Z") - pd.Timedelta(days=1), periods=len(bars), freq="min"
    )
    bars["bar_interval"] = "1min"
    if "decision_time" in bars:
        bars["decision_time"] = bars.index
    mp.setattr(r, "_dataset", lambda *args: (bars, dict(known=iso + "T15:00:00Z")))
    ticks = count()

    def now():
        return (
            (pd.Timestamp(iso + "T16:00:00Z") + pd.Timedelta(milliseconds=next(ticks) * 5))
            .isoformat()
            .replace("+00:00", "Z")
        )

    mp.setattr(r.scheduled, "now", now)
    mp.setattr(public, "_now", now)

    def quote(native, kind):
        return json.dumps(
            dict(
                code="0",
                data=[
                    dict(
                        instId=native,
                        instType=kind,
                        ts=str(pd.Timestamp(now()).value // 1000000),
                        bidPx="99",
                        askPx="101",
                    )
                ],
            )
        )

    mp.setattr(public, "_fetch_quote", quote)
    run = inputs.RUN
    item = row["episodes"][0]
    prepared = native.intake._paper(
        run, 2, row, item, native.intake.BASE / "receiver" / run.session(2), root
    )
    out = native.intake._consume(run, 2, row, item, root, prepared, research=True)
    assert out["status"] == "RESEARCH_VERIFIED"

    def replay():
        return native.intake._consume(run, 2, row, item, root, prepared, research=True)

    return root / "research", follow.read_v1(root / "research/chain.json"), replay


def test_two_actual_native_chains_consume_prior_failures(case, monkeypatch):
    with monkeypatch.context() as mp:
        a, first, _ = paper_session(mp, 1, 123)
    with monkeypatch.context() as mp:
        b, second, replay = paper_session(mp, 6, 124)
        assert replay()["status"] == "RESEARCH_VERIFIED"
        portfolio_probe(b, second)
        # The new request must reread the earlier receipt even after its own completion.
        source = a / "offline-ddo-research" / first["learning_digest"]
        check = first["evaluation"]
        receipts = source / "gvef/evidence/records"
        for original in (
            receipts / "system" / (check["receipt_id"] + ".json"),
            receipts / "domain" / (check["domain_receipt_id"] + ".json"),
            source / "follow-up-decisions" / (check["receipt_id"] + ".json"),
        ):
            moved = original.with_suffix(".missing")
            original.rename(moved)
            with pytest.raises(FileNotFoundError):
                replay()
            moved.rename(original)
        # Re-sealing a fabricated summary cannot replace the original pair.
        chain_path = a / "chain.json"
        tampered = follow.read_v1(chain_path)
        tampered["optimization_review"]["gvef"]["candidate"] = first["measurements"][2][
            "artifact_id"
        ]
        chain_path.unlink()
        follow.publish_v1(chain_path, tampered)
        with pytest.raises(ValueError, match="PRIOR_OPT_GVEF"):
            replay()
        chain_path.unlink()
        follow.publish_v1(chain_path, first)
        bound = follow.read_v1(source / "request.json")
        result = follow.read_v1(source / "result.json")
        archive = follow.NativeResearchExecutionArchiveV1(source / "native-archive")
        packets = [archive._read_packet(m["artifact_id"]) for m in first["measurements"]]
        with pytest.raises(ValueError, match="OPT_INPUT"):
            follow.optimization_review(
                source,
                dict(
                    bound,
                    optimization_admission=dict(
                        bound["optimization_admission"], external_effect_authorized=True
                    ),
                ),
                result,
                packets,
                None,
            )
        swapped = [packets[1], packets[0], packets[2]]
        with pytest.raises(ValueError, match="OPT_PARAMETERS_NOT_MEASURED"):
            follow.optimization_review(
                source, bound, result, swapped, first["optimization_review"]["gvef"]
            )
        result["first_search"]["candidates"][0]["search_priority_score"] += 1
        with pytest.raises(ValueError, match="OPT_SEARCH_REPLAY"):
            follow.optimization_review(
                source, bound, result, packets, first["optimization_review"]["gvef"]
            )

        (a / "chain.json").unlink()
        with pytest.raises(ValueError, match="PINNED_CAMPAIGN"):
            replay()
    review = second["optimization_review"]
    check = review["gvef"]
    assert check["required_domains"] == ["self_learning"]
    from src.evaluation.golden_vectors.integration.domain_result_binding_v1 import CONTRACTS

    assert set(check["excluded_domains"]) == set(CONTRACTS) - {"self_learning"}
    assert check["mechanism"] == "PASS" and check["economics"] == "BLOCKED"
    assert check["action"] == "SEARCH_ONCE"
    assert review["improvement_proven"] is review["productive_apply_authorized"] is False
    assert [r["stage"] for r in review["searches"]] == ["FIRST", "NEXT", "FOLLOW_UP"]
    assert [check["baseline"], check["candidate"]] == [
        m["artifact_id"] for m in second["measurements"][:2]
    ]
    assert second["prior_campaign"][0]["gvef_receipt"] == first["evaluation"]["receipt_id"]
    assert second["prior_campaign"][0]["optimization_digest"] == follow.digest_v1(
        first["optimization_review"]
    )
    for row, m in zip(review["searches"], second["measurements"], strict=True):
        assert row["actual"]["parameters"] == m["parameters"]
        assert row["actual"]["experiment_id"] == m["experiment_id"]
        assert row["measured_artifact"] == m["artifact_id"]
        assert row["meta_id"] and row["without_meta"]["matching_proposals"] == []
        assert row["selection_changed_by_meta"] is False
    assert first["optimization_review"]["searches"][0]["selection_changed_by_meta"] is None

    assert first["prior_campaign"] == []
    assert [r["learning_digest"] for r in second["prior_campaign"]] == [first["learning_digest"]]
    assert set(second["meta_bindings"][0]["experiment_ids"]) == {
        m["experiment_id"] for m in first["measurements"]
    }
    assert second["prior_campaign"][0]["gap"] == first["spread_return"]["gap_id"]
    assert first["spread_return"]["failure_ids"]
    with pytest.raises(ValueError, match="SL_TO_OPT_ADMISSION"):
        native.research.read_learning_research_chain_v1(b, second["learning_digest"])


def test_regime_review_retains_attribution_and_checks_label_clock(tmp_path, monkeypatch):
    from dataclasses import replace, asdict
    from tests.experiments.test_canonical_regime_aware_evaluation_v1 import _slices
    from src.experiments.scheduled_research_evaluation_v1 import regime_review

    work, _ = event(monkeypatch, tmp_path.resolve(), 0, 0.01)
    report = follow.read_v1(work / "core/intake.json")
    stamp = "2025-09-10T00:00:00Z"
    assert len(regime_review(work, stamp)["missing_families"]) == 10
    rows = [
        replace(s, decision_as_of=report["decision_as_of"], label_as_of=report["label_as_of"])
        for s in _slices()
    ]

    def review():
        digest = follow.digest_v1(
            dict(experiment=report["experiment_id"], slices=[asdict(s) for s in rows])
        )
        return regime_review(work, stamp, slices=rows, observation_digest=digest)

    outcome = review()
    assert outcome["status"] == "OFFLINE_REVIEW" and not outcome["source_authenticated"]
    rows[0] = replace(rows[0], label_as_of=stamp)
    with pytest.raises(ValueError):
        review()


def portfolio_probe(root, chain):
    from dataclasses import asdict
    from tests.experiments.test_canonical_portfolio_learning_v1 import _policy, _strategy_layer
    from src.experiments.scheduled_research_evaluation_v1 import portfolio_review, measured_panel

    key = chain["learning_digest"]
    completion = follow.read_v1(root / "completed" / (key + ".json"))
    archive = follow.NativeResearchExecutionArchiveV1(
        root / "offline-ddo-research" / key / "native-archive"
    )
    packets = [archive._read_packet(k) for k in completion["artifacts"]]
    stamp = completion["completed_utc"]
    panel = chain["research_panel"]
    assert len(panel["parameters"]) == 3 and len(panel["holdout_pairs"]) == 3
    assert all(t["unresolved"] for t in panel["trials"])
    assert all(
        "PARAMETER_SENSITIVITY"
        not in {
            g["test_id"]
            for g in t["supplemental"]["test_results"]
            if g["status"] == "BLOCKED_MISSING_CAPABILITY"
        }
        for t in panel["trials"]
    )
    assert (
        chain["portfolio_review"]["status"] == "UNBOUND_ALLOCATION_POLICY_AND_MEMBER_OBSERVATIONS"
    )
    pair = next(pair for pair in panel["holdout_pairs"] if pair["correlation"] is not None)
    packets = [p for p in packets if p[1]["experiment_id"] in {pair["left"], pair["right"]}]
    panel = measured_panel(packets, stamp)
    policy = _policy()
    observations = dict(
        diversification=0.4,
        concentration=0.5,
        portfolio_drawdown=-0.1,
        turnover=0.4,
        capacity=1200.0,
        allocation_stability=0.8,
        members={
            key: dict(
                weight=0.5,
                marginal_risk=0.04,
                risk_contribution=0.5,
                fee_drag=0.001,
                slippage=0.0005,
                strategy_layer=asdict(_strategy_layer()),
            )
            for key in (pair["left"], pair["right"])
        },
    )
    digest = follow.digest_v1(
        dict(panel=follow.digest_v1(panel), observations=observations, policy=asdict(policy))
    )

    def assess():
        return portfolio_review(
            packets,
            panel,
            stamp,
            policy=policy,
            observations=observations,
            observation_digest=digest,
        )

    outcome = assess()
    assert outcome["authority"] == "NONE" and outcome["record"]["applied_allocation"] is False
    observations["capacity"] = 3000.0
    with pytest.raises(ValueError, match="PORTFOLIO_OBSERVATIONS"):
        assess()


def test_equity_anchor_is_not_a_second_market_tick():
    from src.experiments.scheduled_research_evaluation_v1 import _returns

    t0, t1 = "2026-09-01T10:00:00Z", "2026-09-01T10:01:00Z"
    run = dict(
        equity=[dict(timestamp=t, value=p) for t, p in [(t0, 100), (t0, 100), (t1, 101)]],
        return_observations=2,
        period_start=t0,
        period_end=t1,
    )
    assert _returns(run).tolist() == pytest.approx([0, 0.01])
    run["equity"].append(dict(timestamp=t1, value=101))
    run["return_observations"] = 3
    with pytest.raises(ValueError, match="EQUITY"):
        _returns(run)


def test_unfavorable_stage_rate_changes_the_next_research_question():
    def case(index, side, hit):
        return dict(
            scope=dict(target="O4_CONFIRMED_DIRECTION_CORRECT"),
            case=str(index),
            experiment=str(index),
            decision=str(index),
            source=str(index),
            learning_digest=str(index),
            created_at=f"2026-09-0{index}T13:00:00Z",
            context={"bull_assessment": side},
            value=hit,
        )

    plans = []
    for i, (side, hit) in enumerate(
        [("confirmed", 1), ("candidate", 0), ("confirmed", 0), ("confirmed", 1)], 1
    ):
        row = case(i, side, hit)
        plans.append(follow._plan(row, row["created_at"], plans))
    assert plans[2]["next_hypothesis"]["recheck_stages"] == ["bull_assessment"]
    assert plans[3]["measurement"]["rechecked"]["bull_assessment"]["probability"] == 0.5
    assert plans[3]["action"] == "HOLD"


def test_mechanism_block_cannot_seed_next_campaign(case, monkeypatch):
    from src.evaluation.golden_vectors.evaluators.self_learning_v1 import SelfLearningEvaluatorV1

    with monkeypatch.context() as mp:
        mp.setattr(
            SelfLearningEvaluatorV1, "_authority_violation", lambda *_: "controlled rejection"
        )
        root, blocked, _ = paper_session(mp, 1, 123)
    assert blocked["optimization_review"]["gvef"]["action"] == "HOLD"
    assert len(blocked["optimization_review"]["searches"]) == 2
    with monkeypatch.context() as mp:
        _, later, _ = paper_session(mp, 6, 124)
    assert later["prior_campaign"] == []
    assert follow.read_v1(root / "chain.json") == blocked
