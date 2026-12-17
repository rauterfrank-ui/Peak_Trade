"""SL11 paired arms and diagnostic-only archive boundaries."""

from dataclasses import replace
import pytest

from src.experiments import double_play_meta_questions_v1 as study
from src.experiments.double_play_meta_questions_v1 import digest, sealed
from src.experiments.double_play_offline_cycle_v1 import plain
from tests.experiments.test_canonical_research_result_to_meta_input_v1 import _source

SCOPE = dict(
    instrument="TEST",
    currency="USD",
    seconds=60,
    session="isolated",
    side="LONG",
    candidate=digest("model"),
)


def setup_pair(lane="C", budget=1):
    p = dict(
        lane=lane,
        rule=study.RULE,
        budget=budget,
        seed=17,
        metric="BRIER",
        unit="1",
        cohort=digest(SCOPE),
        frozen_ns=1,
        candidates=[
            dict(id=digest(k), feature=k if lane == "C" else None, question=k) for k in ("a", "b")
        ],
    )
    h = dict(
        role="DEVELOPMENT",
        lane=lane,
        ack22=digest("22"),
        feedback21=digest("21"),
        plan=digest(p),
        cutoff_ns=10**10,
        gaps=[],
        signals=[],
    )
    return p, h


def run(p, h):
    return study.agenda(sealed(p), sealed(h), trusted_plan=digest(p), trusted_history=digest(h))


def signal(p, k):
    return dict(
        candidate=k,
        cohort=p["cohort"],
        failed=True,
        cost="0.25",
        uncertain=False,
        lane=p["lane"],
        known_ns=2,
        source=digest("source"),
    )


def pair(name):
    q = sealed(
        dict(
            scope=dict(SCOPE, feature=name),
            read=None,
            at=2,
            decision="case",
            previous_plan=None,
            prior_error_reduction=None,
        )
    )
    f = sealed(
        dict(
            request=q["sha256"],
            scope=q["body"]["scope"],
            known=3,
            decision="case",
            plan=digest("plan"),
            base=dict(brier="0.25", absolute_error="1", chosen_net="0"),
            variant=dict(brier="1", absolute_error="1", chosen_net="-1"),
            brier_reduction="-0.75",
            absolute_error_reduction="0",
            isolated_net_effect="-1",
        )
    )
    return dict(request=q, finding=f)


def represent(p, h):
    return study.representation(
        sealed(p), sealed(h), trusted_plan=digest(p), trusted_evidence=digest(h)
    )


@pytest.mark.parametrize("lane", ["B", "C"])
def test_same_seed_budget_and_usage(lane):
    p, h = setup_pair(lane)
    control = run(p, h)["body"]
    assert control["status"] == "NO_HINT" and control["additional_benefit"] is None
    old = control["drafts"][0]["body"]["candidate"]["id"]
    other = next(c["id"] for c in p["candidates"] if c["id"] != old)
    h["signals"] = [signal(p, old)]
    assert run(p, h)["body"]["status"] == "SAME_CHOICE"
    h["signals"] = [signal(p, other)]
    result = run(p, h)
    assert result == run(p, h)
    a = result["body"]
    assert a["added"] == [other] and a["removed"] == [old]
    assert all(sum(x["body"][arm] for x in a["drafts"]) == 1 for arm in ("control", "with_meta"))
    assert all(x["body"]["reader"] == study.READERS[lane] for x in a["drafts"])
    assert a["authority"] == "NONE" and not a["training_allowed"]


def test_unused_and_dropped():
    p, h = setup_pair()
    h["signals"] = [dict(signal(p, c["id"]), source=digest(c)) for c in p["candidates"]]
    result = run(p, h)["body"]
    assert result["status"] == "SAME_CHOICE"
    assert sum(len(d["unused"]) for d in result["decisions"]) == 1


def test_gap_beats_empty_budget():
    p, h = setup_pair(budget=0)
    assert run(p, h)["body"]["status"] == "WAIT_BUDGET"
    h["gaps"] = [digest("missing")]
    a = run(p, h)["body"]
    assert a["status"] == "CHECK_MEASUREMENT" and not a["drafts"]


@pytest.mark.parametrize(
    "key,value",
    [
        ("known_ns", 10**10 + 1),
        ("known_ns", True),
        ("cohort", "wrong"),
        ("failed", 1),
        ("lane", "B"),
        ("cost", "-1"),
        ("cost", "NaN"),
        ("source", ""),
        ("candidate", "x"),
    ],
)
def test_bad_hint(key, value):
    p, h = setup_pair()
    h["signals"] = [dict(signal(p, digest("a")), **{key: value})]
    with pytest.raises(ValueError):
        run(p, h)


def test_no_holdout_or_double_count():
    p, h = setup_pair()
    with pytest.raises(ValueError):
        run(p, dict(h, role="HOLDOUT"))
    with pytest.raises(ValueError):
        run(p, dict(h, signals=[signal(p, digest("a"))] * 2))
    with pytest.raises(ValueError):
        run(dict(p, budget=99), h)


def test_individual_feature_and_gap():
    p, h = setup_pair()
    h["pairs"] = [pair("a")]
    assert represent(p, h)["body"]["status"] == "CHECK_MEASUREMENT"
    second = pair("b")
    f = second["finding"]["body"]
    f["variant"]["brier"] = "0.25"
    f["brier_reduction"] = "0"
    second["finding"] = sealed(f)
    h["pairs"].append(second)
    a = represent(p, h)["body"]
    assert a["status"] in ("SAME_CHOICE", "CHOICE_CHANGED")
    chosen = [d["body"] for d in a["drafts"] if d["body"]["with_meta"]]
    assert len(chosen) == 1 and chosen[0]["candidate"]["feature"] == "a"
    assert chosen[0]["requires_separate_registration"]
    h["pairs"][1] = dict(pair("b"), finding=None)
    assert represent(p, h)["body"]["status"] == "CHECK_MEASUREMENT"


@pytest.mark.parametrize("bad", ["wrong", "duplicate", "future", "forged", "role"])
def test_bad_representation(bad):
    p, h = setup_pair()
    h["pairs"] = [pair("a")]
    if bad == "wrong":
        h["pairs"] = [pair("c")]
    if bad == "duplicate":
        h["pairs"] *= 2
    if bad == "future":
        h["cutoff_ns"] = 2500000000
    if bad == "forged":
        h["pairs"][0]["finding"]["body"]["brier_reduction"] = "1"
    if bad == "role":
        h["role"] = "VALIDATION"
    with pytest.raises(ValueError):
        represent(p, h)


def native(budget=1, late=False):
    inputs = [_source(seed)[0] for seed in (12, 13, 14)]
    request = replace(_source()[1], budget=budget, created_at="2026-08-18T16:01:00Z")
    view = dict(
        authority="NONE",
        training_allowed=False,
        ack=digest("ack"),
        development=[
            dict(loop=plain(i.research_loop_record), published_ns=10**19 if late else 1)
            for i in inputs
        ],
    )
    policy = study.meta.canonical_meta_learning_policy_v1()
    plan = sealed(
        dict(
            rule=study.RULE,
            lane="B",
            metric="BRIER",
            unit="1",
            cohort=digest(SCOPE),
            policy=digest(plain(policy)),
            search=digest(plain(request)),
            budget=budget,
            seed=request.seed,
            archived=digest({}),
            feedback21=digest("21"),
            view=digest(view),
            frozen_ns=1,
            gaps=[],
        )
    )
    return study.optimization(
        view,
        inputs,
        request,
        trusted_view=digest(view),
        plan=plan,
        trusted_plan=plan["sha256"],
        created_at="2026-08-18T16:00:00Z",
        policy=policy,
        archived={},
    )


def test_actual_meta_and_opt():
    a = native()["body"]
    assert a["status"] == "CHOICE_CHANGED" and len(a["added"]) == len(a["removed"]) == 1
    assert a["control"] != a["actual"] and a["route"]
    assert a["additional_benefit"] is None and a["authority"] == "NONE"
    assert len(a["analysis"]["questions"]) == len(study.meta.CANONICAL_QUESTIONS)
    assert native(0)["body"]["status"] == "WAIT_BUDGET"
    with pytest.raises(ValueError, match="VISIBILITY"):
        native(late=True)


def later():
    p, h = setup_pair()
    old = run(p, h)["body"]["drafts"][0]["body"]["candidate"]["id"]
    h["signals"] = [signal(p, next(c["id"] for c in p["candidates"] if c["id"] != old))]
    a = run(p, h)
    results = [
        dict(
            draft=d["sha256"],
            observations=digest("later"),
            registration=digest(["reg", i]),
            artifact=digest(["artifact", i]),
            loss="0.4",
        )
        for i, d in enumerate(a["body"]["drafts"])
    ]
    r = dict(
        lane="C",
        role="DEVELOPMENT",
        cohort=p["cohort"],
        metric="BRIER",
        unit="1",
        registered_ns=h["cutoff_ns"] + 1,
        observed_ns=h["cutoff_ns"] + 2,
        known_ns=h["cutoff_ns"] + 3,
        observations=digest("later"),
        results=results,
        agenda=a["sha256"],
    )
    return a, r


def settle(a, r):
    return study.settle(a, sealed(r), trusted_agenda=a["sha256"], trusted_receipt=digest(r))["body"]


def test_no_added_benefit_requires_later_pair():
    a, r = later()
    assert settle(a, r)["status"] == "NO_ADDED_BENEFIT"
    i = next(i for i, d in enumerate(a["body"]["drafts"]) if d["body"]["with_meta"])
    r["results"][i]["loss"] = "0.1"
    assert settle(a, r)["status"] == "LOWER_LOSS"
    r["results"][i]["loss"] = "0.8"
    assert settle(a, r)["status"] == "HIGHER_LOSS"


@pytest.mark.parametrize("bad", ["missing", "reuse", "wrong", "early", "leak", "units", "negative"])
def test_reject_invalid_comparison(bad):
    a, r = later()
    if bad == "missing":
        r["results"].pop()
    if bad == "reuse":
        r["results"][1]["artifact"] = r["results"][0]["artifact"]
    if bad == "wrong":
        r["results"][1]["observations"] = digest("different")
    if bad == "early":
        r["registered_ns"] = a["body"]["cutoff_ns"]
    if bad == "leak":
        r["role"] = "INDEPENDENT"
    if bad == "units":
        r["unit"] = "USD"
    if bad == "negative":
        r["results"][0]["loss"] = "-1"
    with pytest.raises(ValueError):
        settle(a, r)


def test_wrong_prior_and_late_knowledge():
    item = pair("a")
    prior = {}
    study.feature(item, "case", prior)
    request = item["request"]["body"]
    request.update(
        read=item["finding"]["sha256"], previous_plan=digest("plan"), prior_error_reduction="-0.75"
    )
    with pytest.raises(ValueError, match="PRIOR"):
        study.feature(dict(request=sealed(request), finding=None), "case", prior)


def test_archive_rejects_changed_binding():
    from scripts.ops.prepare_double_play_meta_questions_v1 import check_content

    with pytest.raises(ValueError, match="BINDING"):
        check_content(dict(content_digest=digest("wrong"), productive_apply_authorized=False))


def test_order_of_recurrence_cost_uncertainty():
    p, h = setup_pair()
    x, y = [c["id"] for c in p["candidates"]]
    h["signals"] = [signal(p, x), dict(signal(p, y), source=digest("other"), cost="0.5")]

    def choice():
        return next(d["candidate"] for d in run(p, h)["body"]["decisions"] if d["selected"])

    assert choice() == y
    h["signals"][0].update(cost="0.5", uncertain=True)
    assert choice() == x
    h["signals"].append(dict(signal(p, y), cost="0", source=digest("repeated")))
    assert choice() == y
