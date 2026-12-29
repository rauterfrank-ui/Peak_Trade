"""I11. Paired research choices and chronological one-factor diagnostics. No dispatch."""

from collections import Counter
from dataclasses import replace
from decimal import Decimal as D
from math import isfinite

from src.experiments import double_play_market_flow_v1 as flow
from src.experiments import double_play_meta_questions_v1 as study
from src.experiments import double_play_pattern_evidence_v1 as patterns
from src.experiments import offline_ddo_research_cycle_v1 as cycle
from src.experiments.canonical_advanced_search_v1 import (
    canonical_record_payload_v1,
    derive_search_identity_v1,
)
from src.experiments.canonical_research_prepared_execution_v1 import (
    decode_request_value_v1,
    read_v1,
)
from src.experiments.double_play_feedback_v1 import digest, sealed
from src.experiments.scheduled_core_learning_v1 import _utc
from src.experiments.scheduled_learning_feedback_v1 import research_choice
from src.learning.deterministic_decision_outcome_v0.learning_evidence_record_v1 import (
    validate_learning_evidence_record_v1,
)
from src.meta.learning_loop.contract_safety_v1 import compute_content_sha256


def archived_search_view_v1(result, original):
    """Project a fresh replay for equality checks against the pre-I28 archive only."""
    payload = canonical_record_payload_v1(result)
    if "search_inputs" not in original:
        payload.pop("search_inputs")
        payload["input_lineage"].pop("search_inputs_digest")
        payload.pop("integrity")
        payload["search_identity"] = derive_search_identity_v1(payload)
        payload["integrity"] = {"content_sha256": compute_content_sha256(payload)}
    return payload


def require(ok, reason):
    if not ok:
        raise ValueError("I11_" + reason)


def controls(path, case, result, steps):
    return _controls_with_requests(path, case, result, steps)[0]


def _controls_with_requests(path, case, result, steps):
    """Retain the exact pre-hint inputs for isolated counterfactual searches."""
    requests = []
    bound = read_v1(path / "request.json")
    require(
        digest(bound) == case["request"] == result["request_digest"]
        and bound["authority"] == "NONE"
        and digest(result) == case["result"],
        "REQUEST",
    )
    request = cycle.OfflineDdoResearchRequestV1.model_validate(bound["request"])
    identity = decode_request_value_v1(bound["identity"], ())
    # Recheck the historical handoff, including old archives without a route
    # receipt. This is not a request for a new admission.
    evidence = validate_learning_evidence_record_v1(bound["learning_evidence"])
    admission = bound["optimization_admission"]
    require(
        path.name
        == evidence["content_hash"]
        == request.learning_evidence_digest
        == admission["learning_evidence_digest"]
        == result["learning_evidence_digest"]
        and evidence["decision_event_ref"] == case["entry"]
        and identity.parent_lineage_ref == "ddo-learning-evidence:sha256:" + path.name
        and identity.dataset_digest == request.dataset_sha256
        and admission["status"] == "ACCEPTED_OFFLINE_RESEARCH_INPUT"
        and admission["result_digest"]
        == result["optimization_admission_digest"]
        == compute_content_sha256({k: v for k, v in admission.items() if k != "result_digest"})
        and all(
            admission[k] == evidence[k]
            for k in ("source_learning_state_record_ref", "state_scope_id", "state_version")
        )
        and admission["optimization_productive_authority"]
        == admission["promotion_authority"]
        == admission["runtime_authority_impact"]
        == "NONE"
        and admission["external_effect_authorized"]
        is admission["optimizable_envelope_defined"]
        is False,
        "OPT_PARENT",
    )
    _, first, later = cycle._searches(
        request, identity, cycle.canonical_robustness_policy_v1(), identity.strategy_params
    )
    follow = result["follow_up"]
    failures = cycle.CanonicalFailureMemoryStoreV1(path / "failures")
    gaps = cycle.CanonicalRealityGapStoreV1(path / "gaps")
    used = {}
    pairs = []
    for template, search, feedback, row, stage, measured, artifact in zip(
        [first, later, replace(later, created_at=follow["spread_return"]["times"]["search"])],
        [result["first_search"], result["next_search"], follow["search"]],
        [result.get("campaign_meta_feedback"), result["meta_feedback"], follow["meta_feedback"]],
        steps,
        ("FIRST", "NEXT", "FOLLOW_UP"),
        case["measurements"],
        (result["first_artifact_id"], result["next_artifact_id"], follow["artifact_id"]),
        strict=True,
    ):
        lineage = search["input_lineage"]
        require(
            digest(search) == row["search"]
            and lineage.get("archived_experiment_artifacts", {}) == used,
            "ARCHIVE",
        )
        base = replace(
            template,
            failure_records=tuple(failures.get(k) for k in lineage["failure_record_ids"]),
            reality_gap_records=tuple(gaps.get(k) for k in lineage["reality_gap_record_ids"]),
        )

        def run(spec):
            return archived_search_view_v1(
                cycle.build_canonical_advanced_search_v1(
                    spec, archived_experiment_artifacts=used or None
                ),
                search,
            )

        control = run(base)
        meta = row["meta"]
        if feedback:
            binding = feedback["meta_input_binding"]
            route = research_choice(binding, base)
            require(
                study.questions(binding["meta_learning_record"]) == meta
                and route["proposal_ids"] == [p["proposal_id"] for p in meta["proposals"]],
                "META",
            )
        else:
            require(meta is None and not pairs, "FIRST")
        actual = run(
            replace(
                base,
                meta_learning_signals=tuple(meta["proposals"]),
                meta_learning_identity=meta["identity"],
            )
            if meta and meta["proposals"]
            else base
        )
        require(
            actual == search
            and actual["budget"] == control["budget"] == row["budget"]
            and actual["seed"] == control["seed"] == row["seed"],
            "SEARCH",
        )

        def selected(arm):
            (choice,) = [c["experiment_id"] for c in arm["candidates"] if c["status"] == "PROPOSED"]
            return choice

        old, new = selected(control), selected(actual)
        require(
            row["stage"] == stage
            and row["measurement"] == measured
            and measured["artifact_id"] == artifact
            and artifact not in used.values(),
            "MEASUREMENT_PARENT",
        )
        require(
            (meta or old == new)
            and new == measured["experiment_id"]
            and new not in used
            and row["control"] in (None, old),
            "CHOICE",
        )
        requests.append(base)
        used[new] = measured["artifact_id"]
        pairs.append(
            dict(
                stage=row["stage"],
                seed=row["seed"],
                budget=row["budget"],
                method=row["method"],
                search=row["search"],
                archive=lineage.get("archived_experiment_artifacts", {}),
                meta=meta and meta["identity"],
                proposals=route["proposal_ids"] if feedback else [],
                control=old if meta else None,
                control_digest=digest(control) if meta else None,
                actual=new,
                measurement=measured,
                source="FIRST" if not meta else "NATIVE" if row["control"] else "RECONSTRUCTED",
                status=row["hint"],
                added=new if old != new else None,
                removed=old if old != new else None,
                changed=old != new if meta else None,
                additional_benefit=None,
            )
        )
    return pairs, requests


def question(plan, evidence, *, trusted_plan, trusted_evidence, **search):
    """Call the actual OPT or representation reader on externally admitted development inputs."""
    p = study.unpack(plan, trusted_plan)
    require(p["lane"] in study.READERS and p["metric"] == "BRIER" and p["unit"] == "1", "SCOPE")
    if p["lane"] == "C":
        h = study.unpack(evidence, trusted_evidence)
        require(
            not search
            and h.get("authority", "NONE") == "NONE"
            and h.get("registration_allowed", False) is False
            and h.get("productive_apply_authorized", False) is False
            and h.get("training_allowed", False) is False,
            "C_ROUTE",
        )
        return study.representation(
            plan, evidence, trusted_plan=trusted_plan, trusted_evidence=trusted_evidence
        )
    require(
        digest(evidence) == trusted_evidence
        and evidence.get("role", "DEVELOPMENT") == "DEVELOPMENT"
        and evidence.get("registration_allowed", False) is False
        and evidence.get("productive_apply_authorized", False) is False,
        "B_ROUTE",
    )
    request = search["request"]
    require(
        not request.meta_learning_signals
        and not request.meta_learning_identity
        and _utc(search["created_at"]) < _utc(request.created_at),
        "CONTROL",
    )
    require(
        all(v.get("role", "DEVELOPMENT") == "DEVELOPMENT" for v in evidence["development"]), "ROLE"
    )
    published = [digest(v["loop"]) for v in evidence["development"]]
    require(len(published) == len(set(published)), "DUPLICATE")
    return study.optimization(
        evidence, trusted_view=trusted_evidence, plan=plan, trusted_plan=trusted_plan, **search
    )


def feedback(agenda, *, trusted_agenda, receipt=None, trusted_receipt=None):
    """One read-only return. A receipt can measure only a genuinely displaced choice."""
    a = study.unpack(agenda, trusted_agenda)
    require(
        a["authority"] == "NONE"
        and a.get("registration_allowed", False) is False
        and a.get("productive_apply_authorized", False) is False
        and a.get("training_allowed", False) is False,
        "AUTHORITY",
    )
    result = dict(
        agenda=trusted_agenda,
        selection=a["status"],
        reader="SELF_LEARNING_META",
        lane=a.get("lane"),
        authority="NONE",
        registration_allowed=False,
        training_allowed=False,
        productive_apply_authorized=False,
        independent_improvement=None,
        settlement=None,
    )
    require((receipt is None) == (trusted_receipt is None), "RECEIPT")
    if a["status"] in ("WAIT_BUDGET", "CHECK_MEASUREMENT"):
        require(not a["drafts"] and receipt is None, "BLOCKED")
        return sealed(dict(result, status=a["status"]))
    lane = a["lane"]
    require(
        a["rule"] == study.RULE
        and lane in study.READERS
        and study.positive(a["budget"])
        and a["metric"] == "BRIER"
        and a["unit"] == "1",
        "PLAN",
    )
    choices = {"control": set(), "with_meta": set()}
    ids = set()
    for packet in a["drafts"]:
        d = study.unpack(packet, packet["sha256"])
        key = d["experiment"] if lane == "B" else d["candidate"]["id"]
        require(
            key not in ids
            and d["reader"] == study.READERS[lane]
            and d["plan"] == a["plan"]
            and d["history"] == a["history"]
            and d["authority"] == "NONE"
            and d["requires_separate_registration"] is True
            and d["step"] == 10
            and (d["control"] or d["with_meta"]),
            "DRAFT",
        )
        ids.add(key)
        for arm in choices:
            require(type(d[arm]) is bool, "ARM")
            if d[arm]:
                choices[arm].add(key)
    old, new = choices.values()
    require(
        len(new) == len(old) <= a["budget"]
        and a["added"] == sorted(new - old)
        and a["removed"] == sorted(old - new),
        "PAIR",
    )
    if old == new:
        require(receipt is None and a["status"] in ("NO_HINT", "SAME_CHOICE"), "UNCHANGED")
        return sealed(dict(result, status=a["status"]))
    require(a["status"] == "CHOICE_CHANGED", "CHANGE")
    if receipt is None:
        return sealed(dict(result, status="WAIT_FOR_PAIRED_MEASUREMENT"))
    r = study.unpack(receipt, trusted_receipt)
    require(
        r["authority"] == "NONE"
        and r.get("registration_allowed", False) is False
        and r["productive_apply_authorized"] is False
        and r["training_allowed"] is False,
        "RECEIPT_AUTHORITY",
    )
    settlement = study.settle(
        agenda, receipt, trusted_agenda=trusted_agenda, trusted_receipt=trusted_receipt
    )
    return sealed(
        dict(
            result,
            status=settlement["body"]["status"],
            settlement=settlement,
            known_ns=r["known_ns"],
            cohort=a["cohort"],
        )
    )


def consume(returns, *, trusted, lane, cohort, cutoff_ns):
    """Idempotent Meta readback by agenda, strictly before the next research question."""
    require(lane in study.READERS and study.pin(cohort) and study.positive(cutoff_ns), "SCOPE")
    received = {}
    for packet, pin in zip(returns, trusted, strict=True):
        row = study.unpack(packet, pin)
        require(
            row["lane"] == lane
            and row.get("cohort") == cohort
            and row["reader"] == "SELF_LEARNING_META"
            and row["authority"] == "NONE"
            and row["registration_allowed"]
            is row["training_allowed"]
            is row["productive_apply_authorized"]
            is False
            and study.positive(row["known_ns"])
            and row["known_ns"] < cutoff_ns,
            "READER",
        )
        s = row["settlement"]
        body = study.unpack(s, s["sha256"])
        delta = study.number(body["total_loss_reduction"])
        require(
            body["agenda"] == row["agenda"] and body["status"] == row["status"] == effect(delta),
            "RETURN",
        )
        item = dict(
            source=pin,
            delta=str(delta),
            action="REVIEW_DETERIORATION"
            if delta < 0
            else "REVIEW_NO_GAIN"
            if not delta
            else "NEEDS_INDEPENDENT_TEST",
        )
        require(received.setdefault(row["agenda"], item) == item, "CONFLICT")
    return sealed(
        dict(
            received=received,
            lane=lane,
            cohort=cohort,
            cutoff_ns=cutoff_ns,
            authority="NONE",
            registration_allowed=False,
            training_allowed=False,
            productive_apply_authorized=False,
        )
    )


def effect(delta):
    return "LOWER_LOSS" if delta > 0 else "HIGHER_LOSS" if delta < 0 else "NO_ADDED_BENEFIT"


def score(base, variant):
    if base is None or variant is None:
        return dict(status="NO_PAIR", reduction=None)
    require(
        all(
            type(v) in (str, D, float, int) and isfinite(float(v)) and 0 <= D(str(v)) <= 1
            for v in (base, variant)
        ),
        "LOSS",
    )
    delta = D(str(base)) - D(str(variant))
    return dict(control=str(base), variant=str(variant), reduction=str(delta), status=effect(delta))


def bayesian(session):
    results = []
    for row in session["rows"]:
        frozen = study.unpack(row["forecast"], row["forecast"]["sha256"])
        m = frozen["models"]["side"]
        n, w = m["n"], m["wins"]
        require(m["alpha"] == 1 + w and m["beta"] == 1 + n - w and 0 <= w <= n, "BETA")
        p = D(w + 1) / (n + 2) if n else None
        require(m["probability"] == (str(p) if n else None), "POSTERIOR")
        empirical = D(w) / n if n else None
        base = variant = None
        if n and row["label"]:
            y = int(D(row["label"]["close_advantage"]) > 0)
            base, variant = (empirical - y) ** 2, (p - y) ** 2
            require(variant == D(row["scores"]["side"]["brier"]), "BRIER")
        results.append(
            dict(
                decision=row["decision"],
                parents=m["parents"],
                n=n,
                wins=w,
                empirical=str(empirical) if n else None,
                posterior=m["probability"],
                **score(base, variant),
            )
        )
    return results


def research_return(searches, groups):
    """Read each archived finding once. No retrospective change to an OPT decision."""
    out = {}

    def receive(key, payload):
        require(key not in out, "DUPLICATE")
        out[key] = payload

    for case in searches["cases"]:
        for s in case["steps"]:
            if s["stage"] == "FIRST":
                continue
            require(
                s["control"]
                and s["changed"] is (s["control"] != s["actual"])
                and (s["proposals"] or (not s["changed"] and s["status"] == "NO_HINT")),
                "HINT",
            )
            receive(
                digest([case["original"], s["stage"]]),
                dict(
                    lane="B",
                    source=digest(s),
                    status=s["status"],
                    reader="SELF_LEARNING_META",
                    action="WAIT_FOR_EVIDENCE" if not s["changed"] else "NEEDS_PAIRED_MEASUREMENT",
                ),
            )
        for arm, r in case["representation"].items():
            receive(
                digest([case["original"], arm]),
                dict(
                    lane="C",
                    reader="LEARNING_RESEARCH",
                    source=digest(r),
                    status=r["feature_effect"] or r["status"],
                    action={
                        "WORSE": "REVIEW_DETERIORATION",
                        "BETTER": "NEEDS_INDEPENDENT_TEST",
                        "TIE": "REVIEW_NO_GAIN",
                        None: "CHECK_MEASUREMENT",
                    }[r["feature_effect"]],
                ),
            )
    for packet in groups:
        g = study.unpack(packet, packet["sha256"])
        require(review(g["family"], g["scope"], g["rows"]) == packet, "REVIEW")
        for r in g["rows"]:
            key = digest([g["family"], g["scope"], r["decision"]])
            action = {
                "HIGHER_LOSS": "REVIEW_DETERIORATION",
                "LOWER_LOSS": "NEEDS_INDEPENDENT_TEST",
                "NO_ADDED_BENEFIT": "REVIEW_NO_GAIN",
                "NO_PAIR": "CHECK_MEASUREMENT",
            }[r["status"]]
            if r.get("target") == "TARGET_OVERLAP":
                action = "EXCLUDED_OVERLAP"
            receive(
                key,
                dict(
                    lane="C",
                    source=digest(r),
                    group=packet["sha256"],
                    reader=g["reader"],
                    status=r["status"],
                    action=action,
                ),
            )
    return sealed(
        dict(
            entries=out,
            counts=dict(Counter(r["action"] for r in out.values())),
            authority="NONE",
            role="ARCHIVE_DIAGNOSTIC",
            registration_allowed=False,
            training_allowed=False,
            productive_apply_authorized=False,
        )
    )


def disjoint(prefix, start):
    """Last fully resolved interval first. Info windows and outcomes must not intersect."""
    chosen = []
    for old in reversed(prefix):
        if old["resolved"] is not None and old["resolved"] < start:
            require(old["start"] < old["resolved"], "CLOCK")
            chosen.append(old)
            start = old["start"]
    return chosen[::-1]


def target_eligibility(forecast, start, previous):
    """Only forecast availability and earlier resolution, never the current score."""
    if forecast["status"] != "PAIRED":
        return forecast["status"]
    if previous is not None and (previous["resolved"] is None or previous["resolved"] >= start):
        return "TARGET_OVERLAP"
    return "ELIGIBLE"


def turnover(session, guards):
    require(session["session"] == guards["binding"]["session"], "SESSION")
    index = {r["decision"]: r for r in session["rows"]}
    require(len(index) == len(session["rows"]) == guards["checked"], "POPULATION")
    checks = []
    for minutes in flow.WINDOWS:
        history = []
        previous = None
        for item, old in zip(guards["rows"], session["measurement"]["pairs"], strict=True):
            current = item["forecast"]["body"]["source"]
            row = index[item["decision"]]
            w = row["windows"][str(minutes)]
            require(
                w["end"] == row["end"] == w["start"] + minutes * flow.MINUTE
                and w["end"] * 10**6 <= current["known_ns"]
                and current["decision"] == old["frozen"]["body"]["decision"] == row["decision"],
                "WINDOW",
            )
            start = (w["start"] - minutes * flow.MINUTE) * 10**6
            label = item["label"]
            entry = dict(
                start=start,
                resolved=label["known_ns"] if label else None,
                side=current["side"],
                item=item,
                row=dict(row, position=D(row["position"]), counter_d=D(row["counter_d"])),
            )
            field = "relative_quote" + str(minutes)
            same = [
                h
                for h in history
                if h["side"] == current["side"]
                and h["row"]["windows"][str(minutes)]["relative_quote"] is not None
            ]
            train = disjoint(same, start)
            batch = train + [entry]
            # Retain exactly the original fitting rule and matched base, only change time eligibility.
            pair = flow.compare([v["row"] for v in batch], [v["item"] for v in batch])["pairs"][-1]

            def losses(sample):
                errors = (sample["errors"] or {}).get(field, {})
                return score(errors.get("base"), errors.get("plus"))

            forecast = pair["frozen"]["body"]["forecasts"][field]
            eligible = target_eligibility(forecast, start, previous)
            if eligible == "ELIGIBLE":
                previous = entry
            checks.append(
                dict(
                    decision=row["decision"],
                    minutes=minutes,
                    start_ns=start,
                    end_ms=w["end"],
                    relative_quote=w["relative_quote"],
                    aggressor=w["flow"]["status"],
                    excluded=len(same) - len(train),
                    parents=[h["item"]["decision"] for h in train],
                    original=losses(old),
                    forecast=forecast,
                    train_purged=losses(pair),
                    target=eligible,
                    resolved_ns=entry["resolved"],
                    **(losses(pair) if eligible == "ELIGIBLE" else score(None, None)),
                )
            )
            history.append(entry)
    return checks


def neighbors(session, bars):
    """Match the number of neighbours. Recency alone is the control for distance."""
    result = []
    ind = patterns.indicators(bars, D(session["terms"]["tick"]))
    for n in patterns.LENGTHS:
        features = [patterns.feature(bars, ind, i, n) for i in range(n - 1, len(bars))]
        for r in session["windows"][str(n)]["rows"]:
            f = study.unpack(r["forecast"], r["anchor"])
            q = f["query"]
            require(
                f["source"]["session"] == session["session"]
                and f["source"]["decision"] == r["decision"]
                and q["i"] == r["index"]
                and q["start"] == q["i"] - n + 1,
                "IDENTITY",
            )
            arms = f["arms"]
            require(digest(q) == digest(features[q["i"] - n + 1]), "PATTERN")
            matches = [
                (p, distances)
                for p, distances in patterns.distances(
                    features[q["i"] - n + 1], features[: q["i"] - n + 1]
                )
                if p["side"] == q["side"] != 0
            ]
            outcome = r["outcome"]
            if outcome:
                require(
                    not r["duplicate"]
                    and outcome["known_at"] > r["known"]
                    and outcome["open_ms"] == r["open_ms"] + flow.MINUTE,
                    "OUTCOME",
                )
            for key in (*patterns.ARMS, "profile_volume"):
                candidate = arms[key]["estimate"]
                baseline = "profile" if key == "profile_volume" else "frequency"
                valid = [(p, ds) for p, ds in matches if key in ds]
                sample, _ = patterns.select(valid, None if baseline == "frequency" else baseline, n)
                source = patterns.estimate(sample, bars[: q["i"] + 1])
                old = new = None
                parents = []
                if candidate and source and source["n"] >= candidate["n"]:
                    parents = source["parents"][: candidate["n"]]
                    for ids in (parents, candidate["parents"]):
                        seq = sorted(ids)
                        require(
                            len(seq) == candidate["n"]
                            and seq[0] >= n - 1
                            and seq[-1] + 1 < q["start"]
                            and all(j - i > n for i, j in zip(seq, seq[1:])),
                            "OVERLAP",
                        )
                    control = patterns.estimate(
                        [({"side": q["side"], "i": i}, None) for i in parents], bars[: q["i"] + 1]
                    )
                    if outcome:
                        y = int(outcome["actual"] == "continue")
                        old = (control["prob"][0] - y) ** 2
                        new = (candidate["prob"][0] - y) ** 2
                        require(new == outcome["errors"][key], "SCORE")
                result.append(
                    dict(
                        window=n,
                        decision=r["decision"],
                        anchor=r["anchor"],
                        baseline=baseline,
                        feature=key,
                        parents=parents,
                        variant_parents=candidate["parents"] if candidate else [],
                        **score(old, new),
                    )
                )
            for key, base in (("beta", "empirical"), ("pooled", "frequency")):
                errors = outcome["errors"] if outcome else {}
                result.append(
                    dict(
                        window=n,
                        decision=r["decision"],
                        anchor=r["anchor"],
                        baseline=base,
                        feature=key,
                        **score(errors.get(base), errors.get(key)),
                    )
                )
    return result


def strategy(session):
    results = []
    for r, packet in zip(session["records"], session["comparison"]["frozen"], strict=True):
        f = study.unpack(packet, packet["sha256"])
        require(f["decision"] == r["decision"] and f["at"] == r["observation"]["at"], "STRATEGY")
        for key in f["features"]:
            p = f["predictions"].get("separate_" + key)
            old = new = None
            if p and r["cash"]:
                require(
                    r["cash"]["resolved"] > f["at"] and set(p["ids"]) <= set(p["baseline_ids"]),
                    "PARENT",
                )
                y = int(D(r["cash"]["net"]) > 0)
                old = (p["control"] - y) ** 2
                new = (p["candidate"] - y) ** 2
            results.append(
                dict(
                    feature=key, decision=f["decision"], anchor=packet["sha256"], **score(old, new)
                )
            )
    return results


def review(family, scope, rows):
    """Keep adverse and unavailable results. No promotion or cross-cohort ranking."""
    counts = Counter()
    total = D(0)
    seen = set()
    for r in rows:
        key = (r["decision"], r.get("feature"), r.get("window"), r.get("minutes"))
        require(key not in seen, "DUPLICATE")
        seen.add(key)
        check = score(r.get("control"), r.get("variant"))
        require(all(r[k] == v for k, v in check.items()), "RESULT")
        counts[r["status"]] += 1
        if r["reduction"] is not None:
            total += D(r["reduction"])
    measured = len(rows) - counts["NO_PAIR"]
    return sealed(
        dict(
            family=family,
            scope=scope,
            rows=rows,
            counts=dict(counts),
            paired=measured,
            mean_reduction=str(total / measured) if measured else None,
            reader="LEARNING_RESEARCH",
            role="ARCHIVE_DIAGNOSTIC",
            registration_allowed=False,
            training_allowed=False,
            authority="NONE",
            productive_apply_authorized=False,
        )
    )
