"""One-shot Paper research mailbox. Review signing belongs to the separate worker."""

import os
from contextlib import contextmanager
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


def publish(folder, key, packet):
    """Atomic no-replace delivery. Retry only with identical contents."""
    check(pin(key), "ADDRESS")
    folder = Path(folder)
    path = folder / (key + ".json")
    require_nonlive_write_paths_v1(path)
    check(folder.is_dir() and folder.resolve() == folder, "PATH")
    data = encode(packet)
    store.require_capacity(folder, planned=len(data))
    check_time()
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as file:
        tmp = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            try:
                check_time()
                os.link(tmp, path)
            except FileExistsError:
                pass
        finally:
            tmp.unlink(missing_ok=True)
    fd = os.open(folder, os.O_RDONLY)
    try:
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
                        while True:
                            check_time()
                            if self.directory.get(group, key, optional=True) is not None:
                                break
                            sleep(min(0.01, max(0, stop - monotonic())))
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


def process(root, *, directory, trusted, expected, kind, sign_reviewer):
    """Invoke in the reviewer environment. Never accepts evidence from the notification."""
    from src.experiments.double_play_study_trust_v1 import VerifiedDirectory

    check(isinstance(directory, VerifiedDirectory) and kind in ("RECEIVE", "VERIFY"), "ROLE")
    p = read(directory.get("programs", trusted), trusted)
    with store.reader(root) as db:
        state, panel = control._resume(db, trusted, loop)
        check(state and expected == state["head"] and state["trust"] == directory.identity, "HEAD")
        now = control.registration.time_ns()
        task = control._next(p, panel["body"]["plan"], state, now)
        check(task and task["due"] and state["at_ns"] <= now, "TIME")
        review.rule(p, directory, now)
        if kind == "RECEIVE":
            group, key = "events", expected
            check(task["step"] not in ("REVIEW", "REGISTER"), "STEP")
        elif task["step"] == "REVIEW":
            group, key = "reviews", state["context"]["report"]["sha256"]
        else:
            check("pending" in state, "PENDING")
            group, key = "witnesses", expected
        prior = directory.get(group, key, optional=True)
        if prior is not None:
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
                    review.rule(p, directory, now),
                    directory,
                    now,
                    parent=expected,
                )
            value = dict(
                digest=digest(body), reviewer=p["reviewer"], at_ns=control.registration.time_ns()
            )
        else:
            value = review.evaluate(
                root, expected=expected, trusted_program=trusted, directory=directory
            )
        packet = directory.wrap(group, key, value, sign_reviewer)
        finished = control.registration.time_ns()
        check(
            now <= finished < task["end_ns"]
            and (group != "witnesses" or finished < state["pending"]),
            "LATE",
        )
        review.rule(p, directory, finished)
        publish(directory.owner / group, key, packet)
        check(directory.get(group, key) == value, "READBACK")
        return value
