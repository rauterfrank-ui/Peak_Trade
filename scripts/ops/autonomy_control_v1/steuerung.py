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
        for role in ("learning", "research"):
            if latest(role).get("revision") != rev:
                return False
        return (
            status.get("state") == "POLL_OK"
            and status.get("revision") == rev
            and str(status.get("pid")) == listing[labels[0]]
            and 0
            <= time.time()
            - datetime.fromisoformat(status["utc"].replace("Z", "+00:00")).timestamp()
            <= 180
        )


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
    idle()
    manager.stop()
    idle()
    for k, p in files().items():
        old = base64.b64decode(txn["backup"][k], validate=True)
        check(sha(private(p)) in {sha(old), txn["after"][k]}, "EXTERNAL_EDIT")
        save(p, old)
    check(fingerprint(deployed()) == txn["before"], "RESTORE")
    txn["phase"] = "HELD"
    dump(directory / "transaction.json", txn)
    return "ROLLED_BACK_STOPPED"


def cycle(manager):
    gate = directory / "enabled.json"
    journal = directory / "transaction.json"
    if paused():
        return "OPERATOR_PAUSE"
    txn = json.loads(private(journal)) if os.path.lexists(journal) else None
    if txn and txn["phase"] == "HELD":
        return "REVIEW_REQUIRED"
    if txn and txn["phase"] == "INSTALLING":
        return restore(manager, txn)
    if not os.path.lexists(gate):
        return "NOT_ENABLED"
    plan = json.loads(private(gate))
    rev = head()
    if txn and txn["phase"] == "PROBATION":
        if rev != txn["revision"] or time.time() > txn["deadline"]:
            return restore(manager, txn)
        gated(plan, rev)
        check(fingerprint(deployed()) == txn["target"], "CHANGED_BINDING")
        if not manager.health(rev):
            return "WAIT_HEALTH"
        gated(plan, rev)
        txn["phase"] = "ACCEPTED"
        dump(journal, txn)
        return "ACCEPTED"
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
        for label in labels[:4]:
            now = time.time()
            row = old.setdefault(label, dict(since=now, attempts=[]))
            row["attempts"] = [x for x in row["attempts"] if now - x < 3600]
            if listing[label] != "-":
                row["since"] = now
                continue
            if now - row["since"] < 120:
                continue
            check(len(row["attempts"]) < 3, "RESTART_LIMIT")
            gated(plan, rev)
            check(not paused(), "PAUSED")
            row["attempts"].append(now)
            row["since"] = now
            dump(retries, old)
            check(deployed() == current and not paused(), "BINDING_CHANGED")
            manager.repair(label)
        dump(retries, old)
        return "RECEIVER_OK" if manager.health(rev) else "CHECK_SERVICES"
    check(item["from"] == fingerprint(current), "UNKNOWN_PREDECESSOR")
    check(validate(folder, rev, item["digest"]) == data, "PACKAGE_RACE")
    idle()
    manager.drain()
    idle()
    gated(plan, rev)
    check(not paused() and deployed() == current, "PRECONDITIONS_CHANGED")
    txn = dict(
        phase="INSTALLING",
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
            status = cycle(Launch())
        except Exception as exc:
            status = (
                str(exc)
                if type(exc) is ValueError and re.fullmatch("[A-Z_]+", str(exc))
                else type(exc).__name__
            )
        dump(directory / "status.json", dict(at=time.time(), status=status))
        return status


if __name__ == "__main__":
    print(main())
