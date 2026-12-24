"""Offline cross-generation readback. All archives, clocks and labels are controlled."""

from copy import deepcopy
from pathlib import Path
import subprocess

import pytest

from scripts.ops import offline_learning_returns_v1 as returns
from scripts.ops import offline_meta_return_v1 as meta
from src.experiments.double_play_feedback_v1 import digest, sealed
from tests.ops import test_double_play_meta_loops_v1 as choices
from tests.ops import test_scheduled_double_play_v1 as paper
from tests.ops.test_admit_scheduled_learning_v1 import case as case

SCOPE = choices.SCOPE


def propose(root, lane, mp, *, budget=1):
    original = meta.loops.question
    captured = []

    def record(*args, **kwargs):
        captured.append((args, kwargs))
        return original(*args, **kwargs)

    with mp.context() as m:
        m.setattr(meta.loops, "question", record)
        expected = choices.choice(lane, budget=budget)
    ((args, kwargs),) = captured
    result = meta.propose(root, *args, **kwargs)
    assert result["agenda"] == expected
    return result["agenda"], args, kwargs


def trial(root, lane, mp):
    a, args, kwargs = propose(root, lane, mp)
    body = a["body"]
    key = a["sha256"]
    t = body["cutoff_ns"]
    frozen = dict(
        agenda=key,
        registered_ns=t + 1,
        target=digest(["future", key]),
        cohort=digest(SCOPE),
        role="DEVELOPMENT",
        authority="NONE",
        lane=lane,
        predictions={
            d["sha256"]: dict(
                registration=digest(["registration", d["sha256"]]),
                probability="0.8" if d["body"]["with_meta"] else "0.2",
            )
            for d in body["drafts"]
        },
    )
    label = dict(
        target=frozen["target"],
        freeze=digest(frozen),
        value=1,
        source=digest(["outcome", key]),
        observed_ns=t + 2,
        known_ns=t + 3,
        role="DEVELOPMENT",
        authority="NONE",
    )
    return key, frozen, label, args, kwargs


def complete(root, k, f, l):
    pin = meta.freeze(root, k, f, trusted=digest(f))
    return meta.settle(root, k, l, trusted=digest(l), trusted_freeze=pin)


def request(t, refs=None, items=None, scope=SCOPE, previous=None):
    return dict(
        scope=scope,
        cutoff_ns=t,
        previous=previous and previous["result"],
        meta=refs or {},
        observations=items or [],
    )


def run(root, r, previous=None):
    return returns.advance(root, r, trusted=digest(r), previous=previous)


def test_dual_generation_cold_and_conflicts(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    sources = {}
    for lane in ("B", "C"):
        k, f, l, *_ = trial(root, lane, monkeypatch)
        sources[lane] = {k: complete(root, k, f, l)}
        assert complete(root, k, f, l) == sources[lane][k]
    t = 2 * 10**18
    req = request(t, sources)
    pointer = run(root, req)
    assert run(root, req) == pointer
    row = returns.reopen(root, pointer)
    assert {q["recipient"] for q in row["questions"].values()} == {
        "SELF_LEARNING_META",
        "LEARNING_RESEARCH",
    }
    assert all(q["action"] == "NEEDS_INDEPENDENT_TEST" for q in row["questions"].values())
    assert len(row["index"]) == 2 and row["training_allowed"] is False
    next_request = request(t + 1, sources, previous=pointer)
    next_pointer = run(root, next_request, pointer)
    assert not returns.reopen(root, next_pointer)["questions"]
    # New interpreter has no in-memory state, fixtures or clock patches.
    code = """from pathlib import Path
import sys,json
from scripts.ops.offline_learning_returns_v1 import reopen
r=reopen(Path(sys.argv[1]),json.loads(sys.argv[2]))
assert len(r['index'])==2 and not r['questions']
"""
    import json

    subprocess.run(
        [str(Path.cwd() / "scripts/pt"), "-B", "-c", code, str(root), json.dumps(next_pointer)],
        check=True,
    )
    with pytest.raises(ValueError):
        run(root, dict(next_request, cutoff_ns=t + 2), pointer)
    path = meta.path(root, k, "settled")
    original = meta.read_v1(path)
    original["label"]["value"] = 0
    path.unlink()
    meta.publish_v1(path, original)
    with pytest.raises(ValueError, match="SOURCE"):
        returns.reopen(root, next_pointer)


@pytest.mark.parametrize("lane", ["B", "C"])
def test_no_budget(tmp_path, monkeypatch, lane):
    a, *_ = propose(tmp_path.resolve(), lane, monkeypatch, budget=0)
    assert a["body"]["status"] == "WAIT_BUDGET"
    assert not (tmp_path / "meta-returns").exists()


def test_research_followup_instead_of_automatic_training(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    k, f, l, args, kwargs = trial(root, "C", monkeypatch)
    l["value"] = 0
    answer = complete(root, k, f, l)
    when = l["known_ns"] + 1
    head = run(root, request(when, {"C": {k: answer}}))
    ((key, task),) = returns.reopen(root, head)["questions"].items()
    assert task["action"] == "REVIEW_DETERIORATION"
    plan = sealed(dict(args[0]["body"], frozen_ns=when + 1))
    h = dict(args[1]["body"], plan=plan["sha256"], cutoff_ns=when + 2)

    def again():
        return returns.next_trial(
            root,
            head,
            key,
            plan,
            sealed(h),
            trusted_plan=plan["sha256"],
            trusted_evidence=digest(h),
        )

    with pytest.raises(ValueError, match="NEXT_TRIAL"):
        again()
    h["feedback21"] = digest(task)
    new = again()
    assert new["agenda"]["sha256"] != k and new["agenda"]["body"]["lane"] == "C"
    assert again() == new


def test_wrong_role_clock_and_missing_counterfactual(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    k, f, l, *_ = trial(root, "C", monkeypatch)
    for wrong in (dict(f, role="INDEPENDENT"), dict(f, predictions={}), dict(f, authority="APPLY")):
        with pytest.raises(ValueError):
            meta.freeze(root, k, wrong, trusted=digest(wrong))
    meta.freeze(root, k, f, trusted=digest(f))
    for wrong in (
        dict(l, role="INDEPENDENT"),
        dict(l, value=True),
        dict(l, target=digest("wrong")),
        dict(l, observed_ns=f["registered_ns"]),
        dict(l, known_ns=1),
    ):
        with pytest.raises(ValueError):
            meta.settle(root, k, wrong, trusted=digest(wrong), trusted_freeze=digest(f))
    pin = complete(root, k, f, l)
    for r in (
        request(l["known_ns"], {"C": {k: pin}}),
        request(2 * 10**18, {"B": {k: pin}}),
        request(2 * 10**18, {"C": {k: pin}}, scope=dict(SCOPE, side="SHORT")),
    ):
        with pytest.raises(ValueError):
            run(root, r)
    with pytest.raises(ValueError):
        complete(root, k, f, dict(l, value=0))


def test_real_paper_consumption(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    s = paper._witnessed_series(root, monkeypatch)
    decision = s.call(5)
    p = returns.paper
    comparison = p.bridge._read(s.store / "scheduled-5-s5" / p.COMPARISON)
    model = p.bridge._read(s.store / "scheduled-2-s2" / p.turn.MODEL)
    packet = comparison["receipt"]["packet"]
    scope = dict(
        SCOPE,
        side=packet["side"],
        instrument=packet["instrument"],
        currency=comparison["result"]["currency"],
    )
    t = p.turn.unix_ns(decision["economic_feedback"]["known_at"])
    item = dict(kind="paper", comparison=comparison, model=model, known_ns=t)
    head = run(root, request(t + 1, items=[item, item], scope=scope))
    (task,) = returns.reopen(root, head)["questions"].values()
    assert task["action"] == decision["economic_feedback"]["next_step"]
    assert task["recipient"] == "SELF_LEARNING"
    other = deepcopy(item)
    other["comparison"]["result"]["comparison"]["full"]["candidate"] = "TURN"
    with pytest.raises(ValueError):
        run(root, request(t + 2, items=[other], scope=scope, previous=head), head)


def test_registered_independent_result_is_not_a_training_label(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    k, f, l, *_ = trial(root, "C", monkeypatch)
    pin = complete(root, k, f, l)
    when = l["known_ns"] + 1
    head = run(root, request(when, {"C": {k: pin}}))
    ((key, task),) = returns.reopen(root, head)["questions"].items()
    plan = dict(
        role="INDEPENDENT_VALIDATION",
        loop="C",
        issued=when + 1,
        start=when + 2,
        session="new",
        development_session=SCOPE["session"],
        version=k,
        parent=digest(task),
        authority="NONE",
    )

    def review(receipt=None):
        return returns.independent(
            root,
            head,
            key,
            plan,
            receipt,
            trusted_plan=digest(plan),
            trusted_receipt=digest(receipt) if receipt else None,
        )

    assert review()["status"] == "WAITING_FOR_INDEPENDENT_MEASUREMENT"
    answer = dict(
        plan=digest(plan),
        loaded=plan,
        training_used=False,
        frozen=when + 2,
        observed=when + 3,
        known=when + 4,
        measurement=digest("value"),
        gvef=digest("gvef"),
        uncertainty="insufficient",
        status="INCONCLUSIVE",
    )
    with pytest.raises(ValueError):
        review(dict(answer, training_used=True))
    result = review(answer)
    assert result == review(answer) and not result["body"]["training_allowed"]
    item = dict(kind="validation", known_ns=answer["known"], key=key, verdict=result["sha256"])
    mid = run(root, request(when + 3, previous=head), head)
    child = run(root, request(when + 5, items=[item], previous=mid), mid)
    (returned,) = returns.reopen(root, child)["questions"].values()
    assert returned["action"] == "VALIDATION_INCONCLUSIVE" and returned["parent"] == key
    with pytest.raises(ValueError):
        review(dict(answer, status="CONFIRMED"))


def test_chronological_technical_question_and_cost(tmp_path):
    root = tmp_path.resolve()
    tech = returns.technical
    topic = "L10_TO_BOOKING"

    def audit(i):
        return dict(
            session=digest(["session", i]),
            revision="a" * 40,
            source=digest(i),
            instrument_ref=tech.digest(SCOPE["instrument"]),
            status="REVIEW",
            technical_questions=[topic],
            technical_references={topic: [digest(["cycle", i])]},
            first_ms=1000 * i,
            last_ms=1000 * i + 50,
            counts=dict(switches=1),
            authority="NONE",
            learning_export=False,
            productive_apply=False,
        )

    first, second = audit(1), audit(2)
    item = dict(
        kind="technical", first=first, later=second, first_known_ns=11 * 10**8, known_ns=3 * 10**9
    )
    spread = dict(kind="spread", known_ns=5 * 10**9)
    spread["return"] = dict(
        contract=dict(instrument=SCOPE["instrument"]),
        gap_id=digest("gap"),
        proof_digest=digest("raw"),
        registered="1970-01-01T00:00:01Z",
        received="1970-01-01T00:00:02Z",
        times=dict(measurement="1970-01-01T00:00:04Z"),
        observed_bps="4",
        expected_bps="1",
        disposition="REJECTED_REALITY_GAP",
    )
    t = 6 * 10**9
    for other in (
        first,
        dict(second, learning_export=True),
        dict(second, instrument_ref=digest("else")),
        dict(second, revision="b" * 40),
        dict(second, status="OPEN_EVIDENCE"),
    ):
        with pytest.raises(ValueError):
            run(root, request(t, items=[dict(item, later=other)]))
    with pytest.raises(ValueError):
        run(root, request(t, items=[dict(item, first_known_ns=2 * 10**9)]))
    head = run(root, request(t, items=[item, spread]))
    tasks = returns.reopen(root, head)["questions"].values()
    assert {q["action"] for q in tasks} == {"REVIEW_COST_MODEL", topic + "_REVIEW_RECURRENCE"}
    assert all(not q["training_allowed"] for q in tasks)
    assert all("counts" not in q and "technical_references" not in q for q in tasks)
    parent = next(
        k for k, q in returns.reopen(root, head)["questions"].items() if q["purpose"] == "QUOTE"
    )
    late = dict(spread, parent=parent)
    with pytest.raises(ValueError, match="ANSWER_CLOCK"):
        run(root, request(t + 1, items=[late], previous=head), head)
    late["known_ns"] = 11 * 10**9
    late["return"] = dict(
        spread["return"],
        registered="1970-01-01T00:00:07Z",
        received="1970-01-01T00:00:08Z",
        times=dict(measurement="1970-01-01T00:00:10Z"),
        proof_digest=digest("new"),
        gap_id=digest("new gap"),
        disposition="WITHIN_THRESHOLD",
        observed_bps="1",
    )
    mid = run(root, request(9 * 10**9, previous=head), head)
    child = run(root, request(12 * 10**9, items=[late], previous=mid), mid)
    (reply,) = returns.reopen(root, child)["questions"].values()
    assert reply["action"] == "REPLICATE_SPREAD" and reply["previous_action"] == "REVIEW_COST_MODEL"


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_admission_shadow_delivery_with_original_chain(case, monkeypatch, slot):
    from tests.ops import test_scheduled_learning_research_v1 as native
    from scripts.ops import offline_candidate_shadow_v1 as companion
    from src.experiments import scheduled_candidate_shadow_v1 as shadow

    a = native.intake
    row, root = native.prepare(slot, monkeypatch)
    a.BASE.mkdir(exist_ok=True)
    run_id = native.inputs.RUN
    item = row["episodes"][0] if slot in (2, 5) else row
    key = item["review_key"]

    def deliver(instruction):
        return companion.deliver(
            a.BASE, a.STORE, run_id, slot, key, instruction=instruction, trusted=digest(instruction)
        )

    monkeypatch.setattr(a.review, "prepare", lambda *_: dict(slots={str(slot): row}))
    result = a._slot(run_id, slot, row, research=True)[0]
    assert result["status"] == "RESEARCH_VERIFIED", result
    work = root / "research"
    chain = meta.read_v1(work / "chain.json")
    instruction = dict(
        chain=digest(chain),
        experiment_id=chain["measurements"][0]["experiment_id"],
        first_close="2027-01-01T00:01:00Z",
        tolerance=0.01,
    )
    with pytest.raises(ValueError):
        deliver(dict(instruction, chain=digest("different")))
    monkeypatch.setattr(
        native.research, "_dataset", lambda *_: pytest.fail("unexpected market capture")
    )
    received = []
    advance = shadow.advance

    def tracked(path, source, **kwargs):
        received.append(kwargs)
        return advance(path, source, **kwargs)

    monkeypatch.setattr(shadow, "advance", tracked)
    with pytest.raises(ValueError, match="SHADOW_NOT_QUALIFIED"):
        deliver(instruction)
    assert received == [dict(instruction=instruction, trusted=digest(instruction), minute=None)], (
        result
    )
    assert not (work / "candidate-shadow").exists()


@pytest.mark.parametrize("failed", [False, True])
def test_candidate_reaches_next_request(tmp_path, capsys, failed):
    import json
    from scripts.ops import offline_candidate_shadow_v1 as companion

    root = tmp_path.resolve()
    folder = root / "candidate-shadow"
    plan = dict(
        authority="NONE",
        question=dict(instrument=SCOPE["instrument"], experiment_id=digest("experiment")),
        gvef=digest("receipt"),
        registered="1970-01-01T00:01:00Z",
        first_close="1970-01-01T00:05:00Z",
    )
    measured = dict(
        authority="NONE",
        plan=digest(plan),
        received="1970-01-01T00:07:01Z",
        known="1970-01-01T00:07:02Z",
    )
    ready = dict(
        authority="NONE",
        plan=digest(plan),
        known=measured["known"],
        economic_acceptance=False,
        funding_cashflow_proven=False,
        candidate_shadow_evidence=digest(measured),
        experiment=plan["question"]["experiment_id"],
        gap=digest("gap"),
        disposition="REJECTED_REALITY_GAP" if failed else "WITHIN_THRESHOLD",
        failure=digest("failure") if failed else None,
        next_question="INVESTIGATE_MODEL_DIVERGENCE" if failed else "REPLICATE_INDEPENDENTLY",
    )
    for name, value in (("ready", ready), ("measurement", measured), ("plan", plan)):
        meta.publish_v1(folder / (name + ".json"), value)
    item = companion.observation(root, dict(plan=digest(plan), status="VERIFIED", result=ready))
    control = dict(request=request(item["known_ns"] + 1, items=[item]), previous=None)
    path = root / "input.json"
    meta.publish_v1(path, control)
    cli = ["--root", str(root), "--input", str(path), "--sha256"]
    with pytest.raises(ValueError, match="INPUT_PIN"):
        returns.main([*cli, "0" * 64])
    assert returns.main([*cli, digest(control)]) == 0
    data = json.loads(capsys.readouterr().out)
    (task,) = data["questions"].values()
    assert task["action"] == ready["next_question"] and task["recipient"] == "SELF_LEARNING_META"
    assert not data["productive_apply_authorized"]
    with pytest.raises(ValueError, match="CANDIDATE"):
        run(
            root,
            request(
                item["known_ns"] + 1,
                items=[dict(item, ready=dict(ready, experiment=digest("other")))],
            ),
        )


def test_slow_meta_answer_survives_intermediate_generation(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    k, f, l, args, _ = trial(root, "C", monkeypatch)
    l["value"] = 0
    pin = complete(root, k, f, l)
    when = l["known_ns"] + 1
    head = run(root, request(when, {"C": {k: pin}}))
    ((key, task),) = returns.reopen(root, head)["questions"].items()
    plan = sealed(dict(args[0]["body"], frozen_ns=when + 1))
    history = sealed(
        dict(args[1]["body"], plan=plan["sha256"], cutoff_ns=when + 2, feedback21=digest(task))
    )
    agenda = returns.next_trial(
        root,
        head,
        key,
        plan,
        history,
        trusted_plan=plan["sha256"],
        trusted_evidence=history["sha256"],
    )["agenda"]
    target = agenda["sha256"]
    frozen = dict(
        f,
        agenda=target,
        target=digest(target),
        registered_ns=when + 3,
        predictions={
            d["sha256"]: dict(registration=digest(["new", d["sha256"]]), probability="0.5")
            for d in agenda["body"]["drafts"]
        },
    )
    meta.freeze(root, target, frozen, trusted=digest(frozen))
    middle = run(root, request(when + 4, previous=head), head)
    assert not returns.reopen(root, middle)["questions"]
    label = dict(
        l,
        source=digest("later"),
        target=frozen["target"],
        freeze=digest(frozen),
        observed_ns=when + 5,
        known_ns=when + 6,
    )
    result = complete(root, target, frozen, label)
    ref = {"C": {target: result}}
    later = run(root, request(when + 7, ref, previous=middle), middle)
    (answer,) = returns.reopen(root, later)["questions"].values()
    assert answer["parent"] == key and answer["previous_action"] == "REVIEW_DETERIORATION"
    assert answer["action"] == "REVIEW_NO_GAIN"
    with pytest.raises(ValueError, match="ANSWERED"):
        returns.next_trial(
            root,
            later,
            key,
            plan,
            history,
            trusted_plan=plan["sha256"],
            trusted_evidence=history["sha256"],
        )
    last = run(root, request(when + 8, ref, previous=later), later)
    assert not returns.reopen(root, last)["questions"]
    entry = root / "next-research" / digest(SCOPE) / "trials" / (key + ".json")
    trial_row = meta.read_v1(entry)
    entry.unlink()
    meta.publish_v1(entry, dict(trial_row, parent=digest("wrong")))
    with pytest.raises(ValueError, match="META_PARENT"):
        returns.reopen(root, last)


def test_separate_delayed_replies_per_technical_topic(tmp_path):
    root = tmp_path.resolve()
    tech = returns.technical
    topics = ["L10_DECIMAL_CONTACT", "L10_TO_BOOKING"]

    def sample(i):
        return dict(
            session=digest(["session", i]),
            revision="a" * 40,
            source=digest(i),
            instrument_ref=tech.digest(SCOPE["instrument"]),
            status="REVIEW",
            technical_questions=topics,
            technical_references={topic: [digest([i, topic])] for topic in topics},
            first_ms=1000 * i,
            last_ms=1000 * i + 50,
            counts=dict(switches=1),
            authority="NONE",
            learning_export=False,
            productive_apply=False,
        )

    def item(i):
        return dict(
            kind="technical",
            first=sample(i),
            later=sample(i + 1),
            first_known_ns=i * 10**9 + 10**8,
            known_ns=(i + 1) * 10**9 + 10**8,
        )

    head = run(root, request(3 * 10**9, items=[item(1)]))
    parents = {q["route"]: key for key, q in returns.reopen(root, head)["questions"].items()}
    assert sorted(parents) == topics
    middle = run(root, request(5 * 10**9 + 1, previous=head), head)

    def advance(mapping):
        return run(
            root,
            request(6 * 10**9, items=[dict(item(4), parents=mapping)], previous=middle),
            middle,
        )

    with pytest.raises(ValueError, match="ANSWER"):
        advance({topics[0]: parents[topics[1]]})
    child = advance(parents)
    result = returns.reopen(root, child)["questions"]
    assert {q["route"]: q["parent"] for q in result.values()} == parents
    with pytest.raises(ValueError, match="ANSWER"):
        run(
            root, request(10 * 10**9, items=[dict(item(7), parents=parents)], previous=child), child
        )
