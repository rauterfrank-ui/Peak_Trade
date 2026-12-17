"""I11. Real SL11 readers, isolated inputs. No registration or slot execution."""

from dataclasses import replace
from decimal import Decimal as D

import pytest

from src.experiments import double_play_meta_loops_v1 as loop
from src.experiments import double_play_meta_questions_v1 as study
from src.experiments.double_play_feedback_v1 import digest, sealed
from src.experiments.double_play_offline_cycle_v1 import plain
from tests.experiments.test_canonical_research_result_to_meta_input_v1 import _source
from tests.ops.test_double_play_meta_questions_v1 import SCOPE, pair, setup_pair


def choice(lane, *, budget=1, mode=None):
    if lane == "B":
        inputs = [_source(seed)[0] for seed in (12, 13, 14)]
        req = replace(_source()[1], budget=budget, created_at="2026-08-18T16:01:00Z")
        policy = study.meta.canonical_meta_learning_policy_v1()
        v = dict(
            authority="NONE",
            training_allowed=False,
            ack=digest("ack"),
            development=[dict(loop=plain(i.research_loop_record), published_ns=1) for i in inputs],
        )
        if mode == "role":
            v["development"][0]["role"] = "INDEPENDENT"
        if mode == "duplicate":
            v["development"].append(v["development"][0])
        if mode == "late":
            v["development"][0]["published_ns"] = 10**19
        if mode == "register":
            v["registration_allowed"] = True
        p = sealed(
            dict(
                rule=study.RULE,
                lane="B",
                metric="BRIER",
                unit="1",
                cohort=digest(SCOPE),
                policy=digest(plain(policy)),
                search=digest(plain(req)),
                budget=budget,
                seed=req.seed,
                archived=digest({}),
                feedback21=digest("21"),
                view=digest(v),
                frozen_ns=1,
                gaps=[],
            )
        )
        return loop.question(
            p,
            v,
            trusted_plan=p["sha256"],
            trusted_evidence=digest(v),
            inputs=inputs,
            request=req,
            policy=policy,
            created_at=req.created_at if mode == "clock" else "2026-08-18T16:00:00Z",
            archived={},
        )
    p, h = setup_pair(budget=budget)
    base = min(p["candidates"], key=lambda c: digest([p["seed"], c["id"]]))
    h["pairs"] = [pair(c["feature"]) for c in p["candidates"]]
    for v in h["pairs"]:
        if (v["request"]["body"]["scope"]["feature"] == base["feature"]) != (mode == "same"):
            f = v["finding"]["body"]
            f["variant"]["brier"] = "0.25"
            f["brier_reduction"] = "0"
            v["finding"] = sealed(f)
    if mode == "role":
        h["role"] = "INDEPENDENT"
    if mode == "register":
        h["registration_allowed"] = True
    if mode == "missing":
        h["pairs"].pop()
    return loop.question(sealed(p), sealed(h), trusted_plan=digest(p), trusted_evidence=digest(h))


def measurement(a, loss):
    cutoff = a["body"]["cutoff_ns"]
    return dict(
        authority="NONE",
        productive_apply_authorized=False,
        training_allowed=False,
        lane=a["body"]["lane"],
        role="DEVELOPMENT",
        cohort=digest(SCOPE),
        metric="BRIER",
        unit="1",
        registered_ns=cutoff + 1,
        observed_ns=cutoff + 2,
        known_ns=cutoff + 3,
        observations=digest("same"),
        results=[
            dict(
                draft=d["sha256"],
                observations=digest("same"),
                registration=digest(["reg", i]),
                artifact=digest(["data", i]),
                loss=loss if d["body"]["with_meta"] else "0.5",
            )
            for i, d in enumerate(a["body"]["drafts"])
        ],
        agenda=a["sha256"],
    )


def deliver(a, r):
    return loop.feedback(
        a, trusted_agenda=a["sha256"], receipt=sealed(r), trusted_receipt=digest(r)
    )


def readback(rows, lane, at):
    return loop.consume(
        rows, trusted=[p["sha256"] for p in rows], lane=lane, cohort=digest(SCOPE), cutoff_ns=at
    )["body"]


@pytest.mark.parametrize("lane", ["B", "C"])
@pytest.mark.parametrize(
    "loss,action",
    [("0.8", "REVIEW_DETERIORATION"), ("0.5", "REVIEW_NO_GAIN"), ("0.1", "NEEDS_INDEPENDENT_TEST")],
)
def test_changed_choice_measured_then_read_once(lane, loss, action):
    a = choice(lane)
    b = a["body"]
    assert (
        b["status"] == "CHOICE_CHANGED" and len(b["added"]) == len(b["removed"]) == b["budget"] == 1
    )
    assert (
        loop.feedback(a, trusted_agenda=a["sha256"])["body"]["status"]
        == "WAIT_FOR_PAIRED_MEASUREMENT"
    )
    if lane == "B":
        assert b["route"] and b["control"] != b["actual"]
    r = measurement(a, loss)
    result = deliver(a, r)
    assert result["body"]["independent_improvement"] is None
    got = readback([result, result], lane, r["known_ns"] + 1)
    assert len(got["received"]) == 1 and got["received"][a["sha256"]]["action"] == action
    assert not any(
        got[k] for k in ("registration_allowed", "training_allowed", "productive_apply_authorized")
    )


@pytest.mark.parametrize("lane", ["B", "C"])
def test_no_budget_no_measurement(lane):
    a = choice(lane, budget=0)
    assert not a["body"]["drafts"]
    assert loop.feedback(a, trusted_agenda=a["sha256"])["body"]["status"] == "WAIT_BUDGET"


@pytest.mark.parametrize("mode,status", [("same", "SAME_CHOICE"), ("missing", "CHECK_MEASUREMENT")])
def test_no_effect_without_pair(mode, status):
    a = choice("C", mode=mode)
    assert loop.feedback(a, trusted_agenda=a["sha256"])["body"]["status"] == status
    with pytest.raises(ValueError):
        deliver(a, measurement(a, "0.1"))


@pytest.mark.parametrize(
    "lane,mode",
    [
        ("B", "clock"),
        ("B", "duplicate"),
        ("B", "late"),
        ("B", "role"),
        ("C", "role"),
        ("B", "register"),
        ("C", "register"),
    ],
)
def test_ineligible(lane, mode):
    with pytest.raises(ValueError):
        choice(lane, mode=mode)


@pytest.mark.parametrize(
    "mode",
    [
        "no_pair",
        "swapped",
        "role",
        "early",
        "apply",
        "authority",
        "observation",
        "negative",
        "training",
        "budget",
    ],
)
def test_mixed_or_prohibited_evidence(mode):
    a = choice("C")
    r = measurement(a, "0.8")
    if mode == "no_pair":
        r["results"].pop()
    if mode == "swapped":
        r["agenda"] = digest("B")
    if mode == "role":
        r["role"] = "INDEPENDENT"
    if mode == "early":
        r["registered_ns"] = a["body"]["cutoff_ns"]
    if mode == "apply":
        r["productive_apply_authorized"] = True
    if mode == "authority":
        r["authority"] = "LIVE"
    if mode == "training":
        r["training_allowed"] = True
    if mode == "observation":
        r["results"][0]["observations"] = digest("other")
    if mode == "negative":
        r["results"][0]["loss"] = "-1"
    if mode == "budget":
        a = sealed(dict(a["body"], budget=0))
        r["agenda"] = a["sha256"]
    with pytest.raises(ValueError):
        deliver(a, r)


def test_wrong_lane_knowledge_time_and_disagreeing_second_receipt():
    a = choice("C")
    r = measurement(a, "0.8")
    v = deliver(a, r)
    with pytest.raises(ValueError):
        readback([v], "B", r["known_ns"] + 1)
    with pytest.raises(ValueError):
        readback([v], "C", r["known_ns"])
    with pytest.raises(ValueError):
        readback([v, deliver(a, measurement(a, "0.2"))], "C", r["known_ns"] + 1)


def test_overlap_uses_full_prior_window_and_resolution():
    rows = [dict(start=i, resolved=j) for i, j in [(1, 3), (2, 5), (5, 7), (6, 9), (9, None)]]
    assert loop.disjoint(rows, 9) == [rows[0], rows[2]]
    assert loop.disjoint(rows, 10) == [rows[1], rows[3]]
    assert loop.disjoint(rows, 3) == []


def test_beta_same_observations_measured_loss():
    model = dict(alpha=4, beta=3, wins=3, n=5, parents=list("abcde"), probability=str(D(4) / 7))
    item = dict(
        decision="d",
        forecast=sealed(dict(models=dict(side=model))),
        label=dict(close_advantage="1"),
        scores=dict(side=dict(brier=str((D(4) / 7 - 1) ** 2))),
    )
    r = loop.bayesian(dict(rows=[item]))[0]
    assert r["status"] == "HIGHER_LOSS" and r["empirical"] == "0.6"
    item["forecast"]["body"]["models"]["side"]["wins"] = 4
    with pytest.raises(ValueError):
        loop.bayesian(dict(rows=[item]))


def test_adverse_results_kept_once_missing_is_not_zero():
    rows = [
        dict(decision=str(i), **loop.score("0.25", x))
        for i, x in enumerate(["0.5", None, "0.25", "0"])
    ]
    g = loop.review("BAYES", {}, rows)
    assert g["body"]["paired"] == 3
    assert loop.research_return(dict(cases=[]), [g])["body"]["counts"] == dict(
        REVIEW_DETERIORATION=1, CHECK_MEASUREMENT=1, REVIEW_NO_GAIN=1, NEEDS_INDEPENDENT_TEST=1
    )
    with pytest.raises(ValueError):
        loop.research_return(dict(cases=[]), [g, g])
    rows[0]["status"] = "LOWER_LOSS"
    with pytest.raises(ValueError):
        loop.review("BAYES", {}, rows)


@pytest.mark.parametrize("invalid", ["NaN", False, "-0.01", 1.01, float("inf")])
def test_not_a_probability_loss(invalid):
    with pytest.raises(ValueError):
        loop.score(invalid, 0)


@pytest.mark.parametrize(
    "old,expected",
    [
        (None, "ELIGIBLE"),
        ({"resolved": 4}, "ELIGIBLE"),
        ({"resolved": 5}, "TARGET_OVERLAP"),
        ({"resolved": 6}, "TARGET_OVERLAP"),
        ({"resolved": None}, "TARGET_OVERLAP"),
    ],
)
def test_prevent_reusing_target_even_at_boundary(old, expected):
    assert loop.target_eligibility(dict(status="PAIRED"), 5, old) == expected
    assert loop.target_eligibility(dict(status="NO_MATCH"), 5, old) == "NO_MATCH"


def test_rejected_overlap_preserved_only_as_diagnostic():
    row = dict(
        decision="a",
        target="TARGET_OVERLAP",
        train_purged=loop.score("0.2", "0.1"),
        **loop.score(None, None),
    )
    group = loop.review("TURNOVER", dict(session="s", factor="5"), [row])
    assert group["body"]["mean_reduction"] is None
    assert loop.research_return(dict(cases=[]), [group])["body"]["counts"] == dict(
        EXCLUDED_OVERLAP=1
    )


def test_no_hint_and_no_changed_choice():
    row = dict(actual="a", control="a", changed=False, proposals=[], status="NO_HINT", stage="NEXT")
    b = dict(cases=[dict(original="a", steps=[row], representation={})])
    assert loop.research_return(b, [])["body"]["counts"] == dict(WAIT_FOR_EVIDENCE=1)
    row.update(control="b", changed=True)
    with pytest.raises(ValueError):
        loop.research_return(b, [])


def test_draft_switch_or_registration_cannot_be_authorized_by_meta():
    a = choice("C")
    packet = a["body"]["drafts"][0]
    a["body"]["drafts"][0] = sealed(dict(packet["body"], reader="OPT"))
    forged = sealed(a["body"])
    with pytest.raises(ValueError, match="DRAFT"):
        loop.feedback(forged, trusted_agenda=forged["sha256"])
    a = choice("B")
    r = measurement(a, "0.1")
    with pytest.raises(ValueError):
        deliver(a, dict(r, registration_allowed=True))
    with pytest.raises(ValueError):
        loop.feedback(a, trusted_agenda=digest("wrong"))


def test_strategy_excludes_overlap_even_when_only_estimate():
    r = dict(decision="d", observation=dict(at=5), cash=dict(resolved=6, net="1"))
    f = sealed(
        dict(
            decision="d",
            at=5,
            features=dict(el=True),
            predictions=dict(overlap_el=dict(control=0, candidate=1)),
        )
    )
    result = loop.strategy(dict(records=[r], comparison=dict(frozen=[f])))
    assert result[0]["status"] == "NO_PAIR"
    r["decision"] = "other"
    with pytest.raises(ValueError):
        loop.strategy(dict(records=[r], comparison=dict(frozen=[f])))


def test_refuse_shifted_pattern_window():
    r = dict(decision="x", index=9)
    f = sealed(dict(query=dict(i=10, start=6), source=dict(session="s", decision="x")))
    r.update(forecast=f, anchor=f["sha256"])
    with pytest.raises(ValueError, match="IDENTITY"):
        loop.neighbors(
            dict(session="s", terms=dict(tick="1"), windows={"5": dict(rows=[r])}),
            [(D(1), D(2), D(1), D(2), D(2), D(2), D(3))] * 12,
        )
