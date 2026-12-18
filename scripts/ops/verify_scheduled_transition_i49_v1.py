"""I49. Read-only macOS service bindings and schedule coverage. Never dispatch or sweep."""

import argparse
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import time
from types import SimpleNamespace

from scripts.ops import admit_scheduled_learning_v1 as learning
from scripts.ops.scheduled_test_slots_v1 import __main__ as receiver, journal as j, manual, testnet

LABELS = {
    "receiver": "de.peaktrade.scheduled-test-slots.v1",
    "admission": "de.peaktrade.scheduled-learning.v1",
    "research": "de.peaktrade.scheduled-research.v1",
}
# The installed I01 adapter and its launch-time digest guard, with only REV variable.
GUARD = "6371252eef792bc779ee12d440298f18ee0288acf16b9045ba0dd3a2ce13ddd3"
ADAPTER = "78a7dd6497532e13916a6034958d57105f9e1c05de5066ad3dc759f566f30ebc"
CLOCK = "85ef964d4ef30938fc9623bafe96a0abb68300f397523482373401ddccc3bfa6"
LEGACY_CLOCK = "7a79ec0c08a3a5d3ac688570785a01f180274f7d844a46823a609bce8299d247"
UTC = timezone.utc
JOB_STATES = set().union(*j.TRANSITIONS.values())
TERMINAL = {
    1: {"SHADOW1_ABORT_VERIFIED", "SHADOW1_PRESTART_REJECTION_VERIFIED"},
    2: {"PAPER_CLOCK_PRESTART_REJECTION_VERIFIED"},
    4: {"SHADOW4_ABORT_VERIFIED"},
    5: {"PAPER_CLOCK_PRESTART_REJECTION_VERIFIED", "PAPER5_PRESTART_REJECTION_VERIFIED"},
}


def _sha(value):
    return sha256(value).hexdigest()


def _revision(value):
    j.require(re.fullmatch("[a-f0-9]{40}", value), "INVALID_REVISION")
    return value


def _git(root, *args):
    return subprocess.check_output(["git", "--no-optional-locks", *args], cwd=root)


def _running(label, root, args):
    # Compare launchd's loaded arguments, not just the plist on disk. Never emit the environment.
    output = subprocess.check_output(
        ["launchctl", "print", f"gui/{os.getuid()}/{label}"],
        text=True,
        stderr=subprocess.DEVNULL,
        timeout=10,
    )
    block = "\targuments = {\n" + "".join(f"\t\t{arg}\n" for arg in args) + "\t}\n"
    pid = re.search(r"^\tpid = ([1-9][0-9]*)$", output, re.M)
    j.require(
        pid
        and block in output
        and "\tstate = running\n" in output
        and f"\tworking directory = {root}\n" in output
        and f"\tprogram = {args[0]}\n" in output,
        "AGENT_NOT_BOUND",
    )
    return int(pid[1])


def _agent(role, label, root):
    j.require(re.fullmatch(r"[a-zA-Z0-9_.-]+", label), "LABEL")
    path = Path.home() / "Library/LaunchAgents" / (label + ".plist")
    config = plistlib.loads(learning.review._regular(path).read_bytes())
    args = config["ProgramArguments"]
    j.require(
        config["Label"] == label
        and config["WorkingDirectory"] == str(root)
        and args[:2] == [str(root / "scripts/pt"), "-B"],
        "AGENT_ROOT",
    )
    if role == "receiver":
        script = manual.BASE / "receiver_host.py"
        raw = learning.review._regular(script).read_bytes()
        (rev,) = re.findall(rb'^REV = "([a-f0-9]{40})"$', raw, re.M)
        j.require(
            _sha(raw.replace(rev, b"<REV>")) == ADAPTER
            and raw.count(rev) == 1
            and args[2] == "-c"
            and _sha(args[3].encode()) == GUARD
            and args[4:] == [str(script), _sha(raw)],
            "ADAPTER_CHANGED",
        )
        revision = rev.decode()
    else:
        revision = _revision(args[5])
        if role == "testnet":
            module = "scripts.ops.scheduled_test_slots_v1.testnet"
            template = Path(args[7])
            info = learning.review._regular(template).stat()
            j.require(info.st_uid == os.getuid() and info.st_mode & 0o777 == 0o600, "TEMPLATE")
            data = testnet._private(template)
            j.require(
                not {"fixed_pin", "session_id", "testnet_root"}.intersection(data)
                and data["schema"] == testnet.SLOT3_EVENT_CONFIG
                and data["repository_sha"] == revision,
                "TEMPLATE_REVISION",
            )
            # Validate the static template only. These placeholders never leave this call.
            testnet.validate_btc_demo_host_config_v1(
                dict(data, session_id="i49-preview", testnet_root=str(manual.BASE), fixed_pin={})
            )
            extra = ["--template", str(template)]
        else:
            module = "scripts.ops.admit_scheduled_learning_v1"
            extra = ["--research"] if role == "research" else []
        j.require(
            args[2:] == ["-m", module, "--approved-sha", revision, *extra, "--serve"], "AGENT_ROLE"
        )
    return dict(revision=revision, pid=_running(label, root, args))


def services(root, approved, slots, testnet_label, now):
    problems = []
    observed = {}
    labels = dict(LABELS)
    if 3 in slots or testnet_label:
        labels["testnet"] = testnet_label
    for role, label in labels.items():
        try:
            j.require(label, "NO_TESTNET_AGENT")
            agent = _agent(role, label, root)
            observed[role] = agent
            if agent["revision"] != approved:
                problems.append(role.upper() + "_REVISION")
        except (
            OSError,
            ValueError,
            TypeError,
            LookupError,
            subprocess.SubprocessError,
            plistlib.InvalidFileException,
        ):
            problems.append(role.upper() + "_UNVERIFIED")
    if len({a["pid"] for a in observed.values()}) != len(observed):
        problems.append("SHARED_PROCESS")
    for folder in (manual.BASE, learning.STORE):
        if folder.resolve() != folder or os.path.lexists(folder / "PAUSE"):
            problems.append(folder.name + "_PAUSED_OR_REDIRECTED")
    try:
        status = learning.review._read(manual.BASE / "status.json")
        j.require(
            status["state"] == "POLL_OK"
            and status["revision"] == approved
            and type(status["pid"]) is int
            and status["pid"] == observed["receiver"]["pid"]
            and 0 <= now - learning._stamp(status["utc"]) <= 180,
            "STALE",
        )
    except (OSError, ValueError, TypeError, LookupError, AttributeError):
        problems.append("RECEIVER_NOT_CURRENT")
    return observed, problems


def snapshot(queue, now):
    records = {}
    pending = []
    with manual._reader(queue) as db:
        owner = manual._owner(db)
        j.require(
            db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            and not db.execute("PRAGMA foreign_key_check").fetchall(),
            "JOURNAL",
        )
        for row in db.execute("SELECT * FROM runs ORDER BY id"):
            source = json.loads(row["source"])
            run = j.Run(row["id"], _revision(source[-2]), source[-1], row["first_attempt"])
            j.require(
                type(run.created) is int
                and owner["activated"] <= run.created <= now
                and row["source"] == run.identity()
                and 0 < run.id < j.MANUAL_LIMIT
                and row["deadline"] == run.created + owner["max_age"]
                and type(run.attempt) is int
                and run.attempt > 0,
                "RUN_BINDING",
            )
            jobs = j.Journal._verify(db, run)
            plan = j.plan_for(db, run)
            requested = plan["requested"] if plan else list(j.SURFACES)
            if plan:
                jobs[3] = plan
            states = {}
            for slot, job in sorted(jobs.items()):
                state = job["state"]
                if slot not in requested:
                    j.require(state in {"QUEUED", "NOT_REQUESTED", "EXPIRED"}, "UNREQUESTED_JOB")
                    state = "NOT_REQUESTED"
                else:
                    # plan_for already checks Slot 3's separate state machine.
                    if slot != 3:
                        j.require(
                            state != "NOT_REQUESTED" and state in JOB_STATES | TERMINAL[slot],
                            "UNKNOWN_JOB_STATE",
                        )
                    if state in ("QUEUED", "PREPARING", "WAIT_START", "STARTING", "UNCERTAIN"):
                        pending.append(
                            dict(
                                run=run.id,
                                slot=slot,
                                state=state,
                                start_window_elapsed=now >= row["deadline"],
                            )
                        )
                states[str(slot)] = state
            records[run.id] = dict(
                id=run.id,
                revision=run.sha,
                created=run.created,
                first_attempt=run.attempt,
                manual=run.manual,
                deadline=row["deadline"],
                states=states,
                sessions={str(s): run.session(s) for s in requested},
            )
    return dict(owner), records, pending


def _workflow(revision):
    return _sha(_git(j.REPO, "show", _revision(revision) + ":" + j.WORKFLOW))


def _delivery(item, local, owner, now):
    revision = _revision(item["head_sha"])
    clock = _workflow(revision)
    five = clock == CLOCK
    j.require(
        clock in (CLOCK, LEGACY_CLOCK)
        and (item["display_title"] == j.FIVE_SLOT_TITLE) == five
        and item["repository"]["full_name"] == item["head_repository"]["full_name"] == j.PROJECT
        and item["workflow_id"] == j.WORKFLOW_ID
        and item["path"] == j.WORKFLOW
        and item["event"] == "schedule"
        and item["head_branch"] == "main"
        and type(item["id"]) is int
        and 0 < item["id"] < j.MANUAL_BASE
        and type(item["run_attempt"]) is int
        and item["run_attempt"] > 0,
        "SCHEDULE_SOURCE",
    )
    created = int(learning._stamp(item["created_at"]))
    j.require(created <= now, "FUTURE_RUN")
    deadline = created + owner["max_age"]
    entry = dict(
        id=item["id"],
        revision=revision,
        attempt=item["run_attempt"],
        created=created,
        deadline=deadline,
        workflow_slots=list(j.ALL_SLOTS if five else j.SURFACES),
        github_status=item["status"],
        conclusion=item["conclusion"],
        journal=local,
    )
    if local:
        j.require(
            local["created"] == created
            and local["revision"] == revision
            and local["first_attempt"] <= item["run_attempt"]
            and ("3" in local["states"]) == five,
            "DELIVERY_CHANGED",
        )
    if item["status"] != "completed" or item["conclusion"] != "success":
        state = "ATTEMPT_NOT_SUCCESSFUL"
    else:
        run = j.Run.from_github(item, revision)
        j.require(run.created == created, "RUN_TIME")
        if local:
            state = "JOURNALLED"
        elif created < owner["activated"]:
            state = "BEFORE_ACTIVATION"
        else:
            state = "MISSED_DEADLINE" if now >= deadline else "NOT_YET_JOURNALLED"
    return dict(entry, delivery=state)


def coverage(first, now, owner, records, response):
    """UTC creation days are observations, never a claim about a delayed run's intended date."""
    days = {}
    day = first
    today = datetime.fromtimestamp(now, UTC).date()
    while day <= today:
        due = datetime(day.year, day.month, day.day, 16, 23, tzinfo=UTC)
        days[day.isoformat()] = dict(due=due.isoformat(), runs=[], local_only=[])
        day += timedelta(days=1)
    runs = response["workflow_runs"]
    j.require(
        type(response["total_count"]) is int
        and len(runs) == response["total_count"] == len({r["id"] for r in runs}),
        "INCOMPLETE_LIST",
    )
    for item in runs:
        entry = _delivery(item, records.get(item["id"]), owner, now)
        key = datetime.fromtimestamp(entry["created"], UTC).date().isoformat()
        j.require(key in days, "OUTSIDE_QUERY")
        days[key]["runs"].append(entry)
    seen = {r["id"] for r in runs}
    for rid, record in records.items():
        key = datetime.fromtimestamp(record["created"], UTC).date().isoformat()
        if key in days and rid not in seen:
            days[key]["local_only"].append(record)
    for row in days.values():
        due = learning._stamp(row["due"])
        events = row["runs"]
        if any(not r["manual"] for r in row["local_only"]):
            row["status"] = "UNMATCHED_GITHUB_SOURCE"
        elif len(events) > 1 or any(r["created"] < due for r in events):
            row["status"] = "AMBIGUOUS_SCHEDULE"
        elif events:
            row["status"] = events[0]["delivery"]
        elif due < owner["activated"]:
            row["status"] = "BEFORE_ACTIVATION"
        elif now < due:
            row["status"] = "NOT_DUE"
        else:
            row["status"] = "NO_GITHUB_RUN_OBSERVED"
    return days


def audit(approved, first, root, testnet_label):
    _revision(approved)
    today = datetime.now(UTC).date()
    j.require(0 <= (today - first).days < 31, "DATE_RANGE")
    main = _revision(receiver.github("branches/main")["commit"]["sha"])
    workflow = receiver.github(f"actions/workflows/{j.WORKFLOW_ID}")
    j.require(workflow["id"] == j.WORKFLOW_ID and workflow["path"] == j.WORKFLOW, "WORKFLOW")
    response = receiver.github(
        f"actions/workflows/{j.WORKFLOW_ID}/runs?event=schedule&branch=main"
        f"&created={first}..{today}&per_page=100"
    )
    queue = j.Journal(manual.BASE / "receiver")
    # requested_slots only reads the local revision binding. Never substitute current
    # selection for a historical run that had no recorded plan.
    slots = receiver.requested_slots(queue, SimpleNamespace(sha=approved))
    now = time.time()
    owner, records, pending = snapshot(queue, now)
    days = coverage(first, now, owner, records, response)
    observed, issues = services(root, approved, slots, testnet_label, time.time())
    j.require(
        root.is_absolute()
        and root.resolve() == root
        and _git(root, "rev-parse", "--show-toplevel").decode().strip() == str(root),
        "CHECKOUT",
    )
    checkout = _git(root, "rev-parse", "HEAD").decode().strip()
    if checkout != approved or _git(root, "status", "--porcelain", "--untracked-files=all"):
        issues.append("CHECKOUT_MISMATCH")
    if main != approved:
        issues.append("MAIN_REVISION_MISMATCH")
    if workflow["state"] != "active" or _workflow(main) != CLOCK:
        issues.append("SCHEDULE_NOT_CURRENT")
    if pending:
        issues.append("OPEN_JOBS")
    j.require(
        receiver.github("branches/main")["commit"]["sha"] == main
        and receiver.requested_slots(queue, SimpleNamespace(sha=approved)) == slots
        and snapshot(queue, time.time()) == (owner, records, pending)
        and datetime.now(UTC).date() == today,
        "OBSERVATION_CHANGED",
    )
    return dict(
        schema="scheduled_transition.i49.v1",
        authority="NONE",
        observed_at=now,
        main=main,
        approved=approved,
        checkout=checkout,
        assignments=j.assignments(slots),
        services=observed,
        blockers=issues,
        pending=pending,
        days=days,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-sha", required=True)
    parser.add_argument("--since", type=date.fromisoformat, required=True)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--testnet-label")
    args = parser.parse_args()
    report = audit(args.approved_sha, args.since, args.checkout, args.testnet_label)
    print(j.encode(report))
    return 2 if report["blockers"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
