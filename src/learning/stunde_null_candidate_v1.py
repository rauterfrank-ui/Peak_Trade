"""09a. A prospective, separately confirmed MA question, never a trading instruction."""

from hashlib import sha256

from src.experiments import scheduled_candidate_shadow_v1 as shadow
from src.experiments import scheduled_research_decision_v1 as decisions
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.double_play_comparison_lock_v1 import pin, read, stamp
from src.learning import stunde_null_replies_v1 as replies
from src.learning import stunde_null_research_context_v1 as context
from src.learning import stunde_null_slot3_public_v1 as slots
from src.learning import stunde_null_v1 as start

VERSION = "stunde_null_candidate.v1"


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_CANDIDATE_" + reason)


def _ns(value):
    return int(shadow._utc(value).value)


def _origin(work, packet, parent, question, now):
    """01b identifies the envelope bytes, while the instruction identifies the body."""
    b = packet["binding"]
    case = parent["cases"][question]
    q = case["trigger"]
    trace = case["trace"]
    _check(
        parent["schema"] == replies.VERSION
        and parent["case"] == "01b"
        and parent["register"] == start.REGISTER
        and parent["authority"] == "NONE"
        and stamp(parent["as_of"])
        and parent["as_of"] * replies.NS <= now
        and case["disposition"] == "CHAIN_READ"
        and case["first"] is None
        and case["job_state"] in ("RETURNED", "FINISHED")
        and question == replies.question_id(q) == case["question"]
        and q["kind"] == "RESEARCH"
        and q["origin"] == packet["learning_evidence"]["content_hash"]
        and q["session"] == b["session"]
        and q["native"] == b["native"]
        and q["selection"] == b["initial_selection"]
        and q["known_ns"] == _ns(b["known_at"])
        and q["start_ns"] == _ns(b["measurement"]["decision_at"])
        and q["end_ns"] == _ns(b["observed_at"])
        and [t["stage"] for t in trace] == [s[0] for s in replies.RESEARCH]
        and all(
            t["status"] == "READ"
            and t["answer"]["question"] == question
            and t["answer"]["origin"] == q["origin"]
            and t["answer"]["stage"] == t["stage"]
            and t["answer"]["readable"] is True
            for t in trace
        ),
        "01B",
    )
    for t, path in ((trace[0], work.parent / "admitted.json"), (trace[-1], work / "chain.json")):
        _check(
            path.resolve() == path
            and sha256(path.read_bytes()).hexdigest() == t["answer"]["proof"],
            "PROOF",
        )


def _roles(run, binding, study, trial):
    parent = study["parent"]
    roles = parent["roles"]
    variant = parent["variant"]
    identity = context.review.plan._identity(variant)
    experiment = context.review.plan.sl02.derive_experiment_id_v1(identity["identity_digest"])
    _check(
        study["schema"] == context.VERSION
        and all(study[k] == v for k, v in context.LIMITS.items())
        and parent["native"] == binding["native"]
        and parent["primary"] == experiment == trial["experiment_id"]
        and identity["git_sha"] == run.sha
        and variant["strategy_params"] == trial["holdout"]["parameters"]
        and binding["surface"] == slots._ROLES[binding["slot"]][0]
        and parent["blockers"] == []
        and study["regime"]["status"] == "OFFLINE_REVIEW"
        and study["portfolio"]["status"] == "DIAGNOSTIC_ONLY"
        and pin(parent["case"])
        and len(roles) == len(slots._ROLES)
        and len({r["session"] for r in roles}) == 5
        and len({r["case"] for r in roles}) == 1
        and pin(roles[0]["case"])
        and all(
            type(r["slot"]) is int
            and r["slot"] == i
            and r["session"] == run.session(i)
            and (r["surface"], r["role"]) == role
            and r["authority"] == "NONE"
            for r, (i, role) in zip(roles, slots._ROLES.items(), strict=True)
        ),
        "08C",
    )
    return identity


def inspect(
    run,
    work,
    packet,
    chain,
    *,
    instruction,
    trusted,
    preflight,
    preflight_pin,
    design_pin,
    study,
    answers,
    prior_plan=None,
    design=None,
):
    """Read the independent preflight and detect the first missing receipt before any write."""
    _check(
        isinstance(instruction, dict)
        and set(instruction) == {"chain", "experiment_id", "first_close", "tolerance"}
        and digest_v1(instruction) == trusted
        and instruction["chain"] == digest_v1(chain)
        and isinstance(instruction["first_close"], str),
        "INSTRUCTION",
    )
    b = packet["binding"]
    slot = b["slot"]
    source = chain["source"]
    _check(
        type(slot) is int
        and slot in (1, 2, 4, 5)
        and b["session"] == run.session(slot)
        and b["run"] == run.identity()
        and source["admission"] == digest_v1(packet)
        and all(source[k] == b[k] for k in ("slot", "session", "surface", "review_key", "run"))
        and packet["authority"] == "NONE"
        and packet["learning_evidence"]["content_hash"] == chain["learning_digest"]
        and read_v1(shadow._safe(work.parent, "admitted.json")) == packet
        and digest_v1(read_v1(shadow._safe(work, "chain.json"))) == instruction["chain"],
        "SOURCE",
    )
    trials = chain["research_panel"]["trials"]
    eid = instruction["experiment_id"]
    selected = [t for t in trials if t["experiment_id"] == eid]
    _check(
        len(selected) == 1 and len({t["experiment_id"] for t in trials}) == len(trials),
        "EXPERIMENT",
    )
    trial = selected[0]
    verdict = decisions.trial_decision(chain, trial, b["instrument"])
    _check(
        verdict["status"] == decisions.AWAITING
        and not trial["shadow_question"]["unresolved_before_shadow"],
        "HOLD",
    )
    now = _ns(shadow._clock())
    first = _ns(instruction["first_close"])
    limit = first - context.MINUTE
    completed = read_v1(shadow._safe(work, "completion-clock.json"))["end"]
    p = read(preflight, preflight_pin)
    _check(
        set(p)
        == {
            *({"realization"} if design is not None else set()),
            "schema",
            "instruction",
            "question",
            "answers",
            "study",
            "criteria",
            "frozen_ns",
            "development_ns",
            "reviewed_ns",
            "receipt",
            "status",
            "authority",
        }
        and p["schema"] == (VERSION if design is None else "stunde_null_candidate.v2")
        and p["instruction"] == trusted
        and p["authority"] == "NONE"
        and p["status"] == "PASS"
        and p["receipt"] == chain["evaluation"]["receipt_id"]
        and pin(p["receipt"])
        and all(stamp(p[k]) for k in ("frozen_ns", "development_ns", "reviewed_ns"))
        and p["frozen_ns"] < p["development_ns"] < _ns(trial["holdout"]["start"])
        and _ns(completed) <= p["reviewed_ns"] <= now
        and p["reviewed_ns"] < limit
        and set(p["criteria"])
        == {
            "corpus",
            "reference",
            "costs",
            "minimum_edge",
            "uncertainty",
            "risk",
            "comparison",
            "replication",
        }
        and all(pin(v) for v in p["criteria"].values()),
        "11A",
    )
    job_path = shadow._safe(work, "jobs/" + chain["learning_digest"] + ".json")
    if job_path.exists():
        _check(("family_design" in read_v1(job_path)) == (design is not None), "VERSION")
    if design is not None:
        from src.learning import stunde_null_schedule_v1 as schedule

        d = schedule._read(design, design_pin)
        realized = schedule.resolve(work, chain, design, design_pin)
        _check(
            read_v1(shadow._safe(work, "s4-schedule/design.json")) == design
            and read_v1(shadow._safe(work, "s4-schedule/realization.json")) == realized,
            "REALIZATION",
        )
        r = read(realized, p["realization"])
        _check(
            d["native"] == b["native"]
            and d["instrument"] == b["instrument"]
            and d["revision"] == run.sha
            and d["slot"] == slot
            and d["due"] == run.created // 86400 * 86400 + schedule.master.CRON
            and d["frozen_ns"] == p["frozen_ns"]
            and d["development_ns"] == p["development_ns"]
            and r["experiment"] == eid
            and r["criteria"] == p["criteria"]
            and r["decision"] == verdict,
            "RESOLUTION",
        )
    else:
        # This independent pin predates development. The later preflight cannot replace it.
        _check(
            digest_v1(
                dict(
                    schema=VERSION,
                    native=b["native"],
                    experiment=eid,
                    frozen_ns=p["frozen_ns"],
                    development_ns=p["development_ns"],
                    criteria=p["criteria"],
                )
            )
            == design_pin,
            "DESIGN",
        )
    ctx = read(study, p["study"])
    identity = _roles(run, b, ctx, trial)
    _check(
        p["criteria"]["corpus"] == identity["dataset_digest"]
        and p["criteria"]["costs"] == identity["cost_model_digest"]
        and p["criteria"]["risk"] == identity["risk_policy_digest"],
        "CRITERIA",
    )
    _check(context._at(ctx["cutoff"]) <= p["reviewed_ns"], "CUTOFF")
    parent = read(answers, p["answers"])
    _check(_ns(completed) <= parent["as_of"] * replies.NS, "01B_TIME")
    _origin(work, packet, parent, p["question"], p["reviewed_ns"])
    venue = read_v1(shadow._safe(work, "market/source.json"))["venue"]
    _check(venue["instId"] == b["native"], "VENUE")
    path = shadow._safe(work, "candidate-shadow/plan.json")
    plan = read_v1(path) if path.exists() else None
    _check(
        (plan is None and prior_plan is None)
        or (
            plan is not None
            and digest_v1(plan) == prior_plan
            and p["reviewed_ns"] <= _ns(plan["registered"]) <= now
        ),
        "RECEIPT",
    )
    # Validate the window independently of whether it is still possible to register.
    expected = shadow._plan(
        chain,
        trial,
        b,
        completed,
        registered=plan["registered"] if plan else completed,
        first_close=instruction["first_close"],
        tolerance=instruction["tolerance"],
        underlying=venue["uly"],
    )
    if plan is not None:
        _check(digest_v1(expected) == prior_plan, "PLAN")
    return dict(
        question=p["question"],
        instruction=trusted,
        preflight=preflight_pin,
        design=design_pin,
        experiment=eid,
        slot=slot,
        native=b["native"],
        limit_ns=limit,
        status="REGISTERED" if plan else "EXPIRED" if now >= limit else "MISSING_FIRST_RECEIPT",
        plan=prior_plan,
        authority="NONE",
    )


def dispatch(run, work, packet, chain, request):
    """Called under the original research lease. Never handles a minute or supplies a clock."""
    _check(
        isinstance(request, dict)
        and ("design" not in request or isinstance(request["design"], dict))
        and set(request) - {"prior_plan", "design"}
        == {
            "instruction",
            "trusted",
            "preflight",
            "preflight_pin",
            "design_pin",
            "study",
            "answers",
        },
        "FIELDS",
    )
    duty = inspect(run, work, packet, chain, **request)
    _check(duty["status"] != "EXPIRED", "EXPIRED")
    if duty["status"] == "REGISTERED":
        # Re-reading the first receipt must not finalize a later study (09b).
        return dict(
            plan=duty["plan"],
            registration=duty,
            status="REGISTERED",
            result=None,
            authority="NONE",
            economic_acceptance=False,
        )
    result = shadow.advance(
        work, chain, instruction=request["instruction"], trusted=request["trusted"]
    )
    receipt = inspect(run, work, packet, chain, **dict(request, prior_plan=result["plan"]))
    return dict(result, registration=receipt)


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    keys = ("archive", "registration", "roles", "tests", "n1")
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
        k: dict(v, check=report_pin if v["first_case"] == "09a" else None)
        for k, v in start.routes(raw).items()
    }
