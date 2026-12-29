"""SL11. Paired research agendas only. No search, training, promotion or slot calls."""

from decimal import Decimal as D, localcontext
import re

from src.experiments import canonical_meta_learning_v1 as meta
from src.experiments.double_play_feedback_v1 import digest, sealed

RULE = "double_play_meta_questions.v1"
READERS = {"B": "OPT", "C": "LEARNING_RESEARCH"}


def require(ok, reason):
    if not ok:
        raise ValueError("SL11_" + reason)


def unpack(packet, trusted):
    require(digest(packet["body"]) == packet["sha256"] == trusted, "SEAL")
    return packet["body"]


def number(value):
    require(
        isinstance(value, str) and re.fullmatch(r"-?\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?", value),
        "NUMBER",
    )
    amount = D(value)
    require(amount.is_finite(), "NUMBER")
    return amount


def positive(t):
    return type(t) is int and t > 0


def pin(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def _rank(candidate, signals, seed):
    # All costs belong to the same frozen cohort, metric and currency.
    failures = sum(s["failed"] for s in signals)
    total = sum((number(s["cost"]) for s in signals), D(0))
    unknown = sum(s["uncertain"] for s in signals)
    return dict(
        failures=failures,
        cost=str(total),
        uncertain=unknown,
        tie=digest([seed, candidate]),
        signals=sorted(s["source"] for s in signals),
    )


def agenda(plan, history, *, trusted_plan, trusted_history):
    """One precommitted lane and comparable cohort, two arms, one common budget."""
    p = unpack(plan, trusted_plan)
    h = unpack(history, trusted_history)
    lane = p["lane"]
    require(
        lane in READERS
        and p["rule"] == RULE
        and type(p["seed"]) is int
        and type(p["budget"]) is int
        and p["budget"] >= 0,
        "PLAN",
    )
    require(
        h["role"] == "DEVELOPMENT"
        and h["lane"] == lane
        and h["plan"] == trusted_plan
        and pin(h["ack22"])
        and pin(h["feedback21"])
        and positive(p["frozen_ns"])
        and positive(h["cutoff_ns"])
        and p["frozen_ns"] < h["cutoff_ns"]
        and p["metric"]
        and p["unit"]
        and pin(p["cohort"]),
        "HISTORY",
    )
    candidates = {}
    for c in p["candidates"]:
        key = c["id"]
        require(
            pin(key)
            and key not in candidates
            and c["question"]
            and (
                (lane == "C" and isinstance(c["feature"], str) and c["feature"].strip())
                or (lane == "B" and c["feature"] is None)
            ),
            "CANDIDATE",
        )
        candidates[key] = c
    require(
        candidates and len({c["feature"] for c in candidates.values()}) == len(candidates)
        if lane == "C"
        else candidates,
        "EMPTY",
    )
    grouped = {k: [] for k in candidates}
    seen = set()
    for s in h["signals"]:
        source = s["source"]
        require(
            pin(source)
            and source not in seen
            and s["candidate"] in candidates
            and s["cohort"] == p["cohort"]
            and s["lane"] == lane
            and positive(s["known_ns"])
            and s["known_ns"] <= h["cutoff_ns"]
            and type(s["failed"]) is type(s["uncertain"]) is bool
            and number(s["cost"]) >= 0,
            "SIGNAL",
        )
        seen.add(source)
        grouped[s["candidate"]].append(s)
    gaps = h["gaps"]
    require(all(pin(g) for g in gaps) and len(gaps) == len(set(gaps)), "GAP")
    ranks = {k: _rank(k, grouped[k], p["seed"]) for k in candidates}

    def priority(k):
        r = ranks[k]
        return (-r["failures"], -D(r["cost"]), -r["uncertain"], r["tie"])

    take = 0 if gaps else p["budget"]
    base = sorted(candidates, key=lambda k: ranks[k]["tie"])[:take]
    chosen = sorted(candidates, key=priority)[:take]
    added = sorted(set(chosen) - set(base))
    removed = sorted(set(base) - set(chosen))
    status = (
        "CHECK_MEASUREMENT"
        if gaps
        else "WAIT_BUDGET"
        if not take
        else "NO_HINT"
        if not seen
        else "CHOICE_CHANGED"
        if added
        else "SAME_CHOICE"
    )
    decisions = []
    for k in sorted(candidates):
        reason = (
            "GAP"
            if gaps
            else "NO_BUDGET"
            if not take
            else "OUTSIDE_BUDGET"
            if k not in chosen
            else "ADDED"
            if k in added
            else "RETAINED"
        )
        decisions.append(
            dict(
                candidate=k,
                reason=reason,
                rank=ranks[k],
                selected=k in chosen,
                control=k in base,
                unused=ranks[k]["signals"] if k not in chosen else [],
            )
        )
    drafts = [
        sealed(
            dict(
                step=10,
                reader=READERS[lane],
                candidate=candidates[k],
                plan=trusted_plan,
                history=trusted_history,
                control=k in base,
                with_meta=k in chosen,
                rule=RULE,
                requires_separate_registration=True,
                authority="NONE",
            )
        )
        for k in sorted(set(base + chosen))
    ]
    return sealed(
        dict(
            rule=RULE,
            plan=trusted_plan,
            history=trusted_history,
            lane=lane,
            seed=p["seed"],
            budget=p["budget"],
            cutoff_ns=h["cutoff_ns"],
            metric=p["metric"],
            unit=p["unit"],
            cohort=p["cohort"],
            status=status,
            gaps=gaps,
            added=added,
            removed=removed,
            decisions=decisions,
            drafts=drafts,
            additional_benefit=None,
            authority="NONE",
            training_allowed=False,
            productive_apply_authorized=False,
        )
    )


def settle(agenda_packet, receipt, *, trusted_agenda, trusted_receipt):
    """Paired later loss on identical observations. No inferred zero for an absent measurement."""
    a = unpack(agenda_packet, trusted_agenda)
    r = unpack(receipt, trusted_receipt)
    require(
        a["rule"] == RULE
        and a["status"] == "CHOICE_CHANGED"
        and a["authority"] == "NONE"
        and r["agenda"] == trusted_agenda
        and len(a["added"]) == len(a["removed"])
        and r["role"] == "DEVELOPMENT"
        and all(r[k] == a[k] for k in ("lane", "cohort", "metric", "unit"))
        and all(positive(r[k]) for k in ("registered_ns", "observed_ns", "known_ns"))
        and a["cutoff_ns"] < r["registered_ns"] < r["observed_ns"] <= r["known_ns"]
        and pin(r["observations"]),
        "FOLLOW_UP",
    )
    drafts = {d["sha256"]: unpack(d, d["sha256"]) for d in a["drafts"]}
    measured = {}
    for row in r["results"]:
        key = row["draft"]
        require(
            key in drafts
            and key not in measured
            and pin(row["registration"])
            and pin(row["artifact"])
            and row["observations"] == r["observations"],
            "RESULT",
        )
        require(
            number(row["loss"]) >= 0 and (a["metric"] != "BRIER" or number(row["loss"]) <= 1),
            "LOSS",
        )
        measured[key] = row
    require(
        all(
            len({v[k] for v in measured.values()}) == len(measured)
            for k in ("registration", "artifact")
        ),
        "DUPLICATE",
    )
    require(measured.keys() == drafts.keys(), "MISSING")
    with localcontext() as ctx:
        ctx.prec = max(ctx.prec, sum(len(v["loss"]) for v in measured.values()))

        def loss(arm):
            return sum(number(measured[k]["loss"]) for k, d in drafts.items() if d[arm])

        reduction = loss("control") - loss("with_meta")
    return sealed(
        dict(
            agenda=trusted_agenda,
            receipt=trusted_receipt,
            results=measured,
            status="LOWER_LOSS"
            if reduction > 0
            else "HIGHER_LOSS"
            if reduction < 0
            else "NO_ADDED_BENEFIT",
            total_loss_reduction=str(reduction),
            authority="NONE",
            independent_improvement=None,
        )
    )


def questions(record):
    meta.validate_canonical_meta_learning_v1(record)
    require(
        record["meta_learning_authority"] == "RESEARCH_ONLY"
        and record["promotion_authority"] == "NONE"
        and not record["meta_learning_has_runtime_authority"],
        "AUTHORITY",
    )
    return dict(
        created_at=record["created_at"],
        lineage=record["input_lineage"],
        identity=record["meta_learning_identity"],
        policy=record["evaluation_policy"],
        questions=record["questions"],
        proposals=record["research_proposals"],
    )


def feature(pair, decision, prior):
    request = unpack(pair["request"], pair["request"]["sha256"])
    require(request["decision"] == decision, "DECISION")
    old = request["read"]
    if old:
        require(
            old in prior
            and prior[old]["known"] < request["at"]
            and prior[old]["scope"] == request["scope"]
            and prior[old]["plan"] == request["previous_plan"]
            and prior[old]["brier_reduction"] == request["prior_error_reduction"],
            "PRIOR",
        )
    else:
        require(request["previous_plan"] is request["prior_error_reduction"] is None, "NO_PRIOR")
    result = dict(
        request=pair["request"]["sha256"],
        scope=request["scope"],
        read=old,
        choice_effect=None,
        meta_benefit=None,
        feature_effect=None,
        status="WAIT_FOR_PAIR",
    )
    if pair["finding"]:
        key = pair["finding"]["sha256"]
        f = unpack(pair["finding"], key)
        require(
            key not in prior
            and f["request"] == result["request"]
            and f["decision"] == decision
            and f["scope"] == request["scope"]
            and f["known"] > request["at"],
            "PAIR",
        )
        base, variant = f["base"], f["variant"]
        require(
            all(
                0 <= number(v["brier"]) <= 1 and number(v["absolute_error"]) >= 0
                for v in (base, variant)
            ),
            "RANGE",
        )
        delta = number(base["brier"]) - number(variant["brier"])
        require(
            delta == number(f["brier_reduction"])
            and number(base["absolute_error"]) - number(variant["absolute_error"])
            == number(f["absolute_error_reduction"])
            and number(variant["chosen_net"]) - number(base["chosen_net"])
            == number(f["isolated_net_effect"]),
            "SCORE",
        )
        result.update(
            status="READ_WITH_PAIR" if old else "PAIR_WITHOUT_HINT",
            finding=key,
            plan=f["plan"],
            feature_effect="BETTER" if delta > 0 else "WORSE" if delta < 0 else "TIE",
            brier_reduction=str(delta),
            absolute_error_reduction=f["absolute_error_reduction"],
            isolated_net_effect=f["isolated_net_effect"],
        )
        prior[key] = f
    return result


def optimization(
    view, inputs, request, *, trusted_view, created_at, policy, archived, plan, trusted_plan
):
    """Use only the SL10 records visible in the independently pinned later-session view."""
    from src.experiments.canonical_advanced_search_v1 import build_canonical_advanced_search_v1
    from src.experiments.canonical_research_result_to_meta_input_v1 import (
        run_research_result_meta_search_feedback_v1,
    )
    from src.experiments.double_play_offline_cycle_v1 import plain
    from src.experiments.scheduled_learning_feedback_v1 import research_choice
    from src.experiments.scheduled_core_learning_v1 import _utc

    require(
        digest(view) == trusted_view
        and view["authority"] == "NONE"
        and view["training_allowed"] is False
        and pin(view["ack"])
        and type(request.budget) is int
        and request.budget >= 0,
        "VIEW",
    )
    p = unpack(plan, trusted_plan)
    require(
        type(p["budget"]) is type(p["seed"]) is int
        and p["rule"] == RULE
        and p["lane"] == "B"
        and p["seed"] == request.seed
        and p["budget"] == request.budget
        and p["metric"]
        and p["unit"]
        and pin(p["cohort"])
        and p["policy"] == digest(plain(policy))
        and p["search"] == digest(plain(request))
        and pin(p["feedback21"])
        and p["archived"] == digest(archived)
        and p["view"] == trusted_view
        and positive(p["frozen_ns"])
        and p["frozen_ns"] < _utc(created_at).value,
        "SEARCH_PLAN",
    )
    if p["gaps"]:
        return sealed(dict(status="CHECK_MEASUREMENT", authority="NONE", gaps=p["gaps"], drafts=[]))
    if not request.budget:
        return sealed(dict(status="WAIT_BUDGET", authority="NONE", drafts=[]))
    known = {digest(entry["loop"]): entry["published_ns"] for entry in view["development"]}
    require(
        all(positive(t) for t in known.values())
        and inputs
        and len({digest(plain(i.research_loop_record)) for i in inputs}) == len(inputs)
        and all(
            digest(plain(i.research_loop_record)) in known
            and known[digest(plain(i.research_loop_record))] < _utc(created_at).value
            and not i.late_gaps
            and not i.late_failures
            for i in inputs
        ),
        "VISIBILITY",
    )
    control = build_canonical_advanced_search_v1(request, archived_experiment_artifacts=archived)
    intervention = run_research_result_meta_search_feedback_v1(
        inputs,
        created_at=created_at,
        policy=policy,
        next_search_request=request,
        archived_experiment_artifacts=archived,
    )
    binding = intervention["meta_input_binding"]
    route = research_choice(binding, request)
    actual = intervention["next_search_record"]
    analysis = questions(binding["meta_learning_record"])

    def selected(search):
        return {
            row["experiment_id"]: row for row in search["candidates"] if row["status"] == "PROPOSED"
        }

    old, new = selected(control), selected(actual)
    require(
        control["budget"] == actual["budget"] == request.budget
        and control["seed"] == actual["seed"] == request.seed
        and not intervention["experiment_execution_performed"]
        and not intervention["productive_apply_authorized"],
        "PAIR",
    )
    matched = {
        pid for row in actual["candidates"] for pid in row["matched_meta_learning_proposal_ids"]
    }
    status = (
        "NO_HINT"
        if not analysis["proposals"]
        else "SAME_CHOICE"
        if new.keys() == old.keys()
        else "CHOICE_CHANGED"
    )
    drafts = [
        sealed(
            dict(
                step=10,
                reader="OPT",
                experiment=k,
                region=plain((new.get(k) or old[k])["parameter_region"]),
                history=trusted_view,
                plan=trusted_plan,
                control=k in old,
                with_meta=k in new,
                meta=analysis["identity"],
                requires_separate_registration=True,
                authority="NONE",
            )
        )
        for k in sorted(old.keys() | new.keys())
    ]
    return sealed(
        dict(
            history=trusted_view,
            ack22=view["ack"],
            analysis=analysis,
            rule=RULE,
            plan=trusted_plan,
            lane="B",
            metric=p["metric"],
            unit=p["unit"],
            cohort=p["cohort"],
            cutoff_ns=_utc(request.created_at).value,
            status=status,
            seed=request.seed,
            budget=request.budget,
            route=route["proposal_ids"],
            unused=sorted(set(route["proposal_ids"]) - matched),
            added=sorted(new.keys() - old.keys()),
            removed=sorted(old.keys() - new.keys()),
            drafts=drafts,
            additional_benefit=None,
            control=digest(plain(control)),
            actual=digest(plain(actual)),
            authority="NONE",
        )
    )


def representation(plan, evidence, *, trusted_plan, trusted_evidence):
    history = _representation_history(
        plan, evidence, trusted_plan=trusted_plan, trusted_evidence=trusted_evidence
    )
    return agenda(plan, history, trusted_plan=trusted_plan, trusted_history=history["sha256"])


def _representation_history(plan, evidence, *, trusted_plan, trusted_evidence):
    """Derive separate C questions from time-eligible paired feature findings."""
    p = unpack(plan, trusted_plan)
    h = unpack(evidence, trusted_evidence)
    require(
        p["lane"] == "C"
        and h["role"] == "DEVELOPMENT"
        and h["plan"] == trusted_plan
        and p["metric"] == "BRIER"
        and p["unit"] == "1",
        "REPRESENTATION",
    )
    features = {c["feature"]: c["id"] for c in p["candidates"]}
    require(len(features) == len(p["candidates"]), "FEATURE")
    gaps = list(h["gaps"])
    signals = []
    seen = set()
    prior = {}
    for pair in h["pairs"]:
        request = unpack(pair["request"], pair["request"]["sha256"])
        scope = dict(request["scope"])
        field = scope.pop("feature")
        key = (field, request["decision"])
        require(
            key not in seen
            and field in features
            and digest(scope) == p["cohort"]
            and 0 < D(str(request["at"])) * 10**9 <= h["cutoff_ns"],
            "FEATURE",
        )
        seen.add(key)
        row = feature(pair, request["decision"], prior)
        if not pair["finding"]:
            gaps.append(row["request"])
            continue
        known = D(str(pair["finding"]["body"]["known"])) * 10**9
        require(known == int(known), "TIME")
        loss = -number(row["brier_reduction"])
        signals.append(
            dict(
                source=row["finding"],
                candidate=features[field],
                lane="C",
                cohort=p["cohort"],
                known_ns=int(known),
                failed=loss > 0,
                cost=str(max(D(0), loss)),
                uncertain=loss == 0,
            )
        )
    require(seen or gaps, "NO_INPUT")
    for field in sorted(features):
        if not any(k == field for k, _ in seen):
            gaps.append(digest([trusted_plan, field, "MISSING_FEATURE"]))
    return sealed(
        dict(
            role="DEVELOPMENT",
            lane="C",
            plan=trusted_plan,
            ack22=h["ack22"],
            feedback21=h["feedback21"],
            evidence=trusted_evidence,
            cutoff_ns=h["cutoff_ns"],
            signals=signals,
            gaps=gaps,
        )
    )
