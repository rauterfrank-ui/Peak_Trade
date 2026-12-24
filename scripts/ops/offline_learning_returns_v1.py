"""Offline next research questions from externally pinned owner receipts. No service entry."""

from decimal import Decimal
from pathlib import Path

from scripts.ops import review_slot3_scope_for_learning_v1 as technical
from scripts.ops import scheduled_double_play_study_v1 as paper
from src.experiments import double_play_feedback_v1 as feedback
from src.experiments import double_play_meta_questions_v1 as questions
from scripts.ops import offline_meta_return_v1 as meta
from src.experiments.canonical_research_prepared_execution_v1 import read_v1
from src.experiments.double_play_feedback_v1 import digest
from src.experiments.scheduled_core_learning_v1 import _safe, _utc

LIMITS = dict(
    authority="NONE",
    training_allowed=False,
    registration_allowed=False,
    productive_apply_authorized=False,
)


def check(ok, code):
    if not ok:
        raise ValueError("OFFLINE_RETURN_" + code)


def _paper(item, scope, known):
    comparison = item["comparison"]
    model = item["model"]
    check(
        comparison["schema"] == "scheduled_turn_comparison.v1"
        and model["schema"] == "scheduled_turn_net.v1"
        and comparison["authority"] == model["authority"] == "NONE"
        and comparison["productive_apply_authorized"]
        is model["productive_apply_authorized"]
        is False
        and comparison["model"] == digest(model)
        and model["horizon_seconds"] == scope["seconds"] == 60,
        "PAPER_MODEL",
    )
    receipt = comparison["receipt"]
    packet = receipt["packet"]
    check(
        packet["instrument"] == scope["instrument"]
        and packet["side"] == scope["side"]
        and packet["session"] != model["session"]
        and model["frozen_at"] < packet["observed"]
        and receipt
        == dict(
            paper.turn.choice(model, packet, version=digest(model)),
            loaded_ns=receipt["loaded_ns"],
            read_ns=receipt["read_ns"],
        ),
        "PAPER_ORIGIN",
    )
    raw = {k: v for k, v in comparison.items() if k != "economic_feedback"}
    effect = paper._economic_feedback(raw)
    check(
        effect["status"] == "MEASURED"
        and effect["currency"] == scope["currency"]
        and paper.turn.unix_ns(effect["known_at"]) <= known
        and all(comparison["economic_feedback"][k] == v for k, v in effect.items()),
        "PAPER_EFFECT",
    )
    result = comparison["result"]
    for name in ("full", "without_latest"):
        observed = receipt["choices"][name]
        check(
            result["comparison"][name]["candidate"] == (observed and observed["candidate"]),
            "PAPER_CHOICE",
        )
    witness = result["witness"]
    check(
        witness["sha256"] == digest(receipt)
        and paper.turn.unix_ns(model["frozen_at"])
        < receipt["loaded_ns"]
        <= paper.turn.unix_ns(packet["observed"])
        <= receipt["read_ns"]
        <= witness["modified_ns"]
        <= witness["changed_ns"]
        < paper.turn.unix_ns(effect["known_at"]),
        "PAPER_WITNESS",
    )
    return packet["ddo"], "ORIGINAL", effect["next_step"]


def _shadow(row, scope, known):
    sample = row["sample"]
    group = sample["scope"]
    check(
        row["schema"] == "scheduled_shadow_effect.v1"
        and row["authority"] == "NONE"
        and row["productive_apply_authorized"] is False
        and group["slot"] in (1, 4)
        and group["instrument"] == scope["instrument"]
        and all(
            group[k] == scope[k]
            for k in ("native", "config", "git_sha", "strategy", "horizon", "target")
            if k in scope
        )
        and questions.pin(row["prior"])
        and sample["case"] != row["prior_case"]
        and _utc(sample["decision_at"]) <= _utc(sample["known_at"]) <= _utc(sample["created_at"])
        and _utc(sample["created_at"]).value <= known,
        "SHADOW_SCOPE",
    )
    effect = row["effect"]
    if row["kind"] == "safety":
        check(
            effect["status"] == "REPLAY_COMPARED"
            and effect["can_mutate_safety"] is False
            and effect["current"]
            in ("TRUE_POSITIVE", "TRUE_NEGATIVE", "FALSE_POSITIVE", "FALSE_NEGATIVE"),
            "SAFETY_PAIR",
        )
        return sample["case"], "RISK", "RECHECK_" + effect["current"]
    check(
        row["kind"] == "market"
        and effect["status"] in ("NUMERIC_EFFECT", "SAME_PREDICTION")
        and effect["baseline_fresh"] is True
        and effect["decision_consumption_proven"] is False,
        "MARKET_PAIR",
    )
    actual = effect["realized_log_return"]
    old, new = (effect[key]["mean_return"] for key in ("baseline", "candidate"))
    delta = abs(actual - old) - abs(actual - new)
    check(
        delta == effect["absolute_error_reduction"] and new - old == effect["mean_delta"],
        "MARKET_ERROR",
    )
    return (
        sample["case"],
        "ORIGINAL",
        (
            "REVIEW_FORECAST_DETERIORATION"
            if delta < 0
            else "REPLICATE_FORECAST"
            if delta > 0
            else "REVIEW_NO_GAIN"
        ),
    )


def _routes(item, scope, known):
    kind = item["kind"]
    if kind == "paper":
        yield (
            *_paper(item, scope, known),
            kind,
            paper.turn.unix_ns(item["comparison"]["receipt"]["packet"]["observed"]),
        )
    elif kind == "shadow":
        row = item["effect"]
        yield (*_shadow(row, scope, known), row["kind"], _utc(row["sample"]["decision_at"]).value)
    elif kind == "spread":
        row = item["return"]
        check(
            row["contract"]["instrument"] == scope["instrument"]
            and ("native" not in scope or row["contract"]["native"] == scope["native"])
            and _utc(row["registered"]) < _utc(row["received"]) < _utc(row["times"]["measurement"])
            and _utc(row["times"]["measurement"]).value <= known
            and row["disposition"] in ("REJECTED_REALITY_GAP", "WITHIN_THRESHOLD"),
            "SPREAD",
        )
        check(
            questions.pin(row["gap_id"])
            and questions.pin(row["proof_digest"])
            and all(Decimal(str(row[k])).is_finite() for k in ("observed_bps", "expected_bps")),
            "QUOTE",
        )
        yield (
            row["proof_digest"],
            "QUOTE",
            (
                "REVIEW_COST_MODEL"
                if row["disposition"] == "REJECTED_REALITY_GAP"
                else "REPLICATE_SPREAD"
            ),
            kind,
            _utc(row["registered"]).value,
        )
    elif kind == "candidate":
        plan, measured, ready = item["plan"], item["measurement"], item["ready"]
        rejected = ready["disposition"] == "REJECTED_REALITY_GAP"
        check(
            plan["authority"] == measured["authority"] == ready["authority"] == "NONE"
            and ready["economic_acceptance"] is ready["funding_cashflow_proven"] is False
            and plan["question"]["instrument"] == scope["instrument"]
            and ("native" not in scope or plan["native"] == scope["native"])
            and plan["question"]["experiment_id"] == ready["experiment"]
            and questions.pin(plan["gvef"])
            and questions.pin(ready["gap"])
            and digest(plan) == ready["plan"] == measured["plan"]
            and digest(measured) == ready["candidate_shadow_evidence"]
            and measured["known"] == ready["known"]
            and _utc(ready["known"]).value == known
            and _utc(plan["registered"])
            < _utc(plan["first_close"])
            <= _utc(measured["received"])
            <= _utc(ready["known"])
            and ready["disposition"] in ("REJECTED_REALITY_GAP", "WITHIN_THRESHOLD")
            and (questions.pin(ready["failure"]) if rejected else ready["failure"] is None)
            and ready["next_question"]
            == ("INVESTIGATE_MODEL_DIVERGENCE" if rejected else "REPLICATE_INDEPENDENTLY"),
            "CANDIDATE",
        )
        yield (
            ready["plan"],
            "SEARCH_DECISION",
            ready["next_question"],
            kind,
            _utc(plan["registered"]).value,
        )
    elif kind == "technical":
        a, b = item["first"], item["later"]
        check(
            a["instrument_ref"] == technical.digest(scope["instrument"])
            and a["last_ms"] * 10**6 <= item["first_known_ns"] < b["first_ms"] * 10**6
            and b["last_ms"] * 10**6 <= known,
            "TECHNICAL_CLOCK",
        )
        answer = technical_return(
            a, b, trusted_first=technical.digest(a), trusted_later=technical.digest(b)
        )
        for finding in answer["answers"]:
            yield (
                digest([answer["first"], finding["topic"]]),
                "RISK",
                finding["topic"] + "_" + finding["action"],
                finding["topic"],
                b["first_ms"] * 10**6,
            )
    else:
        raise ValueError("OFFLINE_RETURN_KIND")


def _build(root, request, prior):
    scope = request["scope"]
    cohort = digest(scope)
    cutoff = request["cutoff_ns"]
    check(
        set(request) == {"scope", "previous", "cutoff_ns", "meta", "observations"}
        and questions.positive(cutoff)
        and scope["instrument"]
        and set(request["meta"]) <= set(questions.READERS),
        "REQUEST",
    )
    previous = request["previous"]
    check(
        (prior is None and previous is None)
        or (
            prior is not None
            and prior["cohort"] == cohort
            and prior["cutoff_ns"] < cutoff
            and digest(prior) == previous
        ),
        "PREDECESSOR",
    )
    index = dict(prior["index"]) if prior else {}
    tasks = {}
    answered = {entry["parent"] for entry in index.values() if entry["parent"] is not None}

    def earlier(key):
        check(prior and key in prior["index"], "MISSING_QUESTION")
        return prior["index"][key]["task"]

    def add(source, purpose, action, proof, known, *, route, parent=None):
        key = digest([cohort, purpose, source])
        if key in index:
            check(index[key]["proof"] == proof and index[key]["parent"] == parent, "CONFLICT")
            return
        if parent is not None:
            check(
                parent not in answered
                and earlier(parent)["issued_ns"] < known
                and earlier(parent)["route"] == route
                and earlier(parent)["purpose"] == purpose,
                "ANSWER",
            )
        delivery = feedback.intake({}, key, purpose, cohort, known, cutoff, proof, action)
        # Keep the original source key stable across attempts and different transport wrappers.
        receipt = delivery["receipt"]
        if parent is not None:
            answered.add(parent)
        tasks[key] = dict(
            source=source,
            purpose=purpose,
            action=action,
            recipient=receipt["recipient"],
            route=route,
            parent=parent,
            previous_action=earlier(parent)["action"] if parent else None,
            issued_ns=cutoff,
            proof=proof,
            known_ns=known,
            **LIMITS,
        )

        index[key] = dict(proof=proof, receipt=receipt, parent=parent, task=tasks[key])

    for lane, refs in request["meta"].items():
        result = meta.consume(root, refs, lane=lane, cohort=cohort, cutoff_ns=cutoff)
        for agenda, row in result["body"]["received"].items():
            answer = read_v1(meta.path(root, agenda, "settled"))["answer"]
            check(answer["sha256"] == digest(answer["body"]) == row["source"], "META_READBACK")
            origin = read_v1(meta.path(root, agenda, "origin"))["trial"]
            parent = None
            if origin is not None:
                parent = origin["key"]
                task = earlier(parent)
                path = _safe(root, f"next-research/{cohort}/trials/{parent}.json")
                trial = read_v1(path)
                agenda_body = questions.unpack(read_v1(meta.path(root, agenda, "agenda")), agenda)
                check(
                    digest(trial) == origin["digest"]
                    and trial["parent"] == digest(task)
                    and trial["agenda"] == agenda
                    and trial["plan"] == agenda_body["plan"]
                    and task["issued_ns"] < trial["frozen_ns"] < agenda_body["cutoff_ns"]
                    and task["action"] in ("REVIEW_DETERIORATION", "REVIEW_NO_GAIN"),
                    "META_PARENT",
                )
            add(
                agenda,
                "SEARCH_DECISION" if lane == "B" else "FEATURE",
                row["action"],
                digest([row["source"], origin]),
                answer["body"]["known_ns"],
                route=lane,
                parent=parent,
            )
    for item in request["observations"]:
        known = item["known_ns"]
        check(questions.positive(known) and known < cutoff, "CLOCK")
        if item["kind"] == "validation":
            check(
                prior is not None and set(item) == {"kind", "known_ns", "key", "verdict"},
                "VALIDATION",
            )
            key = item["key"]
            parent = earlier(key)
            verified = read_v1(_safe(root, f"next-research/{cohort}/reviews/{key}.json"))
            verdict = questions.unpack(verified, item["verdict"])
            check(
                parent["action"] == "NEEDS_INDEPENDENT_TEST"
                and verdict["parent"] == digest(parent)
                and verdict["version"] == parent["source"]
                and verdict["known_ns"] == known
                and verdict["training_allowed"] is verdict["automatic_follow_up"] is False,
                "VALIDATION_SOURCE",
            )
            add(
                item["verdict"],
                parent["purpose"],
                "VALIDATION_" + verdict["status"],
                digest(verified),
                known,
                route=parent["route"],
                parent=key,
            )
            continue
        allowed = {
            "paper": {"comparison", "model"},
            "technical": {"first", "later", "first_known_ns"},
            "spread": {"return"},
            "shadow": {"effect"},
            "candidate": {"plan", "measurement", "ready"},
        }
        check(
            item["kind"] in allowed
            and set(item) - {"parent", "parents"} == allowed[item["kind"]] | {"kind", "known_ns"}
            and (
                "parents" not in item
                or (
                    item["kind"] == "technical"
                    and "parent" not in item
                    and isinstance(item["parents"], dict)
                    and set(item["parents"]) <= set(item["first"]["technical_questions"])
                )
            ),
            "INPUT",
        )
        proof = digest({k: v for k, v in item.items() if k not in ("parent", "parents")})
        for source, purpose, action, route, start in _routes(item, scope, known):
            parent = item.get("parents", {}).get(route, item.get("parent"))
            if parent is not None:
                check(earlier(parent)["issued_ns"] < start, "ANSWER_CLOCK")
            add(source, purpose, action, proof, known, route=route, parent=parent)
    return dict(
        schema="offline_learning_returns.v1",
        cohort=cohort,
        scope=scope,
        cutoff_ns=cutoff,
        previous=previous,
        request=digest(request),
        index=index,
        questions=tasks,
        **LIMITS,
    )


def _path(root, cohort, previous):
    check(questions.pin(cohort) and (previous is None or questions.pin(previous)), "REFERENCE")
    return _safe(root, f"next-research/{cohort}/{previous or 'first'}.json")


def reopen(root, pointer):
    """Cold verify the complete prefix. No mutable head or processed flag."""
    ref = pointer
    stack = []
    seen = set()
    while ref is not None:
        key = ref["result"]
        check(
            questions.pin(key) and key not in seen and ref["cohort"] == pointer["cohort"], "CHAIN"
        )
        seen.add(key)
        packet = read_v1(_path(root, ref["cohort"], ref["previous"]))
        check(
            packet["request"]["previous"] == ref["previous"] and digest(packet["result"]) == key,
            "HISTORY",
        )
        stack.append(packet)
        ref = (
            dict(cohort=pointer["cohort"], result=ref["previous"], previous=packet["grandparent"])
            if ref["previous"] is not None
            else None
        )
    prior = None
    for packet in reversed(stack):
        rebuilt = _build(root, packet["request"], prior)
        check(
            digest(rebuilt) == digest(packet["result"]) and rebuilt["cohort"] == pointer["cohort"],
            "REPLAY",
        )
        prior = rebuilt
    return prior


def advance(root, request, *, trusted, previous=None):
    """One immutable successor per cohort and predecessor. The caller pins original inputs."""
    check(
        digest(request) == trusted
        and not root.resolve().is_relative_to(Path.home() / ".local/state/peak_trade"),
        "PIN",
    )
    prior = reopen(root, previous)
    result = _build(root, request, prior)
    pointer = dict(cohort=result["cohort"], previous=result["previous"], result=digest(result))
    meta.save(
        _path(root, pointer["cohort"], pointer["previous"]),
        dict(request=request, grandparent=prior and prior["previous"], result=result),
    )
    check(reopen(root, pointer) == result, "READBACK")
    return pointer


def _pending(row, key):
    check(
        key in row["index"] and not any(entry["parent"] == key for entry in row["index"].values()),
        "ANSWERED",
    )
    return row["index"][key]["task"]


def next_trial(root, pointer, key, plan, evidence, *, trusted_plan, trusted_evidence, **search):
    """A neutral/adverse finding reopens its own research lane, never a productive apply."""
    row = reopen(root, pointer)
    task = _pending(row, key)
    lane = {"SEARCH_DECISION": "B", "FEATURE": "C"}[task["purpose"]]
    spec = questions.unpack(plan, trusted_plan)
    bridge = spec if lane == "B" else questions.unpack(evidence, trusted_evidence)
    check(
        spec["lane"] == lane
        and spec["cohort"] == row["cohort"]
        and row["cutoff_ns"] < spec["frozen_ns"]
        and bridge["feedback21"] == digest(task)
        and task["action"] in ("REVIEW_DETERIORATION", "REVIEW_NO_GAIN"),
        "NEXT_TRIAL",
    )
    agenda = meta.loops.question(
        plan, evidence, trusted_plan=trusted_plan, trusted_evidence=trusted_evidence, **search
    )
    if agenda["body"]["status"] != "CHOICE_CHANGED":
        return meta._publish_agenda(root, agenda)
    target = _safe(root, f"next-research/{row['cohort']}/trials/{key}.json")
    trial = dict(
        parent=digest(task),
        frozen_ns=spec["frozen_ns"],
        plan=trusted_plan,
        evidence=trusted_evidence,
        agenda=agenda["sha256"],
    )
    meta.save(target, trial)
    return meta._publish_agenda(root, agenda, origin=dict(key=key, digest=digest(trial)))


def independent(root, pointer, key, plan, receipt, *, trusted_plan, trusted_receipt):
    row = reopen(root, pointer)
    task = _pending(row, key)
    check(
        task["action"] == "NEEDS_INDEPENDENT_TEST"
        and plan["parent"] == digest(task)
        and plan["loop"] == {"SEARCH_DECISION": "B", "FEATURE": "C"}[task["purpose"]]
        and plan["version"] == task["source"]
        and plan["development_session"] == row["scope"]["session"]
        and plan["issued"] > task["issued_ns"],
        "INDEPENDENT",
    )
    verdict = feedback.independent_return(
        plan, receipt, trusted_plan=trusted_plan, trusted_receipt=trusted_receipt
    )
    if receipt is not None:
        check(
            questions.pin(receipt["gvef"])
            and questions.pin(receipt["measurement"])
            and receipt.get("authority", "NONE") == "NONE"
            and receipt.get("productive_apply_authorized", False) is False,
            "VALIDATION_EVIDENCE",
        )
        verdict = feedback.sealed(dict(verdict["body"], known_ns=receipt["known"]))
        meta.save(_safe(root, f"next-research/{row['cohort']}/reviews/{key}.json"), verdict)
    return verdict


def technical_observation(snapshot, revision, *, trusted):
    """Reduce an admitted C snapshot to a technical question and opaque cycle references."""
    check(technical.digest(snapshot) == trusted, "C_SNAPSHOT")
    row = technical._audit(snapshot, revision)
    check(row["status"] in ("REVIEW", "CHECKED"), "C_SOURCE")
    marks = snapshot["market"]["marks"]
    switches = [m for m in marks if m["recorded"]["switched"]]
    references = {}
    for topic in row["technical_questions"]:
        group = marks if topic == "L10_DECIMAL_CONTACT" else switches
        references[topic] = [technical.digest([trusted, topic, m["cycle"]]) for m in group]
    return dict(
        row,
        technical_references=references,
        revision=revision,
        instrument_ref=technical.digest(snapshot["canonical"]),
        first_ms=marks[0]["event_ms"],
        last_ms=marks[-1]["event_ms"],
    )


def technical_return(first, later, *, trusted_first, trusted_later):
    """Recheck a specific C finding in a later closed review. Diagnostic only."""
    for row, pin in ((first, trusted_first), (later, trusted_later)):
        check(
            technical.digest(row) == technical.token(pin)
            and row["authority"] == "NONE"
            and row["learning_export"] is row["productive_apply"] is False
            and row["status"] in ("REVIEW", "CHECKED")
            and sorted(row["technical_references"]) == row["technical_questions"]
            and all(
                refs and all(technical.token(ref) for ref in refs)
                for refs in row["technical_references"].values()
            ),
            "C_REVIEW",
        )
    check(
        first["status"] == "REVIEW"
        and first["technical_questions"]
        and technical.token(first["revision"], 40) == later["revision"]
        and technical.token(first["instrument_ref"]) == later["instrument_ref"]
        and 0 < first["first_ms"] <= first["last_ms"] < later["first_ms"] <= later["last_ms"]
        and technical.token(first["session"]) != technical.token(later["session"])
        and technical.token(first["source"]) != technical.token(later["source"]),
        "C_RECHECK",
    )
    counts = later["counts"]
    covered = counts.get("switches", 0) > 0 and not any(
        counts.get(k, 0)
        for k in (
            "no_previous_observation",
            "transition_unobserved",
            "rejected",
            "tied_events",
            "host_interruptions",
        )
    )
    answers = []
    for topic in first["technical_questions"]:
        matches = later["technical_references"].get(topic, [])
        answers.append(
            dict(
                topic=topic,
                references=first["technical_references"][topic],
                later_references=matches,
                action="REVIEW_RECURRENCE"
                if matches
                else "NOT_REPRODUCED"
                if covered
                else "REQUIRE_MORE_COVERAGE",
            )
        )
    return dict(
        first=trusted_first,
        later=trusted_later,
        answers=answers,
        scope="TECHNICAL_REVIEW_ONLY",
        training_cases=0,
        validation_cases=0,
        learning_export=False,
        authority="NONE",
        productive_apply=False,
    )


def main(argv=None):
    """Single-shot offline replay. Input and predecessor must be supplied, never discovered."""
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args(argv)
    check(args.input.resolve() == args.input and args.root.resolve() == args.root, "REDIRECT")
    control = read_v1(args.input)
    check(digest(control) == args.sha256 and set(control) == {"request", "previous"}, "INPUT_PIN")
    request = control["request"]
    pointer = advance(args.root, request, trusted=digest(request), previous=control["previous"])
    result = reopen(args.root, pointer)
    print(
        json.dumps(dict(pointer=pointer, questions=result["questions"], **LIMITS), sort_keys=True)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
