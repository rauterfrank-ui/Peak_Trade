"""Join a bounded offline study only from its verified child. Standalone claims stay exclusive."""

from contextlib import contextmanager
from contextvars import ContextVar
import fcntl
import json
import os

from src.ops import independent_slot_occupancy_v1 as leases

_member = ContextVar("scheduled_learning_member", default=None)


def _group():
    return leases._root() / "s4-measurements.lock"


@contextmanager
def reservation(native, pin):
    # One physical claim. 4 checks the full two-hour horizon and is the only
    # starter which consults occupancy again at entry. Protect the other roles too.
    with leases.occupy(4, native) as fd, leases._file(_group()) as group:
        try:
            fcntl.flock(group, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("STUDY_ROLES_BUSY") from exc
        if set(leases.active_contracts()) & {1, 2, 5}:
            raise ValueError("STUDY_ROLES_BUSY")
        group.truncate(0)
        if group.write(pin.encode()) != 64:
            raise ValueError("STUDY_GROUP")
        yield (fd, group.fileno())


def _held(handles, native, pin):
    fd, group = handles
    for number, path in zip(handles, (leases._root() / "4", _group()), strict=True):
        info = os.fstat(number)
        if not os.path.samestat(info, path.lstat()) or info.st_nlink != 1:
            raise ValueError("STUDY_DESCRIPTOR")
    if leases.active_contracts().get(4) != native.upper() or os.pread(group, 65, 0) != pin.encode():
        raise ValueError("STUDY_RESERVATION")
    for number in handles:
        fcntl.flock(number, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def session_lease(slot, native, session):
    member = _member.get()
    if member is None:
        with leases.occupy(slot, native) as fd:
            if slot in (1, 2, 5) and os.path.lexists(_group()):
                with leases._file(_group()) as group:
                    fcntl.flock(group, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    yield fd
            else:
                yield fd
        return
    number, contract, path, handles, pin, guard = member
    if (number, contract, path) != (slot, native, session) or slot not in (1, 4, 2, 5):
        raise ValueError("STUDY_FOREIGN_SESSION")
    guard()
    _held(handles, native, pin)
    yield handles[0]


def _child(root, slot, handles, expected, operator, approval):
    from importlib import import_module
    from scripts.ops import offline_schedule_execution_v1 as execution

    s, h, host = execution.s, execution.h, execution.host
    read, check = execution._read, execution._check
    case = read(root, "execution.json")
    check(
        s.pin(expected) and s.dg(case) == expected and slot in execution.roles._slots,
        "EXECUTION_CHILD",
    )
    identity = json.loads(case["run"])
    run = s.journal.Run(identity[5], identity[6], identity[7], case["attempt"])
    check(run.identity() == case["run"] and 0 < run.id < s.journal.RESEARCH_BASE, "EXECUTION_RUN")
    base = root.parents[2]
    paths = execution.signals._layout(base.parent.parent)
    check(root == paths[0] / "receiver" / "s4-roles" / str(run.id), "EXECUTION_PATH")
    session = h._safe(base, "receiver/" + run.session(slot))
    note = read(root, f"launched-{slot}.json")
    check(
        note["case"] == expected
        and note["observe"] == case["tasks"][str(slot)]
        and note["observe"] == s.dg(read(root, f"observe-{slot}.json")),
        "EXECUTION_CHILD_REQUEST",
    )
    auth = host.LocalApproval(operator, approval)
    with s.offline_copy(*paths[:2]):

        def veto():
            return (
                any(
                    os.path.lexists(p / "PAUSE")
                    for p in (
                        base.parent.parent,
                        *paths,
                        *(
                            execution.signals.service._SERVICE / n
                            for n in execution.signals.service._STOPS
                        ),
                    )
                )
                or host.kill_switch_should_block_trading() is not False
            )

        def guard():
            s._guard(veto)
            host.preflight()
            host.clean_revision(run.sha)
            check(
                h._now().value / execution.cycle.NS < run.created + s.journal.RECEIVER_MAX_AGE_S
                and os.environ.get("PEAK_TRADE_PAPER_ONLY") != "1",
                "EXECUTION_EXPIRED",
            )

        guard()
        _held(handles, case["native"], expected)
        db = s.journal.Journal(base / "receiver")
        rows, deadline = execution.intake.review._snapshot(db, run, exact_attempt=True)
        check(
            rows[slot]["state"] == "STARTING" and db.plan(run)["state"] == "NOT_REQUESTED",
            "EXECUTION_STATE",
        )
        binding = execution.intake.review._binding(base, run, slot, rows[slot], deadline, auth)
        cfg = binding["config"]
        execution.projection._current(cfg, slot, h._now().value / execution.cycle.NS)
        check(
            read(root, f"observe-{slot}.json")["binding"] == s.dg(binding)
            and read(root, f"profile-result-{slot}.json")["profile"]
            == execution._profile(session, slot, cfg)
            and cfg["native_instrument_id"] == case["native"]
            and cfg["canonical_instrument_id"] == case["instrument"]
            and case["authority"] == "NONE"
            and case["scope"] == host.SCOPE
            and case["seconds"] == s.journal.DURATION,
            "EXECUTION_CHILD_BINDING",
        )
        args = execution._command(session, slot, cfg, auth)
        module = import_module("scripts.ops." + host.MODULES[slot])
        guard()
        # Exclusive mkdir persists even on a lost completion notification.
        h._safe(root, f"entered-{slot}").mkdir(mode=0o700)
        execution.roles._save(root, f"entry-{slot}.json", note, veto)
        token = _member.set((slot, case["native"], session, handles, expected, guard))
        try:
            result = module.main(list(map(str, args)))
        finally:
            _member.reset(token)
            # A normal return or an exception is a wakeup only, never the evidence.
            if not veto():
                execution.roles._save(root, f"exited-{slot}.json", note, veto)
        return result


if __name__ == "__main__":
    from pathlib import Path
    import sys
    from scripts.ops.offline_schedule_case_v1 import _child as execute

    _, folder, number, descriptor, digest, operator, approval = sys.argv
    raise SystemExit(
        execute(
            Path(folder),
            int(number),
            tuple(map(int, descriptor.split(","))),
            digest,
            operator,
            approval,
        )
    )
