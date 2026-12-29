"""One isolated receiver. Explicit calls only, no service installation or slot launcher."""

from copy import deepcopy
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from collections.abc import Callable

import pandas as pd

from scripts.ops import admit_scheduled_learning_v1 as intake
from scripts.ops import offline_schedule_cycle_v1 as flow
from src.learning.stunde_null_schedule_receiver_v1 import Receiver

cycle = flow.cycle
s = cycle.schedule
h = cycle.h
roles = cycle.roles
_check = s._check
_SERVICE = Path.home() / ".local/state/peak_trade"
_STOPS = ("scheduled-test-slots-v1", "scheduled-learning-v1")


def _utc(ns):
    return h._z(pd.Timestamp(ns, tz="UTC"))


def _write_status(base, record):
    path = h._safe(base, "status.json")
    if path.exists():
        intake.review._regular(path)
    with NamedTemporaryFile(dir=base, mode="w", delete=False) as out:
        json.dump(record, out, sort_keys=True, allow_nan=False)
        out.flush()
        os.fsync(out.fileno())
    try:
        os.replace(out.name, path)
    finally:
        Path(out.name).unlink(missing_ok=True)
    _check(intake.review._read(path) == record, "COPY_STATUS")


def _due(worker, slot, packet, veto):
    """Retain a due O4 archive even when its independent response pin is still missing."""
    row = packet["body"]["row"]
    end = h._utc(row["measurement_end"])
    if row["status"] == "O4_PENDING":
        _check(h._now() < end, "O4_CLOCK")
        return end
    s._guard(veto)
    (capture,) = intake._slot(worker.run, slot, row, capture_only=True)
    s._guard(veto)
    _check(capture["status"] == "O4_ARCHIVED", capture.get("reason", "O4_CAPTURE"))
    return None


@dataclass(frozen=True)
class CopyReceiver:
    """A fresh poll and one idempotent journal pass per external event.

    read_ack(request_digest) reads the independently returned digest or None.
    Published requests are immutable. They grant no operational authority.
    """

    receiver: Path
    learning: Path
    readers: cycle.Readers
    read_ack: Callable

    def _veto(self):
        if self.readers.veto() is not False:
            return True
        for base in (self.receiver, self.learning, *(_SERVICE / name for name in _STOPS)):
            pause = base / "PAUSE"
            if pause.exists() or pause.is_symlink():
                return True
        return intake.host.kill_switch_should_block_trading() is not False

    def _guard(self, revision):
        s._guard(self._veto)
        _check(intake._research_copy.get() == (self.receiver, self.learning), "RECEIVER_COPY")
        try:
            intake.host.preflight()
        except SystemExit as exc:
            raise ValueError("COPY_PREFLIGHT") from exc
        intake.host.clean_revision(revision)
        s._guard(self._veto)

    def book(self, *, terms, attest):
        """Book before development. No signal lookup and no status copied from a service."""
        _check(type(self.readers.episode) is cycle.ScheduledPublic, "PUBLIC_READER")
        with s.offline_copy(self.receiver, self.learning):
            self._guard(terms["revision"])
        return cycle.run_day(
            self.receiver,
            self.learning,
            terms=terms,
            attest=attest,
            await_signal=lambda *_: False,
            readers=replace(self.readers, veto=self._veto),
        )

    def _poll(self, appointment, *, expected=None):
        d = appointment["design"]["body"]
        revision = d["revision"]
        self._guard(revision)
        db = s._receiver(intake)
        term = appointment["term"]
        now = h._now().value
        if now < d["due"] * cycle.NS:
            _check(expected is None, "RECEIVER_CLOCK")
            return None
        if now >= appointment["calendar"]["body"]["until"] * cycle.NS:
            _check(
                h._safe(self.receiver, f"s4-calendar/{term}/request.json").exists(),
                "PUBLIC_EXPIRED",
            )
        identity = dict(
            receiver=str(self.receiver),
            learning=str(self.learning),
            term=term,
            revision=revision,
            authority="NONE",
        )
        _write_status(self.receiver, dict(identity, state="POLLING", utc=_utc(now)))
        intake._require_current_source(revision)
        signal = s.collect(**appointment, get=self.readers.get, veto=self._veto, allow_pending=True)
        self._guard(revision)
        if signal is None:
            _check(
                expected is None
                and not h._safe(self.receiver, f"s4-calendar/{term}/request.json").exists(),
                "SIGNAL_LOST",
            )
            _write_status(
                self.receiver, dict(identity, state="WAIT_SIGNAL", utc=_utc(h._now().value))
            )
            return None
        run, _, _, _ = s._signal(appointment["design"], appointment["design_pin"], signal["proof"])
        _check(expected is None or expected == signal["receipt"], "SIGNAL_CHANGED")
        received = signal["receipt"]["body"]["received_ns"]
        until = appointment["calendar"]["body"]["until"]
        limit = cycle._first_events(intake.review, db, run, received, until)
        _check(intake._require_current_source(revision) == self.receiver, "RECEIVER_COPY")
        self._guard(revision)
        record = dict(
            identity,
            state="POLL_OK",
            utc=_utc(h._now().value),
            signal=signal["receipt"]["sha256"],
            run=run.identity(),
            attempt=run.attempt,
        )
        _write_status(self.receiver, record)
        self._current(run)
        self._guard(revision)
        for slot in roles._slots:
            if db.job(run, slot)["state"] == "QUEUED":
                s._guard(self._veto)
                _check(h._now().value < limit, "MISSING_OBSERVATION")
                db.change(run, slot, "QUEUED", "PREPARING")
        cycle._first_events(intake.review, db, run, received, until)
        return signal

    def _current(self, run):
        intake._require_current_receiver(run.sha)
        record = intake.review._read(self.receiver / "status.json")
        receipt = s.read_v1(h._safe(self.receiver, f"receiver/s4-receipts/{run.id}.json"))
        _check(
            record["state"] == "POLL_OK"
            and record.get("receiver") == str(self.receiver)
            and record.get("learning") == str(self.learning)
            and record.get("term") == receipt["term"]
            and record.get("signal") == s.dg(receipt)
            and record.get("run") == run.identity()
            and record.get("attempt") == run.attempt,
            "FOREIGN_STATUS",
        )

    def _ack(self, run, root, slot, stage, body, veto):
        name = f"{stage}-{slot}.json"
        proof = f"confirmed-{name}"
        if h._safe(root, proof).exists():
            self._confirmed(root, slot, stage, body)
            return True
        key = roles._save(root, name, body, veto)
        ack = self.read_ack(key)
        s._guard(veto)
        if ack is None:
            return False
        _check(ack == key, "FOREIGN_ACK")
        self._current(run)
        s._guard(veto)
        roles._save(root, proof, dict(request=ack, known_ns=h._now().value), veto)
        return True

    @staticmethod
    def _confirmed(root, slot, stage, body):
        name = f"{stage}-{slot}.json"
        proof = s.read_v1(h._safe(root, f"confirmed-{name}"))
        _check(
            s.read_v1(h._safe(root, name)) == body
            and proof["request"] == s.dg(body)
            and s.stamp(proof["known_ns"])
            and proof["known_ns"] <= h._now().value,
            "WORKER_ACK",
        )
        return proof["known_ns"]

    @staticmethod
    def _identity(run, slot, owner):
        return dict(
            run=run.identity(),
            attempt=run.attempt,
            slot=slot,
            session=run.session(slot),
            task=owner["task"]["sha256"],
            origin=s.dg(owner),
            authority="NONE",
        )

    def _role(self, worker, slot):
        run = worker.run
        veto = worker.source.veto
        db, root, owner, accepted = worker._verified(slot)
        job = db.job(run, slot)
        body = self._identity(run, slot, owner)
        state = job["state"]
        if state == "PREPARING":
            if not self._ack(run, root, slot, "prepare", dict(body, config=owner["config"]), veto):
                return None
            self._guard(run.sha)
            self._current(run)
            binding = worker.bind(slot)
            s._guard(veto)
            db.change(run, slot, "PREPARING", "STARTING", binding=binding)
            job = db.job(run, slot)
            state = job["state"]
        prepared = self._confirmed(root, slot, "prepare", dict(body, config=owner["config"]))
        bound = s.read_v1(h._safe(root, f"bound-{slot}.json"))
        _check(accepted <= prepared <= bound["bound_ns"], "PREPARATION_CLOCK")
        if state == "STARTING":
            rows, deadline = intake.review._snapshot(db, run, exact_attempt=True)
            binding = intake.review._binding(
                self.receiver, run, slot, rows[slot], deadline, worker.source.approval
            )
            _check(bound["binding"] == s.dg(binding), "WORKER_BINDING")
            if not self._ack(run, root, slot, "observe", dict(body, binding=s.dg(binding)), veto):
                return None
            # A notification is never proof of a fill, a complete window or an O4 result.
            self._guard(run.sha)
            reason = "SHADOW_BUNDLE_VERIFIED" if slot in (1, 4) else "WINDOW_ENDED_OCCUPIED"
            if slot in (1, 4):
                session = h._safe(db.root, run.session(slot))
                _check(
                    intake.host.read_completion(
                        slot,
                        session,
                        binding["config"],
                        run.sha,
                        binding["profile_digest"],
                        binding["dispatch_at"],
                    )
                    == reason,
                    "SHADOW_RETURN",
                )
            now = intake.review.time.time()
            details = intake.review._completed(
                self.receiver, run, slot, binding, reason, now, now, worker.source.approval
            )
            _check(
                details["status"]
                in ("O4_PENDING", "O4_DUE_UNVERIFIED", "CLOSED_EPISODES_FOR_REVIEW"),
                "UNCONFIRMED_ARCHIVE",
            )
            self._current(run)
            s._guard(veto)
            db.change(run, slot, "STARTING", "RETURNED", reason=reason)
            state = "RETURNED"
        _check(state == "RETURNED", "WORKER_STATE")
        confirmed = self._confirmed(root, slot, "observe", dict(body, binding=bound["binding"]))
        _check(bound["bound_ns"] <= confirmed, "OBSERVATION_CLOCK")
        packet = worker.response(slot)
        _check(packet and packet["body"]["task"] == body["task"], "WORKER_RETURN")
        if slot in (1, 4):
            due = _due(worker, slot, packet, veto)
            if due is not None:
                return due
        roles._save(root, f"response-{slot}.json", packet, veto)
        return None

    def _round(self, pins):
        readers = replace(self.readers, veto=self._veto)
        _check(type(readers.episode) is cycle.ScheduledPublic, "PUBLIC_READER")
        appointment = flow.read_booking(self.receiver, readers=readers, **pins)
        path = h._safe(self.receiver, f"s4-calendar/{pins['term']}.json")
        signal = self._poll(appointment)
        if signal is None:
            due = appointment["design"]["body"]["due"]
            return cycle._result(
                "WAIT_SIGNAL",
                due=due,
                wake=_utc(due * cycle.NS) if due * cycle.NS > h._now().value else None,
            )
        current = []

        def resolve(run, request):
            worker = self.readers.episode.resolve(run, request)
            s._guard(self._veto)
            self._current(run)
            if worker is None:
                return None
            _check(
                type(worker) is Receiver and type(worker.source) is cycle.JournalEpisode,
                "PUBLIC_RECEIVER",
            )

            def stopped():
                return self._veto() or worker.source.veto() is not False

            def pin(task):
                # Never attest our own result. Publish it for independent custody first.
                root = h._safe(self.receiver, f"receiver/s4-roles/{run.id}")
                for slot in roles._slots:
                    if s.read_v1(h._safe(root, f"accepted-{slot}.json"))["task"] != task:
                        continue
                    out = h._safe(root, f"response-{slot}.json")
                    if not out.exists():
                        return None
                    _, _, owner, accepted = worker._verified(slot)
                    body = self._identity(run, slot, owner)
                    prepared = self._confirmed(
                        root, slot, "prepare", dict(body, config=owner["config"])
                    )
                    binding = s.read_v1(h._safe(root, f"bound-{slot}.json"))
                    observed = self._confirmed(
                        root, slot, "observe", dict(body, binding=binding["binding"])
                    )
                    _check(accepted <= prepared <= binding["bound_ns"] <= observed, "ACK_CLOCK")
                    packet = s.read_v1(out)
                    trusted = worker.read_pin(task)
                    self._current(run)
                    if trusted is not None:
                        _check(s.read(packet, trusted)["task"] == task, "FOREIGN_RESPONSE")
                    return trusted
                raise ValueError("WORKER_TASK")

            bound = replace(worker, source=replace(worker.source, veto=stopped), read_pin=pin)
            current.append(bound)
            return bound

        def veto():
            # Carry the separate public owner's stop through both research windows.
            return current[-1].source.veto() if current else self._veto()

        def wait(due):
            s._guard(veto)
            self.readers.wait(due)
            s._guard(veto)
            self._poll(appointment, expected=signal["receipt"])

        readers = replace(
            readers,
            episode=cycle.ScheduledPublic(resolve),
            veto=veto,
            wait=wait if self.readers.wait else None,
        )
        result = cycle._public_step(path, appointment, signal, readers)
        if result["status"] != "WAIT_ROLES":
            return result
        (worker,) = current
        wakes = {}
        for slot in sorted(
            roles._slots,
            key=lambda k: result["pending"].get(k) not in ("O4_PENDING", "WAIT_EPISODE"),
        ):
            if slot not in result["pending"]:
                continue
            s._guard(worker.source.veto)
            self._current(worker.run)
            due = self._role(worker, slot)
            if due is not None:
                wakes[slot] = h._z(due)
        result = cycle._public_step(path, appointment, signal, readers)
        if result["status"] == "WAIT_ROLES":
            wakes = {str(k): v for k, v in wakes.items() if k in result["pending"]}
            pending = result["pending"]
            if "WAIT_JOURNAL" in pending.values():
                wakes["journal"] = _utc((h._now().value // cycle.NS + 1) * cycle.NS)
            result = dict(
                result, deadlines=wakes, wake=min(wakes.values(), key=h._utc) if wakes else None
            )
        return result

    def resume(self, *, term, design_pin, calendar_pin, baseline, await_change=None):
        """Wait outside the writer lease. Only an external event or a due UTC time resumes."""
        pins = dict(term=term, design_pin=design_pin, calendar_pin=calendar_pin, baseline=baseline)
        while True:
            with s.offline_copy(self.receiver, self.learning):
                s._guard(self._veto)
                lock = h._safe(self.receiver, "s4-worker.lock")
                with intake.exclusive_v1(lock):
                    result = self._round(pins)
                    s._guard(self._veto)
            if await_change is None or not (flow._pending(result) or result.get("wake")):
                return result
            before = h._now()
            changed = await_change(term, deepcopy(result))
            _check(self._veto() is False, "VETO")
            if changed is not True:
                return result
            _check(h._now() > before, "NONADVANCING_CLOCK")

    def drive(self, *, term, design_pin, calendar_pin, baseline, event):
        """Explicit synchronous driver. A caller-owned Event interrupts timed waits."""
        pins = dict(term=term, design_pin=design_pin, calendar_pin=calendar_pin, baseline=baseline)
        previous = None
        while True:
            # Notifications are hints. Re-read all durable evidence after clearing.
            event.clear()
            state = self.resume(**pins)
            if not (flow._pending(state) or state.get("wake")):
                return state
            before = h._now()
            due = before + h.MINUTE
            if state.get("wake"):
                due = min(due, h._utc(state["wake"]))
            if due <= before:
                _check(previous != state, "NONADVANCING_STATE")
                previous = deepcopy(state)
                continue
            previous = None
            _check(self._veto() is False, "VETO")
            notified = event.wait((due - before).total_seconds())
            _check(self._veto() is False, "VETO")
            _check(notified is True or (notified is False and h._now() >= due), "EARLY_WAKE")
