"""Two native inputs, two measured questions and a single offline follow-up."""

from copy import deepcopy
from dataclasses import replace
import pytest

from src.learning import stunde_null_meta_d_v1 as d
from tests.learning import test_stunde_null_meta_a_v1 as roles
from tests.ops import test_double_play_meta_questions_v1 as questions
from tests.ops import test_offline_learning_returns_v1 as past
from tests.ops import test_offline_trial_meta_c_v1 as native
from tests.ops.test_offline_trial_meta_c_v1 import offline_cycle as offline_cycle

dg = d.digest
sealed = d.sealed


def inputs(cycle):
    root = cycle[0]
    request, parent, plan, order = native.search_plan(cycle)
    pin = native.freeze(root, native.design(parent, "scope"))
    feature = native.settle(root, native.reply(pin, -1))
    rows = [native.b.minute(plan, i, "flat") for i in range(plan["count"])]
    tape = [dg(x) for x in rows]
    answer = d.generation.trial.supply(
        root, rows, trusted_order=order, trusted_rows=tape, as_of=rows[-1]["close"]
    )
    search = d.generation.search.compare(
        root, request, answer, trusted_plan=parent, trusted_answer=dg(answer), trusted_rows=tape
    )
    t = d.generation._utc(request.created_at).value
    batch = dict(
        cutoff_ns=t + 2,
        replies=[
            dict(lane="B", parent=parent, result=dg(search), received_ns=t + 1),
            dict(lane="C", parent=pin, result=feature, received_ns=(native.T + 65) * native.c.NS),
        ],
    )
    return batch, request, answer, tape


def setup(cycle, mp, slot, tied):
    root = cycle[0]
    batch, request, answer, tape = inputs(cycle)
    bundle = roles.bundle()
    (view,) = [p["body"] for p in bundle["body"]["views"] if p["body"]["slot"] == slot]
    scope = dict(
        questions.SCOPE,
        instrument=native.INSTRUMENT,
        currency="USDT",
        native="ETH-USDT-SWAP",
        **{k: view[k] for k in ("case", "slot", "surface", "session")},
    )
    for k, v in scope.items():
        mp.setitem(questions.SCOPE, k, v)
    # Use the actual two feature identities from this native generation.
    work = d.generation.trial._root(root)
    features = d.trials.read_v1(work / "meta-c/frozen.json")["plan"]["body"]["candidates"]

    def cohort_plan(*args, **kw):
        plan, history = questions.setup_pair(*args, **kw)
        plan.update(candidates=features, frozen_ns=native.T * native.c.NS)
        history.update(plan=dg(plan), cutoff_ns=(native.T + 10) * native.c.NS)
        return plan, history

    def observation(name):
        pair = questions.pair(name)
        q = sealed(dict(pair["request"]["body"], at=native.T + 1))
        return dict(
            request=q,
            finding=sealed(dict(pair["finding"]["body"], request=q["sha256"], known=native.T + 2)),
        )

    mp.setattr(past.choices, "pair", observation)
    mp.setattr(past.choices, "setup_pair", cohort_plan)
    refs = {}
    plans = {}
    when = 0
    for lane in ("B", "C"):
        k, f, label, args, kw = past.trial(root, lane, mp)
        label["value"] = 0
        if tied:
            for p in f["predictions"].values():
                p["probability"] = "0.5"
            label["freeze"] = dg(f)
        refs[lane] = {k: past.complete(root, k, f, label)}
        plans[lane] = (args, kw)
        when = max(when, label["known_ns"] + 1)
    head = past.run(root, past.request(when, refs, scope=scope))
    tasks = {t["route"]: (k, t) for k, t in d.returns.reopen(root, head)["questions"].items()}
    at = d.generation._utc("2026-09-03T03:04:00Z").value
    m = dict(
        authority="NONE",
        role="DEVELOPMENT",
        order=["B", "C"],
        budget=1,
        slot=slot,
        bundle=bundle["sha256"],
        pointer=dg(head),
        batch=dg(batch),
        repeat=None,
        target=dg(["future", dg(head)]),
        start_ns=at + 2,
        end_ns=at + 100,
    )

    def choose(mandate, data=batch):
        return d.choose(
            root,
            bundle,
            roles.RUN,
            head,
            sealed(mandate),
            data,
            request,
            answer,
            trusted_mandate=dg(mandate),
            trusted_rows=tape,
        )

    def following(lane):
        (plan, history), opts = plans[lane]
        opts = dict(opts)
        task = tasks[lane][1]
        body = dict(plan["body"], frozen_ns=batch["cutoff_ns"] + 1)
        if lane == "B":
            opts.update(
                request=replace(opts["request"], created_at="2026-09-03T03:04:00Z"),
                created_at="2026-09-03T03:03:00Z",
            )
            body.update(feedback21=dg(task), search=dg(past.choices.plain(opts["request"])))
        else:
            history = sealed(
                dict(history["body"], plan=dg(body), cutoff_ns=at, feedback21=dg(task))
            )
            opts["trusted_evidence"] = history["sha256"]
        return sealed(body), history, dict(opts, trusted_plan=dg(body))

    return m, choose, following, tasks, batch


def forecasts(root, a, m, tied=False):
    agenda = d.trials.read_v1(d.store.path(root, a, "agenda"))["body"]
    return dict(
        agenda=a,
        registered_ns=agenda["cutoff_ns"] + 1,
        target=m["target"],
        cohort=agenda["cohort"],
        role="DEVELOPMENT",
        authority="NONE",
        lane=agenda["lane"],
        predictions={
            x["sha256"]: dict(
                registration=dg(["new", x["sha256"]]),
                probability="0.5" if tied else ("0.8" if x["body"]["with_meta"] else "0.2"),
            )
            for x in agenda["drafts"]
        },
    )


@pytest.mark.parametrize(
    "slot,lane,tied", [(1, "B", False), (4, "B", True), (2, "C", False), (5, "C", True)]
)
def test_follow(offline_cycle, monkeypatch, slot, lane, tied):
    root = offline_cycle[0]
    m, choose, following, tasks, batch = setup(offline_cycle, monkeypatch, slot, tied)
    other = "C" if lane == "B" else "B"
    m["order"] = [lane, other]
    if tied:
        assert choose(m)["body"]["lane"] is None
        m["repeat"] = dict(key=tasks[lane][0], reason="Unresolved paired loss on a fresh target")
    decision = choose(m)
    choice = decision["body"]
    assert choice["lane"] == lane and choice["reader"] == d.READERS[lane]
    assert choice["reasons"][other] == ("REPEAT_NOT_MANDATED" if tied else "DEFERRED_BY_PRIORITY")
    assert choice["role"]["slot"] == slot
    anchor = decision["sha256"]

    def issue(packet, which):
        p, h, kw = following(which)
        return d.dispatch(root, packet, p, h, trusted_decision=packet["sha256"], **kw)

    with pytest.raises(ValueError, match="PLAN"):
        issue(decision, other)
    selected = issue(decision, lane)
    assert selected == issue(decision, lane)
    if not tied:
        alternative = choose(dict(m, order=[other, lane]))
        assert alternative["body"]["lane"] == other
        with pytest.raises(ValueError, match="IMMUTABLE_CONFLICT"):
            issue(alternative, other)
    a = selected["body"]["agenda"]
    assert selected["body"]["arm"] == ("with_meta" if tied else "control")
    frozen = forecasts(root, a, m)

    def register(f):
        return d.freeze(root, decision, f, trusted_decision=anchor, trusted=dg(f))

    with pytest.raises(ValueError, match="WINDOW"):
        register(dict(frozen, registered_ns=m["start_ns"]))
    old = d.trials.read_v1(d.store.path(root, tasks[other][1]["source"], "predictions"))
    copied = deepcopy(frozen)
    next(iter(copied["predictions"].values()))["registration"] = next(
        iter(old["predictions"].values())
    )["registration"]
    with pytest.raises(ValueError, match="REUSE"):
        register(copied)
    picked = register(frozen)
    (row,) = picked["body"]["rows"]
    assert row["reader"] == d.READERS[lane] and row["probability"] == ("0.8" if tied else "0.2")
    label = dict(
        target=m["target"],
        freeze=dg(frozen),
        value=1,
        source=dg(["later", a]),
        observed_ns=m["start_ns"],
        known_ns=m["end_ns"],
        role="DEVELOPMENT",
        authority="NONE",
    )

    def close(value):
        return d.close(root, decision, value, trusted_decision=anchor, trusted=dg(value))

    with pytest.raises(ValueError, match="OBSERVATION"):
        close(dict(label, observed_ns=m["end_ns"]))
    result = close(label)
    assert result == close(label)
    with pytest.raises(ValueError, match="IMMUTABLE_CONFLICT"):
        close(dict(label, value=0))
    receipt = result["body"]
    assert receipt["result"]["body"]["selected_brier_sum"] == ("0.04" if tied else "0.64")
    assert receipt["remaining"] == 0 and receipt["authority"] == "NONE"
    state = d.returns.reopen(root, receipt["child"])
    assert state["questions"] == {receipt["key"]: receipt["task"]}
    assert receipt["task"]["action"] == "NEEDS_INDEPENDENT_TEST"
    assert d.returns._pending(state, tasks[other][0]) == tasks[other][1]


def test_guards(offline_cycle, monkeypatch):
    root = offline_cycle[0]
    m, choose, following, tasks, batch = setup(offline_cycle, monkeypatch, 2, True)
    b, c = batch["replies"]
    for rows in (
        [b],
        [b, b],
        [b, dict(c, parent=b["parent"])],
        [b, dict(c, result=b["result"])],
        [c, dict(b, received_ns=batch["cutoff_ns"])],
    ):
        v = dict(batch, replies=rows)
        with pytest.raises(ValueError, match="BC_"):
            choose(dict(m, batch=dg(v)), v)
    for change in (
        dict(slot=3),
        dict(slot=5),
        dict(role="LIVE"),
        dict(budget=True),
        dict(budget=2),
        dict(repeat=dict(key=tasks["B"][0], reason=" ")),
    ):
        with pytest.raises(ValueError, match="MANDATE|SCOPE|REPEAT"):
            choose(dict(m, **change))
    stop = choose(dict(m, budget=0))
    assert set(stop["body"]["reasons"].values()) == {"WAIT_BUDGET"}
    p, h, kw = following("B")
    with pytest.raises(ValueError, match="HOLD"):
        d.dispatch(root, stop, p, h, trusted_decision=stop["sha256"], **kw)
    assert not d._path(root, "reservation").exists()
    decision = choose(dict(m, repeat=dict(key=tasks["C"][0], reason="Fresh comparison")))
    assert decision["body"]["lane"] == "C"
    bad = deepcopy(decision)
    bad["body"]["reader"] = "OPT"
    with pytest.raises(ValueError, match="SEAL"):
        d.dispatch(root, bad, p, h, trusted_decision=decision["sha256"], **kw)

    p, h, kw = following("C")
    anchor = decision["sha256"]
    with pytest.raises(ValueError, match="FEATURES"):
        changed = sealed(dict(p["body"], candidates=[]))
        d.dispatch(
            root,
            decision,
            changed,
            h,
            trusted_decision=anchor,
            **dict(kw, trusted_plan=changed["sha256"]),
        )
    choice = d.dispatch(root, decision, p, h, trusted_decision=anchor, **kw)
    f = forecasts(root, choice["body"]["agenda"], m, tied=True)
    d.freeze(root, decision, f, trusted=dg(f), trusted_decision=anchor)
    label = dict(
        target=m["target"],
        freeze=dg(f),
        value=0,
        source=dg("tied"),
        observed_ns=m["start_ns"],
        known_ns=m["end_ns"],
        role="DEVELOPMENT",
        authority="NONE",
    )
    result = d.close(root, decision, label, trusted=dg(label), trusted_decision=anchor)["body"]
    assert result["remaining"] == 0 and result["task"]["action"] == "REVIEW_NO_GAIN"
    assert d.trials.read_v1(d._path(root, "reservation"))["decision"] == anchor
