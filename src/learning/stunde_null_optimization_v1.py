"""Direct, pre-outcome use of scheduled OPT returns in the next offline A case.

An auxiliary conditional estimate on the same labels as the control. Never a DDO
writer, strategy selector, M5 plane adapter or replacement for the original reader.
"""

from src.experiments import scheduled_learning_continuation_v1 as follow
from src.experiments import scheduled_learning_cycle_v1 as cycle

dg = follow.digest_v1
LIMITS = dict(authority="NONE", productive_apply_authorized=False, economic_acceptance=False)
SCHEMA = "stunde_null_direct_optimization.v1"


def _require(ok, reason):
    if not ok:
        raise ValueError("S4_OPT_RETURN_" + reason)


def receive(sample, native, chain, job, design, completed):
    """Reproduce the original comparison, preserving all three variants and missingness."""
    review = chain["optimization_review"]
    verdict = review["gvef"]
    panel = chain["research_panel"]
    slot = sample["scope"]["slot"]
    key = sample["learning_digest"]
    _require(
        type(slot) is int
        and slot in (1, 2, 4, 5)
        and all(
            native[k] == sample[k]
            for k in (
                "case",
                "source",
                "decision",
                "learning_digest",
                "context",
                "value",
                "decision_at",
                "known_at",
            )
        )
        and all(native["scope"][k] == v for k, v in sample["scope"].items())
        and all(sample["scope"][k] == design[k] for k in ("native", "instrument", "slot"))
        and design["revision"] == native["scope"]["git_sha"] == job["code_sha"]
        and design["config"] == job["research_config"]
        and chain["source"] == job["source"]
        and chain["source"]["slot"] == slot
        and chain["learning_digest"] == review["learning_digest"] == key
        and chain["authority"]
        == review["authority"]
        == panel["authority"]
        == job["authority"]
        == "NONE"
        and review["scope"] == "OFFLINE_SELECTION_ONLY"
        and panel["scope"] == "SAME_INSTRUMENT_HISTORICAL_MA_ONLY"
        and panel["economic_acceptance"]
        is chain["productive_apply_authorized"]
        is chain["economic_acceptance_inferred"]
        is review["productive_apply_authorized"]
        is verdict["productive_apply_authorized"]
        is False
        and verdict["system_receipt"] == chain["evaluation"]["receipt_id"]
        and verdict["mechanism"] == chain["evaluation"]["mechanism_status"] == "PASS"
        and verdict["action"] == "SEARCH_ONCE"
        and verdict["economics"] == chain["evaluation"]["economic_status"],
        "BINDING",
    )
    result = cycle.optimization_return(native, job, panel, review, completed)
    _require(
        dg(result) == dg(chain["optimization_return"])
        and result["metric"] == "ENGINE_HOLDOUT_SHARPE_ORDER"
        and all(result[k] == v for k, v in LIMITS.items()),
        "REPLAY",
    )
    row = result["row"]
    trials = panel["trials"]
    ids = {x["experiment_id"] for x in trials}
    _require(
        len(ids) == len(trials) == 3
        and ids == {x["experiment_id"] for x in chain["measurements"]}
        and len(panel["holdout_pairs"]) == 3
        and len({frozenset((p["left"], p["right"])) for p in panel["holdout_pairs"]}) == 3
        and all(
            p["left"] != p["right"] and {p["left"], p["right"]} <= ids
            for p in panel["holdout_pairs"]
        )
        and follow._utc(sample["known_at"]) <= follow._utc(completed),
        "PANEL",
    )
    comparisons = [
        dict(parameters=p["parameters"], order=p["value"] if p["value"] is not None else "TIE")
        for _, p in sorted(row["pairs"].items())
    ]
    # A missing Sharpe or non-comparable pair cannot become a tie or a negative label.
    comparable = len(comparisons) == len(row["grid"]) == 3
    question = dict(
        scope=sample["scope"],
        strategy=review["strategy"],
        metric=result["metric"],
        contract={
            k: design[k]
            for k in (
                "revision",
                "config",
                "family",
                "reference",
                "costs",
                "risk",
                "stress",
                "criteria",
                "split",
                "selection",
                "funding_model",
                "corpus_rule",
            )
        },
    )
    return dict(
        schema=SCHEMA,
        question=question,
        case=sample["case"],
        learning=key,
        decision=sample["decision"],
        source=sample["source"],
        chain=dg(chain),
        receipt=verdict["system_receipt"],
        economics=verdict["economics"],
        start=row["start"],
        completed=completed,
        end_ns=design["end_ns"],
        experiments=sorted(ids),
        measurements=dg(row),
        trials=[
            dict(
                experiment=t["experiment_id"],
                holdout=t["holdout"],
                failures=t["failures"],
                failed_gates=t["original_failed_gates"],
                unresolved=t["unresolved"],
                missing=t["missing_metrics"],
            )
            for t in trials
        ],
        pairs=panel["holdout_pairs"],
        feature=comparisons if comparable else None,
        status="COMPARABLE" if comparable else "INCOMPLETE_COMPARISON",
        **LIMITS,
    )


def freeze(available, previous, issued):
    """One new source per role. Previous contains only already confirmed A outcomes."""
    consumed = set()
    history = {}
    for day, roles in previous:
        for role, entry in roles.items():
            prior = entry.get("optimization")
            if prior is None:
                continue
            _require(prior["source"] not in consumed, "DUPLICATE")
            consumed.add(prior["source"])
            consumed.update(prior["superseded"])
            history.setdefault(role, []).append((day, prior, entry["sample"]))
    readers = {}
    seen = set()
    for day, source, at in sorted(available, key=lambda item: (item[2], int(item[0]))):
        evidence = source["insight"]
        identity = dg(source)
        scope = evidence["question"]["scope"]
        role = str(scope["slot"])
        _require(
            role in ("1", "2", "4", "5")
            and evidence["schema"] == SCHEMA
            and all(evidence[k] == v for k, v in LIMITS.items())
            and evidence["case"] == source["case"]
            and evidence["end_ns"] < follow._utc(evidence["completed"]).value <= at < issued
            and evidence["status"]
            == ("COMPARABLE" if evidence["feature"] is not None else "INCOMPLETE_COMPARISON"),
            "SOURCE",
        )
        keys = {
            ("case", evidence["case"]),
            ("learning", evidence["learning"]),
            ("chain", evidence["chain"]),
            *(("experiment", eid) for eid in evidence["experiments"]),
        }
        _require(not keys.intersection(seen), "DUPLICATE")
        seen.update(keys)
        if identity in consumed:
            continue
        question = dg(evidence["question"])
        feature = evidence["feature"]
        rows = []
        for parent, prior, sample in history.get(role, []):
            if prior["question"] != question or prior["feature"] is None:
                continue
            _require(
                sample["scope"] == scope and follow._utc(sample["known_at"]).value < issued,
                "ANCESTOR",
            )
            rows.append((parent, prior, sample))
        # Neither the source's own outcome nor a failed comparison supplies a training label.
        control = [s for _, _, s in rows]
        conditioned = [s for _, p, s in rows if feature is not None and p["feature"] == feature]
        readers[role] = dict(
            day=day,
            source=identity,
            confirmed_ns=at,
            case=evidence["case"],
            learning=evidence["learning"],
            decision=evidence["decision"],
            original=evidence["source"],
            scope=scope,
            question=question,
            feature=feature,
            receipt=evidence["receipt"],
            measurements=evidence["measurements"],
            training=dg([(d, p["source"], dg(s)) for d, p, s in rows]),
            control=follow._fit(control),
            conditioned=follow._fit(conditioned),
            superseded=(
                [*readers[role]["superseded"], readers[role]["source"]] if role in readers else []
            ),
            **LIMITS,
        )
    return readers


def evaluate(reader, sample, issued):
    """Score only the two precommitted estimates. Preserve the observed A target."""
    _require(
        sample["scope"] == reader["scope"]
        and reader["confirmed_ns"] < issued < follow._utc(sample["decision_at"]).value
        and all(
            sample[k] != reader[parent]
            for k, parent in (
                ("case", "case"),
                ("source", "original"),
                ("decision", "decision"),
                ("learning_digest", "learning"),
            )
        ),
        "NEXT_CASE",
    )
    key = dg(sample["context"]) if sample["context"] else None
    target = sample["value"]

    def score(arm):
        cell = reader[arm]["by_context"].get(key)
        p = cell["probability"] if cell else None
        return dict(
            n=cell["n"] if cell else 0,
            probability=p,
            brier=None if p is None or target is None else (target - p) ** 2,
        )

    a, b = score("control"), score("conditioned")
    delta = None
    if reader["feature"] is None:
        status = "INCOMPLETE_COMPARISON"
    elif target is None or not key:
        status = "NO_TARGET_OR_CONTEXT"
    elif b["probability"] is None:
        status = "NO_PRIOR_MATCH"
    else:
        _require(a["brier"] is not None, "CONTROL")
        delta = a["brier"] - b["brier"]
        status = "CHANGED" if b["probability"] != a["probability"] else "UNCHANGED"
    return dict(
        reader=dg(reader),
        superseded=reader["superseded"],
        source=reader["source"],
        day=reader["day"],
        question=reader["question"],
        feature=reader["feature"],
        receipt=reader["receipt"],
        case=sample["case"],
        learning=sample["learning_digest"],
        target=sample["scope"]["target"],
        status=status,
        control=a,
        conditioned=b,
        improvement=delta,
        unit="BRIER",
        **LIMITS,
    )
