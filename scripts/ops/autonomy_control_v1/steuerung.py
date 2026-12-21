"""Independent, local launchd controller. No authorization by checkout or GitHub."""

import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import sqlite3
import subprocess
import tempfile
import time
from contextlib import closing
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
        a = plistlib.loads(data[l + ".plist"])
        args = a["ProgramArguments"]
        check(
            a["Label"] == l
            and a["WorkingDirectory"] == str(root)
            and args[:2] == [str(root / "scripts/pt"), "-B"],
            "AGENT_ROOT",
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
        else:
            check(
                args[4:6] == ["--approved-sha", revision] and args[-1] == "--serve",
                "AGENT_REVISION",
            )
            if l == labels[3]:
                check(args[6:8] == ["--template", str(folder / "testnet-v2.json")], "DEMO_PATH")
    check(
        json.loads(data["active-slots.json"])["revision"]
        == json.loads(data["testnet-v2.json"])["repository_sha"]
        == revision,
        "PLAN",
    )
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


def idle():
    db = receiver / "receiver/jobs.sqlite"
    check(db.is_file() and db.resolve() == db, "JOURNAL")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as c:
        check(c.execute("pragma quick_check").fetchall() == [("ok",)], "SQLITE")
        from scripts.ops.verify_scheduled_transition_i49_v1 import TERMINAL

        for slot, state in c.execute("select slot,state from jobs"):
            check(
                slot in TERMINAL
                and (
                    state in TERMINAL[slot]
                    or state in ("NOT_REQUESTED", "RETURNED", "RECONCILED", "BLOCKED", "EXPIRED")
                ),
                "OPEN_OR_UNCERTAIN",
            )
        if c.execute("select 1 from sqlite_master where name='slot_plans_v1'").fetchone():
            check(
                not c.execute(
                    "select 1 from slot_plans_v1 where state not in ('NOT_REQUESTED','RETURNED','EXPIRED') limit 1"
                ).fetchone(),
                "DEMO_UNFINISHED",
            )
    for p in (receiver / "receiver").glob("slot-*.lock"):
        with p.open("rb") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


class Launch:
    def drain(self):
        # The old revision has already refused the new main. Never interrupt a running study.
        from scripts.ops import verify_scheduled_transition_i49_v1 as audit

        _, _, pending = audit.snapshot(audit.j.Journal(receiver / "receiver"), time.time())
        check(not pending, "OPEN_OR_UNCERTAIN")
        state = json.loads((receiver / "status.json").read_bytes())
        listing = self.listing()
        check(
            set(listing) == set(labels)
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

    def start(self):
        for l in reversed(labels):
            command("launchctl", "bootstrap", domain, str(agents / (l + ".plist")))

    def repair(self, label):
        # A missing or administratively disabled service is never enabled.
        check(self.listing().get(label) == "-", "NOT_EXITED")
        command("launchctl", "kickstart", domain + "/" + label)

    def health(self, rev):
        listing = self.listing()
        if len(listing) != len(labels) or not all(listing[x].isdigit() for x in labels[:4]):
            return False
        for label in labels[:4]:
            cfg = plistlib.loads(private(agents / (label + ".plist")))
            info = command("launchctl", "print", domain + "/" + label)
            if (
                "\targuments = {\n"
                + "".join("\t\t" + arg + "\n" for arg in cfg["ProgramArguments"])
                + "\t}\n"
                not in info
            ):
                return False
        status = json.loads((receiver / "status.json").read_bytes())
        self.processing = processing_status(rev)
        return (
            status.get("state") == "POLL_OK"
            and status.get("revision") == rev
            and str(status.get("pid")) == listing[labels[0]]
            and 0
            <= time.time()
            - datetime.fromisoformat(status["utc"].replace("Z", "+00:00")).timestamp()
            <= 180
        )


def run_revisions():
    from scripts.ops.scheduled_test_slots_v1.journal import Run, has_plans

    db = receiver / "receiver/jobs.sqlite"
    check(db.is_file() and db.resolve() == db, "JOURNAL")
    revisions = {}
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as c:
        c.execute("BEGIN")
        demo = (
            {str(r[0]) for r in c.execute("select run from slot_plans_v1")}
            if has_plans(c)
            else set()
        )
        for number, raw, attempt in c.execute("select id,source,first_attempt from runs"):
            source = json.loads(raw)
            run = Run(number, source[-2], source[-1], attempt)
            check(run.identity() == raw and re.fullmatch("[a-f0-9]{40}", run.sha), "RUN_IDENTITY")
            revisions[str(number)] = run.sha
    return revisions, demo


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


def processing_status(rev):
    # Completed runs disappear from poll(). Silence alone cannot clear a known failure.
    revisions, demo = run_revisions()
    path = directory / "processing.json"
    previous = json.loads(private(path)) if path.exists() else {}
    state = previous.get("roles", {}) if previous.get("revision") == rev else {}
    for role in ("learning", "research"):
        report = latest(role)
        check(
            report.get("revision") == rev
            and "status" not in report
            and isinstance(report.get("runs"), dict),
            "PROCESSING_UNVERIFIED",
        )
        runs = state.setdefault(role, {})
        for number, revision in revisions.items():
            if revision == rev:
                runs.setdefault(number, "UNVERIFIED")
        for number, slots in report["runs"].items():
            if (
                number in revisions
                and revisions[number] != rev
                and isinstance(slots, dict)
                and slots.get("status") == "BLOCKED"
                and slots.get("reason") in ("MANUAL_REVISION", "SCHEDULED_TEST_SOURCE_REJECTED")
            ):
                continue
            result = outcome(slots, role == "research")
            if result == "FINISHED":
                expected = set("12345" if number in demo else "1245")
                late_review = role == "research" and runs.get(number) == "FINISHED"
                if revisions.get(number) != rev or (set(slots) != expected and not late_review):
                    result = "UNVERIFIED"
            runs[number] = result
        dump(path, dict(revision=rev, roles=state))
    values = {value for runs in state.values() for value in runs.values()}
    for value in ("BLOCKED", "UNVERIFIED", "WAITING"):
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
            return rollback("DEADLINE")
        if head() != rev:
            return rollback("MAIN_CHANGED")
        check(fingerprint(deployed()) == txn["target"], "CHANGED_BINDING")
        if not final:
            result = readiness(manager, rev, "ACCEPTED")
            if result != "ACCEPTED":
                return result
    if paused():
        return "OPERATOR_PAUSE"
    if not authorized() or time.time() >= txn["deadline"]:
        return rollback("APPROVAL_OR_DEADLINE")
    txn["phase"] = "ACCEPTED"
    dump(journal, txn)
    return "ACCEPTED"


def cycle(manager):
    gate = directory / "enabled.json"
    journal = directory / "transaction.json"
    if paused():
        return "OPERATOR_PAUSE"
    txn = json.loads(private(journal)) if os.path.lexists(journal) else None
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
    if current == target:
        # Wait for the operating system's own restart interval before intervening.
        retries = directory / "retries.json"
        old = json.loads(private(retries)) if retries.exists() else {}
        listing = manager.listing()
        check(set(listing) == set(labels), "SERVICE_UNLOADED")
        failures = []
        for label in labels[:4]:
            now = time.time()
            row = old.setdefault(label, dict(since=now, attempts=[]))
            row["attempts"] = [x for x in row["attempts"] if now - x < 3600]
            if listing[label] != "-":
                row["since"] = now
                continue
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
                manager.repair(label)
            except (ValueError, OSError, subprocess.SubprocessError):
                failures.append("RESTART_FAILED")
        dump(retries, old)
        if failures:
            raise ValueError(failures[0])
        return readiness(manager, rev, "RECEIVER_OK")
    check(item["from"] == fingerprint(current), "UNKNOWN_PREDECESSOR")
    check(validate(folder, rev, item["digest"]) == data, "PACKAGE_RACE")
    idle()
    manager.drain()
    idle()
    gated(plan, rev)
    check(not paused() and deployed() == current, "PRECONDITIONS_CHANGED")
    txn = dict(
        phase="INSTALLING",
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
        for k, p in files().items():
            check(private(p) == current[k] and not paused(), "EXTERNAL_EDIT")
            save(p, target[k])
        gated(plan, rev)
        check(deployed() == target and not paused(), "INSTALL")
        check(validate(folder, rev, item["digest"]) == data, "PACKAGE_RACE")
        gated(plan, rev)
        check(not paused(), "PAUSED")
        manager.start()
        txn.update(phase="PROBATION", deadline=time.time() + 300)
        dump(journal, txn)
        return "WAIT_HEALTH"
    except Exception:
        if paused():
            raise
        return restore(manager, txn)


def latest(role):
    log = learning / "log" / (role + ".log")
    check(0 <= time.time() - log.stat().st_mtime < 180, "NO_RECENT_LOG")
    with log.open("rb") as f:
        f.seek(max(0, log.stat().st_size - 1048576))
        return json.loads(f.read().splitlines()[-1])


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
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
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
            ),
        )
        return status


if __name__ == "__main__":
    print(main())
