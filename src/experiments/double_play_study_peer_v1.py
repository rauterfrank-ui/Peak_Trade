"""One-shot Paper research mailbox. Review signing belongs to the separate worker."""

import ctypes
import errno
import json
from functools import cache
import os
import select
import sys
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar, copy_context
from math import isfinite
from threading import Event, Lock, Thread, TIMEOUT_MAX
from pathlib import Path
import tempfile
from time import monotonic, sleep
from src.experiments import double_play_study_control_v1 as control
from src.experiments import double_play_study_review_v1 as review
from src.experiments import double_play_study_store_v1 as store
from src.experiments import double_play_economic_loop_v1 as loop
from src.experiments.double_play_comparison_lock_v1 import digest, encode, pin, read
from src.experiments.double_play_study_sources_v1 import raw
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1


def check(ok, reason):
    if not ok:
        raise ValueError("PEER_" + reason)


_stop = ContextVar("paper5_request_stop", default=None)


def check_time():
    stop = _stop.get()
    check(stop is None or monotonic() < stop, "TIMEOUT")


@contextmanager
def budget(stop):
    """Nested delivery, witness and readback share the earliest monotonic cutoff."""
    parent = _stop.get()
    token = _stop.set(min(parent, stop) if parent is not None else stop)
    try:
        check_time()
        yield
        check_time()
    finally:
        _stop.reset(token)


def within_budget(call, *args):
    """Bound even a non-cooperative model reader. A late return has no consumer."""
    from concurrent.futures import Future

    check_time()
    stop = _stop.get()
    check(stop is not None, "TIMEOUT")
    result = Future()

    def obtain():
        try:
            check_time()
            result.set_result(call(*args))
        except BaseException as exc:
            result.set_exception(exc)

    Thread(target=copy_context().run, args=(obtain,), daemon=True, name="paper5-frame").start()
    try:
        answer = result.result(timeout=max(0, stop - monotonic()))
    except TimeoutError as exc:
        raise ValueError("PEER_TIMEOUT") from exc
    check_time()
    return answer


@contextmanager
def mailbox_wait(*folders, fallback=sleep):
    """Wake on a directory change. Only the subsequent verified read is evidence.

    Arm before looking up the response to cover publication between lookup and
    sleep. Poll as before on other systems or when a watch is unavailable.
    """
    if not hasattr(select, "kqueue") or not folders or None in folders:
        yield fallback
        return
    with ExitStack() as stack:
        try:
            queue = select.kqueue()
            stack.callback(queue.close)
            events = []
            for folder in folders:
                fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                stack.callback(os.close, fd)
                events.append(
                    select.kevent(
                        fd,
                        filter=select.KQ_FILTER_VNODE,
                        flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                        fflags=select.KQ_NOTE_WRITE,
                    )
                )
            queue.control(events, 0, 0)
        except OSError:
            stack.close()
            yield fallback
            return

        def wait(seconds):
            try:
                queue.control(None, len(events), seconds)
            except OSError:
                fallback(seconds)

        yield wait


@cache
def _exclusive_rename():
    """Same no-replace semantics as offline proposal publication, for regular files."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin" and hasattr(libc, "renameatx_np"):
        rename, flag = libc.renameatx_np, 0x00000004  # RENAME_EXCL
    elif sys.platform == "linux" and hasattr(libc, "renameat2"):
        rename, flag = libc.renameat2, 1  # RENAME_NOREPLACE
    else:
        raise OSError("Exclusive mailbox publication unavailable")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    return rename, flag


def publish(folder, key, packet):
    """Atomic no-replace delivery. Retry only with identical contents."""
    check(pin(key), "ADDRESS")
    publish_bytes(Path(folder) / (key + ".json"), encode(packet))


def publish_bytes(path, data):
    """Single-link publication for immutable research files, including Paper sidecars."""
    folder = path.parent
    require_nonlive_write_paths_v1(path)
    check(folder.is_dir() and folder.resolve() == folder, "PATH")
    store.require_capacity(folder, planned=len(data))
    check_time()
    rename, flag = _exclusive_rename()
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # A link followed by unlink briefly exposes a file with two names.
        # An awakened reader must be able to enforce nlink == 1 immediately.
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as file:
            tmp = Path(file.name)
            published = False
            try:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
                check_time()
                if rename(fd, os.fsencode(tmp.name), fd, os.fsencode(path.name), flag) == 0:
                    published = True
                else:
                    code = ctypes.get_errno()
                    if code != errno.EEXIST:
                        raise OSError(code, os.strerror(code))
            finally:
                if not published:
                    tmp.unlink(missing_ok=True)
        os.fsync(fd)
    finally:
        os.close(fd)
    check(raw(path) == data, "CONFLICT")


class Exchange:
    """Producer side. The transport carries no review or issuer key."""

    def __init__(self, directory, sign_producer, notify, timeout):
        self.directory = directory
        self.sign = sign_producer
        self.notify = notify
        check(isfinite(timeout) and 0 < timeout <= TIMEOUT_MAX, "TIMEOUT")
        self.timeout = timeout
        self._active = Lock()
        self._expired = Event()

    def _request(self, kind, head, group, key, *, message=None):
        # A foreign callback, signer, filesystem or readback may block. Do not
        # join it on timeout. A timed-out channel can never start another worker.
        check(self._active.acquire(blocking=False), "BUSY")
        try:
            check(not self._expired.is_set(), "TIMEOUT")
            stop = monotonic() + self.timeout
            if _stop.get() is not None:
                stop = min(stop, _stop.get())
            done = Event()
            errors = []

            def deliver():
                try:
                    with budget(stop):
                        if message is not None:
                            packet = self.directory.wrap("inbox", head, message, self.sign)
                            check_time()
                            publish(self.directory.inbox, head, packet)
                        check_time()
                        self.notify(kind, head)
                        owner = getattr(self.directory, "owner", None)
                        with mailbox_wait(owner / group if owner else None) as wait:
                            while True:
                                check_time()
                                if self.directory.get(group, key, optional=True) is not None:
                                    break
                                wait(min(0.01, max(0, stop - monotonic())))
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    done.set()

            if monotonic() < stop:
                Thread(
                    target=copy_context().run, args=(deliver,), daemon=True, name="paper5-receipt"
                ).start()
            # A single long timed wait can be coalesced well beyond its
            # expiration. Sleep in shrinking intervals, with no spin phase.
            while (remaining := stop - monotonic()) > 0:
                if done.wait(remaining * 2 / 3 if remaining > 0.001 else remaining):
                    break
            if not done.is_set() or monotonic() >= stop:
                self._expired.set()
                raise ValueError("PEER_TIMEOUT")
            if errors:
                raise errors[0]
        finally:
            self._active.release()

    def submit(self, message):
        head = message["body"]["parent"]
        self._request("RECEIVE", head, "events", head, message=message)

    def review(self, head, report=None):
        self._request("VERIFY", head, "reviews" if report else "witnesses", report or head)


def process(
    root, *, directory, trusted, expected, kind, sign_reviewer, retain=False, defer_moved=False
):
    """Invoke in the reviewer environment. Never accepts evidence from the notification."""
    from src.experiments.double_play_study_trust_v1 import VerifiedDirectory

    check(isinstance(directory, VerifiedDirectory) and kind in ("RECEIVE", "VERIFY"), "ROLE")
    p = read(directory.get("programs", trusted), trusted)
    with store.reader(root) as db:
        state, panel = control._resume(db, trusted, loop)
        check(state and state["trust"] == directory.identity, "HEAD")
        # A long-lived reviewer can observe a different committed head between
        # mailbox selection and this read transaction. Do no work on a stale request.
        if defer_moved and expected != state["head"]:
            return None
        check(expected == state["head"], "HEAD")
        now = control.registration.time_ns()
        task = control._next(p, panel["body"]["plan"], state, now)
        check(task and task["due"] and state["at_ns"] <= now, "TIME")
        limits = review.rule(p, directory, now)
        if kind == "RECEIVE":
            group, key = "events", expected
            check(task["step"] not in ("REVIEW", "REGISTER"), "STEP")
        elif task["step"] == "REVIEW":
            group, key = "reviews", state["context"]["report"]["sha256"]
        else:
            check("pending" in state, "PENDING")
            group, key = "witnesses", expected
        origin = None
        if "originals" in p and kind == "RECEIVE":
            control.originals.audit(db, p, directory)
            entry = directory.feed(dict(head=expected), None)
            origin = control.originals.verify(
                p, directory, task, state["context"], read(entry, entry["sha256"]), now
            )

        def verify_copy(value):
            if "originals" not in p or kind != "VERIFY":
                return
            # A fresh VERIFY always goes through review._evaluate_snapshot, which
            # audits this transaction itself. Recovered receipts take this path.
            control.originals.audit(db, p, directory)
            check(value["chain"] == state["original_chain"], "ORIGINAL_CHANGED")
            if group == "reviews":
                from src.experiments.double_play_study_paper_v1 import reconcile

                check(
                    value["bookings"] == reconcile(directory.receiver, state["context"], program=p),
                    "BOOKINGS_CHANGED",
                )

        prior = directory.get(group, key, optional=True)
        if prior is not None and origin is not None:
            check(prior["origin"] == origin, "ORIGINAL_CHANGED")
        if prior is not None:
            verify_copy(prior)
        if retain:
            # Keep the identical signed bytes across a lost delivery or a cold reviewer.
            copies = directory.owner / "reviewer-copies"
            require_nonlive_write_paths_v1(copies)
            copies.mkdir(exist_ok=True, mode=0o700)
            check(copies.resolve() == copies, "COPY_PATH")
            address = digest([directory.identity, trusted, expected, group, key])
            copy = copies / (address + ".json")
            if os.path.lexists(copy):
                packet = json.loads(raw(copy))
                saved = directory.unwrap(group, key, packet)
                if origin is not None:
                    check(saved["origin"] == origin, "ORIGINAL_CHANGED")
                if prior is not None:
                    check(saved == prior, "RECEIPT_CHANGED")
                else:
                    verify_copy(saved)
                    if kind == "RECEIVE":
                        message = directory.feed(dict(head=expected), None)
                        check(
                            message and saved["digest"] == digest(read(message, message["sha256"])),
                            "INPUT_CHANGED",
                        )
                    _delivery_window(p, directory, now, task, group, state)
                    publish(directory.owner / group, key, packet)
                    check(directory.get(group, key) == saved, "READBACK")
                return group, key, saved
            if prior is not None:
                packet = json.loads(raw(directory.owner / group / (key + ".json")))
                check(directory.unwrap(group, key, packet) == prior, "RECEIPT_CHANGED")
                publish(copies, address, packet)
                return group, key, prior
        elif prior is not None:
            return prior
        if kind == "RECEIVE":
            message = directory.feed(dict(head=expected), None)
            body = read(message, message["sha256"])
            check(
                body["parent"] == expected
                and body["study"] == trusted
                and body["producer"] == p["producer"]
                and body["rule"] == p["rule"]
                and state["at_ns"] <= body["known_ns"] <= now,
                "INPUT",
            )
            if task["step"] == "PAPER_EVENT":
                item = review.extend(body["data"], state["context"])
                events = item["tape"]["body"]["events"] if item["kind"] == "END" else item["prefix"]
                review.sources.guard(
                    events,
                    item["archive"],
                    state["context"],
                    limits,
                    directory,
                    now,
                    parent=expected,
                )
            value = dict(
                digest=digest(body), reviewer=p["reviewer"], at_ns=control.registration.time_ns()
            )
        else:
            value = review._evaluate_snapshot(db, p, state, panel, expected, trusted, directory)
        if origin is not None:
            check(value["digest"] == origin["entry"], "INPUT_CHANGED")
            value["origin"] = origin
        packet = directory.wrap(group, key, value, sign_reviewer)
        _delivery_window(p, directory, now, task, group, state)
        if retain:
            publish(copies, address, packet)
            _delivery_window(p, directory, now, task, group, state)
        publish(directory.owner / group, key, packet)
        check(directory.get(group, key) == value, "READBACK")
        return (group, key, value) if retain else value


def _delivery_window(p, directory, now, task, group, state):
    finished = control.registration.time_ns()
    margin = (
        p.get("originals", {}).get("measurement", {}).get("uncertainty_ns", 0)
        if task.get("step") == "SHADOW_OUTCOME"
        else 0
    )
    check(
        now <= finished < task["end_ns"]
        and (group != "witnesses" or finished + margin < state["pending"]),
        "LATE",
    )
    review.rule(p, directory, finished)
    rechecked = control.registration.time_ns()
    check(
        finished <= rechecked < task["end_ns"]
        and (group != "witnesses" or rechecked + margin < state["pending"]),
        "LATE",
    )
