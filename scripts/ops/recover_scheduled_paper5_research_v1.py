"""Resume interrupted Paper 5 research in an isolated historical cohort. No admission CLI."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import json
import multiprocessing
import os
from pathlib import Path
import re
import subprocess
import time

from scripts.ops import admit_scheduled_learning_v1 as intake
from scripts.ops import scheduled_learning_economics_v1 as economics
from scripts.ops import scheduled_learning_research_v1 as research
from scripts.ops.scheduled_test_slots_v1.journal import Journal, require
from src.backtest.mv2_research_wiring_v1 import _scheduled_research_binding
from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1, read_v1
from src.experiments import scheduled_core_learning_v1 as core
from src.experiments import scheduled_learning_continuation_v1 as continuation
from src.experiments.scheduled_spread_gap_v1 import contract_v1

STORE = intake.STORE.parent / "scheduled-paper5-recovery-v1"
ROOT = research.scheduled.ROOT
CONFIG = "config/research/github_scheduled_offline_research_v1.json"
review = intake.review
SLOT = 5


def _read(path):
    return read_v1(review._regular(path))


def _hash(path):
    return sha256(review._regular(path).read_bytes()).hexdigest()


def _checkpoint():
    economics._paths(intake.BASE, intake.STORE, intake.APPROVAL)
    require(
        STORE == intake.STORE.parent / "scheduled-paper5-recovery-v1"
        and STORE.resolve() == STORE
        and not (STORE / "PAUSE").is_symlink()
        and not (STORE / "PAUSE").exists(),
        "RECOVERY_PAUSED_OR_REDIRECTED",
    )
    intake.require_nonlive_write_paths_v1(STORE)


def _source(run_id, revision):
    _checkpoint()
    require(run_id > 0 and re.fullmatch("[a-f0-9]{40}", revision), "RECOVERY_ID")
    run = intake.checked_run(run_id, revision)
    current = intake.github("branches/main")["commit"]["sha"]
    require(current != revision and re.fullmatch("[a-f0-9]{40}", current), "NOT_HISTORICAL")
    status = review._read(intake.BASE / "status.json")
    require(
        status["state"] == "POLL_OK"
        and status["revision"] == current
        and 0 <= time.time() - intake._stamp(status["utc"]) <= 180,
        "RECEIVER_NOT_CURRENT",
    )
    for ancestor, descendant in ((revision, current), (revision, "HEAD")):
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", ancestor, descendant], cwd=ROOT, check=True
        )
    jobs, deadline = review._snapshot(Journal(intake.BASE / "receiver"), run)
    row = review._inspect(
        intake.BASE, run, SLOT, jobs[SLOT], deadline, intake.APPROVAL, time.time()
    )
    require(
        row["status"] == "CLOSED_EPISODES_FOR_REVIEW" and row["open_successor_excluded"],
        "RECOVERY_CLOSED_PAPER_ONLY",
    )
    return run, row


@contextmanager
def _original(run, row, item):
    """No writer, new DDO or new initial knowledge time. Rebuild only from the original owner."""
    key = item["review_key"]
    require(re.fullmatch("[a-f0-9]{64}", key), "RECOVERY_KEY")
    session = run.session(SLOT)
    root = core._safe(intake.STORE, session + "/" + key)
    archive = intake.BASE / "receiver" / session
    packet = _read(root / "admitted.json")
    pin = _read(root / "first-observed.json")
    outcome, digest, source, _ = intake._paper(run, SLOT, row, item, archive, root)
    p = outcome["outcome_evidence_provenance"]
    ref = item["opening_decision"]
    expected = dict(
        run=run.identity(),
        slot=SLOT,
        surface="PAPER_EXCHANGE",
        session=session,
        review_key=key,
        source_digest=digest,
        decision=ref,
        provenance=p["provenance_digest"],
        authority="NONE",
        instrument=row["instrument"],
        native=row["native"],
        initial_selection=row["initial_selection"],
        measurement={k: v for k, v in item.items() if k != "known_at"},
        observed_at=p["evaluation_timestamp_utc"],
        known_at=pin["known_at"],
    )
    require(
        pin == expected == packet["binding"]
        and p["lineage_digest"] == digest == item["digest"]
        and p["decision_event_ref"] == ref
        and p["decision_timestamp_utc"] == item["decision_at"]
        and p["evaluation_timestamp_utc"] == item["close_at"]
        and p["instrument_id"] == row["instrument"]
        and p["venue_native_id"] == row["native"]
        and p["evaluation_horizon"] == row["horizon"]
        and p["outcome_scalar_kind"] == row["metric"]
        and intake._stamp(pin["observed_at"]) <= intake._stamp(pin["known_at"]) <= time.time(),
        "RECOVERY_BINDING_CHANGED",
    )
    folder = root / "ledger/paper-episodes" / item["episode"]
    for name in ("measurement.json", "result.json", intake.paper.LEDGER_FILENAME_DEFAULT):
        review._regular(folder / name)
    case = intake.gate._ScheduledCase(
        "PAPER_EXCHANGE",
        source,
        p["provenance_digest"],
        ref,
        outcome["code_sha"],
        outcome["config_hash"],
    )
    token = intake.gate._scheduled_case.set(case)
    try:
        intake.gate.require_self_learning_provenance_eligibility_v1(outcome)
        handoff = intake.paper.paper_episode_learning_handoff_v1(
            archive_root=archive,
            episode_id=item["episode"],
            output_root=root / "ledger",
            expected_lane_id="LANE_5",
            verify=True,
        )
        evidence = handoff["learning_evidence"]
        require(
            evidence["outcome_evidence_provenance"] == p
            and packet
            == dict(
                schema="scheduled_offline_learning.v1",
                binding=pin,
                learning_evidence=evidence,
                optimization_admission=handoff["optimization_admission"],
                authority="NONE",
            ),
            "RECOVERY_ADMISSION_CHANGED",
        )
        yield root, packet, handoff, case
    finally:
        intake.gate._scheduled_case.reset(token)


def _legacy(root, packet, revision):
    """Classify without reopening, replacing or certifying a historical GVEF plan."""
    work = core._safe(root, "research")
    require(work.is_dir(), "RECOVERY_MISSING_RESEARCH")
    entries = {p.name for p in work.iterdir()}
    key = packet["learning_evidence"]["content_hash"]
    if not entries:
        return "PENDING"
    require({"market", "plan-clock.json"} <= entries, "RECOVERY_UNKNOWN_PARTIAL")
    stamps = _read(work / "plan-clock.json")
    market = _read(work / "market/source.json")
    times = [intake._stamp(v) for v in stamps]
    require(
        len(times) in (11, 12)
        and times == sorted(set(times))
        and intake._stamp(packet["binding"]["known_at"])
        <= intake._stamp(market["known"])
        < times[0]
        <= times[-1]
        <= time.time(),
        "RECOVERY_PLAN_CLOCK",
    )
    if entries == {"market", "plan-clock.json"}:
        return "PLANNED"
    b = packet["binding"]
    chain = _read(work / "chain.json")
    job = _read(work / "jobs" / (key + ".json"))
    done = _read(work / "completed" / (key + ".json"))
    folder = work / "offline-ddo-research" / key
    bound = _read(folder / "request.json")
    result = _read(folder / "result.json")
    expected = dict(
        admission=digest_v1(packet),
        **{k: b[k] for k in ("run", "slot", "review_key", "surface", "session")},
    )
    require(
        chain["source"] == job["source"] == done["source"] == expected
        and chain["learning_digest"]
        == done["learning_digest"]
        == result["learning_evidence_digest"]
        == key
        and chain["decision_event_ref"] == b["decision"]
        and job["code_sha"] == bound["identity"]["fields"]["git_sha"] == revision
        and bound["learning_evidence"] == packet["learning_evidence"]
        and bound["optimization_admission"] == packet["optimization_admission"]
        and bound["paper_episode_id"] == b["measurement"]["episode"]
        and bound["paper_outcome_digest"] == b["source_digest"]
        and result["request_digest"] == digest_v1(bound)
        and done["result_digest"] == digest_v1(result)
        and chain["evaluation"] == result["evaluation"]
        and chain["status"] == done["status"] == result["status"]
        and chain["productive_apply_authorized"] is False
        and chain["authority"] == "NONE",
        "RECOVERY_HISTORICAL_CHAIN_CHANGED",
    )
    return "ARCHIVED"


def _fingerprint(root):
    files = {}
    for path in root.rglob("*"):
        require(not path.is_symlink(), "RECOVERY_REDIRECTED_SOURCE")
        if not path.is_dir():
            files[path.relative_to(root).as_posix()] = _hash(path)
    return digest_v1(files)


def _inventory(run, row):
    session = run.session(SLOT)
    parent = core._safe(intake.STORE, session)
    items = row["episodes"]
    keys = {item["review_key"] for item in items}
    require(
        len(keys) == len(items) and keys == {f.name for f in parent.iterdir()},
        "RECOVERY_INCOMPLETE_SESSION",
    )
    # B is a separate read-only source. This version only supports the cold-start cohort.
    projection = economics._projection(run, SLOT)
    b = projection["packet"]
    require(
        not economics._history(intake.STORE, run, SLOT, run.created),
        "RECOVERY_REQUIRES_FROZEN_STUDY",
    )
    require(
        b["identity"]["purpose"] == economics.b.ROLES[SLOT]
        and b["revision"] == run.sha
        and all(b[k] == row[k] for k in ("native", "instrument", "initial_selection"))
        and len(b["source"]["episodes"]) == len(items),
        "RECOVERY_B_SOURCE",
    )
    venue = research._venue(intake.BASE, run, row["native"])
    cases = []
    windows = set()
    for item in items:
        with _original(run, row, item) as (root, packet, handoff, _):
            binding = packet["binding"]
            _, outcome = core.paper_observation(binding, handoff["measurement"], intake.paper)
            label = economics.study._paper(binding, outcome, b["source"])
            stage = _legacy(root, packet, run.sha)
            entry = dict(
                case=root.name,
                episode=item["episode"],
                source=item["digest"],
                digest=packet["learning_evidence"]["content_hash"],
                known_at=binding["known_at"],
                sha256=_hash(root / "admitted.json"),
                stage=stage,
                original=_fingerprint(root),
                cost_digest=digest_v1(label),
            )
            if stage != "PENDING":
                _, market = research._dataset(root / "research", venue, run, archived_only=True)
                entry["market"] = digest_v1(market)
                windows.add(digest_v1(market["pages"]))
            cases.append(entry)
    require(
        len(windows) == 1
        and any(c["stage"] != "ARCHIVED" for c in cases)
        and all(len({c[k] for c in cases}) == len(cases) for k in ("digest", "episode", "source")),
        "RECOVERY_AMBIGUOUS_COHORT",
    )
    config = review._read(ROOT / CONFIG)
    previous = json.loads(
        subprocess.check_output(["git", "show", run.sha + ":" + CONFIG], cwd=ROOT)
    )
    require(config == previous, "RECOVERY_CONFIG_CHANGED")
    return dict(
        schema="scheduled_paper5_recovery.v1",
        run=run.identity(),
        source_revision=run.sha,
        session=session,
        slot=SLOT,
        selection=row["initial_selection"],
        instrument=row["instrument"],
        native=row["native"],
        config=digest_v1(config),
        b_projection=projection["content_digest"],
        cases=cases,
        window=next(iter(windows)),
        authority="NONE",
    )


def _destination(run):
    return core._safe(STORE, str(run.id) + "/" + run.session(SLOT))


def _one(run, row, item, entry, scope, code):
    _checkpoint()
    destination = _destination(run)
    key = item["review_key"]
    require(
        entry["case"] == key
        and _read(destination / "scope.json") == scope
        and code.git_sha == scope["processor_revision"],
        "RECOVERY_CONTEXT",
    )
    with _original(run, row, item) as (original, packet, handoff, case):
        require(
            _fingerprint(original) == entry["original"]
            and _legacy(original, packet, run.sha) == entry["stage"],
            "RECOVERY_SOURCE_CHANGED",
        )
        root = core._safe(destination, key)
        work = core._safe(root, "research")
        intake.require_nonlive_write_paths_v1(root)
        # Read-only mirror for the canonical experiment-memory reader. No new ledger.
        publish_v1(root / "admitted.json", packet)
        observation = core.paper_observation(
            packet["binding"], handoff["measurement"], intake.paper
        )
        ref = core.record_core_observation(
            work, packet, case, code, *observation, now=research.scheduled.now
        )
        forward = continuation.forward_test(work, now=research.scheduled.now)
        plan = _read(work / "core/forward.json")
        require(
            not plan["previous"]
            and plan["sample"]["source"] == entry["source"]
            and plan["sample"]["learning_digest"] == entry["digest"],
            "RECOVERY_HISTORY",
        )
        receipt = dict(
            case=key,
            source=entry["source"],
            stage=entry["stage"],
            learning_digest=entry["digest"],
            scope=digest_v1(scope),
            core=ref,
            forward=digest_v1(forward),
            authority="NONE",
        )
        if entry["stage"] != "ARCHIVED":
            origin = scope["market_case"]
            market_root = core._safe(
                intake.STORE, run.session(SLOT) + "/" + origin["case"] + "/research"
            )
            venue = research._venue(intake.BASE, run, row["native"])
            bars, market = research._dataset(market_root, venue, run, archived_only=True)
            config = review._read(ROOT / CONFIG)
            require(
                digest_v1(market) == origin["market"]
                and digest_v1(config) == scope["config"]
                and digest_v1(market["pages"]) == scope["window"],
                "RECOVERY_WINDOW_CHANGED",
            )
            spread = contract_v1(row["instrument"], venue["instId"], venue["instType"])
            research_context = _scheduled_research_binding.set((row["instrument"], entry["digest"]))
            try:
                status = research._research(
                    run,
                    work,
                    packet,
                    handoff,
                    ref,
                    forward,
                    bars,
                    market,
                    config,
                    spread,
                    code,
                    _checkpoint,
                    scheduled_session=False,
                )
            finally:
                _scheduled_research_binding.reset(research_context)
            require(status["status"] == "RESEARCH_VERIFIED", "RECOVERY_INCOMPLETE")
            chain = _read(work / "chain.json")
            require(
                not chain["prior_campaign"]
                and chain["productive_apply_authorized"] is False
                and chain["authority"] == "NONE",
                "RECOVERY_INDEPENDENCE",
            )
            receipt.update(
                chain=digest_v1(chain),
                mechanism=chain["status"],
                evaluation=chain["evaluation"],
                follow_up=chain["follow_up_status"],
            )
        require(_fingerprint(original) == entry["original"], "RECOVERY_ORIGINAL_CHANGED")
        _checkpoint()
        publish_v1(root / "receipt.json", receipt)
        require(_read(root / "receipt.json") == receipt, "RECOVERY_RECEIPT")
        return receipt


def _scope(manifest, code, expected):
    require(
        digest_v1(manifest) == expected
        and code.working_tree_status == "CLEAN"
        and code.git_sha != manifest["source_revision"],
        "RECOVERY_PIN_MISMATCH",
    )
    cases = manifest["cases"]
    # Reuse exactly one fully verified window for this session, without duplicating its weight.
    latest = max(intake._stamp(c["known_at"]) for c in cases)
    sources = [c for c in cases if "market" in c]
    eligible = []
    for c in sources:
        market = _read(
            intake.STORE / manifest["session"] / c["case"] / "research/market/source.json"
        )
        if intake._stamp(market["known"]) >= latest and digest_v1(market) == c["market"]:
            eligible.append((market["known"], c["case"], c["market"]))
    require(eligible, "RECOVERY_NO_ELIGIBLE_WINDOW")
    _, key, market = min(eligible)
    return dict(
        schema="paper5_historical_research_scope.v1",
        inventory=expected,
        run=manifest["run"],
        source_revision=manifest["source_revision"],
        processor_revision=code.git_sha,
        market_case=dict(case=key, market=market),
        config=manifest["config"],
        window=manifest["window"],
        independent_sessions=1,
        historical_windows=1,
        authority="NONE",
        productive_apply_authorized=False,
    )


def _finish(run, manifest, scope, receipts):
    parent = _destination(run)
    require(len(receipts) == len(manifest["cases"]), "RECOVERY_INCOMPLETE_BATCH")
    # Keep B's validation-only fee labels separate. No fit, no retrospective model or score.
    projection = economics._projection(run, SLOT)
    require(
        projection["content_digest"] == manifest["b_projection"]
        and not economics._history(intake.STORE, run, SLOT, run.created),
        "RECOVERY_B_CHANGED",
    )
    labels = []
    for c, receipt in zip(manifest["cases"], receipts, strict=True):
        root = core._safe(parent, c["case"])
        require(
            receipt == _read(root / "receipt.json")
            and receipt["case"] == c["case"]
            and receipt["scope"] == digest_v1(scope)
            and receipt["learning_digest"] == c["digest"]
            and receipt["stage"] == c["stage"]
            and ("chain" in receipt) == (c["stage"] != "ARCHIVED"),
            "RECOVERY_RECEIPT_CHANGED",
        )
        if "chain" in receipt:
            require(
                receipt["chain"] == digest_v1(_read(root / "research/chain.json")),
                "RECOVERY_CHAIN_CHANGED",
            )
        data = _read(root / "research/core/observation.json")
        label = economics.study._paper(
            data["binding"], data["outcome"], projection["packet"]["source"]
        )
        require(digest_v1(label) == c["cost_digest"], "RECOVERY_B_LABEL_CHANGED")
        labels.append(dict(case=c["case"], costs=label["costs"], source=c["source"]))
    require(
        _read(parent / "scope.json") == scope and _read(parent / "inventory.json") == manifest,
        "RECOVERY_INVENTORY_CHANGED",
    )
    result = dict(
        schema="paper5_historical_research_result.v1",
        scope=digest_v1(scope),
        receipts=[digest_v1(r) for r in receipts],
        observations=len(receipts),
        historical=sum(r["stage"] == "ARCHIVED" for r in receipts),
        recovered=sum("chain" in r for r in receipts),
        mechanism=dict(Counter(r["mechanism"] for r in receipts if "chain" in r)),
        economics=dict(
            source=manifest["b_projection"],
            labels=labels,
            models_trained=0,
            validation="NO_FROZEN_FEE_MODEL",
        ),
        independent_quality_proven=False,
        action="HOLD",
        authority="NONE",
        productive_apply_authorized=False,
    )
    _checkpoint()
    publish_v1(parent / "result.json", result)
    require(_read(parent / "result.json") == result, "RECOVERY_FINAL_READBACK")
    return result


def _recover(run, row, manifest, expected, workers):
    code = research.scheduled.inspect_code_provenance_v1(ROOT)
    scope = _scope(manifest, code, expected)
    destination = _destination(run)
    _checkpoint()
    with intake.exclusive_v1(destination / ".lock"):
        publish_v1(destination / "scope.json", scope)
        publish_v1(destination / "inventory.json", manifest)
        # Only this one session is visible to the offline forward/campaign readers.
        require(
            {p.name for p in destination.parent.glob("scheduled-*-s5")} == {run.session(SLOT)},
            "RECOVERY_FOREIGN_SESSION",
        )
        args = [
            (run, row, item, c, scope, code)
            for item, c in zip(row["episodes"], manifest["cases"], strict=True)
        ]
        receipts = []

        def accept(receipt):
            receipts.append(receipt)
            print(
                json.dumps(
                    dict(
                        processed=len(receipts),
                        case=receipt["case"],
                        stage=receipt["stage"],
                        mechanism=receipt.get("mechanism"),
                    )
                ),
                flush=True,
            )

        if workers == 1:
            for task in args:
                accept(_one(*task))
        else:
            with ProcessPoolExecutor(
                max_workers=workers, mp_context=multiprocessing.get_context("spawn")
            ) as pool:
                for start in range(0, len(args), workers):
                    for future in [
                        pool.submit(_one, *task) for task in args[start : start + workers]
                    ]:
                        accept(future.result())
        final_run, final_row = _source(run.id, run.sha)
        require(
            final_run == run
            and _inventory(final_run, final_row) == manifest
            and research.scheduled.inspect_code_provenance_v1(ROOT) == code,
            "RECOVERY_FINAL_SOURCE_CHANGED",
        )
        return _finish(run, manifest, scope, receipts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True, type=int)
    parser.add_argument("--source-revision", required=True)
    parser.add_argument("--recover", metavar="INVENTORY_SHA256")
    parser.add_argument("--workers", choices=(1, 2, 3, 4), type=int, default=1)
    args = parser.parse_args(argv)
    os.umask(0o077)
    run, row = _source(args.run_id, args.source_revision)
    manifest = _inventory(run, row)
    if args.recover is None:
        print(json.dumps(dict(inventory=digest_v1(manifest), manifest=manifest), allow_nan=False))
        return 0
    result = _recover(run, row, manifest, args.recover, args.workers)
    print(json.dumps({k: v for k, v in result.items() if k not in ("economics", "receipts")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
