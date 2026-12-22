"""One-shot Paper research mailbox. Review signing belongs to the separate worker."""

import os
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


def publish(folder, key, packet):
    """Atomic no-replace delivery. Retry only with identical contents."""
    check(pin(key), "ADDRESS")
    folder = Path(folder)
    path = folder / (key + ".json")
    require_nonlive_write_paths_v1(path)
    check(folder.is_dir() and folder.resolve() == folder, "PATH")
    data = encode(packet)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as file:
        tmp = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
            try:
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
        check(0 < timeout < float("inf"), "TIMEOUT")
        self.timeout = timeout

    def _request(self, kind, head, group, key):
        stop = monotonic() + self.timeout
        self.notify(kind, head)
        while monotonic() < stop:
            if self.directory.get(group, key, optional=True) is not None:
                return
            sleep(min(0.01, max(0, stop - monotonic())))
        raise ValueError("PEER_TIMEOUT")

    def submit(self, message):
        head = message["body"]["parent"]
        packet = self.directory.wrap("inbox", head, message, self.sign)
        publish(self.directory.inbox, head, packet)
        self._request("RECEIVE", head, "events", head)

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
                item = body["data"]
                events = item["tape"]["body"]["events"] if item["kind"] == "END" else item["prefix"]
                review.sources.guard(
                    events,
                    item["archive"],
                    state["context"],
                    review.rule(p, directory, now),
                    directory,
                    now,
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
