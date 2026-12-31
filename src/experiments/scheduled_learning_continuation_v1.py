"""Lernweg A, read-only reuse of earlier observations in the same research scope."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from decimal import Decimal
import re

from src.experiments import scheduled_core_learning_v1 as core
from src.experiments import scheduled_learning_feedback_v1 as feedback_routes
from src.experiments.canonical_experiment_memory_store_v1 import RECORD_FILENAME
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.experiments.canonical_native_research_session_v1 import NativeResearchExecutionArchiveV1
from src.experiments.scheduled_spread_gap_v1 import return_v1
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
)

_safe = core._safe
_utc = core._utc
_require = core._require


# Only an active study reader collects dependencies. Keep local filesystem
# identities out of the canonical sample, plan and experiment digests.
_source_observer = ContextVar("scheduled_source_observer", default=None)


@contextmanager
def observe_sources(observer):
    token = _source_observer.set(observer)
    try:
        yield
    finally:
        _source_observer.reset(token)


def original_source(path, *, missing=False):
    observer = _source_observer.get()
    if observer is not None:
        if missing:
            observer(path, missing=True)
        else:
            observer(path)
    return path


def original_manifest(path):
    # Register indirect reads before their owner validates the sealed bundle.
    # Never enumerate unrelated siblings, lock files or later publications.
    if _source_observer.get() is None:
        return
    root = path.parent
    for line in original_source(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            _, name = line.split(None, 1)
            target = root / name
            _require(target.is_relative_to(root) and target.resolve() == target, "SOURCE_PATH")
            original_source(target)


def _source(root, name):
    return original_source(_safe(root, name))


def _context(data):
    """Only fields from the original decision enter the conditional estimate."""
    original = data["original"]
    composition = original.get("composition") or {}
    fields = {
        name: (composition.get(name + "_ref") or {}).get("status")
        for side in ("bull", "bear")
        for name in (side + "_assessment", side + "_survival", side + "_suitability")
    }
    fields["composition"] = composition.get("composition_status")
    # Use only pre-decision evidence. In particular no future costs or realized funding.
    for field in (
        "safety_mode",
        "trading_gate",
        "data_integrity_state",
        "clock_trust_status",
        "reconciliation_state",
    ):
        if field in original.get("policy_input", {}):
            fields[field] = original["policy_input"][field]
    for field in (
        "decision_outcome",
        "previous_direction_state",
        "position_state",
        "selected_side",
    ):
        fields[field] = (original.get("entry") or {}).get(field)
    return fields if any(fields.values()) else None


def _sample(work):
    data = read_v1(_source(work, "core/observation.json"))
    b = data["binding"]
    report = read_v1(_source(work, "core/intake.json"))
    eid = report["experiment_id"]
    _require(re.fullmatch("[0-9a-f]{64}", eid), "TRIAL_ID")
    directory = _safe(work, "core/" + eid)
    original_source(directory / RECORD_FILENAME)
    memory = core.CanonicalExperimentMemoryStoreV1(work / "core").get(eid)
    identity = memory["experiment_identity"]
    packet = read_v1(_source(work.parent, "admitted.json"))
    assessment = core._assessment(data, identity)
    _require(
        work.parent.name == b["review_key"]
        and work.parent.parent.name == b["session"]
        and data["binding"] == packet["binding"]
        and data["admission"] == digest_v1(packet)
        and data["learning_digest"] == packet["learning_evidence"]["content_hash"]
        and b["decision"] == packet["learning_evidence"]["decision_event_ref"]
        and data["authority"] == b["authority"] == packet["authority"] == "NONE"
        and core.sl01.domain_separated_digest("dataset", {"source_digest": digest_v1(data)})
        == identity["dataset_digest"]
        and _utc(b["known_at"]) <= _utc(memory["created_at"])
        and report["learning_digest"] == data["learning_digest"]
        and report["decision"] == b["decision"]
        and all(report[k] == v for k, v in assessment.items())
        and core.sl02.canonical_record_payload(memory)
        == core.sl02.canonical_record_payload(
            core._memory(data, identity, eid, memory["created_at"], assessment)
        ),
        "TRIAL_SOURCE",
    )
    outcome = data["outcome"]
    if outcome["kind"] == "SHADOW_COUNTERFACTUAL":
        target = "O4_CONFIRMED_DIRECTION_CORRECT"
        value = memory["metrics"].get("correct_direction")
    else:
        target = "PAPER_CLOSED_EPISODE_NET_POSITIVE"
        amount = Decimal(str(outcome["simulated_net_pnl"]))
        _require(amount.is_finite(), "TRIAL_PNL")
        value = int(amount > 0)
    scope = dict(
        slot=b["slot"],
        surface=b["surface"],
        instrument=b["instrument"],
        native=b["native"],
        producer=data["producer"],
        config=data["config"],
        horizon=data["horizon"],
        git_sha=identity["git_sha"],
        strategy=identity["strategy_params_digest"],
        target=target,
        currency=outcome.get("currency"),
    )
    return dict(
        scope=scope,
        case=b["session"] + "/" + b["review_key"],
        experiment=eid,
        memory=memory["integrity"]["content_sha256"],
        source=b["source_digest"],
        provenance=b.get("provenance"),
        decision=b["decision"],
        decision_at=b["measurement"]["decision_at"],
        known_at=b["known_at"],
        created_at=memory["created_at"],
        context=_context(data),
        value=value,
        learning_digest=data["learning_digest"],
    )


def _prior(work, current, relative):
    slot = current["scope"]["slot"]
    _require(re.fullmatch(rf"scheduled-[0-9]+-s{slot}/[0-9a-f]{{64}}", relative), "TRIAL_PATH")
    root = _safe(core._case_root(work.parents[2], relative), "research")
    _require(root.parent.parent != work.parent.parent, "TRIAL_SAME_SESSION")
    # Do not dereference a different instrument's experiment memory.
    binding = read_v1(_source(root.parent, "admitted.json"))["binding"]
    _require(relative == binding["session"] + "/" + binding["review_key"], "TRIAL_PATH")
    if any(binding[k] != current["scope"][k] for k in ("native", "surface", "instrument", "slot")):
        return None
    if _utc(binding["known_at"]) >= _utc(current["decision_at"]):
        return None
    sample = _sample(root)
    if sample["scope"] != current["scope"] or _utc(sample["created_at"]) >= _utc(
        current["decision_at"]
    ):
        return None
    _require(
        all(
            sample[k] != current[k] for k in ("source", "decision", "experiment", "learning_digest")
        ),
        "TRIAL_DUPLICATE",
    )
    return root, sample


def _candidates(work, sample, file):
    slot = sample["scope"]["slot"]
    root = work.parents[2]
    registered = core._session_cases(work, slot)
    if registered is not None:
        return registered
    return sorted(
        p.parents[2].relative_to(root).as_posix()
        for p in root.glob(f"scheduled-*-s{slot}/*/research/{file}")
        if p.parents[3].name != work.parent.parent.name
    )


def _evidence_by_stage(samples):
    cells = {}
    for sample in samples:
        for name, value in sample["context"].items():
            if value is not None:
                cell = cells.setdefault(name, {}).setdefault(value, dict(n=0, events=0))
                cell["n"] += 1
                cell["events"] += sample["value"]
    return cells


def _fit(samples):
    """Empirical event frequencies. No imputed labels or automatic deployment."""
    usable = [s for s in samples if s["value"] is not None and s["context"] is not None]
    counts = Counter(digest_v1(s["context"]) for s in usable)
    hits = Counter(digest_v1(s["context"]) for s in usable if s["value"])
    return dict(
        n=len(usable),
        by_stage=_evidence_by_stage(usable),
        baseline=sum(hits.values()) / len(usable) if usable else None,
        by_context={k: dict(n=n, probability=hits[k] / n) for k, n in sorted(counts.items())},
    )


def _score(plan, current):
    if plan is None or current["value"] is None or not current["context"]:
        return None
    model = plan["model"]
    group = model["by_context"].get(digest_v1(current["context"]))
    if not group:
        return None
    stage_scores = {}
    for name, value in current["context"].items():
        cell = model["by_stage"].get(name, {}).get(value)
        if cell:
            rate = cell["events"] / cell["n"]
            stage_scores[name] = dict(
                n=cell["n"], probability=rate, brier=(current["value"] - rate) ** 2
            )
    prob, base, label = group["probability"], model["baseline"], current["value"]
    challenge = plan["representation"]["recheck_stages"]
    return dict(
        rechecked={key: stage_scores[key] for key in challenge if key in stage_scores},
        source_plan=digest_v1(plan),
        hypothesis=plan["next_hypothesis"],
        frozen_at=plan["frozen_at"],
        observed=label,
        probability=prob,
        baseline=base,
        error=label - prob,
        brier=(label - prob) ** 2,
        baseline_brier=(label - base) ** 2,
        stage_scores=stage_scores,
        context_n=group["n"],
        population_n=model["n"],
    )


def _evaluate_pending(ordered, sample):
    """The first later scorable case consumes each outstanding frozen question."""
    done = {
        row["plan_identity"]
        for parent in ordered
        for row in parent["representation"]["evaluation"]
        if row["status"] == "MEASURED"
    }
    evaluations = []
    for parent in ordered:
        pending = parent["representation"]
        plan = pending["plan"]
        if not plan or plan["plan_identity"] in done:
            continue
        test = _score(parent, sample)
        row = dict(
            plan_identity=plan["plan_identity"],
            source_meta_evidence_id=plan["source_meta_evidence_id"],
            lineage=plan["learning_representation_lineage_ref"],
            source_forward=digest_v1(parent),
            source_experiment=parent["sample"]["experiment"],
            frozen_at=parent["frozen_at"],
            observed_experiment=sample["experiment"],
            observed_learning_digest=sample["learning_digest"],
            status="WAITING_FOR_PAIRED_OBSERVATION",
            authority="NONE",
            independent_quality_proven=False,
        )
        if test:
            row.update(
                status="MEASURED",
                observed=test["observed"],
                pooled_brier=test["baseline_brier"],
                context_brier=test["brier"],
                pooled_minus_context=test["baseline_brier"] - test["brier"],
                stage_retests={
                    k: dict(**v, pooled_minus_stage=test["baseline_brier"] - v["brier"])
                    for k, v in test["rechecked"].items()
                },
                missing_stages=sorted(set(pending["recheck_stages"]) - set(test["rechecked"])),
            )
        evaluations.append(row)
    return evaluations


def _plan(sample, stamp, earlier):
    _require(_utc(sample["created_at"]) <= _utc(stamp), "TRIAL_FREEZE")
    # Earlier plans are immutable and fully knowable before the current decision.
    ordered = sorted(earlier, key=lambda x: (_utc(x["frozen_at"]), x["sample"]["case"]))
    rows = [p["sample"] for p in ordered]
    for k in ("experiment", "decision", "learning_digest", "source"):
        _require(len({r[k] for r in [*rows, sample]}) == len(rows) + 1, "TRIAL_DUPLICATE")
    previous = ordered[-1] if ordered else None
    measurement = _score(previous, sample)
    representation = feedback_routes.representation(
        sample, measurement, _evaluate_pending(ordered, sample)
    )
    model = _fit([*rows, sample])
    hypothesis = dict(
        question=feedback_routes.QUESTION,
        plan_identity=(representation["plan"] or {}).get("plan_identity"),
        target=sample["scope"]["target"],
        model_digest=digest_v1(model),
        source_experiment=sample["experiment"],
        # An inferior single-stage forecast motivates a retest on the next
        # independent case. No rejection, ranking or causal label follows.
        recheck_stages=representation["recheck_stages"],
    )
    # Report paired losses only on the intersection. No deployment decision,
    # no iid assumption about multiple episodes of the same session.
    paired = [m for m in [*(p["measurement"] for p in ordered), measurement] if m]
    summary = dict(paired_n=len(paired), context_loss=None, pooled_loss=None)
    if paired:
        summary.update(
            context_loss=sum(m["brier"] for m in paired) / len(paired),
            pooled_loss=sum(m["baseline_brier"] for m in paired) / len(paired),
        )
    return dict(
        paired_scores=summary,
        schema="scheduled_core_forward_test.v1",
        authority="NONE",
        action="HOLD",
        sample=sample,
        frozen_at=stamp,
        next_hypothesis=hypothesis,
        representation=representation,
        model=model,
        previous=[dict(case=p["sample"]["case"], digest=digest_v1(p)) for p in ordered],
        measurement=measurement,
        productive_apply_authorized=False,
    )


def forward_test(work, *, now=None):
    """Replay the pinned ancestry in time order; never use a later plan for a past decision."""
    path = _safe(work, "core/forward.json")
    saved = read_v1(original_source(path)) if path.exists() or now is None else None
    current = _sample(work)
    prior = {}
    paths = (
        [r["case"] for r in saved["previous"]]
        if saved is not None
        else _candidates(work, current, "core/forward.json")
    )
    for rel in paths:
        found = _prior(work, current, rel)
        if found is None:
            continue
        root, sample = found
        plan = read_v1(_source(root, "core/forward.json"))
        if _utc(plan["frozen_at"]) >= _utc(current["decision_at"]):
            continue
        _require(
            digest_v1(plan["sample"]) == digest_v1(sample) and rel not in prior, "TRIAL_BINDING"
        )
        prior[rel] = plan
    for p in prior.values():
        parents = []
        for ref in p["previous"]:
            parent = prior.get(ref["case"])
            _require(
                parent is not None
                and _utc(parent["frozen_at"]) < _utc(p["sample"]["decision_at"])
                and parent["sample"]["case"].split("/")[0] != p["sample"]["case"].split("/")[0],
                "TRIAL_ANCESTRY",
            )
            parents.append(parent)
        _require(
            digest_v1(p) == digest_v1(_plan(p["sample"], p["frozen_at"], parents)), "TRIAL_PARENT"
        )
    stamp = saved["frozen_at"] if saved is not None else now()
    expected = _plan(current, stamp, prior.values())
    if now is not None:
        publish_v1(path, expected)
    _require(digest_v1(read_v1(path)) == digest_v1(expected), "FORWARD_READBACK")
    return dict(
        digest=digest_v1(expected),
        frozen_at=stamp,
        next_hypothesis=expected["next_hypothesis"],
        representation=expected["representation"],
        model=expected["model"],
        paired_scores=expected["paired_scores"],
        measurement=expected["measurement"],
        authority="NONE",
    )


def _previous_research(root, sample, cutoff, config_digest, current, pinned):
    """Only reopen an already published, strictly earlier A chain. No network on replay."""
    key = sample["learning_digest"]
    _require(re.fullmatch("[0-9a-f]{64}", key), "PRIOR_KEY")
    row = read_v1(_safe(root, f"completed/{key}.json"))
    history = core._day_history.get()
    if history is not None and not history.available(root, cutoff):
        return None
    if _utc(row["completed_utc"]) >= cutoff or not row["artifacts"]:
        return None
    job = read_v1(_safe(root, f"jobs/{key}.json"))
    if job.get("research_config") != config_digest:
        return None
    chain = read_v1(_safe(root, "chain.json"))
    packet = read_v1(_safe(root.parent, "admitted.json"))
    run = _safe(root, "offline-ddo-research/" + key)
    bound = read_v1(_safe(run, "request.json"))
    result = read_v1(_safe(run, "result.json"))
    request = bound["request"]
    follow = result.get("follow_up") or {}
    ids = [
        v
        for v in (
            result["first_artifact_id"],
            result["next_artifact_id"],
            follow.get("artifact_id"),
        )
        if v
    ]
    _require(
        key
        == row["learning_digest"]
        == chain["learning_digest"]
        == result["learning_evidence_digest"]
        and row["source"] == job["source"] == chain["source"]
        and row["source"]["session"] == packet["binding"]["session"]
        and row["source"]["slot"] == packet["binding"]["slot"]
        and row["source"]["review_key"] == packet["binding"]["review_key"]
        and row["source"]["run"] == packet["binding"]["run"]
        and row["source"]["surface"] == packet["binding"]["surface"]
        and read_v1(_safe(root, "completion-clock.json"))
        == dict(end=row["completed_utc"], result=digest_v1(result))
        and row["source"]["admission"] == digest_v1(packet)
        and packet["learning_evidence"] == bound["learning_evidence"]
        and bound["optimization_admission"] == packet["optimization_admission"]
        and job["code_sha"] == sample["scope"]["git_sha"] == bound["identity"]["fields"]["git_sha"]
        and row["instrument_id"] == request["instrument_id"] == sample["scope"]["instrument"]
        and row["strategy_id"] == request["strategy_id"] == "ma_crossover"
        and row["strategy_version"] == request["strategy_version"] == "v1"
        and request["observed_surface"] == sample["scope"]["surface"]
        and row["status"] == result["status"] == chain["status"]
        and result["request_digest"] == digest_v1(bound)
        and row["result_digest"] == digest_v1(result)
        and row["input_digest"] == job["input_digest"]
        and chain["evaluation"] == result.get("evaluation")
        and job["core_observation"] == row["core_observation"] == chain["core_observation"]
        and digest_v1(job["forward_test"])
        == digest_v1(row["forward_test"])
        == digest_v1(chain["forward_test"])
        and job["forward_test"]["digest"] == digest_v1(read_v1(_safe(root, "core/forward.json")))
        and digest_v1(job["history"]) == digest_v1(chain["prior_campaign"])
        and _utc(sample["created_at"]) <= _utc(job["started_utc"]) <= _utc(row["completed_utc"])
        and ids == row["artifacts"] == [m["artifact_id"] for m in chain["measurements"]]
        and chain["authority"]
        == result["authority"]
        == job["authority"]
        == row["authority"]
        == bound["authority"]
        == "NONE",
        "PRIOR_RESEARCH_CHAIN",
    )
    core.read_core_observation(
        root, job["core_observation"], bound["learning_evidence"], digest_v1(packet)
    )
    admission = packet["optimization_admission"]
    _require(
        key == packet["learning_evidence"]["content_hash"] == admission["learning_evidence_digest"]
        and sample["scope"] == current["scope"]
        and key != current["learning_digest"]
        and packet["binding"]["instrument"] == request["instrument_id"]
        and packet["binding"]["decision"] == sample["decision"]
        and packet["binding"]["source_digest"] == sample["source"]
        and packet["authority"] == "NONE",
        "PRIOR_ADMISSION",
    )
    args = root, sample, run, bound, result, ids, row, chain, job, cutoff, pinned
    instrument = request["instrument_id"]
    if instrument.split(":")[2] != "BTC":
        return _read_archived_research(*args)

    # A BTC measurement carries a replay token salted with its OWN learning digest.
    # Require the caller's current case and never issue/replace a scheduled case.
    from src.backtest.mv2_research_wiring_v1 import _scheduled_research_binding as binding
    from src.learning.deterministic_decision_outcome_v0 import (
        self_learning_provenance_eligibility_v1 as gate,
    )

    active = gate._scheduled_case.get()
    _require(
        binding.get() == (instrument, current["learning_digest"])
        and active is not None
        and active.surface == current["scope"]["surface"]
        and active.decision_ref == current["decision"]
        and active.provenance_digest == current["provenance"]
        and active.code_sha == current["scope"]["producer"]
        and active.config_hash == current["scope"]["config"],
        "PRIOR_ACTIVE_CASE",
    )
    token = binding.set((instrument, key))
    try:
        return _read_archived_research(*args)
    finally:
        binding.reset(token)


def _read_archived_research(root, sample, run, bound, result, ids, row, chain, job, cutoff, pinned):
    key = sample["learning_digest"]
    request = bound["request"]
    follow = result.get("follow_up") or {}
    archive = NativeResearchExecutionArchiveV1(_safe(run, "native-archive"))
    units = []
    packets = []
    for artifact, entry in zip(ids, chain["measurements"], strict=True):
        executed, measured = archive._read_packet(artifact)
        _require(
            measured["instrument_id"] == request["instrument_id"]
            and measured["strategy_id"] == request["strategy_id"]
            and _utc(job["market_start"]) == _utc(executed.evidence["time_horizon"]["start"])
            and measured["source_hashes"]["dataset_sha256"] == request["dataset_sha256"]
            and measured["experiment_id"] == entry["experiment_id"]
            and _utc(executed.evidence["time_horizon"]["end"])
            <= _utc(request["bars_known_at"])
            < _utc(row["completed_utc"])
            and executed.evidence["productive_apply_authorized"] is False,
            "PRIOR_NATIVE",
        )
        packets.append((executed, measured))
        units.append(executed.next_meta_input)
    from src.experiments.learning_research_chain_readback_v1 import read_research_evaluation

    # An archived admission proves only what was accepted then. Never set the
    # scheduled-case capability here, nor admit the old test surface again.
    verdict = read_research_evaluation(run, bound, result, ids)
    review = optimization_review(run, bound, result, packets, verdict)
    _require(
        digest_v1(chain["optimization_review"]) == digest_v1(review)
        and chain["productive_apply_authorized"] is False
        and chain["economic_acceptance_inferred"] is False
        and chain["follow_up_status"] == follow.get("status")
        and [m["parameters"] for m in chain["measurements"]]
        == [m["parameters"] for _, m in packets],
        "PRIOR_OPT_GVEF",
    )
    # Keep failed mechanism evidence in its own archive. It cannot authorize
    # another search. A negative economic result alone is research evidence.
    if not verdict or verdict["action"] != "SEARCH_ONCE":
        return None
    enriched, receipt = return_v1(
        EvaluationReceiptArchiveV1(run),
        archive,
        bound["scheduled_spread"],
        follow["decision"],
        verify=True,
    )
    _require(
        receipt == chain["spread_return"] == follow["spread_return"]
        and follow["decision"]["prior_artifact_ids"] == ids[:2]
        and _utc(receipt["times"]["measurement"]) <= _utc(row["completed_utc"]),
        "PRIOR_SPREAD",
    )
    units[:2] = enriched
    from src.experiments.scheduled_research_evaluation_v1 import (
        measured_panel,
        panel_failures,
        use_split_windows,
    )

    panel = measured_panel(packets, row["completed_utc"], windows=use_split_windows(job, row))
    _require(digest_v1(panel) == digest_v1(chain["research_panel"]), "PRIOR_PANEL")
    from src.experiments.scheduled_learning_cycle_v1 import optimization_return

    returned = optimization_return(sample, job, panel, review, row["completed_utc"])
    _require(
        digest_v1(returned) == digest_v1(chain["optimization_return"]), "PRIOR_OPTIMIZATION_RETURN"
    )
    failures = panel_failures(root, panel, verify=True)
    # A supplemental SL04 rejection has no SL07 parent. Keep it attached to
    # its measured panel for review, never splice it into the spread pair.
    panel_rejections = {
        eid: [f["failure_record_id"] for f in records]
        for eid, records in failures.items()
        if records
    }
    from src.experiments.scheduled_research_evaluation_v1 import read_late_reviews

    reviews = read_late_reviews(
        root,
        packets,
        chain,
        row["completed_utc"],
        cutoff,
        pinned["reviews"] if pinned is not None else None,
    )
    from src.experiments.scheduled_candidate_shadow_v1 import candidate_feedback, prior_return

    # Only the question can cross into this campaign. No new archive capability
    # and no raw Shadow data in the native search, even on a Paper predecessor.
    shadow, paired = prior_return(
        root,
        chain,
        packets,
        units,
        cutoff,
        (pinned.get("candidate_return") or False) if pinned is not None else None,
    )
    link = dict(
        candidate_return=shadow,
        reviews=reviews,
        case=sample["case"],
        learning_digest=key,
        chain=digest_v1(chain),
        completed=digest_v1(row),
        result_digest=row["result_digest"],
        optimization_digest=digest_v1(review),
        optimization_return=returned,
        gvef_receipt=verdict["system_receipt"],
        artifacts=ids,
        window=dict(units[0].time_horizon),
        gap=receipt["gap_id"],
    )
    # A legacy, already frozen within-tolerance answer had no dispatch receipt.
    # Preserve that exact readback. A new job must bind every dispatch below.
    if shadow is not None and (
        pinned is None or "candidate_feedback" in pinned or shadow["failure"] is not None
    ):
        link["candidate_feedback"] = candidate_feedback(shadow, paired, cutoff)
    if panel_rejections:
        link["panel_rejections"] = panel_rejections
    return link, units


def campaign(work, start, config_digest, pinned=None):
    """Use one result per non-overlapping historical window, never a later slot outcome."""
    sample = _sample(work)
    cutoff = min(_utc(sample["decision_at"]), _utc(start))
    # Path is relative to the A store. Discovery requires a published forward plan.
    # Reopen the original sources of questions even when their window had no weight.
    origins = [
        source for item in pinned or () for source in (item, *item.get("overlap_questions", ()))
    ]
    cases = (
        [r["case"] for r in origins]
        if pinned is not None
        else _candidates(work, sample, "core/forward.json")
    )
    from src.experiments.scheduled_learning_cycle_v1 import prior_market

    pinned_by_case = {item["case"]: item for item in origins}
    _require(len(pinned_by_case) == len(origins), "PINNED_CAMPAIGN")
    rows = []
    for path in cases:
        found = _prior(work, sample, path)
        if found is None:
            continue
        root, previous = found
        if _utc(previous["created_at"]) >= cutoff or not _safe(root, "chain.json").exists():
            continue
        item = _previous_research(
            root, previous, cutoff, config_digest, sample, pinned_by_case.get(path)
        )
        if item:
            expected = (
                (pinned_by_case[path].get("market_return") or False) if pinned is not None else None
            )
            item[0]["market_return"] = prior_market(root, cutoff, expected)
            rows.append(item)
    history, units = [], []
    for link, group in sorted(
        rows, key=lambda pair: (_utc(pair[0]["window"]["start"]), pair[0]["case"])
    ):
        if history and _utc(link["window"]["start"]) <= _utc(history[-1]["window"]["end"]):
            # Only top-level legacy jobs predate the separate receipt.
            _require(
                (link.get("candidate_return") is not None) == ("candidate_feedback" in link),
                "CANDIDATE_FEEDBACK_MISSING",
            )
            if "candidate_feedback" in link or link.get("panel_rejections"):
                # No extra unit, market weight or spread return. Preserve the separate receipt.
                keys = (
                    "case",
                    "window",
                    "chain",
                    "reviews",
                    "market_return",
                    "candidate_return",
                    "candidate_feedback",
                    "panel_rejections",
                )
                history[-1].setdefault("overlap_questions", []).append(
                    {key: link[key] for key in keys if key in link}
                )
            continue
        history.append(link)
        units.extend(group)
    _require(pinned is None or pinned == history, "PINNED_CAMPAIGN")
    return history, tuple(units)


def check_campaign(work, job, bound, result):
    history, units = campaign(work, job["market_start"], job["research_config"], job["history"])
    if "panel_windows" in job:
        _require(
            all(
                (link["candidate_return"] is not None) == ("candidate_feedback" in link)
                for link in history
            ),
            "CANDIDATE_FEEDBACK_MISSING",
        )
    feedback = result.get("campaign_meta_feedback")
    sources = []
    for unit in units:
        row = dict(
            experiment_id=unit.research_loop_record["selected_experiment_id"],
            result_sha256=unit.research_loop_record["integrity"]["content_sha256"],
        )
        if unit.late_gaps:
            row["late_gap_ids"] = [gap["reality_gap_record_id"] for gap in unit.late_gaps]
        sources.append(row)
    _require(
        bound.get("campaign_history", []) == sources
        and [r["learning_digest"] for r in history] == job["meta_digests"]
        and [r["gap"] for r in history if r["gap"]] == job["gap_returns"]
        and bool(units) == bool(feedback),
        "META_HISTORY",
    )
    if feedback:
        binding = feedback["meta_input_binding"]
        meta = binding["meta_learning_record"]
        _require(
            meta["created_at"] == bound["campaign_meta_at"] == job["campaign_meta"]
            and _utc(meta["created_at"]) < _utc(bound["request"]["times"]["baseline_search"])
            and sorted(r["experiment_id"] for r in sources)
            == sorted(r["experiment_id"] for r in binding["source_bindings"])
            and set(job["gap_returns"]) <= set(meta["input_lineage"]["reality_gap_record_ids"])
            and {f["failure_record_id"] for u in units for f in u.late_failures}
            <= set(meta["input_lineage"]["failure_record_ids"]),
            "CAMPAIGN_NOT_CONSUMED",
        )
    return units


def _proposal(search):
    proposed = [row for row in search["candidates"] if row["status"] == "PROPOSED"]
    _require(len(proposed) <= 1, "OPT_ATTEMPT_BUDGET")
    if not proposed:
        return None
    row = proposed[0]
    return dict(
        experiment_id=row["experiment_id"],
        parameters=dict(row["parameter_region"]),
        priority=row["search_priority_score"],
        matching_proposals=list(row["matched_meta_learning_proposal_ids"]),
    )


def optimization_review(run, bound, result, packets, verdict):
    return _optimization_review(run, bound, result, packets, verdict, historical=False)


def archived_optimization_review_v1(run, bound, result, packets, verdict):
    """Read-only comparison of the original routed searches before SL12 retained inputs."""
    revision = bound["identity"]["fields"]["git_sha"]
    _require(
        revision
        in {
            "4613879321274e225bcba18a06444edc737151d6",
            "e34039a59dd103eebd94be3963ad400326d7dfef",
            "e876eb0ac77b9371223e46152a2f76734e7daa9f",
        }
        and result["request_digest"] == digest_v1(bound)
        and result["authority"] == bound["authority"] == "NONE",
        "OPT_ARCHIVE",
    )
    return _optimization_review(run, bound, result, packets, verdict, historical=True)


def _optimization_review(run, bound, result, packets, verdict, *, historical):
    """Reconstruct bounded search choices without executing another experiment.

    Replay the actual choice and a no-Meta control. Experiment memory, previous
    failures, spread, costs, budget and seed are held fixed in both searches.
    """
    from src.experiments import offline_ddo_research_cycle_v1 as cycle
    from src.experiments.canonical_advanced_search_v1 import canonical_record_payload_v1
    from src.experiments.canonical_research_prepared_execution_v1 import decode_request_value_v1
    from src.experiments.canonical_optimization_universe_learning_input_v1 import (
        STATUS_ACCEPTED_OFFLINE_RESEARCH_INPUT,
    )
    from src.learning.deterministic_decision_outcome_v0.learning_evidence_record_v1 import (
        validate_learning_evidence_record_v1,
    )
    from src.meta.learning_loop.contract_safety_v1 import compute_content_sha256

    evidence = validate_learning_evidence_record_v1(bound["learning_evidence"])
    admission = bound["optimization_admission"]
    request = cycle.OfflineDdoResearchRequestV1.model_validate(bound["request"])
    identity = decode_request_value_v1(bound["identity"], ())
    _require(
        admission["result_digest"]
        == result["optimization_admission_digest"]
        == compute_content_sha256({k: v for k, v in admission.items() if k != "result_digest"})
        and admission["status"] == STATUS_ACCEPTED_OFFLINE_RESEARCH_INPUT
        and admission["reason"] == "OFFLINE_RESEARCH_INPUT_ONLY"
        and admission["learning_evidence_digest"]
        == request.learning_evidence_digest
        == evidence["content_hash"]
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
        is False
        and identity.parent_lineage_ref
        == "ddo-learning-evidence:sha256:" + evidence["content_hash"]
        and identity.dataset_digest == request.dataset_sha256,
        "OPT_INPUT",
    )
    _, first, later = cycle._searches(
        request, identity, cycle.canonical_robustness_policy_v1(), identity.strategy_params
    )
    follow = result.get("follow_up") or {}
    spread = follow.get("spread_return")
    steps = [
        (
            "FIRST",
            first,
            result["first_search"],
            result.get("campaign_meta_feedback"),
            result["first_artifact_id"],
        ),
        (
            "NEXT",
            later,
            result.get("next_search"),
            result.get("meta_feedback"),
            result.get("next_artifact_id"),
        ),
    ]
    if follow.get("search") is not None:
        _require(verdict and verdict["action"] == "SEARCH_ONCE" and spread, "OPT_FOLLOW_UP")
        steps.append(
            (
                "FOLLOW_UP",
                replace(later, created_at=spread["times"]["search"]),
                follow["search"],
                follow["meta_feedback"],
                follow["artifact_id"],
            )
        )

    failures = cycle.CanonicalFailureMemoryStoreV1(_safe(run, "failures"))
    gaps = cycle.CanonicalRealityGapStoreV1(_safe(run, "gaps"))
    used, rows, routes = {}, [], {}
    failure_ids, gap_ids = set(), set()
    for stage, template, search, feedback, artifact in steps:
        if search is None:
            _require(not feedback and artifact is None, "OPT_NO_SEARCH")
            continue
        if stage == "FOLLOW_UP":
            failure_ids.update(spread["failure_ids"])
            gap_ids.add(spread["gap_id"])
        base = replace(
            template,
            failure_records=tuple(failures.get(k) for k in sorted(failure_ids)),
            reality_gap_records=tuple(gaps.get(k) for k in sorted(gap_ids)),
        )

        def replay(spec):
            rebuilt = cycle.build_canonical_advanced_search_v1(
                spec, archived_experiment_artifacts=used or None
            )
            if historical:
                from src.experiments.double_play_meta_loops_v1 import archived_search_view_v1

                _require("search_inputs" not in search, "OPT_ARCHIVE_SCHEMA")
                return archived_search_view_v1(rebuilt, search)
            return canonical_record_payload_v1(rebuilt)

        control = replay(base)
        meta = feedback["meta_input_binding"]["meta_learning_record"] if feedback else None
        signals = meta["research_proposals"] if meta else []
        if feedback:
            _require(
                feedback["next_search_record"] == search
                and feedback["productive_apply_authorized"]
                is feedback["experiment_execution_performed"]
                is False
                and feedback["content_digest"]
                == compute_content_sha256(
                    {k: v for k, v in feedback.items() if k != "content_digest"}
                )
                and _utc(meta["created_at"]) <= _utc(template.created_at),
                "OPT_META_RECEIPT",
            )
            routes[stage] = feedback_routes.research_choice(feedback["meta_input_binding"], base)
            _require(
                digest_v1(routes[stage]) == digest_v1(result.get("scheduled_routes", {}).get(stage))
                and routes[stage]["proposal_ids"] == [p["proposal_id"] for p in signals],
                "CHOICE_READBACK",
            )
        actual = (
            replay(
                replace(
                    base,
                    meta_learning_signals=tuple(signals),
                    meta_learning_identity=meta["meta_learning_identity"],
                )
            )
            if signals
            else control
        )
        _require(digest_v1(actual) == digest_v1(search), "OPT_SEARCH_REPLAY")
        selected, neutral = _proposal(actual), _proposal(control)
        _require(bool(selected) == bool(artifact), "OPT_ARTIFACT")
        if selected:
            _require(len(used) < len(packets), "OPT_MEASUREMENT_MISSING")
            execution, measurement = packets[len(used)]
            unit = execution.next_meta_input
            loop = unit.research_loop_record
            eid = selected["experiment_id"]
            _require(
                eid not in used
                and eid == measurement["experiment_id"] == loop["selected_experiment_id"]
                and measurement["parameters"]
                == {**identity.strategy_params, **selected["parameters"]}
                and canonical_record_payload_v1(unit.search_record) == actual
                and _utc(actual["created_at"]) <= _utc(loop["created_at"]),
                "OPT_PARAMETERS_NOT_MEASURED",
            )
            used[eid] = artifact
            failure_ids.update(r["failure_record_id"] for r in loop["failure_records"])
            if loop["reality_gap_record"] is not None:
                gap_ids.add(loop["reality_gap_record"]["reality_gap_record_id"])
        rows.append(
            dict(
                stage=stage,
                feedback_route=routes[stage]["cycle"]["routing_result"] if feedback else None,
                meta_id=meta["meta_learning_identity"] if meta else None,
                proposals=[p["proposal_id"] for p in signals],
                actual=selected,
                without_meta=neutral,
                measured_artifact=artifact,
                selection_changed_by_meta=(selected or {}).get("experiment_id")
                != (neutral or {}).get("experiment_id")
                if meta
                else None,
            )
        )
    _require(len(used) == len(packets), "OPT_UNBOUND_MEASUREMENT")
    _require(digest_v1(result.get("scheduled_routes")) == digest_v1(routes), "CHOICE_UNBOUND")
    return dict(
        schema="scheduled_optimization_review.v1",
        admission=admission["result_digest"],
        learning_state=admission["source_learning_state_record_ref"],
        learning_digest=evidence["content_hash"],
        gvef=verdict,
        searches=rows,
        strategy=request.strategy_id,
        scope="OFFLINE_SELECTION_ONLY",
        improvement_proven=False,
        productive_apply_authorized=False,
        authority="NONE",
    )
