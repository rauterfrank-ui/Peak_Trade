"""One launchd job for one approved Paper timer. No install, load or start commands.

The operator keeps the returned plist in the schedule directory as service.plist.
The fixed label admits only one job in the user's GUI domain. launchd retries a
failed process. After the durable claim every invocation is stop-only.
"""

from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import plistlib
import re
import signal
import subprocess
import sys
from threading import Event

from . import handover as h, maintenance as m, supervisor as timer
from .maintenance import ctl, require, _file
from scripts.ops.offline_flat_originals_v1 import checked, digest, retain, study, workspace

LABEL = "de.peaktrade.paper-deadline.v1"


def _config(checkout, root, pin, generation):
    require(
        all(re.fullmatch("[a-f0-9]{64}", s) for s in (pin, generation))
        and all(
            p.is_absolute() and not any(c in str(p) for c in "\n\r\t") for p in (checkout, root)
        ),
        "SERVICE_ARGS",
    )
    return dict(
        Label=LABEL,
        ProgramArguments=[
            str(checkout / "scripts/pt"),
            "-B",
            "-m",
            "scripts.ops.paper_evidence_v1.service",
            str(root),
            pin,
            generation,
        ],
        WorkingDirectory=str(checkout),
        EnvironmentVariables=dict(
            PATH="/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin"
        ),
        Umask=0o077,
        RunAtLoad=True,
        KeepAlive=dict(SuccessfulExit=False),
        ThrottleInterval=5,
    )


def template(root, pin):
    """Return inert bytes only. Registration and installation are separate."""
    trust = timer._schedule(root, pin)["trust"]
    return plistlib.dumps(_config(Path(trust["checkout"]), root, pin, digest(trust)))


def _loaded(spec, *, running, source=None):
    # The periodic agents may be waiting between ticks. Their loaded arguments
    # and working directory must still match the accepted installation.
    label = spec["Label"]
    args = spec["ProgramArguments"]
    output = ctl.command("launchctl", "print", ctl.domain + "/" + label, timeout=5)
    block = "\targuments = {\n" + "".join(f"\t\t{arg}\n" for arg in args) + "\t}\n"
    pid = re.search(r"^\tpid = ([1-9][0-9]*)$", output, re.M)
    require(
        block in output
        and (source is None or f"\tpath = {source}\n" in output)
        and f"\tprogram = {args[0]}\n" in output
        and f"\tworking directory = {spec['WorkingDirectory']}\n" in output
        and (not running or (pid and "\tstate = running\n" in output)),
        "SERVICE_IDENTITY",
    )
    return int(pid[1]) if pid else None


def _labels(controller):
    return (*dict(m.aufsicht.templates(controller)), *ctl.labels[:3], ctl.labels[4])


def _claim(pin, generation):
    return dict(schedule=pin, generation=generation, authority="NONE")


def confirm(trust, heartbeat, *, active):
    """Confirm a managed timer, then the actual six jobs before handoff."""
    root = Path(trust["supervisor"])
    pin, generation = heartbeat["schedule"], digest(trust)
    record = timer._schedule(root, pin)
    require(record["trust"] == trust, "SERVICE_GENERATION")
    spec = _config(Path(trust["checkout"]), root, pin, generation)
    owner = json.loads(_file(root / "owner.json"))
    require(
        _file(root / "service.plist") == plistlib.dumps(spec)
        and digest(owner) == heartbeat["owner"]
        and _loaded(spec, running=True, source=root / "service.plist") == owner["pid"]
        and f'"{LABEL}" => disabled' not in ctl.command("launchctl", "print-disabled", ctl.domain)
        and not os.path.lexists(root / "service-result.json"),
        "SERVICE_OWNER",
    )
    checked(root / "service-claim.json", digest(_claim(pin, generation)))
    if not active:
        return None
    controller = Path(record["controller"])
    data = ctl.deployed()
    for name, value in m.aufsicht.templates(controller):
        require(_file(ctl.agents / (name + ".plist")) == value, "CONTROLLER")
        data[name + ".plist"] = value
    require(
        ctl.fingerprint(data) == record["preflight"]["accepted"]["installed"]
        and data[ctl.labels[3] + ".plist"] == ctl.disabled_demo()
        and ctl.labels[3] not in ctl.command("launchctl", "list"),
        "INSTALLATION",
    )
    receiver = None
    for label in _labels(controller):
        job = plistlib.loads(data[label + ".plist"])
        require(job["Label"] == label, "SERVICE_LABEL")
        pid = _loaded(job, running=label in ctl.labels[:3])
        if label == ctl.labels[0]:
            receiver = pid
    require(receiver is not None, "RECEIVER")
    return receiver


def _pause():
    failed = []
    for path in (ctl.receiver / "PAUSE", ctl.learning / "PAUSE"):
        try:
            if not os.path.lexists(path):
                ctl.save(path, b"PAPER_DEADLINE\n")
            require(_file(path), "PAUSE")
        except (OSError, ValueError):
            failed.append(path.name)
    require(not failed, "START_BLOCK_FAILED")


def _halt():
    # Always attempt every label, even if a disable failed or a partial start
    # never loaded it. The subsequent readback decides whether bootout worked.
    targets = [ctl.domain + "/" + name for name in _labels(Path.cwd())]
    for action in ("disable", "bootout"):
        for target in targets:
            try:
                ctl.command("launchctl", action, target, timeout=3)
            except (OSError, subprocess.SubprocessError):
                continue


def _idle():
    m.quiescent()
    with ExitStack() as stack:
        for name in ("controller.lock", "host-budget.lock"):
            path = ctl.directory / name
            _file(path)
            handle = stack.enter_context(path.open("rb"))
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            require(os.path.samestat(path.stat(), os.fstat(handle.fileno())), "LOCK")
        ctl.idle()  # Includes inherited child locks and nonterminal journal rows.


def _review(record):
    from . import calendar, scope

    trust = record["trust"]
    root = Path(trust["series"])
    pins = {}
    for label in ("2", "5"):
        facts = study.read_v1(root / f"slot-{label}" / "source.json")
        require(facts["slot"] == int(label) and facts["run"] == trust["batch"]["run"], "SOURCE")
        folder, release = scope.read_order(trust, facts, cold=True)
        pins[label] = digest(
            study.read_v1(folder / "capture" / digest(release.order) / "host.json")
        )
    # calendar.review rechecks both signed closures, journals and shadow windows.
    return calendar.review(
        trust, pins, anchors=trust["keys"], preview_pin=record["preflight"]["preview"]
    )


def run(root, pin, generation, abort):
    """Entry of the managed job. Only the matching live launchd PID may act."""
    spec = _config(Path.cwd(), root, pin, generation)
    require(_loaded(spec, running=True) == os.getpid(), "SERVICE_OWNER")
    workspace(root)
    claim = _claim(pin, generation)
    path = root / "service-claim.json"
    result = root / "service-result.json"
    recovery = os.path.lexists(path) or os.path.lexists(root / "owner.json")
    if recovery:
        # Either independent record can identify a failed timer. A damaged
        # service claim may block completion, never the stop of a known owner.
        try:
            checked(path, digest(claim))
        except (ValueError, OSError, TypeError):
            require(json.loads(_file(root / "owner.json"))["schedule"] == pin, "SERVICE_CLAIM")

    def bound(key, action):
        require(key == generation, "GENERATION")
        action()

    def verify(key):
        bound(key, _idle)
        if not stop.requested:
            # Commit before the first lease or heartbeat. A crash even between
            # this write and owner creation must never arm a replacement.
            retain(path, claim)
        return True

    stop = h.GenerationStop(
        generation,
        block_starts=lambda k: bound(k, _pause),
        halt=lambda k: bound(k, _halt),
        verify=verify,
    )
    if recovery:
        # No receiver, schedule, series, archive or review read gates the stop.
        stop()
        checked(path, digest(claim))
    record = timer._schedule(root, pin)
    trust = record["trust"]
    require(digest(trust) == generation and Path(trust["checkout"]) == Path.cwd(), "GENERATION")
    if recovery and os.path.lexists(result):
        # Even a terminal record cannot replace the actual stop and readback.
        m.stopped()
        saved = study.read_v1(result)
        require(
            saved["status"] in ("REVIEW_CALLED", "MANUAL_REVIEW")
            and saved == dict(claim, status=saved["status"])
            and (Path(trust["series"]) / "review-started").is_dir(),
            "SERVICE_RESULT",
        )
        return saved["status"]
    if not recovery:
        require(
            _file(root / "service.plist") == plistlib.dumps(spec)
            and not any(
                os.path.lexists(root / name)
                for name in ("owner.json", "service-result.json", "ready.json", "handoff.json")
            ),
            "SERVICE_USED",
        )
    state = timer.serve(root, pin, stop=stop, review=lambda: _review(record), abort=abort)
    require(stop.confirmed and state in ("REVIEW_CALLED", "MANUAL_REVIEW"), "SERVICE_RESULT")
    retain(result, dict(claim, status=state))
    return state


def main():
    root, pin, generation = sys.argv[1:]
    abort = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: abort.set())
    run(Path(root), pin, generation, abort)


if __name__ == "__main__":
    main()
