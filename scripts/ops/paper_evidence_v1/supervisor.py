"""One external Paper timer. No service activation, marker installation or dispatch.

Run serve in a dedicated process, outside the receiver. The caller supplies
generation-bound shutdown and review actions. Registration alone never arms it.
"""

from contextlib import contextmanager
import fcntl
import json
from math import isfinite
import os
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep, time

from nacl.signing import SigningKey

from scripts.ops.offline_flat_originals_v1 import checked, digest, retain, study, workspace
from src.ops.filegate_recovery_authority_v1 import _signed, _verify
from . import continuation
from . import handover as h
from .maintenance import ctl, require, _file


def register(preview, pin, anchors, *, directory, confirmation, controller, journal_pin):
    """Persist the independently confirmed preview and inactive installation."""
    options = dict(
        directory=directory,
        confirmation=confirmation,
        controller=controller,
        journal_pin=journal_pin,
    )
    check = h.preflight(preview, pin, anchors, **options)
    trust = checked(preview / "preview.json", pin)["trust"]
    root = Path(trust["supervisor"])
    workspace(root)
    require(not any(root.iterdir()), "SUPERVISOR_USED")
    return retain(
        root / "schedule.json",
        dict(
            trust=trust,
            preflight=check,
            directory=str(directory),
            controller=str(controller),
            authority="NONE",
        ),
    )


def _schedule(root, pin):
    workspace(root)
    path = root / "schedule.json"
    _file(path)
    record = checked(path, pin)
    trust = record["trust"]
    check = record["preflight"]
    require(
        Path(trust["supervisor"]) == root
        and record["authority"] == check["authority"] == "NONE"
        and check["guard"] == h.timers(trust)
        and check["accepted"]["revision"] == trust["revision"]
        and check["accepted"]["receiver_sha256"] == trust["receiver_sha256"],
        "SCHEDULE",
    )
    continuation.verify_record(record)
    return record


def _recheck(record):
    if "continuation" in record:
        continuation.recheck(record)
        return
    trust = record["trust"]
    check = record["preflight"]
    accepted = check["accepted"]
    require(
        h.preflight(
            Path(trust["preview"]),
            check["preview"],
            trust["keys"],
            directory=Path(record["directory"]),
            confirmation=accepted["transaction"],
            controller=Path(record["controller"]),
            journal_pin=accepted["journal"],
        )
        == check,
        "PREFLIGHT_CHANGED",
    )


def read_heartbeat(trust):
    return json.loads(_file(Path(trust["series"]) / "paper-guard.json"))


@contextmanager
def _lease(root, pin):
    """One-use lock. A lost process cannot regain its heartbeat by reopening it."""
    key = SigningKey.generate()
    path = root / "owner.json"
    with path.open("xb") as handle:
        os.fchmod(handle.fileno(), 0o600)
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        owner = dict(
            schedule=pin,
            boot=ctl.boot_session(),
            pid=os.getpid(),
            identity=ctl.file_id(os.fstat(handle.fileno())),
            public=bytes(key.verify_key).hex(),
        )
        handle.write(json.dumps(owner, sort_keys=True).encode())
        handle.flush()
        os.fsync(handle.fileno())
        h.ins._sync(root)
        yield owner, key


def _signed_owner(trust, heartbeat):
    root = Path(trust["supervisor"])
    require({"schedule", "owner", "signature"}.issubset(heartbeat), "TIMER_PROOF")
    pin = heartbeat["schedule"]
    record = _schedule(root, pin)
    require(
        record["trust"] == trust and record["preflight"]["preview"] == heartbeat["preview"],
        "SCHEDULE",
    )
    path = root / "owner.json"
    owner = json.loads(_file(path))
    require(
        owner["schedule"] == pin
        and digest(owner) == heartbeat["owner"]
        and heartbeat["timers"] == h.timers(trust)
        and heartbeat["anchors"] == trust["keys"]
        and heartbeat["state"] == "ARMED"
        and type(owner["pid"]) is int
        and owner["pid"] > 0,
        "OWNER",
    )
    body = {k: v for k, v in heartbeat.items() if k != "signature"}
    _verify(dict(body=body, signature=heartbeat["signature"]), owner["public"])
    return path, owner


def verify_pulse(trust, heartbeat):
    """Check the live lock as well as the signed clock. No secret is persisted."""
    path, owner = _signed_owner(trust, heartbeat)
    require(owner["boot"] == ctl.boot_session(), "OWNER")
    os.kill(owner["pid"], 0)
    ctl.require_held(path, owner["identity"])


def _publish(record, owner, key, now):
    trust = record["trust"]
    folder = Path(trust["series"])
    workspace(folder)
    require(
        type(now) in (float, int)
        and isfinite(now)
        and 0 < now < trust["batch"]["expires"]
        and not os.path.lexists(folder / "closed.json"),
        "CLOSED",
    )
    body = dict(
        state="ARMED",
        at=now,
        anchors=trust["keys"],
        preview=record["preflight"]["preview"],
        timers=h.timers(trust),
        schedule=owner["schedule"],
        owner=digest(owner),
    )
    heartbeat = dict(body, signature=_signed(body, key)["signature"])
    verify_pulse(trust, heartbeat)
    ctl.dump(folder / "paper-guard.json", heartbeat)
    require(read_heartbeat(trust) == heartbeat, "HEARTBEAT_READBACK")
    return heartbeat


def ready(trust, *, anchors, preview_pin, schedule_pin):
    """Cold operator check while paused, before opening. Never install markers."""
    root = Path(trust["supervisor"])
    record = _schedule(root, schedule_pin)
    check = record["preflight"]
    require(
        record["trust"] == trust and check["preview"] == preview_pin and trust["keys"] == anchors,
        "ANCHORS",
    )
    expected = check["accepted"]
    require(
        h.acceptance(
            Path(record["directory"]),
            expected["transaction"],
            Path(record["controller"]),
            expected["journal"],
        )
        == expected,
        "INSTALLATION",
    )
    heartbeat = read_heartbeat(trust)
    now = time()
    from . import service

    h._armed(trust, heartbeat, now)
    service.confirm(trust, heartbeat, active=False)
    if "continuation" in record:
        continuation.current(record)
    now = time()
    h._armed(trust, heartbeat, now)
    require(heartbeat["schedule"] == schedule_pin and now < trust["batch"]["opens"], "ARM_TIME")
    return retain(
        root / "ready.json",
        dict(
            owner=heartbeat["owner"], schedule=schedule_pin, preview=preview_pin, authority="NONE"
        ),
    )


def require_ready(trust, heartbeat):
    path = Path(trust["supervisor"]) / "ready.json"
    _file(path)
    checked(
        path,
        digest(
            dict(
                owner=heartbeat["owner"],
                schedule=heartbeat["schedule"],
                preview=heartbeat["preview"],
                authority="NONE",
            )
        ),
    )


def handoff(trust, *, anchors, preview_pin, schedule_pin):
    """Record operator handoff only after arming and POLL_OK. Never queue work."""
    heartbeat = read_heartbeat(trust)
    require(heartbeat["schedule"] == schedule_pin, "SCHEDULE")
    from . import service

    request = h.admission(trust, heartbeat, anchors=anchors, preview_pin=preview_pin)
    receiver = service.confirm(trust, heartbeat, active=True)
    if trust["batch"]["key"] != trust["calendar"]["development"][0]:
        continuation.current(_schedule(Path(trust["supervisor"]), schedule_pin))
    now = time()
    h.guard(trust, heartbeat, now)
    h.calendar.require_series_window(trust, int(now))
    packet = dict(
        request=request,
        owner=heartbeat["owner"],
        schedule=schedule_pin,
        at=now,
        pulse=heartbeat,
        poll=h.poll_ready(trust["revision"], now, receiver=receiver),
        authority="NONE",
    )
    root = Path(trust["supervisor"])
    pin = retain(root / "handoff.json", packet)
    return dict(request=request, receipt=pin, authority="NONE")


def require_handoff(trust, run):
    """Bind the original request time, not each later child check, to the handoff."""
    heartbeat = read_heartbeat(trust)
    h.guard(trust, heartbeat, time())
    packet = _receipt(trust, run)
    if trust["batch"]["key"] != trust["calendar"]["development"][0]:
        continuation.dispatch(trust, heartbeat["schedule"])
    require(
        packet["at"] <= time()
        and packet["owner"] == heartbeat["owner"]
        and packet["schedule"] == heartbeat["schedule"],
        "HANDOFF",
    )


def _receipt(trust, run):
    path = Path(trust["supervisor"]) / "handoff.json"
    _file(path)
    packet = study.read_v1(path)
    heartbeat = packet["pulse"]
    _signed_owner(trust, heartbeat)
    require_ready(trust, heartbeat)
    request = dict(
        key=trust["batch"]["key"],
        revision=trust["revision"],
        run=trust["batch"]["run"],
        authority="NONE",
    )
    require(
        run.id == request["run"]
        and run.sha == request["revision"]
        and packet["request"] == request
        and packet["authority"] == "NONE"
        and packet["schedule"] == heartbeat["schedule"]
        and packet["owner"] == heartbeat["owner"]
        and type(packet["at"]) in (int, float)
        and isfinite(packet["at"])
        and trust["batch"]["opens"] <= packet["at"] < trust["batch"]["expires"]
        and 0 <= packet["at"] - packet["poll"] <= 180
        and run.created - packet["poll"] <= 180
        and 0 <= packet["at"] - heartbeat["at"] < 90
        and int(packet["at"]) <= run.created < heartbeat["at"] + 90,
        "HANDOFF",
    )

    return packet


def audit_handoff(trust, run, preview_pin):
    """Reconstruct the original handoff after shutdown, without demanding a live PID."""
    packet = _receipt(trust, run)
    require(packet["pulse"]["preview"] == preview_pin, "PREVIEW")
    return digest(packet)


def _watch(record, owner, key, abort):
    """The countdown never performs receiver, heartbeat or archive I/O."""
    trust = record["trust"]
    wall, mono = time(), monotonic()
    require(
        type(wall) in (float, int)
        and isfinite(wall)
        and 0 < wall < trust["batch"]["opens"]
        and type(mono) in (float, int)
        and isfinite(mono),
        "ARM_TIME",
    )
    due = mono + (trust["shutdown"] - wall)
    done, failed = Event(), Event()
    last = mono
    errors = []

    def writer():
        nonlocal last
        try:
            while not done.is_set():
                stamp = time()
                if stamp >= trust["batch"]["expires"]:
                    return
                began = monotonic()
                _publish(record, owner, key, stamp)
                last = began
                if done.wait(15):
                    return
        except BaseException as exc:
            errors.append(exc)
            failed.set()

    thread = Thread(target=writer, daemon=True, name="paper-heartbeat")
    thread.start()
    try:
        while True:
            now, tick = time(), monotonic()
            if failed.is_set():
                raise RuntimeError("HEARTBEAT_FAILED") from errors[0]
            if not (
                type(now) in (int, float)
                and type(tick) in (int, float)
                and isfinite(now)
                and isfinite(tick)
                and now >= wall
                and tick >= mono
            ):
                raise ValueError("CLOCK")
            if now >= trust["shutdown"] or tick >= due or abort.is_set():
                return
            if now < trust["batch"]["expires"]:
                require(thread.is_alive() and tick - last < 90, "HEARTBEAT_LOST")
            wall, mono = now, tick
            abort.wait(min(1, trust["shutdown"] - now, due - tick))
    finally:
        # Never wait for a blocked writer before the independent stop.
        done.set()


def serve(root, pin, *, stop, review, abort, exclude=None):
    """Blocking external entry point. Restart after any claim is stop-only."""
    record = _schedule(root, pin)
    trust = record["trust"]
    generation = digest(trust)
    require(
        type(stop) is h.GenerationStop
        and stop.confirmation == generation
        and all(callable(fn) for fn in (stop.block_starts, stop.halt, stop.verify, review)),
        "GENERATION",
    )
    with (root / "schedule.json").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(
            os.path.samestat(os.fstat(lock.fileno()), (root / "schedule.json").stat())
            and _schedule(root, pin) == record,
            "LOCK",
        )
        if not os.path.lexists(root / "owner.json") and not stop.requested:
            _recheck(record)
            require(stop.verify(generation) is True, "STOP_UNCONFIRMED")
            require(not any(Path(trust["series"]).iterdir()), "SERIES_USED")
            try:
                with _lease(root, pin) as (owner, key):
                    if not abort.is_set():
                        _watch(record, owner, key, abort)
            except BaseException:
                stop()
                raise
        # The lease is gone before a normal stop. No archive is needed to halt.
        stop()
        while True:
            now = time()
            state = h.deadline(
                trust,
                confirmation=generation,
                now=now,
                stop=stop,
                review=review,
                aborted=True,
                exclude=exclude,
            )
            if state != "STOPPED":
                return state
            sleep(min(30, max(0, trust["review_at"] - time())))
