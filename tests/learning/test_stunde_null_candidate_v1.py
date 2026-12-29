"""09a. Isolated first plans and refusals. No scheduler, market or order calls."""

from copy import deepcopy
from dataclasses import asdict
from tests.experiments import test_canonical_robustness_suite_v1 as suite
from tests.experiments.test_canonical_robustness_suite_v1 import _identity
from hashlib import sha256

import pytest

from scripts.ops import admit_scheduled_learning_v1 as admit
from scripts.ops import scheduled_learning_research_v1 as research
from src.experiments import scheduled_learning_continuation_v1 as continuation
from src.experiments import learning_research_chain_readback_v1 as cold
from src.experiments.canonical_research_prepared_execution_v1 import publish_v1
from src.experiments.double_play_comparison_lock_v1 import digest, sealed
from src.learning import stunde_null_candidate_v1 as c
from tests.learning import test_stunde_null_replies_v1 as initial
from tests.ops.test_scheduled_research_decision_v1 import case as case
from tests.ops.test_admit_scheduled_learning_v1 import case as scheduled_case  # noqa: F401

RUN = c.start.journal.Run(5, _identity()["git_sha"], 110, 1)
FIRST = "2026-08-16T01:05:00Z"
NOW = "2026-08-16T01:03:00Z"


def build(case, tmp_path, monkeypatch, slot=1):
    chain, trial, _ = case
    root = tmp_path.resolve() / "local"
    w = root / "research"
    session = RUN.session(slot)
    binding = dict(
        slot=slot,
        session=session,
        run=RUN.identity(),
        review_key=digest("key"),
        surface=admit.SURFACES[slot],
        initial_selection=initial.H,
        native="TEST-USD-SWAP",
        instrument="test-contract",
        measurement=dict(decision_at="1970-01-01T00:05:00Z"),
        observed_at="1970-01-01T00:08:20Z",
        known_at="1970-01-01T00:08:30Z",
    )
    packet = dict(
        binding=binding,
        learning_evidence=dict(content_hash=chain["learning_digest"]),
        authority="NONE",
    )
    chain["source"] = dict(
        admission=c.digest_v1(packet),
        **{k: binding[k] for k in ("slot", "session", "run", "review_key", "surface")},
    )
    publish_v1(root / "admitted.json", packet)
    publish_v1(w / "chain.json", chain)
    publish_v1(w / "completion-clock.json", dict(end="2026-08-16T01:01:00Z"))
    publish_v1(w / "market/source.json", dict(venue=dict(instId=binding["native"], uly="TEST-USD")))
    monkeypatch.setattr(
        continuation, "_sample", lambda _: dict(learning_digest=chain["learning_digest"])
    )
    monkeypatch.setattr(cold, "read_learning_research_chain_v1", lambda *_: deepcopy(chain))
    monkeypatch.setattr(c.shadow, "_clock", lambda: NOW)
    parent, q, _ = initial.sample()
    q.update(session=session, origin=chain["learning_digest"], native=binding["native"])
    # Adapt the observed delivery to the role under test, then use the real 01b reader.
    parent["body"]["as_of"] = c._ns("2026-08-16T01:02:00Z") // c.replies.NS
    rows = parent["body"]["rows"]
    source = next(r for r in rows if r["slot"] == 1)
    target = next(r for r in rows if r["slot"] == slot)
    target.update(
        status="OBSERVED",
        receipt=dict(
            source["receipt"], session=session, slot=slot, role=c.start.journal.ROLES[slot]
        ),
    )
    q.update(obligation=target["obligation"])
    trace = initial.sequence(q)
    trace[0]["proof"] = sha256((root / "admitted.json").read_bytes()).hexdigest()
    trace[-1]["known_ns"] = c._ns("2026-08-16T01:01:00Z")
    trace[-1]["proof"] = sha256((w / "chain.json").read_bytes()).hexdigest()
    answers = initial.view(sealed(parent["body"]), [q], trace)
    eid = trial["experiment_id"]
    roles = [
        dict(
            slot=i,
            session=RUN.session(i),
            surface=s,
            role=r,
            case=digest("shared"),
            authority="NONE",
        )
        for i, (s, r) in c.slots._ROLES.items()
    ]
    # Use the actual SL01 request. Derived digest fields are not request values.
    inputs = []
    build_identity = suite.build_canonical_experiment_identity_v1

    def capture(request):
        inputs.append(asdict(request))
        return build_identity(request)

    with monkeypatch.context() as m:
        m.setattr(suite, "build_canonical_experiment_identity_v1", capture)
        identity = _identity()
    (variant,) = inputs
    study = sealed(
        dict(
            schema=c.context.VERSION,
            **c.context.LIMITS,
            parent=dict(
                variant=variant,
                native=binding["native"],
                primary=eid,
                roles=roles,
                case=digest("case"),
                blockers=[],
            ),
            cutoff="2026-08-16T01:02:00Z",
            regime=dict(status="OFFLINE_REVIEW"),
            portfolio=dict(status="DIAGNOSTIC_ONLY"),
        )
    )
    instruction = dict(
        chain=c.digest_v1(chain), experiment_id=eid, first_close=FIRST, tolerance=0.005
    )
    trusted = c.digest_v1(instruction)
    preflight = sealed(
        dict(
            schema=c.VERSION,
            instruction=trusted,
            question=c.replies.question_id(q),
            answers=answers["sha256"],
            study=study["sha256"],
            status="PASS",
            authority="NONE",
            criteria=dict(
                corpus=identity["dataset_digest"],
                costs=identity["cost_model_digest"],
                risk=identity["risk_policy_digest"],
                **{
                    k: digest(k)
                    for k in (
                        "reference",
                        "minimum_edge",
                        "uncertainty",
                        "comparison",
                        "replication",
                    )
                },
            ),
            receipt=chain["evaluation"]["receipt_id"],
            frozen_ns=c._ns("2026-08-15T00:00:00Z"),
            development_ns=c._ns("2026-08-15T01:00:00Z"),
            reviewed_ns=c._ns("2026-08-16T01:02:30Z"),
        )
    )
    p = preflight["body"]
    req = dict(
        design_pin=c.digest_v1(
            dict(
                schema=c.VERSION,
                native=binding["native"],
                experiment=eid,
                frozen_ns=p["frozen_ns"],
                development_ns=p["development_ns"],
                criteria=p["criteria"],
            )
        ),
        instruction=instruction,
        trusted=trusted,
        answers=answers,
        study=study,
        preflight=preflight,
        preflight_pin=preflight["sha256"],
    )
    return (RUN, w, packet, chain), req


def deliver(args, req):
    result = {}
    research._candidate_return(*args, result, True, dict(candidate=req))
    return result["candidate_shadow"]


@pytest.mark.parametrize("slot", [1, 4, 2, 5])
def test_first(case, tmp_path, monkeypatch, slot):
    args, req = build(case, tmp_path, monkeypatch, slot)
    path = args[1] / "candidate-shadow/plan.json"
    assert c.inspect(*args, **req)["status"] == "MISSING_FIRST_RECEIPT"
    assert not path.parent.exists()
    result = deliver(args, req)
    assert result["status"] == "WAIT_FOR_ORIGINAL_MINUTES" and result["authority"] == "NONE"
    plan = c.read_v1(path)
    assert plan["registered"] == NOW and plan["first_close"] == FIRST and plan["count"] == 60
    assert plan["native"] == "TEST-USD-SWAP" and plan["tolerance"] == 0.005
    assert result["registration"]["plan"] == c.digest_v1(plan) == result["plan"]
    assert (
        result["registration"]["slot"] == slot and result["registration"]["status"] == "REGISTERED"
    )
    raw = path.read_bytes()
    with pytest.raises(ValueError, match="RECEIPT"):
        deliver(args, req)
    req["prior_plan"] = result["plan"]
    monkeypatch.setattr(c.shadow, "_clock", lambda: "2026-08-17T00:00:00Z")
    assert deliver(args, req)["registration"] == result["registration"]
    assert path.read_bytes() == raw and list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize(
    "at",
    ["2026-08-16T01:03:59.999999999Z", "2026-08-16T01:04:00Z", "2026-08-16T01:04:00.000000001Z"],
)
def test_boundary(case, tmp_path, monkeypatch, at):
    args, req = build(case, tmp_path, monkeypatch)
    monkeypatch.setattr(c.shadow, "_clock", lambda: at)
    if at.endswith("999Z"):
        assert deliver(args, req)["registration"]["status"] == "REGISTERED"
    else:
        assert c.inspect(*args, **req)["status"] == "EXPIRED"
        with pytest.raises(ValueError, match="EXPIRED"):
            deliver(args, req)
        assert not (args[1] / "candidate-shadow").exists()


@pytest.mark.parametrize(
    "change",
    [
        "design",
        "costs",
        "minute",
        "tolerance",
        "wrong",
        "other",
        "roles",
        "primary",
        "blocked",
        "late",
        "criteria",
        "preflight",
        "authority",
        "receipt",
        "study",
        "proof",
        "session",
        "source",
        "clock",
        "chain",
        "foreign",
        "before",
        "prior",
    ],
)
def test_reject(case, tmp_path, monkeypatch, change):
    args, req = build(case, tmp_path, monkeypatch)
    p = req["preflight"]["body"]
    study = req["study"]["body"]
    parent = study["parent"]
    if change == "design":
        p["criteria"]["minimum_edge"] = digest("late")
    if change == "minute":
        req["minute"] = {}
    if change == "tolerance":
        req["instruction"]["tolerance"] = 0.007
    if change == "wrong":
        req["instruction"]["experiment_id"] = "other"
    if change == "other":
        req["instruction"]["experiment_id"] = digest("other")
        req["trusted"] = p["instruction"] = c.digest_v1(req["instruction"])
    if change == "roles":
        parent["roles"][3]["role"] = "CONTROL"
    if change == "primary":
        parent["primary"] = digest("alternative")
    if change == "blocked":
        parent["blockers"] = ["UNVERIFIED_DIMENSIONS"]
    if change == "late":
        study["cutoff"] = FIRST
    if change == "costs":
        p["criteria"]["costs"] = digest("unrelated")
    if change == "criteria":
        del p["criteria"]["risk"]
    if change == "preflight":
        p["status"] = "HOLD"
    if change == "authority":
        p["authority"] = "GO"
    if change == "receipt":
        p["receipt"] = digest("unrelated")
    if change == "study":
        parent["native"] = "OTHER-USD-SWAP"
    if change == "session":
        parent["roles"][0]["session"] = "foreign"
    if change == "clock":
        p["reviewed_ns"] = c._ns(FIRST)
    if change == "before":
        p["frozen_ns"] = p["development_ns"]
    if change == "prior":
        req["prior_plan"] = digest("late")
    if change == "source":
        args[2]["binding"]["slot"] = 3
    if change == "proof":
        req["answers"]["body"]["cases"][p["question"]]["trace"][-1]["answer"]["proof"] = digest(
            "other"
        )
        req["answers"] = sealed(req["answers"]["body"])
        p["answers"] = req["answers"]["sha256"]
    if change == "chain":
        req["instruction"]["chain"] = digest("other")
    req["study"] = sealed(study)
    p["study"] = req["study"]["sha256"]
    req["preflight"] = sealed(p)
    if change != "foreign":
        req["preflight_pin"] = req["preflight"]["sha256"]
    else:
        req["preflight_pin"] = digest("another")
    with pytest.raises(ValueError, match="S4_CANDIDATE_|COMPARISON_LOCK_"):
        deliver(args, req)
    assert not (args[1] / "candidate-shadow").exists()


def test_no_implicit_or_historical_start(case, tmp_path, monkeypatch):
    args, req = build(case, tmp_path, monkeypatch)
    result = {}
    research._candidate_return(*args, result, True, None)
    assert not result
    with pytest.raises(ValueError, match="SHADOW_HISTORICAL"):
        research._candidate_return(*args, result, False, dict(candidate=req))
    with pytest.raises(ValueError, match="SHADOW_FIRST_MANDATE"):
        research._candidate_return(
            *args, result, True, dict(instruction=req["instruction"], trusted=req["trusted"])
        )
    with pytest.raises(ValueError, match="SHADOW_FIRST_ONLY"):
        research._candidate_return(*args, result, True, dict(candidate=req, minute={}))
    assert not (args[1] / "candidate-shadow").exists()


@pytest.mark.parametrize("slot", ["1", "2", "4", "5"])
def test_completion_is_separate(slot):
    t = dict(experiment_id=digest("one"), status=c.decisions.AWAITING)
    d = dict(trials=[t])
    row = dict(
        status="RESEARCH_VERIFIED",
        economics_study=dict(status="OFFLINE_VERIFIED"),
        double_play_study=dict(status="DEVELOPMENT" if slot == "2" else "SCORED"),
        research_decision=d,
    )
    assert not admit._finished(slot, [row], research=True)
    for status in ("WAIT_FOR_ORIGINAL_MINUTES", "EXPIRED", "VERIFIED"):
        d["candidate_shadow"] = dict(plan=digest("plan"), status=status)
        assert not admit._finished(slot, [row], research=True)
    result = dict(
        plan=digest("plan"),
        experiment=t["experiment_id"],
        candidate_shadow_evidence=digest("answer"),
    )
    d["candidate_shadow"]["result"] = result
    assert admit._finished(slot, [row], research=True)
    result["experiment"] = digest("unrelated")
    assert not admit._finished(slot, [row], research=True)
    t["status"] = "HOLD_RESEARCH"
    del d["candidate_shadow"]
    assert admit._finished(slot, [row], research=True)


def test_separate_candidate_controls(case, tmp_path, monkeypatch):
    args, req = build(case, tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="SHADOW_RESEARCH_REQUIRED"):
        admit._consume(RUN, 1, None, None, None, None, candidate=req)
    monkeypatch.setattr(
        cold, "read_learning_research_chain_v1", lambda *_: dict(args[-1], status="OTHER")
    )
    with pytest.raises(ValueError, match="SHADOW_CHAIN"):
        deliver(args, req)
    assert not (args[1] / "candidate-shadow").exists()


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_original_handoff_refuses_unqualified(slot, scheduled_case, monkeypatch):
    from tests.ops import test_scheduled_learning_research_v1 as native

    run = native.inputs.RUN
    row, root = native.prepare(slot, monkeypatch)
    session = admit.BASE / "receiver" / run.session(slot)
    item = row["episodes"][0] if slot in (2, 5) else row

    def execute(candidate):
        if slot in (2, 5):
            prepared = admit._paper(run, slot, row, item, session, root)
        else:
            prepared = admit._shadow(run, slot, row, session, root)
        return admit._consume(
            run, slot, row, item, root, prepared, research=True, candidate=candidate
        )

    original = execute(None)
    decision = original["research_decision"]
    t = decision["trials"][0]
    assert t["status"] == "HOLD_RESEARCH"
    instruction = dict(
        chain=decision["chain_digest"],
        experiment_id=t["experiment_id"],
        first_close=FIRST,
        tolerance=0.005,
    )
    req = dict(
        instruction=instruction,
        trusted=c.digest_v1(instruction),
        preflight=None,
        preflight_pin=None,
        design_pin=None,
        study=None,
        answers=None,
    )
    before = native.inputs.hashes(root)
    with pytest.raises(ValueError, match="S4_CANDIDATE_HOLD"):
        execute(req)
    assert native.inputs.hashes(root) == before
    assert not (root / "research/candidate-shadow").exists()
    assert admit.gate._scheduled_case.get() is None


def test_pin_report_only():
    values = dict(
        schema=c.VERSION,
        register=c.start.REGISTER,
        authority="NONE",
        **{k: digest(k) for k in ("archive", "registration", "roles", "tests", "n1")},
    )
    with pytest.raises(ValueError, match="STUNDE_NULL_REGISTER"):
        c.project(b"", sealed(values), report_pin=digest(values))
    values["roles"] = values["tests"]
    with pytest.raises(ValueError, match="S4_CANDIDATE_REPORT"):
        c.project(b"", sealed(values), report_pin=digest(values))
