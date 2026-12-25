"""Opt-in macOS integration test, never collected or started by pytest.

Invoke via scripts/pt -B -m tests.ops.paper_launchd_probe_v1 --run CASE.
Only the disposable timer is real. No PeakTrade jobs, state or agent files.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import plistlib
import re
import signal
import subprocess
import sys
import tempfile
from time import monotonic, sleep
import uuid

import pytest

from tests.ops import test_paper_service_v1 as sandbox

svc, ctl, timer = sandbox.svc, sandbox.ctl, sandbox.timer
require = svc.require
MODULE = "tests.ops.paper_launchd_probe_v1"
CASES = ("clean", "claim", "heartbeat", "bootout", "review", "login")
PARENT = Path("/private/tmp")


def _identity(base):
    require(
        base.parent == PARENT
        and re.fullmatch(r"deadline-[0-9a-f]{32}-[a-z0-9_]+", base.name)
        and base.resolve(strict=True) == base
        and base.is_dir()
        and base.stat().st_uid == os.getuid()
        and base.stat().st_mode & 0o077 == 0,
        "TEST_DIRECTORY",
    )
    return "local.deadlineprobe." + base.name[9:41]


def _event(**facts):
    print(json.dumps(dict(observed=monotonic(), **facts), sort_keys=True), flush=True)


def _control(*args):
    return subprocess.run(
        ["/bin/launchctl", *args],
        capture_output=True,
        timeout=10,
        text=True,
    )


def _print(base):
    target = ctl.domain + "/" + _identity(base)
    output = _control("print", target)
    if output.returncode == 113:
        return None
    output.check_returncode()
    return output.stdout


def _bind(mp, base):
    """Reuse the actual job configuration, changing just its label and entry module."""
    label = _identity(base)
    original = svc._config

    def spec(*args):
        job = original(*args)
        require(job["ProgramArguments"][3] == "scripts.ops.paper_evidence_v1.service", "MODULE")
        job["ProgramArguments"][3] = MODULE
        return job

    mp.setattr(svc, "LABEL", label)
    mp.setattr(svc, "_config", spec)
    fake = ctl.command
    require(type(fake) is sandbox.Launch and fake.base == base, "ISOLATION")

    def command(program, action, target=None, **kw):
        if (program, action, target) == ("launchctl", "print", ctl.domain + "/" + label):
            output = _print(base)
            require(output is not None, "NOT_LOADED")
            return output
        # All six service controls and their state are private doubles.
        return fake(program, action, target, **kw)

    mp.setattr(ctl, "command", command)


def _wait(base, condition, timeout=45, *, cleanup=False):
    limit = monotonic() + timeout
    while True:
        if not cleanup and (base / "error").exists():
            raise RuntimeError((base / "error").read_text())
        result = condition()
        if result:
            return result
        require(monotonic() < limit, "PROBE_TIMEOUT")
        sleep(0.05)


@contextmanager
def _managed(p, *, login=False):
    base = p.base
    label = _identity(base)
    target = ctl.domain + "/" + label
    path = base / "supervisor/service.plist"
    require(p.root == path.parent and path.parent.resolve() == path.parent, "TEST_ROOT")
    expected = svc._config(Path.cwd(), p.root, p.schedule, p.gen)
    args = [str(Path.cwd() / "scripts/pt"), "-B", "-m", MODULE, str(p.root), p.schedule, p.gen]
    if login:
        path = base / "agents" / (label + ".plist")
        require(path.resolve() == path and ctl.agents == path.parent, "TEST_AGENTS")
        expected = svc._login_spec(expected)
        args.append("--resume-only")
    job = plistlib.loads(svc._file(path))
    require(
        job == expected
        and job["Label"] == label
        and job["ProgramArguments"] == args
        and job["KeepAlive"] == dict(SuccessfulExit=False)
        and _print(base) is None,
        "TEST_JOB",
    )
    subprocess.run(
        ["/usr/bin/plutil", "-lint", str(path)], check=True, capture_output=True, timeout=5
    )
    _event(action="bootstrap", label=label, case=(base / "case").read_text())

    def cancel(*_):
        raise KeyboardInterrupt

    old = signal.signal(signal.SIGTERM, cancel)
    try:
        _control("bootstrap", ctl.domain, str(path)).check_returncode()
        yield
    finally:
        signal.signal(signal.SIGTERM, old)
        output = _print(base)
        if output is not None:
            require(f"\tpath = {path}\n" in output, "UNRELATED_JOB")
            _control("bootout", target).check_returncode()
        _wait(base, lambda: _print(base) is None, timeout=10, cleanup=True)
        _event(action="absent", label=label)


def _worker(root, pin, generation):
    base = root.parent
    _identity(base)
    require(root == base / "supervisor" and root.resolve() == root, "TEST_ROOT")
    case = (base / "case").read_text()
    require(case in CASES, "CASE")
    # The disposable worker has a bounded lifetime even if the driver disappears.
    signal.signal(signal.SIGALRM, lambda *_: os._exit(0))
    signal.alarm(90)
    try:
        with pytest.MonkeyPatch.context() as mp:
            sandbox.wire(mp, base)
            _bind(mp, base)
            record = timer._schedule(root, pin)
            require(
                record["trust"]["series"] == str(base / "series")
                and svc.digest(record["trust"]) == generation,
                "SCOPE",
            )
            index = len(list(base.glob("start-*.json"))) + 1
            require(index <= 3, "RESTART_LOOP")
            ctl.dump(
                base / f"start-{index}.json",
                dict(pid=os.getpid(), parent=os.getppid(), mono=monotonic()),
            )
            mp.setattr(sandbox.h, "preflight", lambda *a, **kw: record["preflight"])
            mp.setattr(
                timer,
                "time",
                lambda: (
                    3
                    if index == 1 and not (base / "due").exists()
                    else record["trust"]["review_at"]
                ),
            )

            def interrupt(point):
                if case == point and index == (1 if point == "claim" else 2):
                    (base / "interrupt").touch()
                    sleep(60)
                    raise RuntimeError("NO_INTERRUPT")

            lease = timer._lease

            def before_lease(*args):
                interrupt("claim")
                require(index == 1 and case != "login", "SECOND_LEASE")
                return lease(*args)

            mp.setattr(timer, "_lease", before_lease)

            def review(rec):
                with (base / "review").open("xb") as f:
                    f.write(b"entered")
                interrupt("review")
                (base / "review-returned").touch()

            command = ctl.command

            def wrapped(*args, **kw):
                result = command(*args, **kw)
                if args[1] == "bootout":
                    interrupt("bootout")
                return result

            mp.setattr(ctl, "command", wrapped)
            mp.setattr(svc, "_review", review)
            svc.main()
    except Exception as exc:
        # A harness failure must not create an endless KeepAlive retry.
        ctl.save(base / "error", str(exc).encode()[:300])


def _running(p, index):
    entry = json.loads((p.base / f"start-{index}.json").read_bytes())
    pid = svc._loaded(p.spec, running=True, source=p.root / "service.plist")
    require(entry["pid"] == pid and entry["parent"] == 1, "PARENT")
    _event(action="running", index=index, **entry)
    return pid


def _kill(p, index):
    pid = _running(p, index)
    target = ctl.domain + "/" + _identity(p.base)
    _event(action="SIGKILL", pid=pid, index=index)
    _control("kill", "SIGKILL", target).check_returncode()


def _archive(p, case):
    # Before the first lease no activation markers can have been staged.
    markers = {} if case == "claim" else sandbox.h.markers(p.trust)
    directory = p.folder / "shutdown"
    receipt = svc.study.read_v1(p.folder / "shutdown.json")
    require(
        receipt["series"] == p.gen
        and receipt["markers"] == {k: ctl.sha(v) for k, v in markers.items()}
        and {path.name for path in directory.iterdir()} == set(markers),
        "MARKER_SET",
    )
    for name, value in markers.items():
        require(svc._file(directory / name) == value, "MARKER")


def _verify(p, case, beat):
    expected = {"clean": 1, "claim": 2, "heartbeat": 2, "bootout": 3, "review": 3, "login": 1}[case]
    require(not (p.base / "error").exists(), "WORKER_ERROR")
    entries = [json.loads(path.read_bytes()) for path in sorted(p.base.glob("start-*.json"))]
    require(
        len(entries) == expected
        and len({e["pid"] for e in entries}) == expected
        and all(e["parent"] == 1 for e in entries),
        "PROCESS_HISTORY",
    )
    output = _print(p.base)
    require(
        output
        and f"\truns = {expected}\n" in output
        and "\tlast exit code = 0\n" in output
        and "\tpid = " not in output,
        "LAUNCHD_HISTORY",
    )
    status = svc.study.read_v1(p.root / "service-result.json")["status"]
    require(
        status == ("MANUAL_REVIEW" if case == "review" else "REVIEW_CALLED")
        and (p.base / "review").exists()
        and (p.base / "review-returned").exists() == (case != "review"),
        "REVIEW",
    )
    svc.m.stopped()
    svc._idle()
    _archive(p, case)
    if case in ("claim", "login"):
        require(
            not (p.root / "owner.json").exists() and not (p.folder / "paper-guard.json").exists(),
            "REARM",
        )
    else:
        require(timer.read_heartbeat(p.trust) == beat, "REARM")
        try:
            timer.verify_pulse(p.trust, beat)
        except (ValueError, ProcessLookupError):
            pass
        else:
            raise AssertionError("ORPHAN_PULSE")
    _event(action="verified", case=case, entries=entries, launchd_runs=expected, status=status)


def probe(case):
    require(sys.platform == "darwin" and os.getuid() != 0 and case in CASES, "MACOS_USER")
    prefix = "deadline-" + uuid.uuid4().hex + "-"
    with (
        tempfile.TemporaryDirectory(dir=PARENT, prefix=prefix) as tmp,
        pytest.MonkeyPatch.context() as mp,
    ):
        base = Path(tmp)
        p = sandbox.make_job(base, mp)
        _bind(mp, base)
        (base / "case").write_text(case)
        ctl.save(p.root / "service.plist", svc.template(p.root, p.schedule))
        p.spec = plistlib.loads((p.root / "service.plist").read_bytes())
        if case == "login":
            # Exercise the exact login argv, loader and recovery in an existing
            # GUI domain. Never install a persistent job or simulate a logout.
            path, raw = svc.login_agent(p.root, p.schedule)
            require(
                path == base / "agents" / (_identity(base) + ".plist") and path.resolve() == path,
                "TEST_AGENTS",
            )
            require(
                svc.provision_login(p.root, p.schedule, confirmation=p.gen) == path
                and svc._file(path) == raw,
                "PROVISION",
            )
            sandbox.claim(p)
            (base / "due").touch()
        with _managed(p, login=case == "login"):
            beat = None
            if case == "claim":
                _wait(base, lambda: (base / "interrupt").exists())
                require(
                    (p.root / "service-claim.json").is_file()
                    and not (p.root / "owner.json").exists(),
                    "CLAIM",
                )
                _kill(p, 1)
            elif case != "login":
                _wait(base, lambda: (p.folder / "paper-guard.json").is_file())
                beat = timer.read_heartbeat(p.trust)
                mp.setattr(timer, "time", lambda: 3)
                timer.ready(p.trust, **p.options)
                sandbox.activate_double(p)
                svc.confirm(p.trust, beat, active=True)
                if case == "clean":
                    _running(p, 1)
                    (base / "due").touch()
                else:
                    _kill(p, 1)
                    if case in ("bootout", "review"):
                        _wait(base, lambda: (base / "interrupt").exists())
                        require(not (p.root / "service-result.json").exists(), "EARLY_RESULT")
                        remaining = sum((base / label).exists() for label in sandbox.LABELS)
                        require(
                            remaining == (5 if case == "bootout" else 0)
                            and (p.folder / "review-started").exists() == (case == "review"),
                            "INTERRUPT_PHASE",
                        )
                        _event(action="interrupted", case=case, remaining=remaining)
                        _kill(p, 2)
            _wait(base, lambda: (p.root / "service-result.json").is_file())
            _wait(base, lambda: "\tlast exit code = 0\n" in (_print(base) or ""))
            sleep(p.spec["ThrottleInterval"] + 2)
            _verify(p, case, beat)
    require(not base.exists(), "CLEANUP")
    _event(action="cleaned", case=case, removed=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--run":
        probe(sys.argv[2])
    elif len(sys.argv) == 4 or (len(sys.argv) == 5 and sys.argv[4] == "--resume-only"):
        _worker(Path(sys.argv[1]), *sys.argv[2:4])
    else:
        raise SystemExit("Pass --run and an explicit probe case")
