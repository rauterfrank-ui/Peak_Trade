"""Integration boundaries for approved research. No key, activation or service installation."""

from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import time

from scripts.ops.autonomy_control_v1 import steuerung as ctl
from scripts.ops.scheduled_test_slots_v1.journal import RECEIVER_MAX_AGE_S, require
from src.experiments.double_play_comparison_lock_v1 import stamp
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1


def validate(c):
    from scripts.ops.autonomy_control_v1 import ressourcen

    cfg = c.cfg
    ops = cfg["operations"]
    require(
        cfg["authority"] == "NONE"
        and stamp(cfg["measurement_from_ns"])
        and stamp(ops["checkpoint_age_s"])
        and stamp(ops["renew_before_s"])
        and ops["renew_before_s"] < ops["checkpoint_age_s"]
        and all(stamp(ops[k]) for k in ("delivery_s", "preparation_s", "max_age_s")),
        "STUDY_OPERATIONS",
    )
    if cfg.get("followups"):
        require(
            stamp(cfg["max_blocks"]) and "learning_store" in cfg and "scope" in cfg,
            "STUDY_FOLLOWUPS",
        )
    folders = ressourcen.folders(c)
    ledger = folders.pop("budget")
    require(
        all(not (ledger.is_relative_to(v) or v.is_relative_to(ledger)) for v in folders.values()),
        "STUDY_LEDGER_SCOPE",
    )
    names = [
        "selection",
        "shadow",
        "frame",
        "producer",
        "signatures",
        "RECEIVE",
        "VERIFY",
        "completion",
        "renewal",
    ]
    if cfg.get("followups"):
        names.extend(["capacity", "followup", "approval", "next"])
    if cfg.get("paper_trial"):
        names.extend(["comparison", "consumption"])
    for kind in names:
        path = folders["requests"] / kind
        require(path.is_dir() and path.resolve() == path, "STUDY_MAILBOX")
    file = c.directory.receiver / "jobs.sqlite"
    require(file.is_file() and file.resolve() == file, "STUDY_HOST")
    with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        host = db.execute("SELECT root,max_age FROM host").fetchall()
    require(
        ops["max_age_s"] == RECEIVER_MAX_AGE_S
        and host == [(str(c.directory.receiver), RECEIVER_MAX_AGE_S)],
        "STUDY_HOST_AGE",
    )
    return ressourcen.proposal(c)[2]


def ready(c):
    """Last check before binding the regular host to a new study session."""
    if "operations" not in c.cfg:
        return
    from scripts.ops.autonomy_control_v1 import pruefung, ressourcen
    from src.experiments import double_play_study_control_v1 as study

    require(not pruefung.Bridge(c).alerts(study.registration.time_ns()), "STUDY_PEER_UNAVAILABLE")
    from . import quelle

    if quelle.enabled(c):
        ack = c.snapshot()
        require(ack and ack["step"] in ("SHADOW_COMMIT", "PAPER_EVENT"), "STUDY_BASIS_UNAVAILABLE")
        task = ack["task"]
        basis = quelle.m.origin.fetch(c.directory, c.p, task, "basis")
        quelle.m.verify_origin(c.directory, c.p, task, None, "basis", basis)
        if task["slot"] == 4 and "qualification" in c.cfg["operations"]:
            from . import abnahme

            abnahme.basis(c, task, basis)
        require(
            basis["published_ns"] + quelle.m.policy(c.p)["uncertainty_ns"] < task["start_ns"],
            "STUDY_BASIS_UNAVAILABLE",
        )
    ressourcen.admit(c)


def supervise_role(c, role, sign, permitted, stop, *, interval=0.02):
    """Called in one role's independent environment with its own local revocation gate."""
    from scripts.ops.autonomy_control_v1 import pruefung

    require(
        role in ("producer", "reviewer", "assessor", "supplier")
        and callable(permitted)
        and callable(sign),
        "STUDY_ROLE",
    )
    home = c.directory.owner / ("role-" + role)
    require_nonlive_write_paths_v1(home)
    home.mkdir(mode=0o700, exist_ok=True)
    require(
        home.resolve() == home
        and home.stat().st_uid == os.getuid()
        and home.stat().st_mode & 0o077 == 0,
        "STUDY_ROLE_ROOT",
    )
    state = home / "attempts.json"

    def gate():
        require(
            not stop.is_set() and permitted(role, c.key, c.cfg["revision"]) is True,
            "STUDY_ROLE_PAUSED",
        )

    def guarded(body):
        gate()
        from src.experiments.double_play_study_trust_v1 import ROLE

        if role == "supplier":
            from . import quelle

            require(
                quelle.enabled(c)
                and body["schema"]
                in (quelle.m.supplier.VERSION, "study.role.v2", "study.delivery.v2")
                and body["authority"] == "NONE"
                and body["trust"] == c.directory.identity,
                "STUDY_SOURCE_SCOPE",
            )
        else:
            require(
                ROLE[body["group"]] == role and body["trust"] == c.directory.identity,
                "STUDY_ROLE_SCOPE",
            )
        value = sign(body)
        gate()
        return value

    class Guard:
        def is_set(self):
            return stop.is_set() or permitted(role, c.key, c.cfg["revision"]) is not True

        def wait(self, delay):
            return stop.wait(delay)

    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while not stop.is_set():
            gate()
            now = time.time()
            attempts = json.loads(ctl.private(state)) if os.path.lexists(state) else []
            require(
                isinstance(attempts, list)
                and all(type(t) in (float, int) and 0 < t <= now for t in attempts),
                "STUDY_RETRY_STATE",
            )
            attempts = [t for t in attempts if now - t < 3600]
            if len(attempts) >= 3:
                return "RESTART_LIMIT"
            try:
                if role == "supplier":
                    from . import quelle

                    quelle.serve(c, guarded, Guard(), interval)
                elif role == "assessor":
                    from scripts.ops.autonomy_control_v1 import messung

                    messung.serve(c, guarded, Guard(), interval)
                elif role == "producer":
                    pruefung.serve_producer(c, None, guarded, Guard(), interval=interval)
                else:
                    pruefung.serve(c, guarded, Guard(), interval=interval)
                return "STOPPED"
            except (OSError, sqlite3.OperationalError):
                attempts.append(time.time())
                ctl.dump(state, attempts)
                require(json.loads(ctl.private(state)) == attempts, "STUDY_RETRY_READBACK")
                if len(attempts) >= 3:
                    return "RESTART_LIMIT"
                if stop.wait(2 ** len(attempts)):
                    break
        return "STOPPED"
    finally:
        os.close(fd)


def setup_plan(folder, revision, expected, controller):
    """Read-only installer input for a separate, explicitly authorised first setup."""
    from scripts.ops.autonomy_control_v1 import aufsicht

    data = ctl.validate(folder, revision, expected)
    require(data[ctl.labels[3] + ".plist"] == ctl.disabled_demo(), "STUDY_DEMO_TEMPLATE")
    mgr = ctl.Launch()
    item = dict(paper_only=True, path=str(folder))
    if b"entwicklungsbetrieb.poll(" in data["receiver_host.py"]:
        item["development"] = None
    elif b"erhebung.poll(" in data["receiver_host.py"]:
        item["collection"] = None
    else:
        require(
            {4, 5}.issubset(ctl.slot_binding(data["active-slots.json"], revision)), "STUDY_SLOTS"
        )
    mgr.configure(item, data, revision)
    require(
        ctl.command("git", "rev-parse", "HEAD", cwd=controller) == revision
        and not ctl.command("git", "status", "--porcelain", cwd=controller),
        "CONTROL_CHECKOUT",
    )
    ctl.command("./scripts/pt", "runtime-check", cwd=controller)
    paths = ctl.files()
    desired = {p: data[k] for k, p in paths.items()}
    templates = dict(aufsicht.templates(controller))
    desired.update({ctl.agents / (label + ".plist"): v for label, v in templates.items()})
    rows = []
    for path, raw in desired.items():
        current = ctl.sha(ctl.private(path)) if os.path.lexists(path) else None
        rows.append(
            dict(
                path=str(path),
                current=current,
                expected=ctl.sha(raw),
                action="MISSING"
                if current is None
                else "MATCH"
                if current == ctl.sha(raw)
                else "DIFFERENT",
            )
        )
    return dict(
        revision=revision,
        package=expected,
        files=rows,
        roles=[*mgr.active, *templates],
        stopped=ctl.paused(),
        authority="NONE",
    )


def stage(folder, revision, expected, controller, destination):
    """Build an inert first-install set outside operational locations. No approvals."""
    import tempfile
    from scripts.ops.autonomy_control_v1 import aufsicht

    plan = setup_plan(folder, revision, expected, controller)
    require(
        destination.parent.resolve(strict=True) == destination.parent
        and not os.path.lexists(destination)
        and not any(
            destination.is_relative_to(p) for p in (ctl.store, ctl.agents, controller, folder)
        ),
        "SETUP_DESTINATION",
    )
    require_nonlive_write_paths_v1(destination)
    data = ctl.payload(folder)
    require(ctl.fingerprint(data) == expected, "RELEASE_DIGEST")
    content = {name: data[name] for name in ctl.files()}
    content.update({name + ".plist": body for name, body in aufsicht.templates(controller)})
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        staging = Path(tmp)
        for row in plan["files"]:
            name = Path(row["path"]).name
            file = staging / name
            ctl.save(file, content[name])
            require(ctl.sha(ctl.private(file)) == row["expected"], "SETUP_READBACK")
        ctl.dump(staging / "setup.json", plan)
        require(
            plan
            == setup_plan(folder, revision, expected, controller)
            == json.loads(ctl.private(staging / "setup.json")),
            "SETUP_CHANGED",
        )
        require(not os.path.lexists(destination), "SETUP_DESTINATION")
        os.rename(staging, destination)
    return plan


def verify_inactive(folder, revision, expected, controller, destination):
    """Cold read of the staged Paper set. Never load a plist or grant a release."""

    def stopped():
        return (
            all(
                (p / "PAUSE").is_file() and not (p / "PAUSE").is_symlink()
                for p in (ctl.receiver, ctl.learning)
            )
            and not os.path.lexists(ctl.directory / "enabled.json")
            and not os.path.lexists(ctl.receiver / "receiver/active-slots.json")
        )

    require(stopped(), "SETUP_ACTIVE")
    require(
        destination.resolve(strict=True) == destination
        and destination.is_dir()
        and destination.stat().st_uid == os.getuid()
        and destination.stat().st_mode & 0o077 == 0
        and not any(
            destination.is_relative_to(p) for p in (ctl.store, ctl.agents, controller, folder)
        ),
        "SETUP_DESTINATION",
    )
    plan = setup_plan(folder, revision, expected, controller)
    names = {Path(row["path"]).name for row in plan["files"]} | {"setup.json"}
    require(
        plan["stopped"]
        and ctl.labels[3] not in plan["roles"]
        and len(names) == len(plan["files"]) + 1
        and names == {p.name for p in destination.iterdir()}
        and all((destination / name).lstat().st_nlink == 1 for name in names)
        and ctl.private(destination / "setup.json")
        == json.dumps(plan, sort_keys=True, indent=2).encode(),
        "SETUP_CHANGED",
    )
    for row in plan["files"]:
        path = destination / Path(row["path"]).name
        require(ctl.sha(ctl.private(path)) == row["expected"], "SETUP_READBACK")
    require(
        ctl.slot_binding(ctl.private(destination / "active-slots.json"), revision)
        == (
            [2]
            if b"erhebung.poll(" in ctl.private(destination / "receiver_host.py")
            else [1, 2]
            if b"entwicklungsbetrieb.poll(" in ctl.private(destination / "receiver_host.py")
            else [1, 2, 4, 5]
        ),
        "PAPER_PLAN",
    )
    require(stopped() and ctl.head() == revision, "SETUP_STALE")
    return plan


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("revision")
    parser.add_argument("expected")
    parser.add_argument("controller", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stage", type=Path)
    mode.add_argument("--verify-inactive", type=Path)
    args = parser.parse_args()
    inputs = (args.folder, args.revision, args.expected, args.controller)
    if args.verify_inactive:
        result = verify_inactive(*inputs, args.verify_inactive)
    elif args.stage:
        result = stage(*inputs, args.stage)
    else:
        result = setup_plan(*inputs)
    print(json.dumps(result, indent=2))
