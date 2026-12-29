"""10b. Controlled SL10 observations. No runner or market contact."""

from dataclasses import replace
import pytest
from src.learning import stunde_null_meta_b_v1 as b
from tests.learning import test_stunde_null_meta_a_v1 as a
from tests.ops import test_double_play_meta_loops_v1 as fixture

dg = b.dg
ns = b.prior._ns


def setup_search(mp, slot=2, *, budget=1, archive=None, gaps=None):
    inputs = [fixture._source(i)[0] for i in (12, 13, 14)]
    base = fixture._source()[1]
    ident = inputs[0].research_loop_record["experiment_record"]["experiment_identity"]
    template = replace(
        base.identity_template,
        dataset_digest=ident["dataset_digest"],
        split_policy_digest=ident["split_policy_digest"],
    )
    request = replace(
        base, budget=budget, identity_template=template, created_at="2026-08-18T16:01:00Z"
    )
    frozen = ns("2026-08-18T15:59:00Z")
    run = b.start.journal.Run(1702, template.git_sha, frozen // 10**9, 1)
    mp.setattr(a, "RUN", run)
    mp.setattr(a, "BEFORE", frozen)
    mp.setattr(b.start, "time_ns", lambda: ns(request.created_at))
    bundle = a.bundle()
    (role,) = [r["body"] for r in bundle["body"]["views"] if r["body"]["slot"] == slot]
    scope = dict(
        slot=slot,
        native="ETH-USDT-SWAP",
        instrument="inst-eth-usdt-perp",
        git_sha=run.sha,
        surface=role["surface"],
    )
    policy = fixture.study.meta.canonical_meta_learning_policy_v1()
    view = dict(
        authority="NONE",
        training_allowed=False,
        ack=dg("ack"),
        development=[
            dict(loop=b.plain(i.research_loop_record), published_ns=frozen - 1) for i in inputs
        ],
    )
    cohort = dg(
        dict(bundle=bundle["sha256"], scope=scope, role=role, dataset=template.dataset_digest)
    )
    view["cohort"] = cohort
    archived = archive or {}
    plan = b.sealed(
        dict(
            rule=fixture.study.RULE,
            lane="B",
            metric="BRIER",
            unit="1",
            cohort=cohort,
            policy=dg(b.plain(policy)),
            search=dg(b.plain(request)),
            budget=budget,
            seed=request.seed,
            archived=dg(archived),
            feedback21=dg("21"),
            view=dg(view),
            frozen_ns=frozen,
            gaps=gaps or [],
        )
    )
    return dict(
        bundle=bundle,
        run=run,
        scope=scope,
        plan=plan,
        view=view,
        bundle_pin=bundle["sha256"],
        trusted_plan=plan["sha256"],
        trusted_view=dg(view),
        request=request,
        inputs=inputs,
        archived=archived,
        policy=policy,
        created_at="2026-08-18T16:00:00Z",
    )


@pytest.mark.parametrize("slot", [1, 4, 2, 5])
def test_one_role_only_and_no_execution(monkeypatch, slot):
    args = setup_search(monkeypatch, slot)
    value = b.compare(**args)["body"]
    pair = value["comparison"]
    arms = pair["arms"]
    assert value["role"]["slot"] == slot
    assert value["execution"] is value["quality"] is value["additional_benefit"] is None
    assert value["action"] == "HOLD" and not value["registration_allowed"]
    assert tuple(q["question_id"] for q in pair["analysis"]["questions"]) == b.CANONICAL_QUESTIONS
    assert arms["actual"] == arms["no_archive"] and arms["neither"] == arms["no_hint"]
    assert arms["no_hint"]["choice_changed"]
    assert any(arms["no_hint"]["priority_delta"].values())
    assert value["agenda"]["body"]["status"] == "CHOICE_CHANGED"


def test_separate_interventions_and_return(monkeypatch):
    first = b.compare(**setup_search(monkeypatch))["body"]
    a = first["agenda"]
    assert (
        b.owner.feedback(a, trusted_agenda=a["sha256"])["body"]["status"]
        == "WAIT_FOR_PAIRED_MEASUREMENT"
    )
    r = fixture.measurement(a, "0.25")
    with pytest.raises(ValueError):
        fixture.deliver(a, r)
    r["cohort"] = first["cohort"]
    paid = fixture.deliver(a, r)["body"]
    assert paid["settlement"] and paid["independent_improvement"] is None
    blocked = first["comparison"]["arms"]["actual"]["selected"]
    args = setup_search(monkeypatch, archive={blocked: dg("measured")})
    pair = b.compare(**args)["body"]["comparison"]
    arms = pair["arms"]
    assert arms["actual"]["selected"] != blocked and arms["no_hint"]["selected"] != blocked
    assert arms["no_archive"]["selected"] == blocked
    assert arms["neither"]["selected"] == first["comparison"]["arms"]["no_hint"]["selected"]
    assert len({v["design"] for v in arms.values()}) == 1


@pytest.mark.parametrize(
    "budget,gaps,status", [(0, [], "WAIT_BUDGET"), (1, ["missing"], "CHECK_MEASUREMENT")]
)
def test_no_search(monkeypatch, budget, gaps, status):
    args = setup_search(monkeypatch, budget=budget, gaps=gaps)
    value = b.compare(**args)["body"]
    assert value["agenda"]["body"]["status"] == status
    assert value["comparison"] is value["execution"] is None


@pytest.mark.parametrize(
    "fault",
    [
        "public",
        "instrument",
        "late",
        "source",
        "archive",
        "duplicate",
        "authority",
        "cohort",
        "future",
        "budget",
    ],
)
def test_fail_closed(monkeypatch, fault):
    args = setup_search(
        monkeypatch, 3 if fault == "public" else 2, budget=2 if fault == "budget" else 1
    )
    view = args["view"]
    if fault == "instrument":
        args["scope"]["native"] = "OTHER"
    if fault == "late":
        view["development"][0]["published_ns"] = args["plan"]["body"]["frozen_ns"] + 1
    if fault == "source":
        args["inputs"][0] = fixture._source(12, fail_oos=False)[0]
    if fault == "archive":
        args["archived"][dg("new")] = dg("artifact")
    if fault == "duplicate":
        view["development"][0] = view["development"][1]
    if fault == "authority":
        view["registration_allowed"] = True
    if fault == "cohort":
        view["cohort"] = dg("other")
    if fault == "future":
        monkeypatch.setattr(b.start, "time_ns", lambda: ns(args["created_at"]))
    args["trusted_view"] = dg(view)
    args["plan"] = b.sealed(dict(args["plan"]["body"], view=dg(view)))
    args["trusted_plan"] = args["plan"]["sha256"]
    with pytest.raises(ValueError):
        b.compare(**args)


def test_questions_and_timing(monkeypatch):
    args = setup_search(monkeypatch)
    meta = b.compare(**args)["body"]["comparison"]["analysis"]
    for change in (
        dict(questions=meta["questions"][:-1]),
        dict(created_at=args["request"].created_at),
    ):
        with pytest.raises(ValueError, match="QUESTIONS"):
            b._contrast(args["request"], dict(meta, **change), {})


def test_paper_requires_external_binding(tmp_path):
    with pytest.raises(ValueError, match="SOURCE"):
        b.replay(tmp_path, {}, [], trusted=dg("other"))
