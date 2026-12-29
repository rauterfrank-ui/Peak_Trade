"""10d. One bounded offline follow-up per isolated B/C generation."""

from scripts.ops import offline_trial_feedback_v1 as trials
from scripts.ops import offline_trial_meta_c_v1 as generation
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed, stamp
from src.experiments.double_play_feedback_v1 import digest, OWNERS
from src.learning import stunde_null_meta_a_v1 as prior
from src.learning import stunde_null_v1 as start

VERSION = "stunde_null_meta_d.v1"
store = trials.meta
returns = trials.returns
READERS = store.study.READERS


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_META_D_" + reason)


def _path(root, name):
    prior.original._offline()
    return generation._safe(generation.trial._root(root), "meta-d/" + name + ".json")


def _parents(root, gen, state, role, source):
    refs = gen["replies"]
    _check(
        set(refs) == {"B", "C"}
        and len({refs[k]["parent"] for k in refs}) == 2
        and len({refs[k]["result"] for k in refs}) == 2,
        "PARENTS",
    )
    work = generation.trial._root(root)
    plan = trials.read_v1(work / "meta-b/plan.json")
    frozen = trials.read_v1(work / "meta-c/frozen.json")
    packet = frozen["design"]["packet"]
    scope = state["scope"]
    _check(
        digest(plan) == refs["B"]["parent"] == frozen["design"]["b_plan"]
        and digest(frozen) == refs["C"]["parent"]
        and plan["shadow"]["native"] == source["native"] == scope["native"]
        and plan["shadow"]["question"]["instrument"] == scope["instrument"] == packet["instrument"]
        and scope["currency"] == packet["currency"]
        and scope["seconds"] == frozen["design"]["seconds"]
        and scope["session"] == role["session"]
        and scope["case"] == role["case"]
        and type(scope["slot"]) is int
        and scope["slot"] == role["slot"]
        and scope["surface"] == role["surface"],
        "SCOPE",
    )
    # These are measured SL11 questions, distinct from the native B and C receipts.
    tasks = state["questions"]
    _check(
        len(tasks) == 2
        and {t["route"] for t in tasks.values()} == {"B", "C"}
        and len({t["source"] for t in tasks.values()}) == 2,
        "QUESTIONS",
    )
    parents = {}
    for key, task in tasks.items():
        lane = task["route"]
        ref = refs[lane]
        if lane == "C":
            original = trials.read_v1(store.path(root, task["source"], "agenda"))
            measured = read(original, task["source"])
            features = frozen["plan"]["body"]["candidates"]
            _check(
                measured["cutoff_ns"] > frozen["design"]["frozen_ns"]
                and all(x["body"]["candidate"] in features for x in measured["drafts"]),
                "FEATURE_ORIGIN",
            )
        purpose = "SEARCH_DECISION" if lane == "B" else "FEATURE"
        event = gen["receipts"][lane]["event"]
        binding = event["binding"]
        _check(
            binding["context"] == ref["parent"]
            and binding["source"] == ref["result"]
            and event["reason"] == digest(ref)
            and binding["recipient"] == task["recipient"] == OWNERS[purpose]
            and task["purpose"] == purpose
            and task == returns._pending(state, key)
            and task["known_ns"] < state["cutoff_ns"] <= gen["cutoff_ns"]
            and ref["received_ns"] < gen["cutoff_ns"],
            "RECEIPT",
        )
        parents[lane] = dict(
            key=key,
            question=digest(task),
            agenda=task["source"],
            native=ref,
            receipt=digest(gen["receipts"][lane]),
            action=task["action"],
        )
    return parents


def choose(
    root, bundle, run, pointer, mandate, batch, request, answer, *, trusted_mandate, trusted_rows
):
    """Replay both actual producers. Priority is supplied by the pinned development mandate."""
    prior.original._offline()
    m = read(mandate, trusted_mandate)
    _check(
        set(m)
        == {
            "authority",
            "role",
            "bundle",
            "slot",
            "pointer",
            "batch",
            "order",
            "budget",
            "repeat",
            "start_ns",
            "end_ns",
            "target",
        }
        and m["authority"] == "NONE"
        and m["role"] == "DEVELOPMENT"
        and m["order"] in (["B", "C"], ["C", "B"])
        and type(m["slot"]) is int
        and m["slot"] in (1, 2, 4, 5)
        and m["pointer"] == digest(pointer)
        and m["batch"] == digest(batch)
        and type(m["budget"]) is int
        and m["budget"] in (0, 1)
        and pin(m["target"])
        and stamp(m["start_ns"])
        and stamp(m["end_ns"])
        and stamp(batch["cutoff_ns"])
        and batch["cutoff_ns"] < m["start_ns"] < m["end_ns"],
        "MANDATE",
    )
    state = returns.reopen(root, pointer)
    source = read(bundle, m["bundle"])["shared"]["body"]["question"]["scope"]
    slot = m["slot"]
    scope = dict(source, slot=slot, surface=prior.public._ROLES[slot][0], git_sha=run.sha)
    roles = prior._roles(bundle, m["bundle"], run, scope, state["cutoff_ns"])
    (role,) = [r for r in roles if r["slot"] == slot]
    gen = generation.next_generation(
        root, batch, request, answer, trusted_batch=m["batch"], trusted_rows=trusted_rows
    )
    parents = _parents(root, gen, state, role, source)
    repeat = m["repeat"]
    if repeat is not None:
        _check(
            set(repeat) == {"key", "reason"}
            and isinstance(repeat["reason"], str)
            and repeat["reason"].strip()
            and repeat["key"] in state["questions"]
            and state["questions"][repeat["key"]]["action"] == "REVIEW_NO_GAIN",
            "REPEAT",
        )
    # A priority change and a feature signal are reasons to review, never measured gain.
    signals = {
        "B": gen["search"]["priorities_changed_by_reply"] or gen["search"]["changed_by_reply"],
        "C": gen["feature_review"]["rank"]["signals"]
        != gen["prior_feature_review"]["rank"]["signals"],
    }
    selected = None
    reasons = {}
    for lane in m["order"]:
        item = parents[lane]
        if not m["budget"]:
            reason = "WAIT_BUDGET"
        elif not signals[lane]:
            reason = "NO_NEW_SIGNAL"
        elif item["action"] == "REVIEW_NO_GAIN" and (not repeat or repeat["key"] != item["key"]):
            reason = "REPEAT_NOT_MANDATED"
        elif item["action"] not in ("REVIEW_DETERIORATION", "REVIEW_NO_GAIN"):
            reason = "INDEPENDENT_REVIEW"
        elif selected:
            reason = "DEFERRED_BY_PRIORITY"
        else:
            reason = "SELECTED"
            selected = lane
        reasons[lane] = reason
    decision = sealed(
        dict(
            schema=VERSION,
            **prior.LIMITS,
            mandate=m,
            parents=parents,
            pointer=pointer,
            generation=digest(gen),
            role=role,
            lane=selected,
            reasons=reasons,
            reader=READERS[selected] if selected else None,
            cutoff_ns=gen["cutoff_ns"],
        )
    )
    store.save(_path(root, decision["sha256"]), decision)
    return decision


def _current(root, decision, anchor):
    prior.original._offline()
    d = read(decision, anchor)
    lane = d["lane"]
    _check(
        d["schema"] == VERSION
        and lane in READERS
        and d["reader"] == READERS[lane]
        and d["mandate"]["budget"] == 1
        and d["reasons"][lane] == "SELECTED",
        "HOLD",
    )
    _check(pin(anchor) and trials.read_v1(_path(root, anchor)) == decision, "ORIGIN")
    work = generation.trial._root(root)
    gen = trials.read_v1(work / "meta-c/generation.json")
    for tag in ("b", "c"):
        ref = d["parents"][tag.upper()]["native"]
        path = work / ("meta-" + tag)
        name = "plan.json" if tag == "b" else "frozen.json"
        _check(
            digest(trials.read_v1(path / name)) == ref["parent"]
            and digest(trials.read_v1(path / "result.json")) == ref["result"],
            "SOURCE",
        )
    state = returns.reopen(root, d["pointer"])
    _check(
        digest(gen) == d["generation"]
        and digest(d["pointer"]) == d["mandate"]["pointer"]
        and all(
            digest(returns._pending(state, v["key"])) == v["question"]
            for v in d["parents"].values()
        ),
        "STALE",
    )
    return d


def dispatch(
    root, decision, plan, evidence, *, trusted_decision, trusted_plan, trusted_evidence, **search
):
    """Reserve one common unit before the existing reader can publish either lane."""
    d = _current(root, decision, trusted_decision)
    lane = d["lane"]
    p = read(plan, trusted_plan)
    key = d["parents"][lane]["key"]
    _check(
        p["lane"] == lane
        and p.get("authority", "NONE") == "NONE"
        and all(
            p.get(k, False) is False
            for k in ("registration_allowed", "training_allowed", "productive_apply_authorized")
        ),
        "PLAN",
    )
    bridge = p if lane == "B" else read(evidence, trusted_evidence)
    _check(
        p["cohort"] == d["pointer"]["cohort"]
        and bridge["feedback21"] == d["parents"][lane]["question"]
        and type(p["budget"]) is int
        and p["budget"] == 1
        and stamp(p["frozen_ns"])
        and d["cutoff_ns"] < p["frozen_ns"] < d["mandate"]["start_ns"],
        "PLAN",
    )
    if lane == "C":
        original = trials.read_v1(generation.trial._root(root) / "meta-c/frozen.json")
        _check(p["candidates"] == original["plan"]["body"]["candidates"], "FEATURES")
    pins = dict(trusted_plan=trusted_plan, trusted_evidence=trusted_evidence, **search)
    agenda = store.loops.question(plan, evidence, **pins)
    a = agenda["body"]
    _check(
        a["status"] == "CHOICE_CHANGED"
        and p["frozen_ns"] < a["cutoff_ns"] < d["mandate"]["start_ns"]
        and all(x["body"]["reader"] == READERS[lane] for x in a["drafts"]),
        "AGENDA",
    )
    reservation = dict(
        decision=trusted_decision,
        plan=trusted_plan,
        evidence=trusted_evidence,
        agenda=agenda["sha256"],
    )
    lease = _path(root, "reservation")
    previous = d["pointer"]
    if returns._path(root, previous["cohort"], previous["result"]).exists():
        _check(lease.is_file() and trials.read_v1(lease) == reservation, "ALREADY_CLOSED")
    store.save(lease, reservation)
    choice = trials.select(root, d["pointer"], key, plan, evidence, **pins)
    c = choice["body"]
    _check(
        c["agenda"] == agenda["sha256"]
        and c["parent"] == key
        and c["lane"] == lane
        and len(c["selected"]) == 1,
        "CHOICE",
    )
    store.save(_path(root, "dispatch"), dict(reservation=reservation, selection=choice["sha256"]))
    return choice


def _issued(root, decision, anchor):
    d = _current(root, decision, anchor)
    sent = trials.read_v1(_path(root, "dispatch"))
    r = trials.read_v1(_path(root, "reservation"))
    _check(r == sent["reservation"] and r["decision"] == anchor, "DISPATCH")
    return d, r["agenda"], sent["selection"]


def freeze(root, decision, frozen, *, trusted_decision, trusted):
    d, agenda, selection = _issued(root, decision, trusted_decision)
    m = d["mandate"]
    _check(
        frozen["target"] == m["target"]
        and stamp(frozen["registered_ns"])
        and frozen["registered_ns"] < m["start_ns"],
        "WINDOW",
    )
    for item in d["parents"].values():
        previous = trials.read_v1(store.path(root, item["agenda"], "predictions"))
        _check(
            frozen["target"] != previous["target"]
            and {p["registration"] for p in frozen["predictions"].values()}.isdisjoint(
                p["registration"] for p in previous["predictions"].values()
            ),
            "REUSE",
        )
    picked = trials.forecasts(root, agenda, frozen, trusted_selection=selection, trusted=trusted)
    store.save(
        _path(root, "freeze"), dict(selection=selection, picked=picked["sha256"], forecast=trusted)
    )
    return picked


def close(root, decision, label, *, trusted_decision, trusted):
    """Measure once and replay the successor from both predictions and the later observation."""
    d, agenda, selection = _issued(root, decision, trusted_decision)
    f = trials.read_v1(_path(root, "freeze"))
    m = d["mandate"]
    _check(
        f["selection"] == selection
        and f["forecast"] == label["freeze"]
        and stamp(label["observed_ns"])
        and m["start_ns"] <= label["observed_ns"] < m["end_ns"],
        "OBSERVATION",
    )
    result, child = trials.close(
        root, d["pointer"], agenda, label, trusted_forecasts=f["picked"], trusted=trusted
    )
    state = returns.reopen(root, child)
    ((key, task),) = state["questions"].items()
    lane = d["lane"]
    _check(
        child["previous"] == d["pointer"]["result"]
        and task["parent"] == d["parents"][lane]["key"]
        and task["source"] == agenda
        and task["route"] == lane
        and task["known_ns"] == label["known_ns"]
        and state["cutoff_ns"] > task["known_ns"],
        "SUCCESSOR",
    )
    receipt = sealed(
        dict(
            schema=VERSION,
            **prior.LIMITS,
            decision=trusted_decision,
            result=result,
            child=child,
            key=key,
            task=task,
            remaining=0,
        )
    )
    store.save(_path(root, "receipt"), receipt)
    return trials.read_v1(_path(root, "receipt"))


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("parents", "roles", "trials", "routing", "tests", "n1")
    _check(
        set(body) == {"schema", "register", "authority", *keys}
        and body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and all(pin(body[k]) for k in keys)
        and len({body[k] for k in keys}) == len(keys),
        "REPORT",
    )
    return {
        k: dict(v, check=report_pin if v["first_case"] == "10d" else None)
        for k, v in start.routes(raw).items()
    }
