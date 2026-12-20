"""One passive, pre-sizing Paper 5 research read. No output to the position owner."""

from contextlib import ExitStack, closing, contextmanager
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from threading import RLock

from scripts.ops.scheduled_test_slots_v1.journal import Journal, Run, plan_for, require
from src.ops.exit_policy_producer_binding_v1.models_v1 import canonical_digest_v1 as digest
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

STATE = Path.home() / ".local/state/peak_trade"
MODEL = "turn-net-60-v1.json"
READ = "turn-read-60-v1.json"
WITNESS = "turn-read-60-v1.sha256"


def witness_target(directory):
    """Check the non-live reservation before starting the Paper writer."""
    path = directory / WITNESS
    require_nonlive_write_paths_v1(path)
    require(path.resolve() == path and not path.exists(), "TURN_WITNESS_PATH")
    directory.mkdir(parents=True, exist_ok=True)
    require(directory.resolve() == directory, "TURN_WITNESS_PATH")
    return directory.stat()


def witness(directory, commitment):
    """DDO consumer only. Bind the exclusive write to the prechecked directory."""
    if len(commitment) == 3:
        target, checksum, observer = commitment
        observer._confirm_model()
    else:
        target, checksum = commitment
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        require(os.path.samestat(target, os.fstat(fd)), "TURN_WITNESS_PATH")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        with os.fdopen(os.open(WITNESS, flags, 0o600, dir_fd=fd), "wb") as stream:
            stream.write(checksum.encode("ascii"))
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        os.close(fd)


def witness_times(path, commitment):
    """Bind the exact bytes to filesystem clocks independent of the receipt."""
    require(path.resolve() == path, "TURN_WITNESS_PATH")
    if not path.exists():
        return None
    require(path.is_file(), "TURN_WITNESS_PATH")
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        require(stream.read(65) == commitment.encode("ascii"), "TURN_WITNESS_CHANGED")
        after = os.fstat(stream.fileno())
        current = path.lstat()
    for entry in (before, current):
        require(
            os.path.samestat(entry, after)
            and entry.st_nlink == after.st_nlink == 1
            and entry.st_size == after.st_size == 64
            and entry.st_ctime_ns == after.st_ctime_ns
            and entry.st_mtime_ns == after.st_mtime_ns,
            "TURN_WITNESS_PATH",
        )
    return after.st_mtime_ns, after.st_ctime_ns


def contract(profile):
    binding = profile["binding"]
    return dict(
        revision=profile["repository_sha"],
        binding={k: v for k, v in binding.items() if k not in ("lane_id", "session_id")},
        contract=profile["contract"],
    )


@contextmanager
def _publication_session(path, cutoff_ns, reason):
    """Pin the store below its trusted parent and open the session relative to it."""
    store = path.parent.parent
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = store.parent.lstat()
    root = os.open(store, flags)
    try:
        initial = os.fstat(root)
        directory = os.open(path.parent.name, flags, dir_fd=root)
        try:
            yield directory
        finally:
            os.close(directory)
        current = store.lstat()
        anchor = store.parent.lstat()
        # Moving the root changes both its ctime and the parent's directory
        # entries. Creating another session changes only the former.
        require(
            os.path.samestat(parent, anchor)
            and os.path.samestat(initial, current)
            and 0 < initial.st_ctime_ns == current.st_ctime_ns
            and (
                current.st_ctime_ns < cutoff_ns
                or 0 < parent.st_ctime_ns == anchor.st_ctime_ns < cutoff_ns
            ),
            reason,
        )
    finally:
        os.close(root)


def require_publication(path, body, cutoff_ns, reason):
    """Bind a study payload to its final session directory and file before cutoff."""
    # The writer fsyncs a temporary file before linking it into the store.
    # mtime alone can predate publication, including after a metadata-preserving copy.
    require(path.resolve() == path, reason)
    with _publication_session(path, cutoff_ns, reason) as directory:
        session = os.fstat(directory)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path.name, flags, dir_fd=directory), "rb") as stream:
            before = os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, reason)
            envelope = json.load(stream)
            after = os.fstat(stream.fileno())
            current = path.lstat()
        final = path.parent.lstat()
        require(
            path.resolve() == path
            and os.path.samestat(session, final)
            and 0 < session.st_ctime_ns == final.st_ctime_ns < cutoff_ns,
            reason,
        )
    for entry in (before, current):
        require(
            os.path.samestat(entry, after)
            and entry.st_nlink == after.st_nlink == 1
            and entry.st_size == after.st_size
            and entry.st_mtime_ns == after.st_mtime_ns
            and entry.st_ctime_ns == after.st_ctime_ns,
            reason,
        )
    require(
        0 < after.st_mtime_ns <= after.st_ctime_ns < cutoff_ns
        and envelope["sha256"] == digest(envelope["body"]) == digest(body),
        reason,
    )


def latest(store, scope, created):
    """Same instrument and costs. No outcome, side or forecast in the selection rule."""
    require(
        store.resolve() == store
        and not (store / "PAUSE").exists()
        and not (store / "PAUSE").is_symlink(),
        "TURN_STORE",
    )
    eligible = {}
    contract_digest = digest(scope)
    for path in store.glob("scheduled-*-s2/" + MODEL):
        require(
            path.resolve() == path and path.is_file() and path.stat().st_nlink == 1,
            "TURN_MODEL_PATH",
        )
        envelope = json.loads(path.read_bytes())
        m = envelope["body"]
        require(
            envelope["sha256"] == digest(m)
            and m["schema"] == "scheduled_turn_net.v1"
            and m["authority"] == "NONE"
            and m["productive_apply_authorized"] is False
            and re.fullmatch("scheduled-[1-9][0-9]*-s2", path.parent.name)
            and m["session"] == path.parent.name,
            "TURN_MODEL",
        )
        frozen = m["frozen_at"]
        if digest(m["contract"]) != contract_digest or frozen >= created:
            continue
        require(
            0 < m["created"] < frozen and frozen not in eligible,
            "TURN_MODEL_CLOCK",
        )
        require_publication(path, m, created * 10**9, "TURN_MODEL_CLOCK")
        eligible[frozen] = m
    return eligible[max(eligible)] if eligible else None


def unix_ns(seconds):
    """Scale recorded decimal seconds without float or Decimal context rounding."""
    require(type(seconds) in (int, float), "TURN_READ_CLOCK")
    value = Decimal(str(seconds))
    require(value.is_finite() and value > 0, "TURN_READ_CLOCK")
    numerator, denominator = value.as_integer_ratio()
    ns, remainder = divmod(numerator * 10**9, denominator)
    require(remainder == 0, "TURN_READ_CLOCK")
    return ns


def packet(ddo, market):
    b = ddo["batch"]
    require(b["regime"] in ("bull", "bear") and b["switched"] is True, "TURN_TRIGGER")
    return dict(
        ddo=ddo["digest"],
        decision=b["decision"],
        session=b["context"]["session"],
        instrument=b["context"]["instrument"],
        side="LONG" if b["regime"] == "bull" else "SHORT",
        observed=market.observed_unix,
        funding_deadline=market.trade_deadline,
        book=market.source_hashes["book"],
    )


def choice(model, trigger, *, version):
    # The target quantity is not known here. Positive nominal scaling preserves sign.
    arm = model["arms"][trigger["side"]]
    result = {}
    for name in ("full", "without_latest"):
        estimate = arm[name]
        if estimate["status"] == "NO_HISTORY":
            result[name] = None
            continue
        value = Decimal(estimate["expected_quote"])
        require(estimate["status"] == "ESTIMATE" and value.is_finite(), "TURN_ESTIMATE")
        result[name] = dict(fraction=str(value).upper(), candidate="TURN" if value > 0 else "CLOSE")
    return dict(
        schema="scheduled_turn_read.v1",
        authority="NONE",
        productive_apply_authorized=False,
        model=version,
        source=model["session"],
        packet=trigger,
        choices=result,
    )


def file_identity(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "TURN_RECEIPT_CHANGED")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def source_directories(files, store):
    return {
        d
        for p, identity in files.items()
        if identity is not None
        for d in p.parents
        if store.parent in d.parents and d != store
    }


def _markets(files):
    groups = {}
    for path in files:
        if path.name == "result.json" and path.parent.parent.name == "public":
            groups.setdefault(path.parent.parent, set()).add(path.parent)
    return groups


def _children(public):
    # glob can silently skip unreadable directories. A redirect is never
    # a valid source, even if it points back into this same collection.
    with os.scandir(public) as entries:
        children = set()
        for entry in entries:
            require(not entry.is_symlink(), "TURN_RECEIPT_CHANGED")
            if entry.is_dir(follow_symlinks=False):
                children.add(Path(entry.path))
        return children


def check_market_results(files, reason):
    # The regular-file checks cover each selected result. Also prove that
    # no other child acquired one, including previously empty children.
    for public, expected in _markets(files).items():
        children = _children(public)
        require(expected <= children, reason)
        for directory in children - expected:
            try:
                (directory / "result.json").lstat()
            except FileNotFoundError:
                continue
            raise ValueError(reason)


def _ddo_groups(files):
    # Both owner selections are non-empty for admitted closed Paper episodes.
    # The economics reader alone uses sealed manifest entries, without
    # enumerating reversals. Only the DDO consumer selects all bookings.
    sessions = {
        p.parent.parent
        for p in files
        if p.name == "status.json" and p.parent.name in ("slot2-ddo", "slot5-ddo")
    }
    groups = {}
    for path in files:
        directory = path.parent
        if path.name.endswith(".json") and (
            (directory.name == "reversals" and directory.parent in sessions)
            or (directory.name == "cycles" and directory.parent.name in ("slot2-ddo", "slot5-ddo"))
        ):
            groups.setdefault(directory, set()).add(path.name)
    return groups


def check_ddo_results(groups, reason):
    # Match the owners' *.json selection exactly, including unexpected aliases
    # and directories. Never let a failed enumeration look like an empty set.
    for directory, expected in groups.items():
        require(directory.resolve() == directory, reason)
        with os.scandir(directory) as entries:
            actual = {entry.name for entry in entries if entry.name.endswith(".json")}
        require(actual == expected, reason)


_descriptor_lock = RLock()


@contextmanager
def _vnode_descriptors(count):
    # kqueue needs live FDs until the last event read. On macOS a launchd
    # child can start with only 256 slots. Reserve high numbers for a large
    # watch so the original low slots remain available to ordinary I/O.
    import fcntl
    import resource

    with _descriptor_lock:
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft == resource.RLIM_INFINITY or soft == hard:
            yield None
            return
        # The final membership scan runs inside the original file guard.
        # Its high slots are still occupied even after restoring the limit.
        opened = [int(name) for name in os.listdir("/dev/fd") if name.isdecimal()]
        if count + sum(fd < soft for fd in opened) + 8 <= soft:
            yield None
            return
        floor = soft
        needed = soft + count + sum(fd >= soft for fd in opened)
        if hard != resource.RLIM_INFINITY and needed > hard:
            # Use some of the original range when the hard limit cannot
            # accommodate a second, entirely disjoint range.
            needed = hard
            floor = hard - count - len(opened)
            require(floor > 0, "RUN_WATCH_UNAVAILABLE")
        resource.setrlimit(resource.RLIMIT_NOFILE, (needed, hard))
        try:
            yield lambda fd: fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, floor)
        finally:
            resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


def watch_files(files, stack, directories):
    """Queue writes even to an inode already visited by the final scan."""
    paths = {path for path, identity in files.items() if identity is not None}
    # A missing optional input is also evidence. Watch its closest existing
    # directory so a late creation cannot slip past the absence check.
    for path in files.keys() - paths:
        parent = path.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        paths.add(parent)

    # Moving an ancestor need not generate any event on the file itself.
    # Watch the directory's own lifetime, not unrelated sibling writes.
    parents = directories - paths
    register, changed = _watch_queue(stack)
    register(paths | parents, parents)
    markets = _markets(files)
    ddo = _ddo_groups(files)

    def check(*, final=True):
        if markets:
            # Only the committing scan needs directory write events. A new
            # child with no result between scans must not invalidate a run.
            # Arm the parent first, then all unselected children, then scan
            # again. One event read covers both membership and file writes.
            if final:
                register(set(markets))
                empty = set()
                for public, expected in markets.items():
                    empty.update(_children(public) - expected)
                if empty:
                    register(empty)
            check_market_results(files, "TURN_RECEIPT_CHANGED")
        if ddo:
            # Arm before the last enumeration, including additions behind
            # the scan. Earlier unrelated directory writes are immaterial.
            if final:
                register(set(ddo))
            check_ddo_results(ddo, "TURN_RECEIPT_CHANGED")
        return changed()

    return check


def _watch_queue(stack):
    import select
    import sys

    if hasattr(select, "kqueue"):
        queue = select.kqueue()
        stack.callback(queue.close)
        flags = (
            select.KQ_NOTE_WRITE
            | select.KQ_NOTE_ATTRIB
            | select.KQ_NOTE_DELETE
            | select.KQ_NOTE_RENAME
            | select.KQ_NOTE_REVOKE
        )
        moves = select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME | select.KQ_NOTE_REVOKE

        def register(watched, parents=()):
            with _vnode_descriptors(len(watched)) as reserve:
                for path in watched:
                    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
                    if reserve:
                        original = fd
                        try:
                            fd = reserve(fd)
                        finally:
                            os.close(original)
                    stack.callback(os.close, fd)
                    event = select.kevent(
                        fd,
                        filter=select.KQ_FILTER_VNODE,
                        flags=select.KQ_EV_ADD,
                        fflags=moves if path in parents else flags,
                    )
                    queue.control([event], 0, 0)

        return register, lambda: bool(queue.control(None, 1, 0))

    # Linux CI and offline replay. Any event, including overflow or removal
    # of a watch, invalidates the entire scan. Never fall back to polling.
    require(sys.platform == "linux", "RUN_WATCH_UNAVAILABLE")
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
    require(fd >= 0, "RUN_WATCH_UNAVAILABLE")
    stack.callback(os.close, fd)
    # MODIFY, ATTRIB, MOVED_TO, CREATE, DELETE_SELF, MOVE_SELF, DONT_FOLLOW
    mask = 0x02 | 0x04 | 0x80 | 0x100 | 0x400 | 0x800 | 0x02000000

    def register(watched, parents=()):
        for path in watched:
            events = (0x400 | 0x800 | 0x02000000) if path in parents else mask
            require(
                libc.inotify_add_watch(fd, os.fsencode(path), events) >= 0, "RUN_WATCH_UNAVAILABLE"
            )

    poller = select.poll()
    poller.register(fd, select.POLLIN)
    return register, lambda: bool(poller.poll(0))


class Observer:
    def __init__(self, model, directory, files, store, cutoff):
        self.store = store
        self.cutoff = cutoff
        self.root = store.lstat()
        self.anchor = store.parent.lstat()
        self.sessions = {p.parent for p in files if p.parent.parent == store}
        self.directories = source_directories(files, store)
        self.files = files
        self.target = witness_target(directory)
        self.model = model
        self.version = digest(model)
        self.loaded_ns = time.time_ns()
        self.receipt = None

    @classmethod
    def open(cls, handoff, profile):
        root = handoff.root
        match = re.fullmatch("scheduled-([1-9][0-9]*)-s5", root.name)
        if (
            handoff.lane != "LANE_5"
            or not match
            or root.parent != STATE / "scheduled-test-slots-v1/receiver"
            or (handoff.directory / READ).exists()
            or (handoff.directory / WITNESS).exists()
        ):
            return None
        queue = Journal(root.parent)
        require(
            queue.db.resolve(strict=True) == queue.db and queue.db.stat().st_nlink == 1,
            "TURN_JOURNAL",
        )
        with closing(sqlite3.connect(queue.db.as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            rid = int(match[1])
            row = db.execute("SELECT source,first_attempt FROM runs WHERE id=?", (rid,)).fetchone()
            run = Run(
                rid, profile["repository_sha"], json.loads(row["source"])[-1], row["first_attempt"]
            )
            queue._verify(db, run)
            plan = plan_for(db, run)
            require(plan is None or 5 in plan["requested"], "TURN_SLOT_NOT_REQUESTED")
        store = STATE / "scheduled-learning-v1"
        model = latest(store, contract(profile), run.created)
        if model is None:
            return None
        # The study writer imports this module. Load its read-only verifier
        # only for a selected model, outside the decision buffer.
        from scripts.ops.scheduled_double_play_study_v1 import model_snapshot

        return cls(
            model,
            handoff.directory,
            model_snapshot(root.parent.parent, store, model, run.created),
            store,
            run.created * 10**9,
        )

    def _check_model(self):
        # No packet reads or writer locks on the trigger path.
        require(digest(self.model) == self.version, "TURN_NET_CHANGED")
        root = self.store.lstat()
        anchor = self.store.parent.lstat()
        pause = self.store / "PAUSE"
        require(
            os.path.samestat(root, self.root)
            and os.path.samestat(anchor, self.anchor)
            and (root.st_ctime_ns < self.cutoff or anchor.st_ctime_ns < self.cutoff)
            and not pause.exists()
            and not pause.is_symlink(),
            "TURN_STORE",
        )
        for directory in self.sessions:
            info = directory.lstat()
            require(
                stat.S_ISDIR(info.st_mode) and 0 < info.st_ctime_ns < self.cutoff,
                "TURN_MODEL_CLOCK",
            )
        for directory in self.directories - self.sessions:
            require(stat.S_ISDIR(directory.lstat().st_mode), "TURN_RECEIPT_CHANGED")
        for path, expected in self.files.items():
            if expected is None:
                require(path.resolve() == path, "TURN_RECEIPT_CHANGED")
                try:
                    path.lstat()
                except FileNotFoundError:
                    continue
                raise ValueError("TURN_RECEIPT_CHANGED")
            require(file_identity(path) == expected, "TURN_RECEIPT_CHANGED")
        check_market_results(self.files, "TURN_RECEIPT_CHANGED")
        check_ddo_results(_ddo_groups(self.files), "TURN_RECEIPT_CHANGED")

    def observe(self, raw, market):
        if self.receipt is None:
            ddo = json.loads(raw)
            if ddo["batch"]["switched"]:
                trigger = packet(ddo, market)
                with ExitStack() as stack:
                    changed = watch_files(self.files, stack, self.directories)
                    self._check_model()
                    # The fill is known only on replay. Bound the choice now by
                    # the observed market and the strict deadline for that fill.
                    observed = unix_ns(trigger["observed"])
                    deadline = unix_ns(trigger["funding_deadline"])
                    before = time.time_ns()
                    require(
                        type(self.loaded_ns) is int
                        and type(before) is int
                        and self.cutoff <= self.loaded_ns <= observed <= before < deadline,
                        "TURN_READ_CLOCK",
                    )
                    result = choice(self.model, trigger, version=self.version)
                    self._check_model()
                    read = time.time_ns()
                    require(type(read) is int and before <= read < deadline, "TURN_READ_CLOCK")
                    require(not changed(), "TURN_RECEIPT_CHANGED")
                    self.receipt = dict(**result, loaded_ns=self.loaded_ns, read_ns=read)
                    return self.target, digest(self.receipt), self
        return None

    def _confirm_model(self):
        with ExitStack() as stack:
            changed = watch_files(self.files, stack, self.directories)
            self._check_model()
            require(not changed(), "TURN_RECEIPT_CHANGED")

    def save(self, directory):
        if self.receipt is not None:
            path = directory / READ
            require_nonlive_write_paths_v1(path)
            require(path.resolve() == path and not path.exists(), "TURN_READ_PATH")
            self._confirm_model()
            immutable_json_v1(path, dict(body=self.receipt, sha256=digest(self.receipt)))
