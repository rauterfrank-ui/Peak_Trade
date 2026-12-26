"""One launchd job for one approved Paper timer. No load or start commands.

The first launch uses service.plist in the private schedule directory.
The separate, optional login_agent definition belongs in the user's LaunchAgents
directory, mode 0600. Both share one GUI label. Only the private job can arm.
The login definition must be retired before provisioning another generation.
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
from tempfile import NamedTemporaryFile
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


def _login_spec(spec):
    return dict(spec, ProgramArguments=[*spec["ProgramArguments"], "--resume-only"])


def login_agent(root, pin):
    """Return the exact login path and bytes for separate provisioning. No writes."""
    spec = _login_spec(plistlib.loads(template(root, pin)))
    return ctl.agents / (LABEL + ".plist"), plistlib.dumps(spec)


def provision_login(root, pin, *, confirmation):
    """Explicit, cold provisioning only. Never called by registration or recovery.

    Stage the resume-only plist before loading the private first-run job.
    Never overwrite an existing registration or load the job in this session.
    """
    record = timer._schedule(root, pin)
    target, raw = login_agent(root, pin)
    parent = target.parent
    require(
        confirmation == digest(record["trust"])
        and Path(record["trust"]["checkout"]) == Path.cwd()
        and parent.resolve(strict=True) == parent
        and parent.stat().st_uid == os.getuid()
        and not parent.stat().st_mode & 0o022
        and _file(root / "service.plist") == template(root, pin)
        and {p.name for p in root.iterdir()} == {"schedule.json", "service.plist"},
        "LOGIN_PROVISION",
    )
    timer._recheck(record)
    m.stopped()
    _idle()
    with NamedTemporaryFile(dir=parent) as staged:
        staged.write(raw)
        staged.flush()
        os.fsync(staged.fileno())
        os.link(staged.name, target)
    m.ins._sync(parent)
    require(_file(target) == raw, "LOGIN_AGENT")
    return target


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


def _current(root, pin, generation):
    """Bind shared stop targets to this generation, even after losing both claims."""
    evidence = ctl.directory / "paper-evidence.json"
    enabled = ctl.directory / "enabled.json"
    if os.path.lexists(evidence):
        trust = json.loads(_file(evidence))
    elif os.path.lexists(enabled):
        trust = timer._schedule(root, pin)["trust"]
    else:
        return False
    require(
        digest(trust) == generation
        and Path(trust["supervisor"]) == root
        and Path(trust["checkout"]) == Path.cwd(),
        "FOREIGN",
    )
    for name, value in h.markers(trust).items():
        path = ctl.directory / name
        if os.path.lexists(path):
            require(_file(path) == value, "FOREIGN")
    return True


def _identified(root, pin, claim):
    try:
        checked(root / "service-claim.json", digest(claim))
        return True
    except (ValueError, OSError, TypeError):
        try:
            return json.loads(_file(root / "owner.json"))["schedule"] == pin
        except (ValueError, OSError, TypeError, KeyError):
            return False


def run(root, pin, generation, abort, *, resume_only=False, followup=None):
    """An isolated caller can supply a separately bound offline successor."""
    state = _run(root, pin, generation, abort, resume_only=resume_only)
    if followup is not None and state == "REVIEW_CALLED":
        from scripts.ops.solo_paper_v1.followup import advance

        return advance(root, pin, generation, followup)
    return state


def _run(root, pin, generation, abort, *, resume_only):
    """Entry of the managed job. Only the matching live launchd PID may act."""
    spec = _config(Path.cwd(), root, pin, generation)
    source = root / "service.plist"
    if resume_only:
        spec = _login_spec(spec)
        source = ctl.agents / (LABEL + ".plist")
        require(_file(source) == plistlib.dumps(spec), "LOGIN_AGENT")
    require(_loaded(spec, running=True, source=source) == os.getpid(), "SERVICE_OWNER")
    workspace(root)
    claim = _claim(pin, generation)
    path = root / "service-claim.json"
    result = root / "service-result.json"
    blocked = root / "recovery-blocked.json"
    identified = _identified(root, pin, claim)
    quarantined = os.path.lexists(blocked)
    guarded = resume_only or not identified or quarantined
    current = guarded and _current(root, pin, generation)
    recovery = identified or current or quarantined
    if resume_only and not recovery:
        return "MANUAL_REVIEW"

    def bound(key, action):
        require(key == generation, "GENERATION")
        if guarded and recovery and action in (_pause, _halt):
            # With no current markers a stale job may only verify idle
            # controls and finish an interrupted archive or review.
            if not current or not _current(root, pin, generation):
                m.stopped()
                return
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
        # A known process restart stops even when the schedule is unreadable.
        stop()
        if not identified or quarantined:
            # The active markers justify a stop, never a reconstructed claim.
            retain(blocked, dict(claim, status="MANUAL_REVIEW"))
        else:
            checked(path, digest(claim))
    record = timer._schedule(root, pin)
    trust = record["trust"]
    require(digest(trust) == generation and Path(trust["checkout"]) == Path.cwd(), "GENERATION")
    if recovery and (not identified or quarantined):
        # Seal and archive only the pinned generation. A crash between marker
        # removals must resume this same branch without entering the review.
        h.archive(trust, confirmation=generation)
        m.stopped()
        return "MANUAL_REVIEW"
    if recovery and os.path.lexists(result):
        from scripts.ops.solo_paper_v1 import settlement

        # Even a terminal record cannot replace the actual stop and readback.
        m.stopped()
        saved = study.read_v1(result)
        if saved["status"] == "REVIEW_CALLED" and settlement.rehearsal(trust):
            return settlement.acknowledge(record, claim, existing=saved)
        if saved["status"] == "EXCLUDED_INCOMPLETE":
            from scripts.ops.offline_flat_originals_v1 import verify_existing

            with verify_existing():
                exclusion = settlement.exclude(record)
            require(
                exclusion
                and saved == dict(claim, status="EXCLUDED_INCOMPLETE", exclusion=exclusion),
                "SERVICE_RESULT",
            )
            return saved["status"]
        require(
            saved["status"] in ("REVIEW_CALLED", "MANUAL_REVIEW")
            and saved == dict(claim, status=saved["status"])
            and (
                (Path(trust["series"]) / "review-started").is_dir()
                or (
                    saved["status"] == "MANUAL_REVIEW"
                    and os.path.lexists(root / "review-intent.json")
                )
            ),
            "SERVICE_RESULT",
        )
        return saved["status"]
    if recovery:
        from scripts.ops.solo_paper_v1 import settlement

        if settlement.rehearsal(trust):
            if os.path.lexists(Path(trust["series"]) / "review.json"):
                return settlement.acknowledge(record, claim)
            if os.path.lexists(root / "review-published.json"):
                # A known publication has disappeared. Never replace it.
                retain(result, dict(claim, status="MANUAL_REVIEW"))
                return "MANUAL_REVIEW"
            if os.path.lexists(root / "review-plan.json") or os.path.lexists(
                root / "review-draft.json"
            ):
                settlement.finish(record, claim, restart=True)
                return settlement.acknowledge(record, claim)
    if not recovery:
        require(
            _file(root / "service.plist") == plistlib.dumps(spec)
            and not any(
                os.path.lexists(root / name)
                for name in (
                    "owner.json",
                    "service-claim.json",
                    "service-result.json",
                    "ready.json",
                    "handoff.json",
                    "review-intent.json",
                )
            ),
            "SERVICE_USED",
        )
    exclusion = None
    receipt = dict(claim)

    def review():
        from scripts.ops.solo_paper_v1 import settlement

        if settlement.rehearsal(trust):
            receipt["review"] = settlement.finish(record, claim, restart=False)
        else:
            _review(record)

    def exclude():
        from scripts.ops.solo_paper_v1 import settlement

        nonlocal exclusion
        exclusion = settlement.exclude(record)
        return exclusion is not None

    state = timer.serve(root, pin, stop=stop, review=review, abort=abort, exclude=exclude)
    expected = ("EXCLUDED_INCOMPLETE",) if exclusion else ("REVIEW_CALLED", "MANUAL_REVIEW")
    require(stop.confirmed and state in expected, "SERVICE_RESULT")
    receipt["status"] = state
    if exclusion:
        receipt["exclusion"] = exclusion
    retain(result, receipt)
    return state


def main():
    root, pin, generation, *options = sys.argv[1:]
    require(options in ([], ["--resume-only"]), "SERVICE_ARGS")
    abort = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: abort.set())
    run(Path(root), pin, generation, abort, resume_only=bool(options))


if __name__ == "__main__":
    main()
