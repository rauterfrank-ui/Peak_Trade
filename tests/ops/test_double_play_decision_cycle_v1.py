"""Step 27 uses the native GVEF reader and isolated Shadow and Paper timelines."""

from copy import deepcopy
import pytest

from src.experiments import double_play_decision_cycle_v1 as study
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from tests.ops import test_double_play_challenger_v1 as evaluator
from tests.ops import test_double_play_paper_pair_v1 as paper
from tests.ops import test_double_play_shadow_signal_v1 as signal
from tests.ops import test_double_play_reopening_v1 as original
from tests.ops import test_double_play_comparison_lock_v1 as prior

NS = 10**9


def anchors(**packets):
    return {k: v["sha256"] for k, v in packets.items()}


@pytest.fixture(scope="module")
def proof():
    claim, trace = evaluator.claim_and_trace()
    claim.update(
        question=study.lock.owner.digest(study.lock.owner._hypothesis()),
        baseline=digest("baseline"),
        candidate=digest("candidate"),
    )
    pair = dict(
        split=dict(session=claim["session"]),
        review=claim,
        arms={k: dict(identity=dict(git_sha="a" * 40)) for k in study.ROLES},
    )
    result = evaluator.cli.independent(
        trace, claim, pair, 0, "2026-01-01T00:00:00Z", claim["source"]["tree"]
    )
    return dict(gvef=result, claim=claim), trace


@pytest.fixture
def chain(monkeypatch, proof):
    setup = prior.setup

    def bound(slot):
        p, r = setup(slot)
        p.update(question=proof[0]["claim"]["question"], source17=digest(proof[0]))
        r["pair"] = digest(p)
        return p, r

    monkeypatch.setattr(prior, "setup", bound)
    return paper.chain.__wrapped__(monkeypatch)


def observe(inputs, proof):
    return study.observe(
        inputs, anchors=anchors(**inputs), judgment=proof[0], trace=proof[1], cutoff_ns=500 * NS
    )


def rounds(chain, proof):
    args = paper.build(chain)
    first = paper.run(*args)
    a = observe(dict(order=args[0]["order"], result=first), proof)
    args = paper.build(chain, 5, first)
    second = paper.run(*args)
    b = observe(dict(order=args[0]["order"], result=second), proof)
    return a, b


def test_paper_chain(chain, proof):
    a, b = rounds(chain, proof)
    index = {}
    response, fresh = study.deliver(index, a, trusted=a["sha256"])
    assert fresh and not study.deliver(index, a, trusted=a["sha256"])[1]
    routes = response["body"]["recipients"]
    assert routes["SELF_LEARNING"]["value"]["observed"] == "-2.895"
    q = routes["SELF_LEARNING_META"]["value"]
    assert q["first_choice_difference"] == q["first_execution_difference"] == "EXIT"
    assert q["calls"][1]["value"] == "-1"
    assert routes["PORTFOLIO_RESEARCH"]["value"]["portfolio"] == "WAIT_FOR_SHARED_LEDGER"
    protected, _ = study.deliver(index, b, trusted=b["sha256"])
    assert set(protected["body"]["recipients"]) == {"VALIDATION_REVIEW_ONLY"}
    assert "-2.895" not in str(protected)
    copy = deepcopy(a["body"])
    copy["observations"]["step19"] = {}
    with pytest.raises(ValueError, match="CONFLICT"):
        study.deliver(index, sealed(copy), trusted=digest(copy))


def test_shadow(chain, proof, monkeypatch):
    clock = chain[0]
    saved = []
    make = signal.make

    def capture(*args, **kwargs):
        values = make(*args, **kwargs)
        saved.append(values[0])
        return values

    monkeypatch.setattr(signal, "make", capture)
    parent = None
    for slot in (1, 4):
        rec, p, x = signal.example(clock, slot, parent)
        parent = signal.settle(rec, p, x)
        inputs = dict(order=saved[-1], prediction=p, record=rec, result=parent)
        v = observe(inputs, proof)
        result = v["body"]["observations"]
        assert result["step18"]["unit"] == study.shadow.UNIT
        assert result["step19"]["quality"] == "UNRESOLVED"
        assert result["step20"] is None
        assert result["step21"]["value"] == "-0.4"
        assert result["step21"]["first_execution_difference"] is None


def independent(a, b):
    x, y = a["body"], b["body"]
    plan = dict(
        parent=x["source"],
        development_session=x["session"],
        version=x["pair"],
        session=y["session"],
        issued=y["issued"],
        order=y["order"],
        start=413 * NS,
        role="INDEPENDENT_VALIDATION",
        question=y["question"],
        authority="NONE",
        loop="A",
    )
    receipt = dict(
        plan=digest(plan),
        loaded=deepcopy(plan),
        training_used=False,
        frozen=414 * NS,
        observed=y["completed"],
        known=484 * NS,
        measurement=y["source"],
        gvef=y["mechanism"]["receipt"],
        uncertainty="synthetic",
        status="REFUTED",
    )
    return plan, receipt


def verdict(a, b, p, r):
    return study.validate(
        a,
        b,
        p,
        r,
        anchors=dict(**anchors(development=a, independent=b), plan=digest(p), receipt=digest(r)),
        cutoff_ns=490 * NS,
    )


def test_verdict(chain, proof):
    a, b = rounds(chain, proof)
    p, r = independent(a, b)
    assert (
        verdict(a, b, p, None)["body"]["verdict"]["status"] == "WAITING_FOR_INDEPENDENT_MEASUREMENT"
    )
    v = verdict(a, b, p, r)["body"]
    assert v["verdict"]["body"]["status"] == "REFUTED" and not v["economic_authorization"]
    assert v["training_allowed"] is False and "observations" not in str(v)


@pytest.mark.parametrize(
    "key,value",
    [
        ("training_used", True),
        ("frozen", 417 * NS),
        ("known", 491 * NS),
        ("observed", 481 * NS),
        ("measurement", "a" * 64),
        ("gvef", "b" * 64),
        ("status", "PASS"),
    ],
)
def test_bad_verdict(chain, proof, key, value):
    a, b = rounds(chain, proof)
    p, r = independent(a, b)
    r[key] = value
    with pytest.raises(ValueError):
        verdict(a, b, p, r)


@pytest.mark.parametrize(
    "fault", ["net", "event", "role", "source", "decision", "authority", "data", "training", "late"]
)
def test_resealed_mismatch(chain, proof, fault):
    args = paper.build(chain)
    result = paper.run(*args)["body"]
    e = result["arms"]["candidate"]["events"][1]
    if fault == "net":
        result["candidate_minus_baseline"] = "0"
    if fault == "event":
        e["event"] = digest("unrelated")
    if fault == "role":
        result["role"] = "INDEPENDENT"
    if fault == "source":
        result["anchors"]["order"] = digest("other")
    if fault == "decision":
        e["read_net_quote"] = "1"
    if fault == "authority":
        result["authority"] = "OWNER"
    if fault == "data":
        result["data"] = digest("x")
    if fault == "training":
        result["training_allowed"] = True
    if fault == "late":
        result["completed_ns"] = 501 * NS
    with pytest.raises(ValueError):
        observe(dict(order=args[0]["order"], result=sealed(result)), proof)


def revision(a, b):
    session = study.lock.owner.screen(*original.inputs())
    session.update(session=a["body"]["session"], instrument="TEST", currency="USD")
    for row in session["cases"]:
        if row["packet"]:
            row["packet"].update(session=session["session"], instrument="TEST", currency="USD")
    sessions = [session]
    archive = sealed(dict(parent=a["body"]["source"], role="DEVELOPMENT", sessions=sessions))
    assignment = study.lock.owner.prepare_assignment(sessions, archive["sha256"])
    return study.register_revision(
        a,
        b,
        assignment,
        anchors=anchors(development=a, validation=b, archive=archive, assignment=assignment),
        sessions=sessions,
        archive=archive,
        registered_ns=490 * NS,
    )


def test_reentry(chain, proof):
    a, b = rounds(chain, proof)
    r = revision(a, b)
    assert r["body"]["status"] == "AWAITING_STEP_11"
    with pytest.raises(ValueError):
        revision(b, a)

    def later(c):
        return study.check_later(
            r, c, anchors=dict(**anchors(registration=r, third=c), step10=r["body"]["assignment"])
        )

    with pytest.raises(ValueError):
        later(a)
    c = dict(
        a["body"],
        cutoff=510 * NS,
        first_observed=530 * NS,
        order=digest("later"),
        source=digest("new-result"),
        mechanism=dict(a["body"]["mechanism"], receipt=digest("later-review")),
        issued=520 * NS,
        completed=590 * NS,
        session="third",
        data=digest("fresh"),
        pair=digest("new"),
        candidate=digest("revised"),
        request=r["body"]["request"],
    )
    assert later(sealed(c))["body"]["independent_confirmation"] is None
    for key in ("session", "candidate", "pair", "data", "cutoff", "request"):
        with pytest.raises(ValueError):
            later(sealed(dict(c, **{key: a["body"][key]})))


def test_data_gap_only_to_data_review(chain, proof):
    args = paper.build(chain)
    args[0]["tape"]["body"]["events"][-1]["book"] = None
    result = paper.run(*args)
    a = observe(dict(order=args[0]["order"], result=result), proof)
    view, _ = study.deliver({}, a, trusted=a["sha256"])
    assert set(view["body"]["recipients"]) == {"DATA_REVIEW"}


def test_blocked_both_changes_choice_without_a_fill(chain, proof):
    args = paper.build(chain)
    events = args[0]["tape"]["body"]["events"]
    for guard in events[1]["guards"].values():
        guard["allowed"] = False
    for guard in events[2]["guards"].values():
        guard.update(position="1", target="1")
    a = observe(dict(order=args[0]["order"], result=paper.run(*args)), proof)
    q = a["body"]["observations"]["step21"]
    assert q["first_choice_difference"] == "EXIT" and q["first_execution_difference"] is None


def test_new_source_cannot_reuse_gvef(chain, proof):
    args = paper.build(chain)
    changed = deepcopy(proof[0])
    changed["claim"]["question"] = digest("unrelated")
    with pytest.raises(ValueError, match="CLAIM"):
        observe(dict(order=args[0]["order"], result=paper.run(*args)), (changed, proof[1]))
