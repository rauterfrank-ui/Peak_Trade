"""Build and exercise an inactive upgrade entirely outside LaunchAgents and runtime state."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from scripts.ops.autonomy_control_v1 import betrieb, steuerung as ctl, aufsicht
from scripts.ops.scheduled_test_slots_v1.journal import require
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1


def snapshot(controller):
    paths = dict(ctl.files())
    for name, value in aufsicht.templates(controller):
        path = ctl.agents / (name + ".plist")
        require(ctl.private(path) == value, "OLD_CONTROLLER")
        paths[path.name] = path
    require(
        len(paths) == 9
        and ctl.paused()
        and all(ctl.private(x / "PAUSE") for x in (ctl.receiver, ctl.learning))
        and not os.path.lexists(ctl.directory / "enabled.json"),
        "NOT_PAUSED",
    )
    listing = ctl.command("launchctl", "list")
    disabled = ctl.command("launchctl", "print-disabled", f"gui/{os.getuid()}")
    for label in [*ctl.labels, *dict(aufsicht.templates(controller))]:
        require(
            label not in listing
            and (label == ctl.labels[3] or f'"{label}" => disabled' in disabled),
            "SERVICE",
        )
    result = {name: ctl.private(path) for name, path in paths.items()}
    require(result[ctl.labels[3] + ".plist"] == ctl.disabled_demo(), "DEMO")
    return result


def _copy(root, data):
    root.mkdir(mode=0o700)
    for name, body in data.items():
        require(Path(name).name == name and name not in ("", ".", ".."), "NAME")
        ctl.save(root / name, body)


def _read(root):
    return {p.name: ctl.private(p) for p in root.iterdir()}


def _sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _replace(root, old, new, stop):
    working = root / "mirror"
    require(old.keys() == new.keys() and _read(working) == old, "PREDECESSOR")
    manifest = dict(before=ctl.fingerprint(old), target=ctl.fingerprint(new), authority="NONE")
    ctl.dump(root / "transaction.json", manifest)
    _sync(root)
    for n, name in enumerate(sorted(new)):
        if n == stop:
            return False
        require(ctl.private(working / name) == old[name], "RACE")
        ctl.save(root / "replacement", new[name])
        os.replace(root / "replacement", working / name)
        _sync(working)
    require(_read(working) == new, "TARGET")
    return True


def _recover(root, expected):
    require(json.loads(ctl.private(root / "transaction.json")) == expected, "TRANSACTION")
    old = _read(root / "backup")
    new = _read(root / "candidate")
    current = _read(root / "mirror")
    require(
        ctl.fingerprint(old) == expected["before"]
        and ctl.fingerprint(new) == expected["target"]
        and current.keys() == old.keys() == new.keys()
        and all(current[k] in (old[k], new[k]) for k in current),
        "UNKNOWN_STATE",
    )
    for name in sorted(old):
        ctl.save(root / "restore", old[name])
        os.replace(root / "restore", root / "mirror" / name)
        _sync(root / "mirror")
    require(_read(root / "mirror") == old, "RESTORE")


def simulate(parent, old, new):
    require(
        parent.resolve(strict=True) == parent
        and not any(parent.is_relative_to(p) for p in (ctl.store, ctl.agents)),
        "DESTINATION",
    )
    require_nonlive_write_paths_v1(parent)
    proof = dict(before=ctl.fingerprint(old), target=ctl.fingerprint(new), authority="NONE")
    for i in range(len(new) + 1):
        with TemporaryDirectory(dir=parent) as tmp:
            root = Path(tmp)
            for name, data in (("mirror", old), ("backup", old), ("candidate", new)):
                _copy(root / name, data)
                _sync(root / name)
            require(_replace(root, old, new, i) == (i == len(new)), "SWITCH")
            _recover(root, proof)
            _recover(root, proof)
    return proof


def stage_upgrade(
    package,
    revision,
    digest,
    controller,
    destination,
    *,
    previous,
    previous_digest,
    previous_controller,
):
    old = snapshot(previous_controller)
    predecessor = ctl.payload(previous)
    require(
        ctl.fingerprint(predecessor) == previous_digest
        and all(old[k] == predecessor[k] for k in ctl.files()),
        "OLD_PACKAGE",
    )
    plan = betrieb.stage(package, revision, digest, controller, destination)
    require(
        plan
        == betrieb.setup_plan(package, revision, digest, controller)
        == json.loads(ctl.private(destination / "setup.json"))
        and plan["stopped"],
        "PLAN",
    )
    files = _read(destination)
    del files["setup.json"]
    require(
        files.keys() == old.keys()
        and files[ctl.labels[3] + ".plist"] == ctl.disabled_demo()
        and ctl.slot_binding(files["active-slots.json"], revision) == [1, 2, 4, 5],
        "PROFILE",
    )
    for row in plan["files"]:
        name = Path(row["path"]).name
        require(
            row["current"] == ctl.sha(old[name]) and row["expected"] == ctl.sha(files[name]),
            "CHANGE",
        )
    result = simulate(destination.parent, old, files)
    require(snapshot(previous_controller) == old, "DRIFT")
    return result
