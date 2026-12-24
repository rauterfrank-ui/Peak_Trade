"""Independent, local launchd controller. No authorization by checkout or GitHub."""

import base64
import fcntl
import hashlib
from functools import lru_cache
from uuid import UUID
import json
import os
from pathlib import Path
import plistlib
import re
import sqlite3
import subprocess
import tempfile
import time
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime

roles = ("test-slots", "learning", "research", "testnet", "delivery-check")
labels = tuple("de.peaktrade.scheduled-" + r + ".v1" for r in roles)
names = (
    "receiver_host.py",
    "active-slots.json",
    *(l + ".plist" for l in labels),
    "testnet-v2.json",
    "lieferkontrolle.py",
)
home = Path.home()
store = home / ".local/state/peak_trade"
receiver = store / "scheduled-test-slots-v1"
learning = store / "scheduled-learning-v1"
agents = home / "Library/LaunchAgents"
directory = receiver / "autonomy-v1"
domain = f"gui/{os.getuid()}"


def check(ok, why):
    if not ok:
        raise ValueError(why)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def private(p):
    stat = p.lstat()
    check(
        p.resolve() == p
        and p.is_file()
        and stat.st_uid == os.getuid()
        and stat.st_mode & 0o077 == 0,
        "PRIVATE_FILE",
    )
    return p.read_bytes()


def save(p, data):
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, p)
    fd = os.open(p.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def dump(p, value):
    save(p, json.dumps(value, sort_keys=True, indent=2).encode())


def command(*args, cwd=None, timeout=30):
    return subprocess.check_output(
        args, cwd=cwd, timeout=timeout, text=True, stderr=subprocess.DEVNULL
    ).strip()


def head():
    return command("git", "ls-remote", "origin", "refs/heads/main").split()[0]


def files():
    return {
        "receiver_host.py": receiver / "receiver_host.py",
        "active-slots.json": receiver / "receiver/active-slots.json",
        **{l + ".plist": agents / (l + ".plist") for l in labels},
    }


def payload(folder):
    check(folder.is_absolute() and folder.resolve() == folder and folder.is_dir(), "PACKAGE_ROOT")
    return {k: private(folder / k) for k in names}


def fingerprint(data):
    return sha(json.dumps({k: sha(v) for k, v in data.items()}, sort_keys=True).encode())


def deployed():
    return {k: private(v) for k, v in files().items()}


def slot_binding(raw, revision):
    from scripts.ops.scheduled_test_slots_v1.journal import assignments, selection

    spec = json.loads(raw)
    if "slots" in spec:
        chosen = selection(spec["slots"])
        exact = dict(revision=revision, slots=chosen)
    else:
        chosen = selection([a["slot"] for a in spec["assignments"] if a["enabled"] is True])
        exact = dict(revision=revision, assignments=assignments(chosen))
    check(json.dumps(spec, sort_keys=True) == json.dumps(exact, sort_keys=True), "PLAN")
    return chosen


def agent_role(label, args, revision, folder):
    """Match the actual entry point and arguments, including the research switch."""
    if label in labels[1:3]:
        expected = ["-m", "scripts.ops.admit_scheduled_learning_v1", "--approved-sha", revision]
        if label == labels[2]:
            expected.append("--research")
        check(args[2:] == expected + ["--serve"], "AGENT_ROLE")
    elif label == labels[3]:
        check(
            args[2:]
            == [
                "-m",
                "scripts.ops.scheduled_test_slots_v1.testnet",
                "--approved-sha",
                revision,
                "--template",
                str(folder / "testnet-v2.json"),
                "--serve",
            ],
            "DEMO_PATH",
        )
    elif label == labels[0]:
        check(
            len(args) == 6
            and args[2] == "-c"
            and args[3]
            == "import hashlib,sys,runpy\nfrom pathlib import Path\nf=Path(sys.argv[1])\n"
            "if f.resolve()!=f or hashlib.sha256(f.read_bytes()).hexdigest()!=sys.argv[2]:\n"
            "    raise SystemExit('LOCAL_RECEIVER_BINDING_CHANGED')\n"
            "runpy.run_path(str(f),run_name='__main__')",
            "ADAPTER_ENTRY",
        )


def disabled_demo():
    """Keep the seven-file comparison complete without shipping an executable demo job."""
    return plistlib.dumps(
        dict(Label=labels[3], Disabled=True, RunAtLoad=False, ProgramArguments=["/usr/bin/false"])
    )


def validate(folder, revision, expected):
    data = payload(folder)
    check(fingerprint(data) == expected, "RELEASE_DIGEST")
    root = Path(plistlib.loads(data[labels[0] + ".plist"])["WorkingDirectory"])
    check(
        root.is_absolute()
        and root.resolve() == root
        and command("git", "rev-parse", "HEAD", cwd=root) == revision
        and not command("git", "status", "--porcelain", cwd=root),
        "CHECKOUT",
    )
    for l in labels:
        if l == labels[3] and data[l + ".plist"] == disabled_demo():
            check(
                3 not in slot_binding(data["active-slots.json"], revision)
                and plistlib.loads(data[labels[0] + ".plist"])["EnvironmentVariables"].get(
                    "PEAK_TRADE_PAPER_ONLY"
                )
                == "1",
                "PAPER_SCOPE",
            )
            continue
        a = plistlib.loads(data[l + ".plist"])
        args = a["ProgramArguments"]
        check(
            a["Label"] == l
            and a["WorkingDirectory"] == str(root)
            and args[:2] == [str(root / "scripts/pt"), "-B"],
            "AGENT_ROOT",
        )
        agent_role(l, args, revision, folder)
        check(
            a.get("RunAtLoad") is True
            and a.get("StartInterval") == (300 if l == labels[-1] else 60),
            "AGENT_INTERVAL",
        )
        if l == labels[0]:
            check(
                args[4:] == [str(receiver / "receiver_host.py"), sha(data["receiver_host.py"])]
                and ('REV = "' + revision + '"').encode() in data["receiver_host.py"],
                "ADAPTER",
            )
        elif l == labels[-1]:
            check(
                args[2:] == [str(folder / "lieferkontrolle.py")]
                and revision.encode() in data["lieferkontrolle.py"],
                "MONITOR",
            )
    check(
        json.loads(data["active-slots.json"])["revision"]
        == json.loads(data["testnet-v2.json"])["repository_sha"]
        == revision,
        "PLAN",
    )
    slot_binding(data["active-slots.json"], revision)
    command("./scripts/pt", "runtime-check", cwd=root)
    command(
        "./scripts/pt",
        "-B",
        "-c",
        'from scripts.ops.scheduled_test_slots_v1 import host;host.clean_revision("'
        + revision
        + '");host.preflight()',
        cwd=root,
    )
    return data


def handoff_id(run, row):
    start = json.loads(row["binding"])["start"]
    check(
        row["run"] == run.id
        and row["state"] == "STARTING"
        and row["session"] == run.session(3)
        and 3 in row["requested"]
        and re.fullmatch("[a-f0-9]{64}", start),
        "HANDOFF_ID",
    )
    return sha(json.dumps([run.identity(), row], sort_keys=True, allow_nan=False).encode())


def match_handoff(c, expected, rev):
    from scripts.ops.scheduled_test_slots_v1.journal import Run, plan_for

    rows = c.execute(
        "SELECT r.id,r.source,r.first_attempt,r.deadline FROM runs r JOIN slot_plans_v1 p ON p.run=r.id WHERE p.state='STARTING'"
    ).fetchall()
    check(len(rows) == 1, "HANDOFF_COUNT")
    number, source, attempt, deadline = rows[0]
    run = Run(number, rev, json.loads(source)[-1], attempt)
    row = plan_for(c, run)
    check(run.identity() == source and handoff_id(run, row) == expected, "HANDOFF_CHANGED")
    return dict(
        number=number,
        revision=rev,
        deadline=deadline,
        source=sha(source.encode()),
        binding=sha(row["binding"].encode()),
    )


def confirmed_return(proof, rev):
    from scripts.ops.scheduled_test_slots_v1 import journal, testnet

    queue = journal.Journal(receiver / "receiver")
    check(queue.db.resolve() == queue.db and queue.db.is_file(), "JOURNAL")

    def snapshot():
        with closing(sqlite3.connect(queue.db.as_uri() + "?mode=ro", uri=True)) as c:
            c.row_factory = sqlite3.Row
            c.execute("BEGIN")
            original = c.execute("SELECT * FROM runs WHERE id=?", (proof["number"],)).fetchone()
            check(
                original
                and original["deadline"] == proof["deadline"]
                and sha(original["source"].encode()) == proof["source"],
                "HANDOFF_CHANGED",
            )
            run = journal.Run(
                proof["number"], rev, json.loads(original["source"])[-1], original["first_attempt"]
            )
            check(run.identity() == original["source"], "HANDOFF_REVISION")
            row = journal.plan_for(c, run)
            check(row and sha(row["binding"].encode()) == proof["binding"], "HANDOFF_CHANGED")
            return run, row, original["deadline"]

    run, row, deadline = snapshot()
    if row["state"] != "RETURNED":
        return False
    testnet.readback(queue, run, row, deadline, time.time())
    check(snapshot() == (run, row, deadline), "HANDOFF_CHANGED")
    return True


def idle(*, allow_queued=False, held_demo=None, handoff=None, rev=None):
    db = receiver / "receiver/jobs.sqlite"
    check(db.is_file() and db.resolve() == db, "JOURNAL")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN")
        proof = None
        if handoff is not None:
            check(held_demo is not None and allow_queued, "HANDOFF_LOCK")
            proof = match_handoff(c, handoff, rev)
        check([tuple(r) for r in c.execute("pragma quick_check")] == [("ok",)], "SQLITE")
        from scripts.ops.verify_scheduled_transition_i49_v1 import TERMINAL

        for slot, state in c.execute("select slot,state from jobs"):
            check(
                slot in TERMINAL
                and (
                    (allow_queued and state == "QUEUED")
                    or state in TERMINAL[slot]
                    or state in ("NOT_REQUESTED", "RETURNED", "RECONCILED", "BLOCKED", "EXPIRED")
                ),
                "OPEN_OR_UNCERTAIN",
            )
        if c.execute("select 1 from sqlite_master where name='slot_plans_v1'").fetchone():
            check(
                all(
                    (state == "STARTING" and handoff is not None)
                    or state in ("NOT_REQUESTED", "RETURNED", "EXPIRED")
                    or (allow_queued and state == "QUEUED")
                    for (state,) in c.execute("select state from slot_plans_v1")
                ),
                "DEMO_UNFINISHED",
            )
    for p in (receiver / "receiver").glob("slot-*.lock"):
        # Only the supervised pre-host scan owns this exact descriptor.
        if held_demo is not None and p.name == "slot-3.lock":
            check(file_id(p.stat()) == held_demo, "SLOT_LOCK_CHANGED")
            continue
        with p.open("rb") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return proof


def watch_paths(base, role):
    check(role in roles[:4], "WATCH_ROLE")
    return base / (role + ".watch.lock"), base / (role + ".watch.json")


# Only these operations can be retried from the authoritative journal or
# immutable inputs. The host wait has its own independent evidence checks.
REPLAY = {
    "test-slots": {"preflight", "sweep", "source", "enqueue"},
    "learning": {"preflight", "review", "admission_readback"},
    "research": {
        "preflight",
        "review",
        "admission_readback",
        "study_compute",
        "study_readback",
        "model_fit",
        "model_readback",
        "ols_training",
        "chain_readback",
    },
    "testnet": {"preflight", "plan_scan", "queued_preflight", "handoff_readback", "host_wait"},
}
_section = ContextVar("scheduled_section", default=None)


def bind_publication(report):
    """Tie a supervised worker's actual output to this one successful poll."""
    state = _section.get()
    if state is not None and state[0] == receiver:
        publication = state[-1]
        publication["output_id"] = os.urandom(16).hex()
        report.update(publication)
    return report


def supervised_demo(base, revision):
    state = _section.get()
    return state is not None and state[:3] == (base, "testnet", revision) and base == receiver


def host_plan(revision):
    check(
        not paused()
        and directory.resolve() == directory
        and directory.stat().st_uid == os.getuid()
        and directory.stat().st_mode & 0o077 == 0,
        "HOST_WATCH_DISABLED",
    )
    txn = directory / "transaction.json"
    check(
        not os.path.lexists(txn) or json.loads(private(txn))["phase"] == "ACCEPTED",
        "HOST_TRANSITION",
    )
    plan = json.loads(private(directory / "enabled.json"))
    item = permitted(plan, revision)
    data = payload(Path(item["path"]))
    check(
        fingerprint(data) == item["digest"] and all(data[k] == v for k, v in deployed().items()),
        "HOST_PACKAGE",
    )
    return plan


@contextmanager
def host_intervention(queue, run, row, plan):
    """Serialize host recovery with controller actions and share the role budget."""
    check(supervised_demo(queue.root.parent, run.sha), "HOST_WATCH_DISABLED")
    gated(plan, run.sha)
    manager = Launch()
    check(
        manager.bound(labels[3]) and manager.listing().get(labels[3]) == str(os.getpid()),
        "WORKER_CHANGED",
    )
    with (directory / "host-budget.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        marker = watch_paths(receiver, "testnet")[1]
        if marker.exists():
            pulse_now = json.loads(private(marker))
            check(
                not pulse_now.get("withdrawn") and pulse_now["pid"] == os.getpid(), "WORKER_CHANGED"
            )
        check(host_plan(run.sha) == plan, "HOST_PLAN_CHANGED")
        with closing(sqlite3.connect(queue.db.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            proof = match_handoff(db, handoff_id(run, row), run.sha)
        path = directory / "retries.json"
        retries = json.loads(private(path)) if path.exists() else {}
        now = time.time()
        role = retries.setdefault(labels[3], dict(since=now, attempts=[]))
        attempts = [v for v in role["attempts"] if now - v < 3600]
        check(len(attempts) < 3, "RESTART_LIMIT")
        check(role.setdefault("unresolved", proof) == proof, "HANDOFF_CHANGED")
        role["attempts"] = [*attempts, now]
        role["host_attempt"] = now
        yield lambda: dump(path, retries)


def file_id(stat):
    return [stat.st_dev, stat.st_ino]


@lru_cache(maxsize=1)
def boot_session():
    # A PID can be reused after a reboot. Use the kernel epoch, not wall time.
    linux = Path("/proc/sys/kernel/random/boot_id")
    value = (
        linux.read_text().strip()
        if linux.is_file()
        else subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "kern.bootsessionuuid"], text=True, timeout=5
        ).strip()
    )
    return str(UUID(value))


def pulse(role, revision, **extra):
    return dict(
        boot=boot_session(),
        pid=os.getpid(),
        role=role,
        revision=revision,
        at=time.time(),
        tick=os.urandom(16).hex(),
        **extra,
    )


@contextmanager
def work_section(base, role, revision, *, safe=lambda: True):
    """Keep the worker lock even while a narrower retryable phase is advertised."""
    from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

    lock, marker = watch_paths(base, role)
    fence = base / (role + ".phase.lock")
    require_nonlive_write_paths_v1(lock, marker, fence)
    with lock.open("ab") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        check(os.path.samestat(os.fstat(handle.fileno()), lock.stat()), "WATCH_LOCK")
        marker.unlink(missing_ok=True)
        publication = {}
        token = _section.set((base, role, revision, safe, fence, marker, publication))
        try:
            yield
        finally:
            _section.reset(token)
        if safe():
            # A successful poll precedes publication by the service loop.
            # Bind cold-start proof to a subsequent output, even after PID reuse.
            before = last_output(role, first=True) if base == receiver else None
            dump(marker, pulse(role, revision, before_output=before, **publication))


class PhaseOwnershipLost(BaseException):
    """Stop the worker even if its poll loop handles Exception and SystemExit."""


@contextmanager
def replay_point(phase, *, demo_lock=None, handoff=None):
    state = _section.get()
    if state is None:
        yield
        return
    base, role, revision, safe, fence, marker, _ = state
    check(phase in REPLAY[role], "UNSAFE_PHASE")
    if not safe():
        yield
        return
    extra = {"owner": file_id(watch_paths(base, role)[0].stat())}
    if role == "testnet" and phase != "preflight":
        path = base / "receiver/slot-3.lock"
        check(
            demo_lock is not None
            and path.resolve() == path
            and os.path.samestat(os.fstat(demo_lock.fileno()), path.stat()),
            "SLOT_LOCK_CHANGED",
        )
        fcntl.flock(demo_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        extra["demo_lock"] = file_id(path.stat())
        if phase in ("handoff_readback", "host_wait"):
            run, row = handoff
            check(run.sha == revision, "HANDOFF_REVISION")
            extra["handoff"] = handoff_id(run, row)
    with fence.open("ab") as handle:
        identity = file_id(os.fstat(handle.fileno()))
        check(identity == file_id(fence.stat()) and not os.path.lexists(marker), "PHASE_CONFLICT")
        record = pulse(role, revision, phase=phase, fence=identity, **extra)

        def heartbeat(stopping):
            # A frozen parent cannot refresh this record. Synchronize with the
            # external observer, including the final withdrawal before replace.
            now = time.time()
            if 0 <= now - record["at"] < 20 and stopping == record.get("stopping", False):
                return
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                if identity != file_id(fence.stat()) or json.loads(private(marker)) != record:
                    raise PhaseOwnershipLost("PHASE_OWNERSHIP_LOST")
                updated = dict(record, at=now, stopping=stopping)
                dump(marker, updated)
                record.update(updated)
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

        try:
            dump(marker, record)
            yield heartbeat if phase == "host_wait" else None
        finally:
            # Never proceed to a write while the supervisor is making its
            # decision. A changed permit must not be swallowed by a poll retry.
            try:
                fcntl.flock(handle, fcntl.LOCK_EX)
                check(
                    identity == file_id(fence.stat()) and json.loads(private(marker)) == record,
                    "PHASE_CHANGED",
                )
                marker.unlink()
            except Exception as exc:
                raise PhaseOwnershipLost("PHASE_OWNERSHIP_LOST") from exc


def require_held(path, identity):
    with path.open("rb") as f:
        check(path.resolve() == path and file_id(os.fstat(f.fileno())) == identity, "PHASE_CHANGED")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        raise ValueError("PHASE_OWNER_GONE")


def last_output(role, *, first=False):
    if role == "test-slots":
        path = receiver / "status.json"
    elif role == "testnet":
        path = receiver / "log/slot3.log"
    else:
        path = learning / "log" / (role + ".log")
    if first and path.resolve() == path and not os.path.lexists(path):
        return 0
    check(path.resolve() == path and path.is_file(), "WATCH_OUTPUT")
    return path.stat().st_mtime_ns


def host_observation(expected, rev):
    """Independently match the unique handoff, registration, budget and progress."""
    from scripts.ops.scheduled_test_slots_v1 import journal, testnet

    queue = journal.Journal(receiver / "receiver")
    check(queue.db.resolve() == queue.db and queue.db.is_file(), "JOURNAL")
    with closing(sqlite3.connect(queue.db.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        proof = match_handoff(db, expected, rev)
        source, attempt = db.execute(
            "select source,first_attempt from runs where id=?", (proof["number"],)
        ).fetchone()
        run = journal.Run(proof["number"], rev, json.loads(source)[-1], attempt)
        row = journal.plan_for(db, run)
    snapshot = testnet.parent_wait_snapshot(queue, run, row)
    return proof, sha(json.dumps(snapshot).encode())


def publication_matches(role, marker):
    expected = marker.get("output_id")
    if expected is None:
        # Receiver health independently checks its atomic PID-bound status.
        return True
    try:
        return latest(role).get("output_id") == expected
    except (ValueError, AttributeError, OSError):
        return False


def watch_stall(manager, label, pid, row, plan, rev, current, persist):
    role = roles[labels.index(label)]
    lock, marker = watch_paths(receiver, role)
    row.pop("waiting_exit", None)
    if not marker.exists():
        row.pop("suspect", None)
        return
    check(pid.isdigit() and int(pid) > 0, "WORKER_PID")
    raw = private(marker)
    pulse = json.loads(raw)
    phase = pulse.get("phase")
    if phase is not None:
        check(phase in REPLAY[role], "UNSAFE_PHASE")
        lock = receiver / (role + ".phase.lock")
    now = time.time()
    if pulse.get("boot") != boot_session():
        row["cold"] = True
        row.pop("suspect", None)
        return
    if (
        str(pulse["pid"]) != pid
        or pulse["revision"] != rev
        or pulse["role"] != role
        or not 0 <= now - pulse["at"]
    ):
        row.pop("suspect", None)
        return
    waiting = phase == "host_wait"
    if waiting and pulse.get("stopping"):
        row["waiting_exit"] = True
    if row.get("cold") and phase is None and now - pulse["at"] < 180:
        output = last_output(role, first=True)
        if (
            pulse.get("before_output") is not None
            and output != pulse["before_output"]
            and pulse["at"] <= output / 1e9 <= now
            and publication_matches(role, pulse)
        ):
            row.pop("cold")
    if pulse.get("withdrawn") and row.get("replacing", {}).get("pid") == pid:
        # An indeterminate launchd response cannot permit another in-flight
        # replacement or a write by the revoked worker.
        row.pop("suspect", None)
        return
    if now - pulse["at"] < 180:
        row.pop("suspect", None)
        pending = row.get("replacing")
        if phase is None and pending and pending["pid"] != pid and pulse["at"] >= pending["at"]:
            output = last_output(role)
            if (
                output != pending["output"]
                and 0 <= now - output / 1e9 < 180
                and publication_matches(role, pulse)
            ):
                row.pop("replacing")
        return
    output = last_output(role, first=phase == "preflight")
    if now - output / 1e9 < 180:
        row.pop("suspect", None)
        return
    seen = row.get("suspect", {})
    evidence = None
    if waiting:
        # A healthy child may still make progress while its parent is stuck.
        testnet_proof, evidence = host_observation(pulse["handoff"], rev)
    if (
        seen.get("digest") != sha(raw)
        or seen.get("output") != output
        or seen.get("host") != evidence
        or now < seen["at"]
    ):
        row["suspect"] = dict(digest=sha(raw), output=output, at=now, host=evidence)
        return
    if now - seen["at"] < 120:
        return
    check(len(row["attempts"]) < 3, "RESTART_LIMIT")
    with lock.open("rb") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not marker.exists() or private(marker) != raw:
            row.pop("suspect", None)
            return
        held_demo = None
        if phase is not None:
            check(file_id(os.fstat(handle.fileno())) == pulse["fence"], "PHASE_CHANGED")
            require_held(watch_paths(receiver, role)[0], pulse["owner"])
            if role == "testnet" and phase != "preflight":
                held_demo = pulse["demo_lock"]
                path = receiver / "receiver/slot-3.lock"
                require_held(path, held_demo)
        gated(plan, rev)
        handoff = pulse["handoff"] if phase == "handoff_readback" or waiting else None
        if handoff is not None:
            check(isinstance(handoff, str) and re.fullmatch("[a-f0-9]{64}", handoff), "HANDOFF_ID")
        if waiting:
            check(
                host_plan(rev) == plan
                and host_observation(handoff, rev) == (testnet_proof, evidence),
                "HOST_ADVANCED",
            )
            check(
                not plistlib.loads(current[label + ".plist"]).get("AbandonProcessGroup", False),
                "HOST_GROUP",
            )
            proof = testnet_proof
        else:
            proof = idle(allow_queued=True, held_demo=held_demo, handoff=handoff, rev=rev)
        check(manager.bound(label) and manager.listing().get(label) == pid, "WORKER_CHANGED")
        check(
            not paused()
            and deployed() == current
            and private(marker) == raw
            and os.path.samestat(os.fstat(handle.fileno()), lock.stat()),
            "BINDING_CHANGED",
        )
        if proof is not None:
            check(row.setdefault("unresolved", proof) == proof, "HANDOFF_CHANGED")
        row["attempts"].append(now)
        row["replacing"] = dict(pid=pid, at=now, output=output)
        row.pop("suspect", None)
        persist()
        # Launch by loaded label only. Hold the lock until launchd returns.
        check(
            manager.listing().get(label) == pid
            and last_output(role, first=phase == "preflight") == output
            and not paused()
            and json.loads(private(directory / "enabled.json")) == plan
            and permitted(plan, rev)
            and private(marker) == raw
            and deployed() == current,
            "WORKER_CHANGED",
        )
        if handoff is not None:
            require_held(path, held_demo)
            if waiting:
                check(
                    host_observation(handoff, rev) == (proof, evidence) and private(marker) == raw,
                    "HOST_ADVANCED",
                )
            else:
                check(
                    idle(allow_queued=True, held_demo=held_demo, handoff=handoff, rev=rev) == proof,
                    "HANDOFF_CHANGED",
                )
            check(
                not paused()
                and json.loads(private(directory / "enabled.json")) == plan
                and permitted(plan, rev),
                "CHANGED",
            )
        if phase is not None:
            # Even a timed-out launch request must fence the original poll.
            dump(marker, dict(pulse, withdrawn=True))
        manager.replace(label)


def delivery_health(folder, revision, pid, now):
    # A launchd interval worker normally has no PID between successive checks.
    try:
        if pid != "-":
            start = json.loads(private(folder / "Kontrolllauf.json"))
            if not (
                str(start["pid"]) == pid
                and start["revision"] == revision
                and 0 <= now - start["start"] <= 255
            ):
                return "DELIVERY_STALLED"
        result = json.loads(private(folder / "Lieferstatus.json"))
        stamp = datetime.fromisoformat(result["utc"].replace("Z", "+00:00"))
        if not (
            result["revision"] == revision
            and stamp.tzinfo is not None
            and 0 <= now - stamp.timestamp() <= 555
            and type(result["pid"]) is int
            and result["pid"] > 0
            and result["authority"] == "NONE"
            and result["scope"] == "RECEIVER_AND_DELIVERY_ONLY"
            and len(result["days"]) == 31
            and isinstance(result["attention"], list)
        ):
            return "DELIVERY_STALE"
        if any(a.startswith("READBACK_INCOMPLETE") for a in result["attention"]):
            return "DELIVERY_INCOMPLETE"
        return "CURRENT"
    except (OSError, ValueError, TypeError, LookupError, AttributeError, OverflowError):
        return "DELIVERY_UNVERIFIED"


class Launch:
    active = labels

    def configure(self, item, data, rev):
        slots = slot_binding(data["active-slots.json"], rev)
        paper = item.get("paper_only", False)
        check(type(paper) is bool and (not paper or 3 not in slots), "PAPER_PLAN")
        if labels[0] + ".plist" in data:
            env = plistlib.loads(data[labels[0] + ".plist"]).get("EnvironmentVariables", {})
            check(env.get("PEAK_TRADE_PAPER_ONLY") == ("1" if paper else None), "PAPER_SCOPE")
            collection = b"erhebung.poll(" in data.get("receiver_host.py", b"")
            check(
                env.get("PEAK_TRADE_COLLECTION_ONLY") == ("1" if collection else None)
                and collection == ("collection" in item)
                and (
                    not collection
                    or (paper and slots == [2] and not {"study", "development"}.intersection(item))
                ),
                "COLLECTION_SCOPE",
            )
            dev = b"entwicklungsbetrieb.poll(" in data.get("receiver_host.py", b"")
            check(
                env.get("PEAK_TRADE_DEVELOPMENT_ONLY") == ("1" if dev else None)
                and dev == ("development" in item)
                and (not dev or (paper and slots == [1, 2] and "study" not in item)),
                "DEVELOPMENT_SCOPE",
            )
        self.active = labels[:3] + labels[4:] if paper else labels
        self.monitor = Path(item["path"])
        self.release = item

    def drain(self):
        # The old revision has already refused the new main. Never interrupt a running study.
        from scripts.ops import verify_scheduled_transition_i49_v1 as audit

        _, records, pending = audit.snapshot(audit.j.Journal(receiver / "receiver"), time.time())
        check(not pending, "OPEN_OR_UNCERTAIN")
        state = json.loads((receiver / "status.json").read_bytes())
        listing = self.listing()
        check(
            set(listing) == set(self.active)
            and str(state.get("pid")) == listing[labels[0]]
            and state.get("reason") == "MAIN_REVISION_MISMATCH"
            and state.get("revision") != head()
            and 0 <= time.time() - datetime.fromisoformat(state["utc"]).timestamp() < 180,
            "WAIT_RECEIVER",
        )
        for role in ("learning", "research"):
            report = latest(role)
            check(
                report.get("status") == "BLOCKED"
                and report.get("reason") == "SCHEDULED_LEARNING_PAUSED_OR_STALE",
                "WAIT_CONSUMER",
            )

        previous = json.loads(private(receiver / "receiver/active-slots.json"))["revision"]
        check(previous == state["revision"], "DRAIN_REVISION")
        self.check_study(previous)
        return transfer(previous, records)

    def check_study(self, previous):
        if "study" in getattr(self, "release", {}):
            from scripts.ops.autonomy_control_v1.studien import require_drained
            from scripts.ops.scheduled_test_slots_v1.journal import Journal

            require_drained(Journal(receiver / "receiver"), previous)

    def listing(self):
        return {
            parts[-1]: parts[0]
            for line in command("launchctl", "list").splitlines()
            if len(parts := line.split()) == 3 and parts[-1] in labels
        }

    def stop(self):
        for label in labels:
            if label in self.listing():
                command("launchctl", "bootout", domain + "/" + label)
        check(not self.listing(), "NOT_STOPPED")

    def start(self, *, check_release):
        for l in reversed(self.active):
            check_release()
            check(not paused(), "PAUSED")
            command("launchctl", "bootstrap", domain, str(agents / (l + ".plist")))

    def repair(self, label):
        # A missing or administratively disabled service is never enabled.
        check(self.listing().get(label) == "-", "NOT_EXITED")
        check(not paused(), "PAUSED")
        command("launchctl", "kickstart", domain + "/" + label)

    def replace(self, label):
        check(not paused(), "PAUSED")
        command("launchctl", "kickstart", "-k", "-p", domain + "/" + label)

    def bound(self, label):
        cfg = plistlib.loads(private(agents / (label + ".plist")))
        info = command("launchctl", "print", domain + "/" + label)
        return (
            "\targuments = {\n"
            + "".join("\t\t" + arg + "\n" for arg in cfg["ProgramArguments"])
            + "\t}\n"
        ) in info

    def health(self, rev):
        listing = self.listing()
        if set(listing) != set(getattr(self, "active", labels)) or not all(
            listing[x].isdigit() and self.bound(x) for x in getattr(self, "active", labels)[:-1]
        ):
            return False
        self.delivery = delivery_health(self.monitor, rev, listing[labels[-1]], time.time())
        if self.delivery != "CURRENT" or not self.bound(labels[-1]):
            return False
        status = json.loads((receiver / "status.json").read_bytes())
        self.processing = processing_status(rev, manager=self)
        if "study" in getattr(self, "release", {}):
            from scripts.ops.autonomy_control_v1 import aufsicht, studien
            from scripts.ops.scheduled_test_slots_v1.journal import Journal

            campaign = studien.enrollment(Journal(receiver / "receiver"), rev)
            check(campaign is not None, "STUDY_RELEASE")
            self.study = sorted(aufsicht.study_state(campaign, time.time_ns()))
        return (
            status.get("state") == "POLL_OK"
            and status.get("revision") == rev
            and str(status.get("pid")) == listing[labels[0]]
            and 0
            <= time.time()
            - datetime.fromisoformat(status["utc"].replace("Z", "+00:00")).timestamp()
            <= 180
        )


def run_facts():
    """One read transaction binds role receipts to the original jobs and slot plan."""
    from scripts.ops.scheduled_test_slots_v1.journal import Journal, Run, plan_for

    db = receiver / "receiver/jobs.sqlite"
    check(db.is_file() and db.resolve() == db, "JOURNAL")
    facts = {}
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN")
        for record in c.execute("SELECT * FROM runs ORDER BY id"):
            number, raw, attempt = record["id"], record["source"], record["first_attempt"]
            source = json.loads(raw)
            run = Run(number, source[-2], source[-1], attempt)
            check(run.identity() == raw and re.fullmatch("[a-f0-9]{40}", run.sha), "RUN_IDENTITY")
            jobs = Journal._verify(c, run)
            plan = plan_for(c, run)
            requested = set(plan["requested"] if plan else jobs)
            if plan:
                jobs[3] = plan
            states = {}
            for slot, row in jobs.items():
                state = row["state"]
                if slot not in requested:
                    check(state in ("QUEUED", "NOT_REQUESTED", "EXPIRED"), "UNREQUESTED_JOB")
                    state = "NOT_REQUESTED"
                    # sweep may expire a never-requested sibling. That cannot
                    # change the identity of the selected original returns.
                    jobs[slot] = dict(session=row["session"], state=state)
                states[str(slot)] = (state, row["session"])
            binding = sha(
                json.dumps([dict(record), jobs], sort_keys=True, allow_nan=False).encode()
            )
            fact = dict(revision=run.sha, binding=binding, states=states)
            # Only a never-started, expired demo plan can be isolated. Prove
            # that every bit except its expiry timestamp is unchanged.
            if (
                plan
                and plan["state"] == "EXPIRED"
                and plan["binding"] is None
                and plan["result"] is None
            ):
                normalized = {**jobs, 3: dict(plan, updated=None)}
                fact["expiry_scope"] = sha(
                    json.dumps([dict(record), normalized], sort_keys=True, allow_nan=False).encode()
                )
            facts[str(number)] = fact
    return facts


def carried_runs(rev, facts, *, changed=None, quarantined=None):
    path = directory / "transaction.json"
    if not os.path.lexists(path):
        return {}
    txn = json.loads(private(path))
    if txn["phase"] not in ("ACCEPTED", "PROBATION") or txn["revision"] != rev:
        return {}
    valid = {}
    for number, record in txn.get("continuations", {}).items():
        fact = facts.get(number)
        if fact and record["binding"] == fact["binding"] and record["revision"] == fact["revision"]:
            valid[number] = record
        else:
            if (
                quarantined is not None
                and record.get("quarantine")
                and fact
                and record.get("expiry_scope") == fact.get("expiry_scope")
                and fact.get("expiry_scope")
            ):
                quarantined.add(number)
                continue
            check(changed is not None, "CONTINUATION_CHANGED")
            changed.add(number)
    return valid


def origin(fact):
    return {k: fact[k] for k in ("revision", "binding", "expiry_scope") if k in fact}


def continuations(rev, *, changed=None, quarantined=None):
    """Only supervised offline consumers may reopen exactly the drained sources."""
    path = directory / "transaction.json"
    if not os.path.lexists(path):
        return {}
    txn = json.loads(private(path))
    if not txn.get("continuations"):
        return {}
    check(
        txn["revision"] == rev and txn["phase"] in ("PROBATION", "ACCEPTED"),
        "CONTINUATION_TRANSITION",
    )
    plan = json.loads(private(directory / "enabled.json"))
    item = permitted(plan, rev)
    check(
        item == txn["release"]
        and fingerprint(deployed()) == txn["target"]
        and fingerprint(payload(Path(item["path"]))) == item["digest"]
        and not paused(),
        "CONTINUATION_BINDING",
    )
    return {
        k: v["revision"]
        for k, v in carried_runs(rev, run_facts(), changed=changed, quarantined=quarantined).items()
    }


def consumer_revision(base, run):
    """Separate the producer's immutable source from the currently executing reader."""
    section = _section.get()
    if section is None or section[2] == run.sha:
        return run.sha
    root, role, revision, *_ = section
    check(
        root == base == receiver
        and role in ("learning", "research")
        and continuations(revision, changed=set()).get(str(run.id)) == run.sha,
        "CONTINUATION_SOURCE",
    )
    return revision


def verified_origin(base, run, experiment):
    """Only readers on this run's supervised handoff path may originate its experiment."""
    reader = consumer_revision(base, run)
    if experiment in (reader, run.sha):
        return reader
    check(reader != run.sha, "RESEARCH_ORIGIN_CHANGED")
    txn = json.loads(private(directory / "transaction.json"))
    record = txn["continuations"][str(run.id)]
    readers = record.get("readers", [])
    check(
        txn["revision"] == reader
        and record["revision"] == run.sha
        and isinstance(readers, list)
        and experiment in readers,
        "RESEARCH_ORIGIN_CHANGED",
    )
    return reader


def transfer(rev, records):
    facts = run_facts()
    changed = set()
    inherited = carried_runs(rev, facts, changed=changed)
    receipts = [poll_receipts(role, rev) for role in ("learning", "research")]
    carry = {}
    check(set(facts) == {str(n) for n in records}, "DRAIN_CHANGED")
    if changed:
        originals = json.loads(private(directory / "transaction.json"))["continuations"]
        for number in changed:
            prior = originals[number]
            fact = facts.get(number)
            check(
                fact
                and fact.get("expiry_scope")
                and prior.get("expiry_scope") == fact["expiry_scope"]
                and fact["revision"] == prior["revision"]
                and (
                    prior.get("quarantine")
                    or all(r.get(number) == prior["binding"] for r in receipts)
                ),
                "CONTINUATION_CHANGED",
            )
            # Preserve the old binding. Never issue a receipt for the changed one.
            carry[number] = dict(prior, quarantine=True)
    for number, fact in facts.items():
        row = records[int(number)]
        check(
            row["revision"] == fact["revision"]
            and row["states"] == {k: v[0] for k, v in fact["states"].items()},
            "DRAIN_CHANGED",
        )
        if number in changed or (fact["revision"] != rev and number not in inherited):
            continue
        if not all(r.get(number) == fact["binding"] for r in receipts):
            carry[number] = origin(fact)
            if number in inherited:
                # A reader may itself have created the first experiment for an older run.
                readers = inherited[number].get("readers", [])
                carry[number]["readers"] = list(dict.fromkeys([*readers, rev]))
    return carry


def poll_receipts(role, rev):
    path = directory / (role + "-completed.json")
    if not os.path.lexists(path):
        return {}
    saved = json.loads(private(path))
    return saved["runs"] if saved["revision"] == rev else {}


def record_poll(role, report):
    """Persist only bound completion digests. Never copy payloads into control state."""
    if not report["runs"]:
        return
    rev = report["revision"]
    facts = run_facts()
    changed = set()
    carried = carried_runs(rev, facts, changed=changed)
    saved = poll_receipts(role, rev)
    updated = saved.copy()
    for number, slots in report["runs"].items():
        key = str(number)
        fact = facts.get(key)
        if key in changed or not fact or (fact["revision"] != rev and key not in carried):
            continue
        late = saved.get(key) == fact["binding"] and role == "research"
        if bound_outcome(fact, slots, role == "research", late) == "FINISHED":
            updated[key] = fact["binding"]
        else:
            updated.pop(key, None)
    if updated != saved:
        from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

        path = directory / (role + "-completed.json")
        require_nonlive_write_paths_v1(path)
        dump(path, dict(revision=rev, runs=updated))


def bound_outcome(fact, slots, research, late=False):
    """Transport success never overrides slot selection or the journal's state."""
    if not isinstance(slots, dict) or not slots or "status" in slots:
        return "BLOCKED"
    states = fact["states"]
    if set(slots) != set(states) and not (late and set(slots) <= {"1", "4"}):
        return "UNVERIFIED"
    active = False
    completed = {}
    for key, rows in slots.items():
        if key not in states or not isinstance(rows, list) or not rows:
            return "BLOCKED"
        state, session = states[key]
        for row in rows:
            if not isinstance(row, dict) or row.get("session", session) != session:
                return "BLOCKED"
            status = row.get("status")
            if state != "NOT_REQUESTED" and row.get("job_state", state) != state:
                return "BLOCKED"
            if (state == "NOT_REQUESTED") != (status == "NOT_REQUESTED"):
                return "BLOCKED"
            if state == "NOT_REQUESTED":
                continue
            if state in ("QUEUED", "PREPARING", "STARTING", "WAIT_START"):
                if status != (state if key == "3" else "NO_CONFIRMED_RETURN"):
                    return "BLOCKED"
                active = True
                continue
            if key == "3":
                expected = {"RETURNED": "TESTNET_DIAGNOSTIC", "EXPIRED": "EXPIRED"}.get(state)
                if not expected or status != expected:
                    return "BLOCKED"
            elif (
                state == "EXPIRED"
                and status == "NO_CONFIRMED_RETURN"
                and row.get("reason") == "TEST_START_WINDOW_ENDED"
            ):
                continue
            elif state not in ("RETURNED", "RECONCILED"):
                reason = str(row.get("reason", "")).split(":")[0]
                if status != "NO_CONFIRMED_RETURN" or reason != state:
                    return "BLOCKED"
            elif status in ("NO_CONFIRMED_RETURN", "EXPIRED", "TESTNET_DIAGNOSTIC") or (
                key in ("1", "4") and status in ("NO_FILL", "PAPER_BLOCKED", "OPEN_POSITION_ONLY")
            ):
                return "BLOCKED"
        if state == "EXPIRED" and key != "3":
            completed[key] = [dict(row, reason="EXPIRED") for row in rows]
        elif state not in ("QUEUED", "PREPARING", "STARTING", "WAIT_START"):
            completed[key] = rows
    result = outcome(completed, research) if completed else "FINISHED"
    return "ACTIVE" if active and result != "BLOCKED" else result


def outcome(slots, research):
    from scripts.ops.admit_scheduled_learning_v1 import _finished, _stamp

    if not isinstance(slots, dict) or not slots:
        return "BLOCKED"
    waiting = False
    for key, rows in slots.items():
        if key not in ("1", "2", "3", "4", "5") or not isinstance(rows, list) or not rows:
            return "BLOCKED"
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("status"), str):
                return "BLOCKED"
            if any(
                row.get(name, {}).get("status") == "UNAVAILABLE"
                for name in ("market_delivery", "rejection_feedback")
            ):
                return "BLOCKED"
            if _finished(key, [row], research=research):
                continue
            if row["status"] == "O4_PENDING" and key in ("1", "4"):
                if _stamp(row["due"]) > time.time():
                    waiting = True
                    continue
            if row["status"] == "WAITING_FOR_ADMISSION" and research and key != "3":
                waiting = True
                continue
            if row["status"] == "NO_CONFIRMED_RETURN":
                from scripts.ops.verify_scheduled_transition_i49_v1 import TERMINAL

                if row.get("reason", "").split(":")[0] in TERMINAL.get(int(key), set()) | {
                    "EXPIRED"
                }:
                    continue
            return "BLOCKED"
    return "WAITING" if waiting else "FINISHED"


def evidence_levels(slots):
    """Per original result, distinguish processing, measurement, learning and use.
    A scheduled report by itself never proves deployment or economic approval.
    """
    result = {}
    for slot, items in slots.items():
        counts = dict(
            processed=0,
            measured=0,
            learned=0,
            forecast_changed=0,
            applied=0,
            economically_confirmed=0,
        )
        result[slot] = counts
        for row in items:
            if row["status"] == "NOT_REQUESTED":
                continue
            counts["processed"] += 1
            if row["status"] != "RESEARCH_VERIFIED":
                continue
            if slot in ("2", "5"):
                counts["measured"] += int(
                    row.get("double_play_study", {}).get("status") == "SCORED"
                )
                continue
            p = row.get("prospective", {})
            if slot not in ("1", "4") or p.get("status") not in (
                "OLS_MEASURED",
                "BENCHMARK_MEASURED",
            ):
                continue
            counts["measured"] += 1
            online = p.get("online", {})
            consumed = online.get("distribution", {}).get("consumption")
            if (
                consumed
                and consumed["prior"] != consumed["current"]
                and consumed["prediction_change"]
            ):
                counts["forecast_changed"] += 1
            if slot == "1" and online.get("training") and online.get("parameters_changed"):
                counts["learned"] += 1
    return result


def processing_status(rev, *, manager=None):
    facts = run_facts()
    quarantined = set()
    carried = carried_runs(rev, facts, quarantined=quarantined)
    scope = {k: v for k, v in facts.items() if v["revision"] == rev or k in carried}
    path = directory / "processing.json"
    previous = json.loads(private(path)) if path.exists() else {}
    same = previous.get("revision") == rev
    state = previous["roles"] if same else {}
    bindings = previous.get("bindings", {}) if same else {}
    levels = {
        k: v
        for k, v in previous.get("levels", {}).items()
        if same and k in scope and bindings.get(k) == scope[k]["binding"] and k not in quarantined
    }
    for role in ("learning", "research"):
        report = latest(role)
        check(
            report.get("revision") == rev
            and "status" not in report
            and isinstance(report.get("runs"), dict),
            "PROCESSING_UNVERIFIED",
        )
        runs = state.setdefault(role, {})
        saved = poll_receipts(role, rev)
        for number in quarantined:
            runs[number] = "BLOCKED"
        for number, fact in scope.items():
            if bindings.get(number) != fact["binding"]:
                runs[number] = "UNVERIFIED"
            if number not in report["runs"] and saved.get(number) == fact["binding"]:
                runs[number] = "FINISHED"
        for number, slots in report["runs"].items():
            if number in quarantined:
                continue
            if number not in scope:
                if (
                    number in facts
                    and isinstance(slots, dict)
                    and slots.get("status") == "BLOCKED"
                    and slots.get("reason") in ("MANUAL_REVISION", "SCHEDULED_TEST_SOURCE_REJECTED")
                ):
                    # A transient lookup failure is superseded by verified exclusion.
                    runs.pop(number, None)
                    continue
                runs[number] = "BLOCKED"
                continue
            late = role == "research" and runs.get(number) == "FINISHED"
            runs[number] = bound_outcome(scope[number], slots, role == "research", late)
            if role == "research":
                if runs[number] == "FINISHED":
                    levels[number] = evidence_levels(slots)
                else:
                    levels.pop(number, None)
        check(not (set(bindings) - set(scope)), "PROCESSING_SOURCE_LOST")
    dump(
        path,
        dict(
            revision=rev,
            roles=state,
            levels=levels,
            bindings={k: v["binding"] for k, v in scope.items()},
        ),
    )
    if manager is not None:
        # A known failure in inherited research remains visible. It is not
        # evidence that this installation or a new job has failed.
        manager.quarantined = sorted(quarantined)
        manager.only_quarantine = bool(quarantined) and all(
            number in quarantined or value in ("ACTIVE", "WAITING", "FINISHED")
            for runs in state.values()
            for number, value in runs.items()
        )
        manager.inherited_block = bool(carried or quarantined) and all(
            number in carried or number in quarantined or value in ("ACTIVE", "WAITING", "FINISHED")
            for runs in state.values()
            for number, value in runs.items()
        )
    values = {value for runs in state.values() for value in runs.values()}
    for value in ("BLOCKED", "UNVERIFIED", "ACTIVE", "WAITING"):
        if value in values:
            return "PROCESSING_" + value
    return "PROCESSING_FINISHED" if values else "NO_CURRENT_WORK"


def readiness(manager, rev, ready):
    if not manager.health(rev):
        return "WAIT_HEALTH" if ready == "ACCEPTED" else "CHECK_SERVICES"
    result = getattr(manager, "processing", "NO_CURRENT_WORK")
    return ready if result in ("PROCESSING_FINISHED", "NO_CURRENT_WORK") else result


def permitted(plan, rev):
    check(
        plan["scope"] == "LOCAL_SCHEDULED_TEST_SERVICES_V1"
        and type(plan["expires"]) is int
        and time.time() < plan["expires"]
        and re.fullmatch("[a-f0-9]{40}", rev)
        and rev in plan["releases"],
        "NO_CURRENT_APPROVAL",
    )
    return plan["releases"][rev]


def gated(plan, rev):
    check(json.loads(private(directory / "enabled.json")) == plan and head() == rev, "CHANGED")
    return permitted(plan, rev)


def paused():
    return any(os.path.lexists(p / "PAUSE") for p in (receiver, learning))


def restore(manager, txn):
    # A previous main may no longer be admissible. Restore its files, never run it blindly.
    backup = {k: base64.b64decode(txn["backup"][k], validate=True) for k in files()}
    check(fingerprint(backup) == txn["before"], "RESTORE")
    for k, data in deployed().items():
        check(sha(data) in {sha(backup[k]), txn["after"][k]}, "EXTERNAL_EDIT")
    idle()
    check(not paused(), "PAUSED")
    manager.stop()
    idle()
    for k, p in files().items():
        old = backup[k]
        check(sha(private(p)) in {sha(old), txn["after"][k]}, "EXTERNAL_EDIT")
        check(not paused(), "PAUSED")
        save(p, old)
    check(fingerprint(deployed()) == txn["before"], "RESTORE")
    txn["phase"] = "HELD"
    dump(directory / "transaction.json", txn)
    return "ROLLED_BACK_STOPPED"


def probation(manager, txn, gate, journal):
    rev = txn["revision"]

    def rollback(reason):
        txn.update(phase="ROLLBACK_PENDING", reason=reason)
        dump(journal, txn)
        return restore(manager, txn)

    def authorized():
        try:
            plan = json.loads(private(gate))
            item = permitted(plan, rev)
            return (
                item == txn.get("release")
                and fingerprint(payload(Path(item["path"]))) == item["digest"]
            )
        except (ValueError, TypeError, KeyError, OSError):
            return False

    for final in (False, True):
        if paused():
            return "OPERATOR_PAUSE"
        if not authorized():
            return rollback("APPROVAL_WITHDRAWN_OR_CHANGED")
        if time.time() >= txn["deadline"]:
            # A failed health check may require rollback, but never drop
            # supervision while a live job prevents safe restoration.
            try:
                idle()
            except ValueError as exc:
                if str(exc) not in ("DEMO_UNFINISHED", "OPEN_OR_UNCERTAIN"):
                    raise
            else:
                return rollback("DEADLINE")
        if head() != rev:
            return rollback("MAIN_CHANGED")
        check(fingerprint(deployed()) == txn["target"], "CHANGED_BINDING")
        if not final:
            retries, old = retry_state(False)
            if isinstance(manager, Launch):
                manager.configure(txn["release"], deployed(), rev)
            pending = supervise(manager, json.loads(private(gate)), rev, deployed(), retries, old)
            if pending:
                return pending
            result = readiness(manager, rev, "ACCEPTED")
            inherited_failure = result == "PROCESSING_BLOCKED" and getattr(
                manager, "inherited_block", False
            )
            if not inherited_failure and result not in (
                "ACCEPTED",
                "PROCESSING_WAITING",
                "PROCESSING_ACTIVE",
            ):
                return result
    if paused():
        return "OPERATOR_PAUSE"
    if not authorized():
        return rollback("APPROVAL_OR_DEADLINE")
    txn["phase"] = "ACCEPTED"
    dump(journal, txn)
    # Acceptance concerns the release only. The processing status and
    # individual quarantine remain visible on this and every subsequent tick.
    return (
        result
        if inherited_failure and not getattr(manager, "only_quarantine", False)
        else "ACCEPTED"
    )


def hot_rollback(db):
    """Only SQLite can identify and undo an interrupted DELETE transaction."""
    sidecar = db.with_name(db.name + "-journal")
    if not os.path.lexists(sidecar):
        return False
    from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

    require_nonlive_write_paths_v1(db, sidecar)
    for path in (db, sidecar):
        check(
            path.resolve() == path
            and path.is_file()
            and path.stat().st_nlink == 1
            and path.stat().st_uid == os.getuid(),
            "SQLITE_ROLLBACK_PATH",
        )
    check(
        not any(os.path.lexists(str(db) + suffix) for suffix in ("-wal", "-shm")),
        "SQLITE_JOURNAL_MODE",
    )
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0)) as reader:
            reader.execute("PRAGMA schema_version").fetchone()
    except sqlite3.OperationalError as error:
        # SQLITE_READONLY_ROLLBACK. 3.10 does not expose extended result codes.
        code = getattr(error, "sqlite_errorcode", None)
        if code == 776 or (code is None and str(error) == "attempt to write a readonly database"):
            return True
        raise
    return False


def recover_boot(old, rev):
    """Discard volatile suspicions, retaining retry limits and external custody."""
    from scripts.ops.scheduled_test_slots_v1 import journal

    boot = boot_session()
    if old.get("boot") == boot:
        return
    previous = bool(old)
    db = receiver / "receiver/jobs.sqlite"
    check(db.is_file() and db.resolve() == db, "JOURNAL")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as c:
        c.row_factory = sqlite3.Row
        c.execute("BEGIN")
        check([tuple(r) for r in c.execute("pragma quick_check")] == [("ok",)], "SQLITE")
        if journal.has_plans(c):
            active = c.execute("SELECT * FROM slot_plans_v1 WHERE state='STARTING'").fetchall()
            check(len(active) <= 1, "HANDOFF_COUNT")
            if active:
                number = active[0]["run"]
                source, attempt = c.execute(
                    "SELECT source,first_attempt FROM runs WHERE id=?", (number,)
                ).fetchone()
                run = journal.Run(number, rev, json.loads(source)[-1], attempt)
                expected = handoff_id(run, journal.plan_for(c, run))
                proof = match_handoff(c, expected, rev)
                demo = old.setdefault(labels[3], dict(since=time.time(), attempts=[]))
                check(demo.setdefault("unresolved", proof) == proof, "HANDOFF_CHANGED")
    for label in labels[:4]:
        role = old.setdefault(label, dict(since=time.time(), attempts=[]))
        for key in ("suspect", "replacing", "waiting_exit"):
            role.pop(key, None)
        role["since"] = time.time()
        if previous:
            role["cold"] = True
    old["boot"] = boot


def supervise(manager, plan, rev, current, retries, old, busy=False, *, draining=False):
    # Wait for the operating system's own restart interval before intervening.
    listing = manager.listing()
    active = getattr(manager, "active", labels)
    check(set(listing) == set(active), "SERVICE_UNLOADED")
    if old.get("boot") != boot_session():
        if hot_rollback(receiver / "receiver/jobs.sqlite"):
            from scripts.ops.scheduled_test_slots_v1.journal import Journal

            gated(plan, rev)
            check(not paused() and deployed() == current, "BINDING_CHANGED")
            with Journal(receiver / "receiver").transaction() as db:
                check(db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "SQLITE")
        recover_boot(old, rev)
        dump(retries, old)
    failures = []
    for label in labels[:3] if busy or draining else active[:-1]:
        now = time.time()
        row = old.setdefault(label, dict(since=now, attempts=[]))
        row["attempts"] = [x for x in row["attempts"] if now - x < 3600]
        if listing[label] != "-":
            row["since"] = now
            if draining:
                continue
            try:
                watch_stall(
                    manager,
                    label,
                    listing[label],
                    row,
                    plan,
                    rev,
                    current,
                    lambda: dump(retries, old),
                )
            except (
                ValueError,
                OSError,
                subprocess.SubprocessError,
                KeyError,
                TypeError,
            ) as error:
                # An interrupted observation is not continuous evidence.
                row.pop("suspect", None)
                failures.append(
                    str(error)
                    if type(error) is ValueError and re.fullmatch("[A-Z_]+", str(error))
                    else "WATCH_UNVERIFIED"
                )
            continue
        row.pop("suspect", None)
        # A backwards wall clock must not postpone observation for hours.
        # Keep future reservations charged until their original expiry.
        row["since"] = min(row["since"], now)
        if now - row["since"] < 120:
            continue
        if len(row["attempts"]) >= 3:
            failures.append("RESTART_LIMIT")
            continue
        gated(plan, rev)
        check(not paused(), "PAUSED")
        row["attempts"].append(now)
        row["since"] = now
        dump(retries, old)
        check(deployed() == current and not paused(), "BINDING_CHANGED")
        try:
            if draining:
                check(
                    manager.bound(label) and manager.listing().get(label) == "-", "WORKER_CHANGED"
                )
                gated(plan, rev)
                check(not paused() and deployed() == current, "BINDING_CHANGED")
            manager.repair(label)
        except (ValueError, OSError, subprocess.SubprocessError):
            failures.append("RESTART_FAILED")
    dump(retries, old)
    if failures:
        raise ValueError(failures[0])
    if draining:
        return "WAIT_DRAIN_RESTART"
    if busy:
        return "HOST_BUDGET_BUSY"
    if old.setdefault(labels[3], dict(since=time.time(), attempts=[])).get("waiting_exit"):
        return "WAIT_HOST_EXIT"
    if any(old[l].get("cold") for l in active[:-1]):
        return "WAIT_BOOT_PROOF"
    if any(old[l].get("replacing") for l in active[:-1]):
        return "WAIT_RESTART_PROOF"
    if any(old[l].get("suspect") for l in active[:-1]):
        return "WATCH_STALLED"
    demo = old[labels[3]]
    if "unresolved" in demo:
        if not confirmed_return(demo["unresolved"], rev):
            return "WAIT_HANDOFF_RECONCILIATION"
        del demo["unresolved"]
        dump(retries, old)
    return None


def cycle(manager):
    if paused():
        return "OPERATOR_PAUSE"
    with (directory / "host-budget.lock").open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return control_cycle(manager, busy=True)
        return control_cycle(manager, busy=False)


def retry_state(busy):
    # Only a host intervention can own the budget concurrently with main().
    # Keep the other three roles durable without overwriting its reservation.
    path = directory / "retries.json"
    side = directory / "independent-retries.json"
    original = json.loads(private(path)) if path.exists() else {}
    if side.exists():
        independent = json.loads(private(side))
        if busy:
            return side, independent
        for label in labels[:3]:
            if label in independent:
                original[label] = independent[label]
        dump(path, original)
        side.unlink()
    return (side if busy else path), original


def control_cycle(manager, *, busy):
    gate = directory / "enabled.json"
    journal = directory / "transaction.json"
    if paused():
        return "OPERATOR_PAUSE"
    txn = json.loads(private(journal)) if os.path.lexists(journal) else None
    if busy and txn and txn["phase"] != "ACCEPTED":
        return "HOST_BUDGET_BUSY"
    if txn and txn["phase"] == "HELD":
        return "REVIEW_REQUIRED"
    if txn and txn["phase"] in ("INSTALLING", "ROLLBACK_PENDING"):
        return restore(manager, txn)
    if txn and txn["phase"] == "PROBATION":
        return probation(manager, txn, gate, journal)
    if not os.path.lexists(gate):
        return "NOT_ENABLED"
    plan = json.loads(private(gate))
    rev = head()
    item = permitted(plan, rev)
    folder = Path(item["path"])
    data = payload(folder)
    check(fingerprint(data) == item["digest"], "PACKAGE_CHANGED")
    current = deployed()
    target = {k: data[k] for k in current}
    retries, old = retry_state(busy)
    check(not busy or current == target, "HOST_BUDGET_BUSY")
    if current != target and "unresolved" in old.get(labels[3], {}):
        demo = old[labels[3]]
        if not confirmed_return(demo["unresolved"], demo["unresolved"]["revision"]):
            return "WAIT_HANDOFF_RECONCILIATION"
        del demo["unresolved"]
        dump(retries, old)
    if current == target:
        if isinstance(manager, Launch):
            manager.configure(item, data, rev)
            check(validate(folder, rev, item["digest"]) == data, "PACKAGE_RACE")
        pending = supervise(manager, plan, rev, current, retries, old, busy)
        return pending or readiness(manager, rev, "RECEIVER_OK")
    check(item["from"] == fingerprint(current), "UNKNOWN_PREDECESSOR")
    check(validate(folder, rev, item["digest"]) == data, "PACKAGE_RACE")
    # Drain needs fresh refusals from the previous receiver and both readers.
    # Only repair exited, still loaded workers on a verified predecessor.
    listing = manager.listing()
    if isinstance(manager, Launch):
        previous = json.loads(current["active-slots.json"])["revision"]
        prior = permitted(plan, previous)
        prior_data = payload(Path(prior["path"]))
        check(
            fingerprint(prior_data) == prior["digest"]
            and current == {k: prior_data[k] for k in current},
            "UNKNOWN_PREDECESSOR",
        )
        manager.configure(prior, current, previous)
    if any(listing.get(label) == "-" for label in labels[:3]):
        previous = json.loads(private(receiver / "receiver/active-slots.json"))["revision"]
        prior = permitted(plan, previous)
        prior_data = payload(Path(prior["path"]))
        check(
            fingerprint(prior_data) == prior["digest"]
            and current == {k: prior_data[k] for k in current}
            and validate(Path(prior["path"]), previous, prior["digest"]) == prior_data,
            "UNKNOWN_PREDECESSOR",
        )
        idle(allow_queued=True)
        return supervise(manager, plan, rev, current, retries, old, draining=True)
    idle()
    carry = manager.drain() or {}
    idle()
    gated(plan, rev)
    check(not paused() and deployed() == current, "PRECONDITIONS_CHANGED")
    txn = dict(
        phase="INSTALLING",
        continuations=carry,
        release=item,
        revision=rev,
        before=fingerprint(current),
        target=fingerprint(target),
        after={k: sha(v) for k, v in target.items()},
        backup={k: base64.b64encode(v).decode() for k, v in current.items()},
    )
    dump(journal, txn)
    try:
        check(not paused(), "PAUSED")
        manager.stop()
        idle()
        if isinstance(manager, Launch):
            manager.check_study(previous)
        for k, p in files().items():
            check(private(p) == current[k] and not paused(), "EXTERNAL_EDIT")
            save(p, target[k])
        gated(plan, rev)
        check(deployed() == target and not paused(), "INSTALL")
        check(validate(folder, rev, item["digest"]) == data, "PACKAGE_RACE")
        gated(plan, rev)
        check(not paused(), "PAUSED")
        if isinstance(manager, Launch):
            manager.configure(item, data, rev)

            def recheck_release():
                approved = gated(plan, rev)
                check(
                    approved == item
                    and deployed() == target
                    and fingerprint(payload(folder)) == item["digest"],
                    "CHANGED",
                )

            manager.start(check_release=recheck_release)
        else:
            manager.start()
        txn.update(phase="PROBATION", deadline=time.time() + 300)
        dump(journal, txn)
        return "WAIT_HEALTH"
    except Exception:
        if paused():
            raise
        return restore(manager, txn)


def latest(role):
    log = receiver / "log/slot3.log" if role == "testnet" else learning / "log" / (role + ".log")
    check(log.resolve() == log, "WATCH_OUTPUT")
    with log.open("rb") as f:
        stat = os.fstat(f.fileno())
        check(0 <= time.time() - stat.st_mtime < 180, "NO_RECENT_LOG")
        # A cold consumer can report the whole journal in a single JSON line.
        # Read backwards to the preceding newline, never parse a truncated suffix.
        end = stat.st_size
        check(end > 0, "NO_RECENT_LOG")
        f.seek(end - 1)
        if f.read(1) == b"\n":
            end -= 1
        pos = end
        while pos:
            start = max(0, pos - 65536)
            f.seek(start)
            cut = f.read(pos - start).rfind(b"\n")
            if cut >= 0:
                pos = start + cut + 1
                break
            pos = start
        f.seek(pos)
        raw = f.read(end - pos)
        after = log.stat()
        check(
            os.path.samestat(stat, after)
            and stat.st_size == after.st_size
            and stat.st_mtime_ns == after.st_mtime_ns,
            "WATCH_OUTPUT",
        )
        return json.loads(raw)


def main():
    os.umask(0o077)
    if not directory.is_dir():
        return "NOT_CONFIGURED"
    check(
        directory.resolve() == directory
        and directory.stat().st_uid == os.getuid()
        and directory.stat().st_mode & 0o077 == 0,
        "CONTROL_DIR",
    )
    with (directory / "controller.lock").open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "CONTROLLER_BUSY"
        try:
            manager = Launch()
            status = cycle(manager)
        except Exception as exc:
            status = (
                str(exc)
                if type(exc) is ValueError and re.fullmatch("[A-Z_]+", str(exc))
                else type(exc).__name__
            )
        dump(
            directory / "status.json",
            dict(
                at=time.time(),
                status=status,
                processing=getattr(manager, "processing", "NOT_CHECKED"),
                study=getattr(manager, "study", None),
                delivery=getattr(manager, "delivery", "NOT_CHECKED"),
                boot=boot_session(),
                quarantined=getattr(manager, "quarantined", []),
            ),
        )
        return status


if __name__ == "__main__":
    print(main())
