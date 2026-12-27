"""Read-only GitHub polling. No remote arguments, approval tokens or archive imports."""

from scripts.ops.autonomy_control_v1.steuerung import replay_point
import argparse
import os
import json
from pathlib import Path
import subprocess
import time

from .host import (
    Host,
    LocalApproval,
    clean_revision,
    dispatch,
    drive,
    reason,
    BackgroundSlots,
    scheduling_scope,
    preflight,
)
from .journal import (
    ALL_SLOTS,
    FIVE_SLOT_TITLE,
    Journal,
    PROJECT,
    WORKFLOW_ID,
    Run,
    require,
    MANUAL_BASE,
    RESEARCH_BASE,
    selection,
    assignments,
)
from . import manual


def github(path):
    return json.loads(
        subprocess.check_output(
            ["gh", "api", "--hostname", "github.com", f"repos/{PROJECT}/{path}"],
            timeout=30,
            stderr=subprocess.DEVNULL,
        )
    )


def checked_run(run_id, revision, *, five=False):
    if run_id >= MANUAL_BASE:
        require(not five, "GITHUB_RUN_ID_REQUIRED")
        return manual.checked(run_id, revision)
    if run_id >= RESEARCH_BASE:
        from scripts.ops.autonomy_control_v1.forschungszeit import checked

        require(not five, "GITHUB_RUN_ID_REQUIRED")
        return checked(run_id, revision)
    data = github(f"actions/runs/{run_id}")
    run = Run.from_github(data, revision)
    require(run.id == run_id, "WORKFLOW_RUN_ID_MISMATCH")
    if five:
        require(data.get("display_title") == FIVE_SLOT_TITLE, "SLOT_PLAN_TITLE")
    return run


def dispatch_source(journal, run, revision):
    """Called by the pinned Paper adapter after the N5 publication."""
    upstream = github("branches/main")["commit"]["sha"]
    if run.research:
        from scripts.ops.autonomy_control_v1.forschungszeit import before_start

        return run.sha == revision and before_start(journal, run, upstream)
    return upstream == revision


def requested_slots(journal, run):
    """Local narrowing only. Freeze the choice at the first successful delivery."""
    path = journal.root / "active-slots.json"
    if not path.exists() and not path.is_symlink():
        require(
            not (
                journal.root == manual.BASE / "receiver"
                and os.path.lexists(manual.BASE / "autonomy-v1/enabled.json")
            ),
            "AUTONOMY_PLAN_MISSING",
        )
        return list(ALL_SLOTS)
    from src.ops.slot3_testnet_diagnostics_v1.sources import check_file, decode

    data = decode(check_file(path).read_bytes())
    if "assignments" in data:
        require(
            set(data) == {"revision", "assignments"} and data["revision"] == run.sha,
            "SLOT_PLAN_REVISION",
        )
        selected = selection([a["slot"] for a in data["assignments"] if a["enabled"] is True])
        require(
            json.dumps(data["assignments"], sort_keys=True)
            == json.dumps(assignments(selected), sort_keys=True),
            "SLOT_ASSIGNMENT_CHANGED",
        )
        return selected
    require(
        set(data) == {"revision", "slots"} and data["revision"] == run.sha, "SLOT_PLAN_REVISION"
    )
    return selection(data["slots"])


def poll(journal, revision, host=None, workers=None):
    pool = getattr(workers, "workers", workers)
    if (
        isinstance(pool, BackgroundSlots)
        and journal.root == manual.BASE / "receiver"
        and host is None
    ):
        from scripts.ops.autonomy_control_v1.steuerung import work_section

        with work_section(
            manual.BASE,
            "test-slots",
            revision,
            safe=lambda: all(f.done() for f in pool.active.values()),
        ):
            # Do not enter a blocking workflow scan in the middle of a short
            # local delivery or witness deadline. The local turn has its own gates.
            if os.environ.get("PEAK_TRADE_PAPER_ONLY") == "1":
                from scripts.ops.autonomy_control_v1 import empfang, studien

                current = studien.enrollment(journal, revision)
                if current is not None and "timing" in current.p.get("originals", {}):
                    ack = current.snapshot()
                    if empfang.urgent(current, ack, time.time_ns()):
                        if not ack["step"].endswith("_BIND") or not empfang.delay(
                            current, ack, time.time_ns()
                        ):
                            empfang.turn(journal, revision, workers, current, ack)
                        return {}
            try:
                with replay_point("preflight"):
                    response = _deliveries(revision)
            except (subprocess.SubprocessError, OSError, json.JSONDecodeError):
                # No new run, activation, registration or successor without the remote gate.
                # Previously bound sessions may still collect proofs or record a gap.
                from scripts.ops.autonomy_control_v1 import studien

                clean_revision(revision)
                campaign = studien.enrollment(journal, revision)
                if campaign and "operations" in campaign.cfg:
                    campaign.progress(recovery=True)
                raise
            except ValueError as exc:
                # Only an explicit continuation can keep an already registered study open.
                if str(exc) == "MAIN_REVISION_MISMATCH":
                    with replay_point("sweep"):
                        journal.sweep()
                    from scripts.ops.autonomy_control_v1 import forschungszeit, studien

                    if isinstance(exc, MainChanged) and forschungszeit.continuing(
                        journal, revision, exc.upstream
                    ):
                        return _apply_poll(
                            journal,
                            revision,
                            host,
                            workers,
                            {"workflow_runs": []},
                            continuation=exc.upstream,
                        )
                    studien.retire_expired(journal, revision)
                raise
            return _apply_poll(journal, revision, host, workers, response)
    return _apply_poll(journal, revision, host, workers, _deliveries(revision))


class MainChanged(ValueError):
    def __init__(self, upstream):
        super().__init__("MAIN_REVISION_MISMATCH")
        self.upstream = upstream


def _deliveries(revision):
    clean_revision(revision)
    upstream = github("branches/main")["commit"]["sha"]
    if upstream != revision:
        raise MainChanged(upstream)
    return github(
        f"actions/workflows/{WORKFLOW_ID}/runs?event=schedule&branch=main&status=success&per_page=100"
    )


def _apply_poll(journal, revision, host, workers, response, *, continuation=None):
    # GitHub stays schedule-only. No remote parameter can request a local series.
    with replay_point("sweep"):
        activated = journal.sweep()
    result = {}
    from scripts.ops.autonomy_control_v1 import deckung, studien, forschungszeit

    campaign = studien.enrollment(journal, revision)
    local = forschungszeit.enabled(campaign)
    if continuation:
        require(local and not response["workflow_runs"], "STUDY_CONTINUATION")
    if local:
        forschungszeit.authorize(journal, campaign, continuation or revision)
    independent_only = False
    try:
        if continuation:
            ack = campaign.progress(polling=True, continuation=True)
        else:
            ack = campaign.progress(polling=True) if campaign else None
    except deckung.CoverageHold:
        # Keep the original plan for previously bound runs. The study can
        # neither claim a new lane nor start or resume an old measurement.
        ack = None
        independent_only = True

    def recheck():
        if independent_only:
            current = studien.enrollment(journal, revision)
            require(
                current is not None and current.cfg == campaign.cfg and current.key == campaign.key,
                "STUDY_RELEASE",
            )

    def choice(run):
        recheck()
        selected = requested_slots(journal, run)
        if campaign:
            held = studien.reservation(journal, run)
            if held:
                require(
                    held["study"] == campaign.key and held["slot"] in selected, "STUDY_RESERVATION"
                )
            return studien.selection(selected, held)
        return selected

    pool = getattr(workers, "workers", workers)
    pending = journal.pending_recovery(revision) if isinstance(pool, BackgroundSlots) else set()
    # A cold receiver has lost the pool's in-memory approvals. Only the installed
    # receiver can supply its original local identity. Each lane rechecks its digest.
    approval = host
    if pending and host is None and journal.root == manual.BASE / "receiver":
        approval = manual._approval()
    for item in reversed(response["workflow_runs"]):
        if item["head_sha"] != revision:
            continue
        listed = Run.from_github(item, revision)
        if listed.created < activated:
            continue
        expired = journal.deadline(listed) <= time.time()
        if expired and listed.id not in pending:
            continue
        five = item.get("display_title") == FIVE_SLOT_TITLE
        if not five:
            require(
                "display_title" not in item and not (journal.root / "active-slots.json").exists(),
                "SLOT_PLAN_TITLE",
            )
        with replay_point("source"):
            run = (
                checked_run(listed.id, revision, five=True)
                if five
                else checked_run(listed.id, revision)
            )
        require(listed == run, "RUN_CHANGED_DURING_POLL")
        if run.id in pending:
            pending.remove(run.id)
            plan = journal.plan(run)
            require(five and plan, "SLOT_PLAN_REQUIRED")
            allow_resume = plan["requested"] == choice(run)
            recovered = pool.recover_pending(
                journal, run, approval, allow_resume=allow_resume, independent_only=independent_only
            )
            if recovered:
                result[run.id] = recovered
            if expired:
                continue
        with replay_point("enqueue"):
            if campaign:
                recheck()
                require(five, "STUDY_SCHEDULE")
                held = studien.reservation(journal, run)
                if held and held["study"] != campaign.key:
                    # An earlier, already journalled session cannot be reassigned to the child.
                    continue
                slots = requested_slots(journal, run)
                if held is None and not independent_only and not local:
                    with journal.transaction() as db:
                        known = db.execute("SELECT 1 FROM runs WHERE id=?", (run.id,)).fetchone()
                    if not known:
                        from scripts.ops.autonomy_control_v1 import lieferungen

                        observed = time.time_ns()
                        held = campaign.choose(
                            ack,
                            run,
                            observed,
                            journal.deadline(run),
                            reject=lambda reason: lieferungen.refused(
                                journal,
                                campaign,
                                ack["task"],
                                run.created * 10**9,
                                observed,
                                reason,
                                run.id,
                            ),
                        )
                selected = studien.selection(slots, held)
                if not selected:
                    continue
                new = journal.enqueue(run, requested=selected, study=held)
                if new is None:
                    independent = studien.selection(slots, None)
                    if not independent:
                        continue
                    new = journal.enqueue(run, requested=independent)
            else:
                new = journal.enqueue(
                    run, requested=requested_slots(journal, run) if five else None
                )
        with scheduling_scope(independent_only):
            if workers is not None:
                result[run.id] = workers.schedule(journal, run, host)
            elif host is not None:
                result[run.id] = dispatch(journal, run, host)
            else:
                result[run.id] = "ENQUEUED" if new else "EXISTING"
        if five and isinstance(result[run.id], dict):
            result[run.id][3] = journal.plan(run)["state"]
            # Keep collection in the public receiver, never the offline learner.
            # An absent local selection file is not an opt-in to a new data feed.
            if (
                not independent_only
                and os.environ.get("PEAK_TRADE_PAPER_ONLY") != "1"
                and journal.root == manual.BASE / "receiver"
                and (journal.root / "active-slots.json").is_file()
                and result[run.id][3] in ("QUEUED", "WAIT_START")
                and (manual.BASE / "inputs" / str(run.id) / "generation.json").is_file()
                and 3 in requested_slots(journal, run)
            ):
                from .public_observation import collect

                try:
                    collect(manual.BASE, run)
                except Exception as exc:
                    journal.note_hold(run, 3, reason(exc))
    if local and not independent_only:
        upstream = github("branches/main")["commit"]["sha"]
        require(upstream == (continuation or revision), "STUDY_MAIN_CHANGED")
        if not continuation or ack["step"] not in studien.study.CLOSED:
            forschungszeit.authorize(journal, campaign, upstream)
            run = forschungszeit.issue(journal, campaign, ack, upstream)
            if run and run.id not in pending:
                require(journal.plan(run)["requested"] == choice(run), "STUDY_SIGNAL_SCOPE")
                if workers is not None:
                    result[run.id] = workers.schedule(journal, run, host)
                elif host is not None:
                    result[run.id] = dispatch(journal, run, host)
                else:
                    result[run.id] = "ENQUEUED"
    # The first page may no longer contain an interrupted run. Only recover
    # journalled work, never enqueue an absent run or extend its deadline.
    for rid in sorted(pending):
        try:
            if continuation and rid < RESEARCH_BASE:
                continue
            run = checked_run(rid, revision, five=rid < RESEARCH_BASE)
            plan = journal.plan(run)
            result[rid] = pool.recover_pending(
                journal,
                run,
                approval,
                allow_resume=plan["requested"] == choice(run),
                independent_only=independent_only,
            )
        except Exception as exc:
            result[rid] = dict(status="BLOCKED", reason=reason(exc))
    # Only the deployed input provider may pick up a local request. It rechecks
    # main and the exact source after N5 publication just as for scheduled jobs.
    if (
        not continuation
        and workers is not None
        and host is None
        and journal.root == manual.BASE / "receiver"
    ):
        for run in manual.pending(journal, revision):
            recheck()
            with scheduling_scope(independent_only):
                result[run.id] = workers.schedule(journal, run, None)
    return result


def study_wait(journal, revision, workers):
    from scripts.ops.autonomy_control_v1.empfang import wait

    wait(journal, revision, workers)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    modes = parser.add_subparsers(dest="action", required=True)
    modes.add_parser("init").add_argument("--max-start-age-seconds", type=int, required=True)
    modes.add_parser("status")
    plan = modes.add_parser("plan")
    plan.add_argument("--approved-sha", required=True)
    plan.add_argument("--slot", type=int, choices=ALL_SLOTS, action="append", required=True)
    for action in ("collect", "once", "serve", "resume-paper", "reconcile"):
        command = modes.add_parser(action)
        command.add_argument("--approved-sha", required=True)
        if action in ("once", "serve"):
            for name in ("topology", "ranking", "universe"):
                command.add_argument(f"--{name}-root", type=Path, required=True)
        if action in ("once", "serve", "resume-paper"):
            command.add_argument("--operator", required=True)
            command.add_argument("--freigabe-identitaet", required=True)
        if action in ("resume-paper", "reconcile"):
            command.add_argument("--run-id", required=True, type=int)
            command.add_argument(
                "--slot",
                required=True,
                choices=(2, 5) if action == "resume-paper" else (1, 2, 4, 5),
                type=int,
            )
    args = parser.parse_args(argv)
    journal = Journal(args.root)
    if args.action == "plan":
        clean_revision(args.approved_sha)
        print(
            json.dumps(
                dict(revision=args.approved_sha, assignments=assignments(selection(args.slot))),
                indent=2,
            )
        )
        return
    if args.action == "init":
        journal.initialize(args.max_start_age_seconds)
        return
    if args.action == "status":
        print(json.dumps(journal.status(), indent=2))
        return
    revision = args.approved_sha
    if args.action not in ("collect", "reconcile", "serve"):
        preflight()
    if args.action in ("resume-paper", "reconcile"):
        # Explicit recovery only, never choose a new ranking or start time.
        run = checked_run(args.run_id, revision)
        print(
            drive(
                journal,
                run,
                args.slot,
                LocalApproval(args.operator, args.freigabe_identitaet)
                if args.action == "resume-paper"
                else None,
                resume=args.action == "resume-paper",
                reconcile=args.action == "reconcile",
            )
        )
        return
    host = (
        None
        if args.action == "collect"
        else Host(
            args.topology_root,
            args.ranking_root,
            args.universe_root,
            args.operator,
            args.freigabe_identitaet,
        )
    )
    if args.action != "serve":
        print(json.dumps(poll(journal, revision, host)))
        return
    with BackgroundSlots() as workers:
        while True:
            try:
                try:
                    preflight()
                except SystemExit:
                    print(
                        json.dumps(
                            dict(
                                status="BLOCKED",
                                reason="SCHEDULER_HOLD",
                                next_check="WAIT_FOR_CLEAR_STOP_AND_PREFLIGHT",
                            )
                        ),
                        flush=True,
                    )
                else:
                    print(json.dumps(poll(journal, revision, host, workers)), flush=True)
            except Exception as exc:
                print(json.dumps({"poll_error": reason(exc)}), flush=True)
            study_wait(journal, revision, workers)


if __name__ == "__main__":
    main()
