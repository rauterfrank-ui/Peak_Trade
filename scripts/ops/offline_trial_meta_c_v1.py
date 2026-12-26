"""One isolated Paper feature recheck alongside a separately measured MA search.

freeze precedes the new outcome, settle reads it, next_generation replays both
owners. The caller pins development inputs, both replies and their arrival times.
A search decision is never a Brier observation or a training sample.
"""

from decimal import Context, Decimal, localcontext
from hashlib import sha256
from pathlib import Path

from scripts.ops import offline_trial_cycle_v1 as trial
from scripts.ops import offline_trial_meta_b_v1 as search
from src.experiments import double_play_feedback_v1 as feedback
from src.experiments import double_play_forecast_loop_v1 as history
from src.experiments import double_play_forecast_v1 as model
from src.experiments import double_play_meta_loops_v1 as loops
from src.experiments import double_play_meta_questions_v1 as study
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1 as digest, read_v1
from src.experiments.scheduled_core_learning_v1 import _require, _safe, _utc
from src.learning.deterministic_decision_outcome_v0.self_learning_provenance_eligibility_v1 import (
    offline_test_intake_v1,
)
from src.research.instrument_id_canonicalization_v1 import validate_instrument_id_format_v1

NS = 10**9
ARMS = ("spread", "scope")


def _ns(t):
    _require(history._clock(t), "C_CLOCK")
    value = Decimal(str(t)) * NS
    _require(value == int(value), "C_PRECISION")
    return int(value)


def _agenda(plan, pairs, cutoff, receipt):
    evidence = feedback.sealed(
        dict(
            role="DEVELOPMENT",
            lane="C",
            plan=plan["sha256"],
            ack22=plan["body"]["ack22"],
            feedback21=receipt,
            cutoff_ns=cutoff,
            pairs=pairs,
            gaps=[],
            **trial.returns.LIMITS,
        )
    )
    return loops.question(
        plan, evidence, trusted_plan=plan["sha256"], trusted_evidence=evidence["sha256"]
    )


def _window(source, target, h):
    # This synthetic projection has exactly one measured horizon. Do not mix
    # foreign archive metadata, labels for another horizon or censored targets.
    _require(
        set(source)
        == set(
            "role cohort stamp windows book_sha256 book deadline counter distance decision observed episode old target mark".split()
        )
        and set(source["windows"]) == {str(h)}
        and set(target)
        == set(
            "decision observed fill horizon_seconds window_status side nominal known_at end turn_minus_exit exit_minus_hold".split()
        )
        and target["window_status"] == "MEASURED"
        and target["horizon_seconds"] == h,
        "C_WINDOW",
    )
    w = source["windows"][str(h)]
    _require(
        set(w)
        == set(
            "target_time status known_at end turn_minus_exit exit_minus_hold book_time receipt turn_minus_recorded turn_minus_hold flows".split()
        )
        and set(w["flows"]) == set("HSUG")
        and history._clock(w["book_time"])
        and history._clock(w["receipt"])
        and w["book_time"] < source["deadline"]
        and w["receipt"] >= source["stamp"] + h,
        "C_WINDOW",
    )


def _score(packet, source, target, frozen, first):
    history._check_packet(packet, source, first, 0)
    fill = source["stamp"]
    _window(source, target, frozen["body"]["horizon_seconds"])
    case = dict(status="COMMON_EXIT", divergence=None, packet=packet, fill_cutoff=fill)
    row = dict(frozen=frozen, choices=model.consume(case, frozen), fill=fill)
    model.settle(row, target, source)
    _require(set(row["scores"]) == set(frozen["body"]["models"]), "C_NO_ESTIMATE")
    return row


def _models(packet, seconds, training, arms):
    # The forecast owner fits a common prefix. Expose only the preselected arms
    # to the choice and measurement owners, never the combined feature model.
    frozen = model.freeze(model.inputs(packet), seconds, training)["body"]
    models = {k: frozen["models"][k] for k in ("base", *arms)}
    _require(all(m["forecast"] is not None for m in models.values()), "C_NO_ESTIMATE")
    return feedback.sealed(dict(frozen, models=models))


def _feature(candidate, arm, frozen, scored, previous=None):
    (field,) = model.signal.ARMS[arm]
    return feedback.feature_return(
        candidate, frozen["body"]["entry"], field, arm, frozen, scored, previous
    )


def _prepare(work, design):
    d = design
    _require(
        set(d)
        == {
            "source",
            "role",
            "authority",
            "b_plan",
            "ack22",
            "training",
            "review",
            "packet",
            "seconds",
            "seed",
            "frozen_ns",
        }
        and d["source"] == trial.SOURCE
        and d["role"] == "DEVELOPMENT"
        and d["authority"] == "NONE"
        and study.pin(d["ack22"])
        and study.positive(d["frozen_ns"])
        and type(d["seed"]) is int
        and type(d["seconds"]) is int
        and d["seconds"] in model.signal.dp.HORIZONS
        and d["training"],
        "C_DESIGN",
    )
    b = read_v1(_safe(work, "meta-b/plan.json"))
    p = d["packet"]
    prior, source, target = d["review"]
    h = d["seconds"]
    _require(
        digest(b) == d["b_plan"]
        and b["schema"] == "offline_trial_meta_b.v1"
        and b["implementation"] == search._implementation()
        and b["authority"] == "NONE"
        and b["lane"] == "B"
        and b["source"] == trial.SOURCE
        and b["shadow"]["question"]["instrument"] == p["instrument"]
        and _utc(b["shadow"]["registered"]).value <= d["frozen_ns"]
        and set(p) == history._FIELDS
        and all(history._clock(p[k]) for k in ("trigger", "book_time", "funding_deadline"))
        and p["observed"] + h < p["funding_deadline"]
        and target.get("window_status") == "MEASURED"
        and "known_at" in target
        and _ns(target["known_at"]) < d["frozen_ns"] < _ns(p["observed"]),
        "C_PLAN",
    )
    _require(validate_instrument_id_format_v1(p["instrument"]), "C_INSTRUMENT")
    _, family, base, quote, settlement, native = p["instrument"].split(":")
    _require(
        family == "linear_perpetual"
        and p["currency"] == quote == settlement
        and b["shadow"]["underlying"] == f"{base}-{quote}"
        and b["shadow"]["native"] == native.upper(),
        "C_CONTRACT",
    )
    for _, src, t in d["training"]:
        _window(src, t, h)
    first = d["training"][0][0]
    packets = [row[0] for row in d["training"]] + [prior, p]
    entry = model.inputs(p)
    _require(
        len({x["decision"] for x in packets}) == len(packets)
        and all(
            x["decision"]
            and model.inputs(x)["side"] == entry["side"]
            and all(
                x[k] == first[k] for k in ("instrument", "currency", "unit", "fee_rate", "session")
            )
            for x in packets
        )
        and all(
            t["window_status"] == "MEASURED" and _ns(t["known_at"]) < _ns(prior["observed"])
            for _, _, t in d["training"]
        ),
        "C_PREFIX",
    )
    trace = history.replay(*zip(*d["training"], strict=True), h)
    version = trace["heads"][entry["side"]]
    training = history._history(trace["versions"][version]["body"])
    _require(len(training) == len(d["training"]), "C_HISTORY")
    old = _models(prior, h, training, ARMS)
    scored = _score(prior, source, target, old, first)
    pairs = {arm: _feature(version, arm, old, scored) for arm in ARMS}
    scope = dict(
        candidate=version,
        seconds=h,
        **{k: entry[k] for k in ("instrument", "side", "currency", "session")},
    )
    plan = feedback.sealed(
        dict(
            rule=study.RULE,
            lane="C",
            metric="BRIER",
            unit="1",
            budget=1,
            seed=d["seed"],
            cohort=digest(scope),
            frozen_ns=d["frozen_ns"],
            ack22=d["ack22"],
            candidates=[
                dict(
                    id=digest([version, arm]),
                    feature=model.signal.ARMS[arm][0],
                    question="DOUBLE_PLAY_SINGLE_FEATURE_" + arm.upper(),
                )
                for arm in ARMS
            ],
        )
    )
    agenda = _agenda(plan, list(pairs.values()), _ns(p["observed"]), digest(pairs))
    (draft,) = [x["body"] for x in agenda["body"]["drafts"] if x["body"]["with_meta"]]
    (arm,) = [k for k in ARMS if model.signal.ARMS[k] == (draft["candidate"]["feature"],)]
    frozen = _models(p, h, training, [arm])
    previous = pairs[arm]["finding"]
    request = _feature(version, arm, frozen, dict(scores={}), previous)["request"]
    return dict(
        design=d,
        implementation=sha256(Path(__file__).read_bytes()).hexdigest(),
        plan=plan,
        pairs=pairs,
        agenda=agenda,
        arm=arm,
        frozen=frozen,
        request=request,
        **trial.returns.LIMITS,
    )


def freeze(root, design, *, trusted_design):
    """The review and future packet have disjoint identities from the fixed training prefix."""
    work = trial._root(root)
    _require(digest(design) == trusted_design, "C_DESIGN_PIN")
    with offline_test_intake_v1("PAPER_EXCHANGE"), localcontext(Context(prec=28)):
        prepared = _prepare(work, design)
    trial.store.save(_safe(work, "meta-c/frozen.json"), prepared)
    return digest(prepared)


def _answer(work, outcome, parent):
    saved = read_v1(_safe(work, "meta-c/frozen.json"))
    _require(
        digest(saved) == parent
        and set(outcome) == {"parent", "source", "target"}
        and outcome["parent"] == parent,
        "C_PARENT",
    )
    d = saved["design"]
    with offline_test_intake_v1("PAPER_EXCHANGE"), localcontext(Context(prec=28)):
        _require(digest(_prepare(work, d)) == parent, "C_REPLAY")
        arm = saved["arm"]
        frozen = saved["frozen"]
        row = _score(d["packet"], outcome["source"], outcome["target"], frozen, d["training"][0][0])
        pair = _feature(
            saved["request"]["body"]["scope"]["candidate"],
            arm,
            frozen,
            row,
            saved["pairs"][arm]["finding"],
        )
        _require(pair["request"] == saved["request"] and pair["finding"], "C_QUESTION")
        known = _ns(row["target"]["known_at"])
    return saved, dict(
        parent=parent,
        lane="C",
        outcome=outcome,
        pair=pair,
        choices=row["choices"],
        known_ns=known,
        **trial.returns.LIMITS,
    )


def settle(root, outcome, *, trusted_freeze, trusted_outcome):
    work = trial._root(root)
    _require(digest(outcome) == trusted_outcome, "C_OUTCOME_PIN")
    _, answer = _answer(work, outcome, trusted_freeze)
    trial.store.save(_safe(work, "meta-c/result.json"), answer)
    return digest(answer)


def next_generation(root, batch, search_request, shadow_answer, *, trusted_batch, trusted_rows):
    """All-or-nothing read of two distinct parents, strictly before this cutoff."""
    work = trial._root(root)
    _require(
        digest(batch) == trusted_batch
        and set(batch) == {"cutoff_ns", "replies"}
        and study.positive(batch["cutoff_ns"])
        and isinstance(batch["replies"], list)
        and len(batch["replies"]) == 2
        and {r.get("lane") for r in batch["replies"]} == {"B", "C"},
        "BC_BATCH",
    )
    cutoff = batch["cutoff_ns"]
    refs = {r["lane"]: r for r in batch["replies"]}
    replies = {}
    for lane, ref in refs.items():
        row = read_v1(_safe(work, "meta-" + lane.lower() + "/result.json"))
        _require(
            set(ref) == {"lane", "parent", "result", "received_ns"}
            and row["lane"] == lane
            and ref["result"] == digest(row)
            and ref["parent"] == row["plan" if lane == "B" else "parent"]
            and study.positive(ref["received_ns"])
            and ref["received_ns"] < cutoff,
            "BC_REPLY",
        )
        replies[lane] = row
    b, c = replies["B"], replies["C"]
    b_at = _utc(b["with_reply"]["feedback"]["next_search_record"]["created_at"]).value
    _require(
        b_at <= refs["B"]["received_ns"] and c["known_ns"] <= refs["C"]["received_ns"], "BC_CLOCK"
    )
    frozen, replayed = _answer(work, c["outcome"], c["parent"])
    _require(
        frozen["design"]["b_plan"] == b["plan"] and digest(replayed) == refs["C"]["result"], "BC_C"
    )
    checked = search.compare(
        root,
        search_request,
        shadow_answer,
        trusted_plan=b["plan"],
        trusted_answer=b["answer"],
        trusted_rows=trusted_rows,
    )
    _require(digest(checked) == refs["B"]["result"], "BC_B")
    finding = c["pair"]["finding"]["body"]
    index = {}
    receipts = {}
    for lane, purpose, action in (
        ("B", "SEARCH_DECISION", b["task"]["action"]),
        ("C", "FEATURE", finding["next"]),
    ):
        ref = refs[lane]
        receipts[lane] = feedback.intake(
            index,
            ref["result"],
            purpose,
            ref["parent"],
            ref["received_ns"],
            cutoff,
            digest(ref),
            action,
        )
    with offline_test_intake_v1("PAPER_EXCHANGE"), localcontext(Context(prec=28)):
        agenda = _agenda(
            frozen["plan"], [*frozen["pairs"].values(), c["pair"]], cutoff, digest(receipts["C"])
        )
    (decision,) = [
        x
        for x in agenda["body"]["decisions"]
        if c["pair"]["finding"]["sha256"] in x["rank"]["signals"]
    ]
    (original,) = [x for x in frozen["agenda"]["body"]["decisions"] if x["selected"]]
    _require(
        original["candidate"] == decision["candidate"]
        and set(decision["rank"]["signals"])
        == set(original["rank"]["signals"]) | {c["pair"]["finding"]["sha256"]},
        "BC_NOT_CONSUMED",
    )
    result = dict(
        cutoff_ns=cutoff,
        prior_feature_review=original,
        replies=refs,
        receipts=receipts,
        search=dict(
            selected=b["selected"],
            task=b["task"],
            changed_by_reply=b["changed_by_reply"],
            priorities_changed_by_reply=b["priorities_changed_by_reply"],
            tied_at_top=b["tied_at_top"],
        ),
        representation=agenda,
        feature_review=decision,
        **trial.returns.LIMITS,
    )
    trial.store.save(_safe(work, "meta-c/generation.json"), result)
    return result
