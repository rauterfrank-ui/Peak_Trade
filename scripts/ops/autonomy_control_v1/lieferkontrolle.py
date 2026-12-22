"""Local readback only. No dispatch, repair, start or acceptance rights."""

from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import os
import subprocess
import tempfile
import time
import fcntl

ROOT = Path(__file__).resolve().parent
REV = "__RELEASE_REVISION__"
LABEL = "de.peaktrade.scheduled-testnet.v1"


def summary(report):
    problems = set(report["blockers"])
    if report["main"] != REV or report["approved"] != REV or report["checkout"] != REV:
        problems.add("REVISION_REVIEW_REQUIRED")
    if report["pending"]:
        problems.add("OPEN_JOBS")
    days = {}
    for day, record in sorted(report["days"].items()):
        state = record["status"]
        days[day] = dict(
            status=state,
            runs=[
                dict(run=r["id"], deadline=r["deadline"], delivery=r["delivery"])
                for r in record["runs"]
            ],
        )
        if state not in ("NOT_DUE", "JOURNALLED", "BEFORE_ACTIVATION"):
            problems.add(day + " " + state)
    return dict(
        attention=sorted(problems), days=days, scope="RECEIVER_AND_DELIVERY_ONLY", authority="NONE"
    )


def read_logs(out):
    for role in ["learning", "research"]:
        p = ROOT.parents[2] / "scheduled-learning-v1" / "log" / (role + ".log")
        try:
            with p.open("rb") as f:
                end = f.seek(0, 2)
                if end:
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
                data = json.loads(f.read(end - pos))
            if data.get("revision") != REV or data.get("status") == "BLOCKED":
                out["attention"].append(role + " BLOCKED_OR_OUTDATED")
            elif any(
                x in json.dumps(data)
                for x in (
                    '"BLOCKED"',
                    '"PAPER_BLOCKED"',
                    '"SOURCE_REVIEW_BLOCKED"',
                    '"UNAVAILABLE"',
                )
            ):
                out["attention"].append(role + " REVIEW_RESULT")
            if not 0 <= time.time() - p.stat().st_mtime <= 300:
                out["attention"].append(role + " REVIEW_LOG_AGE")
        except Exception:
            out["attention"].append(role + " NO_READBACK")


def update_history(previous, report, today):
    """Keep actual gaps across releases. A successful refresh only replaces covered dates."""
    from datetime import date

    first = today - timedelta(days=30)
    days = report["days"]
    expected = {(first + timedelta(days=i)).isoformat() for i in range(31)}
    if set(days) != expected:
        raise ValueError("INCOMPLETE_WINDOW")
    gaps = dict(previous["gaps"])
    missing = list(previous["unobserved"])
    last = date.fromisoformat(previous["through"])
    if last > today:
        raise ValueError("CLOCK_REVERSED")
    if last + timedelta(days=1) < first:
        missing.append([str(last + timedelta(days=1)), str(first - timedelta(days=1))])
    for day, record in days.items():
        state = record["status"]
        if state == "JOURNALLED":
            gaps.pop(day, None)
        elif state not in ("NOT_DUE", "BEFORE_ACTIVATION"):
            gaps[day] = record
    return dict(through=str(today), gaps=gaps, unobserved=missing, authority="NONE")


def write(path, record):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(record, f, indent=2, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def main():
    os.umask(0o077)
    # This file runs only in scheduled-test-slots-v1/verification/<release>.
    home = ROOT.parents[1]
    if home.name != "scheduled-test-slots-v1" or ROOT.parent.name != "verification":
        raise ValueError("MONITOR_ROOT")
    lock = home / "delivery-history.lock"
    if lock.is_symlink():
        raise ValueError("MONITOR_LOCK")
    with lock.open("ab") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return observe(home)


def needs_demo(home):
    path = home / "receiver/active-slots.json"
    if not path.exists():
        return True
    plan = json.loads(path.read_bytes())
    if "slots" in plan:
        return 3 in plan["slots"]
    return any(x["slot"] == 3 and x["enabled"] for x in plan["assignments"])


def observe(home):
    write(ROOT / "Kontrolllauf.json", dict(revision=REV, pid=os.getpid(), start=time.time()))
    history = home / "delivery-history.json"
    old_history = None
    now = datetime.now(timezone.utc)
    try:
        if history.is_symlink():
            raise ValueError("HISTORY_REDIRECT")
        if history.exists():
            old_history = json.loads(history.read_bytes())
        else:
            old_history = dict(through=str(now.date() - timedelta(days=30)), gaps={}, unobserved=[])
        check = subprocess.run(
            [
                "./scripts/pt",
                "-B",
                "-m",
                "scripts.ops.verify_scheduled_transition_i49_v1",
                "--checkout",
                str(Path.cwd()),
                "--approved-sha",
                REV,
                "--since",
                str(now.date() - timedelta(days=30)),
                # Audit infers the Testnet requirement from the actual slot plan.
                *(["--testnet-label", LABEL] if needs_demo(home) else []),
            ],
            capture_output=True,
            timeout=240,
        )
        if check.returncode not in (0, 2):
            raise ValueError("AUDIT")
        out = summary(json.loads(check.stdout))
        if check.returncode and not out["attention"]:
            raise ValueError("RESULT")
        updated = update_history(old_history, out, now.date())
        write(history, updated)
        old_history = updated
    except Exception as e:
        out = dict(attention=["READBACK_INCOMPLETE " + type(e).__name__], authority="NONE")
    if isinstance(old_history, dict):
        out["history"] = old_history
        if isinstance(old_history.get("gaps"), dict):
            for day in old_history["gaps"]:
                if day not in out.get("days", {}):
                    out["attention"].append(day + " UNRESOLVED_DELIVERY")
        if old_history.get("unobserved"):
            out["attention"].append("UNOBSERVED_INTERVAL")
    read_logs(out)
    out["utc"] = datetime.now(timezone.utc).isoformat()
    out.update(pid=os.getpid(), revision=REV)
    dest = ROOT / "Lieferstatus.json"
    try:
        old = json.loads(dest.read_bytes())
    except Exception:
        old = {}
    if old.get("attention") != out["attention"] or old.get("days") != out.get("days"):
        print(json.dumps(out), flush=True)
    write(dest, out)
    return 2 if out["attention"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
