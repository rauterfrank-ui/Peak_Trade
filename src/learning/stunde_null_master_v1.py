"""Read back the two schedule generations before 12b. No poll, start, write or apply."""

import json
from datetime import datetime, timezone

import pandas as pd

from scripts.ops import run_scheduled_offline_research_v1 as history
from scripts.ops.scheduled_test_slots_v1 import journal
from src.evaluation.golden_vectors.integration import evaluation_receipt_v1 as receipts
from src.experiments import scheduled_candidate_shadow_v1 as shadow
from src.experiments import canonical_meta_learning_v1 as meta
from src.experiments.canonical_experiment_memory_store_v1 import CanonicalExperimentMemoryStoreV1
from src.experiments.canonical_failure_memory_store_v1 import CanonicalFailureMemoryStoreV1
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, read_v1
from src.experiments.double_play_comparison_lock_v1 import pin, read, sealed, stamp
from src.learning import stunde_null_candidate_v1 as candidate
from src.learning import stunde_null_candidate_return_v1 as returned
from src.learning import stunde_null_meta_a_v1 as roles
from src.learning import stunde_null_replies_v1 as replies
from src.learning import stunde_null_v1 as start

VERSION = "stunde_null_master.v1"
DAY = 86400
CRON = 16 * 3600 + 23 * 60


def _check(ok, reason):
    if not ok:
        raise ValueError("S4_MASTER_" + reason)


def _report(kind, **fields):
    # No combination of these partial witnesses certifies §22 or authorizes a transition.
    return sealed(
        dict(
            schema=VERSION,
            register=start.REGISTER,
            kind=kind,
            authority="NONE",
            productive_apply_authorized=False,
            master_cycle_verified=False,
            **fields,
        )
    )


def _source(data, revision):
    run = journal.Run.from_github(data, revision)
    _check(
        stamp(run.created)
        and run.created % DAY >= CRON
        and data["created_at"]
        == datetime.fromtimestamp(run.created, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "CLOCK",
    )
    return run


def _experiments(output, ids, result, bars, known):
    archive = history.NativeResearchExecutionArchiveV1(output / "archive")
    found = {}
    records = []
    for key, name in zip(ids, ("first", "next", "follow_up"), strict=True):
        ev = archive.get(key).evidence
        loop = ev["research_loop_record"]
        horizon = ev["time_horizon"]
        lineage = ev["search_record"]["input_lineage"]
        when = pd.Timestamp(ev["created_at"])
        eid = ev["experiment_id"]
        _check(
            ev["declared_evidence_source_class"] == result["source_class"]
            and ev["productive_apply_authorized"] is False
            and loop["research_loop_has_runtime_authority"] is False
            and loop["promotion_authority"] == "NONE"
            and pin(eid)
            and eid not in found
            and eid == loop["selected_experiment_id"]
            and result[name + "_hypothesis"]
            == ev["hypothesis_id"]
            == loop["selected_hypothesis_id"]
            and pd.Timestamp(horizon["start"]) == bars.index[0]
            and pd.Timestamp(horizon["end"]) == bars.index[-1]
            and known <= when
            and lineage.get("archived_experiment_artifacts", {}) == found,
            "EXPERIMENT",
        )
        if name == "next":
            _check(result["feedback"]["next_search_record"] == ev["search_record"], "SEARCH")
        known = when
        found[eid] = key
        records.append(
            dict(
                artifact=key,
                experiment=eid,
                hypothesis=ev["hypothesis_id"],
                known_ns=when.value,
                robustness=loop["robustness_evidence"]["aggregate_status"],
                comparison=loop["comparison_result"]["comparison_identity"],
                failures=len(loop["failure_records"]),
                gap_recorded=loop["reality_gap_record"] is not None,
                loop=loop["overall_status"],
            )
        )
    return records


def _memory(output, result, records):
    """Distinguish an archived failure read by a search from an effective Meta proposal."""
    memory = CanonicalExperimentMemoryStoreV1(output / "memory")
    failures = CanonicalFailureMemoryStoreV1(output / "failures")
    archive = history.NativeResearchExecutionArchiveV1(output / "archive")
    produced = set()
    for rec in records:
        ev = archive.get(rec["artifact"]).evidence
        loop = ev["research_loop_record"]
        eid = rec["experiment"]
        stored = memory.get(eid)
        read_ids = ev["search_record"]["input_lineage"]["failure_record_ids"]
        _check(
            stored["integrity"] == loop["experiment_record"]["integrity"]
            and len(read_ids) == len(set(read_ids))
            and produced.issubset(read_ids),
            "MEMORY",
        )
        rec["failures_read"] = list(read_ids)
        rec["failures_bound"] = []
        for item in loop["failure_records"]:
            key = item["failure_record_id"]
            failure = failures.get(key)
            _check(
                failure["integrity"] == item["integrity"]
                and failure["experiment_id"] == eid
                and failure["failure_memory_has_runtime_authority"] is False
                and key not in produced
                and key not in read_ids,
                "FAILURE",
            )
            rec["failures_bound"].append(key)
            produced.add(key)
    fb = result["feedback"]
    value = fb["meta_input_binding"]["meta_learning_record"]
    status = "REPLAYED" if "analysis_inputs" in value else "NEUTRAL_ARCHIVE"
    try:
        meta.validate_canonical_meta_learning_v1(value)
    except meta.MetaLearningValidationError as exc:
        # Keep the denial visible on old days. No fallback to a permissive validator.
        if (
            "analysis_inputs" in value
            or str(exc) != "historical meta evidence requires original inputs"
        ):
            raise
        status = "BLOCKED_HISTORICAL_INPUTS"
    consumed = fb["next_search_record"]["input_lineage"]["meta_learning_identity"]
    proposals = value["research_proposals"]
    _check(consumed == (value["meta_learning_identity"] if proposals else None), "META_CONSUMER")
    return dict(
        status=status,
        record=value["meta_learning_identity"],
        proposals=len(proposals),
        archived_search_input=consumed,
    )


def _evaluation(output, result, records):
    """Reopen both receipts and their retained numeric originals, without using old host paths."""
    ev = result["evaluation"]
    store = receipts.EvaluationReceiptArchiveV1(output / "evaluation/evidence")
    system = store.get_v1("system", ev["receipt_id"])
    domain = store.get_v1("domain", ev["domain_receipt_id"])
    numeric = domain["numeric_evidence"]
    _check(
        system["plan_id"] == domain["plan_id"]
        and system["domains"]["self_learning"]
        == dict(receipt_id=ev["domain_receipt_id"], status=domain["status"])
        and system["mechanism_status"] == ev["mechanism_status"] == domain["status"] == "PASS"
        and system["economic_quality"]["status"] == ev["economic_status"]
        and system["productive_apply_authorized"] is False
        and len(numeric) == 2
        and {(p["original_artifact_id"], p["experiment_id"]) for p in numeric}
        == {(r["artifact"], r["experiment"]) for r in records[:2]},
        "GVEF",
    )
    for p in numeric:
        receipts.validate_numeric_packet_v1(store, p)
    return dict(
        plan=system["plan_id"],
        scope=system["claim_scope"],
        source_authenticated=system["source_authenticated"],
        full_system_accepted=system["full_system_accepted"],
    )


def previous_day(data, output, *, evidence, trusted, previous=None):
    """Cold check of the archived three-search path, including the actual Meta sources."""
    ref = read(evidence, trusted)
    run = _source(ref["github"], ref["revision"])
    manifest, bars = history.read_delivery(data, str(run.id), run.sha)
    result = read_v1(output / "result.json")
    kind = ref["source_class"]
    _check(
        kind in ("TEST_ONLY_SYNTHETIC", "DECLARED_OFFLINE_DATA")
        and ref["github"]["display_title"] == "Scheduled independent offline research"
        and pin(ref["result"])
        and digest_v1(result) == ref["result"]
        and manifest["run_created_at"] == ref["github"]["created_at"]
        and result["authority"] == "NONE"
        and result["instrument"] == history.INSTRUMENT
        and result["source_run_id"] == str(run.id)
        and result["source_class"] == kind
        and result["source_digest"] == digest_v1(manifest)
        and result["window_end"] == manifest["end"]
        and len(bars) == 1440,
        "DAY",
    )
    known = pd.Timestamp(manifest["run_created_at"])
    for page in manifest["pages"]:
        _check(
            pd.Timestamp(manifest["run_created_at"])
            <= pd.Timestamp(page["requested"])
            <= pd.Timestamp(page["received"]),
            "KNOWLEDGE",
        )
        known = max(known, pd.Timestamp(page["received"]))
    config = json.loads(
        (history.ROOT / "config/research/github_scheduled_offline_research_v1.json").read_bytes()
    )
    prior = ref["previous"]
    if previous is not None:
        _check(
            pin(prior["result"])
            and digest_v1(read_v1(previous / "result.json")) == prior["result"]
            and prior["run"] != str(run.id),
            "PREVIOUS",
        )
    else:
        _check(prior is None, "PREVIOUS")
    campaign, inputs, _ = history.load_history(
        previous, prior["run"] if prior else None, manifest["start"], kind, config
    )
    old = [unit.research_loop_record["selected_experiment_id"] for unit in inputs.values()]
    _check(
        result["campaign"] == campaign
        and result["prior_experiments_read"] == old
        and result["previous_run_id"] == (prior["run"] if inputs else None)
        and result["archived_predecessor_run_id"]
        == (prior["run"] if prior and not inputs else None),
        "CAMPAIGN",
    )
    ids = result["history_ids"][-3:]
    _check(
        len(ids) == 3
        and ids[:2] == [result["first_artifact_id"], result["next_artifact_id"]]
        and result["history_ids"] == (list(inputs) + ids)[-12:]
        and all(pin(k) for k in result["history_ids"])
        and len(set(list(inputs) + ids)) == len(inputs) + 3
        and result["evaluation"]["mechanism_status"] == "PASS"
        and result["search_status"] == result["follow_up_status"] == "EXECUTED_AND_ARCHIVED",
        "ARCHIVE",
    )
    records = _experiments(output, ids, result, bars, known)
    # A prior run number alone is insufficient. Verify the selected experiments and
    # their comparison/observation bindings inside the feedback used by search two.
    bindings = result["feedback"]["meta_input_binding"]["source_bindings"]
    archive = history.NativeResearchExecutionArchiveV1(output / "archive")
    sources = {item["experiment_id"]: item for item in bindings}
    _check(len(sources) == len(bindings) == len(inputs) + 1 and len(set(old)) == len(old), "META")
    for key in [*inputs, ids[0]]:
        ev = (
            archive.get(key).evidence
            if key in result["history_ids"]
            else history.NativeResearchExecutionArchiveV1(previous / "archive").get(key).evidence
        )
        loop = ev["research_loop_record"]
        b = sources.get(ev["experiment_id"])
        _check(
            b
            and b["research_loop_content_sha256"] == ev["loop_content_sha256"]
            and b["search_content_sha256"] == ev["search_content_sha256"]
            and b["comparison_identity"] == loop["comparison_result"]["comparison_identity"]
            and b["observation_binding"] == loop["observation_binding"]
            and (key == ids[0] or pd.Timestamp(ev["created_at"]).value < records[0]["known_ns"]),
            "META_SOURCE",
        )
    return _report(
        "PREVIOUS_UTC_DAY",
        evidence=trusted,
        run=run.identity(),
        source_class=kind,
        first_close_ns=bars.index[0].value,
        last_close_ns=bars.index[-1].value,
        known_ns=known.value,
        meta=_memory(output, result, records),
        gvef=_evaluation(output, result, records),
        experiments=records,
        prior=old,
        evaluation=result["evaluation"],
    )


def schedule(evidence, *, trusted, calendar_pin, baseline):
    """Rebuild 01a from a pre-existing mandate and a separate observed snapshot."""
    data = read(evidence, trusted)
    _check(
        data["slots_paused"] is False
        and data["learning_paused"] is False
        and data["veto"] is False,
        "STOP",
    )
    calendar = data["calendar"]
    plan = read(calendar, calendar_pin)
    (term,) = [t for t in plan["terms"] if t["id"] == data["term"]]
    run = _source(data["listed"], term["revision"])
    _check(
        _source(data["fetched"], term["revision"]) == run
        and data["listed"]["display_title"]
        == data["fetched"]["display_title"]
        == journal.FIVE_SLOT_TITLE
        and term["mode"] == "schedule"
        and term["duty"] == "REQUIRED"
        and term["due"] == run.created // DAY * DAY + CRON
        and sorted(plan["slots"]) == sorted(journal.SURFACES),
        "SCHEDULE",
    )
    delivery = start.reconcile(
        calendar,
        data["observations"],
        trusted_calendar=calendar_pin,
        trusted_observations=data["observations"]["sha256"],
        baseline=baseline,
    )
    body = delivery["body"]
    rows = [r for r in body["rows"] if r["term"] == term["id"]]
    _check(
        len(rows) == 5
        and all(r["source"] and start._source(r["source"]) == run for r in rows)
        and not any(r["run"] == run.id for r in body["unmatched_receipts"])
        and all(r["receipt"] is None or r["receipt"]["attempt"] == run.attempt for r in rows),
        "RUN",
    )
    return run, delivery


def _progress(work, duty, prefix):
    base = shadow._safe(work, "candidate-shadow")
    if duty["status"] != "REGISTERED":
        _check(prefix == [] and not (base.exists() and any(base.iterdir())), "ORPHAN")
        return dict(status=duty["status"], register_before_ns=duty["limit_ns"])
    plan = read_v1(shadow._safe(base, "plan.json"))
    _check(digest_v1(plan) == duty["plan"], "PLAN")
    now = shadow._utc(shadow._clock())
    pins, _ = shadow.minute_prefix(base, plan, now)
    _check(pins == prefix, "PREFIX")
    marker = shadow._safe(base, "delivery.json")
    if marker.exists() or pins:
        _check(
            marker.exists()
            and read_v1(marker)
            == dict(
                schema=returned.VERSION,
                registration=digest_v1(duty),
                plan=duty["plan"],
                authority="NONE",
            ),
            "DELIVERY",
        )
    first = shadow._utc(plan["first_close"])
    due = first + len(pins) * shadow.MINUTE
    finish = first + plan["count"] * shadow.MINUTE
    expired = shadow._expiry(base, plan, pins, now)
    if len(pins) < plan["count"]:
        _check(
            not any(
                shadow._safe(base, f).exists()
                for f in ("tape.json", "ready.json", "measurement.json")
            ),
            "EARLY",
        )
        status = "EXPIRED" if expired else "WAIT_CLOSE" if now < due else "ORIGINAL_MINUTE_DUE"
        return dict(
            status=status,
            close_ns=due.value,
            before_ns=(due + shadow.MINUTE).value,
            evaluate_ns=finish.value,
        )
    # The independent 09b reader owns finalization and verification of the native archive.
    tape = shadow._safe(base, "tape.json")
    if tape.exists():
        _check(read_v1(tape) == dict(plan=duty["plan"], tape=digest_v1(pins)), "TAPE")
    else:
        _check(
            not any(shadow._safe(base, f).exists() for f in ("measurement.json", "ready.json")),
            "TAPE",
        )
        return dict(status="CONFIRM_TAPE", evaluate_ns=finish.value)
    return dict(
        status="WAIT_SETTLEMENT" if now < finish else "VERIFY_09B", evaluate_ns=finish.value
    )


def next_window(
    work, packet, chain, request, *, evidence, trusted, calendar_pin, baseline, bundle_pin, prefix
):
    """Trace one scheduled research question to its next due receipt without making it."""
    run, delivery = schedule(
        evidence, trusted=trusted, calendar_pin=calendar_pin, baseline=baseline
    )
    data = read(evidence, trusted)
    plan = data["questions"]
    replies_seen = data["answers"]
    parent = replies.review(
        delivery,
        plan,
        replies_seen,
        delivery_pin=delivery["sha256"],
        questions_pin=plan["sha256"],
        observations_pin=replies_seen["sha256"],
    )
    _check(parent == request["answers"], "01B")
    duty = candidate.inspect(run, work, packet, chain, **request)
    q = parent["body"]["cases"][duty["question"]]["trigger"]
    (row,) = [
        r
        for r in delivery["body"]["rows"]
        if r["term"] == data["term"] and r["slot"] == duty["slot"]
    ]
    _check(
        row["obligation"] == q["obligation"] and run.created * replies.NS <= q["start_ns"], "ORIGIN"
    )
    b = packet["binding"]
    bundle = data["bundle"]
    scope = dict(
        native=b["native"],
        instrument=b["instrument"],
        slot=b["slot"],
        surface=b["surface"],
        git_sha=run.sha,
    )
    views = roles._roles(bundle, bundle_pin, run, scope, q["start_ns"])
    _check(
        bundle["body"]["mode"] == "LEARNING"
        and run.created * replies.NS <= bundle["body"]["shared"]["body"]["known_ns"]
        and views == request["study"]["body"]["parent"]["roles"],
        "ROLES",
    )
    return _report(
        "SCHEDULED_QUESTION",
        evidence=trusted,
        run=run.identity(),
        attempt=run.attempt,
        due=row["due"],
        received_before=row["deadline"],
        session_seconds=journal.DURATION,
        obligation=row["obligation"],
        delivery=delivery["sha256"],
        answers=parent["sha256"],
        bundle=bundle_pin,
        duty=duty,
        prefix=prefix,
        window=_progress(work, duty, prefix),
    )


def feedback(work, chain, search, *, window, window_pin, search_pin):
    """Cold 09b readback after settlement. No credit for proposing the next experiment."""
    body = read(window, window_pin)
    _check(
        body["schema"] == VERSION
        and body["kind"] == "SCHEDULED_QUESTION"
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and body["productive_apply_authorized"] is body["master_cycle_verified"] is False
        and body["window"]["status"] == "VERIFY_09B",
        "SETTLEMENT",
    )
    duty = body["duty"]
    base = shadow._safe(work, "candidate-shadow")
    plan = read_v1(shadow._safe(base, "plan.json"))
    ready = read_v1(shadow._safe(base, "ready.json"))
    b = read_v1(shadow._safe(work.parent, "admitted.json"))
    _check(
        duty["status"] == "REGISTERED"
        and digest_v1(plan) == duty["plan"] == ready["plan"]
        and duty["experiment"] == ready["experiment"]
        and duty["native"] == plan["native"]
        and chain["source"]["admission"] == digest_v1(b)
        and chain["source"]["run"] == body["run"] == b["binding"]["run"]
        and chain["source"]["slot"] == duty["slot"] == b["binding"]["slot"]
        and _progress(work, duty, body["prefix"]) == body["window"]
        and body["window"]["evaluate_ns"]
        <= candidate._ns(ready["known"])
        < candidate._ns(search.created_at),
        "RETURN",
    )
    # Rebuild the native packets, gap, conditional SL03 memory and the actual SL10 reader.
    proposal = returned.reopen(work, chain, search, trusted=search_pin)
    question = proposal["body"]["hypothesis"]
    _check(
        question["original"] == duty["experiment"]
        and question["native"] == duty["native"]
        and question["requires_new_window"] is True,
        "HYPOTHESIS",
    )
    return _report(
        "NEXT_RESEARCH_QUESTION",
        window=window_pin,
        search=search_pin,
        receipt=digest_v1(ready),
        proposal=proposal,
        registered=False,
        measured=False,
    )


# References name the question being checked, never a successful runtime handoff.
PURPOSES = {
    "SYSTEM-E32": "schedule",
    "FRAGE-R06": "registration",
    "FRAGE-R07": "measurement",
    "FRAGE-R08": "feedback",
    "FG-26-OPT": "campaign",
}


def project(raw, report, *, report_pin):
    body = read(report, report_pin)
    _check(
        body["schema"] == VERSION
        and body["register"] == start.REGISTER
        and body["authority"] == "NONE"
        and body["master_cycle_verified"] is False
        and set(body["evidence"]) == set(PURPOSES.values())
        and all(pin(v) for v in body["evidence"].values())
        and len(set(body["evidence"].values())) == len(PURPOSES),
        "REPORT",
    )
    return {
        key: dict(row, purpose=PURPOSES.get(key), check=body["evidence"].get(PURPOSES.get(key)))
        for key, row in start.routes(raw).items()
    }
