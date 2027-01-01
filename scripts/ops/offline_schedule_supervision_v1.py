"""Supervise a precommitted private series. No installation, authority or parallel starts."""

from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import re

from scripts.ops import offline_schedule_windows_v1 as windows

s, h, research = windows.s, windows.h, windows.research
execution = research.closure.execution
signals, custody, intake = execution.signals, execution.custody, execution.intake
_read, _check = windows._read, s._check
_DONE = (*windows.RoleWindows._finished, "MISSED", "MISSED_SIGNAL")
_ISSUES = (
    *s.STOPPED_RESEARCH,
    "WAIT_RESEARCH_SOURCE",
    "BLOCKED",
    "MISSED",
    "MISSED_SIGNAL",
    "EXPIRED",
    "WAIT_CAPACITY",
    "HOLD_RESEARCH",
    "INCOMPLETE_EXECUTION",
    "WAIT_PUBLIC",
    "WAIT_ROLES",
    "WAIT_REVIEW",
    "WAIT_CALENDAR",
    "FAULT",
)
_NS = windows.cycle.NS
# Same strict freshness boundary as paper_evidence_v1.handover._armed.
# It describes the supervisor only. It never substitutes for receiver admission.
_PULSE_NS = 90 * _NS


def _stale(row, now):
    return row["status"] in ("POLLING", "PENDING") and now - row["at_ns"] >= _PULSE_NS


def _now():
    return h._now().value


def _fault(exc):
    # No URLs, payloads, exception messages or credentials in the monitor.
    reason = str(exc)
    return reason if re.fullmatch(r"[A-Z][A-Z_0-9]{1,79}", reason) else type(exc).__name__


@dataclass(frozen=True)
class _History:
    """Immutable supervision records outside the measurement copy, separate local receipt."""

    archive: Path
    mirror: Path
    binding: dict

    def load(self, *, full, repair=True):
        file = h._safe(self.mirror, "status.json")
        head = intake.review._read(intake.review._regular(file)) if file.exists() else None
        index = 0 if head is None else head["number"]
        _check(type(index) is int and index >= 0 and (head is None or index > 0), "WATCH_NUMBER")
        # A committed record may have outlived a process before its mirror was replaced.
        last = index + int(h._safe(self.archive, f"{index + 1}.json").exists())
        if full:
            names = {p.name for p in self.archive.iterdir() if p.name.endswith(".json")}
            _check(
                len(names) == last and names == {f"{i}.json" for i in range(1, last + 1)},
                "WATCH_GAP",
            )
        prior = None
        for i in range(1 if full else max(1, index), last + 1):
            row = _read(self.archive, f"{i}.json")
            _check(
                row["binding"] == self.binding
                and row["number"] == i
                and row["authority"] == "NONE"
                and row["at_ns"] <= _now()
                and (i != 1 or row["parent"] == s.dg(self.binding))
                and (
                    prior is None
                    or (row["parent"] == s.dg(prior) and row["at_ns"] >= prior["at_ns"])
                ),
                "WATCH_HISTORY",
            )
            if i == index:
                _check(head == self.receipt(row), "WATCH_RECEIPT")
            prior = row
        if last > index:
            _check(repair, "WATCH_UNCONFIRMED")
            self.mirror_row(prior)
        return prior

    def receipt(self, row):
        return dict(
            number=row["number"],
            proof=s.dg(row),
            at_ns=row["at_ns"],
            status=row["status"],
            wake_ns=row["wake_ns"],
            authority="NONE",
        )

    def mirror_row(self, row):
        signals.service._write_status(self.mirror, self.receipt(row))

    def save(self, previous, status, days, *, active=None, wake=None, resumed=None):
        now = _now()
        _check(previous is None or previous["at_ns"] <= now, "WATCH_CLOCK")
        number = previous["number"] + 1 if previous else 1
        row = dict(
            binding=self.binding,
            number=number,
            parent=s.dg(previous or self.binding),
            status=status,
            at_ns=now,
            active=active,
            resumed=resumed,
            stale_parent=previous is not None and _stale(previous, now),
            late_ns=max(0, now - previous["wake_ns"]) if previous and previous["wake_ns"] else 0,
            days=days,
            wake_ns=wake,
            alerts=[
                dict(open_ns=d["open_ns"], status=d["status"], reason=d.get("reason"))
                for d in days
                if d["status"] in _ISSUES or (d["status"] == "WAIT_SIGNAL" and now >= d["due_ns"])
            ]
            + [
                dict(open_ns=d["open_ns"], status="VETO", reason="GLOBAL_STOP")
                for d in days
                if status == "VETO" and d["status"] not in _DONE
            ],
            **h.LIMITS,
        )
        name = f"{number}.json"
        s.publish_v1(h._safe(self.archive, name), row)
        saved = _read(self.archive, name)
        _check(saved == row, "WATCH_WRITE")
        self.mirror_row(saved)
        return saved


def _catalog(plan, policy):
    days = []
    for start, terms in research.planning._windows(plan):
        opening = terms["open_ns"]
        target = policy["windows"][str(opening)]
        days.append(
            dict(
                open_ns=opening,
                start_ns=start,
                development_ns=terms["development_ns"],
                due_ns=opening + s.DAY + s.master.CRON * _NS,
                slot=terms["slot"],
                native=terms["native"],
                instrument=terms["instrument"],
                window_policy=s.dg(target),
                first_open_ns=research.context._at(target["first_close"]) - s.MIN,
            )
        )
    return days


def _project(case, result):
    """Project one native result without inferring completion from a delivery or the clock."""
    state = result["intake"]
    (plan,) = state["planning"]["days"]
    _check(plan["open_ns"] == case["open_ns"], "WATCH_OPENING")
    identity = {}
    row = plan
    if plan["status"] == "BOOKED":
        pins = plan["pins"]
        (signal,) = state["signals"]
        _check(signal["term"] == pins["term"] and plan["due"] * _NS == case["due_ns"], "WATCH_TERM")
        identity["pins"] = pins
        identity["booking"] = s.dg(plan)
        row = signal
        if signal["status"] == "WAIT_PUBLIC":
            identity["delivery"] = s.dg(signal)
            identity.update({k: signal[k] for k in ("run", "attempt", "request")})
            (row,) = result["days"]
            _check(row["term"] == pins["term"], "WATCH_RUN")
    wake = row.get("wake_ns")
    if row.get("wake"):
        wake = h._utc(row["wake"]).value
    status = row["status"]
    if status == "WAIT_REVIEW":
        wake = case["first_open_ns"]
    info = {
        k: row[k]
        for k in (
            "reason",
            "obstruction",
            "deadline_ns",
            "known_ns",
            "source",
            "request_pin",
            "retry_pin",
            "attempt_no",
            "missing",
            "phase",
            "minutes",
            "verdict",
            "windows",
            "unstarted",
            "unresolved",
            "plan",
            "mandate",
            "feedback",
        )
        if k in row
    }
    if status == "WAIT_CALENDAR":
        info["draft"] = plan["design_pin"]
    if "answers" in row:
        info["received_roles"] = sorted(row["answers"])
    if "pending" in row:
        pending = row["pending"]
        info["pending"] = (
            {str(k): v for k, v in pending.items()} if isinstance(pending, dict) else pending
        )
    if status in ("MISSED", "MISSED_SIGNAL"):
        info["missed"] = s.dg(row)
    if status == "MEASURED":
        info["cycle"] = row["cycle"]["sha256"]
    return dict(case, **identity, status=status, wake_ns=wake, **info)


def _run(folder, row):
    source = _read(folder, "request.json")
    identity = json.loads(source["run"])
    run = s.journal.Run(identity[5], identity[6], identity[7], source["attempt"])
    _check(run.id == row["run"] and run.identity() == source["run"], "WATCH_SOURCE")
    _check(run.attempt == row["attempt"], "WATCH_ATTEMPT")
    return run


def _public_expiry(worker, owner, row):
    """Only a confirmed pending public request without a dispatch may expire here."""
    folder = h._safe(worker.receiver, f"s4-calendar/{row['pins']['term']}")
    if h._safe(folder, "public.json").exists():
        return None
    run = _run(folder, row)
    _check(
        not h._safe(worker.receiver, f"receiver/s4-roles/{run.id}/dispatch.json").exists(),
        "WATCH_PUBLIC_LOST",
    )
    public = signals._layout(owner.inbox.root)[2]
    deadline = s.journal.Journal(public / "receiver").deadline(run) * _NS
    return deadline if _now() >= deadline else None


def _verify_files(worker, owner, row):
    """Check durable identities before re-entry, including the attempt and public request."""
    if "draft" in row:
        design = _read(worker.receiver, f"s4-planning/{row['open_ns']}/design.json")
        s.read(design, row["draft"])
    if "missed" in row:
        name = (
            f"s4-calendar/{row['pins']['term']}/missed.json"
            if "pins" in row
            else f"s4-planning/{row['open_ns']}/result.json"
        )
        _check(s.dg(_read(worker.receiver, name)) == row["missed"], "WATCH_MISSED")
    if "pins" not in row:
        return
    pins = row["pins"]
    booking = _read(worker.receiver, f"s4-planning/{row['open_ns']}/result.json")
    _check(
        booking["pins"] == pins
        and booking["open_ns"] == row["open_ns"]
        and s.dg(booking) == row["booking"],
        "WATCH_BOOKING",
    )
    appointment = _read(worker.receiver, f"s4-calendar/{pins['term']}.json")
    _check(all(appointment[k] == v for k, v in pins.items()), "WATCH_CALENDAR")
    s.read(appointment["calendar"], pins["calendar_pin"])
    s.read(appointment["design"], pins["design_pin"])
    if "delivery" not in row:
        return
    folder = h._safe(worker.receiver, f"s4-calendar/{pins['term']}")
    signal = _read(folder, "delivery.json")
    _check(
        s.dg(signal) == row["delivery"]
        and signal["term"] == pins["term"]
        and all(signal[k] == row[k] for k in ("run", "attempt", "request"))
        and s.dg(_read(folder, "request.json")) == row["request"],
        "WATCH_DELIVERY",
    )
    vault = h._safe(owner.root, row["request"])
    if row["status"] in s.STOPPED_RESEARCH:
        _check("obstruction" in row, "WATCH_OBSTRUCTION_REQUIRED")
    if row["status"] == "WAIT_RESEARCH_SOURCE":
        complete = _read(worker.receiver, f"receiver/s4-roles/{row['run']}/complete.json")
        entry = complete["returns"][str(row["slot"])]
        run = _run(folder, row)
        work = h._safe(worker.learning, f"{run.session(row['slot'])}/{entry['selected']}/research")
        _check(type(row["attempt_no"]) is int and row["attempt_no"] > 0, "WATCH_RETRY")
        attempts = s.read_retries(work, pins["design_pin"], row["deadline_ns"])
        _check(len(attempts) >= row["attempt_no"], "WATCH_RETRY")
        attempt = attempts[row["attempt_no"] - 1]
        _check(
            s.dg(attempt) == row["retry_pin"]
            and attempt["design"] == pins["design_pin"]
            and attempt["origin"] == s.dg(_read(work, "s4-schedule/origin.json"))
            and all(
                row[k] == attempt[k]
                for k in (
                    "attempt_no",
                    "source",
                    "known_ns",
                    "request_pin",
                    "reason",
                    "wake_ns",
                    "deadline_ns",
                )
            ),
            "WATCH_RETRY",
        )
        _check(
            row["reason"] == "RESEARCH_PAGE_UNAVAILABLE"
            and row["source"] in ("ohlcv", "mark", "index", "funding")
            and s.pin(row["request_pin"])
            and row["known_ns"] < row["wake_ns"] <= row["deadline_ns"] == row["first_open_ns"],
            "WATCH_SOURCE_WAIT",
        )
    if "obstruction" in row:
        complete = _read(worker.receiver, f"receiver/s4-roles/{row['run']}/complete.json")
        entry = complete["returns"][str(row["slot"])]
        run = _run(folder, row)
        work = h._safe(worker.learning, f"{run.session(row['slot'])}/{entry['selected']}/research")
        item = s.read_obstruction(work, appointment["design"], pins["design_pin"])
        _check(
            s.dg(complete) == _read(vault, "closed.json")["complete"]
            and entry["admission"] == item["inputs"]["admission"]
            and item["deadline_ns"] == row["first_open_ns"] == row["deadline_ns"]
            and item["known_ns"] == row["known_ns"]
            and s.dg(item) == row["obstruction"]
            and item["detail"]["reason"] == row["reason"]
            and item["detail"]["source"] == row["source"]
            and all(row[k] == item[k] for k in ("native", "instrument", "slot", "open_ns"))
            and (
                (row["status"] == item["status"] and item["known_ns"] <= _now())
                or (row["status"] == "WAIT_READBACK" and row["wake_ns"] == item["known_ns"])
            ),
            "WATCH_OBSTRUCTION",
        )
    if "verdict" in row:
        verdict = _read(vault, "verdict.json")
        _check(s.dg(verdict) == row["verdict"], "WATCH_VERDICT")
        if row["status"] == "HOLD_RESEARCH":
            complete = _read(worker.receiver, f"receiver/s4-roles/{row['run']}/complete.json")
            entry = complete["returns"][str(row["slot"])]
            run = _run(folder, row)
            work = h._safe(
                worker.learning, f"{run.session(row['slot'])}/{entry['selected']}/research"
            )
            request = _read(vault, "research.json")
            _check(
                s.dg(complete) == _read(vault, "closed.json")["complete"]
                and verdict["request"] == s.dg(request)
                and verdict["status"] == row["status"]
                and verdict["reason"] == row["reason"]
                and verdict["authority"] == request["authority"] == "NONE"
                and request["complete"] == s.dg(complete)
                and request["run"] == run.identity()
                and request["attempt"] == run.attempt
                and request["request"] == row["request"]
                and request["term"] == row["pins"]["term"]
                and request["witness"] == s.dg(_read(vault, "answers.json"))
                and "windows" not in row
                and "cycle" not in row
                and verdict["approval"] is None
                and request["archive"] == research._archive(work),
                "WATCH_FUNDING_ARCHIVE"
                if row["reason"].startswith("FUNDING_")
                else "WATCH_RESEARCH_ARCHIVE",
            )
            _check(
                _read(work, "s4-schedule/reviewed.json")
                == dict(verdict=row["verdict"], request=s.dg(request), authority="NONE"),
                "WATCH_REVIEWED",
            )
            return request
    if "windows" in row:
        final = _read(vault, "windows.json")
        _check(s.dg(final) == row["windows"] and final["cycle"] == row["cycle"], "WATCH_WINDOWS")
        complete = _read(worker.receiver, f"receiver/s4-roles/{row['run']}/complete.json")
        selected = complete["returns"][str(row["slot"])]["selected"]
        _check(s.dg(complete) == _read(vault, "closed.json")["complete"], "WATCH_ROLES")
        run = _run(folder, row)
        body = _read(
            worker.learning,
            f"{run.session(row['slot'])}/{selected}/research/s4-schedule/cycle.json",
        )
        _check(
            s.dg(body) == row["cycle"]
            and body["native"] == row["native"]
            and body["roles"] == s.dg(complete)
            and body["attempt"] == row["attempt"],
            "WATCH_CYCLE",
        )


def _one(watch, series, copy_pin, case):
    # Narrow only the worklist. Each owner rechecks the full policy, copy and series.
    handoff = watch.handoff
    owner = handoff.read_pin
    inbox = handoff.inbox

    def stopped():
        return inbox.veto() is not False or os.path.lexists(owner.root / "PAUSE")

    scoped = replace(inbox, opening=case["open_ns"], veto=stopped)
    bound = replace(handoff, inbox=scoped, read_pin=replace(owner, inbox=scoped))
    result = replace(watch, handoff=bound).poll(series, trusted=series["sha256"], copy_pin=copy_pin)
    row = _project(case, result)
    if row["status"] == "WAIT_REVIEW":
        hint = getattr(watch.context_source, "study_deadlines", {}).pop(case["open_ns"], None)
        if hint is not None:
            row["wake_ns"] = min(row["wake_ns"], hint)
    return row


def _next(row):
    if row["status"] in _DONE:
        return None
    return row.get("wake_ns")


@dataclass(frozen=True)
class ScheduleSupervisor:
    """Explicit callers only. The monitor never grants a booking, dispatch or learning decision."""

    windows: windows.RoleWindows

    def _bind(self, series, trusted, copy_pin):
        h.attribution._offline()
        watch = self.windows
        inbox = watch.handoff.inbox
        owner = watch.handoff.read_pin
        _check(
            type(watch) is windows.RoleWindows
            and type(owner) is custody.PublicCustody
            and owner.inbox is inbox
            and inbox.opening is None,
            "WATCH_OWNER",
        )
        paths = custody._separate(owner.root, inbox)
        worker = inbox._worker(paths)
        plan = s.read(series, trusted)
        settings = _read(owner.root, "policy.json")
        policy = _read(owner.root, "research-policy.json")
        _check(
            settings["copy"] == copy_pin == s.dg(_read(inbox.root, "copy.json"))
            and settings["series"] == series
            and s.dg(policy) == watch.policy_pin
            and policy == research._policy(owner, policy["windows"], policy["issued"]),
            "WATCH_BINDING",
        )
        binding = dict(
            schema="s4_schedule_supervision.v1",
            series=trusted,
            copy=copy_pin,
            owner=owner.anchor,
            policy=watch.policy_pin,
            revision=plan["revision"],
        )
        history = _History(
            h._safe(owner.root, "s4-watch"), h._safe(inbox.root, "s4-watch"), binding
        )
        return plan, worker, history, _catalog(plan, policy)

    def inspect(self, series, *, trusted, copy_pin):
        """Read the latest confirmed heartbeat without repairing it or polling any source."""
        _, worker, history, _ = self._bind(series, trusted, copy_pin)

        def head():
            return intake.review._read(
                intake.review._regular(h._safe(history.mirror, "status.json"))
            )

        receipt = head()
        _check(s.stamp(receipt["number"]), "WATCH_NUMBER")
        row = _read(history.archive, f"{receipt['number']}.json")
        now = _now()
        _check(
            row["binding"] == history.binding
            and row["at_ns"] <= now
            and head() == receipt == history.receipt(row),
            "WATCH_RECEIPT",
        )
        return dict(
            report=row,
            age_ns=now - row["at_ns"],
            stale=_stale(row, now),
            overdue=row["wake_ns"] is not None and now > row["wake_ns"],
            veto=self._veto(worker),
            **h.LIMITS,
        )

    def _veto(self, worker):
        return (
            worker._veto() is not False
            or os.path.lexists(self.windows.handoff.read_pin.root / "PAUSE")
            or os.environ.get("PEAK_TRADE_PAPER_ONLY") == "1"
        )

    def poll(self, series, *, trusted, copy_pin):
        return self._round(series, trusted, copy_pin, None)

    def _round(self, series, trusted, copy_pin, checkpoint):
        plan, worker, history, catalog = self._bind(series, trusted, copy_pin)
        owner = self.windows.handoff.read_pin

        def veto():
            return self._veto(worker)

        with intake.exclusive_v1(h._safe(owner.root, "s4-watch.lock")):
            for folder in (history.archive, history.mirror):
                folder.mkdir(mode=0o700, exist_ok=True)
                custody._identity(folder)
            previous = history.load(full=checkpoint is None)
            if checkpoint is not None:
                _check(
                    previous is not None and s.dg(previous) == checkpoint, "WATCH_COMPETING_WRITER"
                )
            days = [dict(case, status="SCHEDULED", wake_ns=case["start_ns"]) for case in catalog]
            resumed = None
            if previous:
                days = list(previous["days"])
                resumed = previous["active"]
                _check(
                    len(days) == len(catalog)
                    and all(
                        all(row[k] == v for k, v in case.items())
                        for row, case in zip(days, catalog)
                    ),
                    "WATCH_CATALOG",
                )

            # A stop may only update the supervisor's own evidence. Never touch the receiver.
            def save(status, *, active=None, wake=None):
                return history.save(
                    previous, status, days, active=active, wake=wake, resumed=resumed
                )

            if veto():
                return save("VETO")
            # Re-check global inputs independently of failures limited to one term.
            paths = signals._layout(owner.inbox.root)

            def guard():
                _check(
                    s.dg(owner.inbox._binding(worker, paths, plan, trusted, create=False))
                    == copy_pin,
                    "WATCH_COPY",
                )
                self._bind(series, trusted, copy_pin)

            guard()
            now = _now()
            # Earliest recorded obligation first. Every due day gets one pass, even on a fault.
            order = sorted(
                range(len(days)), key=lambda i: (_next(days[i]) or now, catalog[i]["open_ns"])
            )
            for i in order:
                case = catalog[i]
                old = days[i]
                if veto():
                    return save("VETO")
                if _now() < case["start_ns"]:
                    continue
                try:
                    _verify_files(worker, owner, old)
                    if old["status"] == "WAIT_PUBLIC" or old.get("phase") == "PUBLIC":
                        deadline = _public_expiry(worker, owner, old)
                        if old.get("phase") == "PUBLIC":
                            _check(deadline == old["deadline_ns"], "WATCH_PUBLIC_DRIFT")
                        if deadline is not None:
                            days[i] = dict(
                                old,
                                status="EXPIRED",
                                reason="PUBLIC_EXPIRED",
                                phase="PUBLIC",
                                deadline_ns=deadline,
                                wake_ns=None,
                            )
                            continue
                    if (
                        old["status"] in ("WAIT_RESEARCH_SOURCE", "WAIT_READBACK")
                        and old.get("wake_ns")
                        and _now() < old["wake_ns"]
                    ):
                        continue
                    if old["status"] in _DONE:
                        continue
                except (ValueError, RuntimeError, OSError, LookupError, TypeError) as exc:
                    days[i] = dict(old, status="FAULT", reason=_fault(exc), wake_ns=None)
                    continue
                previous = save("POLLING", active=case["open_ns"])
                try:
                    current = _one(self.windows, series, copy_pin, case)
                    _check(
                        all(
                            k not in old or current.get(k) == old[k]
                            for k in ("pins", "delivery", "run", "attempt", "request")
                        ),
                        "WATCH_REBIND",
                    )
                    _verify_files(worker, owner, current)
                except (ValueError, RuntimeError, OSError, LookupError, TypeError) as exc:
                    # No fallback dispatch. A changed global binding is not a local fault.
                    if veto():
                        return save("VETO")
                    guard()
                    current = dict(old, status="FAULT", reason=_fault(exc), wake_ns=None)
                days[i] = current
                if veto():
                    return save("VETO")
                guard()
            if veto():
                return save("VETO")
            pending = [d for d in days if d["status"] not in _DONE]
            if not pending:
                return save("SERIES_ENDED")
            now = _now()
            due = min([now + s.MIN, *[t for d in pending if (t := _next(d)) is not None]])
            return save("PENDING", wake=due)

    def drive(self, series, *, trusted, copy_pin, event):
        """Reopen originals on every notification. Sleep outside all private writer locks."""
        inbox = self.windows.handoff.inbox
        worker = inbox._worker(signals._layout(inbox.root))
        checkpoint = None
        last = None
        while True:
            event.clear()
            state = self._round(series, trusted, copy_pin, checkpoint)
            if state["status"] != "PENDING":
                return state
            checkpoint = s.dg(state)
            before = _now()
            due = state["wake_ns"]
            if due <= before:
                _check(last != state["days"], "WATCH_NONADVANCING")
                last = state["days"]
                continue
            last = None
            if self._veto(worker):
                continue
            notified = event.wait((due - before) / _NS)
            after = _now()
            if self._veto(worker):
                continue
            _check(
                after > before and (notified is True or (notified is False and after >= due)),
                "WATCH_WAKE",
            )
