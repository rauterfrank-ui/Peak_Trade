"""Periodic local watchdog. No dispatch, activation, acknowledgement of jobs or mail."""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
import plistlib
import time

from scripts.ops.autonomy_control_v1 import steuerung as control


def templates(root: Path):
    """Return launchd definitions for a separate, stable controller checkout. Never install."""
    control.check(root.is_absolute() and root.resolve() == root, "CHECKOUT")
    for role, module in (("control", "steuerung"), ("watch", "aufsicht")):
        label = f"de.peaktrade.autonomy-{role}.v1"
        yield (
            label,
            plistlib.dumps(
                dict(
                    Label=label,
                    WorkingDirectory=str(root),
                    ProgramArguments=[
                        str(root / "scripts/pt"),
                        "-B",
                        "-m",
                        "scripts.ops.autonomy_control_v1." + module,
                    ],
                    StartInterval=60,
                    RunAtLoad=True,
                    Umask=63,
                    EnvironmentVariables=dict(
                        PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
                        PYTHONDONTWRITEBYTECODE="1",
                    ),
                )
            ),
        )


def study_alerts(release):
    from src.experiments import double_play_study_store_v1 as store

    issues = set()
    binding = release["study"]
    body = control.private(Path(binding["path"]))
    control.check(control.sha(body) == binding["digest"], "STUDY_MANIFEST")
    cfg = json.loads(body)
    root = Path(cfg["root"])
    paths = {
        k: Path(cfg[k])
        for k in ("root", "requests", "owner", "inbox", "checkpoints", "learning_store")
        if k in cfg
    }
    if "operations" in cfg:
        paths.update(
            receiver=control.receiver / "receiver", budget=Path(cfg["operations"]["budget"])
        )
    for item, folder in paths.items():
        control.check(folder.is_dir() and folder.resolve() == folder, "STUDY_STORAGE")
        status = store.capacity(folder)["status"]
        if status != "OK":
            issues.add(f"STORAGE_{item}_{status}")
    if (root / "study-v1.sqlite").exists():
        with store.reader(root) as db:
            trend = store.forecast(db)
        if trend and trend["warn_day"]:
            issues.add("STORAGE_RESERVE_WITHIN_DAY")
    return issues


def study_state(campaign, now_ns):
    """Report only independently readable facts. Never issue or advance a study here."""
    from scripts.ops.autonomy_control_v1.folge import demand
    from src.experiments import double_play_study_control_v1 as study

    ack = campaign.snapshot()
    issues = set()
    if "operations" in campaign.cfg and (not ack or ack["task"] is not None):
        from scripts.ops.autonomy_control_v1 import ressourcen, deckung

        state = ressourcen.inspect(campaign)
        if state != "OK":
            issues.add("STUDY_" + state)
        try:
            issues.update(
                "STUDY_" + name + "_EXPIRING" for name in deckung.inspect(campaign, now_ns)
            )
        except (ValueError, TypeError, LookupError, OSError):
            issues.add("STUDY_COVERAGE_UNVERIFIED")
    if not ack:
        return issues | {"STUDY_NOT_REGISTERED"}
    if ack["task"] is None:
        report = ack.get("research")
        if not report:
            return {"STUDY_" + ack["action"]}
        body = report["body"]
        status = body["disposition"]
        holds = study.research.evidence.holds(body)
        if holds:
            return {"STUDY_" + code for code in holds}
        if status in ("REPLICATED", "WITHDRAW_PROPOSAL") or not campaign.cfg.get("followups"):
            return {"STUDY_" + status}
        from scripts.ops.autonomy_control_v1.folge import waiting

        reason = waiting(campaign, ack)
        if reason == "SUITABILITY_HOLD":
            return {"STUDY_SUITABILITY_HOLD"}
        needed = demand(report)["requirements"]["total"]
        if needed is None or needed > campaign.cfg["max_blocks"]:
            return {"STUDY_CAPACITY_HOLD"}
        return {"STUDY_" + reason}
    if now_ns >= ack["task"]["end_ns"]:
        return issues | {"STUDY_MISSED_" + ack["step"]}
    try:
        if "operations" not in campaign.cfg:
            study.review.rule(campaign.p, campaign.directory, now_ns)
    except (ValueError, TypeError, LookupError, OSError):
        return {"STUDY_COVERAGE_UNVERIFIED"}
    from scripts.ops.autonomy_control_v1.pruefung import Bridge

    bridge = Bridge(campaign)
    issues.update(bridge.alerts(now_ns))
    if "operations" in campaign.cfg:
        issues.update(bridge.overdue(ack, now_ns))
    due = ack["witness_before_ns"]
    if (
        due
        and now_ns >= due
        and campaign.directory.get("witnesses", ack["head"], optional=True) is None
    ):
        issues.add("STUDY_WITNESS_MISSED")
    return issues


def collect(now):
    reasons = set()
    try:
        row = json.loads(control.private(control.directory / "status.json"))
        if row["boot"] != control.boot_session() or not 0 <= now - row["at"] <= 180:
            reasons.add("CONTROLLER_STALE")
        if row["status"] not in (
            "RECEIVER_OK",
            "ACCEPTED",
            "PROCESSING_ACTIVE",
            "PROCESSING_WAITING",
            "OPERATOR_PAUSE",
            "NOT_ENABLED",
        ):
            reasons.add("CONTROLLER_" + row["status"])
        for item in row.get("quarantined", []):
            reasons.add("QUARANTINE_" + item)
    except (OSError, ValueError, TypeError, LookupError):
        reasons.add("CONTROLLER_MISSING")
    if control.paused() or not os.path.lexists(control.directory / "enabled.json"):
        return sorted(reasons | {"OPERATOR_HOLD"})
    try:
        current = control.deployed()
        rev = json.loads(current["active-slots.json"])["revision"]
        gate = json.loads(control.private(control.directory / "enabled.json"))
        release = control.permitted(gate, rev)
        folder = Path(release["path"])
        data = control.payload(folder)
        control.check(
            control.fingerprint(data) == release["digest"]
            and all(v == data[k] for k, v in current.items()),
            "BINDING",
        )
        if "study" in release:
            from scripts.ops.autonomy_control_v1.studien import enrollment
            from scripts.ops.scheduled_test_slots_v1.journal import Journal

            reasons.update(study_alerts(release))
            campaign = enrollment(Journal(control.receiver / "receiver"), rev)
            control.check(campaign is not None, "STUDY_RELEASE")
            reasons.update(study_state(campaign, time.time_ns()))
            ack = campaign.snapshot()
            if ack and "diagnosis" in ack:
                reasons.add("STUDY_" + ack["diagnosis"]["code"])
        pid = control.Launch().listing()[control.labels[-1]]
        status = control.delivery_health(folder, rev, pid, now)
        if status != "CURRENT":
            reasons.add(status)
        else:
            report = json.loads(control.private(folder / "Lieferstatus.json"))
            reasons.update(report["attention"])
    except (
        ValueError,
        LookupError,
        TypeError,
        OSError,
        control.sqlite3.Error,
        control.subprocess.SubprocessError,
    ):
        reasons.add("SUPERVISION_UNVERIFIED")
    try:
        for run, fact in control.run_facts().items():
            for slot, (state, _) in fact["states"].items():
                if state in ("BLOCKED", "UNCERTAIN"):
                    reasons.add(f"REVIEW_{run}_{slot}_{state}")
    except (OSError, ValueError, TypeError, LookupError, control.sqlite3.Error):
        reasons.add("JOURNAL_UNVERIFIED")
    return sorted(reasons)


def receive(folder, packet):
    """Durable local receiver with idempotent readback after an interrupted ACK."""
    key = control.sha(json.dumps(packet, sort_keys=True).encode())
    target = folder / (key + ".json")
    if not os.path.lexists(target):
        control.dump(target, packet)
    control.check(json.loads(control.private(target)) == packet, "RECEIPT_CHANGED")
    return key


def notify(folder, issues, send):
    path = folder / "notifications.json"
    with (folder / "notifications.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = (
            json.loads(control.private(path))
            if os.path.lexists(path)
            else dict(issues=[], seq=0, pending=[])
        )
        if issues != state["issues"]:
            state.update(seq=state["seq"] + 1, issues=issues)
            state["pending"].append(
                dict(
                    seq=state["seq"],
                    issues=issues,
                    kind="WARNING" if issues else "CLEAR",
                    authority="NONE",
                )
            )
            control.dump(path, state)
        while state["pending"]:
            packet = state["pending"][0]
            key = control.sha(json.dumps(packet, sort_keys=True).encode())
            control.check(send(packet) == key, "NOT_DELIVERED")
            state.update(last_receipt=key)
            state["pending"].pop(0)
            control.dump(path, state)
        return state


def main():
    os.umask(0o077)
    folder = control.directory
    if not folder.is_dir() or control.paused() or not os.path.lexists(folder / "enabled.json"):
        return "INACTIVE"
    control.check(
        folder.resolve() == folder
        and folder.stat().st_uid == os.getuid()
        and folder.stat().st_mode & 0o077 == 0,
        "CONTROL_DIR",
    )
    inbox = folder / "operator-inbox"
    inbox.mkdir(exist_ok=True, mode=0o700)
    control.check(inbox.resolve() == inbox, "INBOX")
    return notify(folder, collect(time.time()), lambda p: receive(inbox, p))


if __name__ == "__main__":
    print(main())
