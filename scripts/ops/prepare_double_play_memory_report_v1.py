"""Audit an externally sealed Step 11 plan and its Step 09 history. JSON stdout only."""

import argparse
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from time import time_ns

from scripts.ops.prepare_double_play_reopening_v1 import _read
from src.evaluation.golden_vectors.integration.evaluation_receipt_v1 import (
    EvaluationReceiptArchiveV1,
    binding_digest_v1,
)
from src.experiments import double_play_memory_report_v1 as report
from src.experiments import scheduled_spread_gap_v1 as spread
from src.experiments.canonical_advanced_search_v1 import validate_canonical_advanced_search_v1
from src.experiments.canonical_experiment_memory_store_v1 import CanonicalExperimentMemoryStoreV1
from src.experiments.canonical_meta_learning_v1 import validate_canonical_meta_learning_v1
from src.experiments.canonical_native_research_session_v1 import NativeResearchExecutionArchiveV1
from src.experiments.canonical_research_prepared_execution_v1 import read_v1, digest_v1 as digest
from src.experiments.double_play_memory_report_v1 import require
from src.experiments.scheduled_core_learning_v1 import read_core_observation
from src.experiments.scheduled_learning_continuation_v1 import archived_optimization_review_v1

ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=None)
def source_digest(revision):
    """Apply the historical GVEF path/bytes rule to Git objects, without a checkout."""
    require(re.fullmatch("[a-f0-9]{40}", revision), "REVISION")
    raw = subprocess.check_output(["git", "ls-tree", "-rz", revision, "--", "src"], cwd=ROOT)
    files = {}
    for entry in raw.split(b"\0"):
        if entry.endswith(b".py"):
            head, name = entry.split(b"\t", 1)
            mode, kind, oid = head.split()
            require(kind == b"blob" and mode.startswith(b"100"), "GIT_FILE")
            files[Path(name.decode())] = oid
    checksum = sha256()
    require(files, "NO_SOURCES")
    with subprocess.Popen(
        ["git", "cat-file", "--batch"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as git:
        for path, oid in sorted(files.items()):
            git.stdin.write(oid + b"\n")
            git.stdin.flush()
            key, kind, size = git.stdout.readline().split()
            require(key == oid and kind == b"blob", "GIT_OBJECT")
            checksum.update(str(path).encode())
            checksum.update(git.stdout.read(int(size)))
            require(git.stdout.read(1) == b"\n", "GIT_BYTES")
        git.stdin.close()
        require(git.wait() == 0, "GIT_READ")
    return checksum.hexdigest()


def _archived_verdict(run, bound, chain, ids):
    # The current evaluator requires today's source tree. Read only the historical addresses.
    ev = chain["evaluation"]
    arc = EvaluationReceiptArchiveV1(run / "gvef/evidence")
    system = arc.get_v1("system", ev["receipt_id"])
    domain = arc.get_v1("domain", ev["domain_receipt_id"])
    revision = bound["identity"]["fields"]["git_sha"]
    require(
        system["plan"]["source_tree_digest"]
        == bound["source_tree_digest"]
        == source_digest(revision)
        and system["plan"]["change_id"] == "offline-ddo-research:" + digest(bound)
        and system["plan_id"] == domain["plan_id"] == binding_digest_v1("plan.v1", system["plan"])
        and system["domains"]["self_learning"]["receipt_id"] == ev["domain_receipt_id"]
        and [row["original_artifact_id"] for row in domain["numeric_evidence"]] == ids[:2]
        and system["productive_apply_authorized"] is False
        and ev["mechanism_status"] == system["mechanism_status"] == domain["status"] == "PASS"
        and ev["economic_status"] == system["economic_quality"]["status"] == "BLOCKED",
        "HISTORICAL_GVEF",
    )
    return dict(
        revision=revision,
        source_tree=bound["source_tree_digest"],
        evaluation=ev,
        plan=system["plan_id"],
        scope="ARCHIVED_ONLY",
    )


def _trial(trials, memory, region, artifact, **details):
    row = {k: memory[k] for k in ("hypothesis_id", "hypothesis_fingerprint", "strategy_family")}
    report.register(
        trials,
        memory["experiment_id"],
        dict(**row, record=memory, region=region, artifact=artifact, **details),
    )


def _sources(session, link):
    ref = link["research"]
    state = Path.home() / ".local/state/peak_trade"
    regular = state / "scheduled-learning-v1" / session / ref["case"]
    recovered = (
        state / "scheduled-paper5-recovery-v1" / session.split("-")[1] / session / ref["case"]
    )
    work = {"historical-recovery": recovered, "regular": regular}[ref["origin"]]
    core = (recovered if session.endswith("-s5") else regular) / "research/core"
    require(
        str(work) == ref["path"]
        and str(core) == ref["core"]
        and all(p.resolve() == p and p.is_relative_to(state) for p in (work, regular, core)),
        "SOURCE_PATH",
    )
    admitted = read_v1(regular / "admitted.json")
    b = admitted["binding"]
    require(
        admitted == read_v1(work / "admitted.json")
        and admitted["authority"] == "NONE"
        and b["decision"] == ref["entry"]
        and b["session"] == session
        and b["review_key"] == ref["case"]
        and b["source_digest"] == ref["source"]
        and b["measurement"]["episode"] == link["episode"]
        and b["measurement"]["closing_decision"] == link["decision"],
        "EPISODE",
    )
    if core.parent.parent == recovered:
        receipt = read_v1(recovered / "receipt.json")
        require(
            receipt["case"] == ref["case"]
            and receipt["learning_digest"] == ref["parent"]
            and receipt["core"] == ref["assessment"],
            "RECOVERY",
        )
    return work / "research", core, admitted


def _records(session, link, trials, events):
    ref = link["research"]
    work, core, admitted = _sources(session, link)
    parent = ref["parent"]
    run = work / "offline-ddo-research" / parent
    require(run.resolve() == run and re.fullmatch("[0-9a-f]{64}", parent), "RUN_PATH")
    chain = read_v1(work / "chain.json")
    bound = read_v1(run / "request.json")
    result = read_v1(run / "result.json")
    done = read_v1(work / "completed" / (parent + ".json"))
    ids = [m["artifact_id"] for m in chain["measurements"]]
    require(
        digest(chain) == ref["chain"]
        and chain["source"]["admission"] == digest(admitted)
        and chain["decision_event_ref"] == ref["entry"]
        and chain["source"]["session"] == session
        and chain["authority"] == "NONE"
        and chain["productive_apply_authorized"] is False
        and chain["learning_digest"] == result["learning_evidence_digest"] == parent
        and bound["learning_evidence"] == admitted["learning_evidence"]
        and bound["optimization_admission"] == admitted["optimization_admission"]
        and digest(bound) == ref["request"] == result["request_digest"]
        and digest(result) == ref["result"] == done["result_digest"]
        and ids == done["artifacts"]
        and chain["evaluation"] == result["evaluation"] == ref["gvef"],
        "ARCHIVE",
    )
    supplemental = core.parent != work
    require(
        (supplemental and "core_observation" not in chain and "core_observation" not in done)
        or (
            not supplemental
            and chain["core_observation"] == done["core_observation"] == ref["assessment"]
        ),
        "CORE_LINK",
    )
    intake = read_core_observation(
        core.parent, ref["assessment"], bound["learning_evidence"], digest(admitted)
    )
    core_record = report.experiments.canonical_record_payload(
        CanonicalExperimentMemoryStoreV1(core).get(intake["experiment_id"])
    )
    require(core_record["artifacts"][0]["digest"] == ref["observation"], "CORE_ARTIFACT")
    _trial(trials, core_record, {}, ref["observation"])
    require(
        intake["status"] == "INSUFFICIENT_EVIDENCE" and intake["action"] == "HOLD", "CORE_VERDICT"
    )
    report.event(
        events,
        parent=intake["experiment_id"],
        source=ref["assessment"]["intake_digest"],
        kind="DEFERRED",
        gate=intake["owner"],
        reason=intake["direction_status"],
        at=core_record["created_at"],
        regime="unstratified",
        region=dict(scope="original_core_direction"),
        cost_sensitivity=None,
        instability=None,
        evidence=dict(
            assessment=ref["assessment"],
            missing_stages=intake["missing_stages"],
            missing_regimes=intake["missing_regime_families"],
            evaluation_as_of=intake["evaluation_as_of"],
        ),
    )
    verdict = _archived_verdict(run, bound, chain, ids)
    archive = NativeResearchExecutionArchiveV1(run / "native-archive")
    store = CanonicalExperimentMemoryStoreV1(run / "experiments")
    packets = []
    for m in chain["measurements"]:
        eid = m["experiment_id"]
        record = report.experiments.canonical_record_payload(store.get(eid))
        execution, measurement = archive._read_packet(m["artifact_id"])
        packets.append((execution, measurement))
        loop = execution.next_meta_input.research_loop_record
        require(
            record == report.experiments.canonical_record_payload(loop["experiment_record"])
            and loop["selected_experiment_id"] == measurement["experiment_id"] == eid
            and measurement["parameters"] == m["parameters"]
            and loop["overall_status"] == m["research_loop_status"],
            "MEASUREMENT",
        )
        _trial(
            trials,
            record,
            m["parameters"],
            m["artifact_id"],
            regime=loop["robustness_evidence"]["regime"],
            loop_status=loop["overall_status"],
            search_space=next(
                c["search_space_id"]
                for c in execution.next_meta_input.search_record["candidates"]
                if c["experiment_id"] == eid
            ),
        )
    follow = result["follow_up"]
    decision = follow["decision"]
    require(
        decision == read_v1(run / "follow-up-decisions" / (ref["gvef"]["receipt_id"] + ".json"))
        and decision["evaluation"] == ref["gvef"]
        and decision["prior_artifact_ids"] == ids[:2]
        and decision["authority"] == "NONE"
        and follow["artifact_id"] == ids[2]
        and follow["status"] == chain["follow_up_status"] == ref["follow"] == "MEASURED",
        "FOLLOW_UP",
    )
    if supplemental:
        require("optimization_review" not in chain and "scheduled_routes" not in result, "LEGACY")
        verdict["opt"] = "ARCHIVED_WITHOUT_ROUTE"
    else:
        original = chain["optimization_review"]["gvef"]
        require(
            original["system_receipt"] == ref["gvef"]["receipt_id"]
            and original["domain_receipt"] == ref["gvef"]["domain_receipt_id"]
            and original["plan_id"] == verdict["plan"]
            and original["action"] == decision["action"]
            and digest(archived_optimization_review_v1(run, bound, result, packets, original))
            == digest(chain["optimization_review"]),
            "OPT_REPLAY",
        )
        verdict["opt"] = "SEARCH_REPLAYED"
    history, saved = spread.return_v1(
        EvaluationReceiptArchiveV1(run), archive, bound["scheduled_spread"], decision, verify=True
    )
    require(saved == follow["spread_return"] == chain["spread_return"], "SPREAD")
    return chain, follow, verdict, history[-1]


def _follow(chain, follow, unit, trials, failed, events):
    sr = follow["spread_return"]
    search = follow["search"]
    feedback = follow["meta_feedback"]
    meta = feedback["meta_input_binding"]["meta_learning_record"]
    validate_canonical_advanced_search_v1(search)
    validate_canonical_meta_learning_v1(meta)
    first, second, third = chain["measurements"]
    ids = [m["experiment_id"] for m in (first, second, third)]
    prior = {m["experiment_id"]: m["artifact_id"] for m in (first, second)}
    rows = {r["experiment_id"]: r for r in search["candidates"]}
    require(
        len(rows) == len(ids) == len(search["candidates"])
        and set(rows) == set(ids)
        and feedback["next_search_record"] == search
        and feedback["productive_apply_authorized"] is False
        and search["input_lineage"]["archived_experiment_artifacts"] == prior
        and search["created_at"] == sr["times"]["search"]
        and meta["created_at"] == sr["times"]["meta"]
        and trials[ids[2]]["record"]["created_at"] == sr["times"]["measurement"]
        and sr["artifact"] == second["artifact_id"],
        "SEARCH_HANDOFF",
    )
    for obj in (meta, search):
        require(
            obj["input_lineage"]["failure_record_ids"] == sr["failure_ids"]
            and obj["input_lineage"]["reality_gap_record_ids"] == [sr["gap_id"]],
            "META_LINK",
        )
    records = [report.failures.canonical_record_payload(r) for r in unit.late_failures]
    require([r["failure_record_id"] for r in records] == sr["failure_ids"], "FAILURE_LIST")
    for row in records:
        report.join_failure(trials[ids[1]]["record"], row)
        require(
            row["created_at"] == sr["received"]
            and row["parameter_region"] == second["parameters"]
            and row["failure_class"] == sr["disposition"],
            "FAILURE_BINDING",
        )
        report.register(failed, row["failure_record_id"], row)
    choices = []
    for eid in ids:
        trial = trials[eid]
        mem = trial["record"]
        candidate = rows[eid]
        require(
            all(
                mem[k] == candidate[k]
                for k in (
                    "hypothesis_id",
                    "hypothesis_fingerprint",
                    "experiment_identity",
                    "strategy_family",
                )
            )
            and candidate["search_space_id"] == trial["search_space"]
            and candidate["parameter_region"] == trial["region"],
            "CANDIDATE",
        )
        check = report.lookup(
            records, fingerprint=mem["hypothesis_fingerprint"], region=trial["region"]
        )
        duplicate = check["assessment"]["detected"]
        expected = (
            "REJECTED_DUPLICATE_WITHOUT_RETEST"
            if duplicate
            else ("ALREADY_MEASURED" if eid in prior else "PROPOSED")
        )
        require(
            check["assessment"] == candidate["duplicate_assessment"]
            and candidate["status"] == expected
            and (expected == "PROPOSED") == (eid == ids[2])
            and (
                eid not in prior
                or spread.quote.utc(mem["created_at"]) < spread.quote.utc(search["created_at"])
            ),
            "OPT_DECISION",
        )
        choices.append(
            dict(experiment_id=eid, reason=candidate["reason"], status=expected, duplicate=check)
        )
        common = dict(
            parent=eid,
            regime=trial["regime"],
            region=trial["region"],
            cost_sensitivity=None,
            instability=None,
        )
        if eid in prior:
            report.event(
                events,
                **common,
                source=search["integrity"]["content_sha256"],
                kind="DUPLICATE_REQUEST" if duplicate else "ARCHIVED_REQUEST",
                gate="OPT_FOLLOW_UP",
                reason=expected,
                at=search["created_at"],
                evidence=choices[-1],
            )
        if trial["loop_status"] == "LOOP_INCOMPLETE":
            report.event(
                events,
                **common,
                source=trial["artifact"],
                kind="INCOMPLETE",
                gate="RESEARCH_LOOP",
                reason="LOOP_INCOMPLETE",
                at=mem["created_at"],
                evidence=dict(artifact=trial["artifact"]),
            )
    return dict(
        choices=choices,
        spread=sr,
        delta_bps=sr["observed_bps"] - sr["expected_bps"],
        meta=meta["meta_learning_identity"],
        search=search["integrity"]["content_sha256"],
    )


def _diagnostic_events(events, link, pair, stamp):
    decision = link["decision"]
    split = pair["split"]
    evidence = dict(
        session=split["session"],
        decision=decision,
        episode=link["episode"],
        clock="PLAN_REGISTRATION",
        original_fill_seconds=link["booking"],
    )
    fields = dict(
        parent=pair["review_ref"],
        regime="unstratified",
        region={k: a["parameters"]["policy"] for k, a in pair["arms"].items()},
        at=stamp,
        cost_sensitivity=None,
        instability=None,
    )
    excluded = {r["decision"]: r["reason"] for r in split["excluded"]}
    if decision in excluded:
        reason = excluded[decision]
        report.event(
            events,
            **fields,
            source=decision,
            kind={"EXIT_VETO": "EXIT_VETO", "PRIOR_VETO_REQUIRES_NEW_PATH": "DEPENDENT"}[reason],
            gate="COMMON_EXIT",
            reason=reason,
            evidence=evidence,
        )
    for horizon, window in link["windows"].items():
        if window["status"] != "MEASURED":
            report.event(
                events,
                **fields,
                source=window["id"],
                kind="DATA_GAP",
                gate="HISTORICAL_WINDOW",
                reason=window["status"],
                evidence=dict(
                    **evidence,
                    horizon_seconds=int(horizon),
                    common_exit=decision in split["development"],
                ),
            )


def prepare(plan_path, archive_path, trusted_seal, started):
    require(
        plan_path.parent.resolve() == archive_path.parent.resolve()
        and not plan_path.is_symlink()
        and not archive_path.is_symlink(),
        "INPUT_PATH",
    )
    raw = plan_path.read_bytes()
    sealed = json.loads(raw)
    prepared = sealed["prepared"]
    # Preserve the sealed producer revision across later commits. The external seal,
    # not a new identity assembled from today's HEAD, authenticates the complete plan.
    report.plans.read_plan(
        sealed, expected=prepared, trusted_seal=trusted_seal, reader="OPT", created_at_ns=started
    )
    plan = prepared["plan"]
    registrations = report.planned_records(
        sealed, dict(kind="STORE_RELATIVE", ref=plan_path.name, digest=sha256(raw).hexdigest())
    )
    pairs = plan["pairs"]
    archive = _read(archive_path, pairs[0]["dataset"]["archive"], "schritt09.paper.1")
    trials, failed, events, cases = {}, {}, {}, {}
    for pair, session in zip(pairs, archive["sessions"], strict=True):
        split = pair["split"]
        decisions = split["development"] + [r["decision"] for r in split["excluded"]]
        require(
            pair["dataset"]["original"] == report.plans.digest(session)
            and pair["dataset"]["archive"] == pairs[0]["dataset"]["archive"]
            and split["session"] == session["session"]
            and decisions == [r["decision"] for r in session["links"]]
            and len(set(decisions)) == len(decisions),
            "SESSION",
        )
        for link in session["links"]:
            r = link["research"]
            chain, follow, verdict, unit = _records(session["session"], link, trials, events)
            result = _follow(chain, follow, unit, trials, failed, events)
            _diagnostic_events(events, link, pair, report._utc(sealed["sealed_at_ns"]))
            report.register(
                cases,
                r["parent"],
                dict(
                    session=session["session"],
                    case=r["case"],
                    origin=r["origin"],
                    entry=r["entry"],
                    closing_decision=link["decision"],
                    episode=link["episode"],
                    chain=r["chain"],
                    request=r["request"],
                    result=r["result"],
                    core=r["assessment"],
                    verdict=verdict,
                    measurements=chain["measurements"],
                    follow_up=result,
                ),
            )
    require(len(cases) == sum(len(s["links"]) for s in archive["sessions"]), "DUPLICATE_CASE")
    return report.finish(sealed, registrations, trials, failed, events, cases)


def main():
    started = time_ns()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path)
    p.add_argument("archive", type=Path)
    p.add_argument("--trusted-seal", required=True)
    p.add_argument("--verify", type=Path)
    p.add_argument("--trusted-report")
    args = p.parse_args()
    if (args.verify is None) != (args.trusted_report is None):
        p.error("--verify requires --trusted-report and vice versa")
    value = prepare(args.plan, args.archive, args.trusted_seal, started)
    if args.verify:
        value = report.read_report(json.loads(args.verify.read_bytes()), value, args.trusted_report)
    print(json.dumps(value, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
