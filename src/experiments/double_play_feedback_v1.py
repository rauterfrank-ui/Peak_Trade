"""Step 21. Read-only evidence returns. No promotion, search launch or training store."""

from collections import Counter
from decimal import Decimal as D

from src.experiments import double_play_forecast_v1 as model
from src.experiments import scheduled_learning_feedback_v1 as routes
from src.experiments.double_play_regime_v1 import digest, sealed


def require(ok, reason):
    if not ok:
        raise ValueError("FEEDBACK_" + reason)


def receive(index, event, *, trusted, binding, cutoff):
    """Deduplicate by source and purpose, never by transport, retry or acknowledgement."""
    require(digest(event) == trusted and digest(event["binding"]) == digest(binding), "BINDING")
    require(
        binding["role"] == "ARCHIVE_DIAGNOSTIC"
        and binding["purpose"] in OWNERS
        and binding["recipient"] == OWNERS[binding["purpose"]]
        and event["authority"] == "NONE"
        and event["trainable"] is False,
        "RIGHTS",
    )
    require(
        type(event["known"]) in (int, float)
        and 0 < event["known"] <= cutoff
        and event["reason"]
        and binding["source"]
        and binding["context"],
        "TIME",
    )
    key = digest([binding["source"], binding["purpose"]])
    if key in index:
        require(index[key]["digest"] == trusted, "CONFLICT")
        return index[key], False
    receipt = dict(key=key, digest=trusted, recipient=binding["recipient"], status="READ_OFFLINE")
    index[key] = receipt
    return receipt, True


def state(samples):
    values = [s["net_fraction"] for s in samples]
    return dict(
        n=len(values),
        mean_fraction=str(sum(values) / len(values)) if values else None,
        range_fraction=[str(min(values)), str(max(values))] if values else None,
        parents=[s["decision"] for s in samples],
    )


def read_choice(case, frozen, name):
    choice = model.consume(case, frozen)[name]
    fit = frozen["body"]["models"][name]["fit"]
    return dict(
        freeze=frozen["sha256"],
        n=fit["n"],
        estimate=choice["read_net_quote"],
        action=choice["candidate"],
        sensitivity=fit.get("leave_one_out_quote"),
        status=fit["status"],
    )


def compare(old, new, net):
    paired = old["estimate"] is not None and new["estimate"] is not None
    result = dict(
        paired=paired,
        estimate_changed=D(old["estimate"]) != D(new["estimate"]) if paired else None,
        choice_changed=old["action"] != new["action"] if paired else None,
        error_reduction=None,
        net_effect=None,
    )
    if paired and net is not None:
        result.update(
            error_reduction=str(abs(D(old["estimate"]) - net) - abs(D(new["estimate"]) - net)),
            net_effect=str(net * (int(new["action"] == "TURN") - int(old["action"] == "TURN"))),
        )
    return result


def feature_return(candidate, entry, feature, arm, frozen, scored, prior):
    """Replay a single named feature. The previous finding schedules a read, not a refit."""
    require(model.signal.ARMS[arm] == (feature,) and model.signal.ARMS["base"] == (), "FEATURE")
    scope = dict(
        candidate=candidate,
        feature=feature,
        side=entry["side"],
        session=entry["session"],
        currency=entry["currency"],
        instrument=entry["instrument"],
        seconds=frozen["body"]["horizon_seconds"],
    )
    if prior:
        require(
            prior["sha256"] == digest(prior["body"])
            and prior["body"]["scope"] == scope
            and prior["body"]["decision"] != entry["decision"]
            and prior["body"]["known"] < entry["observed"]
            and prior["body"]["next"] == "RECHECK_SAME_FEATURE",
            "PREDECESSOR",
        )
    request = sealed(
        dict(
            previous_plan=prior["body"]["plan"] if prior else None,
            prior_error_reduction=prior["body"]["brier_reduction"] if prior else None,
            scope=scope,
            read=prior["sha256"] if prior else None,
            decision=entry["decision"],
            at=entry["observed"],
            freeze=frozen["sha256"],
        )
    )
    scores = scored["scores"]
    if arm not in scores or "base" not in scores:
        return dict(request=request, finding=None, status="WAIT_FOR_PAIRED_MEASUREMENT")
    require(
        scored["target"]["decision"] == entry["decision"]
        and entry["observed"] < scored["target"]["known_at"]
        and frozen["sha256"] == digest(frozen["body"])
        and frozen["body"]["entry"] == entry,
        "MEASUREMENT",
    )
    old, new = scores["base"], scores[arm]
    difference = D(new["chosen_net"]) - D(old["chosen_net"])
    route = routes.representation(
        dict(scope=scope, context={feature: entry["features"][feature]}, experiment=candidate),
        dict(
            source=request["sha256"],
            previous_plan=request["body"]["previous_plan"],
            base=old,
            variant=new,
            baseline_brier=float(old["brier"]),
            stage_scores={feature: dict(brier=float(new["brier"]))},
        ),
        [],
        question="DOUBLE_PLAY_SINGLE_FEATURE_" + arm.upper(),
        pattern="DOUBLE_PLAY_PAIRED_BRIER",
        schema="double_play_feature_replay.v1",
    )
    plan = route["plan"]
    require(
        plan
        and not plan["productive_apply_authorized"]
        and not plan["learning_state_mutation_authorized"]
        and not route["cycle"]["routing_result"]["optimization_consumer_invoked"],
        "ROUTE",
    )
    result = sealed(
        dict(
            scope=scope,
            request=request["sha256"],
            known=scored["target"]["known_at"],
            decision=entry["decision"],
            base=old,
            variant=new,
            brier_reduction=str(D(old["brier"]) - D(new["brier"])),
            absolute_error_reduction=str(D(old["absolute_error"]) - D(new["absolute_error"])),
            isolated_net_effect=str(difference),
            plan=plan["plan_identity"],
            consumer=plan["adaptation_input_result_digest"],
            next="RECHECK_SAME_FEATURE",
            independent_improvement=None,
        )
    )
    return dict(request=request, finding=result, status="PAIRED_ARCHIVE_ONLY")


def replay(prediction, measure, gaps):
    h = gaps["timing"]["primary_seconds"]
    candidate = gaps["claim"]["candidate"]
    history = []
    pending = {}
    outputs = {}
    sources = [r for r in measure["rows"] if r["cohort"] == "COMMON_EXIT"]
    for row, packet, source in zip(
        prediction["horizons"][str(h)]["rows"], prediction["packets"], sources, strict=True
    ):
        entry = model.inputs(packet)
        key = entry["decision"]
        side = entry["side"]
        require(key == source["decision"] and key not in outputs, "KEY")
        training = [x for x in history if x["side"] == side and x["known"] < entry["observed"]]
        frozen = model.freeze(entry, h, training)
        case = dict(status="COMMON_EXIT", divergence=None, packet=packet, fill_cutoff=row["fill"])
        choices = model.consume(case, frozen)
        require(frozen == row["frozen"] and choices == row["choices"], "FORECAST")
        read = read_choice(case, frozen, "base")
        old = read_choice(case, model.freeze(entry, h, training[:-1]), "base") if training else None
        check = dict(frozen=frozen, choices=choices, fill=row["fill"])
        sample = model.settle(check, row["target"], source)
        require(digest(check) == digest(row), "SETTLEMENT")
        net = D(row["target"]["turn_minus_exit"]) if sample else None
        a = dict(
            before=state(training),
            observed=entry["observed"],
            side=side,
            nominal=entry["nominal"],
            measured_net=str(net) if net is not None else None,
            read=read,
            score=check["scores"].get("base"),
            after=None,
            previous=None,
            known=sample["known"] if sample else None,
        )
        if training:
            parent = training[-1]["decision"]
            require(outputs[parent]["A"]["after"] == a["before"], "UPDATE")
            a["previous"] = dict(parent=parent, without_last=old, **compare(old, read, net))
        features = {}
        for arm, feature in (("scope", "cm_over_d"), ("spread", "spread_bps")):
            prior = next(
                (
                    x
                    for x in reversed(pending.get((side, arm), []))
                    if x["body"]["known"] < entry["observed"]
                ),
                None,
            )
            item = feature_return(candidate, entry, feature, arm, frozen, check, prior)
            features[arm] = item
            if item["finding"]:
                pending.setdefault((side, arm), []).append(item["finding"])
        if sample:
            require(
                all(x["known"] < sample["known"] for x in history if x["side"] == side), "ORDER"
            )
            a["at_settlement"] = state([x for x in history if x["side"] == side])
            history.append(sample)
            a["after"] = state([x for x in history if x["side"] == side])
        outputs[key] = dict(A=a, C=features)
    return outputs


def search_return(chain, search, quote, forward):
    """Use the verified native paired searches. Isolate the refusal from the quote."""
    chosen = quote["experiment"]
    trial = chosen["experiment_id"]
    (candidate,) = [v for v in search["candidates"] if v["experiment_id"] == trial]
    first, second, third = chain["measurements"]
    require(
        second == chosen
        and first["experiment_id"] != trial
        and candidate["status"] == quote["decision"]
        and search["input_lineage"]["archived_experiment_artifacts"]
        == {v["experiment_id"]: v["artifact_id"] for v in (first, second)}
        and search["created_at"] == quote["source"]["times"]["search"]
        and search["budget"] == 1
        and search["input_lineage"]["failure_record_ids"] == quote["source"]["failure_ids"],
        "SEARCH",
    )
    rejected = candidate["status"] == "REJECTED_DUPLICATE_WITHOUT_RETEST"
    require(
        candidate["status"] in ("REJECTED_DUPLICATE_WITHOUT_RETEST", "ALREADY_MEASURED")
        and bool(quote["source"]["failure_ids"]) == rejected,
        "FAILURE",
    )
    review = chain.get("optimization_review")
    searches = []
    if review:
        require(
            forward
            and digest(forward) == digest(chain["forward_test"])
            and review["authority"] == "NONE",
            "NATIVE",
        )
        for stage, measurement in zip(review["searches"], chain["measurements"], strict=True):
            require(
                stage["actual"]["experiment_id"] == measurement["experiment_id"]
                and stage["measured_artifact"] == measurement["artifact_id"],
                "ARTIFACT",
            )
            searches.append(stage)
    else:
        require(forward is None, "LEGACY")
    # With the duplicate warning withheld, exact archival membership still excludes a retest.
    remaining = [
        c["experiment_id"]
        for c in search["candidates"]
        if c["experiment_id"] not in search["input_lineage"]["archived_experiment_artifacts"]
    ]
    require(
        remaining == [third["experiment_id"]]
        and any(
            c["experiment_id"] == remaining[0] and c["status"] == "PROPOSED"
            for c in search["candidates"]
        ),
        "ALTERNATIVE",
    )
    question = sealed(
        dict(
            owner="SELF_LEARNING_META",
            hypothesis=candidate["hypothesis_fingerprint"],
            previous=chosen,
            failures=quote["source"]["failure_ids"],
            reason=candidate["reason"],
            at=search["created_at"],
            rule=search["schema_version"],
            search=digest(search),
            status=candidate["status"],
        )
    )
    return dict(
        event=question,
        assessment=assess_refusal(question, question["sha256"], quote, third),
        quote=quote["source"]["gap_id"],
        new_market_samples=0,
        prevented_trial_net=None,
        method=search["search_method"],
        budget=search["budget"],
        seed=search["seed"],
        searches=searches,
        measurement_time=quote["source"]["times"]["measurement"],
        native="REPLAYED" if review else "NO_NATIVE_ROUTE",
        forward=forward
        and dict(
            digest=forward["digest"],
            paired=forward["paired_scores"],
            plan=forward["representation"]["plan"],
        ),
        next_trial=third,
        without_duplicate_notice="ALREADY_MEASURED",
        notice_changes_selection=False,
        reopen="NEW_INDEPENDENT_PERIOD_OR_VERIFIED_MEASUREMENT_ERROR",
        opportunity_effect=None,
        next="WAIT_FOR_NEW_EVIDENCE",
        authority="NONE",
    )


OWNERS = {
    "ORIGINAL": "SELF_LEARNING",
    "SEARCH_DECISION": "SELF_LEARNING_META",
    "FEATURE": "LEARNING_RESEARCH",
    "QUOTE": "COST_RESEARCH",
    "RISK": "PROTECTION_REVIEW",
    "PORTFOLIO": "PORTFOLIO_RESEARCH",
    "MISSING": "DATA_REVIEW",
}


def intake(index, source, purpose, context, known, cutoff, reason, action):
    binding = dict(
        source=source,
        purpose=purpose,
        recipient=OWNERS[purpose],
        context=context,
        role="ARCHIVE_DIAGNOSTIC",
    )
    event = dict(binding=binding, authority="NONE", trainable=False, known=known, reason=reason)
    receipt, fresh = receive(index, event, trusted=digest(event), binding=binding, cutoff=cutoff)
    require(fresh, "REPEAT")
    return dict(event=event, receipt=receipt, action=action)


def assess_refusal(record, expected, quote, measured):
    """The search decision is a process observation, never another price or return."""
    body = record["body"]
    require(
        record["sha256"] == expected == digest(body)
        and body["previous"] == quote["experiment"]
        and body["failures"] == quote["source"]["failure_ids"]
        and body["status"] == quote["decision"]
        and body["at"] == quote["source"]["times"]["search"]
        and body["reason"]
        and measured["experiment_id"] != body["previous"]["experiment_id"],
        "META_INPUT",
    )
    rejected = body["status"] == "REJECTED_DUPLICATE_WITHOUT_RETEST"
    return sealed(
        dict(
            parent=expected,
            owner=body["owner"],
            scope="SEARCH_PROCESS_ONLY",
            status="RETEST_CLOSED" if rejected else "ARCHIVED_MEASUREMENT_RETAINED",
            rejection_count=int(rejected),
            retained_artifact=body["previous"]["artifact_id"],
            alternative=measured["artifact_id"],
            market_count_change=0,
            forecast_update=None,
            next_check="NEW_INDEPENDENT_PERIOD_OR_VERIFIED_MEASUREMENT_ERROR",
            automatic_retest=False,
        )
    )


def coverage(regime, account, cutoff):
    """Every risk and capital observation has a restricted local audit reader."""
    index = {}
    rows = []
    for packed, sample in zip(regime["rows"], account["samples"], strict=True):
        row = packed["body"]
        source = packed["sha256"]
        require(
            digest(row) == source == sample["source"]
            and row["context"]["decision"] == sample["decision"]
            and row["sampled_drawdown"]["equity"] == sample["equity"],
            "CONTEXT",
        )
        booking = account["bookings"][sample["booking"]]
        require(
            digest(booking["body"]) == booking["sha256"]
            and booking["body"]["event"]["after"] == sample["held"],
            "CAPITAL",
        )
        risk = row["kill_switch"]
        risk_read = intake(
            index,
            source,
            "RISK",
            row["key"],
            sample["known"],
            cutoff,
            risk["quality"],
            "WAIT_FOR_INDEPENDENT_REFERENCE",
        )
        portfolio_read = intake(
            index,
            digest(sample),
            "PORTFOLIO",
            booking["sha256"],
            sample["known"],
            cutoff,
            "SEPARATE_ACCOUNT",
            "WAIT_FOR_SHARED_LEDGER",
        )
        rows.append(dict(decision=sample["decision"], risk=risk_read, portfolio=portfolio_read))
    require(
        len(index) == 2 * len(rows)
        and len({v["portfolio"]["event"]["binding"]["context"] for v in rows})
        == len(account["bookings"]),
        "COVERAGE",
    )
    return rows


def summary(cases):
    counts = Counter()
    for packed in cases:
        row = packed["body"]
        counts["cases"] += 1
        counts[row["B"]["native"]] += 1
        counts[row["B"]["assessment"]["body"]["status"]] += 1
        for stage in row["B"]["searches"]:
            counts["B_" + str(stage["selection_changed_by_meta"])] += 1
        a = row["A"]
        if a is None:
            counts["veto"] += 1
            continue
        counts["measured" if a["after"] else "missing"] += 1
        if a["previous"] and a["previous"]["paired"]:
            for name in ("estimate_changed", "choice_changed"):
                counts[name] += int(a["previous"][name])
            counts["paired"] += 1
            counts["scored_pairs"] += int(a["previous"]["error_reduction"] is not None)
        for label, control in row["C"].items():
            counts[label + "_read"] += int(control["request"]["body"]["read"] is not None)
            counts[label + "_pairs"] += int(control["finding"] is not None)
    return dict(counts)


def independent_return(plan, receipt, *, trusted_plan, trusted_receipt):
    """Only a role-bound verdict may return. Never forward holdout labels or raw outcomes."""
    require(
        digest(plan) == trusted_plan
        and plan["role"] == "INDEPENDENT_VALIDATION"
        and type(plan["issued"]) is int
        and type(plan["start"]) is int
        and 0 < plan["issued"] < plan["start"]
        and plan["parent"]
        and plan["version"]
        and plan["session"] != plan["development_session"]
        and plan["authority"] == "NONE"
        and plan["loop"] in ("A", "B", "C"),
        "PLAN",
    )
    if receipt is None:
        return dict(status="WAITING_FOR_INDEPENDENT_MEASUREMENT", parent=plan["parent"])
    require(
        digest(receipt) == trusted_receipt
        and receipt["plan"] == trusted_plan
        and digest(receipt["loaded"]) == digest(plan)
        and receipt["training_used"] is False
        and all(type(receipt[k]) is int for k in ("frozen", "observed", "known"))
        and receipt["measurement"]
        and receipt["gvef"]
        and receipt["uncertainty"]
        and plan["start"] <= receipt["frozen"] < receipt["observed"] <= receipt["known"]
        and receipt["status"] in ("CONFIRMED", "REFUTED", "INCONCLUSIVE"),
        "VALIDATION",
    )
    return sealed(
        dict(
            parent=plan["parent"],
            plan=trusted_plan,
            receipt=trusted_receipt,
            version=plan["version"],
            status=receipt["status"],
            reader="VALIDATION_REVIEW_ONLY",
            training_allowed=False,
            automatic_follow_up=False,
            authority="NONE",
        )
    )


def reconcile(sessions, history):
    """Count each quote event once, not once per originating research chain."""
    seen = set()
    actions = Counter()
    ticks = {}
    decisions = set()
    for session in sessions:
        for record in session["context"]:
            for kind in ("risk", "portfolio"):
                actions[record[kind]["action"]] += 1
                seen.add(record[kind]["receipt"]["key"])
        for packed in session["cases"]:
            item = packed["body"]
            for row in item["receipts"]:
                seen.add(row["receipt"]["key"])
                actions[row["action"]] += 1
            q = item["quote"]
            tick = (q["source"]["contract"]["native"], q["event_ms"], q["bid"], q["ask"])
            require(
                ticks.setdefault(tick, q["dimension"]["observed"]) == q["dimension"]["observed"],
                "QUOTE",
            )
            decisions.add(item["original"])
    require(len(seen) == sum(actions.values()) and decisions == set(history["cases"]), "RECONCILE")
    return dict(
        unique_inputs=len(seen),
        actions=dict(actions),
        distinct_ticks=len(ticks),
        open_owner="OFFLINE_RESEARCH_REVIEW",
        historical_delivery_proven=False,
        next="REQUIRE_SEPARATE_PREREGISTRATION",
        automatic_dispatch=False,
    )
