"""Private UTC series through verified GitHub delivery. No service or public slot start."""

from collections.abc import Callable
from dataclasses import dataclass
import json
from pathlib import Path

from scripts.ops import offline_schedule_planner_v1 as planning

service, cycle, s, h = planning.service, planning.cycle, planning.s, planning.h
intake = service.intake
_check = s._check


def _unavailable(*args, **kwargs):
    raise ValueError("SIGNAL_ONLY")


def _layout(root):
    _check(root.is_absolute() and root.resolve() == root, "COPY_PATH")
    for reserved in (s.journal.REPO, service._SERVICE, Path.home() / ".local/state/peak_trade"):
        a, b = s._identity(root), s._identity(reserved)
        _check(not a.is_relative_to(b) and not b.is_relative_to(a), "COPY_RESERVED")
    h.require_nonlive_write_paths_v1(root)
    h.reject_reserved_learning_target(root)
    return tuple(
        root / owner / name for owner in ("measurement", "public") for name in service._STOPS
    )


def _hosts(paths, *, create, guard):
    records = []
    for base in paths[::2]:
        guard()
        queue = s.journal.Journal(base / "receiver")
        if create:
            queue.initialize(s.journal.RECEIVER_MAX_AGE_S)
        intake.review._regular(queue.db)
        with queue.transaction() as con:
            row = dict(con.execute("SELECT * FROM host").fetchone())
        _check(
            row["max_age"] == s.journal.RECEIVER_MAX_AGE_S
            and 0 < row["activated"] <= h._now().value / cycle.NS,
            "COPY_HOST",
        )
        st = queue.db.stat()
        records.append(dict(row, device=st.st_dev, inode=st.st_ino))
    return records


def _claim(queue, pins):
    key = s.dg([pins["calendar_pin"], pins["term"]])
    return h._safe(queue.root, f"s4-terms/{key}.json")


def _delivery(worker, booking, request, claim):
    """Reconstruct evidence from the original journal, not a notification or current status."""
    pins = booking["pins"]
    db = s.journal.Journal(worker.receiver / "receiver")
    record = s.read_v1(claim)
    identity = json.loads(record["run"])
    _check(isinstance(identity, list) and len(identity) == 8, "RUN_IDENTITY")
    run = s.journal.Run(identity[5], identity[6], identity[7], record["attempt"])
    _check(
        s.stamp(run.id)
        and run.id < s.journal.RESEARCH_BASE
        and s.stamp(run.attempt)
        and s.stamp(run.created)
        and run.identity() == record["run"],
        "RUN_IDENTITY",
    )
    receipt = h._safe(db.root, f"s4-receipts/{run.id}.json")
    appointment = s.read_v1(h._safe(worker.receiver, f"s4-calendar/{pins['term']}.json"))
    d = s._read(appointment["design"], pins["design_pin"])
    cal = s.read(appointment["calendar"], pins["calendar_pin"])
    received = record["received_ns"]
    expected = s._signal_receipt(run, pins, pins["design_pin"], pins["calendar_pin"])
    _check(
        all(appointment[k] == v for k, v in pins.items())
        and appointment["public_booked_ns"] == booking["booked_ns"]
        and record == dict(expected, received_ns=received)
        and s.read_v1(receipt) == record
        and run.sha == d["revision"]
        and d["due"] <= run.created < d["due"] + s.master.DAY - s.master.CRON
        and run.created * cycle.NS <= received,
        "DELIVERY_CHANGED",
    )
    limit = cycle._first_events(intake.review, db, run, received, cal["until"])
    rows, _ = intake.review._snapshot(db, run, exact_attempt=True)
    _check(rows[3]["state"] == "NOT_REQUESTED", "THIRD_ROLE")
    first = {}
    for slot in service.roles._slots:
        events = rows[slot]["events"]
        _check(events and events[0]["state"] == "PREPARING", "FIRST_EVENT")
        first[str(slot)] = round(events[0]["at"] * cycle.NS)
    packet = s.read_v1(request)
    _check(
        packet["schema"] == "schedule_public_request.v1"
        and packet["appointment"] == s.dg(appointment)
        and packet["signal"] == s.dg(record)
        and packet["first_before_ns"] == limit
        and packet["comparison"] == d["criteria"]["comparison"]
        and packet["baseline"] == pins["baseline"]
        and all(
            packet[k] == record[k]
            for k in ("run", "attempt", "term", "design", "calendar", "received_ns", "authority")
        )
        and all(packet[k] == d[k] for k in ("slot", "instrument", "native")),
        "REQUEST_CHANGED",
    )
    return cycle._result(
        "WAIT_PUBLIC",
        term=pins["term"],
        run=run.id,
        attempt=run.attempt,
        signal=s.dg(record),
        request=s.dg(packet),
        first_ns=first,
    )


@dataclass(frozen=True)
class SignalIntake:
    """One explicitly provisioned, externally pinned copy. All notifications are hints."""

    root: Path
    attest: Callable
    lookup: Callable
    veto: Callable
    get: Callable | None = None
    opening: int | None = None
    # Optional additional gate across independently commissioned day copies.
    occupied_elsewhere: Callable | None = None

    def _worker(self, paths):
        def stop():
            return self.veto() is not False or any(
                (base / "PAUSE").exists() or (base / "PAUSE").is_symlink()
                for base in (self.root, *paths[2:])
            )

        def read(path):
            s._guard(worker._veto)
            answer = (intake.github if self.get is None else self.get)(path)
            s._guard(worker._veto)
            if path.startswith("actions/workflows/"):
                _check(
                    type(answer.get("total_count")) is int
                    and isinstance(answer.get("workflow_runs"), list),
                    "INCOMPLETE_LIST",
                )
            return answer

        readers = cycle.Readers(
            read, cycle.ScheduledPublic(lambda *_: None), _unavailable, _unavailable, stop
        )
        worker = service.CopyReceiver(*paths[:2], readers, _unavailable)
        return worker

    def _binding(self, worker, paths, plan, trusted, *, create):
        with s.offline_copy(worker.receiver, worker.learning):

            def guard():
                worker._guard(plan["revision"])

            guard()
            hosts = _hosts(paths, create=create, guard=guard)
            guard()
            folders = []
            for p in paths:
                _check(p.is_dir() and p.resolve() == p, "COPY_FOLDER")
                st = p.stat()
                folders.append([str(p), st.st_dev, st.st_ino])
            return dict(
                schema="s4_signal_copy.v1",
                series=trusted,
                revision=plan["revision"],
                folders=folders,
                hosts=hosts,
                authority="NONE",
            )

    def initialize(self, series, *, trusted):
        """One-time creation only. Retain the returned pin outside these four new roots."""
        h.attribution._offline()
        plan = s.read(series, trusted)
        windows = list(planning._windows(plan))
        deadline = windows[0][1]["development_ns"]
        paths = _layout(self.root)
        worker = self._worker(paths)
        _check(not self.root.exists() and self.root.parent.is_dir(), "FRESH_COPY")
        _check(worker._veto() is False and h._now().value < deadline, "COPY_START")
        intake.host.clean_revision(plan["revision"])
        intake.host.preflight()
        _check(worker._veto() is False, "VETO")
        self.root.mkdir(mode=0o700)
        for p in paths:
            p.mkdir(mode=0o700, parents=True)
        binding = self._binding(worker, paths, plan, trusted, create=True)
        _check(worker._veto() is False and h._now().value < deadline, "COPY_START")
        path = h._safe(self.root, "copy.json")
        s.publish_v1(path, binding)
        _check(s.read_v1(path) == binding, "COPY_READBACK")
        return s.dg(binding)

    def _day(self, worker, booking, calendar, revision):
        pins = booking["pins"]
        folder = h._safe(worker.receiver, f"s4-calendar/{pins['term']}")
        request = h._safe(folder, "request.json")
        delivery = h._safe(folder, "delivery.json")
        db = s.journal.Journal(worker.receiver / "receiver")
        claim = _claim(db, pins)
        due = booking["due"]
        # A run created just before UTC midnight may still be delivered after midnight.
        end = (
            min(
                calendar["until"], due + s.master.DAY - s.master.CRON + s.journal.RECEIVER_MAX_AGE_S
            )
            * cycle.NS
        )
        now = h._now().value
        details = dict(term=pins["term"], due=due)
        missed = h._safe(folder, "missed.json")
        if missed.exists() or (now >= end and not request.exists()):
            _check(
                now >= end
                and not claim.exists()
                and not request.exists()
                and not delivery.exists(),
                "PARTIAL_DELIVERY",
            )
            outcome = cycle._result("MISSED_SIGNAL", until_ns=end, **details)
            _check(worker._veto() is False, "VETO")
            s.publish_v1(missed, outcome)
            _check(s.read_v1(missed) == outcome, "MISSED_CHANGED")
            return outcome
        if not delivery.exists():
            if now < due * cycle.NS:
                return cycle._result("WAIT_SIGNAL", wake_ns=due * cycle.NS, **details)
            with db.transaction() as con:
                occupied = {
                    r[0]
                    for r in con.execute(
                        "SELECT DISTINCT source FROM runs JOIN jobs ON runs.id=jobs.run "
                        "WHERE jobs.state IN ('PREPARING','STARTING','UNCERTAIN')"
                    )
                }
            if claim.exists():
                occupied.discard(s.read_v1(claim)["run"])
            if occupied or (
                self.occupied_elsewhere is not None and self.occupied_elsewhere() is not False
            ):
                return cycle._result("WAIT_CAPACITY", wake_ns=end, **details)
            state = worker.resume(**pins)
            if state["status"] == "WAIT_SIGNAL":
                _check(not claim.exists(), "SIGNAL_LOST")
                return cycle._result("WAIT_SIGNAL", wake_ns=end, **details)
            _check(state["status"] == "WAIT_PUBLIC", "SIGNAL_ONLY")
        _check(request.exists(), "REQUEST_LOST")
        with s.offline_copy(worker.receiver, worker.learning):
            worker._guard(revision)
            result = _delivery(worker, booking, request, claim)
            s._guard(worker._veto)
            s.publish_v1(delivery, result)
            _check(s.read_v1(delivery) == result, "DELIVERY_CHANGED")
            return result

    def poll(self, series, *, trusted, copy_pin):
        """Advance planning and all due deliveries. No implicit initialization or launch."""
        paths = _layout(self.root)
        worker = self._worker(paths)
        plan = s.read(series, trusted)
        binding = s.read_v1(h._safe(self.root, "copy.json"))
        _check(s.dg(binding) == copy_pin and binding["series"] == trusted, "COPY_PIN")
        _check(binding == self._binding(worker, paths, plan, trusted, create=False), "COPY_CHANGED")
        with intake.exclusive_v1(h._safe(self.root, "signal.lock")):
            planner = planning.DailyPlanner(worker, self.attest, self.lookup)
            planned = planner.plan(series, trusted=trusted, opening=self.opening)
            signals = []
            wakes = [planned["wake_ns"]] if planned["wake_ns"] else []
            for row in planned["days"]:
                if row["status"] != "BOOKED":
                    continue
                _check(worker._veto() is False, "VETO")
                appointment = s.read_v1(
                    h._safe(worker.receiver, f"s4-calendar/{row['pins']['term']}.json")
                )
                cal = s.read(appointment["calendar"], row["pins"]["calendar_pin"])
                history = s.evaluation.core._day_history.get()
                if history is not None:
                    history.reserve(worker.receiver, row)
                result = self._day(worker, row, cal, plan["revision"])
                signals.append(result)
                if "wake_ns" in result:
                    wakes.append(result["wake_ns"])
            _check(worker._veto() is False, "VETO")
            return cycle._result(
                "SIGNAL_PENDING" if wakes else "INTAKE_ENDED",
                planning=planned,
                signals=signals,
                wake_ns=min(wakes, default=None),
            )

    def drive(self, series, *, trusted, copy_pin, event):
        """Re-read proof after each notification or UTC deadline, outside the writer lease."""
        paths = _layout(self.root)
        worker = self._worker(paths)
        while True:
            event.clear()
            state = self.poll(series, trusted=trusted, copy_pin=copy_pin)
            if state["wake_ns"] is None:
                return state
            before = h._now().value
            wake = min(state["wake_ns"], before + s.MIN)
            if wake <= before:
                continue
            _check(worker._veto() is False, "VETO")
            notified = event.wait((wake - before) / cycle.NS)
            _check(worker._veto() is False, "VETO")
            after = h._now().value
            _check(
                after > before and (notified is True or (notified is False and after >= wake)),
                "SIGNAL_WAKE",
            )
